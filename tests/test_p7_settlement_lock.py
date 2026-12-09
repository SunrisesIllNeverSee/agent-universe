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


def test_a_zero_payout_end_settles_too(client):
    """An end with no payout still settles: a later paying end must not pay (the flag is explicit, not inferred)."""
    poster, entrant = _agent(client), _agent(client)
    slot = _mk_slot(client, poster)
    assert _fill(client, entrant, slot["id"]).status_code == 200
    mid = slot["mission_id"]
    before = state.economy.treasury.balance(entrant["id"])
    assert client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 0}).status_code == 200
    again = client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 100})
    assert again.status_code == 409 and again.json()["code"] == "already_settled"
    assert state.economy.treasury.balance(entrant["id"]) == before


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


def test_a_failed_slot_is_reported_and_a_retry_pays_only_it(client, monkeypatch):
    mid, a, b = _two_slot_mission(client)
    real = state.economy.process_mission_payout
    calls = []

    def flaky(*args, **kw):
        calls.append(kw["agent_id"])
        if kw["agent_id"] == b["id"] and calls.count(b["id"]) == 1:
            raise RuntimeError("treasury hiccup")
        return real(*args, **kw)
    monkeypatch.setattr(state.economy, "process_mission_payout", flaky)
    bal_a, bal_b = state.economy.treasury.balance(a["id"]), state.economy.treasury.balance(b["id"])
    first = client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 100})
    assert first.status_code == 200, first.text
    body = first.json()
    assert [u["agent_id"] for u in body["unpaid"]] == [b["id"]] and body["unpaid"][0]["state"] == "failed"
    assert len(body["payouts"]) == 1 and not body["settled"]
    paid_a = state.economy.treasury.balance(a["id"])
    assert paid_a > bal_a and state.economy.treasury.balance(b["id"]) == bal_b
    retry = client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 100})
    assert retry.status_code == 200 and retry.json()["settled"] and retry.json()["unpaid"] == []
    assert state.economy.treasury.balance(a["id"]) == paid_a, "the paid slot is not paid again"
    assert state.economy.treasury.balance(b["id"]) > bal_b and len(retry.json()["payouts"]) == 2
    assert client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 100}).status_code == 409


def test_a_slot_left_paying_by_a_crash_is_reported_not_paid(client):
    """Credit happened, save did not (crash): the marker says 'paying', so a retry must not pay blindly."""
    mid, a, b = _two_slot_mission(client)
    from app.routes.missions import _load_missions, _save_missions
    ms = _load_missions()
    m = next(x for x in ms if x["id"] == mid)
    slot_a = next(s for s in client.get("/api/slots").json()["slots"] if s.get("agent_id") == a["id"])
    m["status"] = "completed"
    m["settle_amount"], m["pay_source"] = 100, "treasury"
    m["slot_payments"] = {slot_a["id"]: {"state": "paying", "agent_id": a["id"]}}
    _save_missions(ms)
    bal_a = state.economy.treasury.balance(a["id"])
    r = client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 100})
    assert r.status_code == 200, r.text
    body = r.json()
    assert [(u["agent_id"], u["state"]) for u in body["unpaid"]] == [(a["id"], "paying")] and not body["settled"]
    assert state.economy.treasury.balance(a["id"]) == bal_a, "the ambiguous slot is not paid blindly"
    assert state.economy.treasury.balance(b["id"]) > 0 and len(body["payouts"]) == 1


def test_a_provenance_failure_after_the_credit_still_records_the_payment(client, monkeypatch):
    mid, a, b = _two_slot_mission(client)
    from app.routes import missions as missions_mod

    async def boom(*a, **kw):
        raise RuntimeError("seed down")
    monkeypatch.setattr(missions_mod, "_payout_seed", boom)
    r = client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 100})
    assert r.status_code == 200 and r.json()["settled"] and len(r.json()["payouts"]) == 2
    assert client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 100}).status_code == 409


def test_failed_escrow_slot_keeps_its_share_and_a_retry_pays_it(client, monkeypatch):
    from app.routes import missions as missions_mod
    from tests.test_p5_escrow import _funded
    poster, entrant, slot, esc = _funded(client, 100)
    assert _fill(client, entrant, slot["id"]).status_code == 200
    mid = slot["mission_id"]
    real = missions_mod.release_to
    calls = []

    async def flaky(*a, **kw):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("release hiccup")
        return await real(*a, **kw)
    monkeypatch.setattr(missions_mod, "release_to", flaky)
    before_poster = state.economy.treasury.balance(poster["id"])
    before = state.economy.treasury.balance(entrant["id"])
    first = client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 40}).json()
    assert not first["settled"] and [u["state"] for u in first["unpaid"]] == ["failed"]
    assert first["escrow"]["refunded"] == 0.0 and state.escrow.get(esc["escrow_id"])["remaining"] == 100
    assert state.economy.treasury.balance(poster["id"]) == before_poster, "nothing refunded while a slot is unpaid"
    retry = client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={}).json()   # {} reuses the stored 40
    assert retry["settled"] and retry["unpaid"] == [] and len(retry["payouts"]) == 1
    assert state.economy.treasury.balance(entrant["id"]) > before
    assert retry["escrow"]["refunded"] > 0


def test_a_stored_failed_slot_stays_unpaid_when_no_escrow_is_active(client):
    poster, a, b = _two_slot_mission(client)[0], None, None
    from app.routes.missions import _load_missions, _save_missions
    ms = _load_missions()
    m = next(x for x in ms if x["id"] == poster)
    m["settle_amount"], m["pay_source"] = 50, "escrow"
    m["slot_payments"] = {"escrow:ghost": {"state": "failed", "agent_id": "ghost", "error": "x"}}
    _save_missions(ms)
    r = client.post(f"/api/missions/{poster}/end", headers=ADMIN, json={}).json()
    assert not r["settled"] and r["unpaid"][0]["slot"] == "escrow:ghost"


def test_retry_reuses_the_stored_amount_and_refuses_a_different_one(client, monkeypatch):
    mid, a, b = _two_slot_mission(client)
    real = state.economy.process_mission_payout

    def flaky(*args, **kw):
        if kw["agent_id"] == b["id"] and not getattr(flaky, "done", False):
            flaky.done = True
            raise RuntimeError("hiccup")
        return real(*args, **kw)
    monkeypatch.setattr(state.economy, "process_mission_payout", flaky)
    assert not client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 100}).json()["settled"]
    diff = client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={"payout_per_slot": 7})
    assert diff.status_code == 409 and diff.json()["code"] == "payout_mismatch"
    bal = state.economy.treasury.balance(b["id"])
    ok = client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={}).json()     # empty retry pays the stored 100
    assert ok["settled"] and state.economy.treasury.balance(b["id"]) > bal
    again = client.post(f"/api/missions/{mid}/end", headers=ADMIN, json={})
    assert again.status_code == 409 and "provenance_errors" in again.json()
