"""key_rotation.py — operator-driven rotation of legacy-format agent API keys.

WHY: agent keys issued before the 256-bit change (``cmd_ak_`` + 16 hex, about 64 bits, unsalted
sha256, 12-char prefix public) sit behind key hashes that were publicly readable for months. The
signup code issues 256-bit keys now, but old keys still authenticate until they are rotated.

DESIGN (all operator-gated, nothing runs on its own):

* Identification is by stored metadata only. A key is "legacy" when its registry record still has
  the ``cmd_ak_`` + 5 hex prefix, no 256-bit stamp (``key_bits``), was provisioned before the
  cutoff, and no admin key rotation after the cutoff is on the audit ledger. Keys are never
  cracked, tested or compared against guesses.
* The new key is never stored. It is derived on demand as
  ``cmd_ak_`` + HMAC-SHA256(seal secret, agent | rotation | nonce) (64 hex = 256 bits). Only the
  nonce and the new key's hash are kept, and the nonce is erased when the key is shown once (or
  when the window lapses), after which nobody, including the server, can reproduce the key.
* Two delivery modes:
  - ``grace``: the old key keeps working until the agent claims (Bearer old key, one call, key
    shown once) or the window ends and the operator finalizes. An inbox notice tells the agent
    how. Weakness, stated plainly: someone who already cracked the old key can also claim, so
    the audit trail records the claim and the window is bounded.
  - ``immediate``: old hashes are revoked now and the new key is claimable once with a one-time
    claim code that the operator hands over out of band. The claim code is returned once to the
    operator and stored only as a hash.
* Plaintext keys and claim codes are never written to disk, the inbox, the audit ledger or logs.
* Idempotent: an agent with a rotation record is never staged twice; a re-run only repairs
  half-applied swaps and re-queues inbox notices that failed.
* Never overwrites a credential it did not stage over. The registry is touched only while the
  agent's current ``key_hash`` is the record's ``old_key_hash`` (swap pending) or its
  ``new_key_hash`` (swap done). Any other value means the operator reissued, revoked or
  decommissioned the agent by another path; the record is then marked ``superseded``, its nonce
  and claim code are erased, and the registry is left exactly as the operator left it.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Lock
from typing import Any, Callable

from .auth import AGENT_KEY_PREFIX

UTC = timezone.utc

STORE_FILE = "key_rotation.json"
SEAL_ENV = "KEY_ROTATION_SEAL_SECRET"
MIN_SEAL_LEN = 32
# The 256-bit change went live in the 2026-10-15 release (restart 17:37Z). Rounded up on purpose:
# over-inclusion costs one extra rotation, under-inclusion leaves a weak key. Operators confirm
# the exact deploy time and may pass their own cutoff.
DEFAULT_CUTOFF = "2026-10-15T17:45:00+00:00"
DEFAULT_WINDOW_DAYS = 14
MAX_WINDOW_DAYS = 60
CLAIM_PATH = "/api/provision/key-rotation/claim"

LEGACY_PREFIX_RE = re.compile(r"^cmd_ak_[0-9a-f]{5}\*\*\*$")

# Record states
STAGED = "staged"                    # grace: old key still live, new key not yet shown
SWAPPED = "swapped"                  # immediate: new key live, not yet shown
CLAIMED = "claimed"                  # new key shown once, nonce erased
LAPSED = "lapsed"                    # window ended unclaimed, nonce erased, operator must reissue
REVOKED_INACTIVE = "revoked_inactive"  # inactive agent: old hash revoked, no new key issued
SUPERSEDED = "superseded"            # operator changed the credential another way (reissue, revoke,
                                     # decommission); tool stands down, nonce erased, registry untouched
OPEN_STATES = (STAGED, SWAPPED)

_store_lock = Lock()


class RotationError(Exception):
    """Operator-facing failure with an HTTP-ish status code."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


# ── primitives ────────────────────────────────────────────────────────────────

