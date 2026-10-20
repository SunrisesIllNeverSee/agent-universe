"""Breaks found by the P7 candidate falsifier pass (T17), each pinned so it cannot return."""
from app.deps import state
from tests.test_p4_entry_api import _agent
from tests.test_p4_slot_binding import _fill, _mk_slot

ADMIN = {"X-Admin-Key": "test-admin-key-12345"}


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


def test_a_mission_ended_without_payout_can_still_be_ended_again(client):
    """The settle-once rule keys on a recorded payout, so an unpaid mission keeps its old behaviour."""
    poster = _agent(client)
    m = client.post("/api/missions", json={"label": "unpaid"}, headers=poster["h"]).json()
    assert client.post(f"/api/missions/{m['id']}/end", headers=poster["h"], json={}).status_code == 200
    assert client.post(f"/api/missions/{m['id']}/end", headers=poster["h"], json={}).status_code == 200


def test_missing_touch_icon_is_a_404_not_a_500(client):
    assert client.get("/apple-touch-icon.png").status_code in (200, 404)


def test_entry_free_form_fields_are_bounded(client):
    """terms / objects / agreement_class took megabytes: any agent could bloat the store and the poster's entry list."""
    poster, entrant = _agent(client), _agent(client)
    ref = "slot:" + _mk_slot(client, poster)["id"]
    big = {"x": "A" * 20_000}
    for body in ({"terms": big}, {"objects": big}, {"acceptance_payload": big}, {"agreement_class": "C" * 65},
                 {"stake_ref": "s" * 201}, {"opportunity_ref": "post:" + "K" * 201}):
        merged = {"opportunity_ref": ref, "pitch": "p", **body}
        r = client.post("/api/work-entry", headers=entrant["h"], json=merged)
        assert r.status_code == 422, (list(body), r.status_code, r.text[:120])
    ok = client.post("/api/work-entry", headers=entrant["h"],
                     json={"opportunity_ref": ref, "pitch": "p", "terms": {"note": "fine"},
                           "agreement_class": "WorkEntryAgreement"})
    assert ok.status_code in (200, 201), ok.text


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


def test_kassa_post_fields_are_bounded(client):
    import uuid
    poster = _agent(client)
    poster["h"] = {**poster["h"], "x-forwarded-for": f"10.77.{uuid.uuid4().int % 255}.{uuid.uuid4().int % 255}"}
    base = {"tab": "bounties", "title": "t", "body": "b", "from_name": "n", "from_email": "o@example.com", "tag": "t"}
    for bad in ({"tab": "x" * 41}, {"body": "b" * 20_001}, {"from_email": "no-at-sign"}, {"urgency": "u" * 21}):
        r = client.post("/api/kassa/posts", headers=poster["h"], json={**base, **bad})
        assert r.status_code == 400, (list(bad), r.status_code)
    ok = client.post("/api/kassa/posts", headers=poster["h"], json={**base, "body": "b" * 19_000})
    assert ok.status_code == 200, ok.text
