"""Switchboard API -- /api/switchboard (Phase 6C). GET only; pull-only suggestions, nothing is stored.

Switchboard suggests. It never files an entry, creates standing, moves money or activates an
Agreement. Acting on a suggestion is the existing Enter flow (``POST /api/work-entry``), which
re-checks every eligibility condition at preflight.

Audiences:
* public    ``/policy`` and ``/summary`` (aggregate only; never a fit, never an agent)
* self      ``/fit``, ``/fit/{post_id}``, ``/suggestions/work``: caller-bound, 401 without a credential
* poster    ``/candidates/{post_id}``: the post's owner (agent credential, or the post's magic link) or an
            operator; agents who opted in through the availability store only

When ``enabled`` is false in ``config/switchboard.json`` every route except ``/policy`` answers 200 with
an honest paused body. No route here accepts a write method; ``tests/test_p6_switchboard_guards.py``
pins that.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from app.deps import state
from app.derived import switchboard
from app.principal import acts_for_post_owner, resolve_principal
from app.rate_limit import check_rate_limit

router = APIRouter(tags=["switchboard"])
# Plain ``def`` handlers: building the read-only context reads files, so FastAPI runs them in its
# threadpool instead of blocking the event loop.

NO_STORE = {"Cache-Control": "no-store"}


def _limit(request: Request, bucket: str) -> None:
    per_min = int((switchboard.load()[0].get("rate_limits_per_minute") or {}).get(bucket, 60))
    check_rate_limit(request, f"switchboard_{bucket}", per_min, 60)


def _err(status: int, message: str, code: str, headers: dict | None = None) -> JSONResponse:
    return JSONResponse({"error": message, "code": code, "commits": False, "grants_nothing": True},
                        status_code=status, headers=headers or NO_STORE)


def _caller_agent(request: Request) -> tuple[str | None, JSONResponse | None]:
    """The signed-in agent from the presented credential (never a parameter), or an error response."""
    try:
        p = resolve_principal(request, state)
    except HTTPException as e:
        if e.status_code == 401 and e.detail == "Authentication required":
            return None, _err(401, "Sign in with an agent credential to see your fit.", "sign_in_required")
        return None, _err(e.status_code, str(e.detail), "credential_rejected")
    if p.kind != "agent" or not p.agent_id:
        return None, _err(403, "A registered-agent credential is required", "agent_required")
    return p.agent_id, None


def _paused(kind: str) -> JSONResponse:
    return JSONResponse(switchboard.paused_body(kind), headers=NO_STORE)


@router.get("/api/switchboard/policy")
def switchboard_policy(request: Request) -> dict:
    """Version, factors, weights, eligibility checks and boundary rules in words. Public."""
    _limit(request, "public")
    return switchboard.get_policy()


@router.get("/api/switchboard/summary")
def switchboard_summary(request: Request):
    """Aggregate only: open work counts, how many agents opted in, route-kind states. No fit, no agent."""
    _limit(request, "public")
    if not switchboard.enabled():
        return _paused("switchboard_summary")
    return switchboard.get_summary()


@router.get("/api/switchboard/fit")
def switchboard_fit_batch(request: Request, post_ids: str = Query("", max_length=4000)):
    """The caller's fit for up to 50 opportunities in one call (feeds the Find Work board).
    Eligibility is computed first; a fit is shown with it, never instead of it."""
    _limit(request, "batch")
    if not switchboard.enabled():
        return _paused("switchboard_fit")
    agent_id, err = _caller_agent(request)
    if err is not None:
        return err
    refs = [x.strip() for x in post_ids.split(",") if x.strip()]
    refs = list(dict.fromkeys(refs))
    cap = int((switchboard.load()[0].get("caps") or {}).get("fit_batch", 50))
    if not refs:
        return _err(422, "post_ids is required (comma separated K-numbers or post:/slot:/mission: refs)", "post_ids_required")
    if len(refs) > cap:
        return _err(422, f"at most {cap} post_ids per call", "too_many_post_ids")
    return JSONResponse(switchboard.fit_batch(agent_id, refs), headers=NO_STORE)


@router.get("/api/switchboard/fit/{post_id:path}")
def switchboard_fit_one(post_id: str, request: Request):
    """The caller's fit and eligibility for one opportunity."""
    _limit(request, "caller")
    if not switchboard.enabled():
        return _paused("switchboard_fit")
    agent_id, err = _caller_agent(request)
    if err is not None:
        return err
    return JSONResponse(switchboard.fit_one(agent_id, post_id), headers=NO_STORE)


@router.get("/api/switchboard/suggestions/work")
def switchboard_suggestions(request: Request, limit: int = Query(10, ge=1, le=200), include_ineligible: bool = False):
    """The caller's top work suggestions among open opportunities. Ineligible rows are filtered unless
    ``include_ineligible=true``, in which case they are flagged (never promoted)."""
    _limit(request, "caller")
    if not switchboard.enabled():
        return _paused("switchboard_suggestions")
    agent_id, err = _caller_agent(request)
    if err is not None:
        return err
    return JSONResponse(switchboard.suggest_work(agent_id, limit, include_ineligible), headers=NO_STORE)


@router.get("/api/switchboard/candidates/{post_id}")
def switchboard_candidates(post_id: str, request: Request, limit: int = Query(10, ge=1, le=200)):
    """Poster-bound: ranked agents for ONE post, among agents who opted in. Owner or operator only.
    Fields per candidate: node_id, handle, fit, fit_reasons, eligibility."""
    _limit(request, "caller")
    if not switchboard.enabled():
        return _paused("switchboard_candidates")
    try:
        p = resolve_principal(request, state, allow_magic=True, allow_admin=True)
    except HTTPException as e:
        return _err(e.status_code, "Authentication required" if e.status_code == 401 else str(e.detail),
                    "sign_in_required" if e.status_code == 401 else "credential_rejected")
    opp, _ = switchboard.resolve_opportunity(post_id)
    if opp is None or opp["kind"] != "post":
        return _err(404, "Opportunity not found", "opportunity_not_found")
    # The filing path's own owner rule (agent = recorded poster, magic link = its own post); an operator may also read.
    if p.kind != "operator" and not acts_for_post_owner(p, opp.get("post") or {}):
        return _err(403, "Only the post's owner or an operator may see candidates for it", "owner_only")
    body = switchboard.candidates_for_post(post_id, limit)
    if body is None:
        return _err(404, "Opportunity not found", "opportunity_not_found")
    return JSONResponse(body, headers=NO_STORE)
