"""Phase 7 slice 8: the native WORLD canvas (◎), the work hex map, on the real 6A Entity / Ecosystem projections.

Backend contract (real stores): every payload field the canvas reads exists with the shape it expects, the
public ones carry no private data, ECONOMY follows the suppression rule, and the data the markers sit on
(missions, slots, KA§§A posts) has the keys the canvas filters on. Frontend (source assertions, same style as
test_p7_rank.py): the canvas calls only registered GET endpoints and never writes, never draws a Node on the
map, never invents numbers, honors reduced motion, uses no third-party code and no filter effects, validates
its deep links, and the classic maps stay reachable.
"""
import json
import re
import uuid
from pathlib import Path

import pytest

from tests.conftest import signup_agent

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"
WORLD = (FRONTEND / "app-world.js").read_text()
APP_JS = (FRONTEND / "app.js").read_text()
APP_HTML = (FRONTEND / "app.html").read_text()
SKILL = (FRONTEND / "skill.md").read_text()
CFG = json.loads((ROOT / "config" / "world_districts.json").read_text())

API_LITERALS = {
    "/api/world/map", "/api/world/districts/", "/api/nodes", "/api/nodes/", "/api/missions", "/api/slots",
    "/api/kassa/posts", "/api/switchboard/suggestions/work", "/api/seeds",
}


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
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
    ip = f"10.8.{uuid.uuid4().int % 255}.{uuid.uuid4().int % 255}"
    d = signup_agent(client, name=f"w8-{uuid.uuid4().hex[:6]}", ip=ip).json()
    return {"id": d["agent_id"], "key": d["api_key"], "nid": f"node:agent:{d['agent_id']}"}


def _post(owner_agent_id=None, email="poster-w8@example.invalid", tab="iso"):
    from datetime import UTC, datetime

    from app.deps import state
    pid = f"K-{uuid.uuid4().hex[:8]}"
    now = datetime.now(UTC).isoformat()
    state.kassa.insert_post({"id": pid, "tab": tab, "title": f"Post {pid}", "tag": "t", "body": "b", "from_name": "P",
                             "from_email": email, "created_at": now, "updated_at": now, "poster_agent_id": owner_agent_id})
    return pid


# ── backend: what the canvas reads ───────────────────────────────────────────

def test_world_map_payload_has_exactly_what_the_canvas_reads(client):
    _agent(client)
    b = client.get("/api/world/map?layers=missions,market,governance,seeds").json()
    g = b["geometry"]
    assert g["layout"] == "odd-r" and g["orientation"] == "pointy-top" and isinstance(g["cols"], int) and isinstance(g["rows"], int)
    assert {"missions", "listings", "seeds", "votes", "agents", "nodes_live"} == set(b["summary"])
    assert len(b["tiles"]) == 100
    for t in b["tiles"]:
        assert {"id", "hex", "label", "district", "surface", "kind", "status"} <= set(t)
        assert isinstance(t["hex"]["col"], int) and isinstance(t["hex"]["row"], int)
        assert t["kind"] in ("page", "planned", "frontier") and t["status"] in ("live", "wip", "empty", "unclaimed", "planned", "unknown")
        assert re.fullmatch(r"T-\d+-\d+", t["id"])                       # the canvas treats T-* as a tile id
    ids = {d["id"] for d in b["districts"]}
    assert ids == {"D-01", "D-07", "D-17", "D-24", "D-31"} and all(t["district"] in ids for t in b["tiles"])
    for d in b["districts"]:
        assert {"id", "label", "zone", "blurb", "tile_count", "status_counts", "layers", "active_agents_30d", "pulse_24h"} <= set(d)
        assert re.fullmatch(r"D-\d+", d["id"])                           # and D-* as a district id
    # layer shapes the pills and inspector rows read
    d01 = next(d for d in b["districts"] if d["id"] == "D-01")["layers"]
    assert "missions_by_status" in d01["missions"] and {"slots_open", "slots_filled"} <= set(d01["missions"])
    d17 = next(d for d in b["districts"] if d["id"] == "D-17")["layers"]
    assert {"open_posts", "by_class"} <= set(d17["market"])
    d07 = next(d for d in b["districts"] if d["id"] == "D-07")["layers"]
    assert {"meetings", "motions", "votes"} <= set(d07["governance"])
    assert {"secondary_seeds", "secondary_seeds_30d"} <= set(d01["seeds"])
    assert b["entity_graph"]["node_api"] == "/api/nodes/{node_id}"
    # the layer ids the canvas asks for are exactly the API's
    assert {l["id"] for l in b["layers"]} == {"missions", "market", "governance", "economy", "seeds"}
    api_ids = re.findall(r"\{ id: '(\w+)', label: '\w+', def: (?:true|false), api: true", WORLD)
    assert set(api_ids) == {l["id"] for l in b["layers"]}


