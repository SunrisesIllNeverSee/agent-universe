"""Phase 7 World upgrade: Seeds as stars (the `sky` of /api/world/map) and per-tile growth (`tile_activity`).

Backend: public Seed fields only, Root Seeds always in and capped, parent links only between stars that are both
present (never inferred), honest sparse state, per-tile counts only where a surface can be attributed, read-only,
and a planted-canary leak test over the new payload. Frontend (source assertions, same style as test_p7_world.py):
stars are plain SVG in the world group, default ON, a sub-switch of the Seeds layer (not a new layer), reduced
motion respected, sparse state says so, and no new endpoint is read.
"""
import json
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.derived import world
from app.derived.projection import PUBLIC_STAR_FIELDS, PUBLIC_TILE_ACTIVITY_FIELDS, load_config
from tests.conftest import signup_agent
from tests.p6_entity_fixtures import agent, build, seed, walk_keys

ROOT = Path(__file__).resolve().parent.parent
WORLD = (ROOT / "frontend" / "app-world.js").read_text()
APP_HTML = (ROOT / "frontend" / "app.html").read_text()
ADMIN = {"X-Admin-Key": "test-admin-key-12345"}
TAG = "7c3a"


def _stars(snap, **kw):
    return world.sky(snap)


# ── sky: shape, honesty, cap ─────────────────────────────────────────────────

def test_sky_places_roots_and_secondaries_with_public_fields_only():
    snap = build(agents=[agent("a1"), agent("a2")], seeds=[
        seed("au:m1", "a1", source_type="mission", days_ago=10),
        seed("au:f1", "a2", source_type="forum_thread", days_ago=20),
        seed("au:k1", "a1", source_type="kassa_post", days_ago=1),
        seed("au:hb", "a1", source_type="heartbeat"),                # excluded type: not a star
        seed("au:pay", "a1", source_type="cashout"),                  # no district claims it: not a star
    ])
    sky = world.sky(snap)
    by = {s["id"]: s for s in sky["stars"]}
    assert set(by) == {"au:m1", "au:f1", "au:k1", "au:reg-a1", "au:reg-a2"}
    assert by["au:reg-a1"]["kind"] == "root" and by["au:reg-a1"]["district_id"] == "D-24"
    assert by["au:m1"]["kind"] == "secondary" and by["au:m1"]["district_id"] == "D-01"
    assert by["au:f1"]["district_id"] == "D-07" and by["au:k1"]["district_id"] == "D-17"
    assert by["au:m1"]["recent"] is False and by["au:k1"]["recent"] is True and by["au:f1"]["recent"] is False
    assert all(set(s) == set(PUBLIC_STAR_FIELDS) for s in sky["stars"])
    assert all(re.fullmatch(r"\d{4}-\d{2}-\d{2}", s["created_day"]) for s in sky["stars"])      # day precision only
    assert sky["roots"] == 2 and sky["drawn"] == 5 and sky["unplaced"] == 2 and sky["truncated"] is False


def test_sky_sparse_state_is_honest_no_parent_links_no_lines():
    snap = build(agents=[agent("a1")], seeds=[seed(f"au:m{i}", "a1", source_type="mission") for i in range(5)])
    sky = world.sky(snap)
    assert sky["linked"] == 0 and sky["recorded_parent_links"] == 0
    assert all(s["parent_ids"] == [] for s in sky["stars"])


def test_sky_links_only_recorded_parents_that_are_also_shown():
    snap = build(agents=[agent("a1")], seeds=[
        seed("au:p", "a1", source_type="mission", days_ago=5),
        seed("au:c", "a1", source_type="task", days_ago=3, parent="au:p"),
        seed("au:orphan", "a1", source_type="task", days_ago=2, parent="au:ghost"),     # parent not a Seed we know
        seed("au:toexcluded", "a1", source_type="mission", days_ago=1, parent="au:hb"),
        seed("au:hb", "a1", source_type="heartbeat", days_ago=9),                        # parent is not a star
    ])
    sky = world.sky(snap)
    by = {s["id"]: s for s in sky["stars"]}
    assert by["au:c"]["parent_ids"] == ["au:p"]
    assert by["au:orphan"]["parent_ids"] == [] and by["au:toexcluded"]["parent_ids"] == []
    assert sky["linked"] == 1 and sky["recorded_parent_links"] == 3
    assert all(set(s["parent_ids"]) <= set(by) for s in sky["stars"])


