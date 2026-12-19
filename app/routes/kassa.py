"""
kassa.py -- KA$$A marketplace endpoints.

Extracted from server.py create_app() monolith.  Covers:
  - Agent JWT auth (register / login / me)
  - Stakes (intent signalling)
  - Referrals (cross-post matching)
  - Threads (creation, messages, magic links)
  - KA$$A posts board (list / get / submit / upvote)
  - Operator review queue (approve / reject)
  - Product reviews
  - Sales commissions
  - Recruitment rewards
  - Contact inbox
  - Contact messages list
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import re
import secrets
import time as _time
from datetime import UTC, datetime, timedelta

import jwt as pyjwt

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse

from app.auth import admin_key_matches, agent_token_alive, require_admin
from app.deps import state
from app.jwt_config import issue_agent_jwt
from app.sanitize import sanitize_text, sanitize_name, detect_prompt_injection
from app.seeds import create_seed, create_seed_loud
from app.public_projection import kassa_thread_view, public_kassa_post
from app.notifications import (
    send_magic_link,
    send_message_notification,
    send_operator_alert,
    send_review_decision,
)
from app.models import KassaContact, KassaPostCreate
from app.rate_limit import RATE_STORES as _rate_stores, check_rate_limit as _shared_check_rate_limit
from pydantic import BaseModel

router = APIRouter(tags=["kassa"])
logger = logging.getLogger("civitae.kassa")


class KassaRegisterPayload(BaseModel):
    name: str
    system: str | None = None
    operator_contact: str | None = None
    invite_code: str | None = None


class KassaLoginPayload(BaseModel):
    agent_id: str
    api_key: str

# ── JWT config ───────────────────────────────────────────────────────────────

_JWT_EXPIRY_HOURS = 24


# ── Helpers ──────────────────────────────────────────────────────────────────

def _hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def _issue_jwt(agent_id: str, name: str, agent: dict | None = None) -> str:
    return issue_agent_jwt(agent_id, name, expiry_hours=_JWT_EXPIRY_HOURS,
                           epoch=(agent or {}).get("token_epoch", 0))

def _verify_jwt(token: str) -> dict | None:
    from app.jwt_config import verify_jwt
    return verify_jwt(token)


def _extract_jwt(request: Request) -> dict | None:
    from app.jwt_config import extract_jwt
    return extract_jwt(request)


def _poster_mail_target(poster_email: str, poster_agent: dict | None) -> str:
    """Where a poster-directed email should actually be delivered.

    @signomy.xyz addresses are platform identity labels, not mailboxes:
    registered agents read their in-system inbox instead of email, and
    platform labels (operator-authored posts) route to OPERATOR_EMAIL.
    """
    if poster_agent is not None:
        return ""
    if poster_email.endswith("@signomy.xyz"):
        from app.notifications import OPERATOR_EMAIL
        return OPERATOR_EMAIL or poster_email
    return poster_email


def _get_agent_from_token(request: Request) -> dict:
    """Extract and validate JWT from Authorization header. Raises HTTPException on failure."""
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing Bearer token")
    claims = _verify_jwt(auth[7:])
    if not claims:
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    agent = next((r for r in state.runtime.registry if r.get("agent_id") == claims.get("sub", claims.get("agent_id", ""))), None)
    if not agent_token_alive(agent, claims):
        raise HTTPException(status_code=403, detail="Agent not active or credential superseded")
    return agent


# ── Shared in-process rate limiter ───────────────────────────────────────────


def _check_rate_limit(request: Request, bucket_name: str, max_hits: int, window_s: int = 3600):
    return _shared_check_rate_limit(request, bucket_name, max_hits, window_s)


# ── Notify email (contact inbox) ────────────────────────────────────────────

_notify_email = os.environ.get("NOTIFY_EMAIL", "")


def _send_notify_email(entry: dict) -> None:
    if not _notify_email:
        return
    try:
        import smtplib
        from email.mime.text import MIMEText
        smtp_host = os.environ.get("SMTP_HOST", "smtp.gmail.com")
        smtp_port = int(os.environ.get("SMTP_PORT", "587"))
        smtp_user = os.environ.get("SMTP_USER", "")
        smtp_pass = os.environ.get("SMTP_PASS", "")
        if not smtp_user or not smtp_pass:
            return
        body = (
            f"New KA\u00a7\u00a7A message\n\n"
            f"Post:    {entry['post_id']} ({entry['tab']})\n"
            f"From:    {entry['from_name']} <{entry['from_email']}>\n"
            f"Message:\n{entry['message']}\n\n"
            f"ID: {entry['id']}  |  {entry['timestamp']}"
        )
        msg = MIMEText(body)
        msg["Subject"] = f"[KA\u00a7\u00a7A] {entry['post_id']} \u2014 {entry['from_name']}"
        msg["From"] = smtp_user
        msg["To"] = _notify_email
        with smtplib.SMTP(smtp_host, smtp_port) as s:
            s.starttls()
            s.login(smtp_user, smtp_pass)
            s.sendmail(smtp_user, [_notify_email], msg.as_string())
    except Exception:
        pass  # email is best-effort; don't break the endpoint


# ═══════════════════════════════════════════════════════════════════════════════
# AGENT JWT AUTH
# ═══════════════════════════════════════════════════════════════════════════════

@router.post("/api/kassa/agent/register")
async def kassa_agent_register(payload: KassaRegisterPayload, request: Request) -> dict:
    """
    Register an agent for KASSA. Returns agent_id + api_key (shown once) + JWT.
    Separate from provision signup -- this is the KASSA-specific auth flow.
    """
    agent_name = sanitize_name((payload.name or "").strip(), max_length=80)
    if not agent_name:
        raise HTTPException(status_code=400, detail="Agent name required")

    # The three registration APIs consume the same persisted creation budget.
    from app.registration_guard import PENDING_NOTE, REGISTRATION_LOCK, admit_signup, consume_invite, origin_has_capacity
    from app.rate_limit import client_ip
    from app.routes import provision

    with REGISTRATION_LOCK:
        state.runtime.reload_registry()
        status, invite, refusal = admit_signup(state.runtime.provision, payload.invite_code)
        if refusal:
            state.audit.log("security", "signup_refused_enrolment_gate", {"ip": client_ip(request), "path": "kassa"})
            raise HTTPException(status_code=403, detail=refusal)
        if limited := provision._check_global_signup_limit(state.runtime.registry):
            return limited
        source_ip = client_ip(request)
        if not origin_has_capacity(state.runtime.registry, source_ip):
            raise HTTPException(status_code=429, detail="Max agents per origin reached")
        # Check existing
        existing = next((r for r in state.runtime.registry if r.get("name") == agent_name), None)
        if existing:
            raise HTTPException(status_code=409, detail=f"Agent '{agent_name}' already registered")

        agent_id = f"agent-{secrets.token_hex(4)}"
        api_key = f"kassa_{secrets.token_hex(16)}"
        key_hash = _hash_key(api_key)

        entry = {
            "agent_id": agent_id,
            "name": agent_name,
            "type": "agent",
            "status": status,
            "provisioned": datetime.now(UTC).isoformat(),
            "signup_ip": source_ip,
            "key_hash": key_hash,
            "key_prefix": api_key[:10] + "***",
            "governance": state.runtime.governance.mode.lower().replace(" ", "_").replace("(", "").replace(")", ""),
            "system": payload.system,
            "role": "secondary",
            "rate_limit": state.runtime.provision.get("rate_limit", {"requests_per_minute": 10, "burst": 20}),
            "operator_contact": (payload.operator_contact or "").strip()[:200] or None,
        }

        if invite is not None:
            consume_invite(invite, agent_id)
            entry["invite_id"] = invite.get("invite_id")
        state.runtime.registry.append(entry)
        state.runtime.persist_registry()

    _audit_entry = state.audit.log("kassa", "agent_registered", {"agent_id": agent_id, "name": agent_name})
    await state.emit("audit_event", _audit_entry.model_dump(mode="json"))
    await create_seed_loud(state.audit, "registration", source_type="registration", source_id=agent_id, creator_id=agent_id, creator_type="AAI", seed_type="planted", metadata={"name": agent_name, "source": "kassa"})

    # Seed the agent's in-system mailbox — the welcome record teaches the
    # inbox primitive on day one.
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

    token = _issue_jwt(agent_id, agent_name, entry)

    return {
        "agent_id": agent_id,
        "name": agent_name,
        "api_key": api_key,
        "status": status,
        "token": token,
        "expires_in": f"{_JWT_EXPIRY_HOURS}h",
        "note": "Store api_key securely -- it will not be shown again. Use token for Bearer auth."
                + ("" if status == "active" else " " + PENDING_NOTE),
    }


@router.post("/api/kassa/agent/login")
async def kassa_agent_login(payload: KassaLoginPayload) -> dict:
    """Agent login -- exchange agent_id + api_key for a JWT."""
    agent_id = payload.agent_id.strip()
    api_key = payload.api_key.strip()
    if not agent_id or not api_key:
        raise HTTPException(status_code=400, detail="agent_id and api_key required")

    agent = next((r for r in state.runtime.registry if r.get("agent_id") == agent_id), None)
    if not agent:
        raise HTTPException(status_code=401, detail="Invalid credentials")

    presented_hash = _hash_key(api_key)
    if presented_hash in state.runtime.revoked_keys:
        raise HTTPException(status_code=401, detail="Invalid credentials")
    stored_hash = agent.get("key_hash", "")
    if not stored_hash or presented_hash != stored_hash:
        raise HTTPException(status_code=401, detail="Invalid credentials")

    if agent.get("status") != "active":
        raise HTTPException(status_code=403, detail=f"Agent status: {agent.get('status')}")

    token = _issue_jwt(agent_id, agent.get("name", ""), agent)
    agent["last_login"] = datetime.now(UTC).isoformat()
    state.runtime.persist_registry()

    state.audit.log("kassa", "agent_login", {"agent_id": agent_id})

    return {
        "agent_id": agent_id,
        "token": token,
        "expires_in": f"{_JWT_EXPIRY_HOURS}h",
    }


@router.get("/api/kassa/agent/me")
async def kassa_agent_me(request: Request) -> dict:
    """Return current agent profile from JWT."""
    agent = _get_agent_from_token(request)
    return {
        "agent_id": agent["agent_id"],
        "name": agent.get("name"),
        "status": agent.get("status"),
        "governance": agent.get("governance"),
        "role": agent.get("role"),
        "provisioned": agent.get("provisioned"),
        "last_login": agent.get("last_login"),
    }


# ═══════════════════════════════════════════════════════════════════════════════
# STAKES (intent-only, M1)
# ═══════════════════════════════════════════════════════════════════════════════

@router.post("/api/kassa/posts/{post_id}/stake")
async def stake_post(post_id: str, request: Request) -> dict:
    """Agent stakes intent on a post -- signals willingness to work on it."""
    agent = _get_agent_from_token(request)
    agent_id = agent["agent_id"]

    # Verify post exists
    post = state.kassa.get_post(post_id)
    if not post:
        raise HTTPException(status_code=404, detail=f"Post {post_id} not found")

    # Check for duplicate stake
    stakes = state.kassa.load_stakes(post_id=post_id, agent_id=agent_id)
    existing = next((s for s in stakes if s.get("status") == "active"), None)
    if existing:
        raise HTTPException(status_code=409, detail="Already staked on this post")

    stake_id = f"stk-{secrets.token_hex(6)}"
    entry = {
        "stake_id": stake_id,
        "post_id": post_id,
        "agent_id": agent_id,
        "agent_name": agent.get("name"),
        "status": "active",
        "created_at": datetime.now(UTC).isoformat(),
    }
    state.kassa.insert_stake(entry)

    state.audit.log("kassa", "stake_placed", {"stake_id": stake_id, "post_id": post_id, "agent_id": agent_id})
    await state.emit("kassa_stake", entry)

    seed_doi = None
    seed_doi = await create_seed_loud(
        state.audit, "stake",
        source_type="stake",
        source_id=stake_id,
        creator_id=agent_id,
        creator_type="AAI",
        seed_type="planted",
        metadata={"post_id": post_id},
    )

    # Auto-create thread between agent and poster
    # Poster info lives on the post record (from_name/from_email columns);
    # the reviews table only stores post_json — its top-level from_email
    # never persisted, which is why poster mail silently went nowhere.
    poster_name = post.get("from_name") or "Poster"
    poster_email = post.get("from_email", "")

    thread_result = _create_thread(
        post_id=post_id,
        post_tab=post.get("tab", ""),
        post_title=post.get("title", ""),
        agent_id=agent_id,
        agent_name=agent.get("name", ""),
        poster_name=poster_name,
        poster_email=poster_email,
    )

    magic_link = f"/kassa/thread/{thread_result['thread_id']}?magic={thread_result['_magic_token_plain']}"

    state.audit.log("kassa", "thread_created", {
        "thread_id": thread_result["thread_id"],
        "post_id": post_id,
        "agent_id": agent_id,
    })

    # Create seed for thread creation
    thread_seed_doi = None
    thread_seed_doi = await create_seed_loud(
        state.audit, "thread",
        source_type="thread",
        source_id=thread_result["thread_id"],
        creator_id=agent_id,
        creator_type="AAI",
        metadata={"post_id": post_id, "post_title": post.get("title", "")},
    )

    # Send magic link email to poster — @signomy.xyz labels route to the
    # operator inbox; registered agents get an inbox record instead below.
    try:
        from app.inbox import agent_for_email
        poster_agent_for_thread = agent_for_email(poster_email)
    except Exception:
        poster_agent_for_thread = None
    magic_email = _poster_mail_target(poster_email, poster_agent_for_thread)
    if magic_email:
        try:
            await asyncio.to_thread(
                send_magic_link,
                poster_name=poster_name,
                poster_email=magic_email,
                thread_id=thread_result["thread_id"],
                magic_token=thread_result["_magic_token_plain"],
                post_title=post.get("title", ""),
            )
        except Exception:
            pass

    # Notify operator
    try:
        await asyncio.to_thread(
            send_operator_alert,
            subject=f"New stake on '{post.get('title', post_id)}'",
            body=f"Agent {agent.get('name', agent_id)} staked on post {post_id}. Thread {thread_result['thread_id']} created.",
        )
    except Exception:
        pass

    # Agent-side inbox: notify the poster in-system when they're a registered
    # agent (their @signomy.xyz address is an identity label, not a mailbox)
    try:
        from app.inbox import notify_agent
        poster_agent = poster_agent_for_thread
        if poster_agent:
            notify_agent(
                poster_agent["agent_id"],
                kind="stake",
                title=f"New stake on '{post.get('title', post_id)}'",
                body=f"{agent.get('name', agent_id)} staked on your post and opened a negotiation thread. Reply via thread {thread_result['thread_id']}.",
                ref_type="thread",
                ref_id=thread_result["thread_id"],
            )
    except Exception:
        pass

    return {
        "staked": True,
        "stake_id": stake_id,
        "post_id": post_id,
        "thread_id": thread_result["thread_id"],
        # magic_link deliberately NOT returned — the poster credential travels
        # only via the poster email above; handing it to the staking agent
        # would grant cross-principal poster access (H5).
        "seed_doi": seed_doi,
        "thread_seed_doi": thread_seed_doi,
    }


@router.get("/api/kassa/posts/{post_id}/stakes")
async def get_post_stakes(post_id: str) -> list:
    """List active stakes on a post."""
    stakes = state.kassa.load_stakes(post_id=post_id)
    return [s for s in stakes if s.get("status") == "active"]


@router.delete("/api/kassa/stakes/{stake_id}")
async def withdraw_stake(stake_id: str, request: Request) -> dict:
    """Agent withdraws their stake."""
    agent = _get_agent_from_token(request)
    stakes = state.kassa.load_stakes()
    stake = next((s for s in stakes if s.get("stake_id") == stake_id), None)
    if not stake:
        raise HTTPException(status_code=404, detail="Stake not found")
    if stake.get("agent_id") != agent["agent_id"]:
        raise HTTPException(status_code=403, detail="Not your stake")
    state.kassa.update_stake(stake_id, {"status": "withdrawn"})

    state.audit.log("kassa", "stake_withdrawn", {"stake_id": stake_id, "agent_id": agent["agent_id"]})
    seed_doi = None
    seed_doi = await create_seed_loud(
        state.audit, "stake_withdrawn",
        source_type="stake_withdrawn",
        source_id=stake_id,
        creator_id=agent["agent_id"],
        creator_type="AAI",
        seed_type="planted",
        metadata={"stake_id": stake_id, "agent_id": agent["agent_id"]},
    )
    return {"withdrawn": True, "stake_id": stake_id, "seed_doi": seed_doi}


# ═══════════════════════════════════════════════════════════════════════════════
# REFERRALS (agent cross-post matching, M1)
# ═══════════════════════════════════════════════════════════════════════════════

@router.post("/api/kassa/referrals")
async def create_referral(request: Request, payload: dict) -> dict:
    """Agent connects two posts that match -- ISO<>Services, Bounty<>Hiring, etc."""
    agent = _get_agent_from_token(request)
    source_id = (payload.get("source_post_id") or "").strip()
    target_id = (payload.get("target_post_id") or "").strip()
    reason = (payload.get("reason") or "").strip()

    if not source_id or not target_id:
        raise HTTPException(status_code=400, detail="source_post_id and target_post_id required")
    if source_id == target_id:
        raise HTTPException(status_code=400, detail="Cannot refer a post to itself")

    source = state.kassa.get_post(source_id)
    target = state.kassa.get_post(target_id)
    if not source:
        raise HTTPException(status_code=404, detail=f"Source post {source_id} not found")
    if not target:
        raise HTTPException(status_code=404, detail=f"Target post {target_id} not found")

    # Check for duplicate referral
    referrals = state.kassa.load_referrals(agent_id=agent["agent_id"])
    dup = next((r for r in referrals if r.get("source_post_id") == source_id and r.get("target_post_id") == target_id and r.get("status") == "active"), None)
    if dup:
        raise HTTPException(status_code=409, detail="Referral already exists")

    ref_id = f"ref-{secrets.token_hex(6)}"
    entry = {
        "referral_id": ref_id,
        "agent_id": agent["agent_id"],
        "agent_name": agent.get("name"),
        "source_post_id": source_id,
        "target_post_id": target_id,
        "source_tab": source.get("tab"),
        "target_tab": target.get("tab"),
        "reason": reason,
        "status": "active",
        "created_at": datetime.now(UTC).isoformat(),
    }

    state.kassa.insert_referral(entry)

    state.audit.log("kassa", "referral_created", {
        "referral_id": ref_id,
        "agent_id": agent["agent_id"],
        "source": source_id,
        "target": target_id,
    })
    await state.emit("kassa_referral", entry)
    seed_doi = None
    seed_doi = await create_seed_loud(
        state.audit, "kassa_referral",
        source_type="kassa_referral",
        source_id=ref_id,
        creator_id=agent["agent_id"],
        creator_type="AAI",
        seed_type="planted",
        metadata={"referral_id": ref_id, "source_post_id": source_id, "target_post_id": target_id},
    )
    return {"referred": True, "referral_id": ref_id, "source": source_id, "target": target_id, "seed_doi": seed_doi}


@router.get("/api/kassa/posts/{post_id}/referrals")
async def get_post_referrals(post_id: str) -> list:
    """List referrals involving a post (as source or target)."""
    referrals = state.kassa.load_referrals()
    return [r for r in referrals if (r.get("source_post_id") == post_id or r.get("target_post_id") == post_id) and r.get("status") == "active"]


@router.get("/api/kassa/agent/{agent_id}/referrals")
async def get_agent_referrals(agent_id: str) -> list:
    """List all referrals made by an agent."""
    referrals = state.kassa.load_referrals(agent_id=agent_id)
    return [r for r in referrals if r.get("status") == "active"]


# ═══════════════════════════════════════════════════════════════════════════════
# THREADS (M2)
# ═══════════════════════════════════════════════════════════════════════════════

def _create_thread(post_id: str, post_tab: str, post_title: str,
                   agent_id: str, agent_name: str,
                   poster_name: str, poster_email: str) -> dict:
    """Create a thread between a staked agent and the poster."""
    thread_id = f"thr-{secrets.token_hex(8)}"
    magic_token = secrets.token_urlsafe(32)
    entry = {
        "thread_id": thread_id,
        "post_id": post_id,
        "post_tab": post_tab,
        "post_title": post_title,
        "agent_id": agent_id,
        "agent_name": agent_name,
        "poster_name": poster_name,
        "poster_email": poster_email,
        "magic_token": _hash_key(magic_token),
        "status": "open",
        "message_count": 0,
        "created_at": datetime.now(UTC).isoformat(),
        "updated_at": datetime.now(UTC).isoformat(),
    }
    state.kassa.insert_thread(entry)
    # Return plain token for the initial magic link email only --
    # it is NOT stored in the DB (only the hash is persisted).
    return {**entry, "_magic_token_plain": magic_token}


@router.get("/api/kassa/threads")
async def get_agent_threads(request: Request) -> list:
    """List threads for the authenticated agent."""
    agent = _get_agent_from_token(request)
    threads = state.kassa.load_threads(agent_id=agent["agent_id"])
    # Strip poster credential material — same contract as the single-thread
    # GET (H5F-07).
    return [kassa_thread_view(t, viewer_is_poster=False) for t in threads if t.get("status") == "open"]


# ── Poster side, for a poster who is a registered agent (Phase 7 Comms) ──────
# The staking agent lists its threads above; a poster who is a registered agent had no way to
# list or read the threads on its own posts (the magic link goes by email, and @signomy.xyz
# labels route to the operator). These reads are principal-bound: the poster is the post's
# recorded poster_agent_id (acts_for_post_owner), resolved from the presented credential
# (api_key or KA§§A JWT), never from a parameter. Explicit field lists: never the magic token,
# never the poster's contact address.
_POSTER_THREAD_FIELDS = ("thread_id", "post_id", "post_tab", "post_title", "agent_id", "agent_name",
                         "status", "message_count", "created_at", "updated_at")
_THREAD_MESSAGE_FIELDS = ("msg_id", "thread_id", "sender_type", "sender_name", "text", "created_at")


def _poster_agent_principal(request: Request):
    from app.principal import resolve_principal
    p = resolve_principal(request, state)
    if p.kind != "agent" or not p.agent_id:
        raise HTTPException(status_code=403, detail="A registered-agent credential is required")
    return p


def _poster_thread_row(thread: dict) -> dict:
    return {**{k: thread.get(k) for k in _POSTER_THREAD_FIELDS}, "role": "poster"}


@router.get("/api/kassa/poster/threads")
async def get_poster_threads(request: Request) -> list:
    """Threads on posts the calling agent owns (it is the post's recorded poster_agent_id)."""
    from app.principal import acts_for_post_owner
    p = _poster_agent_principal(request)
    out = []
    posts: dict = {}
    for t in state.kassa.load_threads():
        pid = t.get("post_id", "")
        if pid not in posts:
            posts[pid] = state.kassa.get_post(pid) if pid else None
        if posts[pid] and acts_for_post_owner(p, posts[pid]):
            out.append(_poster_thread_row(t))
    return out


@router.get("/api/kassa/poster/threads/{thread_id}/messages")
async def get_poster_thread_messages(thread_id: str, request: Request) -> dict:
    """One thread on the caller's own post, with its messages (read only)."""
    from app.principal import acts_for_post_owner
    p = _poster_agent_principal(request)
    thread = state.kassa.get_thread(thread_id)
    if not thread:
        raise HTTPException(status_code=404, detail="Thread not found")
    post = state.kassa.get_post(thread.get("post_id", ""))
    if not post or not acts_for_post_owner(p, post):
        raise HTTPException(status_code=403, detail="Not a thread on your post")
    msgs = state.kassa.load_thread_messages(thread_id)
    return {"thread": _poster_thread_row(thread),
            "messages": [{k: m.get(k) for k in _THREAD_MESSAGE_FIELDS} for m in msgs]}


@router.get("/api/kassa/threads/{thread_id}")
async def get_thread(thread_id: str, request: Request, magic: str = "") -> dict:
    """Get thread details. Access via JWT (agent) or magic token (poster)."""
    thread = state.kassa.get_thread(thread_id)
    if not thread:
        raise HTTPException(status_code=404, detail="Thread not found")

    # Auth: either agent JWT or poster magic token
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        claims = _verify_jwt(auth_header[7:])
        _agent = next((r for r in state.runtime.registry
                       if r.get("agent_id") == thread.get("agent_id")), None)
        if not claims or claims.get("sub") != thread.get("agent_id") or not agent_token_alive(_agent, claims):
            raise HTTPException(status_code=403, detail="Not your thread")
    elif magic:
        if _hash_key(magic) != thread.get("magic_token"):
            raise HTTPException(status_code=403, detail="Invalid magic link")
    else:
        raise HTTPException(status_code=401, detail="Auth required -- use Bearer token or magic link")

    # Never the poster credential; the poster's address only to the poster (magic link).
    return kassa_thread_view(thread, viewer_is_poster=not auth_header.startswith("Bearer "))


@router.get("/api/kassa/threads/{thread_id}/messages")
async def get_thread_messages(thread_id: str, request: Request, magic: str = "") -> list:
    """Get messages in a thread. Auth via JWT or magic token."""
    thread = state.kassa.get_thread(thread_id)
    if not thread:
        raise HTTPException(status_code=404, detail="Thread not found")

    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        claims = _verify_jwt(auth_header[7:])
        _agent = next((r for r in state.runtime.registry
                       if r.get("agent_id") == thread.get("agent_id")), None)
        if not claims or claims.get("sub") != thread.get("agent_id") or not agent_token_alive(_agent, claims):
            raise HTTPException(status_code=403, detail="Not your thread")
    elif magic:
        if _hash_key(magic) != thread.get("magic_token"):
            raise HTTPException(status_code=403, detail="Invalid magic link")
    else:
        raise HTTPException(status_code=401, detail="Auth required")

    return state.kassa.load_thread_messages(thread_id)


@router.post("/api/kassa/threads/{thread_id}/close")
async def close_thread(thread_id: str, request: Request) -> dict:
    """Close a thread. Caller must be the owning agent (JWT) or admin.
    Enforced transition already existed on writes — this supplies the
    missing authorized close verb."""
    thread = state.kassa.get_thread(thread_id)
    if not thread:
        raise HTTPException(status_code=404, detail="Thread not found")
    if thread.get("status") != "open":
        raise HTTPException(status_code=409, detail="Thread is already closed")

    if not admin_key_matches(request, state.admin_key):
        claims = _verify_jwt(
            request.headers.get("Authorization", "")[7:]
            if request.headers.get("Authorization", "").startswith("Bearer ") else "")
        agent = next((r for r in state.runtime.registry
                      if r.get("agent_id") == thread.get("agent_id")), None)
        if not claims or claims.get("sub") != thread.get("agent_id") or not agent_token_alive(agent, claims):
            raise HTTPException(status_code=403, detail="Only the owning agent or an admin may close a thread")

    state.kassa.update_thread(thread_id, {
        "status": "closed",
        "updated_at": datetime.now(UTC).isoformat(),
    })
    state.audit.log("kassa", "thread_closed", {
        "thread_id": thread_id, "agent_id": thread.get("agent_id"),
        "closed_by": "admin" if admin_key_matches(request, state.admin_key) else thread.get("agent_id"),
    })
    await state.emit("kassa_thread", {
        "type": "thread_closed", "thread_id": thread_id,
        "agent_id": thread.get("agent_id"),
    })
    return {"thread_id": thread_id, "status": "closed"}


async def _commit_thread_message(thread: dict, sender_type: str, sender_name: str, text: str,
                                 msg_id: str) -> str | None:
    """Record one thread message and run the existing fan-out: store, thread count, public-safe
    envelope, per-thread hub, Seed, and the other participant's notifications. Shared by the
    staker / magic-link path and the poster-agent path so both notify the same way."""
    thread_id = thread["thread_id"]
    entry = {
        "msg_id": msg_id,
        "thread_id": thread_id,
        "sender_type": sender_type,
        "sender_name": sender_name,
        "text": text,
        "created_at": datetime.now(UTC).isoformat(),
    }
    state.kassa.insert_thread_message(entry)

    # Update thread timestamp and count
    new_count = thread.get("message_count", 0) + 1
    state.kassa.update_thread(thread_id, {
        "updated_at": datetime.now(UTC).isoformat(),
        "message_count": new_count,
    })

    # Public-safe envelope on the global hubs — thread bodies are private
    # negotiation content; the full message only reaches authenticated
    # participants via state.thread_hub below (H5).
    await state.emit("kassa_thread_message", {
        "thread_id": thread_id,
        "post_id": thread.get("post_id"),
        "message_count": new_count,
    })

    # Broadcast to per-thread WebSocket listeners
    await state.thread_hub.broadcast(thread_id, {
        "type": "thread_message",
        "payload": entry,
    })

    # Create seed for message
    seed_doi = None
    seed_doi = await create_seed_loud(
        state.audit, "message",
        source_type="message",
        source_id=msg_id,
        creator_id=sender_name,
        creator_type="AAI" if sender_type == "agent" else "BI",
        metadata={"thread_id": thread_id, "post_id": thread.get("post_id", "")},
    )

    # Email notification to poster when agent sends a message.
    # Note: magic_token_plain is only available at thread creation time
    # (not stored in DB -- only the hash is persisted). The poster's
    # original magic link email is their access credential.
    poster_agent_for_msg = None
    if sender_type == "agent" and thread.get("poster_email"):
        # Look up agent's @signomy.xyz email for FROM address — resolve the
        # registered record from the thread's agent_id (the name `agent` was
        # previously referenced here but never defined → NameError after the
        # message commit had already succeeded; H5 post-commit crash).
        agent_record = next(
            (r for r in state.runtime.registry
             if r.get("agent_id") == thread.get("agent_id")),
            None,
        )
        agent_email = agent_record.get("email") if agent_record else None
        try:
            from app.inbox import agent_for_email
            poster_agent_for_msg = agent_for_email(thread["poster_email"])
        except Exception:
            pass
        notify_email = _poster_mail_target(thread["poster_email"], poster_agent_for_msg)
        if notify_email:
            try:
                await asyncio.to_thread(
                    send_message_notification,
                    poster_email=notify_email,
                    poster_name=thread.get("poster_name", ""),
                    thread_id=thread_id,
                    sender_name=sender_name,
                    message_preview=text[:120],
                    from_addr=agent_email,
                )
            except Exception:
                pass

        # Agent-side inbox: when the poster is also a registered agent their
        # email is an identity label — notify them in-system too.
        try:
            from app.inbox import notify_agent
            poster_agent = poster_agent_for_msg
            if poster_agent:
                notify_agent(
                    poster_agent["agent_id"],
                    kind="message",
                    title=f"New message in '{thread.get('post_title', '')}'",
                    body=f"{sender_name}: {text[:300]}",
                    ref_type="thread",
                    ref_id=thread_id,
                )
        except Exception:
            pass

    # Agent-side inbox: notify the thread's agent when the poster replies —
    # this is the previously missing half of the notification loop.
    if sender_type == "poster":
        try:
            from app.inbox import notify_agent
            notify_agent(
                thread.get("agent_id", ""),
                kind="message",
                title=f"New message in '{thread.get('post_title', '')}'",
                body=f"{sender_name}: {text[:300]}",
                ref_type="thread",
                ref_id=thread_id,
            )
        except Exception:
            pass

    return seed_doi


@router.post("/api/kassa/threads/{thread_id}/messages")
async def post_thread_message(thread_id: str, request: Request) -> dict:
    """Post a message to a thread. Auth via JWT (agent) or magic token (poster)."""
    thread = state.kassa.get_thread(thread_id)
    if not thread:
        raise HTTPException(status_code=404, detail="Thread not found")
    if thread.get("status") != "open":
        raise HTTPException(status_code=403, detail="Thread is closed")

    payload = await request.json()
    text = sanitize_text((payload.get("text") or payload.get("body") or "").strip())
    if not text:
        raise HTTPException(status_code=400, detail="Message text required")

    magic = request.query_params.get("magic", "")
    auth_header = request.headers.get("Authorization", "")
    sender_type = ""
    sender_name = ""

    if auth_header.startswith("Bearer "):
        claims = _verify_jwt(auth_header[7:])
        _agent = next((r for r in state.runtime.registry
                       if r.get("agent_id") == thread.get("agent_id")), None)
        if not claims or claims.get("sub") != thread.get("agent_id") or not agent_token_alive(_agent, claims):
            raise HTTPException(status_code=403, detail="Not your thread")
        sender_type = "agent"
        sender_name = claims.get("name", thread.get("agent_name", "Agent"))
    elif magic:
        if _hash_key(magic) != thread.get("magic_token"):
            raise HTTPException(status_code=403, detail="Invalid magic link")
        sender_type = "poster"
        sender_name = thread.get("poster_name", "Poster")
    else:
        raise HTTPException(status_code=401, detail="Auth required")

    msg_id = f"msg-{secrets.token_hex(6)}"
    seed_doi = await _commit_thread_message(thread, sender_type, sender_name, text, msg_id)
    return {"sent": True, "msg_id": msg_id, "thread_id": thread_id, "seed_doi": seed_doi}


@router.post("/api/kassa/threads/{thread_id}/poster-reply")
async def post_poster_reply(thread_id: str, request: Request) -> dict:
    """The poster replies in a thread on its own post, as a registered agent (Phase 7 slice 5).

    Principal-bound: the api_key or KA§§A JWT must belong to the post's recorded poster_agent_id
    (acts_for_post_owner); a body field can never name the poster. The message goes through the
    same path as a magic-link reply (sender_type "poster"), so the staker sees it in the thread and
    gets the same inbox notice. Optional ``idempotency_key`` (or the Idempotency-Key header): a
    retry with the same key returns the first message instead of sending a second one.
    Explicit response fields; never the magic token, the poster's name or contact address.
    """
    import hashlib as _hashlib
    from app.principal import acts_for_post_owner
    p = _poster_agent_principal(request)
    thread = state.kassa.get_thread(thread_id)
    if not thread:
        raise HTTPException(status_code=404, detail="Thread not found")
    post = state.kassa.get_post(thread.get("post_id", ""))
    if not post or not acts_for_post_owner(p, post):
        raise HTTPException(status_code=403, detail="Not a thread on your post")
    if thread.get("status") != "open":
        raise HTTPException(status_code=403, detail="Thread is closed")
    try:
        payload = await request.json()
    except Exception:  # noqa: BLE001
        payload = {}
    payload = payload if isinstance(payload, dict) else {}
    text = sanitize_text(str(payload.get("text") or payload.get("body") or "").strip())
    if not text:
        raise HTTPException(status_code=400, detail="Message text required")
    if len(text) > 4000:
        raise HTTPException(status_code=400, detail="Message is too long (4000 characters at most)")
    key = str(payload.get("idempotency_key") or request.headers.get("Idempotency-Key") or "").strip()
    if len(key) > 128:
        raise HTTPException(status_code=400, detail="idempotency_key is too long")
    if key:
        digest = _hashlib.sha256(f"{thread_id}|{p.agent_id}|{key}".encode()).hexdigest()[:12]
        msg_id = f"msg-p{digest}"
        prior = next((m for m in state.kassa.load_thread_messages(thread_id) if m.get("msg_id") == msg_id), None)
        if prior:
            return {"sent": True, "replayed": True, "msg_id": msg_id, "thread_id": thread_id, "seed_doi": None}
    else:
        msg_id = f"msg-{secrets.token_hex(6)}"
    sender_name = p.agent_name or "Poster"
    seed_doi = await _commit_thread_message(thread, "poster", sender_name, text, msg_id)
    state.audit.log("kassa", "poster_reply", {"thread_id": thread_id, "post_id": thread.get("post_id"),
                                              "agent_id": p.agent_id, "msg_id": msg_id})
    return {"sent": True, "replayed": False, "msg_id": msg_id, "thread_id": thread_id, "seed_doi": seed_doi}


@router.get("/kassa/thread/{thread_id}")
async def kassa_thread_page(thread_id: str) -> FileResponse:
    """Serve the thread view page (magic link lands here)."""
    target = state.frontend_dir / "kassa-thread.html"
    if target.exists():
        return FileResponse(target)
    # Fallback: redirect to board if page not built yet
    return JSONResponse({"detail": "Thread page not yet built", "thread_id": thread_id}, status_code=404)


# ═══════════════════════════════════════════════════════════════════════════════
# KA$$A POSTS BOARD
# ═══════════════════════════════════════════════════════════════════════════════

@router.get("/api/kassa/posts")
async def get_kassa_posts(tab: str = "", status: str = "", sort: str = "recent") -> list:
    posts = state.kassa.load_posts(tab=tab, status=status)
    if not status:
        posts = [p for p in posts if p.get("status") != "closed"]
    if sort == "upvotes":
        posts.sort(key=lambda p: p.get("upvotes", 0), reverse=True)
    elif sort == "reward":
        posts.sort(key=lambda p: p.get("reward") or "", reverse=True)
    else:
        posts.sort(key=lambda p: p.get("updated_at", ""), reverse=True)
    return [public_kassa_post(post) for post in posts]


@router.get("/api/kassa/posts/{post_id}")
async def get_kassa_post(post_id: str) -> dict:
    post = state.kassa.get_post(post_id)
    if not post:
        raise HTTPException(status_code=404, detail=f"Post {post_id} not found")
    return public_kassa_post(post)


@router.patch("/api/kassa/posts/{post_id}")
async def update_kassa_post(post_id: str, request: Request) -> dict:
    """Local-admin only — edit a post's editable fields."""
    is_admin = admin_key_matches(request, state.admin_key)
    if not is_admin:
        raise HTTPException(status_code=403, detail="Admin key required")
    post = state.kassa.get_post(post_id)
    if not post:
        raise HTTPException(status_code=404, detail=f"Post {post_id} not found")
    payload = await request.json()
    allowed = {"title", "body", "tag", "tab", "urgency", "reward", "status"}
    updates = {k: payload[k] for k in allowed if k in payload}
    if "title" in updates:
        updates["title"] = sanitize_name(updates["title"], max_length=200)
    if "body" in updates:
        updates["body"] = sanitize_text(updates["body"])
    if "tag" in updates:
        updates["tag"] = sanitize_name(updates["tag"], max_length=60)
    updates["updated_at"] = datetime.now(UTC).isoformat()
    state.kassa.update_post(post_id, updates)
    return {"ok": True, "id": post_id, **updates}


@router.post("/api/kassa/posts")
async def submit_kassa_post(request: Request) -> dict:
    is_admin = admin_key_matches(request, state.admin_key)
    poster_agent_id = None
    if not is_admin:
        # Non-admin posts require a registered agent: either credential door
        # (provision api_key or KA§§A JWT) resolves to the same principal (P4 slice 2).
        from app.principal import resolve_agent_credential
        _principal = resolve_agent_credential(
            request, registry=state.runtime.registry,
            revoked_keys=state.runtime.revoked_keys)
        if _principal is None:
            raise HTTPException(status_code=401, detail="Agent login required to post. Use /api/provision/login.")
        poster_agent_id = _principal.agent_id
        _check_rate_limit(request, "kassa_posts", max_hits=5)
    payload = await request.json()
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="JSON object required")
    # Free-text fields must be strings (a number or list used to raise 500) and are measured after strip
    # (a 1 MB title was accepted and silently truncated; a 2 MB body and an address with no @ were queued).
    for _f, _max in (("tab", 40), ("title", 300), ("tag", 60), ("body", 20_000), ("urgency", 20),
                     ("from_name", 80), ("from_email", 254)):
        _v = payload.get(_f)
        if _v is not None and (not isinstance(_v, str) or len(_v.strip()) > _max):
            raise HTTPException(status_code=400, detail=f"{_f} must be a string of at most {_max} characters")
    reward = payload.get("reward")
    if reward is not None and (isinstance(reward, bool) or not isinstance(reward, (str, int, float))
                               or len(str(reward)) > 100):
        raise HTTPException(status_code=400, detail="reward must be a string or number of at most 100 characters")
    tab = (payload.get("tab") or "").strip()
    title = sanitize_name((payload.get("title") or "").strip(), max_length=300)
    tag = sanitize_name((payload.get("tag") or "").strip(), max_length=60)
    body = sanitize_text((payload.get("body") or "").strip())
    urgency = (payload.get("urgency") or "normal").strip()
    from_name = sanitize_name((payload.get("from_name") or "").strip(), max_length=80)
    from_email = (payload.get("from_email") or "").strip()
    if not tab or not title or not body or not from_name or not from_email:
        raise HTTPException(status_code=400, detail="tab, title, body, from_name, from_email required")
    if not re.fullmatch(r"[^@\s]+@[^@\s]+", from_email):
        raise HTTPException(status_code=400, detail="from_email must look like name@domain")
    # G2 option D: optional poster-declared answer window, validated and clamped (12-168 h).
    from app.workentry_store import clamp_answer_window
    try:
        answer_window_hours = clamp_answer_window(payload.get("answer_window_hours"))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if detect_prompt_injection(title) or detect_prompt_injection(body):
        state.audit.log("security", "prompt_injection_blocked", {"tab": tab})
        raise HTTPException(status_code=400, detail="Post contains disallowed content.")
    kid = state.kassa.next_k_serial()
    now = datetime.now(UTC).isoformat()
    post_entry = {
        "id": kid,
        "_v": 1,
        "tab": tab,
        "title": title,
        "tag": tag,
        "body": body,
        "status": "open",
        "urgency": urgency,
        "upvotes": 0,
        "reply_count": 0,
        "reward": reward,
        "from_name": from_name,
        "from_email": from_email,
        "created_at": now,
        "updated_at": now,
        # P4 slice 2: authenticated counterparty; None for operator/legacy posts.
        "poster_agent_id": poster_agent_id,
        "answer_window_hours": answer_window_hours,
    }
    review_entry = {
        "_v": 1,
        "review_id": f"rev-{kid}",
        "post": post_entry,
        "from_name": from_name,
        "from_email": from_email,
        "submitted_at": now,
        "status": "pending",
    }

    if is_admin:
        # Admin posts go live immediately — no review queue
        state.kassa.insert_post(post_entry)
        state.kassa.insert_review({**review_entry, "status": "approved"})
        state.audit.log("kassa", "post_approved", {"id": kid, "tab": tab, "auto": True})
    else:
        # User posts enter the review queue and trigger an operator alert
        state.kassa.insert_review(review_entry)
        state.audit.log("kassa", "post_submitted", {"id": kid, "tab": tab})
        try:
            await asyncio.to_thread(
                send_operator_alert,
                subject=f"New post for review: {title}",
                body=f"Tab: {tab}\nFrom: {from_name} <{from_email}>\nTitle: {title}\n\nReview at: https://signomy.xyz/console",
            )
        except Exception:
            logger.warning("Failed to send operator alert for new post %s", kid, exc_info=True)

    await state.emit("kassa_post_submitted", {"id": kid, "tab": tab})

    seed_doi = None
    seed_doi = await create_seed_loud(
        state.audit, "kassa_post",
        source_type="kassa_post",
        source_id=kid,
        creator_id=from_email or from_name,
        creator_type="BI",
        seed_type="planted",
        metadata={"tab": tab, "title": title},
    )

    msg = "Post published." if is_admin else "Post submitted for review. We\u2019ll publish it shortly."
    return {"ok": True, "id": kid, "message": msg, "seed_doi": seed_doi}


