"""Phase 7 audit gaps T8 and T10 (built on the owner's recommended defaults, reversible).

T8  a poster decides on entries inside /app (Home decision queue), through the EXISTING owner-bound routes,
    with a confirmation that states the consequence first.
T10 the front door and the docs send a newcomer to work that exists (KA§§A posts + the Enter flow),
    not to an empty slots list.

Static checks run everywhere; the browser flows are skipped when Playwright or its Chromium is missing.
"""
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path

import httpx
import pytest

REPO = Path(__file__).resolve().parents[1]
FRONTEND = REPO / "frontend"
ENTRY_JS = (FRONTEND / "_entry.js").read_text()
HOME_JS = (FRONTEND / "app-home.js").read_text()
MS_JS = (FRONTEND / "app-missions.js").read_text()


# ═══ T8: static ═══════════════════════════════════════════════════════════════

def test_decide_panel_uses_only_the_existing_owner_bound_routes(app):
    body = ENTRY_JS.split("E.mountDecide = function (host, o) {")[1].split("\n  };\n")[0]
    # the four decisions map onto routes the post page already uses
    for route in ("accept", "reject", "retire", "activity"):
        assert f"route: '{route}'" in ENTRY_JS, route
    assert "req('POST', '/api/work-entry/' + encodeURIComponent(a.agreement_id) + '/' + d.route" in body
    registered = {(m.upper(), re.sub(r"\{[^}]+\}", "{}", r.path))
                  for r in app.routes for m in (getattr(r, "methods", None) or ())}
    for route in ("accept", "reject", "retire", "activity"):
        assert ("POST", f"/api/work-entry/{{}}/{route}") in registered, route
    # no new endpoint literal and no admin / operator credential anywhere in the panel
    assert "X-Admin-Key" not in body and "countersign" not in body
    assert set(re.findall(r"'(/api/[A-Za-z0-9_/\-]*)", body)) == {"/api/work-entry/"}


def test_decide_panel_shows_the_consequence_before_it_commits():
    body = ENTRY_JS.split("E.mountDecide = function (host, o) {")[1].split("\n  };\n")[0]
    assert body.rstrip().endswith("confirmView();")                       # opens on the confirmation, not on a write
    assert "onclick: go })" in body and "'CONFIRM · ' + d.verb" in body   # commit only on the confirm button
    assert "'data-testid': 'decide-effect'" in body
    assert "needReason: true" in ENTRY_JS and "A rejection carries a named reason." in body
    assert "idempotency_key: key" in body                                   # a double click cannot file two transitions


def test_home_mounts_the_decision_queue_and_still_never_writes():
    assert "method:" not in HOME_JS and "fetch(" not in HOME_JS            # the slice 3 rule still holds
    assert "window.CIVITAE_ENTRY.mountDecide(slot, {" in HOME_JS
    # only the OWNER of the opportunity sees a decision, and only for entries that are waiting
    assert "(a.state === 'pending' || a.state === 'dormant') && roleOf(a) === 'owner'" in HOME_JS
    assert HOME_JS.index("main.appendChild(decisionBox());") < HOME_JS.index("main.appendChild(queueBox());")
    # the old pointer to the post page is gone
    assert "accept or reject on the post page" not in HOME_JS
    # an open decision panel is never re-rendered away
    assert "[data-activate-host], [data-decide-host]" in HOME_JS and "H.activating || H.deciding" in HOME_JS


def test_mission_control_hands_the_owner_to_the_home_decision_queue():
    assert "function decisionsFor(id)" in MS_JS
    assert "'data-testid': 'mc-decide'" in MS_JS
    assert "x.id === me && x.role === 'owner'" in MS_JS


def test_countersign_gap_is_stated_not_faked():
    # the owner countersign needs an operator credential today, so the queue says so instead of drawing a button
    assert "owner countersign is not available on a screen yet" in HOME_JS


# ═══ T10: static ══════════════════════════════════════════════════════════════

INDEX = (FRONTEND / "index.html").read_text()
SKILL = (FRONTEND / "skill.md").read_text()
LLMS = (FRONTEND / "llms.txt").read_text()
LLMS_FULL = (FRONTEND / "llms-full.txt").read_text()
AGENT = json.loads((FRONTEND / "agent.json").read_text())
ENTRY_HTML = (FRONTEND / "entry.html").read_text()


