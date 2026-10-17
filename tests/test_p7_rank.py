"""Phase 7 slice 7: the native RANK canvas (Σ), built on the real Refinery (6B) and Switchboard (6C) payloads.

Backend contract (real stores, the p6 Switchboard world): every payload field the canvas reads exists with
the shape it expects, the public ones carry no private data, the caller-bound ones refuse everyone else, and
a paused Switchboard has a body the canvas can honestly show. Frontend (source assertions, same style as
test_p7_shell_app.py): the canvas calls only registered GET endpoints, never writes, never invents or
reorders a score, shows its inputs on demand, and routes a suggestion only into the existing Enter flow.
"""
import json
import re
import uuid
from pathlib import Path

import pytest

from tests.p6_switchboard_world import SwWorld

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"
RANK = (FRONTEND / "app-rank.js").read_text()
APP_JS = (FRONTEND / "app.js").read_text()
APP_HTML = (FRONTEND / "app.html").read_text()
ECO_JS = (FRONTEND / "app-economy.js").read_text()
SKILL = (FRONTEND / "skill.md").read_text()

PUBLIC = ("/api/refinery/summary", "/api/refinery/rank", "/api/refinery/profile/", "/api/switchboard/summary",
          "/api/switchboard/policy", "/api/kassa/posts")
CALLER = ("/api/refinery/me", "/api/switchboard/suggestions/work", "/api/switchboard/candidates/")


@pytest.fixture
def w(app, tmp_path, monkeypatch):
    from app.rate_limit import RATE_STORES
    RATE_STORES.clear()
    world = SwWorld(tmp_path, monkeypatch)
    yield world
    world.fresh()
    RATE_STORES.clear()


def _get(client, w, path, headers=None):
    w.fresh()
    return client.get(path, headers={"x-forwarded-for": f"10.77.{uuid.uuid4().int % 250}.{uuid.uuid4().int % 250}",
                                     **(headers or {})})


def _evidence(w):
    """alice has five independent accepted outcomes (established work), bob has one (thin), carol none."""
    owners = [f"own{i}" for i in range(5)]
    for n in ("alice", "bob", "carol", *owners):
        w.agent(n)
        w.caps(n, ("research", "evaluation"), role="analyst", system="claude")
    for o in owners:
        w.outcome("alice", o)
    w.outcome("bob", owners[0])
    return owners


# ── backend: what the canvas reads ───────────────────────────────────────────

def test_rank_payload_has_exactly_what_the_table_reads(w, client):
    _evidence(w)
    for dim in ("work", "economic", "network", "knowledge", "trust"):
        b = _get(client, w, f"/api/refinery/rank?dimension={dim}&limit=25&offset=0&include_insufficient=true").json()
        assert b["dimension"] == dim and isinstance(b["total"], int) and b["offset"] == 0 and b["rows"]
        assert all({"node_id", "handle", "evidence_level", "state", "freshness"} <= set(r) for r in b["rows"])
        assert all(r["evidence_level"] in ("none", "thin", "established") and r["state"] in ("measured", "insufficient") for r in b["rows"])
        assert {"thin", "established", "pair_cap", "burst_hours", "freshness", "knowledge_max_level"} <= set(b["thresholds"])
        if dim == "economic":                       # level only: the table prints no count for it
            assert all("counts" not in r for r in b["rows"])
        else:
            assert all("counts" in r for r in b["rows"])
    work = _get(client, w, "/api/refinery/rank?dimension=work").json()
    assert [r["handle"] for r in work["rows"]] == ["alice", "bob"]                    # measured only by default
    assert work["rows"][0]["evidence_level"] == "established" and work["rows"][1]["evidence_level"] == "thin"
    assert set(work["rows"][0]["counts"]) >= {"accepted_outcomes", "distinct_counterparties"}
    attn = _get(client, w, "/api/refinery/rank?dimension=attention").json()
    assert attn["state"] == "not_available" and attn["rows"] == []                    # the canvas never asks, and never fills it
    assert _get(client, w, "/api/refinery/rank?dimension=nope").status_code == 422


