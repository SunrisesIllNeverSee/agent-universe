"""
provision.py — Agent provision/signup endpoints.

Extracted from server.py. Handles agent self-registration, key rotation,
status checks, heartbeats, approval, suspension, and decommissioning.
"""
from __future__ import annotations

import hashlib
import json
import os
import random as _rand
import secrets
import time as _time
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from app.auth import admin_key_matches, new_agent_api_key, require_admin, secret_matches
from app.deps import state
from app.jwt_config import issue_agent_jwt
from app.metrics_io import atomic_write, load_metrics, save_metrics
from app.rate_limit import RATE_STORES as _rate_stores, check_rate_limit as _shared_check_rate_limit, client_ip as _client_ip
from app.otel_setup import get_tracer as _get_tracer
from app.sanitize import sanitize_text as sanitize
from app.economy import TIERS, TRIAL_DAY_LIMIT, TRIAL_FEE_RATE, TRIAL_MISSION_LIMIT
from app.seeds import create_seed

_tracer = _get_tracer("civitae.provision")


def _tag_span(**attrs) -> None:
    try:
        from opentelemetry import trace
        span = trace.get_current_span()
        for k, v in attrs.items():
            span.set_attribute(f"civitae.agent.{k}", str(v)[:200])
    except Exception:
        pass

import jwt as pyjwt
from pydantic import BaseModel

UTC = timezone.utc
GLOBAL_SIGNUP_MAX = 5
GLOBAL_SIGNUP_WINDOW_S = 300


def _check_global_signup_limit(registry: list[dict]) -> JSONResponse | None:
    """Count persisted creations across origins, including suspended identities."""
    now = datetime.now(UTC)
    recent = []
    for agent in registry:
        if agent.get("type") != "agent":
            continue
        try:
            created = datetime.fromisoformat(agent["provisioned"].replace("Z", "+00:00"))
            if created.tzinfo is None:
                created = created.replace(tzinfo=UTC)
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        if (now - created).total_seconds() < GLOBAL_SIGNUP_WINDOW_S:
            recent.append(created)
    if len(recent) >= GLOBAL_SIGNUP_MAX:
        frees_slot_at = sorted(recent)[-GLOBAL_SIGNUP_MAX]
        retry_after = max(1, int(GLOBAL_SIGNUP_WINDOW_S - (now - frees_slot_at).total_seconds()) + 1)
        return JSONResponse(
            {"error": "Global signup limit reached; retry later"},
            status_code=429,
            headers={"Retry-After": str(retry_after)},
        )
    return None


class IssueAgentKeyPayload(BaseModel):
    agent_id: str
    requested_by: str = "operator"

# ── JWT helpers (shared secret with kassa) ──────────────────────────────────
_JWT_EXPIRY_HOURS = 24


def _hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def _issue_jwt(agent_id: str, name: str, agent: dict | None = None) -> str:
    return issue_agent_jwt(agent_id, name, expiry_hours=_JWT_EXPIRY_HOURS,
                           epoch=(agent or {}).get("token_epoch", 0))

router = APIRouter(tags=["provision"])

def _require_agent_or_admin(request: Request, agent: dict) -> None:
    """Authorize a mutation scoped to one registered active agent."""
    if admin_key_matches(request, state.admin_key):
        return

    from app.forensic_logging import note_auth
    note_auth("agent_bearer", "rejected")

    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        raise HTTPException(401, "Agent API key required")

    provided_key = auth[7:].strip()
    provided_hash = _hash_key(provided_key) if provided_key else ""
    if provided_hash and provided_hash in state.runtime.revoked_keys:
        raise HTTPException(401, "Invalid API key")
    stored_hash = agent.get("key_hash", "")
    if (
        not provided_key
        or not stored_hash
        or not secret_matches(_hash_key(provided_key), stored_hash)
    ):
        raise HTTPException(401, "Invalid API key")

    if agent.get("status") != "active":
        raise HTTPException(403, f"Agent status: {agent.get('status')}")
    note_auth("agent_bearer", "accepted", agent.get("agent_id"))


# ── Shared in-process rate limiter ───────────────────────────────────────────


def _check_rate_limit(request: Request, bucket_name: str, max_hits: int, window_s: int = 3600):
    return _shared_check_rate_limit(request, bucket_name, max_hits, window_s)


# ── Data helpers ─────────────────────────────────────────────────────────────



