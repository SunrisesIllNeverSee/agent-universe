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
    # owner decision 2026-10-16: the menu "Shell" entry opens the new app (/app);
    # slice 9 (owner R1, 2026-10-20): /shell now 301-redirects to /app, so there is no legacy-shell menu entry.
    assert _cfg()["menu"]["shell"]["href"] == "/app"
    assert "legacyShell" not in _cfg()["menu"]
    assert vercel_redirects()["/shell"] == ("/app", 301)
    assert route_resolves("/shell")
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
    # slice 9 (owner R3): /portal redirects into the app; the directory page lives on at /portal-directory,
    # which is the Portal view's non-redirecting source and the static fallback.
    portal = (FRONTEND / "portal-directory.html").read_text()
    sitemap = (FRONTEND / "sitemap.html").read_text()
    assert 'href="/sitemap"' in portal
    assert 'href="/portal-directory"' in sitemap
    for html in (portal, sitemap):
        assert "/assets/pages.json" in html
    assert vercel_redirects()["/portal"] == ("/app?mode=home&route=/portal-directory", 301)
    assert "/portal-directory" not in vercel_redirects()


def test_agent_profile_templates_not_merged_behaviours_differ():
    # agent.html renders a hard-coded AGENTS table; agent-profile.html fetches the
    # live API. They are not equivalent, so both stay (reported, not redirected).
    assert "fetch('/api/agents/'" in (FRONTEND / "agent-profile.html").read_text()
    assert "fetch(" not in (FRONTEND / "agent.html").read_text().split("const AGENTS")[1]
    srcs = {r["source"] for r in VERCEL["rewrites"]}
    assert {"/agent/:slug", "/profile/:handle"} <= srcs


# ── 6. Route cleanups ────────────────────────────────────────────────────────
def test_pages_py_and_vercel_redirects_agree_where_both_define_one():
    vr, py = vercel_redirects(), pages_py_redirects()
    both = sorted(set(vr) & set(py))
    assert {"/openroles", "/marketplace", "/mapsite", "/welcome", "/mission-console",
            "/civitae-map", "/flowchart"} <= set(both)
    for route in both:
        assert vr[route] == py[route], f"{route}: vercel {vr[route]} != pages.py {py[route]}"


def test_pages_py_only_routes_now_point_at_real_pages_on_both_hosts():
    vr = vercel_redirects()
    expect = {
        "/welcome": "/academia",
        "/civitae-map": "/kingdoms",
        "/flowchart": "/sitemap",
        "/mission-console": "/",
    }
    for route, dest in expect.items():
        assert vr[route][0] == dest
        assert route_resolves(dest)
    assert not (FRONTEND / "flowchart.html").exists()  # documented: no such page


def test_entry_routes_agree_between_hosts_and_serve_entry_page():
    src = (ROOT / "app" / "routes" / "pages.py").read_text()
    block = src.split('@router.get("/entry")')[1].split("@router")[0]
    assert "entry.html" in block and "RedirectResponse" not in block
    assert "/entry" not in vercel_redirects()  # Vercel serves entry.html via cleanUrls
    assert _static_exists("/entry")
    assert "academia#register" not in src


def test_admin_links_to_payouts():
    html = (FRONTEND / "admin.html").read_text()
    assert 'href="/admin/payouts"' in html
    assert route_resolves("/admin/payouts")


def test_footer_labels_point_at_matching_targets():
    js = (FRONTEND / "_footer.js").read_text()
    pairs = dict(re.findall(r"\{ label: '([^']+)',\s+href: '([^']+)'", js))
    assert pairs["Blog"] == "/blog"
    assert pairs["Tools"] == "/tools/earnings-calculator"   # /tools itself redirects into the Portal view (slice 9)
    assert pairs["Metrics"] == "/metrics"
    assert pairs["Alternatives"] == "/alternatives"
    assert pairs["All guides"] == "/guides"
    assert pairs["All comparisons"] == "/vs"
    assert "Patent Info" not in pairs and pairs["About"] == "/about"
    for href in pairs.values():
        if href.startswith("/"):
            assert route_resolves(href), href


def test_seo_cluster_hubs_link_every_member_including_former_orphans():
    for cluster in ("vs", "alternatives", "metrics", "tools"):
        hub = (FRONTEND / cluster / "index.html").read_text()
        members = [
            p.stem for p in (FRONTEND / cluster).glob("*.html") if p.stem != "index"
        ]
        assert members
        for slug in members:
            assert f'href="/{cluster}/{slug}"' in hub, f"/{cluster}/{slug} not linked from hub"


def test_stale_join_references_replaced_in_json_ld():
    offenders = [
        str(p.relative_to(FRONTEND))
        for p in FRONTEND.rglob("*.html")
        if "signomy.xyz/join" in p.read_text(errors="ignore")
    ]
    assert not offenders, offenders
    assert vercel_redirects()["/join"][0] == "/#collaborate"  # old links still land


def test_mission_control_label_does_not_imply_formal_governance():
    dash = (FRONTEND / "dashboard.html").read_text()
    assert "Operating Posture" in dash
    assert 'dash-card-label">Governance Status' not in dash
    for p in FRONTEND.rglob("*.html"):
        assert "OPEN GOVERNANCE" not in p.read_text(errors="ignore"), p


def test_mode_strip_scrolls_on_narrow_screens():
    """Nine modes don't fit a phone: the tab strip must scroll, not clip (lead review 2026-10-15)."""
    from pathlib import Path
    js = (Path(__file__).resolve().parents[1] / "frontend" / "_nav.js").read_text()
    assert ".cn-layers{min-width:0;overflow-x:auto" in js
    assert "layers.scrollLeft" in js


# ── skill.md (agent onboarding) follows the P7 nav ───────────────────────────
def _skill_sitemap_routes():
    s = (FRONTEND / "skill.md").read_text()
    sec = s.split("## Complete Sitemap", 1)[1].split("\n## ", 1)[0]
    return re.findall(r"^\| `([^`]+)` \|", sec, re.M)


def test_skill_sitemap_routes_resolve_and_avoid_redirect_sources():
    routes = _skill_sitemap_routes()
    assert len(routes) > 40
    redirect_sources = {r["source"] for r in VERCEL.get("redirects", [])}
    stale = [r for r in routes if r.split("?")[0].split("#")[0] in redirect_sources]
    assert not stale, f"skill.md lists redirected routes: {stale}"
    broken = [r for r in routes if r != "/skill.md" and not route_resolves(r)]
    assert not broken, f"skill.md lists routes that don't resolve: {broken}"


def test_skill_sitemap_covers_every_menu_mode():
    routes = set(_skill_sitemap_routes())
    for mode in _cfg()["menu"]["modes"]:
        assert mode["href"] in routes, mode["id"]