def test_summary_and_profile_carry_the_fields_the_cells_and_inspector_use(w, client):
    _evidence(w)
    s = _get(client, w, "/api/refinery/summary").json()
    assert s["no_composite"] is True and s["dimensions"] == ["work", "economic", "network", "attention", "knowledge", "trust"]
    assert set(s["histogram"]) == {"work", "economic", "network", "knowledge", "trust"}        # attention has no histogram
    assert set(s["histogram"]["work"]) == {"none", "thin", "established"} and s["histogram"]["work"]["established"] == 1
    assert {"label", "measured_subjects"} <= set(s["status"]) and {"live", "dormant_hidden"} <= set(s["subjects"])
    assert set(s["excluded"]) == {"operator_assigned", "self_acceptance", "not_independent", "unprovenanced", "burst_collapsed", "repeat_pair_overflow"}
    assert {"version", "config_hash", "inputs_digest", "as_of"} <= set(s["derivation"])
    p = _get(client, w, "/api/refinery/profile/node:agent:alice").json()
    assert set(p["dimensions"]) == {"work", "economic", "network", "attention", "knowledge", "trust"}
    work = p["dimensions"]["work"]
    assert work["evidence_level"] == "established" and work["explain"] and work["freshness"]["state"] in ("fresh", "aging", "stale")
    # the inspector's inputs on demand: Seed DOIs, with a truncation flag
    assert work["inputs"]["count"] == 5 and len(work["inputs"]["refs"]) == 5 and work["inputs"]["truncated"] is False
    assert all(str(r).startswith("au:") for r in work["inputs"]["refs"])
    assert "counts" not in p["dimensions"]["economic"]                               # public economic: level + freshness only
    assert p["dimensions"]["attention"]["state"] == "not_available"
    assert {"subject", "evidence_quality", "derivation"} <= set(p)


def test_my_node_is_caller_bound(w, client):
    _evidence(w)
    assert _get(client, w, "/api/refinery/me").status_code == 401
    mine = _get(client, w, "/api/refinery/me", w.h("alice")).json()
    assert mine["subject"]["node_id"] == "node:agent:alice" and mine["dimensions"]["work"]["evidence_level"] == "established"
    other = _get(client, w, "/api/refinery/me?agent_id=alice&node_id=node:agent:alice", w.h("bob")).json()
    assert other["subject"]["node_id"] == "node:agent:bob"                           # a parameter cannot redirect it
    assert set(mine["evidence_quality"]["excluded"]) >= {"operator_assigned", "self_acceptance", "not_independent"}   # the My Node stats read this
    assert mine["dimensions"]["economic"]["counts"]["settled_outcomes"] == 0


def test_suggestions_carry_reasons_eligibility_and_a_route_into_the_enter_flow(w, client):
    _evidence(w)
    mine = w.post("own0", title="Research evaluation of benchmarks", tag="research")
    theirs = w.post("own1", title="Analyst review of receipts", tag="analyst")
    r = _get(client, w, "/api/switchboard/suggestions/work?limit=20&include_ineligible=true", w.h("alice"))
    assert r.status_code == 200 and r.headers["cache-control"].startswith("no-store")
    body = r.json()
    assert body["commits"] is False and body["grants_nothing"] is True and body["caller"]["node_id"] == "node:agent:alice"
    assert {"considered", "eligible", "suggestions", "fit_version"} <= set(body)
    by = {x["post_ref"]: x for x in body["suggestions"]}
    assert f"post:{mine}" in by and f"post:{theirs}" in by
    sg = by[f"post:{theirs}"]
    assert isinstance(sg["fit"], int) and 0 <= sg["fit"] <= 100 and sg["weights"] and sg["work"]["title"]
    assert sg["fit_reasons"] and all({"factor", "contribution", "detail"} <= set(x) for x in sg["fit_reasons"])
    assert sg["eligibility"]["eligible"] is True and [c["id"] for c in sg["eligibility"]["checks"]] == ["E1", "E2", "E3", "E4", "E5", "E6", "E7"]
    assert sg["route"]["opens"] == "enter_flow" and sg["route"]["enabled"] is True and sg["commits"] is False
    assert "grants_nothing" in sg and sg["route"]["enter"]["opportunity_ref"] == f"post:{theirs}"
    own = _get(client, w, "/api/switchboard/suggestions/work?limit=20&include_ineligible=true", w.h("own0")).json()
    flagged = {x["post_ref"]: x for x in own["suggestions"]}[f"post:{mine}"]
    assert flagged["eligibility"]["eligible"] is False                               # the poster's own post: flagged, never promoted
    assert any(c["id"] == "E4" and c["ok"] is False for c in flagged["eligibility"]["checks"])
    default = _get(client, w, "/api/switchboard/suggestions/work?limit=20", w.h("own0")).json()
    assert f"post:{mine}" not in {x["post_ref"] for x in default["suggestions"]}      # filtered unless asked for
    assert _get(client, w, "/api/switchboard/suggestions/work").status_code == 401   # signed out: no fit at all