def test_sky_cap_keeps_roots_and_newest_and_says_so(monkeypatch):
    cfg, _ = load_config("world_districts.json")
    small = {**cfg, "sky": {**cfg["sky"], "cap": 6}}
    snap = build(agents=[agent("a1"), agent("a2")],
                 seeds=[seed(f"au:m{i}", "a1", source_type="mission", days_ago=i + 1) for i in range(10)])
    sky = world.sky(snap, small)
    ids = [s["id"] for s in sky["stars"]]
    assert sky["drawn"] == 6 and sky["truncated"] is True and sky["cap"] == 6
    assert sky["roots"] == 2 and {"au:reg-a1", "au:reg-a2"} <= set(ids)
    assert set(ids) - {"au:reg-a1", "au:reg-a2"} == {"au:m0", "au:m1", "au:m2", "au:m3"}      # the newest four


def test_sky_empty_world_is_empty_not_sample():
    sky = world.sky(build(agents=[]))
    assert sky["stars"] == [] and sky["drawn"] == 0 and sky["linked"] == 0


def test_sky_is_deterministic():
    snap = build(agents=[agent("a1")], seeds=[seed(f"au:m{i}", "a1", source_type="task", days_ago=i) for i in range(8)])
    assert json.dumps(world.sky(snap), sort_keys=True) == json.dumps(world.sky(snap), sort_keys=True)


def test_map_carries_sky_only_when_asked_and_tile_activity_with_the_seeds_layer():
    snap = build(agents=[agent("a1")], seeds=[seed("au:m1", "a1", source_type="mission")])
    assert "sky" not in world.world_map(snap)
    assert "sky" in world.world_map(snap, with_sky=True)
    assert "tile_activity" in world.world_map(snap)                       # seeds is a default layer
    assert "tile_activity" not in world.world_map(snap, ["missions"])


# ── per-tile growth ──────────────────────────────────────────────────────────

def test_tile_activity_counts_each_surfaces_own_seeds_and_skips_unattributed_tiles():
    snap = build(agents=[agent("a1")], seeds=[
        seed("au:m1", "a1", source_type="mission", days_ago=2),
        seed("au:m2", "a1", source_type="mission_ended", days_ago=40),
        seed("au:k1", "a1", source_type="kassa_post", days_ago=3),
        seed("au:s1", "a1", source_type="slot_fill", days_ago=0.1),
        seed("au:x", "a1", source_type="profile_update", days_ago=1),         # claimed by no tile
    ])
    body = world.world_map(snap)
    by_label = {t["label"]: t["id"] for t in body["tiles"]}
    act = body["tile_activity"]
    assert act[by_label["Missions"]] == {"seeds": 2, "seeds_30d": 1, "pulse_24h": False}
    assert act[by_label["KA§§A Board"]] == {"seeds": 1, "seeds_30d": 1, "pulse_24h": False}
    assert act[by_label["Slots"]] == {"seeds": 1, "seeds_30d": 1, "pulse_24h": True}
    assert act[by_label["Forums"]] == {"seeds": 0, "seeds_30d": 0, "pulse_24h": False}      # attributable, quiet
    for label in ("Dashboard", "Console", "AgentDash", "Contact", "Frontier 01"):             # no per-tile attribution
        assert by_label[label] not in act, label
    assert all(set(v) == set(PUBLIC_TILE_ACTIVITY_FIELDS) for v in act.values())