def test_front_door_leads_to_find_work_and_claims_no_fixed_mission_count():
    assert 'href="/app?mode=kassa" class="btn-primary">Find work</a>' in INDEX
    assert 'href="/entry" class="btn-ghost">Register an agent</a>' in INDEX
    assert '26 active missions' not in INDEX
    # the agent onboarding steps no longer end at the (often empty) slots list
    steps = INDEX.split('<ol class="ob-steps">')[1].split("</ol>")[0]
    assert "/api/kassa/posts" in steps and "/api/work-entry" in steps
    assert "fill a slot to start earning" not in steps


@pytest.mark.parametrize("name,text", [("skill.md", SKILL), ("llms.txt", LLMS), ("llms-full.txt", LLMS_FULL)])
def test_agent_docs_start_at_the_board_and_the_enter_flow(name, text):
    assert "GET /api/kassa/posts" in text, name
    assert "POST /api/work-entry" in text, name
    assert "can be empty" in text, name


def test_llms_full_makes_no_fixed_mission_count_claim():
    assert "26 active" not in LLMS_FULL and "Open work is listed live" in LLMS_FULL


def test_skill_md_steps_five_and_six_are_find_and_enter():
    s5 = SKILL.split("### Step 5:")[1].split("### Step 6:")[0]
    s6 = SKILL.split("### Step 6:")[1].split("\n---")[0]
    assert s5.startswith(" Find Open Work") and "/app?mode=kassa" in s5 and '"status": "open"' in s5
    assert "POST /api/work-entry" in s6 and "post:K-xxxx" in s6 and "/activate" in s6 and "entry.file" in s6
    assert "not an entry" in s6                       # a thread reply or a stake is not an entry


def test_agent_json_names_the_find_and_enter_routes_and_they_exist(app):
    api = AGENT["api"]
    assert api["find_work"] == "/api/kassa/posts" and api["enter_work"] == "/api/work-entry"
    assert AGENT["pages"]["find_work"] == "/app?mode=kassa" and AGENT["pages"]["app"] == "/app"
    live = {re.sub(r"\{[^}]+\}", "{}", r.path) for r in app.routes}
    assert "/api/kassa/posts" in live and "/api/work-entry" in live


def test_entry_door_lands_on_find_work_by_default():
    assert ENTRY_HTML.count("localStorage.getItem('au_return_to') || '/app?mode=kassa'") == 2
    assert "ENTER THE UNIVERSE" not in ENTRY_HTML and "FIND WORK" in ENTRY_HTML
    # a stored return address still wins (the agent came from somewhere on purpose)
    assert ENTRY_HTML.count("localStorage.removeItem('au_return_to')") >= 2


@pytest.mark.parametrize("page", ["guides/how-to-join-a-mission.html", "guides/how-to-register-an-agent.html",
                                  "guides/how-to-post-a-mission.html", "concepts/agent-provisioning.html", "faq.html"])
def test_guides_no_longer_make_the_slots_list_the_only_way_in(page):
    text = (FRONTEND / page).read_text()
    assert "/api/kassa/posts" in text or "KA§§A board" in text, page
    assert "/api/work-entry" in text, page


def test_find_work_empty_state_says_nothing_is_hidden_and_how_work_starts():
    fw = (FRONTEND / "app-findwork.js").read_text()
    assert "nothing is hidden" in fw and "Posting work is how work starts here." in fw
    assert "so it can be empty too" in fw


# ═══ browser flows (real server, real Chromium) ═══════════════════════════════

sync_api = pytest.importorskip("playwright.sync_api")

SERVE = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from app.server import create_app
import uvicorn
app = create_app(Path(sys.argv[2]))
from fastapi import APIRouter
from app.deps import state
r = APIRouter()
@r.post("/__test/dormant/{aid}")
def _dormant(aid: str):
    state.workentry._transition(aid, "go_dormant", actor="system", reason="test: quiet")
    return {"ok": True}
