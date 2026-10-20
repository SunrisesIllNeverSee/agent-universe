"""Phase 7 slice 9: the owner-approved page consolidation (2026-10-20).

R1 /shell, R2 /meetings, R3 /portal, R4 /tools index: 301 redirects into /app.
M1/M2 /earnings-matrix + /earnings-journey: one page, the journey is its #journey tab.
M3 the two calculators: one page, both URLs.
M4 /faq: duplicated questions share the /faq wording.
D3 /vault-doc: the sitemap lists the six real vault documents instead of the template.
"""
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from app.routes.pages import PORTAL_VIEW, SLICE9_REDIRECTS
from tests.test_p7_nav import FRONTEND, ROOT, VERCEL, _cfg, route_resolves, vercel_redirects

APP_JS = (FRONTEND / "app.js").read_text()
APP_HTML = (FRONTEND / "app.html").read_text()


def _loc(client, url):
    r = client.get(url, follow_redirects=False)
    return r.status_code, r.headers.get("location")


# ── redirects: one test per path, on the real FastAPI routes ─────────────────
@pytest.mark.parametrize("src,dest", [
    ("/shell", "/app"),
    ("/meetings", "/app?mode=civitas&view=meetings"),
    ("/portal", "/app?mode=home&route=/portal-directory"),
    ("/tools", "/app?mode=home&route=/portal-directory"),     # final target, no double hop
    ("/earnings-journey", "/earnings-matrix#journey"),
    ("/agent-earnings-journey", "/earnings-matrix#journey"),  # old alias goes straight to the section
])
def test_redirect_is_permanent_and_lands_on_the_final_target(client, src, dest):
    assert _loc(client, src) == (301, dest)
    assert SLICE9_REDIRECTS[src] == dest


def test_tools_redirect_does_not_chain_through_portal(client):
    assert _loc(client, "/tools")[1] == PORTAL_VIEW
    assert _loc(client, "/tools")[1] != "/portal"


@pytest.mark.parametrize("src,query,want", [
    ("/shell", "route=/kassa", "/app?route=/kassa"),
    ("/shell", "route=/missions?mission=abc", "/app?route=/missions%3Fmission%3Dabc"),
    ("/meetings", "meeting=mtg-1", "/app?mode=civitas&view=meetings&meeting=mtg-1"),
    ("/portal", "utm_source=ai&utm_medium=answer_engine", "/app?mode=home&route=/portal-directory&utm_source=ai&utm_medium=answer_engine"),
    ("/tools", "utm_source=x", "/app?mode=home&route=/portal-directory&utm_source=x"),
    ("/earnings-journey", "utm_source=ai", "/earnings-matrix?utm_source=ai#journey"),
])
def test_redirect_keeps_the_query_string(client, src, query, want):
    assert _loc(client, f"{src}?{query}") == (301, want)


def test_redirect_fixed_params_win_and_cannot_be_overridden(client):
    # /shell?mode=... must not be able to rewrite the destination's own mode
    assert _loc(client, "/meetings?mode=economy")[1] == "/app?mode=civitas&view=meetings"


@pytest.mark.parametrize("hostile", ["//evil.example/x", "https://evil.example", "/api/operator/stats", "/shell"])
def test_shell_redirect_is_never_an_open_redirect(client, hostile):
    status, loc = _loc(client, "/shell?route=" + hostile)
    assert status == 301 and loc.startswith("/app?route=") and not loc.startswith("//")
    assert urlsplit(loc).netloc == ""


def test_vercel_json_mirrors_every_slice9_redirect_with_a_301():
    vr = vercel_redirects()
    for src, dest in SLICE9_REDIRECTS.items():
        assert vr[src] == (dest, 301), src
    # an old alias that pointed at a now-retired URL goes to the final target (no chains)
    assert vr["/civitae-roadmap"] == (PORTAL_VIEW, 301)
    # no slice-9 redirect lands on another redirect
    for src in SLICE9_REDIRECTS:
        assert urlsplit(vr[src][0]).path not in vr, f"{src} chains through {vr[src][0]}"


def test_a_redirected_url_is_never_also_a_rewrite_or_a_static_alias():
    rewrite_sources = {r["source"] for r in VERCEL["rewrites"]}
    for src in SLICE9_REDIRECTS:
        assert src not in rewrite_sources, f"{src} is redirected and rewritten"
    assert "/portal" not in rewrite_sources


