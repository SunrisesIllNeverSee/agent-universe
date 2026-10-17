"""Refinery API -- /api/refinery (Phase 6B). GET only; read-only derived evidence levels.

Six separate dimensions per Node, ordinal evidence levels, every value with its inputs and the
thresholds behind it. No composite anywhere. See ``app/derived/refinery.py`` for the rules.

Audiences: public (explicit allowlist), self (``/me``, caller-bound, no id parameter, 401
without a credential) and operator (``/api/operator/...``, admin key). No route here accepts a
write method; ``tests/test_p6_refinery_guards.py`` pins that.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from app.auth import require_admin
from app.deps import state
from app.derived import refinery
from app.principal import resolve_principal
from app.rate_limit import check_rate_limit

router = APIRouter(tags=["refinery"])
# Handlers are plain ``def``: a snapshot rebuild reads files, so FastAPI runs them in its threadpool
# instead of blocking the event loop.


def _limit(request: Request, bucket: str) -> None:
    cfg, _ = refinery.load_config()
    per_min = int((cfg.get("rate_limits_per_minute") or {}).get(bucket, 60))
    check_rate_limit(request, f"refinery_{bucket}", per_min, 60)


def _not_found() -> JSONResponse:
    return JSONResponse({"error": "Node not found", "code": "node_not_found"}, status_code=404)


@router.get("/api/refinery/summary")
def refinery_summary(request: Request) -> dict:
    """Version, thresholds, evidence-level histogram per dimension, aggregate exclusion counts.
    No per-agent rows."""
    _limit(request, "public")
    return refinery.get_summary()


@router.get("/api/refinery/profile/{node_id}")
def refinery_profile(node_id: str, request: Request):
    """Public dimension view for one declared Node (``node:agent:<id>``). Economic = level only."""
    _limit(request, "public")
    body = refinery.get_profile(node_id, "public")
    return body if body is not None else _not_found()


@router.get("/api/refinery/me")
def refinery_me(request: Request):
    """The caller's own full view (own settled-outcome counts, exclusions, Agreement and receipt
    ids). Principal-bound: the agent comes from the presented credential, never a parameter."""
    _limit(request, "me")
    try:
        p = resolve_principal(request, state)
    except HTTPException as e:
        return JSONResponse({"error": e.detail}, status_code=e.status_code, headers={"Cache-Control": "no-store"})
    if p.kind != "agent" or not p.agent_id:
        return JSONResponse({"error": "A registered-agent credential is required"}, status_code=403,
                            headers={"Cache-Control": "no-store"})
    body = refinery.get_profile(p.agent_id, "self")
    if body is None:
        return JSONResponse({"error": "No declared Node for this agent", "code": "node_not_found"}, status_code=404,
                            headers={"Cache-Control": "no-store"})
    return JSONResponse(body, headers={"Cache-Control": "no-store"})


@router.get("/api/refinery/rank")
def refinery_rank(request: Request, dimension: str = "work", limit: int = 25, offset: int = 0,
                        include_insufficient: bool = False):
    """One dimension at a time, ordered by that dimension's own evidence key. There is no overall rank."""
    _limit(request, "public")
    try:
        return refinery.get_rank(dimension, limit=limit, offset=offset, include_insufficient=include_insufficient)
    except ValueError as e:
        return JSONResponse({"error": str(e), "code": "bad_dimension"}, status_code=422)


@router.get("/api/operator/refinery/{node_id}/inputs")
def operator_refinery_inputs(node_id: str, request: Request):
    """Operator: every candidate item with its decision and reason code, counterparty ids included."""
    require_admin(request, state.admin_key)
    body = refinery.get_operator_inputs(node_id)
    return body if body is not None else _not_found()
