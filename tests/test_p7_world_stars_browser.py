"""Phase 7 World upgrade, in a real browser: Seeds as stars and per-tile growth over the real 6A routes.

Isolated root, own server process, local Seeds written to that root's own seeds file (never the repo's). Skipped when
Playwright (python) or its Chromium is not installed.
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

sync_api = pytest.importorskip("playwright.sync_api")

REPO = Path(__file__).resolve().parents[1]
SERVE = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import app.seeds as seeds_mod
seeds_mod.SEEDS_FILE = str(Path(sys.argv[2]) / "data" / "seeds.jsonl")
from app.server import create_app
import uvicorn
uvicorn.run(create_app(Path(sys.argv[2])), host="127.0.0.1", port=int(sys.argv[3]), log_level="warning")
"""
NOW = datetime.now(UTC)


def _seed(doi, ty, who, days, parent=None):
    return {"_v": 1, "doi": doi, "content_hash": "h-" + doi, "seed_type": "planted", "source_type": ty,
            "source_id": doi, "creator_id": who, "creator_type": "AAI", "parent_doi": parent,
            "created_at": (NOW - timedelta(days=days)).isoformat(), "metadata": {"label": "LOCAL SEED"}}


def _start(tmp_path_factory, linked):
    root = tmp_path_factory.mktemp("p7_world_stars_root")
    for d in ("config", "frontend"):
        shutil.copytree(REPO / d, root / d)
    for d in ("data", "vault"):
        (root / d).mkdir(exist_ok=True)
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    env = dict(os.environ, CIVITAE_ADMIN_KEY="p7ws-" + uuid.uuid4().hex, KASSA_JWT_SECRET="p7ws-jwt-" + uuid.uuid4().hex)
    env.pop("CIVITAE_DEV_MODE", None)
    env.pop("RAILWAY_ENVIRONMENT", None)
    proc = subprocess.Popen([sys.executable, "-c", SERVE, str(REPO), str(root), str(port)], env=env, cwd=str(root))
    url = f"http://127.0.0.1:{port}"
    for _ in range(200):
        try:
            if httpx.get(url + "/api/world/map", timeout=1).status_code == 200:
                break
        except httpx.HTTPError:
            pass
        time.sleep(0.1)
    else:
        proc.terminate()
        pytest.fail("server did not start")
    a = httpx.post(url + "/api/provision/signup", json={"name": "ws-" + uuid.uuid4().hex[:6], "system": "claude"},
                   headers={"x-forwarded-for": "10.31.0.1"}, timeout=10).json()["agent_id"]
    rows = [_seed("au:ws-m1", "mission", a, 10), _seed("au:ws-m2", "mission_updated", a, 0.2, "au:ws-m1" if linked else None),
            _seed("au:ws-m3", "mission_ended", a, 0.1, "au:ws-m2" if linked else None),
            _seed("au:ws-k1", "kassa_post", a, 3), _seed("au:ws-k2", "kassa_upvote", a, 40, "au:ws-k1" if linked else None),
            _seed("au:ws-f1", "forum_thread", a, 5), _seed("au:ws-d1", "document", a, 20)]
    with open(root / "data" / "seeds.jsonl", "a") as f:
        for r in rows:
            f.write(json.dumps(r, separators=(",", ":")) + "\n")
    # the server itself plants a few document Seeds at start-up, so the expected count is what the API says
    drawn = httpx.get(url + "/api/world/map?layers=seeds&sky=1", timeout=10).json()["sky"]["drawn"]
    assert drawn >= len(rows) + 1
    return url, proc, drawn


@pytest.fixture(scope="module")
def rich(tmp_path_factory):
    url, proc, n = _start(tmp_path_factory, True)
    yield url, n
    proc.terminate()
    proc.wait(timeout=10)