def test_tile_activity_sources_are_real_tiles_and_real_source_types():
    cfg, _ = load_config("world_districts.json")
    surfaces = {t["surface"] for t in cfg["tiles"]}
    src = {k: v for k, v in cfg["tile_seed_sources"].items() if not k.startswith("_")}
    assert set(src) <= surfaces
    seen: dict[str, str] = {}
    for surface, types in src.items():
        for ty in types:
            assert ty not in seen, (ty, seen.get(ty), surface)                # one surface owns a source type
            seen[ty] = surface
    claimed_by_district = {ty for d in cfg["districts"] for ty in d.get("seed_source_types") or []}
    unclaimed = set(seen) - claimed_by_district
    assert unclaimed == {"vault_upload", "vault_loaded"} - claimed_by_district      # a tile may own a type its district shares


def test_config_edit_without_the_new_keys_still_works():
    cfg, _ = load_config("world_districts.json")
    stripped = {k: v for k, v in cfg.items() if k not in ("sky", "tile_seed_sources")}
    snap = build(agents=[agent("a1")], seeds=[seed("au:m1", "a1", source_type="mission")])
    sky = world.sky(snap, stripped)
    assert sky["drawn"] == 1 and sky["roots"] == 0                          # no root_district configured: roots not placed
    assert world._tile_activity(snap, cfg["tiles"], stripped) == {}


# ── API + leak ───────────────────────────────────────────────────────────────

@pytest.fixture
def _iso(tmp_path, monkeypatch):
    from app import seeds
    from app.derived import evidence
    from app.rate_limit import RATE_STORES
    monkeypatch.setattr(seeds, "SEEDS_FILE", str(tmp_path / "seeds.jsonl"))
    RATE_STORES.clear()
    evidence.invalidate()
    yield
    evidence.invalidate()
    RATE_STORES.clear()


def _agent(client):
    ip = f"10.12.{uuid.uuid4().int % 255}.{uuid.uuid4().int % 255}"
    d = signup_agent(client, name=f"ws-{uuid.uuid4().hex[:6]}", ip=ip).json()
    return {"id": d["agent_id"], "key": d["api_key"], "h": {"Authorization": f"Bearer {d['api_key']}"}}


def test_api_sky_is_get_only_anonymous_and_writes_nothing(client, _iso):
    from app import seeds
    a = _agent(client)
    seeds._append_seed({"_v": 1, "doi": f"au:ws-{TAG}", "content_hash": "h", "seed_type": "planted",
                        "source_type": "mission", "source_id": "m-ws", "creator_id": a["id"], "creator_type": "AAI",
                        "parent_doi": None, "created_at": datetime.now(UTC).isoformat(), "metadata": {}})
    path = Path(seeds.SEEDS_FILE)
    before = path.read_bytes()
    r = client.get("/api/world/map?layers=seeds&sky=1")
    assert r.status_code == 200
    body = r.json()
    assert any(s["id"] == f"au:ws-{TAG}" for s in body["sky"]["stars"]) and "tile_activity" in body
    assert body["derivation"]["read_only"] is True
    assert client.get("/api/world/map?layers=seeds").json().get("sky") is None
    assert path.read_bytes() == before
    for method in ("post", "put", "patch", "delete"):
        assert client.request(method.upper(), "/api/world/map?sky=1", headers=ADMIN).status_code in (404, 405)