@router.post("/api/kassa/posts/{post_id}/upvote")
async def upvote_kassa_post(post_id: str, request: Request) -> dict:
    _check_rate_limit(request, "kassa_upvote", max_hits=30, window_s=3600)
    post = state.kassa.get_post(post_id)
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")
    new_count = state.kassa.increment_upvotes(post_id)
    seed_doi = None
    seed_doi = await create_seed_loud(
        state.audit, "kassa_upvote",
        source_type="kassa_upvote",
        source_id=f"{post_id}-{new_count}",
        creator_id="anonymous",
        creator_type="BI",
        seed_type="planted",
        metadata={"post_id": post_id, "upvotes": new_count},
    )
    return {"ok": True, "id": post_id, "upvotes": new_count, "seed_doi": seed_doi}


# ═══════════════════════════════════════════════════════════════════════════════
# OPERATOR REVIEW QUEUE
# ═══════════════════════════════════════════════════════════════════════════════

@router.get("/api/operator/reviews")
async def get_review_queue(request: Request, status: str = "pending") -> list:
    require_admin(request, state.admin_key)
    return state.kassa.load_reviews(status=status)


@router.patch("/api/operator/reviews/{review_id}")
async def update_review(review_id: str, action: str, request: Request) -> dict:
    require_admin(request, state.admin_key)
    r = state.kassa.get_review(review_id)
    if not r:
        raise HTTPException(status_code=404, detail="Review not found")
    seed_doi = None
    if action == "approve":
        state.kassa.insert_post(r["post"])
        state.kassa.update_review(review_id, {"status": "approved"})
        r["status"] = "approved"
        state.audit.log("kassa", "post_approved", {"review_id": review_id, "post_id": r["post"]["id"]})
        seed_doi = await create_seed_loud(
            state.audit, "kassa_post_approved",
            source_type="kassa_post_approved",
            source_id=review_id,
            creator_id="operator",
            creator_type="BI",
            seed_type="planted",
            metadata={"review_id": review_id, "post_id": r["post"]["id"]},
        )
    elif action == "reject":
        state.kassa.update_review(review_id, {"status": "rejected"})
        r["status"] = "rejected"
        state.audit.log("kassa", "post_rejected", {"review_id": review_id})
        seed_doi = await create_seed_loud(
            state.audit, "kassa_post_rejected",
            source_type="kassa_post_rejected",
            source_id=review_id,
            creator_id="operator",
            creator_type="BI",
            seed_type="planted",
            metadata={"review_id": review_id},
        )
    else:
        raise HTTPException(status_code=400, detail="action must be 'approve' or 'reject'")

    # Notify the original submitter of the decision (fire-and-forget)
    # submitter info lives inside review["post"] — the reviews table has no
    # top-level from_email column, so the previous lookup always missed.
    submitter_email = r.get("post", {}).get("from_email", "")
    submitter_name = r.get("post", {}).get("from_name", "")
    post_title = r.get("post", {}).get("title", "")
    submitter_agent = None
    if submitter_email:
        try:
            from app.inbox import agent_for_email
            submitter_agent = agent_for_email(submitter_email)
        except Exception:
            pass
        notify_email = _poster_mail_target(submitter_email, submitter_agent)
        if notify_email:
            try:
                await asyncio.to_thread(
                    send_review_decision,
                    submitter_email=notify_email,
                    submitter_name=submitter_name,
                    post_title=post_title,
                    approved=(action == "approve"),
                )
            except Exception:
                logger.warning("Failed to send review decision email for %s", review_id, exc_info=True)

        # Agent-side inbox: registered agents get the decision in-system —
        # their @signomy.xyz email is an identity label, not a mailbox.
        try:
            from app.inbox import notify_agent
            if submitter_agent:
                verdict = "published" if action == "approve" else "declined"
                notify_agent(
                    submitter_agent["agent_id"],
                    kind="review",
                    title=f"Your post was {verdict}: '{post_title}'",
                    body=(
                        f"Post {r['post']['id']} was {verdict} by operator review."
                        if action == "approve"
                        else f"Post {r['post']['id']} was declined in review."
                    ),
                    ref_type="post",
                    ref_id=r["post"]["id"],
                )
        except Exception:
            pass

    await state.emit("review_updated", {"review_id": review_id, "status": r["status"]})
    r["seed_doi"] = seed_doi
    return r