def test_annotation_chips_match_the_servers_copy(client):
    chips = client.get("/api/world/districts/D-01").json()["entity_graph"]["chip_copy"]
    local = re.findall(r"'([^']+)'", WORLD.split("var CHIP_COPY = [")[1].split("];")[0])
    assert local == chips == ["projection label is not an Entity Node", "read-only derived projection", "runtime provenance Seed",
                              "Town Hall is not formal governance"]


def test_frontier_and_empty_districts_read_null_never_a_sample(client):
    b = client.get("/api/world/map?layers=missions,market,governance,seeds").json()
    fr = next(d for d in b["districts"] if d["id"] == "D-31")
    assert fr["active_agents_30d"] is None and fr["pulse_24h"] is None and fr["layers"]["seeds"] is None
    assert all(t["status"] == "unclaimed" and t["surface"] is None for t in b["tiles"] if t["kind"] == "frontier")
    # the canvas turns null into a dash and never into zero
    assert "isNum(d.active_agents_30d)" in WORLD and "L.seeds && isNum(L.seeds.secondary_seeds)" in WORLD


def test_economy_is_a_count_that_is_suppressed_under_five(client):
    _agent(client)
    eco = client.get("/api/world/map?layers=economy").json()
    d17 = next(d for d in eco["districts"] if d["id"] == "D-17")["layers"]["economy"]
    assert d17["suppressed"] is True and "settled_outcomes" not in d17 and d17.get("reason")
    # the canvas reads only those keys and prints no amount
    assert "L.economy.suppressed" in WORLD and "L.economy.settled_outcomes" in WORLD and "ec.reason" in WORLD
    for bad in (".amount", ".balance", ".credits", ".revenue", ".payout", ".price", ".fee"):
        assert bad not in WORLD, bad
    assert "'amount'" not in WORLD and "\"amount\"" not in WORLD
    assert "'economy', label: 'Economy', def: false" in WORLD         # off by default


def test_district_detail_and_node_routes_have_what_the_chain_reads(client):
    a = _agent(client)
    det = client.get("/api/world/districts/D-01").json()
    assert {"district", "tiles", "entry_points"} <= set(det)
    for ep in det["entry_points"]:
        assert {"node_id", "canonical_name", "seed_events_30d"} <= set(ep)
    lst = client.get("/api/nodes?limit=200").json()
    assert {"nodes", "total"} <= set(lst)
    n = next(x for x in lst["nodes"] if x["node"]["node_id"] == a["nid"])
    assert {"entity_type", "canonical_name", "verification_state"} <= set(n["entity"])
    assert {"node_id", "status", "root_anchor", "root_seed_doi", "secondary_seed_count", "created_at", "last_activity_at", "node_origin"} <= set(n["node"])
    d = client.get(f"/api/nodes/{a['nid']}").json()
    assert {"entity", "node"} <= set(d) and d["node"]["status"] in ("provisional_active", "active", "dormant", "inactive")
    root = client.get(f"/api/nodes/{a['nid']}/seeds?kind=root&limit=3").json()
    sec = client.get(f"/api/nodes/{a['nid']}/seeds?kind=secondary&limit=4").json()
    assert isinstance(root["seeds"], list) and isinstance(sec["seeds"], list) and "source_type" in root["seeds"][0]
    rel = client.get(f"/api/nodes/{a['nid']}/relations").json()
    assert isinstance(rel["relations"], list)
    eco = client.get(f"/api/nodes/{a['nid']}/ecosystem").json()
    assert {"node_id", "active_relationships", "growth_metrics", "signals"} <= set(eco)
    assert {"new_secondary_seeds_30d", "new_nodes_30d"} <= set(eco["growth_metrics"])
    assert eco["signals"]["state"] == "pending_refinery"             # the ecosystem never holds a score
    lin = client.get(f"/api/nodes/{a['nid']}/lineage").json()
    assert isinstance(lin["chains"], list) and "chain_count" in lin


