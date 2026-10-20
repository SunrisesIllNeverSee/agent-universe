"""6A: World map data (hex territories, regions, layers, activity) for the World and hex-map UI.

Read-only. ``config/world_districts.json`` is the registry (editable with no code change):
ten-by-ten odd-r hex tiles carrying the /kingdoms geometry, five districts (projection labels over
surfaces, never Nodes) and the layer rules. Empty places stay empty (null), never sample data.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import timedelta
from typing import Any

from app.derived import nodes as nodes_mod
from app.derived.evidence import EvidenceSnapshot, parse_ts
from app.derived.projection import (
    PUBLIC_DISTRICT_FIELDS, PUBLIC_STAR_FIELDS, PUBLIC_TILE_ACTIVITY_FIELDS, PUBLIC_TILE_FIELDS,
    combined_config_hash, derivation, load_config, project,
)

WORLD_CONFIG = "world_districts.json"
LAYER_IDS = ("missions", "market", "governance", "economy", "seeds")


def _world_cfg() -> tuple[dict, str]:
    cfg, _ = load_config(WORLD_CONFIG)
    return cfg, combined_config_hash(WORLD_CONFIG, "nodes.json", "pages.json")


def default_layers(cfg: dict) -> list[str]:
    return [l["id"] for l in cfg.get("layers", []) if l.get("default")]


def known_layers(cfg: dict) -> set[str]:
    return {l["id"] for l in cfg.get("layers", [])}


def _page_status() -> dict[str, str]:
    """route -> live|wip|empty|... from config/pages.json (the same registry the shell reads)."""
    pages, _ = load_config("pages.json")
    out: dict[str, str] = {}

    def walk(o: Any) -> None:
        if isinstance(o, dict):
            if o.get("route") and o.get("status"):
                out.setdefault(o["route"], o["status"])
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(pages)
    return out


def _tile_view(tile: dict, statuses: dict[str, str]) -> dict:
    status = statuses.get(tile.get("surface") or "", tile.get("default_status") or ("empty" if tile["kind"] == "frontier" else "unknown"))
    if tile["kind"] == "frontier":
        status = "unclaimed"
    return project({**tile, "status": status}, PUBLIC_TILE_FIELDS)


def _open_posts(snap: EvidenceSnapshot, cfg: dict) -> list[dict]:
    ok = set(cfg.get("market", {}).get("open_statuses", ["open"]))
    return [p for p in snap.posts if (p.get("status") or "open") in ok]


def _settled(snap: EvidenceSnapshot, cfg: dict) -> int:
    types = set(cfg.get("economy", {}).get("settlement_source_types", []))
    return sum(1 for s in snap.seeds if s.get("source_type") in types)


def _district_seeds(snap: EvidenceSnapshot, district: dict, cfg: dict) -> dict:
    types = set(district.get("seed_source_types") or [])
    window = timedelta(days=int(cfg.get("activity_window_days", 30)))
    pulse = timedelta(hours=int(cfg.get("pulse_window_hours", 24)))
    total = n30 = 0
    agents30: set[str] = set()
    pulse_hit = False
    per_agent: dict[str, dict] = defaultdict(lambda: {"n": 0, "last": None})
    for s in snap.seeds:
        if s.get("source_type") not in types:
            continue
        total += 1
        ts = parse_ts(s.get("created_at"))
        if ts is None:
            continue
        age = snap.as_of - ts
        if age <= pulse:
            pulse_hit = True
        if age <= window:
            n30 += 1
            cid = s.get("creator_id")
            if cid in snap.agents:
                agents30.add(cid)
                rec = per_agent[cid]
                rec["n"] += 1
                if rec["last"] is None or ts > rec["last"]:
                    rec["last"] = ts
    return {"total": total, "n30": n30, "agents30": agents30, "pulse": pulse_hit, "per_agent": per_agent}


def _layer_values(snap: EvidenceSnapshot, district: dict, cfg: dict, layers: list[str],
                  seeds: dict | None) -> dict[str, Any]:
    src = district.get("layer_sources") or {}
    out: dict[str, Any] = {}
    for layer in layers:
        if not src.get(layer):
            out[layer] = None                           # no source for this layer here: shown as "-"
            continue
        if layer == "missions":
            by_status = Counter(str(m.get("status")) for m in snap.missions)
            out[layer] = {"missions_by_status": dict(sorted(by_status.items())),
                          "slots_open": sum(1 for s in snap.slots if s.get("status") == "open"),
                          "slots_filled": sum(1 for s in snap.slots if s.get("status") == "filled")}
        elif layer == "market":
            posts = _open_posts(snap, cfg)
            out[layer] = {"open_posts": len(posts),
                          "by_class": dict(sorted(Counter(str(p.get("tab")) for p in posts).items()))}
        elif layer == "governance":
            out[layer] = dict(snap.governance)
        elif layer == "economy":
            n = _settled(snap, cfg)
            floor = int(cfg.get("economy", {}).get("suppress_below", 5))
            out[layer] = {"suppressed": True, "reason": f"fewer than {floor} settled outcomes"} if n < floor \
                else {"settled_outcomes": n}
        elif layer == "seeds":
            out[layer] = {"secondary_seeds": seeds["total"], "secondary_seeds_30d": seeds["n30"]} if seeds else None
    return out


def _district_view(snap: EvidenceSnapshot, district: dict, tiles: list[dict], cfg: dict,
                   layers: list[str], statuses: dict[str, str]) -> tuple[dict, dict | None]:
    has_seed_source = bool(district.get("seed_source_types"))
    seeds = _district_seeds(snap, district, cfg) if has_seed_source else None
    mine = [t for t in tiles if t["district"] == district["id"]]
    status_counts = Counter(_tile_view(t, statuses)["status"] for t in mine)
    view = {
        "id": district["id"], "label": district["label"], "zone": district["zone"],
        "blurb": district.get("blurb", ""), "tile_count": len(mine),
        "status_counts": dict(sorted(status_counts.items())),
        "layers": _layer_values(snap, district, cfg, layers, seeds),
        "active_agents_30d": len(seeds["agents30"]) if seeds else None,
        "pulse_24h": seeds["pulse"] if seeds else None,
    }
    return view, seeds


def _tile_activity(snap: EvidenceSnapshot, tiles: list[dict], cfg: dict) -> dict[str, dict]:
    """Per-tile Seed activity, only for tiles whose surface has a configured source-type list
    (``tile_seed_sources``). A tile with no entry is absent: the map falls back to its district value.
    Counts and a 24h flag only; no creator, no amounts."""
    src = {k: set(v) for k, v in (cfg.get("tile_seed_sources") or {}).items()
           if not k.startswith("_") and isinstance(v, list)}
    if not src:
        return {}
    window = timedelta(days=int(cfg.get("activity_window_days", 30)))
    pulse = timedelta(hours=int(cfg.get("pulse_window_hours", 24)))
    by_type: dict[str, list[dict]] = defaultdict(list)
    for s in snap.seeds:
        by_type[str(s.get("source_type"))].append(s)
    out: dict[str, dict] = {}
    for t in tiles:
        types = src.get(t.get("surface") or "")
        if types is None:
            continue
        total = n30 = 0
        hot = False
        for ty in types:
            for s in by_type.get(ty, ()):
                total += 1
                ts = parse_ts(s.get("created_at"))
                if ts is None:
                    continue
                age = snap.as_of - ts
                if age <= window:
                    n30 += 1
                if age <= pulse:
                    hot = True
        out[t["id"]] = project({"seeds": total, "seeds_30d": n30, "pulse_24h": hot}, PUBLIC_TILE_ACTIVITY_FIELDS)
    return out


def sky(snap: EvidenceSnapshot, cfg: dict | None = None) -> dict:
    """Seeds as stars: one public star per Seed a district can claim (newest first, Root Seeds always in,
    capped), with parent links only between stars that are both present. Honest: ``linked`` is how many
    stars have a recorded parent (0 today in production, so no line is ever invented)."""
    cfg = cfg if cfg is not None else _world_cfg()[0]
    scfg = cfg.get("sky") or {}
    cap = max(1, int(scfg.get("cap", 3000)))
    recent = timedelta(days=int(scfg.get("recent_days", 7)))
    root_district = scfg.get("root_district")
    districts = {d["id"]: d for d in cfg.get("districts", [])}
    if root_district not in districts:
        root_district = None
    src_district: dict[str, str] = {}
    for d in cfg.get("districts", []):
        for ty in d.get("seed_source_types") or []:
            src_district.setdefault(ty, d["id"])
    nodes_cfg, _ = load_config("nodes.json")
    exclude = set(nodes_cfg.get("secondary_seed_exclude_source_types", []))
    g = nodes_mod.graph(snap)
    root_dois = {n["_root"]["doi"] for n in g.nodes.values() if n.get("_root") and n["_root"].get("doi")}

    def day(s: dict) -> str:
        return str(s.get("created_at") or "")[:10]

    roots: list[tuple[dict, str]] = []
    others: list[tuple[dict, str]] = []
    unplaced = 0
    for s in snap.seeds:
        doi = s.get("doi")
        if not doi:
            continue
        if doi in root_dois:
            if root_district:
                roots.append((s, root_district))
            else:
                unplaced += 1
            continue
        ty = str(s.get("source_type"))
        did = src_district.get(ty)
        if ty in exclude or did is None:
            unplaced += 1
            continue
        others.append((s, did))
    order = lambda r: (r[0].get("created_at") or "", r[0].get("doi") or "")      # noqa: E731
    roots.sort(key=order, reverse=True)
    others.sort(key=order, reverse=True)
    room = max(0, cap - len(roots))
    picked = roots + others[:room]
    truncated = len(others) > room
    present = {s["doi"] for s, _ in picked}
    stars = []
    linked = 0
    for s, did in picked:
        pd = s.get("parent_doi")
        parents = [pd] if pd and pd in present and pd != s["doi"] else []
        if parents:
            linked += 1
        ts = parse_ts(s.get("created_at"))
        stars.append(project({
            "id": s["doi"], "kind": "root" if s["doi"] in root_dois else "secondary", "district_id": did,
            "created_day": day(s), "recent": bool(ts is not None and snap.as_of - ts <= recent),
            "parent_ids": parents, "source_type": str(s.get("source_type") or ""),
        }, PUBLIC_STAR_FIELDS))
    return {
        "stars": stars, "drawn": len(stars), "roots": len(roots), "linked": linked,
        "recorded_parent_links": sum(1 for s in snap.seeds if s.get("parent_doi")),
        "unplaced": unplaced, "cap": cap, "truncated": truncated,
        "note": ("Every public Seed a district can claim, newest first, Root Seeds always included. A line is drawn only "
                 "where a Seed records a parent Seed that is also shown; no link is ever inferred. Position inside a "
                 "district is decoration, not a location claim."),
    }


def _header(snap: EvidenceSnapshot, kind: str, cfg: dict, cfg_hash: str) -> dict:
    return derivation(kind, version=cfg.get("_version", "w0"), config_hash=cfg_hash, as_of=snap.as_of,
                      inputs_digest=snap.inputs_digest, evidence_counts=snap.evidence_counts)


def world_map(snap: EvidenceSnapshot, layers: list[str] | None = None, *, with_sky: bool = False) -> dict:
    cfg, cfg_hash = _world_cfg()
    layers = layers if layers is not None else default_layers(cfg)
    layers = [l for l in cfg.get("layers", []) if l["id"] in layers]
    layer_ids = [l["id"] for l in layers]
    statuses = _page_status()
    tiles = cfg.get("tiles", [])
    districts = [project(_district_view(snap, d, tiles, cfg, layer_ids, statuses)[0], PUBLIC_DISTRICT_FIELDS)
                 for d in cfg.get("districts", [])]
    g = nodes_mod.graph(snap)
    live = sum(1 for n in g.nodes.values() if n["status"] in nodes_mod.LIVE_STATUSES)
    grid = cfg.get("grid", {})
    body = {
        "geometry": {
            "layout": cfg.get("layout", "odd-r"), "orientation": "pointy-top",
            "cols": grid.get("cols"), "rows": grid.get("rows"),
            "hex_center": "x = col * W + (row odd ? W / 2 : 0); y = row * 0.75 * H; W = sqrt(3) * R; H = 2 * R",
            "note": "same odd-row offset geometry as the original /kingdoms map; R is a renderer choice",
        },
        "summary": {"missions": len(snap.missions), "listings": len(_open_posts(snap, cfg)),
                    "seeds": len(snap.seeds), "votes": snap.governance.get("votes", 0),
                    "agents": len(snap.agents), "nodes_live": live},
        "layers": [{"id": l["id"], "label": l["label"], "default": bool(l.get("default")),
                    "active": l["id"] in layer_ids} for l in cfg.get("layers", [])],
        "districts": districts,
        "tiles": [_tile_view(t, statuses) for t in sorted(tiles, key=lambda t: (t["hex"]["row"], t["hex"]["col"]))],
        "entity_graph": {"opens_from": "district inspector 'View Seeds'",
                         "node_api": "/api/nodes/{node_id}", "ecosystem_api": "/api/nodes/{node_id}/ecosystem",
                         "note": "a district is a projection label, not an Entity Node; candidates never appear on the map"},
        "derivation": _header(snap, "world_map", cfg, cfg_hash),
    }
    if "seeds" in layer_ids:
        body["tile_activity"] = _tile_activity(snap, tiles, cfg)    # per-tile Seeds where a surface can be attributed
    if with_sky:
        body["sky"] = sky(snap, cfg)
    return body


def district_detail(snap: EvidenceSnapshot, district_id: str, layers: list[str] | None = None) -> dict | None:
    cfg, cfg_hash = _world_cfg()
    district = next((d for d in cfg.get("districts", []) if d["id"].lower() == district_id.lower()), None)
    if district is None:
        return None
    layer_ids = layers if layers is not None else list(default_layers(cfg))
    layer_ids = [l["id"] for l in cfg.get("layers", []) if l["id"] in layer_ids]
    statuses = _page_status()
    tiles = cfg.get("tiles", [])
    view, seeds = _district_view(snap, district, tiles, cfg, layer_ids, statuses)
    g = nodes_mod.graph(snap)
    entry: list[dict] = []
    if seeds:
        rows = []
        for aid, rec in seeds["per_agent"].items():
            node = g.nodes.get(nodes_mod.node_id_for(aid))
            if node and node["status"] in nodes_mod.LIVE_STATUSES:
                rows.append((rec["last"], node, rec["n"]))
        rows.sort(key=lambda r: (-r[0].timestamp(), r[1]["node_id"]))
        for _, node, n in rows[:int(cfg.get("entry_points_per_district", 10))]:
            entry.append({"node_id": node["node_id"], "canonical_name": node["entity"]["canonical_name"],
                          "last_activity_at": node["last_activity_at"], "seed_events_30d": n,
                          "link": f"/api/nodes/{node['node_id']}"})
    mine = sorted((t for t in tiles if t["district"] == district["id"]),
                  key=lambda t: (t["hex"]["row"], t["hex"]["col"]))
    return {
        "district": project(view, PUBLIC_DISTRICT_FIELDS),
        "tiles": [_tile_view(t, statuses) for t in mine],
        "entry_points": entry,
        "entity_graph": {"node_api": "/api/nodes/{node_id}", "ecosystem_api": "/api/nodes/{node_id}/ecosystem",
                         "chip_copy": ["projection label is not an Entity Node", "read-only derived projection",
                                       "runtime provenance Seed", "Town Hall is not formal governance"]},
        "derivation": _header(snap, "world_district", cfg, cfg_hash),
    }