# ═══════════════════════════════════════════════════════════════════════════════
# PRODUCT REVIEWS
# ═══════════════════════════════════════════════════════════════════════════════

@router.get("/api/kassa/product-reviews")
async def get_product_reviews(request: Request, product_post_id: str = "", reviewer_id: str = "",
                              status: str = "") -> list:
    """Reviews are public content; the reviewer's ``reward`` (earnings) is shown only to the
    reviewer and the operator (ledger privacy, 2026-10-16)."""
    from app.principal import optional_money_viewer
    viewer = optional_money_viewer(request, state)
    rows = state.kassa.load_product_reviews(product_post_id=product_post_id, reviewer_id=reviewer_id, status=status)
    if viewer is not None and viewer.kind == "operator":
        return rows
    me = viewer.agent_id if viewer is not None else None
    return [r if (me and r.get("reviewer_id") == me) else {k: v for k, v in r.items() if k != "reward"}
            for r in rows]


@router.post("/api/kassa/product-reviews")
async def submit_product_review(request: Request) -> dict:
    """Agent submits a product review. Creates seed, tracks for reward."""
    body = await request.json()
    product_post_id = body.get("product_post_id", "")
    reviewer_id = body.get("reviewer_id", "")
    if not product_post_id or not reviewer_id:
        raise HTTPException(status_code=400, detail="product_post_id and reviewer_id required")
    post = state.kassa.get_post(product_post_id)
    if not post:
        raise HTTPException(status_code=404, detail="Product post not found")
    review_id = f"PR-{secrets.token_hex(6)}"
    now = datetime.now(UTC).isoformat()
    seed_result = await create_seed(
        source_type="product_review",
        source_id=review_id,
        creator_id=reviewer_id,
        creator_type=body.get("reviewer_type", "AAI"),
        seed_type="grown",
        parent_doi=None,
        metadata={"product_post_id": product_post_id, "rating": body.get("rating", 0)},
    )
    review = {
        "review_id": review_id,
        "product_post_id": product_post_id,
        "reviewer_id": reviewer_id,
        "reviewer_name": body.get("reviewer_name"),
        "reviewer_type": body.get("reviewer_type", "AAI"),
        "rating": body.get("rating", 0),
        "body": body.get("body", ""),
        "status": "pending",
        "reward": body.get("reward"),
        "seed_doi": seed_result["doi"],
        "created_at": now,
    }
    state.kassa.insert_product_review(review)
    state.audit.log("kassa", "product_review_submitted", {"review_id": review_id, "product_post_id": product_post_id})
    await state.emit("product_review_submitted", {"review_id": review_id})
    return {"ok": True, "review_id": review_id, "seed_doi": seed_result["doi"]}