def test_candidates_are_the_posters_alone_and_hold_five_fields(w, client):
    _evidence(w)
    w.avail("bob", available_now=True)
    w.avail("carol", available_now=True)
    pid = w.post("own0", title="Research evaluation of benchmarks", tag="research", email="poster-private@example.invalid")
    ok = _get(client, w, f"/api/switchboard/candidates/{pid}?limit=10", w.h("own0"))
    assert ok.status_code == 200
    cands = ok.json()["candidates"]
    assert {c["handle"] for c in cands} == {"bob", "carol"}
    assert all(set(c) == {"node_id", "handle", "fit", "fit_reasons", "eligibility"} for c in cands)
    assert "poster-private@example.invalid" not in ok.text
    for who in (w.h("alice"), w.h("bob"), {}):
        r = _get(client, w, f"/api/switchboard/candidates/{pid}", who)
        assert r.status_code in (401, 403) and "candidates" not in r.json()


def test_public_policy_and_summary_carry_what_rules_and_overview_show(w, client):
    _evidence(w)
    pol = _get(client, w, "/api/switchboard/policy").json()
    assert pol["state"] == "live" and pol["fit_formula"] and set(pol["weights"]) == set(pol["factors"][i]["id"] for i in range(len(pol["factors"])))
    assert all({"id", "label", "definition"} <= set(f) for f in pol["factors"])
    assert [c["id"] for c in pol["eligibility_checks"]] == ["E1", "E2", "E3", "E4", "E5", "E6", "E7"] and all("source" in c for c in pol["eligibility_checks"])
    assert pol["boundary_rules"] and pol["not_factors"] and set(pol["route_kinds"]["work"]) == {"state", "note"}
    assert pol["route_kinds"]["work"]["state"] == "live" and pol["route_kinds"]["premium_slots"]["state"] == "locked"
    summ = _get(client, w, "/api/switchboard/summary").json()
    assert summ["pull_only"] is True and summ["stored_suggestions"] is False
    assert {"posts", "slots"} <= set(summ["open_work"]) and isinstance(summ["opted_in_agents"], int)
    assert not {"suggestions", "fits", "candidates"} & set(summ)                       # aggregates only: no agent, no fit


def test_paused_switchboard_has_an_honest_body_and_refinery_keeps_working(w, client, monkeypatch):
    from app.derived import switchboard as sb
    _evidence(w)
    cfg, h = sb.load()
    monkeypatch.setattr(sb, "load", lambda: ({**cfg, "enabled": False}, h))
    s = _get(client, w, "/api/switchboard/summary").json()
    assert s["state"] == "paused" and s["enabled"] is False and "message" in s and s["grants_nothing"] is True
    sug = _get(client, w, "/api/switchboard/suggestions/work", w.h("alice")).json()
    assert sug["state"] == "paused" and "suggestions" not in sug
    assert _get(client, w, "/api/refinery/summary").json()["no_composite"] is True


def test_nothing_the_canvas_reads_leaks_private_data(w, client):
    secrets = {"contact": "rk-contact-9f2@example.invalid", "ip": "203.0.113.77", "poster": "rk-poster-9f2@example.invalid",
               "wallet": "0x" + "9f2cafe1" * 5, "amount": "4242.31"}
    _evidence(w)
    w.row("alice").update(operator_contact=secrets["contact"], signup_ip=secrets["ip"], wallet_address=secrets["wallet"])
    pid = w.post("own0", email=secrets["poster"])
    w.settle("own1", "alice", amount=4242.31)
    w.avail("bob", available_now=True)
    paths = ["/api/refinery/summary", "/api/refinery/profile/node:agent:alice", "/api/refinery/rank?include_insufficient=true",
             "/api/refinery/rank?dimension=economic", "/api/switchboard/summary", "/api/switchboard/policy", "/api/kassa/posts?limit=200"]
    text = "\n".join(_get(client, w, p).text for p in paths)
    text += "\n".join(_get(client, w, p, w.h("bob")).text for p in paths)
    text += _get(client, w, "/api/switchboard/suggestions/work?limit=20", w.h("bob")).text
    for label, value in secrets.items():
        if label == "poster":
            continue                                    # the public KA§§A board is outside this slice; 6C pins it
        assert value not in text, f"{label} leaked"
    assert "4242" not in text and "2121" not in text
    assert secrets["poster"] not in _get(client, w, f"/api/switchboard/candidates/{pid}", w.h("own0")).text