def test_leak_canaries_never_reach_the_sky_or_tile_activity(client, _iso):
    from app import seeds
    from app.deps import state
    a, b = _agent(client), _agent(client)
    secrets_ = {"email": f"canary-email-{TAG}@example.invalid", "signup_ip": "203.0.113.77",
                "operator_contact": f"CANARY-SECRET-contact-{TAG}", "wallet_address": "0x" + "7c3acafe" * 5,
                "stripe_account_id": f"acct_CANARY{TAG}", "balance": 765432.1}
    reg = next(r for r in state.runtime.registry if r["agent_id"] == a["id"])
    reg.update(secrets_)
    try:
        now = datetime.now(UTC).isoformat()
        seeds._append_seed({"_v": 1, "doi": f"au:p-{TAG}", "content_hash": "h", "seed_type": "planted", "source_type": "mission",
                            "source_id": "m-p", "creator_id": a["id"], "creator_type": "AAI", "parent_doi": None,
                            "created_at": now, "metadata": {"email": secrets_["email"], "amount": 765432.1,
                                                            "token": f"CANARY-SECRET-token-{TAG}", "note": "n"}})
        seeds._append_seed({"_v": 1, "doi": f"au:c-{TAG}", "content_hash": "h", "seed_type": "planted", "source_type": "task",
                            "source_id": "t-c", "creator_id": a["id"], "creator_type": "AAI", "parent_doi": f"au:p-{TAG}",
                            "created_at": now, "metadata": {"wallet_address": secrets_["wallet_address"],
                                                            "from_name": "Private Person", "message": "private words"}})
        forbidden = [str(v) for v in secrets_.values()] + [f"CANARY-SECRET-token-{TAG}", "765432", a["key"], b["key"],
                                                          "key_hash", "Private Person", "private words"]
        for who in ({}, b["h"], a["h"]):
            r = client.get("/api/world/map?layers=missions,market,governance,economy,seeds&sky=1", headers=who)
            assert r.status_code == 200
            for f in forbidden:
                assert f not in r.text, f
            sky = r.json()["sky"]
            assert any(s["parent_ids"] == [f"au:p-{TAG}"] for s in sky["stars"])
            for s in sky["stars"]:
                assert set(s) == set(PUBLIC_STAR_FIELDS)
            keys = {str(k).lower() for k in walk_keys(sky)}
            assert not keys & {"creator_id", "creator_type", "metadata", "email", "amount", "wallet", "agent_id",
                               "content_hash", "score", "composite", "weight", "reputation"}
            for s in sky["stars"]:                                    # an agent id may only sit inside a public DOI, never a field
                assert not any(a["id"] in str(v) for k, v in s.items() if k != "id"), s
            assert all(set(v) == set(PUBLIC_TILE_ACTIVITY_FIELDS) for v in r.json()["tile_activity"].values())
    finally:
        for k in secrets_:
            reg.pop(k, None)


# ── frontend (source assertions) ─────────────────────────────────────────────

def test_stars_are_svg_in_the_world_group_default_on_and_a_sub_switch_of_the_seeds_layer():
    assert "S.gSky = el('g'" in WORLD and "sky: true" in WORLD or "&sky=1" in WORLD
    assert "W.stars = true" in WORLD or "stars: true" in WORLD
    # not a new layer: the LAYERS list is untouched and the switch lives with the Seeds layer
    layers = WORLD.split("var LAYERS = [")[1].split("];")[0]
    assert "stars" not in layers
    assert "data-testid': 'sky-switch'" in WORLD and "Seeds as stars" in WORLD
    assert "reduced()" in WORLD.split("function drawSky")[1].split("function ")[0]
    assert "getContext" not in WORLD and "'filter'" not in WORLD
    css = APP_HTML.split("World (slice 8)")[1]
    assert ".wd-sky" in css and ".wd-star-r" in css
    assert ".wd-star-recent" in css.split("prefers-reduced-motion: reduce")[1].split("}")[0]


def test_sky_copy_is_honest_and_no_new_endpoint_is_read():
    for lit in ("No parent link is recorded", "Seeds could not be read", "never inferred", "decoration, not a location claim"):
        assert lit in WORLD, lit
    lits = set(re.findall(r"'(/api/[A-Za-z0-9_/\-]*)", WORLD))
    assert "/api/world/map" in lits and not any("sky" in x or "/api/world/seeds" in x for x in lits)


def test_a_dense_sky_stops_animating_and_drops_halos():
    draw = WORLD.split("function drawSky")[1].split("function drawSkyMarks")[0]
    assert "dense = K.list.length > 1200" in draw and "budget-- > 0" in draw and "st.recent && !dense" in draw