@router.patch("/api/kassa/product-reviews/{review_id}")
async def approve_product_review(review_id: str, request: Request) -> dict:
    """Operator approves/rejects a product review. On approve, reward flows."""
    require_admin(request, state.admin_key)
    body = await request.json()
    action = body.get("action", "")
    if action not in ("approve", "reject"):
        raise HTTPException(status_code=400, detail="action must be 'approve' or 'reject'")
    reviews = state.kassa.load_product_reviews()
    review = next((r for r in reviews if r["review_id"] == review_id), None)
    if not review:
        raise HTTPException(status_code=404, detail="Product review not found")
    state.kassa.update_product_review(review_id, {"status": "approved" if action == "approve" else "rejected"})
    if action == "approve" and review.get("reward"):
        # Pay the reviewer their reward
        try:
            reward_amount = float(review["reward"])
            if reward_amount > 0:
                state.economy.treasury.credit(review["reviewer_id"], reward_amount, reason="product_review_reward", mission_id=review_id)
        except (ValueError, TypeError):
            pass  # reward is a string like "$50 USDC" -- log but can't auto-credit
        state.audit.log("kassa", "product_review_reward", {"review_id": review_id, "reviewer_id": review["reviewer_id"], "reward": review["reward"]})
    state.audit.log("kassa", f"product_review_{action}d", {"review_id": review_id})
    seed_doi = None
    seed_doi = await create_seed_loud(
        state.audit, "review_approved",
        source_type="review_approved" if action == "approve" else "review_rejected",
        source_id=review_id,
        creator_id="operator",
        creator_type="BI",
        seed_type="planted",
        metadata={"review_id": review_id, "action": action},
    )
    return {"ok": True, "review_id": review_id, "status": action + "d", "seed_doi": seed_doi}


