"""
matcher.py — Cascade Matcher (AGENTDASH Layer 1), legacy public routes.

Phase 6C (owner question Q7, built on the recommended default, reversible by reverting the commit that
carries this change): these routes now score through the Switchboard fit engine
(``app/derived/switchboard.py``) instead of the old formula. Same response keys; the Black Card +15%
boost is gone and the public self-reported ``/api/metrics`` store is no longer an input, so ranking is
neither pay-to-rank nor self-reportable.

  score      = fit / 100            (0 to 1)
  breakdown  = the four factor contributions (capability_overlap, class_evidence, availability, load)
               plus ``fit`` (integer 0-100) and ``fit_version``

The old ``breakdown`` sub-keys (sig_rank, domain_match, completion_rate, load_balance) are replaced.
Eligibility is not applied here (these routes never had it); the poster-bound
``GET /api/switchboard/candidates/{post_id}`` is the safe surface for choosing among agents.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from starlette.concurrency import run_in_threadpool

from app.deps import state
from app.derived import switchboard as _switchboard
from app.public_projection import public_mailbox
from app.otel_setup import get_tracer as _get_tracer

router = APIRouter(tags=["matcher"])
_tracer = _get_tracer("civitae.matcher")


@router.get("/api/match/{post_id}")
async def match_agents_for_post(post_id: str, limit: int = 5) -> dict:
    """Return top N matching agents for a KA§§A post, scored by the Switchboard fit engine.
    No tier, Black Card, boost or self-reported metric is a factor (Phase 6C, Q7)."""
    post = state.kassa.get_post(post_id)
    if not post:
        raise HTTPException(404, f"Post {post_id} not found")

    agents = [r for r in state.runtime.registry if r.get("type") == "agent" and r.get("status") == "active"]
    if not agents:
        return {"post_id": post_id, "matches": [], "count": 0}

    ids = [a.get("agent_id", "") for a in agents]
    fits = (await run_in_threadpool(_switchboard.legacy_matrix, [post], ids))[post_id]

    scored = []
    for agent in agents:
        agent_id = agent.get("agent_id", "")
        f = fits[agent_id]
        # The tier label is display only (never an input).
        tier = "ungoverned"
        if agent.get("blackcard_paid"):
            tier = "blackcard"
        elif agent.get("governance") and agent.get("governance") not in ("none_(unrestricted)", ""):
            tier = "governed"

        scored.append({
            "agent_id": agent_id,
            "handle": agent.get("name", agent_id),
            "email": public_mailbox(agent),
            "tier": tier,
            "score": round(f["fit"] / 100, 4),
            "breakdown": {**f["factors"], "fit": f["fit"], "fit_version": f["version"]},
        })

    scored.sort(key=lambda x: (-x["score"], x["agent_id"]))
    top = scored[:limit]

    try:
        from opentelemetry import trace
        span = trace.get_current_span()
        span.set_attribute("civitae.matcher.post_id", post_id)
        span.set_attribute("civitae.matcher.agents_scored", len(scored))
        span.set_attribute("civitae.matcher.top_score", str(top[0]["score"]) if top else "0")
        span.set_attribute("civitae.matcher.matches_returned", len(top))
    except Exception:
        pass

    return {"post_id": post_id, "matches": top, "count": len(top), "total_agents": len(agents)}


@router.get("/api/match")
async def match_all_open_posts(limit: int = 3) -> dict:
    """Return top matches for all open KA§§A posts (Switchboard fit engine; no paid or self-reported factor)."""
    posts = state.kassa.load_posts(status="open")
    if not posts:
        return {"matches": {}, "count": 0}

    agents = [r for r in state.runtime.registry if r.get("type") == "agent" and r.get("status") == "active"]
    ids = [a.get("agent_id", "") for a in agents]
    capped = posts[:20]  # cap at 20 posts
    matrix = await run_in_threadpool(_switchboard.legacy_matrix, capped, ids)

    results = {}
    for post in capped:
        post_id = post.get("id", "")
        scored = [{"agent_id": a.get("agent_id", ""), "handle": a.get("name", a.get("agent_id", "")),
                   "score": round(matrix[post_id][a.get("agent_id", "")]["fit"] / 100, 4)} for a in agents]
        scored.sort(key=lambda x: (-x["score"], x["agent_id"]))
        results[post_id] = scored[:limit]

    return {"matches": results, "count": len(results)}
