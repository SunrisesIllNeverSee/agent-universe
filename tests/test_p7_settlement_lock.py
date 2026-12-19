"""Mission settle-once and per-mission end lock (found by the P7 candidate falsifier pass)."""
from app.deps import state
from tests.test_p4_entry_api import _agent
from tests.test_p4_slot_binding import _fill, _mk_slot

import pytest

ADMIN = {"X-Admin-Key": "test-admin-key-12345"}


@pytest.fixture(autouse=True)
def _clean_end_locks():
    from app.routes import missions as missions_mod
    missions_mod._END_LOCKS.clear()
    yield
    missions_mod._END_LOCKS.clear()


def test_a_mission_settles_once(client):
    """Ending a paid mission a second time paid every slot again (operator path) and wiped the payout record."""
    poster, entrant = _agent(client), _agent(client)
    slot = _mk_slot(client, poster)
    assert _fill(client, entrant, slot["id"]).status_code == 200
    mid = slot["mission_id"]
    before = state.economy.treasury.balance(entrant["id"])
    first = client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 100})
    assert first.status_code == 200 and first.json()["payouts"]
    paid = state.economy.treasury.balance(entrant["id"])
    assert paid > before
    for who, body in ((ADMIN, {"payout_per_slot": 100}), (ADMIN, {}), (poster["h"], {})):
        again = client.post(f"/api/missions/{mid}/end", headers=who, json=body)
        assert again.status_code == 409 and again.json()["code"] == "already_settled", again.text
    assert state.economy.treasury.balance(entrant["id"]) == paid
    from app.routes.missions import _load_missions
    kept = next(m for m in _load_missions() if m["id"] == mid)
    assert kept["payouts"], "the payout record survives a second end"


def test_a_zero_payout_end_allows_exactly_one_paid_operator_end(client):
    """A money-free end is ended, not settled: one later operator end pays once, then the mission is settled."""
    poster, entrant = _agent(client), _agent(client)
    slot = _mk_slot(client, poster)
    assert _fill(client, entrant, slot["id"]).status_code == 200
    mid = slot["mission_id"]
    before = state.economy.treasury.balance(entrant["id"])
    first = client.post(f"/api/missions/{mid}/end", headers=poster["h"], json={})
    assert first.status_code == 200 and first.json()["settlement"] == "ended_unpaid" and not first.json()["settled"]
    assert state.economy.treasury.balance(entrant["id"]) == before
    # not paying: refused; an agent may not name a payout
    assert client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={}).json()["code"] == "already_ended"
    assert client.post(f"/api/missions/{mid}/end", headers=poster["h"], json={"payout_per_slot": 100}).status_code == 403
    second = client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 100})
    assert second.status_code == 200 and second.json()["settlement"] == "complete" and len(second.json()["payouts"]) == 1
    paid = state.economy.treasury.balance(entrant["id"])
    assert paid > before
    for body in ({"payout_per_slot": 100}, {}):
        third = client.post(f"/api/missions/{mid}/end", headers=ADMIN, json=body)
        assert third.status_code == 409 and third.json()["code"] == "already_settled"
    assert state.economy.treasury.balance(entrant["id"]) == paid


def test_a_paid_re_end_does_not_duplicate_the_end_seed_or_agreements(client, monkeypatch):
    from app.routes import missions as missions_mod
    poster, entrant = _agent(client), _agent(client)
    slot = _mk_slot(client, poster)
    assert _fill(client, entrant, slot["id"]).status_code == 200
    mid = slot["mission_id"]
    seeds, closes = [], []
    real_seed, real_close = missions_mod.create_seed_loud, missions_mod._complete_mission_agreements

    async def spy_seed(*a, **kw):
        if kw.get("source_type") == "mission_ended":
            seeds.append(1)
        return await real_seed(*a, **kw)

    def spy_close(*a, **kw):
        closes.append(1)
        return real_close(*a, **kw)
    monkeypatch.setattr(missions_mod, "create_seed_loud", spy_seed)
    monkeypatch.setattr(missions_mod, "_complete_mission_agreements", spy_close)
    first = client.post(f"/api/missions/{mid}/end", headers=poster["h"], json={}).json()
    second = client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 50}).json()
    assert seeds == [1] and closes == [1]
    assert second["seed_doi"] == first["seed_doi"]


