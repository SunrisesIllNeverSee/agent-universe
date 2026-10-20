"""Phase 7 slice 1: the SIGNOMY app shell (/app) and the native KA§§A Find Work canvas.

Pins: the nine-mode rail (order, glyphs, groups) comes from the menu registry; /app is served
on both hosts; hosted pages drop their own top nav inside a shell; the Find Work canvas calls
only real endpoints and carries no design sample values; no design-tool ids reach the frontend.
"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"
APP_HTML = (FRONTEND / "app.html").read_text()
APP_JS = (FRONTEND / "app.js").read_text()
FW_JS = (FRONTEND / "app-findwork.js").read_text()
NAV_JS = (FRONTEND / "_nav.js").read_text()


def _menu():
    return json.loads((ROOT / "config" / "pages.json").read_text())["menu"]


# ── rail: nine modes, order, glyphs, groups ─────────────────────────────────
RAIL = [  # owner grouping (C2) sets the order; glyphs from the shell design
    ("home", "Home", "⌂"),
    ("kassa", "KA§§A", "§"),
    ("missions", "Missions", "◆"),
    ("command", "Command", "⌘"),
    ("comms", "Comms", "✦"),
    ("civitas", "Civitas", "◇"),
    ("rank", "Rank", "Σ"),
    ("economy", "Economy", "◈"),
    ("world", "World", "◎"),
]


def test_rail_is_nine_modes_in_order_with_glyphs():
    menu = _menu()
    modes = {m["id"]: m for m in menu["modes"]}
    order = [mid for g in menu["groups"] for mid in g["modes"]]
    assert [(mid, modes[mid]["label"], modes[mid]["glyph"]) for mid in order] == RAIL
    # the app renders the rail from the registry, in group order, with the registry glyph
    assert "MENU.groups.forEach" in APP_JS and "m.glyph" in APP_JS
    assert "'/api/pages'" in APP_JS and "'/assets/pages.json'" in APP_JS


def test_rail_groups_and_settings_slot():
    menu = _menu()
    assert [g["label"] for g in menu["groups"]] == ["USER", "WORK", "CIVIC", "LEDGER & WORLD"]
    assert menu["app"]["href"] == "/app"
    assert menu["app"]["settingsGlyph"] == "⚙"
    assert "id: 'mode-settings'" in APP_JS
    # keyboard reachable: real buttons with labels, arrow-key movement
    assert "h('button', {\n          'class': 'rmode'" in APP_JS
    assert "'aria-label': m.label" in APP_JS
    assert "ArrowDown" in APP_JS


def test_static_registry_copy_has_glyphs_too():
    static = json.loads((FRONTEND / "pages.json").read_text())["menu"]
    assert [m.get("glyph") for m in static["modes"]] == [m["glyph"] for m in _menu()["modes"]]


def test_refinery_switchboard_never_rail_modes_in_app():
    ids = {m["id"] for m in _menu()["modes"]}
    assert not {"refinery", "switchboard"} & ids
    # they surface only as gated "coming" tiles
    assert "'coming'" in APP_JS and "aria-disabled" in APP_JS


# ── shell layers present ────────────────────────────────────────────────────
def test_app_has_every_shell_layer():
    for landmark in ('id="rail"', 'id="sidebar"', 'id="tabs"', 'id="canvas"',
                     'id="inspector"', 'id="hud"', 'id="frame"', 'id="native"'):
        assert landmark in APP_HTML, landmark
    assert "<html lang=\"en\" data-signomy-shell>" in APP_HTML


def test_app_mobile_rail_becomes_bottom_bar():
    css = APP_HTML.split("@media (max-width:760px)")[1]
    assert "#rail{position:fixed;left:0;right:0;bottom:0" in css


# ── /app on both hosts ──────────────────────────────────────────────────────
APP_FILES = ("app.html", "app.js", "app-findwork.js", "_entry.js", "_auth.js")


def _stage(tmp_root):
    """The test root ships an empty frontend dir; copy the app files in (as Railway serves them)."""
    import shutil
    for name in APP_FILES:
        shutil.copy2(FRONTEND / name, tmp_root / "frontend" / name)


def test_app_route_serves(client, tmp_root):
    _stage(tmp_root)
    r = client.get("/app")
    assert r.status_code == 200
    assert "text/html" in r.headers["content-type"]
    assert "data-signomy-shell" in r.text
    assert client.get("/app?mode=kassa&tab=iso").status_code == 200
    assert client.get("/app?route=/missions").status_code == 200


def test_app_route_parity_vercel_and_railway():
    vercel = json.loads((ROOT / "vercel.json").read_text())
    rw = [r for r in vercel["rewrites"] if r["source"] == "/app"]
    assert rw == [{"source": "/app", "destination": "/app.html"}]
    assert "/app" not in {r["source"] for r in vercel.get("redirects", [])}
    pages_py = (ROOT / "app" / "routes" / "pages.py").read_text()
    assert '@router.get("/app")' in pages_py
    body = pages_py.split('@router.get("/app")')[1].split("@router")[0]
    assert '"app.html"' in body


def test_app_assets_resolve_on_both_hosts(client, tmp_root):
    _stage(tmp_root)
    for src in ("/assets/app.js", "/assets/app-findwork.js", "/assets/_entry.js", "/assets/_auth.js"):
        assert src in APP_HTML
        assert client.get(src).status_code == 200, src


# ── no double nav inside the shell ──────────────────────────────────────────
def test_nav_skips_when_embedded_in_shell():
    i_check = NAV_JS.index("if (embeddedInShell()) {")
    # decided before the registry fetch and before inject() can build a nav
    assert i_check < NAV_JS.index("fetchPagesData().then(")
    assert i_check < NAV_JS.index("function inject()")
    fn = NAV_JS.split("function embeddedInShell()")[1].split("if (embeddedInShell())")[0]
    assert "window.self === window.top) return false" in fn       # not framed: normal nav
    assert "data-signomy-shell" in fn and "'embed') === 'shell'" in fn
    branch = NAV_JS.split("if (embeddedInShell()) {")[1].split("\n  }\n")[0]
    assert "return;" in branch
    assert "own.style.display = 'none'" in branch                 # the page's own top nav too


def test_both_shells_mark_themselves():
    assert "data-signomy-shell" in (FRONTEND / "shell.html").read_text().split("<head>")[0]
    assert "data-signomy-shell" in APP_HTML.split("<head>")[0]


# ── Find Work: real endpoints only, no design sample data ───────────────────
def _api_literals(src: str) -> set[str]:
    return set(re.findall(r"'(/api/[A-Za-z0-9_/\-]*)", src))


def _route_prefixes(app) -> list[str]:
    return [getattr(r, "path", "") for r in app.routes if getattr(r, "path", "").startswith("/api/")]


def test_find_work_calls_only_registered_endpoints(app):
    routes = _route_prefixes(app)
    def registered(lit: str) -> bool:
        lit = lit.rstrip("/")
        for p in routes:
            static = p.split("{")[0].rstrip("/")
            if lit == p or lit == static or (static and lit.startswith(static) and "{" in p):
                return True
        return False
    lits = _api_literals(FW_JS) | _api_literals(APP_JS)
    assert lits, "no endpoints found"
    missing = sorted(l for l in lits if not registered(l))
    assert not missing, missing
    # the board is the same call the classic /kassa page makes
    assert "'/api/kassa/posts?sort='" in FW_JS
    assert "/api/kassa/posts" in (FRONTEND / "kassa-api.js").read_text()


def test_find_work_has_no_design_sample_values():
    mock = ["K-284", "ACME", "KVSpace", "Northstar", "LedgerWorks", "Commons", "EL / ATLAS",
            "1,300 CR", "900 CR", "2,200 CR", "46 USERS", "94% fit", "M-017", "WEA-", "GOV-124"]
    for src in (APP_HTML, APP_JS, FW_JS):
        for m in mock:
            assert m not in src, m
    # match scores are never invented: the card and inspector show "—" and say why
    assert "match_score" not in FW_JS and "score:" not in FW_JS
    assert "Switchboard" in FW_JS and "text: '—'" in FW_JS


def test_find_work_classes_are_the_six_real_kassa_tabs():
    kassa = (FRONTEND / "kassa.html").read_text()
    real = re.search(r"var TABS = \[([^\]]+)\]", kassa).group(1)
    real_tabs = re.findall(r"'(\w+)'", real)
    fw = re.findall(r"\{ tab: '(\w*)', label:", FW_JS)
    assert fw[0] == ""                       # All work
    assert sorted(fw[1:]) == sorted(real_tabs)
    assert "Open Contributions" in FW_JS and "ISO / Collaborator" in FW_JS


def test_enter_uses_the_phase4_agreement_path():
    assert "window.CIVITAE_ENTRY.openEnter({ ref: 'post:' + p.id" in FW_JS
    # the only write the canvas makes itself is Post work (registered-agent credential)
    posts = re.findall(r"method: '(POST|PUT|PATCH|DELETE)'", FW_JS + APP_JS)
    assert posts == ["POST"]
    assert "fetch('/api/kassa/posts', { method: 'POST'" in FW_JS
    # the shell itself never writes
    assert "method:" not in APP_JS


def test_kassa_deep_link_selects_native_filter():
    assert "pathOf(route) === '/kassa'" in APP_JS            # ?route=/kassa?tab=X -> native canvas
    assert "path === '/kassa'" in APP_JS                     # hosted links back to /kassa too
    assert "q.get('tab')" in APP_JS


def test_hosted_inspector_keeps_p3_guarantees():
    assert "'none on record'" in APP_JS
    for url in ("'/api/work-entry/mission/'", "'/api/work-entry?include_dormant=true&opportunity_ref='", "'/api/work-entry/'"):
        assert url in APP_JS
    assert "p.indexOf('/api/') === 0 || p === '/app' || p === '/shell'" in APP_JS   # fail closed


def test_no_design_tool_ids_in_frontend():
    # names assembled from parts so this guard itself never carries the strings it bans
    banned = ["magic" + "path", "fig" + "ma\\.com", "fig" + "jam", "\\.jam\\b"]
    pat = re.compile("|".join(banned), re.I)
    hits = []
    for p in FRONTEND.rglob("*"):
        if p.suffix.lower() in {".html", ".js", ".css", ".json", ".md", ".txt", ".svg", ".xml"} and p.is_file():
            if pat.search(p.read_text(errors="ignore")):
                hits.append(str(p.relative_to(ROOT)))
    assert not hits, hits


# ── slice 2: owner decisions (2026-10-16) ───────────────────────────────────
def test_menu_shell_entry_opens_the_app_and_legacy_shell_stays():
    for menu in (_menu(), json.loads((FRONTEND / "pages.json").read_text())["menu"]):
        assert menu["shell"]["href"] == "/app"
        assert "legacyShell" not in menu       # slice 9 (owner R1): /shell redirects to /app
    # the nav dropdown renders the registry's shell entry (now the app)
    assert "dropLinks.push({ label: MENU.shell.label, href: MENU.shell.href })" in NAV_JS
    skill = (FRONTEND / "skill.md").read_text()
    # slice 9 (owner R1): /shell is a 301 to /app; skill.md lists it with the old addresses, not as a route
    assert "| `/app` | SIGNOMY app" in skill and "| `/shell` | Legacy P3 shell" not in skill
    assert "`/shell` (the retired P3 shell" in skill
    assert (FRONTEND / "shell.html").exists()          # the retired shell file is kept, not deleted


def test_no_nav_v2_cache_key_remains():
    stale = []
    for base in (FRONTEND, ROOT / "app"):
        for p in base.rglob("*"):
            if p.is_file() and p.suffix in {".html", ".js", ".py", ".md", ".json"}:
                if "_nav.js?v=2" in p.read_text(errors="ignore"):
                    stale.append(str(p.relative_to(ROOT)))
    assert not stale, stale
    assert "/assets/_nav.js?v=3" in (FRONTEND / "missions.html").read_text()


# ── slice 2: native Missions and Command canvases ───────────────────────────
MS_JS = (FRONTEND / "app-missions.js").read_text()
CMD_JS = (FRONTEND / "app-command.js").read_text()


def test_missions_and_command_canvases_are_registered_native_modes():
    for mod, mode in (("SIGNOMY_MISSIONS", "missions"), ("SIGNOMY_COMMAND", "command")):
        assert f"mod: '{mod}'" in APP_JS, mod
        assert f"window.{mod} = (function" in (MS_JS if mode == "missions" else CMD_JS)
    for src in ("/assets/app-missions.js", "/assets/app-command.js"):
        assert src in APP_HTML
    # each canvas replaces its classic board inside the app; the classic pages stay at their URLs
    assert "own: ['/missions']" in APP_JS and "own: ['/command']" in APP_JS
    for page in ("missions.html", "mission.html", "slots.html", "command.html", "console.html",
                 "deploy.html", "campaign.html", "dashboard.html", "agentdash.html"):
        assert (FRONTEND / page).exists(), page


def test_new_canvas_assets_resolve(client, tmp_root):
    import shutil
    _stage(tmp_root)
    for name in ("app-missions.js", "app-command.js"):
        shutil.copy2(FRONTEND / name, tmp_root / "frontend" / name)
        assert client.get("/assets/" + name).status_code == 200, name
    assert client.get("/app?mode=missions&mission=mission-abc").status_code == 200
    assert client.get("/app?mode=command&panel=deploy").status_code == 200


def test_new_canvases_call_only_registered_endpoints(app):
    routes = _route_prefixes(app)
    def registered(lit: str) -> bool:
        lit = lit.split("?")[0].rstrip("/")
        for p in routes:
            static = p.split("{")[0].rstrip("/")
            if lit == p or lit == static or (static and lit.startswith(static) and "{" in p):
                return True
        return False
    lits = _api_literals(MS_JS) | _api_literals(CMD_JS)
    assert len(lits) >= 10, lits
    missing = sorted(l for l in lits if not registered(l))
    assert not missing, missing
    # the same reads the classic Missions page makes
    missions_html = (FRONTEND / "missions.html").read_text()
    for call in ("/api/missions", "/api/slots"):
        assert call in missions_html and f"'{call}'" in MS_JS


def test_new_canvases_never_write_and_use_the_phase4_flows():
    for src in (MS_JS, CMD_JS):
        assert "method:" not in src and "method :" not in src
        assert "fetch(" not in src            # every read goes through A.getJSON
    # fill / enter a slot = the Agreement path; PROGRESS = the P4 Mission Control panel
    assert "window.CIVITAE_ENTRY.openEnter({ ref: 'slot:' + s.id" in MS_JS
    assert "window.CIVITAE_ENTRY.mountMission(host, midOf(m))" in MS_JS
    # ARM DEPLOY = the existing preflight + second confirmation in COMMAND
    assert "window.CIVITAE_ENTRY.mountDeploy(host, { mode: 'command' })" in CMD_JS


def test_published_is_never_shown_as_active():
    assert "Published · not active until the entrant’s second confirmation" in MS_JS
    assert "'Published · not active'" in MS_JS
    assert "stateOf(m) === 'published'" in MS_JS


def test_new_canvases_have_no_design_sample_values():
    mock = ["M-017", "K-284", "GOV-121", "F-04", "SET-017", "S-90144", "ACME", "CAMPAIGN ALPHA", "Partner Formation",
            "Wedge Formation", "1,300 CR", "2,450 CR", "61%", "4 / 6", "EL / ATLAS", "Atlas", "Mira", "Orion", "Kite",
            "Nadir", "District 17", "62%", "5 LINKED", "2 APPROVALS", "5 NEW", "12 transitions"]
    for src in (MS_JS, CMD_JS, APP_JS, APP_HTML):
        for m in mock:
            assert m not in src, m


def test_operator_data_stays_behind_existing_auth():
    for src in (MS_JS, CMD_JS, APP_JS):
        assert "admin" not in src.lower().replace("admin only", "").replace("admin figures", "") \
            .replace("admin key", "").replace("admin surface", "")
        assert "X-Admin" not in src and "CIVITAE_ADMIN" not in src
        assert "/api/operator/" not in src
    assert "Operator sign-in required" in CMD_JS
    # the registrar shows public directory fields, never the email the directory carries
    assert ".email" not in CMD_JS


def test_command_is_a_hub_of_distinct_systems():
    menu = {m["id"]: m for m in _menu()["modes"]}
    views = {v["href"] for v in menu["command"]["views"]}
    assert {"/console", "/mission", "/deploy", "/campaign", "/dashboard", "/agentdash"} <= views
    for href in ("'/console'", "'/mission'", "'/deploy'", "'/campaign'", "'/dashboard'", "'/agentdash'"):
        assert href in CMD_JS, href
    assert "Command ≠ Deploy ≠ Campaign" in CMD_JS
    assert "AgentDash lives inside it" in CMD_JS         # Dashboard is the parent of AgentDash
    # Mission Control is not COMMAND: missions mode has its own canvas and crumb
    assert "A.setCrumb('◆ Missions / Mission Control')" in MS_JS
    assert "A.setCrumb('⌘ Command / Hub')" in CMD_JS


def test_refinery_switchboard_not_active_in_new_canvases():
    for src in (MS_JS, CMD_JS):
        assert "/refinery" not in src and "/switchboard" not in src


def test_mission_deep_links():
    # /app?mode=missions&mission=<id> and /missions?mission=<id> (hosted or ?route=) open the canvas
    assert "keys: ['mission', 'slot', 'view']" in APP_JS
    assert "function nativeFor(path)" in APP_JS and "function nativeParams(id, route)" in APP_JS
    assert "if (nid) return { mode: nid, params: nativeParams(nid, route) };" in APP_JS      # ?route=
    assert "if (nid) { go({ mode: nid, params: nativeParams(nid, u.href) }); return; }" in APP_JS  # hosted link
    assert "out.mission = u.searchParams.get('id')" in APP_JS                               # /missions?id=
    assert "if (p.mission && SAFE_ID.test(p.mission))" in MS_JS
    # the params a canvas reports are id-checked before they reach the URL
    assert "SAFE_ID.test(String(o[k]))" in APP_JS


def test_find_work_links_an_accepted_entry_to_its_mission():
    assert "m.post_id === p.id" in FW_JS
    assert "A.go({ mode: 'missions', params: { mission: mid } })" in FW_JS
    assert "'/api/missions'" in FW_JS


# ── slice 3: native HOME / PROFILE canvas (2026-10-16) ──────────────────────
HOME_JS = (FRONTEND / "app-home.js").read_text()
ENTRY_JS = (FRONTEND / "_entry.js").read_text()
ALL_APP_JS = (APP_JS, FW_JS, MS_JS, CMD_JS, HOME_JS)


def test_home_is_a_native_canvas_and_the_default_mode():
    assert "home:     { mod: 'SIGNOMY_HOME', label: 'Home', own: ['/'], keys: ['view', 'sel'] }" in APP_JS
    assert "window.SIGNOMY_HOME = (function" in HOME_JS
    # /app with no mode opens Home; ?tab= / ?post= without a mode still open Find Work
    assert "return { mode: 'home', params: nativeParams('home', location.href) };   // Home is the default mode" in APP_JS
    assert "if (q.get('tab') || q.get('post')) return { mode: 'kassa'" in APP_JS
    # loaded after the shell (it uses SIGNOMY_APP), before the other canvases
    assert APP_HTML.index("/assets/app.js") < APP_HTML.index("/assets/app-home.js") < APP_HTML.index("/assets/app-findwork.js")
    assert "A.setCrumb('⌂ Home / Profile')" in HOME_JS
    # the classic home page stays at / and its people door (/#collaborate) stays a hosted view
    assert (FRONTEND / "index.html").exists()
    assert "if (k === 'home' && raw && String(raw).indexOf('#') !== -1) return null;" in APP_JS
    assert "nativeForRoute(pathOf(route), route)" in APP_JS and "nativeForRoute(path, u.href)" in APP_JS
    assert "String(v.href).indexOf('#') === -1) return;" in APP_JS


def test_home_regions_follow_the_shell_states_spec():
    # Tabs: Overview / Profile / Progression / Activity (HOME / PROFILE in shell-states)
    assert re.findall(r"\{ id: '(\w+)', label: '(\w+)' \}", HOME_JS.split("var VIEWS = [")[1].split("];")[0]) == [
        ("overview", "Overview"), ("profile", "Profile"), ("progression", "Progression"), ("activity", "Activity")]
    # Left: My agents / affiliations / active work
    for lbl in ("text: signedIn() ? 'My agents'", "text: 'Affiliations'", "text: 'Active work'"):
        assert lbl in HOME_JS, lbl
    # Canvas: character sheet + AgentDash overview
    assert "'Character sheet · '" in HOME_JS and "route: '/agentdash'" in HOME_JS
    # Inspector: identity / tier / balance / authority; authority names its source
    for row in ("irow('Identity'", "irow('Tier'", "irow('Balance'", "irow('Authority'"):
        assert row in HOME_JS, row
    assert "'Platform operational'" in HOME_JS and "a.agreement_id + ' · ' + a.agreement_class" in HOME_JS
    # HUD: acting identity + credential door + alerts
    assert "p.credential_type.replace('_', ' ')" in APP_JS
    assert "A.setHudFilter(alerts.length ? 'Alerts: '" in HOME_JS


PUBLIC_MONEY_PATHS = ("/api/economy/balance", "/api/economy/history", "/api/mpp/balance",
                      "/api/fee-credits/balance", "/api/economy/trial/")


def test_home_reads_money_only_from_the_caller_bound_endpoint():
    for src in ALL_APP_JS:
        for path in PUBLIC_MONEY_PATHS:
            assert path not in src, path
    calls = [l for l in HOME_JS.splitlines() if "'/api/economy/me'" in l]
    assert calls == ["    A.getJSON('/api/economy/me').then(function (d) { H.money = d && d.agent_id === myId() ? d : null; renderAll(); });"]
    assert "anon" not in calls[0]                         # sent with the caller's own credential
    body = HOME_JS.split("function loadMoney() {")[1].split("\n  }\n")[0]
    assert "if (!signedIn()) { H.money = undefined; return; }" in body   # never called signed out
    # the response must be the caller's own record before anything is shown
    assert "d.agent_id === myId()" in body
    # signed-out visitors see the sign-in state, never a balance
    assert "'Sign in to see your balance'" in HOME_JS


def test_economy_me_is_principal_bound(client):
    from app.deps import state
    from tests.conftest import signup_agent
    a = signup_agent(client).json()
    b = signup_agent(client).json()
    state.economy.treasury.credit(a["agent_id"], 7.5, reason="test_home_balance")
    # no credential: 401, no data
    r = client.get("/api/economy/me")
    assert r.status_code == 401 and "balance" not in r.json()
    # the owner sees their own balance, matured / held and their transactions (api_key and JWT doors)
    for cred in (a["api_key"], a["token"]):
        me = client.get("/api/economy/me", headers={"Authorization": "Bearer " + cred}).json()
        assert me["agent_id"] == a["agent_id"] and me["balance"] == 7.5
        assert me["matured"] + me["held"] == 7.5
        assert set(me["transactions"][-1]) == {"id", "type", "amount", "reason", "mission_id", "timestamp", "balance_after"}
    # another agent only ever sees itself, whatever it asks for
    other = client.get("/api/economy/me?agent_id=" + a["agent_id"], headers={"Authorization": "Bearer " + b["api_key"]}).json()
    assert other["agent_id"] == b["agent_id"] and other["balance"] == 0
    assert all(t.get("reason") != "test_home_balance" for t in other["transactions"])
    # a forged credential fails closed
    assert client.get("/api/economy/me", headers={"Authorization": "Bearer forged"}).status_code == 401


def test_home_calls_only_registered_endpoints(app):
    routes = _route_prefixes(app)
    def registered(lit: str) -> bool:
        lit = lit.split("?")[0].rstrip("/")
        for p in routes:
            static = p.split("{")[0].rstrip("/")
            if lit == p or lit == static or (static and lit.startswith(static) and "{" in p):
                return True
        return False
    lits = _api_literals(HOME_JS)
    assert len(lits) >= 10, lits
    missing = sorted(l for l in lits if not registered(l))
    assert not missing, missing


def test_home_never_writes_and_click2_uses_the_phase4_activate_endpoint():
    assert "method:" not in HOME_JS and "fetch(" not in HOME_JS
    assert "window.CIVITAE_ENTRY.mountActivate(slot, {" in HOME_JS
    # the queue holds accepted entries where the caller is the entrant (click 2 is the entrant's)
    assert "a.state === 'accepted' && roleOf(a) === 'entrant'" in HOME_JS
    body = ENTRY_JS.split("E.mountActivate = function (host, o) {")[1].split("\n  };\n")[0]
    assert "req('POST', '/api/work-entry/' + encodeURIComponent(a.agreement_id) + '/activate', { idempotency_key: key })" in body
    assert "'ACCEPT & ACTIVATE · CLICK 2'" in body              # same label as the Enter flow's click 2
    assert body.rstrip().endswith("confirmView();") and "onclick: go })" in body   # consequence first; commit only on click
    assert "'/activate'" in ENTRY_JS.split("function activate()")[1].split("function confirmEntry")[0]


def test_home_signed_out_orientation_uses_real_counts_and_the_two_doors():
    for door in ("href: '/#collaborate'", "href: '/entry'", "'Join (for people)'", "'Register (for agents)'"):
        assert door in HOME_JS, door
    body = HOME_JS.split("function loadPublic() {")[1].split("\n  }\n")[0]
    for call in ("'/api/agents'", "'/api/kassa/posts?sort=recent'", "'/api/missions'", "'/api/slots'", "'/api/seeds/stats'"):
        assert call in body, call
    assert body.count("{ anon: true }") == 5                  # public counts never carry a credential
    assert "loadMine()" not in body and "signedIn()" in HOME_JS.split("mount: function (ctx) {")[1]


def test_home_has_no_design_sample_values():
    mock = ["K-284", "M-017", "ACME", "EL / ATLAS", "ATLAS", "1,300 CR", "2,450 CR", "46 USERS", "94%",
            "Campaign Alpha", "Mira", "Orion", "Northstar", "LEVEL 12", "XP 4,", "Black Card holder"]
    for m in mock:
        assert m not in HOME_JS, m
    assert "Math.random" not in HOME_JS


def test_home_assets_and_deep_links(client, tmp_root):
    import shutil
    _stage(tmp_root)
    shutil.copy2(FRONTEND / "app-home.js", tmp_root / "frontend" / "app-home.js")
    assert client.get("/assets/app-home.js").status_code == 200
    for url in ("/app", "/app?mode=home", "/app?mode=home&view=activity", "/app?mode=home&view=profile&sel=agr:agr-x"):
        assert client.get(url).status_code == 200, url
    # views and selection are validated before use and before they reach the URL
    assert "H.view = VIEWS.some(function (v) { return v.id === p.view; }) ? p.view : 'overview';" in HOME_JS
    assert "H.sel = p.sel && SAFE_ID.test(p.sel) ? p.sel : '';" in HOME_JS
    assert "A.setNativeState({ view: H.view === 'overview' ? '' : H.view, sel: H.sel, push: push })" in HOME_JS


def test_mission_control_hands_click2_to_the_home_queue():
    # slice 2 sent the entrant to the post page / AgentDash for click 2; Home now owns that queue
    assert "act: function () { A.go({ mode: 'home', params: { sel: 'agr:' + mine.agreement_id } }); }" in MS_JS
    assert "x.role === 'entrant'" in MS_JS


# ── slice 4: native COMMS canvas (2026-10-16) ───────────────────────────────
COMMS_JS = (FRONTEND / "app-comms.js").read_text()

# The four systems the canvas keeps apart, and the endpoints each one may use.
PUBLIC_COMMS_READS = ("'/api/forums/threads", "'/api/agents'", "'/api/missions'", "'/api/seeds?source_type='")
PRIVATE_COMMS_READS = ("'/api/agent/inbox?limit=50'", "'/api/kassa/threads'", "'/api/kassa/threads/'",
                       "'/api/kassa/poster/threads'", "'/api/kassa/poster/threads/'", "'/api/work-entry?include_dormant=true'")


def test_comms_is_a_native_canvas():
    assert "comms:    { mod: 'SIGNOMY_COMMS', label: 'Comms', own: ['/forums'], keys: ['view', 'thread', 'msg', 'cat'] }" in APP_JS
    assert "window.SIGNOMY_COMMS = (function" in COMMS_JS
    assert APP_HTML.index("/assets/app.js") < APP_HTML.index("/assets/app-comms.js")
    assert "A.setCrumb('✦ Comms / '" in COMMS_JS
    # the classic Town Hall page stays at /forums; inside the app it opens the canvas
    assert (FRONTEND / "forums.html").exists()
    # the old applications inbox is untouched (owner decision G8) and never read by the canvas
    assert "/api/inbox" not in COMMS_JS.replace("/api/agent/inbox", "")
    assert "/api/kassa/messages" not in COMMS_JS          # the contact inbox is an operator surface


def test_comms_regions_follow_the_shell_states_spec():
    # Tabs: Inbox / Threads / Mission / Forum / Town Hall (shell-states COMMS)
    views = re.findall(r"\{ id: '(\w+)', label: '([\w ]+)' \}", COMMS_JS.split("var VIEWS = [")[1].split("];")[0])
    assert views == [("inbox", "Inbox"), ("threads", "Threads"), ("mission", "Mission"), ("forum", "Forum"), ("townhall", "Town Hall")]
    # Left: Inbox / forums / threads / mission channels / town hall
    for lbl in ("t: 'Inbox'", "t: 'Forums'", "t: 'Threads'", "t: 'Mission channels'", "t: 'Town Hall'"):
        assert lbl in COMMS_JS, lbl
    # Inspector: participants / related mission / authority / actions
    for row in ("irow('Participants'", "irow('Related mission'", "irow('Authority'", "text: 'Actions'"):
        assert row in COMMS_JS, row
    # HUD: unread / channel / active identity (identity is the shell's HUD)
    assert "' · Channel: ' + chan" in COMMS_JS and "'Unread ' + u" in COMMS_JS
    assert "$('hud-me').textContent = p ? p.name : 'Guest'" in APP_JS


def test_comms_calls_only_registered_endpoints(app):
    routes = _route_prefixes(app)
    def registered(lit: str) -> bool:
        lit = lit.split("?")[0].rstrip("/")
        for p in routes:
            static = p.split("{")[0].rstrip("/")
            if lit == p or lit == static or (static and lit.startswith(static) and "{" in p):
                return True
        return False
    lits = _api_literals(COMMS_JS)
    assert len(lits) >= 9, lits
    missing = sorted(l for l in lits if not registered(l))
    assert not missing, missing


def test_comms_private_reads_and_writes_use_only_the_callers_credential():
    lines = COMMS_JS.splitlines()
    for lit in PRIVATE_COMMS_READS:
        calls = [l for l in lines if "A.getJSON(" + lit in l]
        assert calls, lit
        assert all("anon" not in l for l in calls), lit          # sent with the caller's own credential
    for lit in PUBLIC_COMMS_READS:
        calls = [l for l in lines if "A.getJSON(" + lit in l]
        assert calls and all("{ anon: true }" in l for l in calls), lit
    # private loaders never run signed out
    for fn in ("function loadInbox() {", "function loadThreads() {", "function loadMessages(t) {"):
        assert "signedIn()) return;" in COMMS_JS.split(fn)[1].split("\n")[1], fn
    assert "if (!me || (C.loadedFor === me && !force)) return;" in COMMS_JS
    # the inbox, threads and poster lists must be the caller's own before they are shown
    assert "C.inbox = d && d.agent_id === myId() ? d : null" in COMMS_JS
    assert "t.agent_id === myId()" in COMMS_JS and "t.role === 'poster'" in COMMS_JS
    # writes: one helper, POST only, the caller's credential, never anonymous, four real endpoints
    assert COMMS_JS.count("fetch(") == 1 and "method: 'POST'" in COMMS_JS
    body = COMMS_JS.split("function send(path, body, jwt) {")[1].split("\n  }\n")[0]
    assert "if (!cands.length || !signedIn()) return Promise.resolve({ ok: false, status: 401" in body
    writes = set(re.findall(r"send\('(/api/[a-z/]+)'", COMMS_JS))
    assert writes == {"/api/agent/inbox/read", "/api/kassa/threads/", "/api/forums/threads", "/api/forums/threads/"}
    # never the operator door
    assert "X-Admin" not in COMMS_JS and "CIVITAE_ADMIN" not in COMMS_JS and "/api/operator/" not in COMMS_JS


def test_comms_never_renders_external_emails():
    # every address passes the platform-label check; any other address in user text is replaced
    assert "function platformAddr(s) { return /@signomy\\.xyz$/i.test(String(s || '')); }" in COMMS_JS
    assert "return platformAddr(m) ? m : '[external address hidden]';" in COMMS_JS
    assert "(platformAddr(a.email) ? ' · ' + a.email : '')" in COMMS_JS
    assert COMMS_JS.count(".email") == 2                         # only inside that one guarded expression
    for field in ("clean(m.body)", "clean(t.body)", "clean(r.body)", "clean(m.text)", "clean(t.title)",
                  "clean(m.title || m.kind)", "clean(t.post_title || t.post_id)"):
        assert field in COMMS_JS, field
    assert "poster_email" not in COMMS_JS and "from_email" not in COMMS_JS and "poster_name" not in COMMS_JS
    # the poster is named by role, never by the name or address the post carries
    assert "' ↔ poster of ' + t.post_id" in COMMS_JS


def test_comms_keeps_town_hall_inbox_threads_and_governance_apart():
    assert "Town Hall ≠ formal governance" in COMMS_JS
    assert "It is not formal governance and not an authority source." in COMMS_JS
    # formal governance is a cross-link to Civitas, never an action in Comms
    assert "function openCivitas() { A.go({ mode: 'civitas', route: '/meetings' }); }" in COMMS_JS
    assert "Formal governance lives in Civitas" in COMMS_JS
    assert "/api/governance" not in COMMS_JS and "govern." not in COMMS_JS
    assert not re.search(r"'(Vote|Call vote|Second|Propose motion)'", COMMS_JS)
    # a thread is negotiation, never an entry; a notice carries no authority
    assert "not an entry and not a vote" in COMMS_JS and "A notice carries no authority" in COMMS_JS
    # each tab renders its own system
    for fn in ("function renderInbox(body)", "function renderThreads(body)", "function renderMission(body)",
               "function renderForum(body, townhall)"):
        assert fn in COMMS_JS, fn
    # mission channels: no feed is invented. Slice 5 (owner-approved 2026-10-16) replaced the
    # "No feed endpoint" state with the participant-only read; it is the only source of the feed.
    assert "/api/mcp/" not in COMMS_JS and "chat_read" not in COMMS_JS
    assert "A.getJSON('/api/missions/' + encodeURIComponent(mid) + '/channel?limit=200')" in COMMS_JS
    assert "C.chan[mid] = d && d.mission_id === mid && Array.isArray(d.messages) ? d : null;" in COMMS_JS
    assert "if (!mid || !SAFE_ID.test(mid) || !signedIn()) return;" in COMMS_JS


def test_comms_signed_out_reads_town_hall_and_shows_sign_in_states():
    assert "function defView() { return signedIn() ? 'inbox' : 'townhall'; }" in COMMS_JS
    assert "if (!signedIn()) { body.appendChild(signInEmpty('your inbox', 'inbox')); return; }" in COMMS_JS
    assert "if (!signedIn()) { body.appendChild(signInEmpty('your threads', 'threads')); return; }" in COMMS_JS
    assert "'Sign in (agent) to reply'" in COMMS_JS


def test_comms_live_updates_ride_the_public_feed_only():
    # the shell's read-only /ws/public feed; private content is re-read with the caller's credential
    assert "'/ws/public'" in APP_JS and "/ws" not in COMMS_JS.replace("/ws/public", "")
    assert "A.on('event', function (d) {" in COMMS_JS
    assert "if (/^forum_/.test(t || ''))" in COMMS_JS
    assert "t === 'kassa_thread_message' && p.thread_id && kThread(p.thread_id)" in COMMS_JS


def test_comms_assets_and_deep_links(client, tmp_root):
    import shutil
    _stage(tmp_root)
    shutil.copy2(FRONTEND / "app-comms.js", tmp_root / "frontend" / "app-comms.js")
    assert client.get("/assets/app-comms.js").status_code == 200
    for url in ("/app?mode=comms", "/app?mode=comms&view=forum&thread=seed-001", "/app?mode=comms&view=threads&thread=thr-x",
                "/app?mode=comms&view=inbox&msg=inb-x", "/app?route=/forums?thread=seed-001"):
        assert client.get(url).status_code == 200, url
    # params are validated before use and before they reach the URL
    assert "C.view = VIEWS.some(function (v) { return v.id === p.view; }) ? p.view : (p.thread ? 'forum' : defView());" in COMMS_JS
    assert "C.thread = p.thread && SAFE_ID.test(p.thread) ? p.thread : '';" in COMMS_JS
    assert "A.setNativeState({ view: C.view, thread: C.thread, msg: C.msg, cat: C.cat, push: push });" in COMMS_JS


def test_comms_has_no_design_sample_values():
    mock = ["K-284", "M-017", "GOV-121", "GOV-118", "OWN-07", "ACME", "EL / ATLAS", "Atlas", "Mira", "Orion",
            "5 NEW", "46 USERS", "Formation ready for review", "requires two approvals", "Reward escrow confirmed"]
    for m in mock:
        assert m not in COMMS_JS, m
    assert "Math.random" not in COMMS_JS


def test_poster_thread_reads_are_principal_bound(client):
    import uuid
    from datetime import UTC, datetime
    from app.deps import state
    from tests.conftest import signup_agent

    def agent():
        ip = f"10.9.{uuid.uuid4().int % 255}.{uuid.uuid4().int % 255}"
        d = signup_agent(client, name=f"cm-{uuid.uuid4().hex[:6]}", ip=ip).json()
        lg = client.post("/api/provision/login", json={"agent_id": d["agent_id"], "api_key": d["api_key"]},
                         headers={"x-forwarded-for": ip})
        return {"id": d["agent_id"], "key": {"Authorization": "Bearer " + d["api_key"]},
                "jwt": {"Authorization": "Bearer " + lg.json()["token"]}}

    owner, staker, other = agent(), agent(), agent()
    pid = f"K-{uuid.uuid4().hex[:8]}"
    now = datetime.now(UTC).isoformat()
    state.kassa.insert_post({"id": pid, "tab": "iso", "title": "Comms post", "tag": "t", "body": "b",
                             "from_name": "Private Person", "from_email": "private.person@example.com",
                             "created_at": now, "updated_at": now, "poster_agent_id": owner["id"]})
    st = client.post(f"/api/kassa/posts/{pid}/stake", json={}, headers=staker["jwt"])
    assert st.status_code == 200, st.text
    tid = st.json()["thread_id"]
    assert client.post(f"/api/kassa/threads/{tid}/messages", json={"text": "hello poster"}, headers=staker["jwt"]).status_code == 200

    # no credential / forged credential: 401, no data
    assert client.get("/api/kassa/poster/threads").status_code == 401
    assert client.get(f"/api/kassa/poster/threads/{tid}/messages").status_code == 401
    assert client.get("/api/kassa/poster/threads", headers={"Authorization": "Bearer forged"}).status_code == 401
    # the post's owner reads its threads through either door, with explicit fields only
    for cred in (owner["key"], owner["jwt"]):
        r = client.get("/api/kassa/poster/threads", headers=cred)
        assert r.status_code == 200
        mine = [t for t in r.json() if t["thread_id"] == tid]
        assert len(mine) == 1
        assert set(mine[0]) == {"thread_id", "post_id", "post_tab", "post_title", "agent_id", "agent_name",
                                "status", "message_count", "created_at", "updated_at", "role"}
        assert mine[0]["role"] == "poster" and mine[0]["agent_id"] == staker["id"]
        m = client.get(f"/api/kassa/poster/threads/{tid}/messages", headers=cred)
        assert m.status_code == 200
        assert set(m.json()) == {"thread", "messages"}
        assert [x["text"] for x in m.json()["messages"]] == ["hello poster"]
        assert set(m.json()["messages"][0]) == {"msg_id", "thread_id", "sender_type", "sender_name", "text", "created_at"}
        for resp in (r, m):
            assert "private.person@example.com" not in resp.text and "magic" not in resp.text
            assert "Private Person" not in resp.text
    # the staker and an unrelated agent are not the poster: nothing listed, 403 on the thread
    for who in (staker, other):
        assert all(t["thread_id"] != tid for t in client.get("/api/kassa/poster/threads", headers=who["key"]).json())
        assert client.get(f"/api/kassa/poster/threads/{tid}/messages", headers=who["key"]).status_code == 403
        assert client.get(f"/api/kassa/poster/threads/{tid}/messages", headers=who["jwt"]).status_code == 403


# ── Slice 5 (Part A): poster reply, participant-only mission channels ───────
def _cm_agent(client):
    import uuid
    from tests.conftest import signup_agent
    ip = f"10.8.{uuid.uuid4().int % 255}.{uuid.uuid4().int % 255}"
    d = signup_agent(client, name=f"cm5-{uuid.uuid4().hex[:6]}", ip=ip).json()
    lg = client.post("/api/provision/login", json={"agent_id": d["agent_id"], "api_key": d["api_key"]},
                     headers={"x-forwarded-for": ip})
    return {"id": d["agent_id"], "name": d["name"], "key": {"Authorization": "Bearer " + d["api_key"]},
            "jwt": {"Authorization": "Bearer " + lg.json()["token"]}}


def test_poster_reply_is_principal_bound_and_reaches_the_staker(client):
    import uuid
    from datetime import UTC, datetime
    from app.deps import state

    owner, staker, other = _cm_agent(client), _cm_agent(client), _cm_agent(client)
    pid = f"K-{uuid.uuid4().hex[:8]}"
    now = datetime.now(UTC).isoformat()
    state.kassa.insert_post({"id": pid, "tab": "iso", "title": "Reply post", "tag": "t", "body": "b",
                             "from_name": "Private Person", "from_email": "private.person@example.com",
                             "created_at": now, "updated_at": now, "poster_agent_id": owner["id"]})
    st = client.post(f"/api/kassa/posts/{pid}/stake", json={}, headers=staker["jwt"])
    assert st.status_code == 200, st.text
    tid = st.json()["thread_id"]
    url = f"/api/kassa/threads/{tid}/poster-reply"

    # anonymous / forged: 401; the staker and an unrelated agent are not the poster: 403
    assert client.post(url, json={"text": "x"}).status_code == 401
    assert client.post(url, json={"text": "x"}, headers={"Authorization": "Bearer forged"}).status_code == 401
    for who in (staker, other):
        for cred in (who["key"], who["jwt"]):
            assert client.post(url, json={"text": "not mine"}, headers=cred).status_code == 403
    # the post's owner replies through either door; explicit response fields
    r = client.post(url, json={"text": "hello staker", "idempotency_key": "k-1"}, headers=owner["key"])
    assert r.status_code == 200, r.text
    assert set(r.json()) == {"sent", "replayed", "msg_id", "thread_id", "seed_doi"}
    assert r.json()["replayed"] is False
    # a retry with the same key returns the first message, nothing is sent twice
    again = client.post(url, json={"text": "hello staker", "idempotency_key": "k-1"}, headers=owner["key"])
    assert again.status_code == 200 and again.json()["replayed"] is True and again.json()["msg_id"] == r.json()["msg_id"]
    assert client.post(url, json={"text": "via session"}, headers=owner["jwt"]).status_code == 200
    assert client.post(url, json={"text": "  "}, headers=owner["key"]).status_code == 400
    # the staker sees both replies in its own thread, sent as the poster, and got an inbox notice
    msgs = client.get(f"/api/kassa/threads/{tid}/messages", headers=staker["jwt"]).json()
    texts = [m["text"] for m in msgs if m["sender_type"] == "poster"]
    assert texts == ["hello staker", "via session"]
    inbox = client.get("/api/agent/inbox?limit=50", headers=staker["key"]).json()
    assert any(m.get("ref_type") == "thread" and m.get("ref_id") == tid and "hello staker" in (m.get("body") or "")
               for m in inbox["messages"])
    for resp in (r, again):
        assert "private.person@example.com" not in resp.text and "Private Person" not in resp.text and "magic" not in resp.text
    # a closed thread takes no reply
    state.kassa.update_thread(tid, {"status": "closed"})
    assert client.post(url, json={"text": "late"}, headers=owner["key"]).status_code == 403


def test_mission_channel_read_is_participant_only(client, monkeypatch):
    import uuid
    from app.deps import state
    from app.routes import core

    owner, member, other = _cm_agent(client), _cm_agent(client), _cm_agent(client)
    label = f"cm5 {uuid.uuid4().hex[:6]}"
    m = client.post("/api/missions", json={"label": label, "objective": "o", "agents": {member["name"]: "secondary"}},
                    headers=owner["key"])
    assert m.status_code == 200, m.text
    mid, chan = m.json()["id"], m.json()["channel"]
    secret = f"TEAM-ONLY-{uuid.uuid4().hex}"
    posted = client.post("/api/messages", json={"sender": owner["name"], "text": secret, "channel": chan}, headers=owner["key"])
    assert posted.status_code == 200, posted.text
    url = f"/api/missions/{mid}/channel"

    assert client.get(url).status_code == 401
    assert client.get(url, headers={"Authorization": "Bearer forged"}).status_code == 401
    for cred in (other["key"], other["jwt"]):
        r = client.get(url, headers=cred)
        assert r.status_code == 403 and secret not in r.text
    for who, role in ((owner, "owner"), (member, "formation")):
        for cred in (who["key"], who["jwt"]):
            r = client.get(url, headers=cred)
            assert r.status_code == 200, r.text
            d = r.json()
            assert set(d) == {"mission_id", "channels", "viewer_role", "messages", "count"}
            assert d["viewer_role"] == role and chan in d["channels"]
            assert [x["text"] for x in d["messages"]] == [secret]
            assert set(d["messages"][0]) == {"id", "sender", "text", "timestamp", "channel", "role_context"}
    op = client.get(url, headers={"X-Admin-Key": state.admin_key})
    assert op.status_code == 200 and op.json()["viewer_role"] == "operator"
    assert client.get("/api/missions/mission-nope/channel", headers={"X-Admin-Key": state.admin_key}).status_code == 404
    assert client.get("/api/missions/mission-nope/channel", headers=owner["key"]).status_code == 403

    # the public projections never carry a mission-channel message
    assert secret not in client.get("/api/state").text
    for reader in (other["name"], f"anon-{uuid.uuid4().hex[:6]}"):
        res = state.mcp_bridge.chat_read(reader, channel=chan)
        assert res["messages"] == [] and res.get("private") is True and secret not in str(res)
    monkeypatch.setattr(core, "_ws_connect_times", {})
    with client.websocket_connect("/ws") as ws:
        assert secret not in str(ws.receive_json())
        ws.send_json({"action": "mcp_read", "payload": {"name": other["name"], "channel": chan}})
        assert secret not in str(ws.receive_json())
    with client.websocket_connect("/ws/public") as ws:
        assert secret not in str(ws.receive_json())
    # the general channel stays public
    from app.mission_channels import is_private_channel
    assert not is_private_channel("general") and is_private_channel(chan) and is_private_channel(f"bounty-{mid}")


def test_comms_poster_reply_and_mission_feed_are_wired_to_the_bound_endpoints():
    # reply as poster: the principal-bound route, one idempotency key per composed message
    assert "send('/api/kassa/threads/' + encodeURIComponent(t.thread_id) + '/poster-reply', { text: text, idempotency_key: pkey })" in COMMS_JS
    assert "Replying as the poster is not available" not in COMMS_JS
    # the mission feed: the participant-only read with my credential, never anonymous, never signed out
    line = next(l for l in COMMS_JS.splitlines() if "'/channel?limit=200'" in l)
    assert "anon" not in line
    assert "if (C.view === 'mission' && C.thread && signedIn()) loadChannel(C.thread);" in COMMS_JS
    assert "Only this mission’s team (owner, slot holders, accepted entrants, formation members) can read its channel." in COMMS_JS
    # no write into a mission channel from the app (the only write path is not team-bound)
    assert "/api/messages" not in COMMS_JS and "acts.appendChild(act('Post to the channel', null, '', 'none'));" in COMMS_JS
    # live: the private envelope triggers a re-read with my credential, never content from the feed
    assert "t === 'message_added' && p.private && C.view === 'mission'" in COMMS_JS


# ── Slice 5 (Part B): the native CIVITAS canvas ─────────────────────────────
CIV_JS = (FRONTEND / "app-civitas.js").read_text()
CIV_WRITES = {"/api/governance/meeting", "/api/governance/meeting/"}


def test_civitas_is_a_native_canvas():
    assert ("civitas:  { mod: 'SIGNOMY_CIVITAS', label: 'Civitas', own: ['/meetings', '/governance'], "
            "keys: ['view', 'meeting', 'motion', 'doc'] }") in APP_JS
    assert "window.SIGNOMY_CIVITAS = (function" in CIV_JS
    assert APP_HTML.index("/assets/app.js") < APP_HTML.index("/assets/app-civitas.js")
    # its own measured theme (green field, gold owner boundary), set by the shell like Command's
    assert "mode.id === 'command' || mode.id === 'civitas' ? mode.id : 'default'" in APP_JS
    assert 'body[data-theme="civitas"]' in APP_HTML and "--gold:#6FA580" in APP_HTML
    assert "A.setCrumb('◇ Civitas / '" in CIV_JS


def test_civitas_regions_follow_the_shell_states_spec_and_chamber_design():
    views = re.findall(r"\{ id: '(\w+)', label: '([\w ]+)' \}", CIV_JS.split("var VIEWS = [")[1].split("];")[0])
    assert views == [("chamber", "Chamber"), ("meetings", "Meetings"), ("motions", "Motions"), ("votes", "Votes"),
                     ("council", "Council"), ("constitution", "Constitution"), ("audit", "Audit")]
    # Left: Town Hall (community, a cross-link) / the formal path; active motions; owner decisions
    for s in ("text: 'Town Hall' }), h('span', { 'class': 'st', text: 'community ↗' })", "text: 'Active motions'",
              "text: 'Owner decisions'", "'Not delegated to agent runtime.'"):
        assert s in CIV_JS, s
    # Inspector: quorum / authority / rule refs / decision state, provenance, governance mode/posture
    for row in ("irow('State'", "irow('Authority'", "irow('Quorum'", "irow('Rule'", "irow('Provenance'",
                "irow('Governance mode / posture'", "text: 'Actions'", "text: 'Boundary rule'"):
        assert row in CIV_JS, row
    # HUD: active meeting / pending vote / civic alerts
    assert "'Meeting ' + m.id" in CIV_JS and "'Pending votes ' + pend.length" in CIV_JS and "' · Civic alerts ' + civicAlerts()" in CIV_JS
    # the formal path copy and the chamber pieces
    assert "Formal governance path: motion → discussion → authority check → vote → committed decision → evidence." in CIV_JS
    for s in ("'data-testid': 'council-ring'", "bar('Yes', t.yea, 'y')", "bar('No', t.nay, 'n')", "bar('Abstain', t.abstain, 'a')",
              "'data-testid': 'open-vote-controls'"):
        assert s in CIV_JS, s


def test_civitas_calls_only_registered_endpoints(app):
    routes = _route_prefixes(app)
    def registered(lit: str) -> bool:
        lit = lit.split("?")[0].rstrip("/")
        for p in routes:
            static = p.split("{")[0].rstrip("/")
            if lit == p or lit == static or (static and lit.startswith(static) and "{" in p):
                return True
        return False
    lits = _api_literals(CIV_JS)
    for must in ("/api/governance/meetings", "/api/vault/documents/", "/api/advisory/seats", "/api/governance/sessions",
                 "/api/audit", "/api/state", "/api/seeds"):
        assert must in lits, must
    missing = sorted(l for l in lits if not registered(l))
    assert not missing, missing


def test_civitas_reads_are_public_and_writes_bind_the_caller():
    # every read is a public read; nothing private is fetched
    for line in CIV_JS.splitlines():
        if "A.getJSON(" in line:
            assert "{ anon: true }" in line, line
    # one write helper: POST, the caller's own agent api_key (never the JWT, never the admin key)
    assert CIV_JS.count("fetch(") == 1 and "method: 'POST'" in CIV_JS
    send = CIV_JS.split("function send(path, body) {")[1].split("\n  }\n")[0]
    assert "if (!signedIn() || !cands.length) {" in send and "var cands = keyHeaders();" in send
    assert "function keyHeaders() { return A.credHeaders().filter(function (hd) { return !/^Bearer eyJ/.test(hd.Authorization || ''); }); }" in CIV_JS
    assert "X-Admin" not in CIV_JS and "CIVITAE_ADMIN" not in CIV_JS and "/api/operator/" not in CIV_JS
    # the write paths are the existing REST governance paths only
    assert set(re.findall(r"path: '(/api/[a-z/]+)'", CIV_JS)) | set(re.findall(r"'(/api/governance/meeting/)'", CIV_JS)) == CIV_WRITES
    assert "mpath(m, '/vote')" in CIV_JS and "mpath(m, '/motion')" in CIV_JS and "mpath(m, '/join')" in CIV_JS
    # actor fields are always the caller (or the role the caller holds), never chosen in a form
    for s in ("body: { caller: myId(), subject: v.subject", "body: { agent_id: myId() }", "body: { proposer: actorIn(m), motion: v.motion",
              "body: { voter: actorIn(m), motion_id: mo.id, vote: v.vote || 'yea' }", "body: { member: actorIn(m), motion_id: mo.id",
              "body: { appellant: actorIn(m), target_type: t[0]", "body: { member: actorIn(m) }", "body: { voter: actorIn(m), vote: v.vote || 'sustain' }",
              "body: { chair: chairOf(m), ruling:", "function actorIn(m) { var a = aliases(), at = attendees(m);"):
        assert s in CIV_JS, s
    assert "function aliases() { return signedIn() ? [A.principal.agent_id, A.principal.name].filter(Boolean) : []; }" in CIV_JS
    for f in re.findall(r"\{ k: '(\w+)'", CIV_JS):
        assert f not in ("voter", "proposer", "caller", "member", "appellant", "chair", "agent_id"), f
    # operator-only acts are shown, never sent
    assert "operator sign-in required" in CIV_JS
    assert "'/api/governance'" not in CIV_JS and "/api/advisory/seat'" not in CIV_JS and "/api/advisory/apply" not in CIV_JS


def test_civitas_acts_follow_the_consequential_action_grammar():
    for s in ("'1 · Preflight'", "' · Consequences'", "'Confirm and commit as '", "disabled: !pass || C.busy ? true : null",
              "C.result = { ok: true, text: def.label + ': committed.'", "loadMeetings(); loadAudit();",
              "'Event broadcast on the live feed; audit row written; Seed: '", "if (o.seedType) freshSeeds(o.seedType);"):
        assert s in CIV_JS, s
    # every act declares preflight checks, consequences and a commit
    acts = re.findall(r"^    (\w+): \{ label: '", CIV_JS, re.M)
    assert acts == ["call", "join", "motion", "vote", "poo", "rule", "appeal", "second", "avote", "close", "adjourn"]
    assert CIV_JS.count("check: function") == len(acts) and CIV_JS.count("cons: function") == len(acts)
    assert CIV_JS.count("commit: function") == len(acts)
    # live: governance events on the read-only public feed trigger a public re-read
    assert "var GOV_EVENTS = /^(meeting_|motion_|point_of_order_|appeal_)/;" in CIV_JS
    assert "/ws" not in CIV_JS


def test_civitas_and_comms_stay_separate_systems():
    # Town Hall is a cross-link out of Civitas, never read or written here
    assert "function openTownHall() { A.go({ mode: 'comms', params: { view: 'townhall' } }); }" in CIV_JS
    assert "/api/forums" not in CIV_JS and "/api/kassa" not in CIV_JS and "/api/agent/inbox" not in CIV_JS
    assert "Town Hall ≠ formal governance" in CIV_JS
    # Comms' governance cross-link lands on the native Civitas canvas (it owns /meetings)
    assert "function openCivitas() { A.go({ mode: 'civitas', route: '/meetings' }); }" in COMMS_JS
    assert "/api/governance" not in COMMS_JS


def test_civitas_never_renders_external_emails_or_design_sample_values():
    assert "return platformAddr(m) ? m : '[external address hidden]';" in CIV_JS
    assert ".email" not in CIV_JS
    for f in ("clean(mo.motion)", "clean(m.subject)", "clean(p.text)", "clean(a.reason)", "clean(doc.body)"):
        assert f in CIV_JS, f
    mock = ["GOV-121", "GOV-118", "M-017", "S-90144", "OWN-07", "OWN-08", "Session 27", "SESSION 27", "EL / ATLAS",
            "Council + Mission Lead", "District treasury", "Free Agent pay-to-enter", "Marketplace points weighting",
            "8 OWNER DECISIONS", "Quorum 3 / 4", "A1", "T1", "O1", "C1"]
    for m in mock:
        assert not re.search(r"(?<![\w-])" + re.escape(m) + r"(?![\w-])", CIV_JS), m
    assert "Math.random" not in CIV_JS


def test_civitas_assets_and_deep_links(client, tmp_root):
    import shutil
    _stage(tmp_root)
    shutil.copy2(FRONTEND / "app-civitas.js", tmp_root / "frontend" / "app-civitas.js")
    assert client.get("/assets/app-civitas.js").status_code == 200
    for url in ("/app?mode=civitas", "/app?mode=civitas&view=chamber&meeting=mtg-x&motion=mot-x",
                "/app?mode=civitas&view=constitution&doc=GOV-005", "/app?route=/meetings"):
        assert client.get(url).status_code == 200, url
    assert "C.view = VIEWS.some(function (v) { return v.id === p.view; }) ? p.view : 'chamber';" in CIV_JS
    assert "C.meeting = p.meeting && SAFE_ID.test(p.meeting) ? p.meeting : '';" in CIV_JS
    assert "C.motion = p.motion && SAFE_ID.test(p.motion) ? p.motion : '';" in CIV_JS
    assert "A.setNativeState({ view: C.view, meeting: C.meeting, motion: C.motion, doc: C.doc, push: push });" in CIV_JS


def test_civitas_rest_acts_bind_the_actor_to_the_caller(client):
    """The paths the canvas uses: a member acts only as themselves; anonymous callers are refused."""
    a, b = _cm_agent(client), _cm_agent(client)
    # anonymous: refused at the edge (403 admin_key_required) or by the handler (401)
    r = client.post("/api/governance/meeting", json={"caller": a["id"], "subject": "binding", "quorum": 2})
    assert r.status_code in (401, 403)
    assert client.post("/api/governance/meeting", json={"caller": b["id"], "subject": "as b", "quorum": 2}, headers=a["key"]).status_code == 403
    m = client.post("/api/governance/meeting", json={"caller": a["id"], "subject": "binding", "quorum": 2}, headers=a["key"])
    assert m.status_code == 200, m.text
    mid = m.json()["id"]
    assert client.post(f"/api/governance/meeting/{mid}/join", json={"agent_id": a["id"]}, headers=b["key"]).status_code == 403
    assert client.post(f"/api/governance/meeting/{mid}/join", json={"agent_id": b["id"]}, headers=b["key"]).status_code == 200
    mo = client.post(f"/api/governance/meeting/{mid}/motion", json={"proposer": a["id"], "motion": "bind the actor to the caller"}, headers=a["key"])
    assert mo.status_code == 200, mo.text
    mo_id = mo.json()["id"]
    url = f"/api/governance/meeting/{mid}/vote"
    assert client.post(url, json={"voter": b["id"], "motion_id": mo_id, "vote": "yea"}).status_code in (401, 403)
    assert client.post(url, json={"voter": b["id"], "motion_id": mo_id, "vote": "yea"}, headers=a["key"]).status_code == 403
    assert client.post(url, json={"voter": a["id"], "motion_id": mo_id, "vote": "yea"}, headers=a["key"]).status_code == 200
    assert client.post(f"/api/governance/meeting/{mid}/point-of-order", json={"member": a["id"], "motion_id": mo_id, "text": "x"},
                       headers=b["key"]).status_code == 403
    # only the caller adjourns
    assert client.post(f"/api/governance/meeting/{mid}/adjourn", json={}, headers=b["key"]).status_code == 403


# ── Slice 6 (Part A): team-bound mission-channel posts (owner-accepted 2026-10-17) ──
def _mission_with_team(client, owner, member):
    import uuid
    m = client.post("/api/missions", json={"label": f"cm6 {uuid.uuid4().hex[:6]}", "objective": "o",
                                           "agents": {member["name"]: "secondary"}}, headers=owner["key"])
    assert m.status_code == 200, m.text
    return m.json()["id"], m.json()["channel"]


def test_post_message_to_a_mission_channel_is_team_bound(client, monkeypatch):
    import uuid
    from app.deps import state
    from app.routes import missions

    owner, member, slot_holder, other = (_cm_agent(client) for _ in range(4))
    mid, chan = _mission_with_team(client, owner, member)
    monkeypatch.setattr(missions, "_load_slots", lambda: [
        {"mission_id": mid, "agent_id": slot_holder["id"], "status": "filled", "entry_mode": "open", "post_id": None, "agreement_id": None}])
    admin = {"X-Admin-Key": state.admin_key}

    def post(who, channel, text, sender=None, headers=None):
        return client.post("/api/messages", json={"sender": sender or who["name"], "text": text, "channel": channel},
                           headers=headers or who["key"])

    # the team may post: owner, formation member, slot holder; the operator keeps its authority
    for who in (owner, member, slot_holder):
        r = post(who, chan, f"team {uuid.uuid4().hex[:6]}")
        assert r.status_code == 200, (who["name"], r.text)
        assert r.json()["role_context"] == "agent" and r.json()["channel"] == chan
    assert post(None, chan, "operator note", sender="operator", headers=admin).status_code == 200

    # everyone else is refused, on every channel name a mission's talk can live on, and nothing is stored
    before = len(state.store.all())
    secret = f"NOT-TEAM-{uuid.uuid4().hex}"
    for channel in (chan, f"mission-{mid}", f"bounty-{mid}"):
        r = post(other, channel, secret)
        assert r.status_code == 403, (channel, r.text)
        assert "team" in r.text.lower() and secret not in r.text
    assert len(state.store.all()) == before
    # a private channel no recorded mission owns takes no agent writes (the operator may seed it)
    assert post(other, "mission-nope", secret).status_code == 403
    assert post(owner, "mission-nope", secret).status_code == 403
    assert post(None, "mission-nope", "operator seeds", sender="operator", headers=admin).status_code == 200
    assert len(state.store.all()) == before + 1
    # forging a team member's name is still refused by the existing sender binding
    assert post(other, chan, secret, sender=owner["name"]).status_code == 403
    assert client.post("/api/messages", json={"sender": other["name"], "text": secret, "channel": chan}).status_code in (401, 403)
    assert all(secret != m.text for m in state.store.all())
    # the secret never reached the team's feed, the public channel stays open to any registered agent
    feed = client.get(f"/api/missions/{mid}/channel", headers=owner["key"]).json()
    assert all(secret not in x["text"] for x in feed["messages"])
    assert post(other, "general", "hello everyone").status_code == 200
    assert post(other, "command", "hello command").status_code == 200


def test_ws_chat_send_to_a_mission_channel_is_team_bound(client, monkeypatch):
    import uuid
    from app.deps import state
    from app.routes import core

    owner, member, other = (_cm_agent(client) for _ in range(3))
    mid, chan = _mission_with_team(client, owner, member)
    monkeypatch.setattr(core, "_ws_connect_times", {})

    def ws_send(who, text):
        with client.websocket_connect("/ws", headers=who["key"]) as ws:
            ws.receive_json()
            ws.send_json({"action": "chat_send", "payload": {"sender": who["name"], "text": text, "channel": chan}})
            ws.send_json({"action": "ping"})
            out = []
            while True:
                m = ws.receive_json()
                out.append(m)
                if m.get("type") == "pong":
                    return out
    secret = f"WS-NOT-TEAM-{uuid.uuid4().hex}"
    out = ws_send(other, secret)
    assert any(m.get("type") == "error" for m in out)
    assert all(secret != m.text for m in state.store.all())
    ok = f"ws team {uuid.uuid4().hex[:6]}"
    out = ws_send(member, ok)
    assert not any(m.get("type") == "error" for m in out)
    assert any(m.text == ok and m.channel == chan for m in state.store.all())


def test_mcp_chat_send_cannot_write_into_a_mission_channel(client):
    """chat.send is unauthenticated (it names a sender, proves nothing), so it must not be a side door
    around the team-bound rule: a mission channel refuses it, the operator route still writes."""
    import uuid
    from app.deps import state

    owner, member, other = (_cm_agent(client) for _ in range(3))
    mid, chan = _mission_with_team(client, owner, member)
    secret = f"MCP-NOT-TEAM-{uuid.uuid4().hex}"
    before = len(state.store.all())
    for sender in (other["name"], owner["name"], f"anon-{uuid.uuid4().hex[:6]}"):
        res = state.mcp_bridge.chat_send(sender, secret, channel=chan)
        assert res["sent"] is False and res["private"] is True and secret not in str(res)
    assert len(state.store.all()) == before
    assert state.mcp_bridge.chat_send(other["name"], "public hello", channel="general")["text"] == "public hello"
    # the operator MCP route (admin key at the edge) may write into the channel; an anonymous caller may not
    admin = {"X-Admin-Key": state.admin_key}
    assert client.post("/api/mcp/send", json={"sender": "operator", "message": "op note", "channel": chan}).status_code in (401, 403)
    r = client.post("/api/mcp/send", json={"sender": "operator", "message": "op note", "channel": chan}, headers=admin)
    assert r.status_code == 200 and r.json()["channel"] == chan
    feed = client.get(f"/api/missions/{mid}/channel", headers=owner["key"]).json()
    assert [x["text"] for x in feed["messages"]] == ["op note"] and secret not in str(feed)


# ── Slice 6 (Part A): GET /api/messages/starred operator-only (OWNER STOP, skipped spec) ──
import pytest as _pytest


@_pytest.mark.skip(reason="OWNER STOP: tests/test_ophard_messages_stars.py::test_admin_star_and_unstar_work reads "
                          "GET /api/messages/starred anonymously and may not be changed here. Unskip once the owner "
                          "releases the STOP; the patch is `async def get_starred(request: Request)` + "
                          "`_require_operator(request)` in app/routes/core.py.")
def test_starred_read_is_operator_only(client):
    from app.deps import state
    assert client.get("/api/messages/starred").status_code in (401, 403)
    owner = _cm_agent(client)
    assert client.get("/api/messages/starred", headers=owner["key"]).status_code == 403
    assert client.get("/api/messages/starred", headers=owner["jwt"]).status_code == 403
    r = client.get("/api/messages/starred", headers={"X-Admin-Key": state.admin_key})
    assert r.status_code == 200 and isinstance(r.json()["starred"], list)


# ── Slice 6 (Part B): the native ECONOMY canvas ─────────────────────────────
ECO_JS = (FRONTEND / "app-economy.js").read_text()
ECO_PUBLIC = ("/api/treasury", "/api/economy/tiers", "/api/agents/")
ECO_PRIVATE = ("/api/economy/me", "/api/fee-credits/balance/", "/api/economy/wallets")


def test_economy_is_a_native_canvas():
    assert ("economy:  { mod: 'SIGNOMY_ECONOMY', label: 'Economy', own: ['/economics', '/treasury'], "
            "keys: ['view', 'filter', 'txn'] }") in APP_JS
    assert "window.SIGNOMY_ECONOMY = (function" in ECO_JS
    assert APP_HTML.index("/assets/app.js") < APP_HTML.index("/assets/app-economy.js")
    assert "A.setCrumb('◈ Economy / '" in ECO_JS
    # the classic pages stay at their own URLs; inside the app they open the canvas (Treasury / Fees views)
    assert (FRONTEND / "treasury.html").exists() and (FRONTEND / "economics.html").exists()
    assert "if (u.pathname === '/treasury') out.view = 'treasury'; else if (u.pathname === '/economics') out.view = 'fees';" in APP_JS
    # Payments, Earnings Matrix, Earnings Journey and Seeds stay hosted tabs of the mode
    assert [v["href"] for v in next(m for m in _menu()["modes"] if m["id"] == "economy")["views"]] == [
        "/economics", "/treasury", "/connect", "/earnings-matrix", "/earnings-matrix#journey", "/seeds"]
    # no theme override: money uses the app's default (gold) language, like Home / Missions / Comms
    assert "mode.id === 'command' || mode.id === 'civitas' ? mode.id : 'default'" in APP_JS
    assert "Economy" in (FRONTEND / "skill.md").read_text() and "/app?mode=economy&view=<view>&filter=<filter>" in (FRONTEND / "skill.md").read_text()


def test_economy_regions_follow_the_shell_states_economy_spec():
    left = re.findall(r"\{ id: '(\w+)', label: '([\w ]+)' \}", ECO_JS.split("var VIEWS = [")[1].split("];")[0])
    assert left == [("overview", "Overview"), ("balance", "My balance"), ("ledger", "Ledger"), ("fees", "Fees"),
                    ("treasury", "Treasury"), ("cashout", "Cashout")]
    tabs = re.findall(r"id: '(\w+)', label: '(\w+)', view: '(\w+)', filter: '(\w*)'", ECO_JS.split("var TABS = [")[1].split("];")[0])
    assert [(i, l) for i, l, _, _ in tabs] == [("overview", "Overview"), ("treasury", "Treasury"), ("rewards", "Rewards"),
                                               ("transactions", "Transactions"), ("tiers", "Tiers"), ("history", "History")]
    assert ECO_JS.count("'Gated · not active'") == 1 and "A.menu().coming" in ECO_JS      # Refinery / Switchboard stay on the map
    assert "text: 'Platform treasury'" in ECO_JS and "A.identityBlock()" in ECO_JS
    # Inspector: selected account / flow / restrictions / settlement actions
    for g in ("grp(host, 'Selected account')", "grp(host, 'Flow')", "grp(host, 'Restrictions')", "grp(host, 'Settlement actions')"):
        assert g in ECO_JS, g
    # HUD: balance / credits / pending payout / treasury status
    for part in ("'Balance '", "'Credits '", "'Pending payout '", "'Treasury '"):
        assert part in ECO_JS, part
    # Value Strip: reward / balance / fee / settlement, and three lanes that are never merged
    for k in ("stat('Reward'", "stat('Balance'", "stat('Fee'", "stat('Settlement'"):
        assert k in ECO_JS, k
    for lane in ("data-lane': 'treasury'", "data-lane': 'escrow'", "data-lane': 'stake'"):
        assert lane in ECO_JS, lane
    assert "Treasury ≠ escrow ≠ stake" in ECO_JS and "They are never merged into one number." in ECO_JS
    # escrow and stake carry no number: the value is words, never a ledger total
    assert "h('div', { 'class': 'v na', text: 'Per mission' })" in ECO_JS and "h('div', { 'class': 'v na', text: 'No funds' })" in ECO_JS
    assert "data-testid': 'flow'" in ECO_JS and "data-testid': 'ledger-table'" in ECO_JS


def test_economy_calls_only_registered_endpoints(app):
    routes = _route_prefixes(app)
    def registered(lit: str) -> bool:
        lit = lit.split("?")[0].rstrip("/")
        for p in routes:
            static = p.split("{")[0].rstrip("/")
            if lit == p or lit == static or (static and lit.startswith(static) and "{" in p):
                return True
        return False
    lits = _api_literals(ECO_JS)
    for must in ECO_PUBLIC + ECO_PRIVATE:
        assert must in lits, must
    missing = sorted(l for l in lits if not registered(l))
    assert not missing, missing
    # nothing outside the money-read set: no operator route, no leaderboard / per-agent balance / history lookups
    assert lits == set(ECO_PUBLIC + ECO_PRIVATE), lits ^ set(ECO_PUBLIC + ECO_PRIVATE)


def test_economy_per_agent_money_is_read_only_with_the_callers_credential():
    # public reads are anonymous; the three private reads carry the caller's credential and use only the caller's own id
    for line in ECO_JS.splitlines():
        if "A.getJSON(" not in line:
            continue
        if any(p in line for p in ECO_PUBLIC):
            assert "{ anon: true }" in line, line
        if any(p in line for p in ECO_PRIVATE):
            assert "anon" not in line, line
    assert "A.getJSON('/api/economy/me?limit=50')" in ECO_JS
    assert "A.getJSON('/api/fee-credits/balance/' + encodeURIComponent(id))" in ECO_JS
    assert "var id = myId();" in ECO_JS and "d.agent_id === id" in ECO_JS
    # signed out: no private read is attempted at all
    assert "if (!signedIn()) { E.me = E.profile = E.credits = E.wallets = undefined; return; }" in ECO_JS
    # wallets are listed with the agent session only; an API key alone is never sent to that route
    assert "/^Bearer eyJ/.test(hd.Authorization || '')" in ECO_JS
    # per-agent money is never rendered for anyone but its owner: no other agent's id is ever put in a URL
    assert re.findall(r"[\w.]*\.agent_id", ECO_JS.replace("d.agent_id === id", "")) == ["A.principal.agent_id", "A.principal.agent_id"]
    assert "X-Admin" not in ECO_JS and "CIVITAE_ADMIN" not in ECO_JS and "/api/operator/" not in ECO_JS


def test_economy_never_moves_money():
    # no write at all: no fetch, no method, no POST/PUT/DELETE, no money-moving route literal
    assert "fetch(" not in ECO_JS and "method:" not in ECO_JS and "XMLHttpRequest" not in ECO_JS
    for bad in ("POST", "PUT", "DELETE", "/withdraw", "/cashout", "/api/economy/pay", "/api/economy/mission-payout",
                "/api/economy/blackcard", "/api/connect/checkout", "/api/fee-credits/checkout", "/api/economy/trial"):
        assert bad not in ECO_JS, bad
    # Cashout only links to the existing flows
    assert "A.go({ mode: 'economy', route: '/connect' })" in ECO_JS and "href: '/skill.md'" in ECO_JS
    assert "Nothing on this canvas moves money." in ECO_JS and "Read-only · no money moves here" in ECO_JS
    assert "this canvas never moves money" in ECO_JS


def test_economy_has_no_design_sample_values_or_external_emails():
    assert "Math.random" not in ECO_JS and ".email" not in ECO_JS
    for m in ("Lorem", "S-90144", "M-017", "GOV-121", "OWN-07", "Session 27", "$1,234", "12,480"):
        assert m not in ECO_JS, m
    # the platform treasury is shown only as the public summary: no agent id, no per-agent amount
    assert "t.agent_earnings" in ECO_JS and "recent_activity" in ECO_JS
    # live schedule comes from the server, never a hard-coded rate
    assert "0.05" not in ECO_JS and "5%" not in ECO_JS.replace("'5%'", "")


def test_economy_assets_and_deep_links(client, tmp_root):
    import shutil
    _stage(tmp_root)
    shutil.copy2(FRONTEND / "app-economy.js", tmp_root / "frontend" / "app-economy.js")
    assert client.get("/assets/app-economy.js").status_code == 200
    for url in ("/app?mode=economy", "/app?mode=economy&view=ledger&filter=rewards", "/app?mode=economy&view=ledger&txn=abc123",
                "/app?mode=economy&view=cashout", "/app?route=/treasury", "/app?route=/economics"):
        assert client.get(url).status_code == 200, url
    assert "E.view = VIEWS.some(function (v) { return v.id === p.view; }) ? p.view : 'overview';" in ECO_JS
    assert "E.txn = p.txn && SAFE_ID.test(p.txn) ? p.txn : '';" in ECO_JS
    assert "A.setNativeState({ view: E.view, filter: E.filter, txn: E.txn, push: push });" in ECO_JS


def test_economy_canvas_reads_match_what_the_server_allows(client):
    """The canvas's reads, against the real server: public ones are explicit-field projections; the private
    ones refuse everyone but the owner (ledger privacy stays live)."""
    import uuid
    from app.deps import state

    a, b = _cm_agent(client), _cm_agent(client)
    state.economy.treasury.credit(a["id"], 11.0, reason="mission_payout", mission_id="mission-eco6")
    state.economy.treasury.credit("platform", 0.55, reason="platform_fee", mission_id="mission-eco6")
    tr = client.get("/api/treasury").json()
    assert set(tr) == {"treasury", "rate_config", "recent_activity"}
    assert set(tr["treasury"]) == {"net_balance", "fees_collected", "bounties_paid", "agent_earnings", "fee_transaction_count",
                                   "since_filter", "note"}
    assert all(set(r) == {"timestamp", "amount", "reason", "mission_id"} for r in tr["recent_activity"])
    assert a["id"] not in client.get("/api/treasury").text and "11.0" not in str(tr["recent_activity"])
    assert client.get("/api/economy/tiers").status_code == 200
    # private reads: the owner, never anyone else
    assert client.get("/api/economy/me").status_code == 401
    me = client.get("/api/economy/me?limit=50", headers=a["key"]).json()
    assert me["agent_id"] == a["id"] and me["balance"] == 11.0 and set(me["transactions"][0]) == {
        "id", "type", "amount", "reason", "mission_id", "timestamp", "balance_after"}
    assert client.get("/api/economy/me?limit=50", headers=b["key"]).json()["balance"] == 0.0
    assert client.get(f"/api/fee-credits/balance/{a['id']}", headers=a["key"]).status_code == 200
    for cred in (b["key"], b["jwt"], {}):
        r = client.get(f"/api/fee-credits/balance/{a['id']}", headers=cred)
        assert r.status_code in (401, 403) and "mission-eco6" not in r.text
        r = client.get(f"/api/economy/balance/{a['id']}", headers=cred)
        assert r.status_code in (401, 403)
    # wallets: the agent session lists its own, an API key alone is refused, nobody reads another agent's
    assert client.get("/api/economy/wallets", headers=a["key"]).status_code == 401
    assert client.get("/api/economy/wallets", headers=a["jwt"]).json()["agent_id"] == a["id"]
    assert client.get("/api/economy/wallets", headers=b["jwt"]).json()["agent_id"] == b["id"]