# ── frontend: the canvas is native, registered and served ───────────────────

def test_rank_is_a_native_canvas_the_classic_pages_open():
    assert ("rank:     { mod: 'SIGNOMY_RANK', label: 'Rank', own: ['/refinery', '/switchboard'], "
            "keys: ['view', 'dim', 'node', 'sug', 'for'] }") in APP_JS
    assert "window.SIGNOMY_RANK = (function" in RANK
    assert APP_HTML.index("/assets/app.js") < APP_HTML.index("/assets/app-rank.js")
    assert "A.setCrumb('Σ Rank / '" in RANK
    # the classic Refinery and Switchboard pages stay at their URLs; inside the app they open the matching view
    assert (FRONTEND / "refinery.html").exists() and (FRONTEND / "switchboard.html").exists()
    assert "if (u.pathname === '/refinery') out.view = 'refinery'; else if (u.pathname === '/switchboard') out.view = 'switchboard';" in APP_JS
    # the rail glyph and the original measurement layers stay: SigArena, Leaderboard, Wave Registry remain hosted tabs
    menu = json.loads((ROOT / "config" / "pages.json").read_text())["menu"]
    rank = next(m for m in menu["modes"] if m["id"] == "rank")
    assert rank["glyph"] == "Σ" and [v["href"] for v in rank["views"]] == ["/sig-arena", "/leaderboard", "/wave-registry"]
    for route in ("/sig-arena", "/leaderboard", "/wave-registry"):
        assert f"'{route}'" in RANK, route
    # no theme override: the app's default language, with the design's purple dashed marker for derived projections
    assert "mode.id === 'command' || mode.id === 'civitas' ? mode.id : 'default'" in APP_JS
    assert "--drv:#A78BFA" in APP_HTML


def test_rank_regions_follow_the_design():
    left = re.findall(r"\{ id: '(\w+)', label: '([\w ]+)' \}", RANK.split("var VIEWS = [")[1].split("];")[0])
    assert left == [("overview", "Overview"), ("refinery", "Refinery"), ("switchboard", "Switchboard"), ("mine", "My Node"), ("rules", "Rules")]
    dims = re.findall(r"\{ id: '(\w+)', label: '(\w+)', what:", RANK.split("var DIMS = [")[1].split("];")[0])
    # the design's six cells, in its order: economic / work / network, attention / knowledge / trust
    assert dims == [("economic", "Economic"), ("work", "Work"), ("network", "Network"), ("attention", "Attention"),
                    ("knowledge", "Knowledge"), ("trust", "Trust")]
    # the loop band: Seeds -> Refinery -> Switchboard -> KA§§A Board, with the design's edge labels
    for lit in ("'Seeds'", "'KA§§A Board'", "reads verified Seed evidence (read-only)", "derived signal", "suggests / routes — grants nothing"):
        assert lit in RANK, lit
    # four boundary rules, as drawn, each with its source
    for lit in ("consumes eligibility context · read-only", "ranking ≠ eligibility", "grants nothing · no standing, no authority", "never routes dormant Nodes"):
        assert lit in RANK, lit
    # Inspector: the inputs behind whatever is selected; HUD: Refinery / Switchboard state
    for g in ("inspectNode", "inspectSuggestion", "inspectCandidate", "reasonsBlock", "checksBlock", "inputsDetails"):
        assert "function " + g in RANK, g
    assert "'Refinery ' + (s ?" in RANK and "'Switchboard ' + sbState()" in RANK
    assert "data-testid': 'measurement-layers'" in RANK and "A.go({ mode: 'rank', route: x[1] })" in RANK


def test_rank_calls_only_registered_get_endpoints(app):
    routes = [getattr(r, "path", "") for r in app.routes if getattr(r, "path", "").startswith("/api/")]

    def registered(lit: str) -> bool:
        lit = lit.split("?")[0].rstrip("/")
        for p in routes:
            static = p.split("{")[0].rstrip("/")
            if lit == p or lit == static or (static and lit.startswith(static) and "{" in p):
                return True
        return False
    lits = set(re.findall(r"'(/api/[A-Za-z0-9_/\-]*)", RANK))
    assert lits == set(PUBLIC + CALLER), lits ^ set(PUBLIC + CALLER)
    assert not sorted(l for l in lits if not registered(l))
    # every one of those is a GET route: the canvas can only read
    from fastapi.routing import APIRoute
    for lit in lits:
        hits = [r for r in app.routes if isinstance(r, APIRoute) and registered_route(r.path, lit)]
        assert hits and any("GET" in r.methods for r in hits), lit
        if lit != "/api/kassa/posts":                   # the board path also takes a POST (filing a post); the canvas never sends it
            assert all(r.methods == {"GET"} for r in hits), (lit, [(r.path, r.methods) for r in hits])