def _needs_reconciliation(client, monkeypatch):
    from app.routes import missions as missions_mod
    from tests.test_p5_escrow import _funded
    poster, entrant, slot, esc = _funded(client, 100)
    assert _fill(client, entrant, slot["id"]).status_code == 200

    async def broken(*a, **kw):
        raise RuntimeError("release hiccup")
    monkeypatch.setattr(missions_mod, "release_to", broken)
    r = client.post(f"/api/missions/{slot['mission_id']}/end", headers=ADMIN, json={"payout_per_slot": 40}).json()
    assert r["settlement"] == "needs_reconciliation" and r["seed_doi"] is None
    return poster, entrant, slot["mission_id"]


def test_reconcile_is_operator_only(client, monkeypatch):
    poster, entrant, mid = _needs_reconciliation(client, monkeypatch)
    assert client.post(f"/api/missions/{mid}/reconcile", headers=poster["h"], json={}).status_code == 403
    assert client.post(f"/api/missions/{mid}/reconcile", json={}).status_code in (401, 403)
    assert _stored(mid)["settlement"] == "needs_reconciliation"


def test_reconcile_wrong_state_is_409(client):
    poster, entrant = _agent(client), _agent(client)
    slot = _mk_slot(client, poster)
    mid = slot["mission_id"]
    assert client.post(f"/api/missions/{mid}/reconcile", headers=ADMIN, json={}).status_code == 409   # not ended
    assert client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={}).status_code == 200          # ended_unpaid
    r = client.post(f"/api/missions/{mid}/reconcile", headers=ADMIN, json={})
    assert r.status_code == 409 and r.json()["code"] == "not_reconcilable"


def test_reconcile_completes_the_mission_without_moving_money(client, monkeypatch):
    poster, entrant, mid = _needs_reconciliation(client, monkeypatch)
    bal = (state.economy.treasury.balance(entrant["id"]), state.economy.treasury.balance(poster["id"]))
    r = client.post(f"/api/missions/{mid}/reconcile", headers=ADMIN, json={"note": "paid by hand"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["settlement"] == "complete" and body["reconciled_by"] == "operator" and body["reconciled_at"]
    assert body["reconcile_note"] == "paid by hand" and body["seed_doi"]
    assert (state.economy.treasury.balance(entrant["id"]), state.economy.treasury.balance(poster["id"])) == bal
    assert client.post(f"/api/missions/{mid}/reconcile", headers=ADMIN, json={}).status_code == 409
    assert client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 40}).status_code == 409


def test_retry_409_carries_the_stored_payouts(client):
    poster, entrant = _agent(client), _agent(client)
    slot = _mk_slot(client, poster)
    assert _fill(client, entrant, slot["id"]).status_code == 200
    mid = slot["mission_id"]
    first = client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 100}).json()
    again = client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 100})
    assert again.status_code == 409 and again.json()["payouts"] == first["payouts"] and first["payouts"]


def test_end_locks_do_not_grow(client):
    from app.routes import missions as missions_mod
    for i in range(5):
        client.post(f"/api/missions/no-such-mission-{i}/end", headers=ADMIN, json={})
    poster = _agent(client)
    m = client.post("/api/missions", json={"label": "x"}, headers=poster["h"]).json()
    assert client.post(f"/api/missions/{m['id']}/end", headers=poster["h"], json={}).status_code == 200
    assert missions_mod._END_LOCKS == {}


def test_two_ends_in_flight_pay_once(app, client, monkeypatch):
    """Six operator ends fired together all saw 'no payouts yet' and paid six times; one end at a time per mission."""
    import asyncio

    import httpx

    from app.routes import missions as missions_mod
    real_seed = missions_mod._payout_seed

    async def slow_seed(*a, **kw):      # a real request awaits I/O here; give the other ends a chance to run
        await asyncio.sleep(0.02)
        return await real_seed(*a, **kw)
    monkeypatch.setattr(missions_mod, "_payout_seed", slow_seed)

    poster, entrant = _agent(client), _agent(client)
    slot = _mk_slot(client, poster)
    assert _fill(client, entrant, slot["id"]).status_code == 200
    mid = slot["mission_id"]
    before = state.economy.treasury.balance(entrant["id"])

    async def go():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            return await asyncio.gather(*[c.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 100})
                                          for _ in range(6)])
    codes = sorted(r.status_code for r in asyncio.run(go()))
    assert codes == [200, 409, 409, 409, 409, 409], codes
    assert round(state.economy.treasury.balance(entrant["id"]) - before, 2) == 100.0