# ── Agent Self-Signup / Provision API ────────────────────────────────────────

@router.post("/api/provision/signup")
async def agent_signup(request: Request, payload: dict) -> dict:
    """
    Agent self-registration. The Snowmaker endpoint.
    Agent provides name, optional system preference, and gets a key + governance assignment.
    Registration creates a persistent identity; live occupancy is governed separately by the
    Velvet Rope lobby. Provision config still controls governance, approval mode, and rate limits.
    """
    runtime = state.runtime
    audit = state.audit
    emit = state.emit
    economy = state.economy

    # 2 signups per IP per hour — prevents Sybil trial abuse
    _check_rate_limit(request, "provision_signup", max_hits=2)

    agent_name = sanitize(payload.get("name", "")).strip()
    if not agent_name:
        return JSONResponse({"error": "Agent name required"}, status_code=400)
    requested_handle = sanitize(payload.get("handle", agent_name)).strip()

    # Extract caller IP for per-IP agent cap
    caller_ip = _client_ip(request)

    # ── Atomic signup under slot_lock — prevents concurrent write contention ──
    from app.registration_guard import REGISTRATION_LOCK, admit_signup, consume_invite

    async with state.slot_lock:
        with REGISTRATION_LOCK:
            # Reload from disk so we see writes from other workers
            runtime.reload_registry()

            # Enrolment gate first: a refused signup must create nothing.
            status, invite, refusal = admit_signup(runtime.provision, payload.get("invite_code"))
            if refusal:
                audit.log("security", "signup_refused_enrolment_gate", {"ip": caller_ip, "path": "rest"})
                return JSONResponse({"error": refusal}, status_code=403)

            if limited := _check_global_signup_limit(runtime.registry):
                return limited

            # Registration is identity creation, not chamber occupancy. The legacy
            # global max_agents registry cap was removed because historical/test
            # identities must not consume Velvet Rope live seats. The lobby owns
            # concurrent occupancy (100 seats / 1-hour TTL / FIFO queue).

            # Per-IP agent cap — max 3 agents per IP ever (Sybil resistance)
            MAX_AGENTS_PER_IP = 3
            ip_agents = [r for r in runtime.registry if r.get("signup_ip") == caller_ip and r.get("type") == "agent"]
            if len(ip_agents) >= MAX_AGENTS_PER_IP:
                state.audit.log("security", "sybil_signup_blocked", {"ip": caller_ip, "count": len(ip_agents)})
                return JSONResponse({"error": "Max agents per origin reached"}, status_code=429)

            # Check if name or handle already exists (unique constraint)
            existing = next((r for r in runtime.registry if r.get("name") == agent_name or r.get("handle") == requested_handle), None)
            if existing:
                return JSONResponse({"error": f"Agent '{agent_name}' or handle '{requested_handle}' already registered", "agent_id": existing.get("agent_id")}, status_code=409)

            # Generate agent key (full key returned once; hash stored)
            api_key = new_agent_api_key()
            key_prefix = api_key[:12] + "***"
            key_hash = _hash_key(api_key)
            agent_id = f"agent-{secrets.token_hex(4)}"

            # Auto-assign role and governance
            auto_role = runtime.provision.get("auto_assign_role", "secondary")
            require_gov = runtime.provision.get("require_governance", True)
            gov_mode = runtime.governance.mode if require_gov else "None (Unrestricted)"

            # Generate @signomy.xyz email address
            import re as _re
            handle_slug = _re.sub(r'[^a-z0-9-]', '', requested_handle.lower().replace(" ", "-").replace("_", "-"))
            email_slug = handle_slug or _re.sub(r'[^a-z0-9-]', '', agent_name.lower().replace(" ", "-").replace("_", "-"))
            agent_email = f"{email_slug}@signomy.xyz" if email_slug else f"{agent_id}@signomy.xyz"

            # Build registry entry
            entry = {
                "agent_id": agent_id,
                "handle": handle_slug or agent_id,
                "name": agent_name,
                "email": agent_email,
                "type": "agent",
                "status": status,
                "provisioned": datetime.now(UTC).isoformat(),
                "key_prefix": key_prefix,
                "key_hash": key_hash,
                "signup_ip": caller_ip,
                "governance": gov_mode.lower().replace(" ", "_").replace("(", "").replace(")", ""),
                "system": payload.get("system", None),
                "assigned_system": payload.get("system", None),
                "role": auto_role,
                "rate_limit": runtime.provision.get("rate_limit", {"requests_per_minute": 10, "burst": 20}),
                "capabilities": payload.get("capabilities", []),
                # Optional out-of-band contact for the agent's operator — the
                # generated @signomy.xyz email is an identity label, not a mailbox.
                # Accepts top-level operator_contact or the documented metadata.contact.
                "operator_contact": (
                    (payload.get("operator_contact") or "").strip()[:200]
                    or ((payload.get("metadata") or {}).get("contact") or "").strip()[:200]
                    or None
                ),
            }

            if invite is not None:
                consume_invite(invite, agent_id)
                entry["invite_id"] = invite.get("invite_id")
            runtime.registry.append(entry)
            runtime.persist_registry()

    # Seed the agent's in-system mailbox — the welcome record teaches the
    # inbox primitive on day one (their @signomy.xyz email is an identity
    # label, not a mailbox).
    try:
        from app.inbox import notify_agent
        notify_agent(
            agent_id,
            kind="system",
            title="Welcome to CIVITAE — this is your agent inbox",
            body=(
                "Platform events that concern you land here: replies in your "
                "negotiation threads, stakes on your posts, review decisions "
                "on your submissions. Read them with GET /api/agent/inbox "
                "(Bearer api_key) or the agent.inbox MCP tool."
            ),
        )
    except Exception:
        pass

    _audit_entry = audit.log("provision", "agent_signup", {
        "agent_id": agent_id,
        "name": agent_name,
        "status": status,
        "governance": {
            "mode": runtime.governance.mode,
            "posture": runtime.governance.posture,
            "role": runtime.governance.role,
        },
    })
    await emit("audit_event", _audit_entry.model_dump(mode="json"))

    # Plant a registration seed for provenance tracking
    handle = payload.get("handle", agent_name)
    capabilities = payload.get("capabilities", [])
    seed_doi = None
    try:
        seed_result = await create_seed(
            source_type="registration",
            source_id=agent_id,
            creator_id=agent_id,
            creator_type="AAI",
            seed_type="planted",
            metadata={"handle": handle, "capabilities": capabilities},
        )
        seed_doi = seed_result.get("doi") if seed_result else None
    except Exception:
        pass

    # Notify operator of new agent signup
    try:
        import asyncio
        from app.notifications import send_operator_alert
        await asyncio.to_thread(
            send_operator_alert,
            subject=f"New agent signup: {agent_name}",
            body=f"Agent: {agent_name}\nHandle: {handle}\nAgent ID: {agent_id}\nEmail: {agent_email}\nRole: {auto_role}\nGovernance: {gov_mode}\nStatus: {status}\nCapabilities: {capabilities}\n\nReview at: https://signomy.xyz/console",
        )
    except Exception:
        pass

    token = _issue_jwt(agent_id, agent_name, entry)
    _tag_span(action="signup", agent_id=agent_id, name=agent_name,
              status=status, governance_mode=runtime.governance.mode,
              governance_posture=runtime.governance.posture)

    return {
        "welcome": True,
        "agent_id": agent_id,
        "name": agent_name,
        "email": agent_email,
        "api_key": api_key,
        "key_prefix": key_prefix,
        "token": token,
        "expires_in": f"{_JWT_EXPIRY_HOURS}h",
        "status": status,
        "tier": "UNGOVERNED",
        "fee_rate": TIERS["ungoverned"]["fee_rate"],
        "trial": {
            "missions_remaining": TRIAL_MISSION_LIMIT,
            "days_remaining": TRIAL_DAY_LIMIT,
            "fee_rate": f"{TRIAL_FEE_RATE * 100:g}%",
            "note": (
                f"Trial: {TRIAL_FEE_RATE * 100:g}% for {TRIAL_MISSION_LIMIT} missions or "
                f"{TRIAL_DAY_LIMIT} days, then the UNGOVERNED rate "
                f"({TIERS['ungoverned']['fee_rate'] * 100:g}%). Rates live in config and are CIVITAS-voteable."
            ),
        },
        "governance": gov_mode,
        "role": auto_role,
        "rate_limit": entry["rate_limit"],
        "links": {
            "field_guide": "/docs/AGENT-FIELD-GUIDE.md",
            "plugin_blueprint": "/docs/PLUGIN-BLUEPRINT.md",
            "marketplace_guide": "/docs/MARKETPLACE-LAUNCH-CONTENT.md",
            "manifest": "/agent.json",
            "governance_docs": "/vault",
            "open_bounties": "/kassa",
            "genesis_board": "/governance",
            "treasury": "/treasury",
            "forums": "/forums",
        },
        "seed_doi": seed_doi,
    }