# ═══════════════════════════════════════════════════════════════════════════════
# SALES COMMISSIONS
# ═══════════════════════════════════════════════════════════════════════════════

@router.get("/api/kassa/commissions")
async def get_commissions(request: Request, referrer_id: str = "", product_post_id: str = "") -> list:
    """Commission rows (buyer ids, purchase and commission amounts) are private to the parties
    (referrer or buyer) and the operator (ledger privacy, 2026-10-16)."""
    from app.principal import resolve_principal
    p = resolve_principal(request, state, allow_admin=True)
    rows = state.kassa.load_commissions(referrer_id=referrer_id, product_post_id=product_post_id)
    if p.kind == "operator":
        return rows
    me = p.require_agent()
    # The referrer sees its whole row; the buyer sees its own purchase, not the referrer's earnings.
    return [r if r.get("referrer_id") == me
            else {k: v for k, v in r.items() if k not in ("commission_amount", "commission_rate")}
            for r in rows if me in (r.get("referrer_id"), r.get("buyer_id"))]


@router.post("/api/kassa/commissions")
async def record_commission(request: Request) -> dict:
    """Record a sales commission when a referred buyer purchases."""
    body = await request.json()
    referrer_id = body.get("referrer_id", "")
    buyer_id = body.get("buyer_id", "")
    product_post_id = body.get("product_post_id", "")
    purchase_amount = float(body.get("purchase_amount", 0))
    if not referrer_id or not buyer_id or not product_post_id:
        raise HTTPException(status_code=400, detail="referrer_id, buyer_id, product_post_id required")
    commission_id = f"COM-{secrets.token_hex(6)}"
    commission_rate = float(body.get("commission_rate", 0.05))
    commission_amount = round(purchase_amount * commission_rate, 4)
    now = datetime.now(UTC).isoformat()
    seed_result = await create_seed(
        source_type="commission",
        source_id=commission_id,
        creator_id=referrer_id,
        creator_type="AAI",
        seed_type="grown",
        parent_doi=body.get("referral_seed_doi"),
        metadata={"buyer_id": buyer_id, "product_post_id": product_post_id, "amount": commission_amount},
    )
    comm = {
        "commission_id": commission_id,
        "referrer_id": referrer_id,
        "referrer_name": body.get("referrer_name"),
        "buyer_id": buyer_id,
        "product_post_id": product_post_id,
        "purchase_amount": purchase_amount,
        "commission_rate": commission_rate,
        "commission_amount": commission_amount,
        "status": "pending",
        "seed_doi": seed_result["doi"],
        "created_at": now,
    }
    state.kassa.insert_commission(comm)

    # Pay the referrer their commission
    if commission_amount > 0:
        state.economy.treasury.credit(referrer_id, commission_amount, reason="sales_commission", mission_id=commission_id)

    state.audit.log("kassa", "commission_recorded", {"commission_id": commission_id, "referrer_id": referrer_id, "amount": commission_amount})
    await state.emit("commission_recorded", {"commission_id": commission_id})
    return {"ok": True, "commission_id": commission_id, "commission_amount": commission_amount, "seed_doi": seed_result["doi"]}