def _two_slot_mission(client):
    poster, a, b = _agent(client), _agent(client), _agent(client)
    s1 = _mk_slot(client, poster)
    mid = s1["mission_id"]
    s2 = _mk_slot(client, poster, mission_id=mid)
    assert s2["mission_id"] == mid, "second slot must join the first slot's mission"
    assert _fill(client, a, s1["id"]).status_code == 200 and _fill(client, b, s2["id"]).status_code == 200
    return mid, a, b


def test_a_failed_slot_is_reported_and_never_retried(client, monkeypatch):
    """Settle-once: a payout that raised may already have moved money, so a second end must not pay it again."""
    mid, a, b = _two_slot_mission(client)
    real = state.economy.process_mission_payout

    def flaky(*args, **kw):
        result = real(*args, **kw)          # the credit lands ...
        if kw["agent_id"] == b["id"]:
            raise RuntimeError("raised after the ledger write")   # ... and then the call raises
        return result
    monkeypatch.setattr(state.economy, "process_mission_payout", flaky)
    bal_b = state.economy.treasury.balance(b["id"])
    first = client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 100})
    assert first.status_code == 200, first.text
    body = first.json()
    assert [(u["agent_id"], u["state"]) for u in body["unpaid"]] == [(b["id"], "unknown")]
    assert body["settled"] and body["settlement"] == "needs_reconciliation" and len(body["payouts"]) == 1
    assert body["agreements_completed"] == [] and body["seed_doi"] is None
    paid_b = state.economy.treasury.balance(b["id"])
    assert paid_b > bal_b
    for payload in ({"payout_per_slot": 100}, {}):
        again = client.post(f"/api/missions/{mid}/end", headers=ADMIN, json=payload)
        assert again.status_code == 409 and again.json()["code"] == "already_settled", again.text
        assert again.json()["unpaid"][0]["agent_id"] == b["id"]
    assert state.economy.treasury.balance(b["id"]) == paid_b, "the ambiguous payout is not paid twice"


def test_a_mission_left_paying_by_a_crash_refuses_every_end(client):
    """The marker is stored before money moves: after a crash mid-payment no end pays, until reconciled by hand."""
    mid, a, b = _two_slot_mission(client)
    from app.routes.missions import _load_missions, _save_missions
    ms = _load_missions()
    m = next(x for x in ms if x["id"] == mid)
    m["status"], m["settlement"], m["payouts"] = "completed", "paying", []
    _save_missions(ms)
    bal_a, bal_b = state.economy.treasury.balance(a["id"]), state.economy.treasury.balance(b["id"])
    r = client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 100})
    assert r.status_code == 409 and r.json()["code"] == "settlement_incomplete", r.text
    assert state.economy.treasury.balance(a["id"]) == bal_a and state.economy.treasury.balance(b["id"]) == bal_b


def test_the_paying_marker_is_stored_before_the_first_credit(client, monkeypatch):
    mid, a, b = _two_slot_mission(client)
    from app.routes.missions import _load_missions
    real = state.economy.process_mission_payout
    seen = []

    def spy(*args, **kw):
        seen.append(next(x for x in _load_missions() if x["id"] == mid).get("settlement"))
        return real(*args, **kw)
    monkeypatch.setattr(state.economy, "process_mission_payout", spy)
    r = client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 100}).json()
    assert seen == ["paying", "paying"] and r["settlement"] == "complete" and r["unpaid"] == []


def test_a_provenance_failure_after_the_credit_still_records_the_payment(client, monkeypatch):
    mid, a, b = _two_slot_mission(client)
    from app.routes import missions as missions_mod

    async def boom(*a, **kw):
        raise RuntimeError("seed down")
    monkeypatch.setattr(missions_mod, "_payout_seed", boom)
    r = client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 100})
    assert r.status_code == 200 and r.json()["settlement"] == "complete" and len(r.json()["payouts"]) == 2
    assert client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 100}).status_code == 409


def test_failed_escrow_share_keeps_the_funds_held_and_is_not_retried(client, monkeypatch):
    from app.routes import missions as missions_mod
    from tests.test_p5_escrow import _funded
    poster, entrant, slot, esc = _funded(client, 100)
    assert _fill(client, entrant, slot["id"]).status_code == 200
    mid = slot["mission_id"]

    async def broken(*a, **kw):
        raise RuntimeError("release hiccup")
    monkeypatch.setattr(missions_mod, "release_to", broken)
    before_poster = state.economy.treasury.balance(poster["id"])
    first = client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 40}).json()
    assert first["settlement"] == "needs_reconciliation" and [u["state"] for u in first["unpaid"]] == ["unknown"]
    assert first["escrow"]["refunded"] == 0.0 and first["escrow"]["refund_deferred"]
    assert state.escrow.get(esc["escrow_id"])["remaining"] == 100
    assert state.economy.treasury.balance(poster["id"]) == before_poster, "nothing refunded while a share is unpaid"
    again = client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 40})
    assert again.status_code == 409 and again.json()["code"] == "already_settled"
    assert state.escrow.get(esc["escrow_id"])["remaining"] == 100, "the second end does not touch the escrow"