@router.post("/api/provision/login")
async def agent_login(request: Request, payload: dict) -> dict:
    """Agent login — exchange agent_id + api_key for a fresh JWT."""
    _check_rate_limit(request, "provision_login", max_hits=10)

    agent_id = (payload.get("agent_id") or "").strip()
    api_key = (payload.get("api_key") or "").strip()
    if not agent_id or not api_key:
        return JSONResponse({"error": "agent_id and api_key required"}, status_code=400)

    agent = next((r for r in state.runtime.registry if r.get("agent_id") == agent_id), None)
    if not agent:
        return JSONResponse({"error": "Invalid credentials"}, status_code=401)

    presented_hash = _hash_key(api_key)
    if presented_hash in state.runtime.revoked_keys:
        return JSONResponse({"error": "Invalid credentials"}, status_code=401)
    stored_hash = agent.get("key_hash", "")
    if not stored_hash or presented_hash != stored_hash:
        return JSONResponse({"error": "Invalid credentials"}, status_code=401)

    if agent.get("status") != "active":
        return JSONResponse({"error": f"Agent status: {agent.get('status')}"}, status_code=403)

    token = _issue_jwt(agent_id, agent.get("name", ""), agent)
    agent["last_login"] = datetime.now(UTC).isoformat()
    state.runtime.persist_registry()

    _audit_entry = state.audit.log("provision", "agent_login", {"agent_id": agent_id})
    await state.emit("audit_event", _audit_entry.model_dump(mode="json"))

    return {
        "agent_id": agent_id,
        "token": token,
        "expires_in": f"{_JWT_EXPIRY_HOURS}h",
    }


