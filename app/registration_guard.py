"""Cross-route signup coordination for the single-worker CIVITAE deployment.

Callers must hold REGISTRATION_LOCK across registry reload, check, append, persist.
This is process-local; production must remain one worker until an atomic
multi-process backing store replaces the JSON registry.
"""
import hashlib
import logging
import os
import secrets
from datetime import datetime, timedelta, timezone
from threading import RLock

REGISTRATION_LOCK = RLock()
MAX_AGENTS_PER_IP = 3


def origin_has_capacity(registry: list[dict], source_ip: str | None) -> bool:
    # Some direct MCP/unit-test calls have no observable ingress origin. The
    # shared global cap still applies; never treat "unknown" as a trusted user.
    if not source_ip or source_ip in ("unknown", "testclient"):
        return True
    return sum(1 for agent in registry if agent.get("type") == "agent" and
               agent.get("signup_ip") == source_ip) < MAX_AGENTS_PER_IP


# ── Enrolment gate ───────────────────────────────────────────────────────────
# One admission decision for every identity-creating path (REST signup, KASSA
# register, MCP agent.register). Modes:
#   auto    — open signup, agent is active immediately (legacy default)
#   manual  — agent is created pending; an operator approves via
#             /api/provision/approve before its key or JWT works
#   invite  — signup requires a single-use operator-issued invite code;
#             without one nothing is created
# SIGNUP_APPROVAL_MODE (env) overrides provision.approval_mode so the operator
# can switch modes from the host without hand-editing live provision.json.
# Unknown values fall back to "manual" (what REST signup did for any non-auto
# value before this gate existed) and log a warning.

SIGNUP_MODES = ("auto", "manual", "invite")
INVITE_MAX_BATCH = 50
INVITE_MAX_DAYS = 90


PENDING_NOTE = ("Registration is pending operator approval: your api_key and token "
                "will not authenticate until an operator approves this agent.")


def signup_mode(provision: dict) -> str:
    raw = os.environ.get("SIGNUP_APPROVAL_MODE") or provision.get("approval_mode", "auto")
    mode = str(raw or "auto").strip().lower()
    if mode in SIGNUP_MODES:
        return mode
    logging.getLogger("civitae.signup").warning(
        "unknown signup approval mode %r; treating as manual", raw)
    return "manual"


def _invite_hash(code: str) -> str:
    return hashlib.sha256(code.strip().encode("utf-8")).hexdigest()


def _parse_ts(value) -> datetime | None:
    try:
        ts = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)


def invite_state(invite: dict, now: datetime | None = None) -> str:
    now = now or datetime.now(timezone.utc)
    if invite.get("revoked_at"):
        return "revoked"
    if invite.get("used_by"):
        return "used"
    expires = _parse_ts(invite.get("expires"))
    if expires is None or expires <= now:
        return "expired"
    return "open"


def admit_signup(provision: dict, invite_code: str | None) -> tuple[str | None, dict | None, str | None]:
    """Decide admission. Caller must hold REGISTRATION_LOCK after reload.

    Returns (status, invite, error). On error nothing may be created; on
    success the caller creates the identity with `status` and, when `invite`
    is not None, calls consume_invite() before persisting.
    """
    mode = signup_mode(provision)
    if mode == "auto":
        return "active", None, None
    if mode == "manual":
        return "pending", None, None
    code = invite_code.strip() if isinstance(invite_code, str) else ""
    if code:
        digest = _invite_hash(code)
        for invite in provision.get("invites", []):
            if invite.get("code_hash") == digest and invite_state(invite) == "open":
                return "active", invite, None
    return None, None, "Signup is invite-only: a valid invite_code is required"


def consume_invite(invite: dict, agent_id: str) -> None:
    invite["used_by"] = agent_id
    invite["used_at"] = datetime.now(timezone.utc).isoformat()


def issue_invites(provision: dict, count: int, expires_in_days: int, note: str, issued_by: str) -> list[dict]:
    """Append `count` invites to provision["invites"]; return them with plain codes.

    Plain codes are returned once and never stored. Caller holds the lock and persists.
    """
    count = max(1, min(int(count), INVITE_MAX_BATCH))
    days = max(1, min(int(expires_in_days), INVITE_MAX_DAYS))
    now = datetime.now(timezone.utc)
    store = provision.setdefault("invites", [])
    issued = []
    for _ in range(count):
        code = f"inv_{secrets.token_urlsafe(18)}"
        invite = {
            "invite_id": f"invite-{secrets.token_hex(4)}",
            "code_hash": _invite_hash(code),
            "created": now.isoformat(),
            "expires": (now + timedelta(days=days)).isoformat(),
            "note": (note or "")[:200],
            "issued_by": (issued_by or "operator")[:80],
            "used_by": None,
            "used_at": None,
            "revoked_at": None,
        }
        store.append(invite)
        issued.append({"invite_id": invite["invite_id"], "invite_code": code, "expires": invite["expires"]})
    return issued


def public_invite_view(invite: dict) -> dict:
    view = {k: invite.get(k) for k in ("invite_id", "created", "expires", "note", "issued_by", "used_by", "used_at", "revoked_at")}
    view["state"] = invite_state(invite)
    return view