# ── R3: the Portal view must not load /portal (that redirect would nest the app) ──
def test_portal_view_has_a_non_redirecting_source():
    home = {m["id"]: m for m in _cfg()["menu"]["modes"]}["home"]
    portal = [v for v in home["views"] if v["label"] == "Portal"][0]
    assert portal["href"] == "/portal-directory"
    assert "/portal-directory" in home["paths"] and "/portal" in home["paths"]   # old deep links still resolve
    assert "/portal-directory" not in vercel_redirects() and "/portal-directory" not in SLICE9_REDIRECTS
    assert route_resolves("/portal-directory")
    html = (FRONTEND / "portal-directory.html").read_text()
    assert 'name="robots" content="noindex, follow"' in html
    assert 'rel="canonical" href="https://signomy.xyz/portal-directory"' in html
    assert not (FRONTEND / "portal.html").exists()                              # cleanUrls would bounce /portal.html


def test_no_hosted_view_loads_a_redirecting_url():
    """The loop guard: every view/path a hosted frame can load must be a real page, or a route the
    native canvas owns inside the app (those never reach the network)."""
    native_own = set()
    for m in re.finditer(r"own: \[([^\]]*)\]", APP_JS):
        native_own |= set(re.findall(r"'(/[^']*)'", m.group(1)))
    sources = set(vercel_redirects())
    for mode in _cfg()["menu"]["modes"]:
        for v in mode["views"]:
            path = re.split(r"[?#]", v["href"])[0]
            assert path not in sources or path in native_own, f"{mode['id']} view {v['label']} loads {path}, which redirects"


def test_app_never_nests_itself():
    # a hosted page that links to a URL that now redirects to /app lands in the frame as the app: hand over, do not boot
    assert "window.self !== window.top" in APP_HTML and "data-signomy-shell" in APP_HTML
    assert "P.SIGNOMY_APP.openFromQuery(location.search)" in APP_HTML and "window.stop()" in APP_HTML
    assert APP_HTML.index("window.stop()") < APP_HTML.index("/assets/app.js")
    assert "A.openFromQuery = function (search)" in APP_JS
    assert "frame.contentWindow.location.replace(S.route)" in APP_JS       # the nested copy in the frame is replaced
    # an old bookmark /app?route=/portal opens the page's non-redirecting source
    assert "var RETIRED = { '/portal': '/portal-directory', '/tools': '/portal-directory', '/earnings-journey': '/earnings-matrix#journey' };" in APP_JS
    assert APP_JS.index("RETIRED[p]") > APP_JS.index("p === '/app' || p === '/shell'")   # still fail closed first


def test_p3_shell_file_is_kept_but_not_served_and_hosts_the_portal_source():
    src = (ROOT / "app" / "routes" / "pages.py").read_text()
    block = src.split('@router.get("/shell")')[1].split("@router")[0]
    assert "redirect_with_query" in block and "FileResponse" not in block
    assert (FRONTEND / "shell.html").exists()
    assert 'routes:["/portal-directory","/kingdoms"]' in (FRONTEND / "shell.html").read_text()


# ── R2: /meetings is the native Civitas canvas ───────────────────────────────
def test_meetings_url_opens_the_native_civitas_meetings_view():
    assert "own: ['/meetings', '/governance']" in APP_JS            # the canvas owns the route inside the app
    civ = (FRONTEND / "app-civitas.js").read_text().split("var VIEWS = [")[1].split("];")[0]
    assert "{ id: 'meetings', label: 'Meetings' }" in civ                 # ?view=meetings is a real view
    assert SLICE9_REDIRECTS["/meetings"] == "/app?mode=civitas&view=meetings"