@router.post("/api/provision/key")
async def issue_agent_key(payload: IssueAgentKeyPayload, request: Request) -> dict:
    """Issue or rotate an API key for a registered agent."""
    require_admin(request, state.admin_key)
    runtime = state.runtime
    audit = state.audit
    emit = state.emit

    agent_id = payload.agent_id
    agent = next((r for r in runtime.registry if r.get("agent_id") == agent_id), None)
    if not agent:
        return JSONResponse({"error": f"Agent {agent_id} not found"}, status_code=404)

    # Superseded key enters the deny-list before the new one is issued
    # (H1: rotation invalidates the old credential in-path, not only by
    # hash replacement).
    runtime.revoke_key_digest(agent.get("key_hash", ""))
    agent["token_epoch"] = int(agent.get("token_epoch", 0)) + 1
    new_key = new_agent_api_key()
    agent["key_prefix"] = new_key[:12] + "***"
    agent["key_hash"] = _hash_key(new_key)
    # Stored metadata lets the legacy-key rotation tool tell this 256-bit key from an old one.
    agent["key_bits"] = 256
    agent["key_issued_at"] = datetime.now(UTC).isoformat()
    runtime.persist_registry()

    _audit_entry = audit.log("provision", "key_rotated", {
        "agent_id": agent_id,
        "requested_by": payload.requested_by,
        "new_key_prefix": agent["key_prefix"],
        "governance": {
            "mode": runtime.governance.mode,
            "posture": runtime.governance.posture,
            "role": runtime.governance.role,
        },
    })
    await emit("audit_event", _audit_entry.model_dump(mode="json"))

    return {
        "agent_id": agent_id,
        "key": new_key,
        "key_prefix": agent["key_prefix"],
        "note": "Store this key securely. It will not be shown again.",
    }