def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def seal_secret() -> str | None:
    secret = os.environ.get(SEAL_ENV, "")
    return secret if len(secret) >= MIN_SEAL_LEN else None


def require_seal_secret() -> str:
    secret = seal_secret()
    if secret is None:
        raise RotationError(
            503,
            f"{SEAL_ENV} is not set (needs at least {MIN_SEAL_LEN} characters). Refusing to stage keys.",
        )
    return secret


def derive_key(secret: str, agent_id: str, rotation_id: str, nonce: str) -> str:
    mac = hmac.new(
        secret.encode("utf-8"),
        f"key-rotation-v1|{agent_id}|{rotation_id}|{nonce}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return f"{AGENT_KEY_PREFIX}{mac}"


def client_tag(secret: str, request_host: str) -> str:
    """Keyed fingerprint of the caller (HMAC, so a leaked record cannot be brute-forced back to an IP)."""
    return hmac.new(secret.encode("utf-8"), f"client|{request_host}".encode("utf-8"), hashlib.sha256).hexdigest()[:16]


def _parse_ts(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def parse_cutoff(value: str | None) -> datetime:
    parsed = _parse_ts(value or DEFAULT_CUTOFF)
    if parsed is None:
        raise RotationError(400, "cutoff must be an ISO-8601 timestamp")
    return parsed


# ── store (operator-only file, never served) ──────────────────────────────────

class RotationStore:
    """Atomic JSON file under the data dir. Holds nonces and hashes, never plaintext keys."""

    def __init__(self, path: Path):
        self.path = path

    def load(self) -> dict:
        if not self.path.exists():
            return {"version": 1, "batches": [], "records": {}}
        data = json.loads(self.path.read_text(encoding="utf-8"))
        data.setdefault("batches", [])
        data.setdefault("records", {})
        return data

    def save(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, sort_keys=True)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, self.path)


# ── classification ────────────────────────────────────────────────────────────

def rotated_since(ledger: Any, cutoff: datetime) -> set[str]:
    """Agent ids whose key was rotated by the admin endpoint on or after the cutoff
    (that endpoint issues 256-bit keys). Read from the audit ledger; never mutates it."""
    out: set[str] = set()
    try:
        entries = ledger.since(-1)
    except Exception:
        return out
    for entry in entries:
        if entry.get("component") != "provision" or entry.get("action") != "key_rotated":
            continue
        when = _parse_ts(entry.get("iso_time"))
        agent_id = (entry.get("detail") or {}).get("agent_id")
        if agent_id and when and when >= cutoff:
            out.add(str(agent_id))
    return out


def classify(agent: dict, cutoff: datetime, rotated_after_cutoff: set[str], records: dict) -> tuple[bool, str]:
    """Return (is_legacy_candidate, reason). Metadata only."""
    agent_id = str(agent.get("agent_id") or "")
    if not agent_id or not agent.get("key_hash"):
        return False, "no_key"
    existing = records.get(agent_id)
    if existing:
        return False, f"in_rotation:{existing.get('state')}"
    if agent.get("key_bits") == 256:
        return False, "stamped_256"
    prefix = str(agent.get("key_prefix") or "")
    if not LEGACY_PREFIX_RE.match(prefix):
        return False, "other_format"  # e.g. kassa_ keys (128-bit random), reported, not rotated here
    if agent_id in rotated_after_cutoff:
        return False, "rotated_after_cutoff"
    provisioned = _parse_ts(agent.get("provisioned"))
    if provisioned is not None and provisioned >= cutoff:
        return False, "issued_after_cutoff"
    return True, "legacy_format" if provisioned is not None else "legacy_format_no_date"


def build_plan(runtime: Any, store: RotationStore, cutoff: datetime, only: set[str] | None = None) -> dict:
    """Read-only plan. Contains agent ids, handles, statuses and dates; never hashes or prefixes.
    ``only`` restricts the plan to named agents (a pilot cohort, for example the operator's own)."""
    data = store.load()
    records = data["records"]
    after = rotated_since(runtime.audit.ledger if hasattr(runtime.audit, "ledger") else runtime.audit, cutoff)
    items: list[dict] = []
    skipped: dict[str, int] = {}
    for agent in runtime.registry:
        if not isinstance(agent, dict):
            continue
        if only is not None and agent.get("agent_id") not in only:
            skipped["not_selected"] = skipped.get("not_selected", 0) + 1
            continue
        ok, reason = classify(agent, cutoff, after, records)
        if not ok:
            skipped[reason] = skipped.get(reason, 0) + 1
            continue
        active = agent.get("status") == "active"
        items.append({
            "agent_id": agent.get("agent_id"),
            "handle": agent.get("handle"),
            "status": agent.get("status"),
            "provisioned": agent.get("provisioned"),
            "reason": reason,
            "action": "rotate" if active else "revoke_only",
        })
    retry = [aid for aid, rec in records.items()
             if rec.get("state") in OPEN_STATES and not rec.get("notice_queued")
             and (only is None or aid in only)]
    return {
        "cutoff": cutoff.isoformat(),
        "registry_total": len([a for a in runtime.registry if isinstance(a, dict)]),
        "candidates": items,
        "candidate_count": len(items),
        "rotate_count": sum(1 for i in items if i["action"] == "rotate"),
        "revoke_only_count": sum(1 for i in items if i["action"] == "revoke_only"),
        "skipped": skipped,
        "notices_to_retry": retry,
    }


# ── applying a swap ───────────────────────────────────────────────────────────

def _find_agent(runtime: Any, agent_id: str) -> dict | None:
    return next((a for a in runtime.registry if isinstance(a, dict) and a.get("agent_id") == agent_id), None)


def _swap_state(agent: dict | None, rec: dict) -> str:
    """Where the registry credential stands relative to a rotation record.

    ``pending``: still the old hash, a swap may be applied. ``done``: already the new hash.
    ``superseded``: anything else (reissued, revoked to empty, changed by hand) or the agent is
    gone (decommissioned). Only ``pending`` and ``done`` may be acted on."""
    if agent is None:
        return "superseded"
    current = agent.get("key_hash")
    if current == rec.get("new_key_hash"):
        return "done"
    if current == rec.get("old_key_hash"):
        return "pending"
    return "superseded"


def _supersede(rec: dict, now: datetime, reason: str = "credential_changed_elsewhere") -> None:
    """Stand down: erase nonce and claim code, record why. Never touches the registry."""
    _erase(rec)
    rec["state"] = SUPERSEDED
    rec["superseded_at"] = now.isoformat()
    rec["superseded_reason"] = reason


def _apply_swap(runtime: Any, agent: dict, rec: dict, secret: str, now: datetime) -> bool:
    """Revoke the old hash, install the new hash, bump the token epoch. Idempotent: a second call
    with the same record leaves the registry as it is. Does not persist; callers persist once.

    Returns True when the agent now holds (or already held) the staged new key, False when the
    agent's credential is neither the record's old nor new hash. In that case NOTHING is changed
    and the caller must mark the record superseded."""
    state_now = _swap_state(agent, rec)
    if state_now == "superseded":
        return False
    key = derive_key(secret, agent["agent_id"], rec["rotation_id"], rec["nonce"])
    if hash_key(key) != rec["new_key_hash"]:
        raise RotationError(500, "seal secret does not match the staged record; refusing to swap")
    if state_now == "done":
        return True
    runtime.revoke_key_digest(rec["old_key_hash"])
    agent["key_hash"] = rec["new_key_hash"]
    agent["key_prefix"] = key[:12] + "***"
    agent["key_bits"] = 256
    agent["key_issued_at"] = now.isoformat()
    agent["token_epoch"] = int(agent.get("token_epoch", 0)) + 1
    return True


def _erase(rec: dict) -> None:
    rec["nonce"] = None
    rec["claim_code_hash"] = None


# ── notices ───────────────────────────────────────────────────────────────────

def notice_for(mode: str, expires_at: datetime) -> tuple[str, str]:
    deadline = expires_at.strftime("%Y-%m-%d")
    if mode == "grace":
        return (
            f"Action required: replace your API key before {deadline}",
            (
                "Your agent API key was issued in an older, shorter format and must be replaced.\n"
                f"1. Call POST {CLAIM_PATH} with the header 'Authorization: Bearer <your current key>' "
                "and no body.\n"
                "2. The response shows your new 256-bit key once. Save it immediately; it cannot be shown again.\n"
                "3. Your current key stops working the moment you claim, and on "
                f"{deadline} regardless.\n"
                "This message never contains a key. If you did not make a claim and your key stops working, "
                "or the claim call fails, contact the operator for a reissue."
            ),
        )
    return (
        "Your old API key was retired; claim your new one",
        (
            "Your old API key was in an older, shorter format and has been retired.\n"
            "The operator will give you a one-time claim code through a channel outside this platform. "
            f"Then call POST {CLAIM_PATH} with JSON {{\"agent_id\": \"<your agent id>\", \"claim_code\": \"<code>\"}}. "
            "The response shows your new 256-bit key once; save it immediately.\n"
            f"The claim code expires {deadline}. If it fails or expires, contact the operator for a reissue."
        ),
    )


# ── operator actions ──────────────────────────────────────────────────────────

def execute(
    runtime: Any,
    store: RotationStore,
    plan: dict,
    *,
    mode: str,
    window_days: int,
    requested_by: str,
    now: datetime,
    notify: Callable[..., bool],
    only: set[str] | None = None,
) -> dict:
    """Stage (grace) or stage+swap (immediate) every candidate in ``plan``. Returns a result with
    claim codes (immediate mode only; the only time they exist in plaintext) and counts."""
    if mode not in ("grace", "immediate"):
        raise RotationError(400, "mode must be 'grace' or 'immediate'")
    if not 1 <= window_days <= MAX_WINDOW_DAYS:
        raise RotationError(400, f"window_days must be between 1 and {MAX_WINDOW_DAYS}")
    secret = require_seal_secret()

    with _store_lock:
        data = store.load()
        records = data["records"]
        batch_id = "krb-" + secrets.token_hex(5)
        expires_at = now + timedelta(days=window_days)
        claim_codes: dict[str, str] = {}
        staged: list[str] = []
        revoked_only: list[str] = []
        revoke_digests: list[str] = []

        for item in plan["candidates"]:
            agent = _find_agent(runtime, item["agent_id"])
            if agent is None or item["agent_id"] in records:
                continue  # raced with another operator call; idempotent
            old_hash = agent.get("key_hash", "")
            if not old_hash:
                continue
            rec: dict[str, Any] = {
                "agent_id": item["agent_id"],
                "batch_id": batch_id,
                "mode": mode,
                "requested_by": requested_by,
                "staged_at": now.isoformat(),
                "old_key_hash": old_hash,
                "notice_queued": False,
            }
            if agent.get("status") != "active":
                rec.update(state=REVOKED_INACTIVE, rotation_id=None, expires_at=None)
                records[item["agent_id"]] = rec
                revoke_digests.append(old_hash)
                revoked_only.append(item["agent_id"])
                continue
            rotation_id = "rot-" + secrets.token_hex(6)
            nonce = secrets.token_hex(16)
            key = derive_key(secret, item["agent_id"], rotation_id, nonce)
            rec.update(
                rotation_id=rotation_id,
                nonce=nonce,
                new_key_hash=hash_key(key),
                expires_at=expires_at.isoformat(),
                state=SWAPPED if mode == "immediate" else STAGED,
                claim_code_hash=None,
            )
            if mode == "immediate":
                code = "rc_" + secrets.token_urlsafe(24)
                rec["claim_code_hash"] = hash_key(code)
                claim_codes[item["agent_id"]] = code
            records[item["agent_id"]] = rec
            staged.append(item["agent_id"])

        data["batches"].append({
            "batch_id": batch_id, "mode": mode, "staged_at": now.isoformat(), "window_days": window_days,
            "requested_by": requested_by, "cutoff": plan["cutoff"],
            "staged": len(staged), "revoked_only": len(revoked_only),
        })
        # Records (with nonces) are durable BEFORE any credential changes, so a crash can never
        # leave a swapped agent with a key that cannot be derived again.
        store.save(data)

        for digest in revoke_digests:
            runtime.revoke_key_digest(digest)
        superseded: list[str] = []
        repaired = reconcile(runtime, data, secret, now, superseded)
        runtime.persist_registry()
        if superseded:
            store.save(data)

        # Notices: new batch plus any earlier ones that failed to queue.
        notice_failures: list[str] = []
        for agent_id, rec in records.items():
            if rec.get("state") not in OPEN_STATES or rec.get("notice_queued"):
                continue
            if only is not None and agent_id not in only:
                continue
            exp = _parse_ts(rec.get("expires_at")) or expires_at
            title, body = notice_for(rec["mode"], exp)
            rec["notice_queued"] = bool(notify(agent_id, kind="system", title=title, body=body,
                                                ref_type="key_rotation", ref_id=rec["rotation_id"]))
            if not rec["notice_queued"]:
                notice_failures.append(agent_id)
        store.save(data)

    return {
        "batch_id": batch_id,
        "mode": mode,
        "expires_at": expires_at.isoformat(),
        "staged": staged,
        "revoked_only": revoked_only,
        "swaps_repaired": repaired,
        "superseded": superseded,
        "notice_failures": notice_failures,
        "claim_codes": claim_codes,
    }


def reconcile(runtime: Any, data: dict, secret: str, now: datetime,
              superseded: list[str] | None = None) -> int:
    """Finish half-applied immediate swaps (crash between store write and registry write).
    A record whose agent now holds some other credential (reissued, revoked, decommissioned) is
    marked superseded instead; the registry is left alone. Their ids are appended to ``superseded``."""
    fixed = 0
    for agent_id, rec in data["records"].items():
        if rec.get("state") != SWAPPED or not rec.get("nonce"):
            continue
        agent = _find_agent(runtime, agent_id)
        verdict = _swap_state(agent, rec)
        if verdict == "pending":
            _apply_swap(runtime, agent, rec, secret, now)
            fixed += 1
        elif verdict == "superseded":
            _supersede(rec, now, "agent_removed" if agent is None else "credential_changed_elsewhere")
            if superseded is not None:
                superseded.append(agent_id)
    return fixed


def build_finalize_plan(store: RotationStore, now: datetime, include_unexpired: bool,
                        only: set[str] | None = None) -> dict:
    data = store.load()
    due = []
    for agent_id, rec in data["records"].items():
        if rec.get("state") not in OPEN_STATES or (only is not None and agent_id not in only):
            continue
        exp = _parse_ts(rec.get("expires_at"))
        if include_unexpired or exp is None or exp <= now:
            due.append({"agent_id": agent_id, "mode": rec.get("mode"), "state": rec.get("state"),
                        "expires_at": rec.get("expires_at")})
    return {"due": due, "due_count": len(due), "include_unexpired": include_unexpired}


def finalize(runtime: Any, store: RotationStore, plan: dict, *, now: datetime) -> dict:
    """Close unclaimed rotations: revoke any still-live old hash, install an unrecoverable new
    hash, erase nonce and claim code. The agent then needs an operator reissue
    (POST /api/provision/key). A record whose agent no longer holds the old or the staged hash
    (the operator already reissued, revoked or decommissioned it) is marked superseded and the
    registry is left alone, so finalize can never lock out a reissued agent."""
    secret = require_seal_secret()
    lapsed: list[str] = []
    superseded: list[str] = []
    with _store_lock:
        data = store.load()
        for item in plan["due"]:
            rec = data["records"].get(item["agent_id"])
            if not rec or rec.get("state") not in OPEN_STATES:
                continue
            agent = _find_agent(runtime, item["agent_id"])
            if _swap_state(agent, rec) == "superseded":
                _supersede(rec, now, "agent_removed" if agent is None else "credential_changed_elsewhere")
                superseded.append(item["agent_id"])
                continue
            _apply_swap(runtime, agent, rec, secret, now)  # no-op if already swapped
            _erase(rec)
            rec["state"] = LAPSED
            rec["lapsed_at"] = now.isoformat()
            lapsed.append(item["agent_id"])
        runtime.persist_registry()
        store.save(data)
    return {"lapsed": lapsed, "superseded": superseded}


def status(store: RotationStore) -> dict:
    """Operator summary. No nonces, hashes or claim codes."""
    data = store.load()
    counts: dict[str, int] = {}
    rows = []
    for agent_id, rec in sorted(data["records"].items()):
        counts[rec.get("state", "?")] = counts.get(rec.get("state", "?"), 0) + 1
        rows.append({k: rec.get(k) for k in (
            "agent_id", "state", "mode", "batch_id", "staged_at", "expires_at",
            "notice_queued", "claimed_at", "claim_via", "lapsed_at",
            "superseded_at", "superseded_reason")})
    return {"counts": counts, "records": rows, "batches": data["batches"]}


# ── agent-side claim ──────────────────────────────────────────────────────────

def claim(
    runtime: Any,
    store: RotationStore,
    *,
    bearer_key: str | None,
    agent_id: str | None,
    claim_code: str | None,
    now: datetime,
    client: str,
) -> tuple[dict, dict]:
    """Show the new key once. Returns (agent, {"api_key", "key_prefix"}). Every refusal raises the
    same RotationError(401) so the endpoint is not an oracle for agent ids, states or windows."""
    secret = require_seal_secret()
    refuse = RotationError(401, "Invalid or expired rotation claim")
    with _store_lock:
        data = store.load()
        rec: dict | None = None
        agent: dict | None = None
        via = ""
        if bearer_key:
            digest = hash_key(bearer_key)
            if digest in runtime.revoked_keys:
                raise refuse
            agent = next((a for a in runtime.registry if isinstance(a, dict)
                          and a.get("status") == "active"
                          and hmac.compare_digest(str(a.get("key_hash") or ""), digest)), None)
            if agent is not None:
                rec = data["records"].get(agent["agent_id"])
                if not rec or rec.get("state") != STAGED or rec.get("old_key_hash") != digest:
                    raise refuse
                via = "bearer"
        elif agent_id and claim_code:
            rec = data["records"].get(agent_id)
            agent = _find_agent(runtime, agent_id)
            expected = (rec or {}).get("claim_code_hash") or ""
            presented = hash_key(claim_code)
            if (not rec or agent is None or rec.get("state") not in OPEN_STATES or not expected
                    or not hmac.compare_digest(expected, presented)):
                raise refuse
            via = "code"
            if _swap_state(agent, rec) == "superseded":
                # Valid code, but the operator changed this agent's key another way (for example a
                # reissue). Never overwrite it: stand down, erase the code, refuse like any other miss.
                _supersede(rec, now)
                store.save(data)
                raise refuse
        if rec is None or agent is None or not rec.get("nonce"):
            raise refuse
        exp = _parse_ts(rec.get("expires_at"))
        if exp is None or now >= exp:
            raise refuse

        key = derive_key(secret, agent["agent_id"], rec["rotation_id"], rec["nonce"])
        if not _apply_swap(runtime, agent, rec, secret, now):
            _supersede(rec, now)
            store.save(data)
            raise refuse
        runtime.persist_registry()
        _erase(rec)
        rec.update(state=CLAIMED, claimed_at=now.isoformat(), claim_via=via, claim_client=client_tag(secret, client))
        store.save(data)
        return agent, {"api_key": key, "key_prefix": agent["key_prefix"], "rotation_id": rec["rotation_id"], "via": via}