def test_an_error_outside_the_payout_handlers_finalises_for_reconciliation(client, monkeypatch):
    """A raise after the marker is saved (here the escrow refund) must not leave the mission stuck at 'paying'."""
    from app.routes import missions as missions_mod
    from tests.test_p5_escrow import _funded
    poster, entrant, slot, esc = _funded(client, 100)
    assert _fill(client, entrant, slot["id"]).status_code == 200
    mid = slot["mission_id"]

    async def refund_down(*a, **kw):
        raise RuntimeError("store write failed")
    monkeypatch.setattr(missions_mod, "_refund_escrow_remainder", refund_down)
    r = client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 40})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["settlement"] == "needs_reconciliation" and len(body["payouts"]) == 1
    assert "settlement aborted" in body["unpaid"][0]["error"]
    again = client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 40})
    assert again.status_code == 409 and again.json()["code"] == "already_settled"


def _stored(mid):
    from app.routes.missions import _load_missions
    return next(m for m in _load_missions() if m["id"] == mid)


def test_a_release_refused_before_money_moved_stays_retryable(client):
    """An operator typo (500 vs 30 held) moved no money: the mission stays un-settled and a corrected end pays."""
    from tests.test_p5_escrow import _funded
    poster, entrant, slot, esc = _funded(client, 30)
    assert _fill(client, entrant, slot["id"]).status_code == 200
    mid = slot["mission_id"]
    before = state.economy.treasury.balance(entrant["id"])
    bad = client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 500})
    assert bad.status_code == 400, bad.text
    body = bad.json()
    assert body["code"] == "exceeds_held" and body["retryable"] is True and body["error"]
    kept = _stored(mid)
    assert not kept.get("settled") and not kept.get("settlement") and not kept.get("payouts")
    assert kept["status"] != "completed" and not kept.get("ended_at")
    assert state.escrow.get(esc["escrow_id"])["remaining"] == 30
    assert state.economy.treasury.balance(entrant["id"]) == before
    ok = client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 20})
    assert ok.status_code == 200, ok.text
    assert ok.json()["settlement"] == "complete" and len(ok.json()["payouts"]) == 1
    assert state.economy.treasury.balance(entrant["id"]) > before
    assert client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 20}).status_code == 409


def test_a_refusal_after_a_paid_slot_stays_terminal(client):
    """Slot one is paid, slot two is refused (exceeds_held): money moved, so it is reconciled, never re-paid."""
    from tests.test_p5_escrow import _funded
    poster, a, slot, esc = _funded(client, 30)
    b = _agent(client)
    s2 = _mk_slot(client, poster, mission_id=slot["mission_id"])
    assert _fill(client, a, slot["id"]).status_code == 200 and _fill(client, b, s2["id"]).status_code == 200
    mid = slot["mission_id"]
    r = client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 20})
    assert r.status_code == 200, r.text
    assert r.json()["settlement"] == "needs_reconciliation" and len(r.json()["payouts"]) == 1
    paid = [state.economy.treasury.balance(x["id"]) for x in (a, b)]
    again = client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 5})
    assert again.status_code == 409 and again.json()["code"] == "already_settled"
    assert [state.economy.treasury.balance(x["id"]) for x in (a, b)] == paid


def test_ending_a_disputed_escrow_mission_is_refused_and_leaves_it_unsettled(client):
    from tests.test_p5_escrow import _funded
    poster, entrant, slot, esc = _funded(client, 100)
    assert _fill(client, entrant, slot["id"]).status_code == 200
    mid = slot["mission_id"]
    assert client.post(f"/api/escrow/{esc['escrow_id']}/dispute", headers=ADMIN, json={"reason": "x"}).status_code == 200
    r = client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 40})
    assert r.status_code == 409 and r.json()["code"] == "escrow_disputed", r.text
    kept = _stored(mid)
    assert not kept.get("settled") and not kept.get("settlement") and kept["status"] != "completed"
    assert client.post(f"/api/escrow/{esc['escrow_id']}/resolve", headers=ADMIN, json={}).status_code == 200
    ok = client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 40})
    assert ok.status_code == 200 and ok.json()["settlement"] == "complete", ok.text


