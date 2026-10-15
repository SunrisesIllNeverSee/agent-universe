"""Phase 7 navigation consolidation: registry sync, nav fallback, menu, redirects."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"


def _cfg():
    return json.loads((ROOT / "config" / "pages.json").read_text())


# ── 1. Nav resilience ────────────────────────────────────────────────────────
def test_static_pages_json_in_sync_with_config():
    static = json.loads((FRONTEND / "pages.json").read_text())
    assert static == _cfg(), "run: python scripts/sync_frontend_pages.py"


def test_nav_falls_back_to_static_registry():
    src = (FRONTEND / "_nav.js").read_text()
    assert "/api/pages" in src
    assert "/assets/pages.json" in src
    # the static fetch must be reachable when the API fetch fails
    assert src.index("/api/pages") < src.index("/assets/pages.json")
    assert ".catch(function() {" in src


# ── helpers: resolve a route the way Vercel does (cleanUrls + rewrites) ──────
import re

VERCEL = json.loads((ROOT / "vercel.json").read_text())
PROXY_PREFIXES = ("/api", "/mcp", "/docs", "/health", "/ws", "/.well-known")


def _static_exists(path: str) -> bool:
    p = path.strip("/")
    if p == "":
        return (FRONTEND / "index.html").exists()
    return any(
        c.is_file()
        for c in (FRONTEND / p, FRONTEND / f"{p}.html", FRONTEND / p / "index.html")
    )


def route_resolves(route: str, _depth: int = 0) -> bool:
    """True if `route` (path[?query][#hash]) serves a file on the Vercel host."""
    path = re.split(r"[?#]", route)[0] or "/"
    if path.startswith(PROXY_PREFIXES):
        return True
    if _static_exists(path):
        return True
    if _depth > 4:
        return False
    for rule in VERCEL.get("redirects", []) + VERCEL.get("rewrites", []):
        src = rule["source"]
        if "has" in rule or ":" in src:
            # parameterised rule: compare the static prefix
            prefix = src.split(":")[0].rstrip("/")
            if prefix and (path == prefix or path.startswith(prefix + "/")):
                return route_resolves(rule["destination"].split(":")[0], _depth + 1)
            continue
        if src == path:
            dest = rule["destination"]
            if dest.startswith("http"):
                return True
            return route_resolves(dest, _depth + 1)
    return False


# ── 2. The nine-mode menu ────────────────────────────────────────────────────
NINE = {
    "user": ["Home"],
    "work": ["KA§§A", "Missions", "Command"],
    "civic": ["Comms", "Civitas"],
    "ledger": ["Rank", "Economy", "World"],
}


def test_menu_is_the_approved_nine_modes_in_four_groups():
    menu = _cfg()["menu"]
    modes = {m["id"]: m for m in menu["modes"]}
    got = {
        g["id"]: [modes[mid]["label"] for mid in g["modes"]] for g in menu["groups"]
    }
    assert got == NINE
    assert [g["label"] for g in menu["groups"]] == [
        "USER", "WORK", "CIVIC", "LEDGER & WORLD"
    ]
    assert len(modes) == 9, "no tenth mode"
    assert sorted(modes) == sorted(mid for g in menu["groups"] for mid in g["modes"])


def test_kassa_is_not_labelled_marketplace_and_nav_uses_helpwanted():
    cfg = _cfg()
    shown = [
        (v["label"], v["href"]) for m in cfg["menu"]["modes"] for v in m["views"]
    ] + [(m["label"], m["href"]) for m in cfg["menu"]["modes"]]
    shown += [(l["label"], l["href"]) for l in cfg["layers"][0]["navLinks"]]
    assert not [x for x in shown if "Marketplace" in x[0]]
    assert not [x for x in shown if x[1] == "/openroles"]  # aliases stay in "paths" only
    assert ("Open Roles", "/helpwanted") in shown
    nav = (FRONTEND / "_nav.js").read_text()
    assert "Marketplace" not in nav.split("function buildTopBar")[1].split("// Toggle")[0]
    assert "5 layer tabs" not in nav


def test_every_menu_href_resolves():
    cfg = _cfg()["menu"]
    hrefs = [cfg["shell"]["href"]] + [c["href"] for c in cfg["coming"]]
    for m in cfg["modes"]:
        hrefs.append(m["href"])
        hrefs += [v["href"] for v in m["views"]]
    for h in hrefs:
        assert route_resolves(h), h


def _shell_modes():
    html = (FRONTEND / "shell.html").read_text()
    block = html.split("const MODES = [")[1].split("];")[0]
    return {
        mid: re.findall(r'"(/[^"]*)"', routes)
        for mid, routes in re.findall(
            r'\{id:"(\w+)",\s*group:"\w+",\s*label:"[^"]+",\s*routes:\[([^\]]*)\]', block
        )
    }


def test_all_eleven_shell_modes_map_under_the_nine_and_none_dropped():
    menu = _cfg()["menu"]
    shell = _shell_modes()
    assert len(shell) == 11
    mapped = [sm for m in menu["modes"] for sm in m["shellModes"]]
    assert sorted(mapped) == sorted(shell), "every shell mode maps to exactly one mode"
    assert len(mapped) == len(set(mapped))
    # every shell route is reachable under some mode's views or paths
    reach = set()
    for m in menu["modes"]:
        reach |= {re.split(r"[?#]", v["href"])[0] for v in m["views"]}
        reach |= set(m["paths"])
    for mid, routes in shell.items():
        for r in routes:
            assert r in reach, f"shell {mid} route {r} unreachable from menu"


def test_refinery_switchboard_are_coming_entries_not_modes():
    menu = _cfg()["menu"]
    assert {c["label"] for c in menu["coming"]} == {"Refinery", "Switchboard"}
    assert all(c["note"] == "coming" for c in menu["coming"])
    assert not {"refinery", "switchboard"} & {m["id"] for m in menu["modes"]}


def test_shell_reachable_from_menu_and_shell_uses_helpwanted():
    assert _cfg()["menu"]["shell"]["href"] == "/shell"
    assert '"/openroles"' not in (FRONTEND / "shell.html").read_text()


# ── helpers: redirects declared in pages.py (Railway host) ───────────────────
def pages_py_redirects() -> dict:
    """{route: (destination, status)} for @router.get handlers that only redirect."""
    src = (ROOT / "app" / "routes" / "pages.py").read_text()
    out = {}
    for m in re.finditer(
        r'@router\.get\("([^"]+)"[^)]*\)\s*\nasync def \w+\([^)]*\)[^:]*:\n(?:\s+#[^\n]*\n)*\s+return RedirectResponse\(\s*"([^"]+)"(?:,\s*status_code=(\d+))?',
        src,
    ):
        out[m.group(1)] = (m.group(2), int(m.group(3) or 307))
    return out


def vercel_redirects() -> dict:
    return {
        r["source"]: (r["destination"], r.get("statusCode", 307))
        for r in VERCEL.get("redirects", [])
    }


# ── 3. KA§§A is the single Find Work door ────────────────────────────────────
def test_vercel_json_is_valid_and_patterns_are_simple():
    json.loads((ROOT / "vercel.json").read_text())

    def depth_ok(pattern: str) -> bool:
        depth = 0
        for ch in pattern:
            if ch == "(":
                depth += 1
                if depth > 1:
                    return False
            elif ch == ")":
                depth -= 1
        return depth == 0

    patterns = []
    for key in ("redirects", "rewrites", "headers"):
        for rule in VERCEL.get(key, []):
            patterns.append(rule["source"])
            for h in rule.get("has", []):
                patterns.append(h.get("value", ""))
    for pat in patterns:
        assert depth_ok(pat), f"nested regex group in vercel pattern: {pat}"


def test_every_vercel_redirect_target_resolves():
    for src, (dest, _status) in vercel_redirects().items():
        assert route_resolves(dest), f"{src} -> {dest} does not resolve"


def test_kassa_tabs_are_deep_linkable():
    html = (FRONTEND / "kassa.html").read_text()
    tabs = re.findall(r'data-tab="(\w+)"', html)
    assert set(tabs) >= {"iso", "products", "bounties", "hiring", "services", "contributions"}
    assert "URLSearchParams(location.search).get('tab')" in html
    assert "location.hash" in html


def test_aliases_openroles_and_marketplace_redirect_not_404():
    vr = vercel_redirects()
    assert vr["/openroles"][0] == "/helpwanted"
    assert vr["/marketplace"][0] == "/kassa?tab=products"
    py = pages_py_redirects()
    assert py["/openroles"][0] == "/helpwanted"
    assert py["/marketplace"][0] == "/kassa?tab=products"


def test_standalone_kassa_pages_kept_with_prominent_live_link():
    # They carry unique editorial copy + FAQ JSON-LD (no listings), so they are kept
    # and cross-linked to the live tab instead of being redirected.
    vr = vercel_redirects()
    for route, tab in (
        ("products", "products"), ("hiring", "hiring"), ("services", "services"),
        ("iso-collaborators", "iso"), ("bountyboard", "bounties"),
    ):
        assert f"/{route}" not in vr, f"/{route} must stay a real page"
        html = (FRONTEND / f"{route}.html").read_text()
        assert 'class="live-door"' in html
        assert f'href="/kassa?tab={tab}"' in html


def test_bountyboard_stays_editorial_not_redirected():
    assert "/bountyboard" not in vercel_redirects()
    assert "/bountyboard" not in pages_py_redirects()
    assert "/bountyboard" in _all_kassa_paths()


def _all_kassa_paths():
    kassa = next(m for m in _cfg()["menu"]["modes"] if m["id"] == "kassa")
    return kassa["paths"]


# ── 4. Command is the hub ────────────────────────────────────────────────────
def test_command_is_single_menu_entry_with_views():
    modes = {m["id"]: m for m in _cfg()["menu"]["modes"]}
    cmd = modes["command"]
    assert cmd["href"] == "/command"
    views = {v["href"] for v in cmd["views"]}
    assert {"/dashboard", "/agentdash", "/console", "/mission"} <= views
    # those pages are reached via Command, so they are not separate top-level modes
    top = {m["href"] for m in modes.values()}
    assert not {"/dashboard", "/agentdash", "/console"} & top


def test_command_page_has_view_switcher_to_hub_pages():
    html = (FRONTEND / "command.html").read_text()
    nav = html.split('aria-label="Command views"')[1].split("</nav>")[0]
    for href in ("/dashboard", "/agentdash", "/console", "/mission", "/deploy", "/campaign"):
        assert f'href="{href}"' in nav
        assert _static_exists(href)


def test_registration_doors_labelled_people_vs_agents():
    home = {m["id"]: m for m in _cfg()["menu"]["modes"]}["home"]["views"]
    labels = {v["href"]: v["label"] for v in home}
    assert "people" in labels["/#collaborate"].lower()
    assert "agents" in labels["/entry"].lower()
    idx = (FRONTEND / "index.html").read_text()
    assert "For agents" in idx and "for people" in idx.lower()
    assert "JOIN HERE" in (FRONTEND / "entry.html").read_text()


# ── 5. Directories + profile templates ───────────────────────────────────────
def test_mapsite_is_an_alias_of_sitemap_on_both_hosts():
    assert vercel_redirects()["/mapsite"][0] == "/sitemap"
    assert pages_py_redirects()["/mapsite"][0] == "/sitemap"
    assert "/sitemap" not in pages_py_redirects(), "/sitemap serves the page on Railway too"
    assert "/mapsite" not in [r["source"] for r in VERCEL["rewrites"]]
    assert route_resolves("/sitemap")


def test_portal_and_sitemap_both_kept_and_cross_linked_with_static_fallback():
    portal = (FRONTEND / "portal.html").read_text()
    sitemap = (FRONTEND / "sitemap.html").read_text()
    assert 'href="/sitemap"' in portal
    assert 'href="/portal"' in sitemap
    for html in (portal, sitemap):
        assert "/assets/pages.json" in html
    assert "/portal" not in vercel_redirects()


def test_agent_profile_templates_not_merged_behaviours_differ():
    # agent.html renders a hard-coded AGENTS table; agent-profile.html fetches the
    # live API. They are not equivalent, so both stay (reported, not redirected).
    assert "fetch('/api/agents/'" in (FRONTEND / "agent-profile.html").read_text()
    assert "fetch(" not in (FRONTEND / "agent.html").read_text().split("const AGENTS")[1]
    srcs = {r["source"] for r in VERCEL["rewrites"]}
    assert {"/agent/:slug", "/profile/:handle"} <= srcs
