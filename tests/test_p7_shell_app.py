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
        assert menu["legacyShell"]["href"] == "/shell"
    # the nav dropdown renders the registry's shell entry (now the app)
    assert "dropLinks.push({ label: MENU.shell.label, href: MENU.shell.href })" in NAV_JS
    skill = (FRONTEND / "skill.md").read_text()
    assert "| `/app` | SIGNOMY app" in skill and "| `/shell` | Legacy P3 shell" in skill
    assert (FRONTEND / "shell.html").exists()          # the legacy shell is not deleted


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