@pytest.fixture(scope="module")
def sparse(tmp_path_factory):
    url, proc, n = _start(tmp_path_factory, False)
    yield url, n
    proc.terminate()
    proc.wait(timeout=10)


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=["--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])
        except Exception as e:
            pytest.skip(f"chromium unavailable: {e}")
        yield b
        b.close()


def _open(browser, url, *, w=1440, h=900, rm=False, extra=""):
    ctx = browser.new_context(viewport={"width": w, "height": h}, reduced_motion="reduce" if rm else "no-preference")
    page = ctx.new_page()
    bad, writes = [], []
    page.on("console", lambda m: bad.append(m.text) if m.type in ("error", "warning") else None)
    page.on("pageerror", lambda e: bad.append(str(e)))
    page.on("request", lambda r: writes.append((r.method, r.url)) if r.method not in ("GET", "HEAD", "OPTIONS") else None)
    page.goto(url + "/app?mode=world" + extra)
    page.wait_for_selector(".wd-star", timeout=15000)
    page.wait_for_timeout(500)
    return ctx, page, bad, writes


def test_stars_draw_from_real_seeds_lines_only_where_parents_are_recorded_and_toggle_off(rich, browser):
    url, n = rich
    ctx, page, bad, writes = _open(browser, url)
    assert page.evaluate("document.querySelectorAll('.wd-star').length") == n
    assert page.evaluate("document.querySelectorAll('.wd-star-r').length") == 1            # the one Root Seed
    assert page.evaluate("document.querySelectorAll('.wd-star-s').length") == n - 1
    assert page.evaluate("!!document.querySelector('.wd-sky-lines')")
    assert f"{n} Seeds · 3 linked" in page.inner_text("[data-testid=sky-card]")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    # the sub-switch of the Seeds layer turns the whole layer off and on again
    page.click("[data-testid=sky-switch]")
    assert page.evaluate("document.querySelectorAll('.wd-star').length") == 0
    assert not page.evaluate("!!document.querySelector('.wd-sky-lines')")
    page.click("[data-testid=sky-switch]")
    page.wait_for_selector(".wd-star")
    assert page.evaluate("document.querySelectorAll('.wd-star').length") == n
    # the Seeds layer off hides the stars too
    page.click("[data-layer=seeds]")
    page.wait_for_timeout(600)
    assert page.evaluate("document.querySelectorAll('.wd-star').length") == 0
    assert bad == [] and writes == []
    ctx.close()


def test_click_a_linked_star_opens_the_seed_chain_and_selects_its_district(rich, browser):
    url, _ = rich
    ctx, page, bad, writes = _open(browser, url)
    # find the star whose id is au:ws-m2 (parent au:ws-m1, child au:ws-m3) and click it through the DOM hit target
    page.evaluate("document.querySelector('[data-star=\"au:ws-m2\"]').dispatchEvent(new PointerEvent('pointerdown', {bubbles: true, pointerId: 1}))")
    page.evaluate("document.querySelector('[data-star=\"au:ws-m2\"]').dispatchEvent(new PointerEvent('pointerup', {bubbles: true, pointerId: 1}))")
    page.wait_for_selector("[data-testid=seed-chain]")
    chain = page.inner_text("[data-testid=seed-chain]")
    assert "au:ws-m1" in chain and "au:ws-m3" in chain and "This Seed" in chain
    assert "FOUNDRY" in page.inner_text("#inspector").upper()
    assert page.evaluate("!!document.querySelector('[data-testid=seed-sparse]')") is False
    assert bad == [] and writes == []
    ctx.close()


def test_sparse_state_draws_no_line_and_says_so(sparse, browser):
    url, n = sparse
    ctx, page, bad, writes = _open(browser, url)
    assert page.evaluate("document.querySelectorAll('.wd-star').length") == n
    assert not page.evaluate("!!document.querySelector('.wd-sky-lines')")
    assert "floating alone" in page.inner_text("[data-testid=sky-card]")
    page.evaluate("document.querySelector('[data-star=\"au:ws-m2\"]').dispatchEvent(new PointerEvent('pointerdown', {bubbles: true, pointerId: 1}))")
    page.evaluate("document.querySelector('[data-star=\"au:ws-m2\"]').dispatchEvent(new PointerEvent('pointerup', {bubbles: true, pointerId: 1}))")
    page.wait_for_selector("[data-testid=seed-sparse]")
    assert "No parent link is recorded for this Seed" in page.inner_text("[data-testid=seed-sparse]")
    assert bad == [] and writes == []
    ctx.close()


def test_reduced_motion_runs_no_animation_and_marks_recent_stars_with_a_static_ring(rich, browser):
    url, _ = rich
    ctx, page, bad, writes = _open(browser, url, rm=True)
    names = page.evaluate("""() => Array.from(document.querySelectorAll('.wd-star-recent, .wd-star-halo')).map(e => getComputedStyle(e).animationName)""")
    assert names and all(n == "none" for n in names)
    assert page.evaluate("Array.from(document.querySelectorAll('.wd-star-ring')).every(e => getComputedStyle(e).display !== 'none')")
    assert page.evaluate("document.getAnimations().filter(a => a.animationName && a.animationName.startsWith('wdtw')).length") == 0
    ctx.close()


def test_phone_shows_stars_a_stars_chip_and_no_horizontal_scroll(rich, browser):
    url, n = rich
    ctx, page, bad, writes = _open(browser, url, w=390, h=844)
    assert page.evaluate("document.querySelectorAll('.wd-star').length") == n
    assert page.is_visible("[data-testid=sky-chip]")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.click("[data-testid=sky-chip]")
    assert page.evaluate("document.querySelectorAll('.wd-star').length") == 0
    assert bad == [] and writes == []
    ctx.close()


def test_a_tile_with_its_own_seeds_says_so_and_one_without_says_it_uses_the_district_value(rich, browser):
    url, _ = rich
    ctx, page, bad, writes = _open(browser, url, extra="&sel=T-1-4")           # Missions: mission seeds are its own
    page.wait_for_selector("[data-testid=sky-card]")
    txt = page.inner_text("#inspector")
    assert "SEEDS HERE" in txt.upper() and "3 Seeds" in txt and "set its height and light" in txt
    ctx.close()
    ctx, page, bad, writes = _open(browser, url, extra="&sel=T-8-4")           # Dashboard: no per-tile source
    txt = page.inner_text("#inspector")
    assert "No per-tile Seed source for this surface" in txt and "district value" in txt
    assert bad == [] and writes == []
    ctx.close()