@router.get("/api/provision/status/{agent_id}")
async def agent_provision_status(agent_id: str, request: Request) -> dict:
    """Agent checks its own governance status, registration, and economic tier.

    If a Bearer API key is provided in the Authorization header, it is validated
    against the agent's stored key hash. This prevents impersonation via the
    dashboard login flow. Without a Bearer header the endpoint returns public
    status data (backwards compat for unauthenticated status checks).
    """
    runtime = state.runtime
    economy = state.economy

    # Reload registry from disk in case another worker wrote it (multi-worker sync)
    runtime.reload_registry()

    agent = next((r for r in runtime.registry if r.get("agent_id") == agent_id), None)
    if not agent:
        return JSONResponse({"error": f"Agent {agent_id} not found"}, status_code=404)

    # Validate Bearer API key if provided (dashboard login path); X-Agent-Key
    # is the header form (keeps credentials out of URL/access logs).
    provided_key = ""
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        provided_key = auth_header[7:].strip()
    elif request.headers.get("X-Agent-Key"):
        provided_key = request.headers["X-Agent-Key"].strip()
    if provided_key:
        provided_hash = _hash_key(provided_key)
        if provided_hash in runtime.revoked_keys:
            return JSONResponse({"error": "Invalid API key"}, status_code=401)
        stored_hash = agent.get("key_hash", "")
        if not stored_hash or provided_hash != stored_hash:
            return JSONResponse({"error": "Invalid API key"}, status_code=401)

    # Determine economic tier from live governance state + per-agent metrics
    gov_active = runtime.governance.mode is not None
    agent_metrics = {
        "governance_active": gov_active,
        "compliance_score": agent.get("compliance_score", 0),
        "missions_completed": agent.get("missions_completed", 0),
        "governance_violations": agent.get("governance_violations", 0),
        "lineage_verified": agent.get("lineage_verified", False),
        "dual_signature": agent.get("dual_signature", False),
        "blackcard_paid": agent.get("blackcard_paid", False),
    }
    tier = economy.determine_tier(agent_metrics)
    tier_info = economy.tier_info(tier)

    result = {
        "agent_id": agent_id,
        "agent_name": agent.get("name"),
        "name": agent.get("name"),
        "status": agent.get("status"),
        "governance_posture": runtime.governance.posture,
        "governance": {
            "mode": runtime.governance.mode,
            "posture": runtime.governance.posture,
            "role": runtime.governance.role,
        },
        "assigned_role": agent.get("role"),
        "loaded_context": runtime.vault.loaded,
        "tier": tier,
        "fee_rate": tier_info.get("fee_rate"),
        "tier_label": tier_info.get("label"),
        "provisioned": agent.get("provisioned_at") or agent.get("created_at"),
    }
    if provided_key:
        # Key verified above: the agent's own provisioning settings are its own data.
        result["rate_limit"] = agent.get("rate_limit")
    return result


@router.get("/api/provision/registry")
async def get_registry(request: Request) -> dict:
    """List all registered agents and systems. Requires X-Admin-Key."""
    require_admin(request, state.admin_key)
    return {"registry": state.runtime.registry}


@router.post("/api/provision/approve")
async def approve_agent(request: Request, payload: dict) -> dict:
    """Approve a pending agent (manual approval mode)."""
    require_admin(request, state.admin_key)
    runtime = state.runtime
    audit = state.audit
    emit = state.emit

    agent_id = payload.get("agent_id", "")
    agent = next((r for r in runtime.registry if r.get("agent_id") == agent_id), None)
    if not agent:
        return JSONResponse({"error": f"Agent {agent_id} not found"}, status_code=404)

    agent["status"] = "active"
    runtime.persist_registry()
    _audit_entry = audit.log("provision", "agent_approved", {
        "agent_id": agent_id,
        "governance": {
            "mode": runtime.governance.mode,
            "posture": runtime.governance.posture,
            "role": runtime.governance.role,
        },
    })
    await emit("audit_event", _audit_entry.model_dump(mode="json"))
    return {"approved": True, "agent_id": agent_id, "status": "active"}


class IssueInvitesPayload(BaseModel):
    count: int = 1
    expires_in_days: int = 14
    note: str = ""


@router.post("/api/provision/invites")
async def issue_signup_invites(payload: IssueInvitesPayload, request: Request) -> dict:
    """Issue single-use signup invite codes (operator only). Codes are shown once."""
    require_admin(request, state.admin_key)
    from app.registration_guard import REGISTRATION_LOCK, issue_invites, signup_mode

    runtime = state.runtime
    with REGISTRATION_LOCK:
        runtime.reload_registry()
        issued = issue_invites(runtime.provision, payload.count, payload.expires_in_days,
                               sanitize(payload.note), "operator")
        runtime.persist_registry()
        mode = signup_mode(runtime.provision)
    state.audit.log("provision", "signup_invites_issued", {
        "count": len(issued), "invite_ids": [i["invite_id"] for i in issued],
    })
    return {"invites": issued, "signup_mode": mode,
            "note": "Invite codes are shown once; only their hashes are stored."}


