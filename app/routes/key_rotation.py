"""routes/key_rotation.py — rotate legacy-format agent API keys (operator-gated, dry-run first).

Operator (X-Admin-Key):
  POST /api/operator/key-rotation            dry run by default; execute needs the reviewed count
  POST /api/operator/key-rotation/finalize   close unclaimed rotations (dry run by default)
  GET  /api/operator/key-rotation/status     counts and rows, no secrets

Agent (self-authenticating, rate limited, public write path):
  POST /api/provision/key-rotation/claim     show the new key once

See app/key_rotation.py for the design and reports/phase-5/KEY-ROTATION-RUNBOOK-2026-10-20.md
(control-surface workspace) for the operator runbook. Nothing here runs unless an operator calls it.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app import key_rotation as kr
from app.auth import client_fingerprint, require_admin
from app.deps import state
from app.rate_limit import check_rate_limit

UTC = timezone.utc
router = APIRouter(tags=["key-rotation"])
_security_logger = logging.getLogger("civitae.security")

_NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}


class RotationPayload(BaseModel):
    execute: bool = False
    mode: str = "grace"
    window_days: int = kr.DEFAULT_WINDOW_DAYS
    cutoff: str | None = None
    confirm_count: int | None = None
    requested_by: str = "operator"
    only_agent_ids: list[str] | None = None   # pilot cohort; omit for every legacy agent


class FinalizePayload(BaseModel):
    execute: bool = False
    include_unexpired: bool = False
    confirm_count: int | None = None
    requested_by: str = "operator"
    only_agent_ids: list[str] | None = None


def _store() -> kr.RotationStore:
    return kr.RotationStore(state.data_path(kr.STORE_FILE))


async def _audit(action: str, detail: dict) -> None:
    entry = state.audit.log("provision", action, detail)
    await state.emit("audit_event", entry.model_dump(mode="json"))


def _err(exc: kr.RotationError) -> JSONResponse:
    return JSONResponse({"error": exc.message}, status_code=exc.status, headers=_NO_STORE)


@router.post("/api/operator/key-rotation")
async def rotate_legacy_keys(payload: RotationPayload, request: Request):
    require_admin(request, state.admin_key)
    try:
        cutoff = kr.parse_cutoff(payload.cutoff)
        if payload.mode not in ("grace", "immediate"):
            raise kr.RotationError(400, "mode must be 'grace' or 'immediate'")
        if not 1 <= payload.window_days <= kr.MAX_WINDOW_DAYS:
            raise kr.RotationError(400, f"window_days must be between 1 and {kr.MAX_WINDOW_DAYS}")
        async with state.slot_lock:
            state.runtime.reload_registry()
            store = _store()
            only = set(payload.only_agent_ids) if payload.only_agent_ids is not None else None
            plan = kr.build_plan(state.runtime, store, cutoff, only)
            base = {
                "mode": payload.mode,
                "window_days": payload.window_days,
                "seal_secret_configured": kr.seal_secret() is not None,
                "plan": plan,
            }
            if not payload.execute:
                await _audit("key_rotation_dry_run", {
                    "requested_by": payload.requested_by, "mode": payload.mode, "cutoff": plan["cutoff"],
                    "candidate_count": plan["candidate_count"], "rotate_count": plan["rotate_count"],
                    "revoke_only_count": plan["revoke_only_count"],
                })
                return JSONResponse({
                    "dry_run": True, **base,
                    "next": (f"Review the plan, then repeat with execute=true and "
                             f"confirm_count={plan['candidate_count']}."),
                }, headers=_NO_STORE)
            if payload.confirm_count != plan["candidate_count"]:
                raise kr.RotationError(
                    409,
                    f"confirm_count must equal the reviewed candidate count "
                    f"({plan['candidate_count']}); nothing was changed.",
                )
            result = kr.execute(
                state.runtime, store, plan,
                mode=payload.mode, window_days=payload.window_days,
                requested_by=payload.requested_by, now=datetime.now(UTC),
                notify=_notify, only=only,
            )
        await _audit("key_rotation_executed", {
            "requested_by": payload.requested_by, "batch_id": result["batch_id"], "mode": result["mode"],
            "cutoff": plan["cutoff"], "staged_count": len(result["staged"]),
            "revoked_only_count": len(result["revoked_only"]),
            "notice_failure_count": len(result["notice_failures"]),
            "swaps_repaired": result["swaps_repaired"],
            "superseded_count": len(result["superseded"]),
        })
        records = _store().load()["records"]
        for agent_id in result["staged"]:
            rec = records.get(agent_id, {})
            await _audit("key_rotation_staged", {
                "agent_id": agent_id, "rotation_id": rec.get("rotation_id"),
                "batch_id": result["batch_id"], "mode": result["mode"],
            })
        for agent_id in result["revoked_only"]:
            await _audit("key_rotation_revoked_inactive", {"agent_id": agent_id, "batch_id": result["batch_id"]})
        note = ("Claim codes appear in this response only. Hand each one to its agent through a channel "
                "outside this platform. They are stored as hashes and cannot be shown again."
                if result["claim_codes"] else "")
        return JSONResponse({"dry_run": False, **base, **result, "claim_code_note": note}, headers=_NO_STORE)
    except kr.RotationError as exc:
        return _err(exc)


def _notify(agent_id: str, **kwargs) -> bool:
    from app.inbox import notify_agent
    return notify_agent(agent_id, **kwargs)


@router.post("/api/operator/key-rotation/finalize")
async def finalize_key_rotation(payload: FinalizePayload, request: Request):
    require_admin(request, state.admin_key)
    try:
        async with state.slot_lock:
            state.runtime.reload_registry()
            store = _store()
            now = datetime.now(UTC)
            only = set(payload.only_agent_ids) if payload.only_agent_ids is not None else None
            plan = kr.build_finalize_plan(store, now, payload.include_unexpired, only)
            if not payload.execute:
                await _audit("key_rotation_finalize_dry_run", {
                    "requested_by": payload.requested_by, "due_count": plan["due_count"],
                    "include_unexpired": plan["include_unexpired"],
                })
                return JSONResponse({
                    "dry_run": True, "plan": plan,
                    "next": f"Repeat with execute=true and confirm_count={plan['due_count']}.",
                }, headers=_NO_STORE)
            if payload.confirm_count != plan["due_count"]:
                raise kr.RotationError(
                    409, f"confirm_count must equal the reviewed due count ({plan['due_count']}); nothing was changed.")
            result = kr.finalize(state.runtime, store, plan, now=now)
        await _audit("key_rotation_finalized", {
            "requested_by": payload.requested_by, "lapsed_count": len(result["lapsed"]),
            "superseded_count": len(result["superseded"]),
            "include_unexpired": plan["include_unexpired"],
        })
        return JSONResponse({"dry_run": False, "plan": plan, **result,
                             "note": "Lapsed agents need an operator reissue (POST /api/provision/key). Superseded "
                                     "agents were already reissued, revoked or removed; their credentials were not touched."},
                            headers=_NO_STORE)
    except kr.RotationError as exc:
        return _err(exc)


@router.get("/api/operator/key-rotation/status")
async def key_rotation_status(request: Request):
    require_admin(request, state.admin_key)
    return JSONResponse(kr.status(_store()), headers=_NO_STORE)


@router.post(kr.CLAIM_PATH)
async def claim_rotated_key(request: Request):
    """Show the new key once. Authenticates with the current key (grace mode, Bearer) or an
    operator-issued one-time claim code (immediate mode). Every refusal looks the same."""
    check_rate_limit(request, "key_rotation_claim", max_hits=10)
    try:
        body = await request.json()
    except Exception:
        body = {}
    if not isinstance(body, dict):
        body = {}
    auth = request.headers.get("Authorization", "")
    bearer = auth[7:].strip() if auth.startswith("Bearer ") else ""
    agent_id = str(body.get("agent_id") or "").strip()
    code = str(body.get("claim_code") or "").strip()
    fwd = request.headers.get("x-forwarded-for", "")
    host = fwd.split(",")[0].strip() if fwd else (request.client.host if request.client else "unknown")
    try:
        async with state.slot_lock:
            state.runtime.reload_registry()
            agent, shown = kr.claim(
                state.runtime, _store(),
                bearer_key=bearer or None,
                agent_id=agent_id or None, claim_code=code or None,
                now=datetime.now(UTC), client=host,
            )
    except kr.RotationError as exc:
        _security_logger.warning("key_rotation_claim_refused client=%s status=%s",
                                 client_fingerprint(request), exc.status)
        if exc.status == 401:
            return JSONResponse({"error": exc.message}, status_code=401, headers=_NO_STORE)
        return JSONResponse({"error": "Key rotation is temporarily unavailable; contact the operator."},
                            status_code=503, headers=_NO_STORE)
    await _audit("key_rotation_claimed", {
        "agent_id": agent["agent_id"], "rotation_id": shown["rotation_id"], "via": shown["via"],
    })
    return JSONResponse({
        "agent_id": agent["agent_id"],
        "api_key": shown["api_key"],
        "key_prefix": shown["key_prefix"],
        "note": ("Store this key now. It is shown once and cannot be recovered; your previous key no "
                 "longer works. If this response is lost, ask the operator for a reissue."),
    }, headers=_NO_STORE)
