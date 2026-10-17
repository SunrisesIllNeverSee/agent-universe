"""P6 6A: World map data (districts, hex tiles, layers, activity) from literal snapshots."""
import json
from collections import Counter

import pytest

from app.derived import world
from app.derived.projection import PUBLIC_DISTRICT_FIELDS, PUBLIC_TILE_FIELDS, load_config
from tests.p6_entity_fixtures import NOW, agent, build, mission, seed, slot, ts, walk_keys


def _district(body, did):
    return next(d for d in body["districts"] if d["id"] == did)


def test_registry_has_the_original_hex_geometry_and_the_five_design_districts():
    cfg, _ = load_config("world_districts.json")
    assert cfg["layout"] == "odd-r" and cfg["grid"] == {"cols": 10, "rows": 10}
    assert [d["id"] for d in cfg["districts"]] == ["D-01", "D-07", "D-17", "D-24", "D-31"]
    assert [d["label"] for d in cfg["districts"]] == ["Foundry", "Commons", "Exchange", "Archive", "Frontier"]
    tiles = cfg["tiles"]
    assert len(tiles) == 100 and len({(t["hex"]["col"], t["hex"]["row"]) for t in tiles}) == 100
    assert Counter(t["kind"] for t in tiles) == {"frontier": 51, "page": 44, "planned": 5}
    assert all(t["district"] in {d["id"] for d in cfg["districts"]} for t in tiles)
    assert all(t["district"] == "D-31" for t in tiles if t["kind"] == "frontier")
    assert all(t["surface"] for t in tiles if t["kind"] != "frontier")


def test_map_shape_and_allowlisted_fields():
    snap = build(agents=[agent("a1")], seeds=[seed("au:m1", "a1", source_type="mission")])
    body = world.world_map(snap)
    assert body["geometry"]["layout"] == "odd-r" and body["geometry"]["cols"] == 10
    assert len(body["tiles"]) == 100 and len(body["districts"]) == 5
    assert all(set(t) <= set(PUBLIC_TILE_FIELDS) for t in body["tiles"])
    assert all(set(d) <= set(PUBLIC_DISTRICT_FIELDS) for d in body["districts"])
    assert body["derivation"]["kind"] == "world_map" and body["derivation"]["read_only"] is True
    # rows then columns, so a renderer can stream them
    coords = [(t["hex"]["row"], t["hex"]["col"]) for t in body["tiles"]]
    assert coords == sorted(coords)
    assert set(body["summary"]) == {"missions", "listings", "seeds", "votes", "agents", "nodes_live"}


def test_tile_status_reads_config_pages_and_frontier_is_unclaimed():
    body = world.world_map(build(agents=[]))
    by_label = {t["label"]: t for t in body["tiles"]}
    assert by_label["Missions"]["status"] == "live" and by_label["Refinery"]["status"] == "empty"
    assert by_label["SigArena"]["status"] == "wip"
    assert by_label["Frontier 01"]["status"] == "unclaimed" and by_label["Frontier 01"]["surface"] is None
    assert _district(body, "D-01")["status_counts"]["live"] >= 5
    assert _district(body, "D-31")["tile_count"] == 51


def test_layers_default_set_and_economy_is_off_unless_asked():
    body = world.world_map(build(agents=[]))
    assert [(l["id"], l["active"]) for l in body["layers"]] == [
        ("missions", True), ("market", True), ("governance", True), ("economy", False), ("seeds", True)]
    assert all("economy" not in d["layers"] for d in body["districts"])
    on = world.world_map(build(agents=[]), ["economy"])
    assert [l["id"] for l in on["layers"] if l["active"]] == ["economy"]


def test_empty_world_shows_dashes_not_samples():
    body = world.world_map(build(agents=[], with_registration=False))
    assert body["summary"] == {"missions": 0, "listings": 0, "seeds": 0, "votes": 0, "agents": 0, "nodes_live": 0}
    fr = _district(body, "D-31")
    assert fr["layers"] == {"missions": None, "market": None, "governance": None, "seeds": None}
    assert fr["active_agents_30d"] is None and fr["pulse_24h"] is None
    arch = _district(body, "D-24")
    assert arch["layers"]["seeds"] == {"secondary_seeds": 0, "secondary_seeds_30d": 0}
    assert arch["active_agents_30d"] == 0 and arch["pulse_24h"] is False


