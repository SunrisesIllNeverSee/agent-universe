"""Derived read-only routes (Phase 6). GET only; nothing here writes.

6A (Entity / Ecosystem): /api/nodes*, /api/operator/nodes/*, /api/world/*.
Refinery (6B) and Switchboard (6C) add their families to this router in their own slices.

Audiences: public (no credential), self (agent credential; ``/api/nodes/me`` and an agent reading
its own node), operator (``X-Admin-Key``). A presented-but-invalid credential on a public route is
treated as no credential: it never elevates. Responses carry a derivation header.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request

from app.auth import admin_key_matches
from app.derived import evidence, nodes, world
from app.derived.projection import OPERATOR, PUBLIC, SELF, load_config
from app.deps import state
from app.principal import resolve_principal
from app.rate_limit import check_rate_limit

router = APIRouter(tags=["derived"])


def _limits() -> tuple[int, int]:
    rl = load_config("nodes.json")[0].get("rate_limits", {})
    return int(rl.get("public_per_minute", 60)), int(rl.get("caller_per_minute", 30))


def _rate_public(request: Request) -> None:
    check_rate_limit(request, "derived_public", _limits()[0], 60)


def _rate_caller(request: Request) -> None:
    check_rate_limit(request, "derived_caller", _limits()[1], 60)


def _audience(request: Request) -> tuple[str, str | None]:
    """(audience, agent_id). Never raises; an invalid credential reads as public."""
    if admin_key_matches(request, getattr(state, "admin_key", "")):
        return OPERATOR, None
    try:
        p = resolve_principal(request, state)
    except HTTPException:
        return PUBLIC, None
    if p.kind == "agent" and p.agent_id:
        return SELF, p.agent_id
    return PUBLIC, None


def _require_operator(request: Request) -> None:
    if not admin_key_matches(request, getattr(state, "admin_key", "")):
        raise HTTPException(403, "A valid administrator key is required for this operation.")


def _snap():
    return evidence.get_snapshot(state)


def _node_or_404(snap, node_id: str) -> dict:
    node = nodes.resolve(snap, node_id)
    if node is None:
        raise HTTPException(404, "Node not found")
    return node


def _scope(audience: str, agent_id: str | None, node: dict) -> tuple[str, str | None]:
    """Self only counts on the caller's own Node; anything else reads as public."""
    if audience == SELF and agent_id != node["agent_id"]:
        return PUBLIC, None
    return audience, agent_id


# ── 6A: Nodes ────────────────────────────────────────────────────────────────

@router.get("/api/nodes")
def list_nodes(request: Request, limit: int = Query(50, ge=1), offset: int = Query(0, ge=0),
               origin: str = "declared", status: str | None = None):
    """Live declared Nodes (provisional_active / active). Dormant and inactive Nodes are hidden
    from live views; ``status=dormant|inactive`` is available to the Node itself or an operator."""
    _rate_public(request)
    audience, agent_id = _audience(request)
    only_agent = None
    if status in ("dormant", "inactive"):
        if audience == OPERATOR:
            pass
        elif audience == SELF:
            only_agent = agent_id
        else:
            raise HTTPException(403, "Dormant and inactive Nodes are listed for the Node itself or an operator")
    elif status is not None and status not in nodes.LIVE_STATUSES:
        raise HTTPException(400, f"status must be one of {list(nodes.LIVE_STATUSES) + ['dormant', 'inactive']}")
    snap = _snap()
    body = nodes.list_nodes(snap, status=status, origin=origin, limit=limit, offset=offset,
                            only_agent=only_agent, audience=OPERATOR if audience == OPERATOR else PUBLIC)
    if origin != "declared":
        body["note"] = "only declared Nodes are listed; emergent candidates are not Nodes and are never public"
    return body