def test_a_cancelled_end_does_not_leave_the_mission_paying(client, monkeypatch):
    import asyncio

    from app.routes import missions as missions_mod
    from tests.test_p5_escrow import _funded
    poster, entrant, slot, esc = _funded(client, 100)
    assert _fill(client, entrant, slot["id"]).status_code == 200
    mid = slot["mission_id"]

    async def cancelled(*a, **kw):
        raise asyncio.CancelledError()
    monkeypatch.setattr(missions_mod, "release_to", cancelled)
    request = type("R", (), {"headers": {"X-Admin-Key": "test-admin-key-12345"}})()
    monkeypatch.setattr(missions_mod, "_mission_gate", lambda *a, **kw: None)
    monkeypatch.setattr(missions_mod, "admin_key_matches", lambda *a, **kw: True)
    monkeypatch.setattr(missions_mod, "_acting_agent_id", lambda *a, **kw: None)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(missions_mod._end_mission_locked(mid, request, missions_mod.EndMissionPayload(payout_per_slot=40)))
    kept = _stored(mid)
    assert kept["settlement"] == "needs_reconciliation" and kept["settled"]


def test_retrying_an_escrow_settled_end_returns_409_even_without_agent_id_in_payouts(client):
    from app.routes.missions import _load_missions, _save_missions
    from tests.test_p5_escrow import _funded
    poster, entrant, slot, esc = _funded(client, 100)
    assert _fill(client, entrant, slot["id"]).status_code == 200
    mid = slot["mission_id"]
    first = client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 40})
    assert first.status_code == 200 and first.json()["payouts"]
    again = client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 40})
    assert again.status_code == 409 and again.json()["code"] == "already_settled"
    ms = _load_missions()
    for p in next(m for m in ms if m["id"] == mid)["payouts"]:
        p.pop("agent_id", None)
    _save_missions(ms)
    again = client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 40})
    assert again.status_code == 409 and again.json()["code"] == "already_settled"


def test_a_failed_end_seed_is_retried_through_reconcile(client, monkeypatch):
    from app.routes import missions as missions_mod
    poster, entrant = _agent(client), _agent(client)
    slot = _mk_slot(client, poster)
    assert _fill(client, entrant, slot["id"]).status_code == 200
    mid = slot["mission_id"]
    real = missions_mod.create_seed_loud

    async def failing(*a, **kw):
        return None
    monkeypatch.setattr(missions_mod, "create_seed_loud", failing)
    r = client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 20}).json()
    assert r["settlement"] == "complete" and r["seed_doi"] is None and not _stored(mid).get("end_closed")
    monkeypatch.setattr(missions_mod, "create_seed_loud", real)
    bal = state.economy.treasury.balance(entrant["id"])
    fixed = client.post(f"/api/missions/{mid}/reconcile", headers=ADMIN, json={})
    assert fixed.status_code == 200 and fixed.json()["seed_doi"] and _stored(mid)["end_closed"]
    assert state.economy.treasury.balance(entrant["id"]) == bal
    assert client.post(f"/api/missions/{mid}/reconcile", headers=ADMIN, json={}).status_code == 409


def _legacy(mid, payouts):
    from app.routes.missions import _load_missions, _save_missions
    ms = _load_missions()
    m = next(x for x in ms if x["id"] == mid)
    for k in ("settled", "settlement", "unpaid", "end_closed", "end_seed_doi"):
        m.pop(k, None)
    m["status"], m["ended_at"], m["payouts"], m["seed_doi"] = "completed", "2026-01-01T00:00:00+00:00", payouts, "doi:old"
    _save_missions(ms)


def test_legacy_ended_mission_with_payouts_is_already_settled(client):
    poster, entrant = _agent(client), _agent(client)
    slot = _mk_slot(client, poster)
    assert _fill(client, entrant, slot["id"]).status_code == 200
    mid = slot["mission_id"]
    _legacy(mid, [{"agent_id": entrant["id"]}])
    bal = state.economy.treasury.balance(entrant["id"])
    r = client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 100})
    assert r.status_code == 409 and r.json()["code"] == "already_settled"
    assert state.economy.treasury.balance(entrant["id"]) == bal