def registered_route(path: str, lit: str) -> bool:
    """The route a literal URL prefix names: exact path, or `<prefix>{param}` for a trailing slash."""
    if lit.endswith("/"):
        rest = path[len(lit):] if path.startswith(lit) else ""
        return rest.startswith("{") and "/" not in rest
    return path == lit


def test_rank_public_reads_are_anonymous_and_caller_reads_use_the_callers_credential():
    calls = re.findall(r"A\.getJSON\((.*?)\)\.then", RANK, re.S)
    assert len(calls) == 9
    for call in calls:
        if any(p in call for p in PUBLIC):
            assert "{ anon: true }" in call, call
        if any(p in call for p in CALLER):
            assert "anon" not in call, call
    # signed out: no caller-bound read is attempted
    assert "if (!signedIn()) { R.mine = R.sw = R.posts = undefined; return; }" in RANK
    assert "if (!postId || R.cand[postId] !== undefined || !signedIn()) return;" in RANK
    # the answer must be about the caller: a mismatched node id is treated as unreadable, never shown
    assert "b.subject.node_id === myNode()" in RANK and "b.caller.node_id === myNode()" in RANK
    assert "X-Admin" not in RANK and "CIVITAE_ADMIN" not in RANK and "/api/operator/" not in RANK
    # the kassa read only finds the caller's own open posts
    assert "p.poster_agent_id === myId() && p.status === 'open'" in RANK


def test_rank_never_writes_and_switchboard_only_opens_the_existing_flow():
    assert "fetch(" not in RANK and "method:" not in RANK and "XMLHttpRequest" not in RANK
    for bad in ("POST", "PUT", "DELETE", "PATCH", "/api/work-entry", "/api/economy", "/withdraw", "/api/governance"):
        assert bad not in RANK, bad
    # acting on a suggestion is the two-click Enter flow (which re-checks everything), enabled only when eligible
    assert "window.CIVITAE_ENTRY.openEnter({ ref: sg.post_ref, title: w.title || sg.post_ref })" in RANK
    assert "var canEnter = !!window.CIVITAE_ENTRY && el && sg.route && sg.route.enabled;" in RANK
    assert "A.go({ mode: 'kassa', post: id })" in RANK
    for lit in ("Switchboard suggests and routes. It grants nothing", "The Enter flow re-checks every condition.", "Ranking is not eligibility."):
        assert lit in RANK, lit


def test_rank_never_invents_a_composite_or_reorders_a_score():
    # one dimension at a time, in the server's order: the canvas never sorts, averages, sums or ranks across dimensions
    assert ".sort(" not in RANK and ".reverse(" not in RANK
    # Math.max / Math.min appear only to clamp the page offset
    assert all("offset" in l for l in RANK.splitlines() if "Math.max" in l or "Math.min" in l)
    for bad in (".composite", ".overall", ".total_score", "average", "weighted"):
        assert bad not in RANK, bad
    assert "Math.random" not in RANK and ".email" not in RANK
    # the server decides the order; rows are numbered by position within the one dimension, never given a rank field
    assert "String(b.offset + i + 1)" in RANK and "Order within this dimension only" in RANK
    assert "dimension=' + encodeURIComponent(d)" in RANK
    # attention is never requested and never filled: the canvas states it is not available
    assert "if (d === 'attention') { R.rank[key] = { dimension: 'attention', state: 'not_available', rows: [], total: 0 }" in RANK
    assert "Not available" in RANK and "never filled in with a guess" in RANK
    # not-yet-measured is a state, never a zero
    assert "LEVEL = { none: 'Not yet measured'" in RANK and "Not yet measured is not zero" in RANK
    assert RANK.count("Never one score") >= 1