@router.get("/api/nodes/me")
def my_node(request: Request):
    """The caller's own Node plus own private counts. Principal-bound (no id parameter); 401 without
    a credential, 403 for a non-agent credential."""
    _rate_caller(request)
    p = resolve_principal(request, state)
    if p.kind != "agent" or not p.agent_id:
        raise HTTPException(403, "A registered-agent credential is required")
    snap = _snap()
    node = nodes.resolve(snap, p.agent_id)
    if node is None:
        raise HTTPException(404, "No Node for this principal yet")
    return nodes.node_detail(snap, node, SELF, nodes.me_extras(snap, node))


@router.get("/api/nodes/{node_id}")
def node_detail(node_id: str, request: Request):
    _rate_public(request)
    audience, agent_id = _audience(request)
    snap = _snap()
    node = _node_or_404(snap, node_id)
    audience, agent_id = _scope(audience, agent_id, node)
    extras = nodes.me_extras(snap, node) if audience == SELF else None
    return nodes.node_detail(snap, node, audience, extras)


@router.get("/api/nodes/{node_id}/seeds")
def node_seeds(node_id: str, request: Request, kind: str = Query("all", pattern="^(all|root|secondary)$"),
               limit: int = Query(50, ge=1), offset: int = Query(0, ge=0)):
    _rate_public(request)
    snap = _snap()
    return nodes.node_seeds(snap, _node_or_404(snap, node_id), kind=kind, limit=limit, offset=offset)


@router.get("/api/nodes/{node_id}/lineage")
def node_lineage(node_id: str, request: Request):
    _rate_public(request)
    snap = _snap()
    return nodes.node_lineage(snap, _node_or_404(snap, node_id))


@router.get("/api/nodes/{node_id}/relations")
def node_relations(node_id: str, request: Request):
    _rate_public(request)
    audience, agent_id = _audience(request)
    snap = _snap()
    node = _node_or_404(snap, node_id)
    audience, agent_id = _scope(audience, agent_id, node)
    return nodes.node_relations(snap, node, audience, agent_id)


@router.get("/api/nodes/{node_id}/ecosystem")
def node_ecosystem(node_id: str, request: Request):
    _rate_public(request)
    audience, agent_id = _audience(request)
    snap = _snap()
    node = _node_or_404(snap, node_id)
    audience, agent_id = _scope(audience, agent_id, node)
    return nodes.node_ecosystem(snap, node, audience, agent_id)


# ── operator ─────────────────────────────────────────────────────────────────

@router.get("/api/operator/nodes/candidates")
def operator_candidates(request: Request):
    """Emergent-candidate clusters with reasons. Operator only; never public, never a map marker."""
    _require_operator(request)
    return nodes.candidates_view(_snap())


@router.get("/api/operator/nodes/status")
def operator_nodes_status(request: Request):
    """Snapshot as_of, build timing and row counts for the derived layer (operator only)."""
    _require_operator(request)
    return nodes.status_view(_snap())


# ── 6A: World ────────────────────────────────────────────────────────────────

def _parse_layers(raw: str | None) -> list[str] | None:
    if raw is None:
        return None
    cfg, _ = load_config("world_districts.json")
    ids = [x.strip() for x in raw.split(",") if x.strip()]
    unknown = [i for i in ids if i not in world.known_layers(cfg)]
    if unknown:
        raise HTTPException(400, f"unknown layer(s): {unknown}; known: {sorted(world.known_layers(cfg))}")
    return ids


@router.get("/api/world/map")
def world_map(request: Request, layers: str | None = None, sky: bool = False):
    """Districts, hex tiles and layers for the World / hex map. ECONOMY is off unless asked for and
    is suppressed (no number) below the configured floor. ``sky=true`` adds the Seeds-as-stars list
    (public Seed fields only, capped, newest first); ``tile_activity`` rides with the seeds layer."""
    _rate_public(request)
    return world.world_map(_snap(), _parse_layers(layers), with_sky=sky)


@router.get("/api/world/districts/{district_id}")
def world_district(district_id: str, request: Request, layers: str | None = None):
    _rate_public(request)
    body = world.district_detail(_snap(), district_id, _parse_layers(layers))
    if body is None:
        raise HTTPException(404, "District not found")
    return body