# ── M1 + M2: one earnings page ───────────────────────────────────────────────
def test_earnings_journey_is_a_tab_of_the_matrix_page():
    page = (FRONTEND / "agent-earnings-matrix.html").read_text()
    assert not (FRONTEND / "agent-earnings-journey.html").exists()
    assert 'data-tab="journey"' in page and 'id="tab-journey"' in page
    for sid in ("j-arch-grid", "j-assume-panel", "j-milestone-row", "j-mainChart", "j-stream-tbl", "j-insight-row"):
        assert f'id="{sid}"' in page
    assert "Casual Agent" in page                                    # the archetype data came across
    assert "chart.umd.js" in page and "window.jRender=jRender" in page
    assert "tab-journey" in page.split("function showTab")[1] or "'tab-'+id" in page.split("function showTab")[1]
    assert "location.hash.slice(1)" in page                          # #journey opens the tab
    assert 'rel="canonical" href="https://signomy.xyz/earnings-matrix"' in page
    assert "agent-earnings-matrix" not in re.sub(r"<noscript>.*?</noscript>", "", page, flags=re.S)
    # ids stay unique: the journey ids are prefixed, so no id appears twice
    ids = re.findall(r'\bid="([^"]+)"', page)
    assert len(ids) == len(set(ids)), sorted({i for i in ids if ids.count(i) > 1})


def test_earnings_registry_and_world_point_at_the_merged_page():
    cfg = json.dumps(_cfg())
    assert '"route": "/earnings-journey"' not in cfg
    econ = {m["id"]: m for m in _cfg()["menu"]["modes"]}["economy"]
    assert {"label": "Earnings Journey", "href": "/earnings-matrix#journey"} in econ["views"]
    world = (ROOT / "config" / "world_districts.json").read_text()
    assert '"surface": "/earnings-journey"' not in world and '"surface": "/earnings-matrix#journey"' in world


# ── M3: one calculator, both URLs ────────────────────────────────────────────
def test_both_calculator_urls_serve_the_one_merged_page():
    rewrites = {r["source"]: r["destination"] for r in VERCEL["rewrites"]}
    assert rewrites["/tools/trust-tier-calculator"] == "/tools/earnings-calculator"
    assert not (FRONTEND / "tools" / "trust-tier-calculator.html").exists()
    assert route_resolves("/tools/trust-tier-calculator") and route_resolves("/tools/earnings-calculator")
    src = (ROOT / "app" / "routes" / "pages.py").read_text()
    block = src.split('@router.get("/tools/earnings-calculator")')[1].split("async def")[0]
    assert '@router.get("/tools/trust-tier-calculator")' in block        # both URLs, one handler (Railway host)
    assert "earnings-calculator.html" in src.split("async def tools_calculator_page")[1].split("\n\n")[0]


def test_merged_calculator_has_both_views_and_keeps_every_input():
    page = (FRONTEND / "tools" / "earnings-calculator.html").read_text()
    for needle in ('id="mode-earnings"', 'id="fees"', 'id="missions-input"', 'id="reward-input"', 'id="amount-input"',
                   'id="tier-select"', 'id="softlaunch-toggle"', 'id="compare-table"', 'data-period="yearly"',
                   "trust-tier-calculator", "Operations Get", "Contribution Royalties Get", "Sponsorship Pool Gets",
                   "Public bounties only", "Premium slots, treasury ops, priority matching"):
        assert needle in page, needle
    ids = re.findall(r'\bid="([^"]+)"', page)
    assert len(ids) == len(set(ids)), sorted({i for i in ids if ids.count(i) > 1})
    assert 'rel="canonical" href="https://signomy.xyz/tools/earnings-calculator"' in page
    # the fee URL (and #fees) opens the fee view
    assert r"/\/tools\/trust-tier-calculator\/?$/.test(location.pathname)" in page and "location.hash === '#fees'" in page
    ld = [json.loads(m) for m in re.findall(r'<script type="application/ld\+json">(.*?)</script>', page, re.S)]
    faq = [d for d in ld if d["@type"] == "FAQPage"][0]
    assert len(faq["mainEntity"]) == 8


def test_calculator_urls_listed_for_ai_and_only_canonical_in_sitemaps():
    llms = (FRONTEND / "llms.txt").read_text()
    assert "https://signomy.xyz/tools/trust-tier-calculator)" in llms and "https://signomy.xyz/tools/earnings-calculator)" in llms
    for sm in ("sitemap.xml", "sitemap-v2.xml"):
        s = (FRONTEND / sm).read_text()
        assert "/tools/earnings-calculator<" in s and "/tools/trust-tier-calculator<" not in s