def test_a_relation_between_nodes_has_the_keys_the_ego_graph_reads():
    from app.derived import nodes
    from tests.p6_entity_fixtures import agent, agreement, build, seed
    snap = build(agents=[agent("a1"), agent("a2")],
                 seeds=[seed("au:x1", "a1", source_type="work_entry_agreement"), seed("au:x2", "a2", source_type="work_entry_agreement")],
                 agreements=[agreement("ag1", "a1", "a2", "completed", ["au:x1", "au:x2"])])
    rels = nodes.node_relations(snap, nodes.resolve(snap, "a1"))["relations"]
    assert rels, "a completed Agreement between two agents is a public worked_with relation"
    r = rels[0]
    assert {"relation_id", "source_node_id", "target_node_id", "target_entity_ref", "relation_type"} <= set(r)
    assert r["relation_type"] == "worked_with" and r["economic_terms_id"] is None          # no money on any edge
    # the canvas colours exactly the relation kinds the projection can emit
    for key in ("worked_with", "staffed", "referred", "built_on"):
        assert key in WORLD, key
    # an edge to an outside party has no node id, and the ego graph draws it as an unnamed party
    assert "rels[k].id ? 6 : 4" in WORLD and "'outside party'" in WORLD


def test_work_the_markers_sit_on_has_the_keys_the_canvas_filters_on(client):
    pid = _post(tab="bounties")
    posts = client.get("/api/kassa/posts?limit=200").json()
    row = next(p for p in (posts if isinstance(posts, list) else posts["posts"]) if p["id"] == pid)
    assert {"id", "tab", "title", "status"} <= set(row) and row["status"] == "open"
    ms = client.get("/api/missions").json()
    assert isinstance(ms["missions"], list)
    sl = client.get("/api/slots").json()
    assert isinstance(sl["slots"], list)
    # markers sit on the tile of the surface where the work opens: every such surface is a real tile
    surfaces = {t["surface"] for t in CFG["tiles"] if t["surface"]}
    post_tile = dict(re.findall(r"(\w+): '(/[\w\-]+)'", WORLD.split("var POST_TILE = {")[1].split("};")[0]))
    assert set(post_tile) == {"iso", "contributions", "bounties", "services", "hiring", "products"}
    assert set(post_tile.values()) | {"/missions", "/kassa"} <= surfaces
    landmarks = set(re.findall(r"'(/[\w\-]+)': 1", WORLD.split("var LANDMARK = {")[1].split("};")[0]))
    assert landmarks <= surfaces
    zones = {d["zone"] for d in CFG["districts"] if d["id"] != "D-31"}
    enter = set(re.findall(r"(\w+): \{ mode: '\w+', label", WORLD.split("var ZONE_ENTER = {")[1].split("};")[0]))
    assert enter == zones                                             # every claimed zone has an Enter target, Frontier has none


def test_nothing_the_canvas_reads_leaks_private_data(client):
    secrets = {"email": "w8-poster-9f2@example.invalid", "ip": "203.0.113.88"}
    a = _agent(client)
    _post(owner_agent_id=a["id"], email=secrets["email"])
    paths = ["/api/world/map?layers=missions,market,governance,economy,seeds", "/api/world/districts/D-17", "/api/world/districts/D-01",
             "/api/nodes?limit=200", f"/api/nodes/{a['nid']}", f"/api/nodes/{a['nid']}/seeds", f"/api/nodes/{a['nid']}/relations",
             f"/api/nodes/{a['nid']}/ecosystem", f"/api/nodes/{a['nid']}/lineage", "/api/kassa/posts?limit=200"]
    text = "".join(client.get(p).text for p in paths)
    assert secrets["email"] not in text and secrets["ip"] not in text and a["key"] not in text
    for key in ("key_hash", "signup_ip", "operator_contact", "wallet_address", "balance", "amount"):
        assert f'"{key}"' not in text, key


