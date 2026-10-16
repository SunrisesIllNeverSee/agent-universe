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