# ── M4: FAQ copy ─────────────────────────────────────────────────────────────
def _faq(path):
    s = (FRONTEND / path).read_text()
    out = {}
    for m in re.finditer(r'<script type="application/ld\+json">(.*?)</script>', s, re.S):
        d = json.loads(m.group(1))
        if isinstance(d, dict) and d.get("@type") == "FAQPage":
            out.update({q["name"]: q["acceptedAnswer"]["text"] for q in d["mainEntity"]})
    return s, out


def test_faq_questions_repeated_on_other_pages_use_the_faq_wording():
    _, canon = _faq("faq.html")
    assert len(canon) == 15                       # the one 15-entry FAQPage stays
    shared = 0
    for page in ("index.html", "about.html", "contact.html", "grand-opening.html"):
        html, qa = _faq(page)
        assert len(qa) == 5
        assert 'href="/faq"' in html              # each short FAQ links to the canonical page
        for q, a in qa.items():
            if q in canon:
                shared += 1
                assert a == canon[q], f"{page}: '{q}' differs from /faq"
    assert shared == 5                            # What is Signomy? (x2), What is MO§ES?, How is CIVITAE governed?, patent
    # the same wording is what a visitor reads, not only what the JSON-LD says
    for page in ("index.html", "about.html"):
        html, qa = _faq(page)
        for q in qa:
            if q in canon:
                m = re.search(r"<h3[^>]*>" + re.escape(q) + r"</h3>\s*<p[^>]*>(.*?)</p>", html, re.S)
                assert m, (page, q)
                text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", m.group(1))).strip()
                assert text.startswith(canon[q]), (page, q)
    # no question title appears twice on one page with two different answers
    for page in ("index.html", "about.html"):
        _, qa = _faq(page)
        assert len(qa) == len(set(qa))


# ── D3: /vault-doc in the sitemap ────────────────────────────────────────────
def test_sitemaps_list_the_six_real_vault_documents_not_the_template():
    for sm in ("sitemap.xml", "sitemap-v2.xml"):
        s = (FRONTEND / sm).read_text()
        assert "/vault-doc<" not in s
        for i in range(1, 7):
            assert f"https://signomy.xyz/vault/gov-00{i}<" in s
            assert f'rel="canonical" href="https://signomy.xyz/vault/gov-00{i}"' in (FRONTEND / "vault" / f"gov-00{i}.html").read_text()


# ── nothing we maintain links to a redirected URL ────────────────────────────
def test_nav_registry_sitemaps_and_ai_files_do_not_link_to_redirected_urls():
    redirected = set(SLICE9_REDIRECTS)
    cfg = json.dumps(_cfg())
    # registry: view hrefs, fallback links, page routes (menu `paths` keep old addresses on purpose, so deep links still resolve)
    for mode in _cfg()["menu"]["modes"]:
        for v in mode["views"]:
            path = re.split(r"[?#]", v["href"])[0]
            assert path not in redirected, v      # no exemption: the Meetings view is the in-app deep link now
    assert [l["href"] for l in _cfg()["fallbackLinks"] if l["label"] == "Portal"] == ["/portal-directory"]
    for m in re.finditer(r'"route": "([^"]+)"', cfg):
        assert re.split(r"[?#]", m.group(1))[0] not in redirected, m.group(1)
    nav = (FRONTEND / "_nav.js").read_text()
    assert "href: '/app?mode=home&route=/portal-directory'" in nav and "href: '/portal'" not in nav
    for f in ("sitemap.xml", "sitemap-v2.xml"):
        s = (FRONTEND / f).read_text()
        for src in redirected:
            assert f"https://signomy.xyz{src}<" not in s, (f, src)
    for f in ("llms.txt", "llms-full.txt", "webmcp.js"):
        s = (FRONTEND / f).read_text()
        for src in ("/portal", "/earnings-journey", "/meetings", "/shell"):
            assert not re.search(re.escape(src) + r"(?![\w-])", s) or src == "/meetings", (f, src)
    skill = (FRONTEND / "skill.md").read_text()
    table = skill.split("## Complete Sitemap", 1)[1].split("\n## ", 1)[0]
    rows = re.findall(r"^\| `([^`]+)` \|", table, re.M)
    assert not [r for r in rows if re.split(r"[?#]", r)[0] in redirected], "skill.md route table lists a redirected URL"
    assert "/app?mode=home&route=/portal-directory" in rows and "/app?mode=civitas&view=meetings" in rows
    assert "/earnings-matrix" in rows