# ── frontend: the canvas is native, registered and served ───────────────────

def test_world_is_a_native_canvas_and_the_classic_maps_stay():
    assert "world:    { mod: 'SIGNOMY_WORLD', label: 'World', own: ['/world'], keys: ['view', 'sel', 'node'] }" in APP_JS
    assert "window.SIGNOMY_WORLD = (function" in WORLD
    assert APP_HTML.index("/assets/app.js") < APP_HTML.index("/assets/app-world.js")
    menu = json.loads((ROOT / "config" / "pages.json").read_text())["menu"]
    world = next(m for m in menu["modes"] if m["id"] == "world")
    assert world["glyph"] == "◎" and world["href"] == "/world" and "/world" in world["paths"]
    # the earlier maps are untouched files at their own URLs, and the canvas links to both
    assert (FRONTEND / "kingdoms.html").exists() and (FRONTEND / "world.html").exists()
    assert "A.openHosted('/kingdoms')" in WORLD
    assert "h('a', { 'class': 'navitem', href: '/world', target: '_top' }" in WORLD
    home = next(m for m in menu["modes"] if m["id"] == "home")
    assert any(v["href"] == "/kingdoms" for v in home["views"])      # Districts Map is still a Home view


def test_world_regions_follow_the_design():
    views = re.findall(r"\{ id: '(\w+)', label: '([\w ]+)' \}", WORLD.split("var VIEWS = [")[1].split("];")[0])
    assert views == [("atlas", "Map"), ("districts", "Districts"), ("entities", "Entities"), ("work", "Work"), ("events", "Events")]
    # original layers, in order, plus the Switchboard ring (EXT) that needs a sign-in
    ids = re.findall(r"\{ id: '(\w+)', label: '(\w+)'", WORLD.split("var LAYERS = [")[1].split("];")[0])
    assert ids == [("missions", "Missions"), ("market", "Market"), ("governance", "Governance"), ("economy", "Economy"), ("seeds", "Seeds"), ("switchboard", "Switchboard")]
    # the original inspector rows and actions, and the Projection Note, verbatim
    for lit in ("'District'", "'State'", "'Missions'", "'Market'", "'Governance'", "'Economy'", "'Provenance'", "'Entity Node'", "'Ecosystem'"):
        assert f"irow({lit}" in WORLD, lit
    for lit in ("Enter District", "Open Missions", "Open Market · KA§§A", "Call Town Hall", "View Seeds"):
        assert lit in WORLD, lit
    assert "World does not own parallel truth. Missions, market, governance, economy, and Seeds are projected from the same underlying state." in WORLD
    assert "Town Hall is not formal governance." in WORLD
    for lit in ("Kingdom map", "live object projection", "on · 24h activity", "Governance mesh", "Persistent governed city-state"):
        assert lit in WORLD, lit
    # the five districts keep the design's swatches
    assert re.findall(r"'(D-\d+)': \[", WORLD.split("var DC = {")[1].split("};")[0]) == ["D-01", "D-07", "D-17", "D-24", "D-31"]


def test_entity_chain_is_never_compressed():
    chain = WORLD.split("function chainBlock(e)")[1].split("function egoGraph")[0]
    steps = re.findall(r"stepRow\('[^']+', '([^']+)'", chain)
    assert steps[:6] == ["Entity", "Entity Node", "Root Seed", "Secondary Seeds", "Relations + Flows", "Ecosystem"]
    for lit in ("Node ≠ profile or listing", "Root Seed · missing", "never invented or back-filled", "no money on edges", "observed, not self-described"):
        assert lit in WORLD, lit
    # a missing Root Seed is shown missing
    assert "nd.root_anchor === 'present'" in WORLD


def test_nodes_are_not_drawn_on_the_map():
    scene = WORLD.split("function buildScene()")[1].split("// ── legend + minimap")[0]
    for bad in ("W.nodes", "node_id", "entry_points", "nodeD", "canonical_name", "pillar"):
        assert bad not in scene, bad
    assert "Nodes are NOT drawn on the map" in WORLD
    assert "District ≠ Entity Node" in WORLD