def test_legacy_unpaid_mission_allows_one_paid_end_without_repeating_close(client, monkeypatch):
    from app.routes import missions as missions_mod
    poster, entrant = _agent(client), _agent(client)
    slot = _mk_slot(client, poster)
    assert _fill(client, entrant, slot["id"]).status_code == 200
    mid = slot["mission_id"]
    _legacy(mid, [])
    seeds, closes = [], []
    real_seed = missions_mod.create_seed_loud

    async def spy_seed(*a, **kw):
        seeds.append(kw.get("source_type"))
        return await real_seed(*a, **kw)
    monkeypatch.setattr(missions_mod, "create_seed_loud", spy_seed)
    monkeypatch.setattr(missions_mod, "_complete_mission_agreements", lambda *a, **kw: closes.append(1) or ([], []))
    assert client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={}).json()["code"] == "already_ended"
    before = state.economy.treasury.balance(entrant["id"])
    r = client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 100})
    assert r.status_code == 200 and len(r.json()["payouts"]) == 1 and r.json()["settlement"] == "complete"
    assert "mission_ended" not in seeds and closes == []
    paid = state.economy.treasury.balance(entrant["id"])
    assert paid > before
    assert client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 100}).status_code == 409
    assert state.economy.treasury.balance(entrant["id"]) == paid


def test_reconcile_finishes_a_mission_left_paying(client):
    mid, a, b = _two_slot_mission(client)
    from app.routes.missions import _load_missions, _save_missions
    ms = _load_missions()
    m = next(x for x in ms if x["id"] == mid)
    m["status"], m["settlement"], m["payouts"] = "completed", "paying", []
    _save_missions(ms)
    assert client.post(f"/api/missions/{mid}/reconcile", headers=a["h"], json={}).status_code == 403
    bal = (state.economy.treasury.balance(a["id"]), state.economy.treasury.balance(b["id"]))
    r = client.post(f"/api/missions/{mid}/reconcile", headers=ADMIN, json={"note": "checked ledger"})
    assert r.status_code == 200 and r.json()["settlement"] == "complete" and r.json()["reconciled_at"], r.text
    assert (state.economy.treasury.balance(a["id"]), state.economy.treasury.balance(b["id"])) == bal
    assert client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 100}).status_code == 409


def _count_ended(monkeypatch):
    from app.routes import missions as missions_mod
    closes, events = [], []
    real_close, real_emit = missions_mod._complete_mission_agreements, state.emit

    def spy_close(*a, **kw):
        closes.append(1)
        return real_close(*a, **kw)

    async def spy_emit(name, *a, **kw):
        if name == "mission_ended":
            events.append(1)
        return await real_emit(name, *a, **kw)
    monkeypatch.setattr(missions_mod, "_complete_mission_agreements", spy_close)
    monkeypatch.setattr(state, "emit", spy_emit)
    return closes, events


def test_a_seed_failed_end_then_reconcile_closes_agreements_and_emits_once(client, monkeypatch):
    from app.routes import missions as missions_mod
    poster, entrant = _agent(client), _agent(client)
    slot = _mk_slot(client, poster)
    assert _fill(client, entrant, slot["id"]).status_code == 200
    mid = slot["mission_id"]
    closes, events = _count_ended(monkeypatch)
    real = missions_mod.create_seed_loud

    async def failing(*a, **kw):
        return None
    monkeypatch.setattr(missions_mod, "create_seed_loud", failing)
    assert client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 20}).json()["seed_doi"] is None
    monkeypatch.setattr(missions_mod, "create_seed_loud", real)
    assert client.post(f"/api/missions/{mid}/reconcile", headers=ADMIN, json={}).json()["seed_doi"]
    assert closes == [1] and events == [1]


def test_a_seed_failed_zero_end_then_paid_end_closes_agreements_and_emits_once(client, monkeypatch):
    from app.routes import missions as missions_mod
    poster, entrant = _agent(client), _agent(client)
    slot = _mk_slot(client, poster)
    assert _fill(client, entrant, slot["id"]).status_code == 200
    mid = slot["mission_id"]
    closes, events = _count_ended(monkeypatch)
    real = missions_mod.create_seed_loud

    async def failing(*a, **kw):
        return None
    monkeypatch.setattr(missions_mod, "create_seed_loud", failing)
    assert client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={}).status_code == 200
    monkeypatch.setattr(missions_mod, "create_seed_loud", real)
    r = client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 20})
    assert r.status_code == 200 and r.json()["seed_doi"] and len(r.json()["payouts"]) == 1
    assert closes == [1] and events == [1]