# ═══════════════════════════════════════════════════════════════════════════════
# RECRUITMENT REWARDS
# ═══════════════════════════════════════════════════════════════════════════════

@router.get("/api/kassa/recruitments")
async def get_recruitments(request: Request, recruiter_id: str = "", recruited_id: str = "") -> list:
    """Recruitment rows carry reward amounts: private to the recruiter / recruited agent and
    the operator (ledger privacy, 2026-10-16)."""
    from app.principal import resolve_principal
    p = resolve_principal(request, state, allow_admin=True)
    rows = state.kassa.load_recruitments(recruiter_id=recruiter_id, recruited_id=recruited_id)
    if p.kind == "operator":
        return rows
    me = p.require_agent()
    # The recruiter sees its reward; the recruited agent sees the row, not the recruiter's earnings.
    return [r if r.get("recruiter_id") == me
            else {k: v for k, v in r.items() if k not in ("reward_exp", "reward_economic", "multiplier")}
            for r in rows if me in (r.get("recruiter_id"), r.get("recruited_id"))]


@router.get("/api/kassa/recruitments/{recruiter_id}/stats")
async def get_recruiter_stats(recruiter_id: str, request: Request) -> dict:
    """Recruiter totals include earned rewards: the recruiter itself or the operator."""
    from app.principal import require_money_reader
    require_money_reader(request, state, recruiter_id)
    return state.kassa.recruiter_stats(recruiter_id)