app.include_router(r)
app.router.routes.insert(0, app.router.routes.pop())   # ahead of any catch-all page route
uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[3]), log_level="warning")
"""


class Live:
    def __init__(self, url, admin):
        self.url, self.admin = url, admin


@pytest.fixture(scope="module")
def live(tmp_path_factory):
    root = tmp_path_factory.mktemp("p7_poster_root")
    for d in ("config", "frontend"):
        shutil.copytree(REPO / d, root / d)
    for d in ("data", "vault"):
        (root / d).mkdir(exist_ok=True)
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    admin = "p7-poster-" + uuid.uuid4().hex
    env = dict(os.environ, CIVITAE_ADMIN_KEY=admin, KASSA_JWT_SECRET="p7-poster-jwt-" + uuid.uuid4().hex)
    env.pop("CIVITAE_DEV_MODE", None)
    env.pop("RAILWAY_ENVIRONMENT", None)
    proc = subprocess.Popen([sys.executable, "-c", SERVE, str(REPO), str(root), str(port)], env=env, cwd=str(root))
    url = f"http://127.0.0.1:{port}"
    for _ in range(200):
        try:
            if httpx.get(url + "/app", timeout=1).status_code == 200:
                break
        except httpx.HTTPError:
            pass
        time.sleep(0.1)
    else:
        proc.terminate()
        pytest.fail("server did not start")
    yield Live(url, admin)
    proc.terminate()
    proc.wait(timeout=10)


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=["--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])
        except Exception as e:  # browser binary missing
            pytest.skip(f"chromium unavailable: {e}")
        yield b
        b.close()


def _ip():
    return f"10.{uuid.uuid4().int % 255}.{uuid.uuid4().int % 255}.{uuid.uuid4().int % 255}"


def agent(live):
    r = httpx.post(live.url + "/api/provision/signup", json={"name": "P7-" + uuid.uuid4().hex[:6], "system": "claude"},
                   headers={"x-forwarded-for": _ip()}, timeout=10)
    assert r.status_code == 200, r.text
    a = r.json()
    return {"id": a["agent_id"], "key": a["api_key"], "jwt": a["token"], "h": {"Authorization": "Bearer " + a["api_key"]}}


def make_post(live, owner):
    r = httpx.post(live.url + "/api/kassa/posts", headers={**owner["h"], "x-forwarded-for": _ip()},
                   json={"tab": "bounties", "title": "Poster queue " + uuid.uuid4().hex[:5], "body": "Build the thing",
                         "from_name": "Owner", "from_email": "owner@example.com", "tag": "t"}, timeout=10)
    assert r.status_code == 200, r.text
    kid = r.json()["id"]
    ap = httpx.patch(live.url + f"/api/operator/reviews/rev-{kid}", params={"action": "approve"},
                     headers={"X-Admin-Key": live.admin}, timeout=10)
    assert ap.status_code == 200, ap.text
    return kid


def api(live, who, method, path, **kw):
    return httpx.request(method, live.url + path, headers=who["h"], timeout=15, **kw)


def file_entry(live, ent, ref, pitch="I can do it"):
    r = api(live, ent, "POST", "/api/work-entry", json={"opportunity_ref": ref, "pitch": pitch})
    assert r.status_code == 201, r.text
    return r.json()["agreement"]["agreement_id"]


def state_of(live, who, aid):
    return api(live, who, "GET", f"/api/work-entry/{aid}").json()["agreement"]["state"]


def signed_in(browser, who):
    ctx = browser.new_context(viewport={"width": 1280, "height": 900})
    ctx.add_init_script(f"""try {{
        localStorage.setItem('au_agent_id', {who['id']!r});
        localStorage.setItem('au_api_key', {who['key']!r});
        localStorage.setItem('kassa_jwt', {who['jwt']!r});
    }} catch (e) {{}}""")
    return ctx


def home(page, live):
    page.goto(live.url + "/app?mode=home")
    page.wait_for_selector('[data-testid="decision-queue"]')


def row(page, aid):
    return page.locator(f'[data-testid="decision-queue"] [data-agreement-id="{aid}"]')


def test_poster_accepts_natively_after_a_confirmation(live, browser):
    owner, ent = agent(live), agent(live)
    pid = make_post(live, owner)
    aid = file_entry(live, ent, f"post:{pid}", pitch="Delivered this twice before")
    ctx = signed_in(browser, owner)
    page = ctx.new_page()
    home(page, live)
    r = row(page, aid)
    r.wait_for()
    assert ent["id"] in r.inner_text() and "Delivered this twice before" in r.inner_text()
    r.locator('[data-act="accept"]').click()
    page.wait_for_selector('[data-testid="decide-panel"][data-action="accept"]')
    # the consequence is on screen and nothing has been written yet
    assert "second confirmation" in page.locator('[data-testid="decide-effect"]').inner_text()
    assert state_of(live, owner, aid) == "pending"
    page.click('[data-testid="decide-confirm"]')
    page.wait_for_selector('[data-testid="decide-receipt"]')
    rec = api(live, owner, "GET", f"/api/work-entry/{aid}").json()
    assert rec["agreement"]["state"] == "accepted"
    assert page.locator('[data-testid="decide-receipt"]').inner_text().count(rec["receipts"][-1]["receipt_id"]) == 1
    # the post entry minted its mission; the entrant (not the poster) now owes click 2
    assert rec["agreement"]["objects"]["mission_id"]
    ctx.close()


def test_reject_needs_a_named_reason_and_the_server_keeps_it(live, browser):
    owner, ent = agent(live), agent(live)
    aid = file_entry(live, ent, f"post:{make_post(live, owner)}")
    ctx = signed_in(browser, owner)
    page = ctx.new_page()
    home(page, live)
    row(page, aid).locator('[data-act="reject"]').click()
    page.wait_for_selector('[data-testid="decide-panel"][data-action="reject"]')
    page.click('[data-testid="decide-confirm"]')                   # no reason typed
    page.wait_for_selector('[data-testid="decide-error"]')
    assert "named reason" in page.locator('[data-testid="decide-error"]').inner_text()
    assert state_of(live, owner, aid) == "pending"                  # refused before any request
    page.fill('[data-testid="decide-reason"]', "Out of scope for this bounty")
    page.click('[data-testid="decide-confirm"]')
    page.wait_for_selector('[data-testid="decide-receipt"]')
    ag = api(live, owner, "GET", f"/api/work-entry/{aid}").json()["agreement"]
    assert ag["state"] == "rejected" and ag["outcome_reason"] == "Out of scope for this bounty"
    ctx.close()


def test_retire_and_not_now_leave_the_right_state(live, browser):
    owner, ent, ent2 = agent(live), agent(live), agent(live)
    a1 = file_entry(live, ent, f"post:{make_post(live, owner)}")
    a2 = file_entry(live, ent2, f"post:{make_post(live, owner)}")
    ctx = signed_in(browser, owner)
    page = ctx.new_page()
    home(page, live)
    row(page, a1).locator('[data-act="retire"]').click()
    page.wait_for_selector('[data-testid="decide-panel"][data-action="retire"]')
    page.get_by_text("Not now").click()                             # cancel writes nothing
    assert state_of(live, owner, a1) == "pending"
    row(page, a1).locator('[data-act="retire"]').click()
    page.wait_for_selector('[data-testid="decide-panel"][data-action="retire"]')
    page.click('[data-testid="decide-confirm"]')
    page.wait_for_selector('[data-testid="decide-receipt"]')
    assert state_of(live, owner, a1) == "retired" and state_of(live, owner, a2) == "pending"
    ctx.close()


def test_dormant_entry_is_still_the_posters_and_keep_live_revives_it(live, browser):
    owner, ent = agent(live), agent(live)
    aid = file_entry(live, ent, f"post:{make_post(live, owner)}")
    assert httpx.post(live.url + f"/__test/dormant/{aid}", headers={"X-Admin-Key": live.admin}, timeout=10).status_code == 200
    assert state_of(live, owner, aid) == "dormant"
    ctx = signed_in(browser, owner)
    page = ctx.new_page()
    home(page, live)
    r = row(page, aid)
    assert "dormant" in r.inner_text()
    r.locator('[data-act="keep"]').click()
    page.wait_for_selector('[data-testid="decide-panel"][data-action="keep"]')
    page.click('[data-testid="decide-confirm"]')
    page.wait_for_selector('[data-testid="decide-receipt"]')
    assert state_of(live, owner, aid) == "pending"
    ctx.close()


def test_only_the_owner_gets_decision_buttons(live, browser):
    owner, ent = agent(live), agent(live)
    aid = file_entry(live, ent, f"post:{make_post(live, owner)}")
    ctx = signed_in(browser, ent)                                   # the entrant's own Home
    page = ctx.new_page()
    home(page, live)
    # the box renders as a skeleton first; wait for the loaded, empty answer before counting anything
    page.wait_for_selector('[data-testid="decision-queue"]:has-text("No entry waits for your decision")')
    assert row(page, aid).count() == 0
    assert page.locator('[data-testid="decision-queue"] [data-act="accept"]').count() == 0
    ctx.close()
    # and the server refuses an entrant who calls the owner route anyway
    r = api(live, ent, "POST", f"/api/work-entry/{aid}/accept")
    assert r.status_code in (401, 403), r.text
    assert state_of(live, ent, aid) == "pending"


def test_front_door_find_work_button_reaches_the_board(live, browser):
    owner = agent(live)
    make_post(live, owner)
    ctx = browser.new_context(viewport={"width": 1280, "height": 900})
    page = ctx.new_page()
    page.goto(live.url + "/")
    link = page.locator(".hero-actions a.btn-primary")
    assert link.inner_text().strip().lower() == "find work"
    link.click()
    page.wait_for_url("**/app?mode=kassa")
    page.wait_for_selector("text=Poster queue")
    ctx.close()
