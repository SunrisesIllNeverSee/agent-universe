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