def test_world_calls_only_registered_get_endpoints(app):
    from fastapi.routing import APIRoute
    lits = {l.rstrip("/") + ("/" if l.endswith("/") else "") for l in re.findall(r"'(/api/[A-Za-z0-9_/\-]*)", WORLD)}
    assert lits == API_LITERALS, lits ^ API_LITERALS
    routes = [r for r in app.routes if isinstance(r, APIRoute)]
    for lit in lits:
        hits = [r for r in routes if (r.path == lit) or (lit.endswith("/") and r.path.startswith(lit) and r.path[len(lit):].startswith("{"))]
        assert hits and any("GET" in r.methods for r in hits), lit
        if lit not in ("/api/kassa/posts", "/api/missions"):         # these paths also take a POST (file a post, create a mission); the canvas never sends it
            assert all(r.methods == {"GET"} for r in hits), (lit, [(r.path, r.methods) for r in hits])


def test_world_reads_are_anonymous_except_the_one_caller_bound_read():
    calls = re.findall(r"A\.getJSON\((.*?)\)\.then", WORLD, re.S)
    assert len(calls) >= 12
    for call in calls:
        if "/api/switchboard/suggestions/work" in call:
            assert "anon" not in call, call
        else:
            assert "{ anon: true }" in call, call
    assert "if (!signedIn()) { W.sugRefs = null; return; }" in WORLD
    # the answer must be about the caller, and only an eligible suggestion rings a marker
    assert "b.caller.node_id === myNode()" in WORLD and "s.eligibility.eligible" in WORLD
    assert "X-Admin" not in WORLD and "/api/operator/" not in WORLD and "/api/refinery/me" not in WORLD and "/api/nodes/me" not in WORLD


def test_world_never_writes():
    assert "fetch(" not in WORLD and "method:" not in WORLD and "XMLHttpRequest" not in WORLD and "sendBeacon" not in WORLD
    assert not re.search(r"\b(POST|PUT|DELETE|PATCH)\b", WORLD)
    for bad in ("/api/work-entry", "/api/economy", "/withdraw", "/api/governance", "localStorage", "sessionStorage"):
        assert bad not in WORLD, bad
    # acting on something opens the existing page or flow
    for lit in ("A.go({ mode: 'missions' })", "A.go({ mode: 'kassa' })", "A.go({ mode: 'comms' })", "A.openHosted(route)", "A.go({ mode: 'kassa', post: w.id })"):
        assert lit in WORLD, lit
    assert "fail-closed" in WORLD or "A.allowedRoute(route)" in WORLD
    assert "this panel files nothing" in WORLD.lower()


def test_world_has_no_invented_numbers_and_no_design_samples():
    for m in ("Lorem", "Ledgerlight", "Frontier Survey", "ACME", "Acme", "M-017", "S-0095", "EL / ATLAS", "93 agents", "24 agents", "8.4K", "146 Seeds",
              "Math.random", ".email", "SAMPLE DATA"):
        assert m not in WORLD, m
    # no composite or score anywhere on the map
    for bad in (".composite", ".overall", "total_score", "weighted", "reputation", "rank_score"):
        assert bad not in WORLD, bad
    assert "Empty reads empty: no sample numbers." in WORLD
    # ground height is derived from status plus the district's Seeds on a log scale, and says so
    assert "Math.log(1 + d._seeds) / Math.log(1 + W.M.maxSeeds)" in WORLD and "Ground = tile status + district Seeds" in WORLD
    # hash() only varies a tile's tint and window pattern; it never feeds a number the canvas prints or a height
    lift = WORLD.split("function tileLift(t)")[1].split("function distOf")[0]
    assert "hash(" not in lift


