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