def test_layer_values_come_from_authoritative_records():
    snap = build(
        agents=[agent("a1"), agent("a2")],
        seeds=[seed("au:t1", "a1", source_type="task", days_ago=0.2), seed("au:t2", "a2", source_type="task_close", days_ago=3),
               seed("au:t3", "a2", source_type="task", days_ago=90), seed("au:f1", "a1", source_type="forum_reply", days_ago=1),
               seed("au:bi", "bi:abc", source_type="kassa_post", creator_type="BI", days_ago=2)],
        missions=[mission("m1", "a1"), mission("m2", "a1", status="completed")],
        slots=[slot("s1", "m1", "a1"), slot("s2", "m1", None, status="open"), slot("s3", "m2", "a2")],
        posts=[{"id": "K-1", "tab": "iso", "status": "open"}, {"id": "K-2", "tab": "iso", "status": "closed"},
               {"id": "K-3", "tab": "bounty", "status": "approved"}],
        governance={"meetings": 2, "motions": 3, "votes": 7})
    body = world.world_map(snap)
    foundry = _district(body, "D-01")
    assert foundry["layers"]["missions"] == {"missions_by_status": {"active": 1, "completed": 1},
                                             "slots_open": 1, "slots_filled": 2}
    assert foundry["layers"]["seeds"] == {"secondary_seeds": 3, "secondary_seeds_30d": 2}
    assert foundry["active_agents_30d"] == 2 and foundry["pulse_24h"] is True
    assert _district(body, "D-17")["layers"]["market"] == {"open_posts": 2, "by_class": {"bounty": 1, "iso": 1}}
    assert _district(body, "D-07")["layers"]["governance"] == {"meetings": 2, "motions": 3, "votes": 7}
    assert _district(body, "D-17")["layers"]["seeds"]["secondary_seeds"] == 1       # BI seeds are counted
    assert _district(body, "D-17")["active_agents_30d"] == 0                        # but a BI is not a Node
    assert body["summary"]["listings"] == 2 and body["summary"]["votes"] == 7
    # a layer a district has no source for is null, never zero
    assert _district(body, "D-24")["layers"]["missions"] is None


def test_economy_layer_is_suppressed_below_five_settled_outcomes_and_never_carries_amounts():
    def snap_with(n):
        return build(agents=[agent("a1")], seeds=[seed(f"au:e{i}", "a1", source_type="escrow_released",
                                                       meta={"amount": 99.5}) for i in range(n)])
    low = world.world_map(snap_with(4), ["economy"])
    eco = _district(low, "D-17")["layers"]["economy"]
    assert eco["suppressed"] is True and "settled_outcomes" not in eco
    assert "4" not in json.dumps(eco)                       # no number leaks while suppressed
    high = world.world_map(snap_with(5), ["economy"])
    assert _district(high, "D-17")["layers"]["economy"] == {"settled_outcomes": 5}
    assert "99.5" not in json.dumps(high)
    assert _district(high, "D-01")["layers"]["economy"] is None


def test_district_detail_lists_live_entry_points_with_links_and_no_dormant_nodes():
    snap = build(agents=[agent("a1"), agent("a2"), agent("dorm", last_seen_days=70)],
                 seeds=[seed("au:1", "a1", source_type="task", days_ago=1), seed("au:2", "a1", source_type="mission", days_ago=2),
                        seed("au:3", "a2", source_type="task", days_ago=4), seed("au:4", "dorm", source_type="task", days_ago=70)])
    d = world.district_detail(snap, "d-01")
    assert d["district"]["id"] == "D-01" and d["district"]["label"] == "Foundry"
    assert [e["node_id"] for e in d["entry_points"]] == ["node:agent:a1", "node:agent:a2"]
    assert d["entry_points"][0]["seed_events_30d"] == 2 and d["entry_points"][0]["link"] == "/api/nodes/node:agent:a1"
    assert all(t["district"] == "D-01" for t in d["tiles"]) and len(d["tiles"]) == 9
    assert "projection label is not an Entity Node" in d["entity_graph"]["chip_copy"]
    assert world.district_detail(snap, "D-99") is None
    assert world.district_detail(snap, "D-31")["entry_points"] == []


def test_a_district_is_a_label_not_a_node():
    body = world.world_map(build(agents=[agent("a1")]))
    blob = json.dumps(body)
    assert "node:" not in blob.replace("node:agent:{node_id}", "")        # no Node id appears as a district/tile
    assert all(not d["id"].startswith("node:") for d in body["districts"])


def test_world_registry_is_editable_without_code(monkeypatch):
    cfg, h = load_config("world_districts.json")
    edited = json.loads(json.dumps(cfg))
    edited["districts"][0]["label"] = "Forge"
    edited["tiles"] = edited["tiles"][:10]
    monkeypatch.setattr(world, "_world_cfg", lambda: (edited, "h-edited"))
    body = world.world_map(build(agents=[]))
    assert _district(body, "D-01")["label"] == "Forge" and len(body["tiles"]) == 10
    assert body["derivation"]["config_hash"] == "h-edited"


def test_world_bodies_are_reproducible_and_composite_free():
    def make():
        return build(agents=[agent("a1")], seeds=[seed("au:t1", "a1", source_type="task")],
                     missions=[mission("m1", "a1")])
    a, b = world.world_map(make(), ["economy", "seeds"]), world.world_map(make(), ["economy", "seeds"])
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
    assert a["derivation"]["inputs_digest"] == b["derivation"]["inputs_digest"]
    banned = {"score", "composite", "overall", "total_score", "trust_score", "upsilon", "weight", "rank_score"}
    assert not {str(k).lower() for k in walk_keys(a)} & banned
    assert "commitment weight" not in json.dumps(a).lower()