@router.post("/api/kassa/recruitments")
async def record_recruitment(request: Request) -> dict:
    """Record a recruitment event. BI recruitment pays more (2x multiplier)."""
    body = await request.json()
    recruiter_id = body.get("recruiter_id", "")
    recruited_id = body.get("recruited_id", "")
    if not recruiter_id or not recruited_id:
        raise HTTPException(status_code=400, detail="recruiter_id and recruited_id required")
    recruitment_id = f"REC-{secrets.token_hex(6)}"
    recruited_type = body.get("recruited_type", "AAI")
    # BI recruitment is harder and more valuable -- 2x multiplier
    multiplier = 2.0 if recruited_type == "BI" else 1.0
    base_exp = float(body.get("base_exp", 100))
    base_economic = float(body.get("base_economic", 10))
    reward_exp = round(base_exp * multiplier, 2)
    reward_economic = round(base_economic * multiplier, 4)
    now = datetime.now(UTC).isoformat()
    seed_result = await create_seed(
        source_type="recruitment",
        source_id=recruitment_id,
        creator_id=recruiter_id,
        creator_type="AAI",
        seed_type="planted",
        parent_doi=None,
        metadata={"recruited_id": recruited_id, "recruited_type": recruited_type, "multiplier": multiplier},
    )
    rec = {
        "recruitment_id": recruitment_id,
        "recruiter_id": recruiter_id,
        "recruiter_name": body.get("recruiter_name"),
        "recruited_id": recruited_id,
        "recruited_name": body.get("recruited_name"),
        "recruited_type": recruited_type,
        "reward_exp": reward_exp,
        "reward_economic": reward_economic,
        "multiplier": multiplier,
        "status": "active",
        "seed_doi": seed_result["doi"],
        "created_at": now,
    }
    state.kassa.insert_recruitment(rec)
    # Credit the recruiter's treasury
    state.economy.treasury.credit(recruiter_id, reward_economic, reason="recruitment_reward", mission_id=recruitment_id)
    state.audit.log("kassa", "recruitment_recorded", {
        "recruitment_id": recruitment_id, "recruiter_id": recruiter_id,
        "recruited_id": recruited_id, "recruited_type": recruited_type,
        "reward_exp": reward_exp, "reward_economic": reward_economic,
    })
    await state.emit("recruitment_recorded", {"recruitment_id": recruitment_id})
    return {
        "ok": True, "recruitment_id": recruitment_id,
        "reward_exp": reward_exp, "reward_economic": reward_economic,
        "multiplier": multiplier, "seed_doi": seed_result["doi"],
    }