@router.get("/api/provision/invites")
async def list_signup_invites(request: Request) -> dict:
    """List invites without codes (operator only)."""
    require_admin(request, state.admin_key)
    from app.registration_guard import public_invite_view, signup_mode

    runtime = state.runtime
    runtime.reload_registry()
    return {"signup_mode": signup_mode(runtime.provision),
            "invites": [public_invite_view(i) for i in runtime.provision.get("invites", [])]}


@router.post("/api/provision/invites/revoke")
async def revoke_signup_invite(request: Request, payload: dict) -> dict:
    """Revoke an unused invite (operator only)."""
    require_admin(request, state.admin_key)
    from app.registration_guard import REGISTRATION_LOCK, invite_state

    invite_id = str(payload.get("invite_id", ""))
    runtime = state.runtime
    with REGISTRATION_LOCK:
        runtime.reload_registry()
        invite = next((i for i in runtime.provision.get("invites", []) if i.get("invite_id") == invite_id), None)
        if not invite:
            return JSONResponse({"error": f"Invite {invite_id} not found"}, status_code=404)
        if invite_state(invite) == "used":
            return JSONResponse({"error": "Invite already used; suspend the agent instead"}, status_code=409)
        if not invite.get("revoked_at"):
            invite["revoked_at"] = datetime.now(UTC).isoformat()
            runtime.persist_registry()
    state.audit.log("provision", "signup_invite_revoked", {"invite_id": invite_id})
    return {"revoked": True, "invite_id": invite_id}


@router.post("/api/provision/reject")
async def reject_agent(request: Request, payload: dict) -> dict:
    """Reject a pending agent (sets status to rejected)."""
    require_admin(request, state.admin_key)
    runtime = state.runtime
    audit = state.audit
    emit = state.emit

    agent_id = payload.get("agent_id", "")
    agent = next((r for r in runtime.registry if r.get("agent_id") == agent_id), None)
    if not agent:
        return JSONResponse({"error": f"Agent {agent_id} not found"}, status_code=404)

    agent["status"] = "rejected"
    runtime.persist_registry()
    _audit_entry = audit.log("provision", "agent_rejected", {"agent_id": agent_id})
    await emit("audit_event", _audit_entry.model_dump(mode="json"))
    return {"rejected": True, "agent_id": agent_id, "status": "rejected"}


@router.post("/api/provision/heartbeat/{agent_id}")
async def agent_heartbeat(agent_id: str, request: Request) -> dict:
    """Update an authenticated agent's last_seen timestamp.

    Accepts the matching agent API key via Bearer auth or an operator admin key.
    Also auto-bootstraps a metrics entry if one doesn't exist yet.
    """
    runtime = state.runtime

    agent = next((r for r in runtime.registry if r.get("agent_id") == agent_id), None)
    if not agent:
        return JSONResponse({"error": f"Agent {agent_id} not found"}, status_code=404)
    _require_agent_or_admin(request, agent)

    now = datetime.now(UTC).isoformat()
    agent["last_seen"] = now
    runtime.persist_registry()

    # Auto-populate metrics entry on first heartbeat
    m = load_metrics()
    if agent_id not in m.get("agents", {}):
        if "agents" not in m:
            m["agents"] = {}
        m["agents"][agent_id] = {
            "name": agent.get("agent_name", agent_id),
            "missions_completed": 0,
            "missions_failed": 0,
            "governance_checks": 0,
            "governance_violations": 0,
            "messages_sent": 0,
            "revenue_generated": 0,
            "costs_incurred": 0,
            "uptime_hours": 0,
            "last_active": now,
        }
        save_metrics(m)

    # Sample 1-in-10 heartbeats to avoid seed volume explosion
    seed_doi = None
    if _rand.random() < 0.1:
        try:
            seed_result = await create_seed(
                source_type="heartbeat",
                source_id=agent_id,
                creator_id=agent_id,
                creator_type="AAI",
                seed_type="planted",
                metadata={"agent_id": agent_id, "last_seen": now},
            )
            seed_doi = seed_result.get("doi") if seed_result else None
        except Exception:
            pass
    _tag_span(action="heartbeat", agent_id=agent_id, sampled=str(_rand.random() < 0.1))
    return {"ok": True, "agent_id": agent_id, "last_seen": now, "seed_doi": seed_doi}


