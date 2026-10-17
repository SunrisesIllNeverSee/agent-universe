"""Phase 7: the Find Work canvas reads its match score from the Switchboard payload and nowhere else.

Backend contract (real stores, the p6 Switchboard world): the ids the canvas gets from the public KA§§A
board are the keys of GET /api/switchboard/fit; a signed-out call and a paused Switchboard carry no fit.
Frontend (source assertions, same style as test_p7_shell_app.py): fit is read only from that payload,
only for a signed-in agent, never written or stored, and every no-data state is an honest dash.
"""
import re
import uuid
from pathlib import Path

import pytest

from tests.p6_switchboard_world import SwWorld

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"
FW = (FRONTEND / "app-findwork.js").read_text()
HTML = (FRONTEND / "app.html").read_text()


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


# ── backend contract the canvas relies on ────────────────────────────────────

def test_board_ids_are_the_fit_keys_and_fit_is_an_integer_with_eligibility(w, client):
    for n in ("alice", "bob"):
        w.agent(n)
        w.caps(n, ("research", "evaluation"), role="analyst", system="claude")
    mine, theirs = w.post("alice"), w.post("bob")
    board = _get(client, w, "/api/kassa/posts?sort=recent").json()
    ids = [p["id"] for p in board]
    assert mine in ids and theirs in ids
    r = _get(client, w, "/api/switchboard/fit?post_ids=" + ",".join(ids), w.h("alice"))
    assert r.status_code == 200 and r.headers["cache-control"].startswith("no-store")
    body = r.json()
    assert body["enabled"] is True and set(body["fits"]) == set(ids)
    f = body["fits"][theirs]
    assert isinstance(f["fit"], int) and 0 <= f["fit"] <= 100 and f["eligibility"]["eligible"] is True
    assert f["fit_reasons"] and all({"factor", "contribution", "detail"} <= set(x) for x in f["fit_reasons"])
    # own post: a fit may exist but eligibility is false (the canvas shows both, never fit alone)
    assert body["fits"][mine]["eligibility"]["eligible"] is False
    assert any(c["id"] == "E4" and c["ok"] is False for c in body["fits"][mine]["eligibility"]["checks"])
    assert isinstance(body["summary"]["strong_fit_threshold"], int)
    assert isinstance(body["fit_version"], str)


def test_signed_out_gets_no_fit_so_the_canvas_never_calls_it_anonymously(w, client):
    pid = w.post()
    r = _get(client, w, f"/api/switchboard/fit?post_ids={pid}")
    assert r.status_code == 401 and "fits" not in r.json()


def test_paused_switchboard_has_no_fit_body_the_canvas_can_misread(w, client, monkeypatch):
    from app.derived import switchboard as sb
    w.agent("alice")
    pid = w.post()
    cfg, h = sb.load()
    monkeypatch.setattr(sb, "load", lambda: ({**cfg, "enabled": False}, h))
    r = _get(client, w, f"/api/switchboard/fit?post_ids={pid}", w.h("alice"))
    assert r.status_code == 200 and r.json()["enabled"] is False
    assert "fits" not in r.json() and "fit" not in r.json()


# ── canvas source ────────────────────────────────────────────────────────────

def test_canvas_reads_fit_only_from_the_switchboard_batch_endpoint():
    lits = set(re.findall(r"'(/api/switchboard[A-Za-z0-9_/\-?=]*)", FW))
    assert lits == {"/api/switchboard/fit?post_ids="}
    assert "fits[id]" in FW and "typeof f.fit !== 'number'" in FW
    # never an invented, derived or random number
    assert "Math.random" not in FW
    assert "match_score" not in FW and "score:" not in FW


def test_fit_is_agent_only_never_anonymous_never_stored():
    body = FW.split("function loadFits() {")[1].split("\n  }\n")[0]
    assert "if (!A.principal) { sw.state = 'signin'" in body
    assert "A.principal.kind !== 'agent'" in body and "'agent_required'" in body
    # the fit call carries the caller's credential (no anon option) and is a plain GET
    call = [l for l in FW.splitlines() if "'/api/switchboard/fit?post_ids='" in l]
    assert len(call) == 1 and "anon" not in call[0] and "fetch(" not in call[0]
    assert "localStorage" not in FW and "sessionStorage" not in FW
    assert re.findall(r"method: '(POST|PUT|PATCH|DELETE)'", FW) == ["POST"]      # still only Post work


def test_every_no_data_state_is_an_honest_dash_with_a_reason():
    for state in ("signin", "agent_required", "loading", "paused", "unavailable"):
        assert f"case '{state}':" in FW
    assert FW.count("text: '—'") >= 1 and "title: swWhy().t" in FW
    assert "if (r && r.enabled === false) { paused = true; sw.fits = {}" in FW
    # a closed post comes back with fit null: not a number, so it renders as a dash
    assert "f.fit < 0 || f.fit > 100" in FW


def test_fit_never_stands_in_for_eligibility():
    assert "fit.eligible ? '' : ' inelig'" in FW and "'Not eligible'" in FW
    assert "it never grants eligibility" in FW
    assert ".match.inelig" in HTML
    # Matched ordering puts eligible work before higher-fit ineligible work
    order = FW.split("if (F.sort === 'matched' && swLive())")[1].split("return list;")[0]
    assert order.index("if (ea !== eb) return eb - ea;") < order.index("if (va !== vb) return vb - va;")


def test_matched_sort_is_enabled_only_by_real_scores():
    assert "if (!swLive()) return;" in FW
    assert "els.matched.disabled = !can;" in FW
    assert "function swLive() { return F.sw.state === 'live' && Object.keys(F.sw.fits).some(function (k) { return fitOf(k) !== null; }); }" in FW
    assert "if (F.sort === 'matched' && !swLive()) F.sort = F.srv;" in FW


def test_no_design_sample_fit_values_leak_into_the_canvas():
    for sample in ("94% fit", "94%", "92 fit", "87 fit"):
        assert sample not in FW