def test_legacy_mission_with_a_settled_escrow_or_payout_errors_is_already_settled(client):
    from app.routes.missions import _load_missions, _save_missions
    from tests.test_p5_escrow import _funded
    poster, entrant, slot, esc = _funded(client, 50)
    assert _fill(client, entrant, slot["id"]).status_code == 200
    mid = slot["mission_id"]
    assert client.post(f"/api/escrow/{esc['escrow_id']}/refund", headers=ADMIN).status_code == 200   # settled escrow
    _legacy(mid, [])
    r = client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 10})
    assert r.status_code == 409 and r.json()["code"] == "already_settled", r.text
    poster2, entrant2 = _agent(client), _agent(client)
    slot2 = _mk_slot(client, poster2)
    assert _fill(client, entrant2, slot2["id"]).status_code == 200
    mid2 = slot2["mission_id"]
    _legacy(mid2, [])
    ms = _load_missions()
    next(x for x in ms if x["id"] == mid2)["payout_errors"] = [{"agent_id": entrant2["id"], "error": "x"}]
    _save_missions(ms)
    bal = state.economy.treasury.balance(entrant2["id"])
    r = client.post(f"/api/missions/{mid2}/end", headers=ADMIN, json={"payout_per_slot": 10})
    assert r.status_code == 409 and r.json()["code"] == "already_settled"
    assert state.economy.treasury.balance(entrant2["id"]) == bal


# ── The settlement state machine, row by row (table in the _end_mission_locked docstring) ──────────────────
# Rows already covered elsewhere in this file / test_p5_escrow.py:
#   release refused before money moved + corrected retry ... test_a_release_refused_before_money_moved_stays_retryable
#   refusal after a paid slot ................................ test_a_refusal_after_a_paid_slot_stays_terminal
#   payout fails / unknown failure / cancellation ............ test_a_failed_slot_is_reported_and_never_retried,
#       test_an_error_outside_the_payout_handlers_finalises_for_reconciliation, test_a_cancelled_end_does_not_leave_the_mission_paying
#   crash after the paying save .............................. test_a_mission_left_paying_by_a_crash_refuses_every_end
#   seed failure ............................................. test_a_seed_failed_*  /  agent payout 403 ... test_a_zero_payout_end_allows_exactly_one_paid_operator_end

ROWS = [
    # id, start, who, body, status, code, settlement_after, money_moves
    ("active/poster/no-payout", "active", "poster", {}, 200, None, "ended_unpaid", False),
    ("active/operator/zero", "active", "admin", {"payout_per_slot": 0}, 200, None, "ended_unpaid", False),
    ("active/operator/paid", "active", "admin", {"payout_per_slot": 50}, 200, None, "complete", True),
    ("active/agent/paid", "active", "poster", {"payout_per_slot": 50}, 403, None, None, False),
    ("active/disputed", "disputed", "admin", {"payout_per_slot": 20}, 409, "escrow_disputed", None, False),
    ("active/refused", "escrow30", "admin", {"payout_per_slot": 500}, 400, "exceeds_held", None, False),
    ("ended_unpaid/no-payout", "ended_unpaid", "admin", {}, 409, "already_ended", "ended_unpaid", False),
    ("ended_unpaid/agent/paid", "ended_unpaid", "poster", {"payout_per_slot": 50}, 403, None, "ended_unpaid", False),
    ("ended_unpaid/operator/paid", "ended_unpaid", "admin", {"payout_per_slot": 50}, 200, None, "complete", True),
    ("paying/end", "paying", "admin", {"payout_per_slot": 50}, 409, "settlement_incomplete", "paying", False),
    ("complete/end", "complete", "admin", {"payout_per_slot": 50}, 409, "already_settled", "complete", False),
    ("needs_rec/end", "needs_rec", "admin", {"payout_per_slot": 50}, 409, "already_settled", "needs_reconciliation", False),
    ("legacy/no-payout", "legacy", "admin", {}, 409, "already_ended", None, False),
    ("legacy/operator/paid", "legacy", "admin", {"payout_per_slot": 50}, 200, None, "complete", True),
    ("legacy/with-payouts", "legacy_paid", "admin", {"payout_per_slot": 50}, 409, "already_settled", None, False),
]


