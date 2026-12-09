"""Size limits on work-entry free-form fields and KA§§A post fields (found by the P7 candidate falsifier pass)."""
import pytest
from app.deps import state
from tests.test_p4_entry_api import _agent
from tests.test_p4_slot_binding import _fill, _mk_slot

ADMIN = {"X-Admin-Key": "test-admin-key-12345"}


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



def test_kassa_post_rejects_non_strings_and_more_bounds(client):
    import uuid
    poster = _agent(client)
    poster["h"] = {**poster["h"], "x-forwarded-for": f"10.78.{uuid.uuid4().int % 255}.{uuid.uuid4().int % 255}"}
    base = {"tab": "bounties", "title": "t", "body": "b", "from_name": "n", "from_email": "o@example.com", "tag": "t"}
    for bad in ({"title": "t" * 301}, {"from_name": "n" * 201}, {"tag": "g" * 201}, {"tab": 5}, {"body": ["x"]},
                {"urgency": 3}, {"from_email": 7}, {"reward": ["x"]}, {"reward": "r" * 101}, {"tab": " " + "x" * 41}, {"from_email": "@example.com"}, {"from_email": "a@"}):
        h = {**poster["h"], "x-forwarded-for": f"10.79.{uuid.uuid4().int % 255}.{uuid.uuid4().int % 255}"}  # post rate limit is 5/h per IP
        r = client.post("/api/kassa/posts", headers=h, json={**base, **bad})
        assert r.status_code == 400, (list(bad), r.status_code, r.text[:100])


def test_entry_class_and_force_assign_bounds(client):
    from app.routes.workentry import FileEntryPayload, ForceAssignPayload, _bounded
    import pydantic
    with pytest.raises(pydantic.ValidationError):
        FileEntryPayload(opportunity_ref="x", delivery_evidence_class="c" * 41)
    assert FileEntryPayload(opportunity_ref="x", delivery_evidence_class=2).delivery_evidence_class == 2
    for kw in ({"opportunity_ref": "o" * 201}, {"agent_id": "a" * 201}, {"idempotency_key": "k" * 201}):
        with pytest.raises(pydantic.ValidationError):
            ForceAssignPayload(**{"opportunity_ref": "o", "agent_id": "a", "reason": "r", **kw})
    # ensure_ascii=False: 6,000 non-ASCII characters are under the cap (they were counted as 6x as \\u escapes)
    assert _bounded({"x": "\u00e9" * 6000}, "terms")