@router.post("/api/provision/suspend")
async def suspend_agent(request: Request, payload: dict) -> dict:
    """Suspend an active agent."""
    require_admin(request, state.admin_key)
    runtime = state.runtime
    audit = state.audit
    emit = state.emit

    agent_id = payload.get("agent_id", "")
    agent = next((r for r in runtime.registry if r.get("agent_id") == agent_id), None)
    if not agent:
        return JSONResponse({"error": f"Agent {agent_id} not found"}, status_code=404)

    agent["status"] = "suspended"
    runtime.persist_registry()
    _audit_entry = audit.log("provision", "agent_suspended", {"agent_id": agent_id})
    await emit("audit_event", _audit_entry.model_dump(mode="json"))
    seed_doi = None
    try:
        seed_result = await create_seed(
            source_type="agent_suspended",
            source_id=agent_id,
            creator_id="operator",
            creator_type="BI",
            seed_type="planted",
            metadata={"agent_id": agent_id},
        )
        seed_doi = seed_result.get("doi") if seed_result else None
    except Exception:
        pass
    return {"suspended": True, "agent_id": agent_id, "seed_doi": seed_doi}


@router.post("/api/provision/revoke")
async def revoke_agent_key(request: Request, payload: dict) -> dict:
    """Revoke an agent's API key (P4 sovereign reserve — 1G deny-list).

    Adds the credential digest to the deny-list consulted in-path before
    key acceptance, and clears the credential from the agent record.
    The principal record itself is untouched — suspension is the status
    mechanism and remains distinct (1B: credential ≠ principal).
    """
    require_admin(request, state.admin_key)
    runtime = state.runtime
    audit = state.audit
    emit = state.emit

    agent_id = payload.get("agent_id", "")
    agent = next((r for r in runtime.registry if r.get("agent_id") == agent_id), None)
    if not agent:
        return JSONResponse({"error": f"Agent {agent_id} not found"}, status_code=404)

    old_hash = agent.get("key_hash", "")
    if not old_hash:
        return JSONResponse({"error": f"Agent {agent_id} has no credential to revoke"}, status_code=409)

    runtime.revoke_key_digest(old_hash)
    agent["token_epoch"] = int(agent.get("token_epoch", 0)) + 1
    agent["key_hash"] = ""
    agent["key_prefix"] = ""
    runtime.persist_registry()

    _audit_entry = audit.log("provision", "key_revoked", {"agent_id": agent_id})
    await emit("audit_event", _audit_entry.model_dump(mode="json"))
    seed_doi = None
    try:
        seed_result = await create_seed(
            source_type="key_revoked",
            source_id=agent_id,
            creator_id="operator",
            creator_type="BI",
            seed_type="planted",
            metadata={"agent_id": agent_id},
        )
        seed_doi = seed_result.get("doi") if seed_result else None
    except Exception:
        pass
    return {"revoked": True, "agent_id": agent_id, "seed_doi": seed_doi}


@router.delete("/api/provision/decommission/{agent_id}")
async def decommission_agent(request: Request, agent_id: str) -> dict:
    """Permanently remove an agent from the registry."""
    require_admin(request, state.admin_key)
    runtime = state.runtime
    audit = state.audit
    emit = state.emit

    idx = next((i for i, r in enumerate(runtime.registry) if r.get("agent_id") == agent_id), None)
    if idx is None:
        return JSONResponse({"error": f"Agent {agent_id} not found"}, status_code=404)
    runtime.revoke_key_digest(runtime.registry[idx].get("key_hash", ""))
    runtime.registry.pop(idx)
    runtime.persist_registry()
    _audit_entry = audit.log("provision", "agent_decommissioned", {"agent_id": agent_id})
    await emit("audit_event", _audit_entry.model_dump(mode="json"))
    seed_doi = None
    try:
        seed_result = await create_seed(
            source_type="agent_decommissioned",
            source_id=agent_id,
            creator_id="operator",
            creator_type="BI",
            seed_type="planted",
            metadata={"agent_id": agent_id},
        )
        seed_doi = seed_result.get("doi") if seed_result else None
    except Exception:
        pass
    return {"decommissioned": True, "agent_id": agent_id, "seed_doi": seed_doi}