def test_world_honors_reduced_motion_and_uses_no_heavy_effects():
    assert "prefers-reduced-motion: reduce" in APP_HTML.split("World (slice 8)")[1]
    assert "reduced() || !ms" in WORLD                                 # fly-to jumps instead of animating
    assert "document.body.classList.toggle('wd-rm', reduced())" in WORLD
    css = APP_HTML.split("World (slice 8)")[1]
    for sel in (".wd-flow", ".wd-pulse", ".wd-beam", ".wd-selr", ".wd-sug"):
        assert sel in css.split("prefers-reduced-motion: reduce")[1].split("}")[0], sel
    # plain SVG: no filter effects, no canvas, no WebGL, no library, no third-party host
    for bad in ("feGaussianBlur", "'filter'", "getContext", "WebGL", "three.js", "THREE.", "d3.", "http://", "https://", "cdn", "import(", "require("):
        if bad == "http://":
            assert WORLD.count("http://www.w3.org/2000/svg") == WORLD.count("http://")
        else:
            assert bad not in WORLD, bad
    assert "mix-blend-mode" not in WORLD


def test_world_builds_dom_from_text_never_innerhtml_with_data():
    for m in re.finditer(r"\.innerHTML\s*=\s*([^;]+);", WORLD):
        assert m.group(1).strip() == "''", m.group(0)
    assert "insertAdjacentHTML" not in WORLD and "document.write" not in WORLD and "eval(" not in WORLD


def test_world_deep_links_are_validated_and_served(client, tmp_root):
    from tests.test_p7_shell_app import _stage
    _stage(tmp_root)
    for url in ("/app?mode=world", "/app?mode=world&view=districts", "/app?mode=world&view=events", "/app?mode=world&sel=T-2-3",
                "/app?mode=world&sel=D-17&node=node:agent:agent-1", "/app?route=/world", "/app?mode=world&view=<script>"):
        assert client.get(url).status_code == 200, url
    assert "W.view = VIEWS.some(function (v) { return v.id === p.view; }) ? p.view : 'atlas';" in WORLD
    assert "W.sel = p.sel && SAFE_ID.test(p.sel) ? p.sel : '';" in WORLD
    assert "W.node = p.node && SAFE_ID.test(p.node) ? p.node : '';" in WORLD
    assert "A.setNativeState({ view: W.view, sel: W.sel, node: W.node, push: push })" in WORLD
    # ids that reach the DOM as attributes or URLs were checked first
    assert "SAFE_ID.test(String(m.id))" in WORLD and "SAFE_ID.test(String(p.id))" in WORLD
    # the classic hosted /world is the same route the canvas owns inside the app
    assert "'/world'" in APP_JS and "own: ['/world']" in APP_JS


def test_world_is_legible_on_a_phone_and_keyboard_reachable():
    css = APP_HTML.split("World (slice 8)")[1]
    phone = css.split("@media (max-width:760px)")[1]
    for sel in (".wd-chips{display:flex}", ".wd-dstrip{display:flex", "body.wd-on.insp-open #inspector{height:54vh}"):
        assert sel in phone, sel
    assert ".wd-map{position:absolute;inset:0;width:100%;height:100%" in css and "touch-action:none" in css
    # the map is a labelled, focusable application with a keyboard model and a live region; the Districts and Work views are the text twin
    for lit in ("role: 'application'", "tabindex: '0'", "'aria-live': 'polite'", "k.indexOf('Arrow') === 0", "function moveSel", "k === 'Escape'", "k === '0'"):
        assert lit in WORLD, lit
    assert "data-tile-row" in WORLD and "renderDistricts" in WORLD and "renderWork" in WORLD
    assert "SQ_PHONE" in WORLD and "wd-phone" in WORLD


def test_skill_site_map_lists_the_world_canvas_and_its_routes(app):
    assert "/app?mode=world&view=<view>" in SKILL
    row = next(l for l in SKILL.splitlines() if l.startswith("| `/app?mode=world&view=<view>"))
    assert "LIVE" in row and "nothing here writes" in row and "/kingdoms" in row
    for route in ("/api/world/map", "/api/world/districts/{district_id}", "/api/nodes", "/api/nodes/{node_id}/ecosystem", "/api/nodes/{node_id}/relations"):
        assert route in SKILL, route


def test_no_design_tool_ids_reach_the_runtime_frontend():
    for src in (WORLD, APP_JS, APP_HTML, SKILL):
        low = src.lower()
        for banned in ("magic" + "path", "fig" + "ma", "fig" + "jam", "." + "jam"):     # spelled in parts: this file is itself diff-checked
            assert banned not in low, banned