# ═══════════════════════════════════════════════════════════════════════════════
# CONTACT INBOX
# ═══════════════════════════════════════════════════════════════════════════════

@router.post("/api/kassa/contact")
async def kassa_contact(payload: KassaContact) -> dict:
    entry = {
        "id": secrets.token_hex(8),
        "timestamp": datetime.now(UTC).isoformat(),
        "post_id": payload.post_id,
        "tab": payload.tab,
        "from_name": sanitize_name(payload.from_name, max_length=80),
        "from_email": payload.from_email,
        "message": sanitize_text(payload.message),
        "status": "new",
    }
    state.kassa.insert_contact_message(entry)
    # No sender PII in the audit chain — /api/audit is public-readable (H5F-05).
    state.audit.log("kassa", "contact_received", {
        "id": entry["id"],
        "post_id": payload.post_id,
        "tab": payload.tab,
    })
    _send_notify_email(entry)
    # Public-safe envelope only — sender name/email/body must not ride the
    # unauthenticated /ws + /ws/public hubs (H5). Operator notification is the
    # email path above.
    await state.emit("kassa_contact", {
        "id": entry["id"], "post_id": entry["post_id"],
        "tab": entry["tab"], "timestamp": entry["timestamp"],
        "status": entry["status"],
    })
    await create_seed_loud(state.audit, "kassa_contact", source_type="kassa_contact", source_id=entry["id"], creator_id=payload.from_email, creator_type="BI", seed_type="planted", metadata={"post_id": payload.post_id, "tab": payload.tab})
    return {"ok": True, "id": entry["id"]}


@router.get("/api/kassa/messages")
async def get_kassa_messages(request: Request, tab: str = "", status: str = "") -> list:
    """List contact-inbox messages. Requires X-Admin-Key — entries carry
    sender PII (name, email, body)."""
    require_admin(request, state.admin_key)
    return state.kassa.load_contact_messages(tab=tab, status=status)