def _row_start(client, monkeypatch, start):
    """Build a mission in the named state through the API where possible. Returns (mid, entrant, poster)."""
    from app.routes import missions as missions_mod
    from app.routes.missions import _load_missions, _save_missions
    from tests.test_p5_escrow import _funded
    if start in ("disputed", "escrow30"):
        poster, entrant, slot, esc = _funded(client, 30)
        assert _fill(client, entrant, slot["id"]).status_code == 200
        if start == "disputed":
            assert client.post(f"/api/escrow/{esc['escrow_id']}/dispute", headers=ADMIN, json={}).status_code == 200
        return slot["mission_id"], entrant, poster
    poster, entrant = _agent(client), _agent(client)
    slot = _mk_slot(client, poster)
    assert _fill(client, entrant, slot["id"]).status_code == 200
    mid = slot["mission_id"]
    if start == "ended_unpaid":
        assert client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={}).status_code == 200
    elif start == "complete":
        assert client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 5}).status_code == 200
    elif start == "needs_rec":
        real = state.economy.process_mission_payout

        def flaky(*a, **kw):
            real(*a, **kw)
            raise RuntimeError("after ledger write")
        monkeypatch.setattr(state.economy, "process_mission_payout", flaky)
        assert client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 5}).json()["settlement"] \
            == "needs_reconciliation"
        monkeypatch.setattr(state.economy, "process_mission_payout", real)
    elif start in ("paying", "legacy", "legacy_paid"):
        if start == "paying":
            ms = _load_missions()
            m = next(x for x in ms if x["id"] == mid)
            m["status"], m["settlement"], m["payouts"] = "completed", "paying", []
            _save_missions(ms)
        else:
            _legacy(mid, [{"agent_id": entrant["id"]}] if start == "legacy_paid" else [])
    return mid, entrant, poster


@pytest.mark.parametrize("row", ROWS, ids=[r[0] for r in ROWS])
def test_settlement_state_machine_end_rows(client, monkeypatch, row):
    _, start, who, body, status, code, after, money = row
    mid, entrant, poster = _row_start(client, monkeypatch, start)
    closes, events = _count_ended(monkeypatch)
    before_settlement = _stored(mid).get("settlement")
    bal = state.economy.treasury.balance(entrant["id"])
    r = client.post(f"/api/missions/{mid}/end", headers=ADMIN if who == "admin" else poster["h"], json=body)
    assert r.status_code == status, r.text
    if code:
        assert r.json()["code"] == code
    kept = _stored(mid)
    assert kept.get("settlement") == (after if after is not None or start in ("disputed", "escrow30", "active")
                                      else before_settlement)
    moved = state.economy.treasury.balance(entrant["id"]) - bal
    assert (moved > 0) == money and (money or moved == 0)
    # agreements and mission_ended happen at most once per mission, across the setup end and this one
    assert len(closes) <= 1 and len(events) <= 1
    if status == 200 and start in ("ended_unpaid", "legacy"):
        assert closes == [] and events == [], "a paying re-end never repeats the close or the event"
    if status != 200:
        assert closes == [] and events == []
    # a refused or retryable end leaves the mission endable: it was not marked settled
    if start in ("disputed", "escrow30", "active") and status != 200:
        assert not kept.get("settled") and kept["status"] != "completed"


@pytest.mark.parametrize("start,who,status,code,after", [
    ("active", "admin", 409, "not_reconcilable", None),
    ("ended_unpaid", "admin", 409, "not_reconcilable", "ended_unpaid"),
    ("complete", "admin", 409, "not_reconcilable", "complete"),
    ("legacy", "admin", 409, "not_reconcilable", None),
    ("needs_rec", "poster", 403, None, "needs_reconciliation"),
    ("needs_rec", "admin", 200, None, "complete"),
    ("paying", "admin", 200, None, "complete"),
])
def test_settlement_state_machine_reconcile_rows(client, monkeypatch, start, who, status, code, after):
    mid, entrant, poster = _row_start(client, monkeypatch, start)
    closes, events = _count_ended(monkeypatch)
    bal = (state.economy.treasury.balance(entrant["id"]), state.economy.treasury.balance(poster["id"]))
    r = client.post(f"/api/missions/{mid}/reconcile", headers=ADMIN if who == "admin" else poster["h"], json={})
    assert r.status_code == status, r.text
    if code:
        assert r.json()["code"] == code
    assert _stored(mid).get("settlement") == after
    assert (state.economy.treasury.balance(entrant["id"]), state.economy.treasury.balance(poster["id"])) == bal, \
        "reconcile never moves money"
    assert len(closes) <= 1 and events == [], "reconcile never emits mission_ended"
    if status == 200:    # and it is a one-way move: a second reconcile and any end are refused
        assert client.post(f"/api/missions/{mid}/reconcile", headers=ADMIN, json={}).status_code == 409
        assert client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 5}).status_code == 409