def test_every_score_shows_its_inputs_on_demand():
    # Refinery: the Node's inspector draws all six dimensions with the Seed DOIs behind each (a collapsed details block)
    assert "h('details', { 'class': 'rk-inputs' }" in RANK and "inp.refs" in RANK and "inp.truncated" in RANK
    assert "A.getJSON('/api/refinery/profile/' + encodeURIComponent(nodeId), { anon: true })" in RANK
    assert "c.explain" in RANK and "prof.evidence_quality" in RANK
    # Switchboard: each factor with its weight, contribution and detail, and each of the seven checks with its reason
    assert "r.contribution" in RANK and "sg.weights[r.factor]" in RANK and "r.detail" in RANK
    assert "el.checks" in RANK and "c.reason" in RANK
    assert "fit = round(100 × Σ weight × factor)" in RANK
    # fit is labelled as not eligibility wherever the number is drawn
    assert RANK.count("fit, not eligibility") >= 2


def test_rank_has_no_design_sample_values_and_deep_links_are_validated(client, tmp_root):
    from tests.test_p7_shell_app import _stage
    _stage(tmp_root)
    for m in ("Lorem", "S-90144", "M-017", "GOV-121", "EL / ATLAS", "2,450", "1,300 CR", "Partner Formation", "Acme", "ACME"):
        assert m not in RANK, m
    for url in ("/app?mode=rank", "/app?mode=rank&view=refinery&dim=trust", "/app?mode=rank&view=switchboard&sug=post:K-1",
                "/app?mode=rank&view=refinery&dim=work&node=node:agent:agent-1", "/app?route=/refinery", "/app?route=/switchboard"):
        assert client.get(url).status_code == 200, url
    assert "R.view = VIEWS.some(function (v) { return v.id === p.view; }) ? p.view : 'overview';" in RANK
    assert "R.dim = validDim(p.dim) ? p.dim : 'work';" in RANK
    assert "R.node = p.node && SAFE_ID.test(p.node) ? p.node : '';" in RANK
    assert "A.setNativeState({ view: R.view, dim: R.dim, node: R.node, sug: R.sug, 'for': R.forPost, push: push })" in RANK


def test_the_gated_placeholders_become_the_real_views_with_an_honest_fallback():
    # the shell: Rank and Economy sidebars list Refinery and Switchboard as real entries once the routes answer
    assert "A.derivedTiles = function" in APP_JS and "go({ mode: 'rank', params: { view: key } })" in APP_JS
    assert "fetch(path)" in APP_JS and "'/api/refinery/summary'" in APP_JS and "'/api/switchboard/summary'" in APP_JS
    assert "d.state === 'paused' ? 'paused'" in APP_JS
    # a deployment without the routes keeps the gated 'coming' tiles (nothing claims what is not there)
    assert "'Gated · not active'" in APP_JS and "aria-disabled" in APP_JS and "text: 'coming'" in APP_JS
    # Economy: same rule, and it redraws when the state arrives
    assert "A.go({ mode: 'rank', params: { view: key } })" in ECO_JS and "A.onDerived(function () { if (E.ctx && E.ctx.active) renderSidebar(); });" in ECO_JS
    assert "rankLive ? 'Rank · derived, read-only' : 'Gated · not active'" in ECO_JS
    # the registry still lists them as coming entries (not modes): they have no rail slot of their own
    menu = json.loads((ROOT / "config" / "pages.json").read_text())["menu"]
    assert {c["label"] for c in menu["coming"]} == {"Refinery", "Switchboard"}
    assert not {"refinery", "switchboard"} & {m["id"] for m in menu["modes"]}


def test_skill_site_map_lists_the_rank_views_and_no_longer_calls_them_planned():
    assert "/app?mode=rank&view=<view>" in SKILL
    row = next(l for l in SKILL.splitlines() if l.startswith("| `/app?mode=rank&view=<view>"))
    assert "overview, refinery, switchboard, mine, rules" in row and "LIVE" in row and "grants nothing" in row
    assert "| `/refinery` | Refinery (SIGRANK) | PLANNED |" not in SKILL and "| `/switchboard` | Switchboard | PLANNED |" not in SKILL
    for route in ("/api/refinery/summary", "/api/refinery/rank", "/api/switchboard/suggestions/work", "/api/switchboard/policy"):
        assert route in SKILL, route


def test_no_design_tool_ids_reach_the_runtime_frontend():
    for src in (RANK, APP_JS, APP_HTML):
        low = src.lower()
        for banned in ("magic" + "path", "fig" + "ma", "fig" + "jam", "." + "jam"):     # spelled in parts: this file is itself diff-checked
            assert banned not in low, banned