def test_visible_page_links_use_the_final_urls():
    stale = []
    for p in FRONTEND.rglob("*.html"):
        s = p.read_text(errors="ignore")
        for old in ('href="/portal"', 'href="/earnings-journey"', 'href="/agent-earnings-journey"'):
            if old in s:
                stale.append((str(p.relative_to(FRONTEND)), old))
    assert not stale, stale[:5]


# ── review fixes (2026-10-20): the link sweep also covers JS click targets, JSON-LD, the classic sub-bar ──
def test_no_js_click_target_or_footer_link_uses_a_redirected_url():
    """The first sweep rewrote href="..." tokens only; world/kingdoms click targets are quoted JS strings."""
    redirected = ("/portal", "/earnings-journey", "/agent-earnings-journey", "/tools", "/meetings", "/shell")
    pat = re.compile(r"""['"`](%s)(['"`?#])""" % "|".join(re.escape(r) for r in redirected))
    allowed = {  # (file, why): the retired-URL table itself, native-owned routes that never reach the network, the unserved P3 file
        "app.js", "app-comms.js", "shell.html", "pages.json"}
    stale = []
    for p in FRONTEND.rglob("*"):
        if p.suffix not in (".html", ".js") or p.name in allowed:
            continue
        for n, line in enumerate(p.read_text(errors="ignore").splitlines(), 1):
            if pat.search(line):
                stale.append((str(p.relative_to(FRONTEND)), n, line.strip()[:90]))
    assert not stale, stale[:8]
    kingdoms = (FRONTEND / "kingdoms.html").read_text()
    assert "url:'/portal-directory'" in kingdoms and "url:'/earnings-matrix#journey'" in kingdoms
    assert "link:'/earnings-matrix#journey'" in (FRONTEND / "world.html").read_text()


def test_footer_tools_link_lands_on_a_real_page():
    js = (FRONTEND / "_footer.js").read_text()
    assert "{ label: 'Tools',                 href: '/tools/earnings-calculator' }" in js
    assert route_resolves("/tools/earnings-calculator")


def test_classic_sub_bar_meetings_link_is_the_in_app_view():
    for src in (_cfg(), json.loads((FRONTEND / "pages.json").read_text())):
        civ = {m["id"]: m for m in src["menu"]["modes"]}["civitas"]
        meet = [v for v in civ["views"] if v["label"] == "Meetings"][0]
        assert meet["href"] == "/app?mode=civitas&view=meetings"
        assert "/meetings" in civ["paths"]                          # an old deep link still resolves to the Civitas mode
    # the app turns that registry link into the native canvas (never a hosted frame, never a tab duplicate)
    assert "var APPLINK = /^\\/app\\?mode=([a-z]+)&view=([a-z-]+)$/;" in APP_JS
    assert "if (al) { o.mode = al.mode; o.params = al.params; o.route = null; }" in APP_JS
    assert "if (appLink(v.href)) return;" in APP_JS
    assert APP_JS.index("var al = o.route ? appLink(o.route)") < APP_JS.index("var route = o.route ? allowedRoute(o.route) : null;")
    # the app still refuses to host /app itself
    assert "p === '/app' || p === '/shell'" in APP_JS


def _json_ld(path):
    s = Path(path).read_text()
    return [json.loads(m) for m in re.findall(r'<script type="application/ld\+json">(.*?)</script>', s, re.S)]


def test_structured_data_never_points_at_a_redirected_url():
    redirected = set(SLICE9_REDIRECTS)
    def urls(o):
        if isinstance(o, dict):
            for v in o.values():
                yield from urls(v)
        elif isinstance(o, list):
            for v in o:
                yield from urls(v)
        elif isinstance(o, str) and o.startswith("https://signomy.xyz"):
            yield o
    bad = []
    for p in FRONTEND.rglob("*.html"):
        for block in _json_ld(p):
            for u in urls(block):
                if urlsplit(u).path.rstrip("/") in redirected:
                    bad.append((str(p.relative_to(FRONTEND)), u))
    assert not bad, bad
    home = [d for b in _json_ld(FRONTEND / "index.html") for d in (b.get("@graph") or [b])]
    target = [d["potentialAction"]["target"] for d in home if isinstance(d, dict) and d.get("potentialAction")][0]
    assert target.startswith("https://signomy.xyz/portal-directory?q=")


@pytest.mark.parametrize("page,name", [("governance-checker", "Six Fold Flame Checker"),
                                       ("earnings-calculator", "Agent Earnings and Trust Tier Fee Calculator")])
def test_tool_breadcrumbs_are_home_then_the_page(page, name):
    crumbs = [d for d in _json_ld(FRONTEND / "tools" / f"{page}.html") if d["@type"] == "BreadcrumbList"][0]["itemListElement"]
    assert [(c["position"], c["name"]) for c in crumbs] == [(1, "Home"), (2, name)]
    assert crumbs[1]["item"] == f"https://signomy.xyz/tools/{page}"


# ── merged calculator: the address always matches what a reload shows ────────
def test_calculator_reload_honours_an_explicit_hash_over_the_path():
    page = (FRONTEND / "tools" / "earnings-calculator.html").read_text()
    start = page.split("var onFeeUrl = ")[1].split(";")[0]
    # hash present -> the hash decides; no hash -> the path decides
    assert "location.hash === '#fees' || location.hash === '#earnings'" in start
    assert "? location.hash === '#fees'" in start and start.index("? location.hash") < start.index("location.pathname")
    assert "setMode(onFeeUrl ? 'fees' : 'earnings', false)" in page


@pytest.mark.parametrize("path,hash_,want", [
    ("/tools/trust-tier-calculator", "", "fees"), ("/tools/trust-tier-calculator", "#fees", "fees"),
    ("/tools/trust-tier-calculator", "#earnings", "earnings"),          # the reload bug: path used to win
    ("/tools/earnings-calculator", "", "earnings"), ("/tools/earnings-calculator", "#fees", "fees"),
    ("/tools/earnings-calculator", "#earnings", "earnings"),
])
def test_calculator_start_view_logic_runs_as_written(path, hash_, want):
    """Run the page's own start-view expression, not a copy of it."""
    import shutil, subprocess
    node = shutil.which("node")
    if not node:
        pytest.skip("node not available")
    page = (FRONTEND / "tools" / "earnings-calculator.html").read_text()
    expr = "var onFeeUrl = " + page.split("var onFeeUrl = ")[1].split(";")[0] + ";"
    js = "var location=%s;%s console.log(onFeeUrl?'fees':'earnings');" % (json.dumps({"pathname": path, "hash": hash_}), expr)
    out = subprocess.run([node, "-e", js], capture_output=True, text=True, check=True).stdout.strip()
    assert out == want


# ── app deep link to a page section keeps the section ────────────────────────
def test_app_keeps_the_fragment_of_a_registered_section_view():
    assert "function isViewHref(r)" in APP_JS
    assert "var frag = /^#[A-Za-z0-9_-]+$/.test(u.hash) && (path === '/' || isViewHref(path + u.search + u.hash)) ? u.hash : '';" in APP_JS
    assert "var here = path + u.search + frag;" in APP_JS
    # a fragment view owns its tab: the plain Matrix tab is not lit as well
    assert "!isViewHref(S.route)" in APP_JS
    # the tab strip follows a route change inside the same mode
    assert "if (m) renderHostedChrome(m);" in APP_JS


def test_matrix_page_tells_the_shell_which_tab_is_open():
    page = (FRONTEND / "agent-earnings-matrix.html").read_text()
    fn = page.split("function showTab")[1].split("\n}\n")[0]
    assert "window.parent.postMessage({signomy:'hosted-hash'},location.origin)" in fn
    assert "e.origin !== location.origin || e.source !== frame.contentWindow" in APP_JS      # only our own frame
    assert "e.data.signomy !== 'hosted-hash'" in APP_JS
    # the registry views the Earnings tab strip is built from
    econ = {m["id"]: m for m in _cfg()["menu"]["modes"]}["economy"]
    assert {"label": "Earnings Matrix", "href": "/earnings-matrix"} in econ["views"]
    assert {"label": "Earnings Journey", "href": "/earnings-matrix#journey"} in econ["views"]
