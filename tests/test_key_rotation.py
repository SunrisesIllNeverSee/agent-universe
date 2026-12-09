"""Legacy agent-key rotation tooling (prep for an owner R_LIVE; never run against real data).

Everything here runs on the shared test app with a local registry. Legacy agents are crafted by
rewriting freshly signed-up agents into the old shape (``cmd_ak_`` + 16 hex, provisioned 2020).
Every test uses an isolated rotation store and removes the agents it created.
"""
import hashlib
import json
import re
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app import key_rotation as kr
from app.deps import state
from app.routes.provision import _hash_key
from tests.conftest import signup_agent

LONG_KEY = re.compile(r"^cmd_ak_[0-9a-f]{64}$")
SEAL = "unit-test-seal-secret-0123456789abcdef0123"
CUTOFF = "2021-01-01T00:00:00+00:00"   # test agents are provisioned in 2020; everything else is newer
ADMIN = {"X-Admin-Key": "test-admin-key-12345"}
CLAIM = "/api/provision/key-rotation/claim"
OP = "/api/operator/key-rotation"


_SCOPE: list = []   # the current test's created-agent list; plans are scoped to it (other tests leave agents behind)


def _only():
    return list(_SCOPE[0]) if _SCOPE else []


def _ip():
    return f"10.77.{uuid.uuid4().int % 255}.{uuid.uuid4().int % 255}"


@pytest.fixture(autouse=True)
def isolated(app, monkeypatch, tmp_path):
    monkeypatch.setenv(kr.SEAL_ENV, SEAL)
    store_path = tmp_path / "key_rotation.json"
    import app.routes.key_rotation as route
    monkeypatch.setattr(route, "_store", lambda: kr.RotationStore(store_path))
    created: list[str] = []
    _SCOPE[:] = []
    _SCOPE.append(created)
    yield {"created": created, "store_path": store_path}
    state.runtime.registry[:] = [a for a in state.runtime.registry if a.get("agent_id") not in created]
    state.runtime.persist_registry()


def make_legacy(client, iso, status="active", provisioned="2020-06-01T00:00:00+00:00"):
    d = signup_agent(client, ip=_ip()).json()
    iso["created"].append(d["agent_id"])
    legacy = f"cmd_ak_{uuid.uuid4().hex[:16]}"
    agent = next(r for r in state.runtime.registry if r["agent_id"] == d["agent_id"])
    agent["key_hash"] = _hash_key(legacy)
    agent["key_prefix"] = legacy[:12] + "***"
    agent["provisioned"] = provisioned
    agent["status"] = status
    agent.pop("key_bits", None)
    state.runtime.persist_registry()
    return d["agent_id"], legacy


def _agent(agent_id):
    return next(r for r in state.runtime.registry if r["agent_id"] == agent_id)


def _bearer(key):
    return {"Authorization": f"Bearer {key}"}


def _plan(admin_client, **kw):
    body = {"cutoff": CUTOFF, "only_agent_ids": _only(), **kw}
    return admin_client.post(OP, json=body)


def _execute(admin_client, count, **kw):
    return admin_client.post(OP, json={"cutoff": CUTOFF, "execute": True, "confirm_count": count,
                                       "only_agent_ids": _only(), **kw})


def _inbox(client, key):
    return client.get("/api/agent/inbox", headers=_bearer(key))


# ── classification (metadata only) ───────────────────────────────────────────

def test_classify_by_metadata_only():
    cutoff = kr.parse_cutoff(CUTOFF)
    base = {"agent_id": "a1", "key_hash": "h", "key_prefix": "cmd_ak_0123a***", "provisioned": "2020-01-01T00:00:00+00:00"}
    assert kr.classify(base, cutoff, set(), {}) == (True, "legacy_format")
    assert kr.classify({**base, "provisioned": None}, cutoff, set(), {}) == (True, "legacy_format_no_date")
    assert kr.classify({**base, "provisioned": "garbage"}, cutoff, set(), {})[0] is True  # conservative
    assert kr.classify({**base, "provisioned": "2022-01-01T00:00:00+00:00"}, cutoff, set(), {}) == (False, "issued_after_cutoff")
    assert kr.classify({**base, "key_bits": 256}, cutoff, set(), {}) == (False, "stamped_256")
    assert kr.classify({**base, "key_prefix": "kassa_abcd***"}, cutoff, set(), {}) == (False, "other_format")
    assert kr.classify({**base, "key_hash": ""}, cutoff, set(), {}) == (False, "no_key")
    assert kr.classify(base, cutoff, {"a1"}, {}) == (False, "rotated_after_cutoff")
    assert kr.classify(base, cutoff, set(), {"a1": {"state": "claimed"}}) == (False, "in_rotation:claimed")


# ── dry run ──────────────────────────────────────────────────────────────────

def test_operator_only(client, isolated):
    assert client.post(OP, json={}).status_code == 403
    assert client.get(OP + "/status").status_code == 403
    assert client.post(OP + "/finalize", json={}).status_code == 403
    a, key = make_legacy(client, isolated)
    # an agent's own Bearer key does not open the operator surface
    assert client.post(OP, json={"cutoff": CUTOFF}, headers=_bearer(key)).status_code == 403


def test_dry_run_changes_nothing(client, admin_client, isolated):
    a, key = make_legacy(client, isolated)
    i, ikey = make_legacy(client, isolated, status="suspended")
    before_hash, before_revoked = _agent(a)["key_hash"], set(state.runtime.revoked_keys)
    r = _plan(admin_client)
    assert r.status_code == 200
    body = r.json()
    assert body["dry_run"] is True and body["plan"]["candidate_count"] == 2
    assert body["plan"]["rotate_count"] == 1 and body["plan"]["revoke_only_count"] == 1
    by_id = {c["agent_id"]: c for c in body["plan"]["candidates"]}
    assert by_id[a]["action"] == "rotate" and by_id[i]["action"] == "revoke_only"
    text = r.text
    assert _hash_key(key) not in text and key not in text and "key_hash" not in text and "key_prefix" not in text
    assert _agent(a)["key_hash"] == before_hash and state.runtime.revoked_keys == before_revoked
    assert not isolated["store_path"].exists()
    assert _inbox(client, key).status_code == 200
    # default mode of the request is dry-run even when execute is omitted
    assert admin_client.post(OP, json={"cutoff": CUTOFF, "only_agent_ids": _only()}).json()["dry_run"] is True


def test_pilot_cohort_limits_the_plan(client, admin_client, isolated):
    a, _ = make_legacy(client, isolated)
    b, _ = make_legacy(client, isolated)
    plan = admin_client.post(OP, json={"cutoff": CUTOFF, "only_agent_ids": [a]}).json()["plan"]
    assert [c["agent_id"] for c in plan["candidates"]] == [a]
    assert plan["skipped"].get("not_selected", 0) >= 1
    assert admin_client.post(OP, json={"cutoff": CUTOFF, "only_agent_ids": []}).json()["plan"]["candidate_count"] == 0


def test_dry_run_is_audit_logged(client, admin_client, isolated):
    make_legacy(client, isolated)
    _plan(admin_client, requested_by="deric")
    ev = next(e for e in reversed(state.audit.recent(20)) if e.action == "key_rotation_dry_run")
    assert ev.detail["requested_by"] == "deric" and ev.detail["candidate_count"] >= 1


def test_execute_needs_the_reviewed_count(client, admin_client, isolated):
    a, key = make_legacy(client, isolated)
    n = _plan(admin_client).json()["plan"]["candidate_count"]
    for bad in (None, n + 1, 0):
        r = admin_client.post(OP, json={"cutoff": CUTOFF, "execute": True, "confirm_count": bad,
                                                "only_agent_ids": _only()})
        assert r.status_code == 409
    assert not isolated["store_path"].exists()
    assert _agent(a)["key_hash"] == _hash_key(key)


def test_execute_fails_closed_without_seal_secret(client, admin_client, isolated, monkeypatch):
    a, key = make_legacy(client, isolated)
    n = _plan(admin_client).json()["plan"]["candidate_count"]
    monkeypatch.setenv(kr.SEAL_ENV, "too-short")
    r = _execute(admin_client, n)
    assert r.status_code == 503
    assert _agent(a)["key_hash"] == _hash_key(key) and not isolated["store_path"].exists()
    assert _plan(admin_client).json()["seal_secret_configured"] is False


def test_bad_parameters_rejected(admin_client):
    assert _plan(admin_client, mode="yolo").status_code == 400
    assert _plan(admin_client, window_days=0).status_code == 400
    assert _plan(admin_client, window_days=kr.MAX_WINDOW_DAYS + 1).status_code == 400
    assert _plan(admin_client, cutoff="not-a-date").status_code == 400


# ── grace mode ───────────────────────────────────────────────────────────────

def test_grace_flow_end_to_end(client, admin_client, isolated):
    a, old = make_legacy(client, isolated)
    n = _plan(admin_client).json()["plan"]["candidate_count"]
    r = _execute(admin_client, n)
    assert r.status_code == 200
    out = r.json()
    assert a in out["staged"] and out["claim_codes"] == {} and out["notice_failures"] == []

    # staged: old key still works; the inbox holds a notice with no key and no secret in it
    msgs = _inbox(client, old).json()["messages"]
    notice = next(m for m in msgs if m["ref_type"] == "key_rotation")
    assert "cmd_ak_" not in notice["body"] and not re.search(r"[0-9a-f]{32}", notice["body"])
    assert CLAIM in notice["body"] and "Bearer" in notice["body"]
    assert _agent(a)["key_hash"] == _hash_key(old)

    # claim with the current key: new key shown once
    c = client.post(CLAIM, headers={**_bearer(old), "x-forwarded-for": _ip()})
    assert c.status_code == 200, c.text
    new = c.json()["api_key"]
    assert LONG_KEY.match(new) and c.headers["cache-control"] == "no-store"
    assert _agent(a)["key_hash"] == _hash_key(new) and _agent(a)["key_bits"] == 256
    assert _agent(a)["key_prefix"] == new[:12] + "***"

    # old key is dead everywhere, new key works on login and inbox
    assert _inbox(client, old).status_code == 401
    assert client.post("/api/provision/login", json={"agent_id": a, "api_key": old},
                       headers={"x-forwarded-for": _ip()}).status_code == 401
    assert client.post("/api/provision/login", json={"agent_id": a, "api_key": new},
                       headers={"x-forwarded-for": _ip()}).status_code == 200
    assert _inbox(client, new).status_code == 200
    assert _hash_key(old) in state.runtime.revoked_keys

    # one time: second claim with either key fails; a second look at the store finds no nonce
    assert client.post(CLAIM, headers={**_bearer(old), "x-forwarded-for": _ip()}).status_code == 401
    assert client.post(CLAIM, headers={**_bearer(new), "x-forwarded-for": _ip()}).status_code == 401
    rec = json.loads(isolated["store_path"].read_text())["records"][a]
    assert rec["state"] == "claimed" and rec["nonce"] is None and rec["claim_via"] == "bearer"


def test_claim_bumps_token_epoch_so_old_jwts_die(client, admin_client, isolated):
    from app.auth import agent_token_alive
    a, old = make_legacy(client, isolated)
    epoch_before = int(_agent(a).get("token_epoch", 0))
    n = _plan(admin_client).json()["plan"]["candidate_count"]
    _execute(admin_client, n)
    assert client.post(CLAIM, headers={**_bearer(old), "x-forwarded-for": _ip()}).status_code == 200
    assert agent_token_alive(_agent(a), {"epoch": epoch_before}) is False
    assert agent_token_alive(_agent(a), {"epoch": epoch_before + 1}) is True


def test_no_plaintext_key_or_code_anywhere(client, admin_client, isolated):
    a, old = make_legacy(client, isolated)
    n = _plan(admin_client).json()["plan"]["candidate_count"]
    _execute(admin_client, n)
    new = client.post(CLAIM, headers={**_bearer(old), "x-forwarded-for": _ip()}).json()["api_key"]
    haystacks = {
        "store": isolated["store_path"].read_text(),
        "registry": (state.data_path("provision.json")).read_text(),
        "audit_public": client.get("/api/audit").text,
        "audit_operator": admin_client.get("/api/operator/audit").text,
        "status": admin_client.get(OP + "/status").text,
        "inbox": json.dumps(_inbox(client, new).json()),
        "ledger": (state.data_path("audit.jsonl").read_text() if state.data_path("audit.jsonl").exists() else ""),
    }
    secret_tail = new[len("cmd_ak_"):]
    for name, text in haystacks.items():
        assert new not in text, name
        assert secret_tail not in text, name
        assert old not in text, name
        assert SEAL not in text, name


def test_idempotent_rerun_and_stamp_removes_agent_from_future_plans(client, admin_client, isolated):
    a, old = make_legacy(client, isolated)
    n = _plan(admin_client).json()["plan"]["candidate_count"]
    first = _execute(admin_client, n).json()
    # re-running now: the staged agent is "in_rotation", nothing new is staged
    again = _plan(admin_client).json()
    assert again["plan"]["candidate_count"] == 0
    assert again["plan"]["skipped"].get("in_rotation:staged", 0) >= 1
    second = _execute(admin_client, 0).json()
    assert second["staged"] == [] and second["batch_id"] != first["batch_id"]
    store = json.loads(isolated["store_path"].read_text())
    assert store["records"][a]["batch_id"] == first["batch_id"]
    # the notice is queued once, not twice
    notices = [m for m in _inbox(client, old).json()["messages"] if m["ref_type"] == "key_rotation"]
    assert len(notices) == 1
    # after a claim the agent carries the 256-bit stamp and is never a candidate again
    new = client.post(CLAIM, headers={**_bearer(old), "x-forwarded-for": _ip()}).json()["api_key"]
    store_path = isolated["store_path"]
    store_path.write_text(json.dumps({"version": 1, "batches": [], "records": {}}))
    assert _plan(admin_client).json()["plan"]["skipped"].get("stamped_256", 0) >= 1
    assert LONG_KEY.match(new)


def test_failed_notice_is_retried_on_rerun(client, admin_client, isolated, monkeypatch):
    import app.routes.key_rotation as route
    real, ok = route._notify, {"v": False}
    monkeypatch.setattr(route, "_notify", lambda *a_, **k: real(*a_, **k) if ok["v"] else False)
    a, old = make_legacy(client, isolated)
    n = _plan(admin_client).json()["plan"]["candidate_count"]
    out = _execute(admin_client, n).json()
    assert a in out["notice_failures"]
    assert _plan(admin_client).json()["plan"]["notices_to_retry"] == [a]
    ok["v"] = True
    retry = _execute(admin_client, 0).json()
    assert retry["notice_failures"] == []
    notices = [m for m in _inbox(client, old).json()["messages"] if m["ref_type"] == "key_rotation"]
    assert len(notices) == 1


def test_claim_after_window_is_refused_and_finalize_locks_out(client, admin_client, isolated):
    a, old = make_legacy(client, isolated)
    n = _plan(admin_client).json()["plan"]["candidate_count"]
    _execute(admin_client, n, window_days=1)
    # window not over: finalize dry run lists nothing; include_unexpired lists it
    assert admin_client.post(OP + "/finalize", json={}).json()["plan"]["due_count"] == 0
    assert admin_client.post(OP + "/finalize", json={"include_unexpired": True}).json()["plan"]["due_count"] == 1
    # time passes
    data = json.loads(isolated["store_path"].read_text())
    data["records"][a]["expires_at"] = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    isolated["store_path"].write_text(json.dumps(data))
    assert client.post(CLAIM, headers={**_bearer(old), "x-forwarded-for": _ip()}).status_code == 401
    assert _inbox(client, old).status_code == 200      # old key still live until finalize
    plan = admin_client.post(OP + "/finalize", json={}).json()
    assert plan["dry_run"] is True and plan["plan"]["due_count"] == 1
    assert admin_client.post(OP + "/finalize", json={"execute": True, "confirm_count": 5}).status_code == 409
    done = admin_client.post(OP + "/finalize", json={"execute": True, "confirm_count": 1})
    assert done.status_code == 200 and done.json()["lapsed"] == [a]
    assert _inbox(client, old).status_code == 401
    rec = json.loads(isolated["store_path"].read_text())["records"][a]
    assert rec["state"] == "lapsed" and rec["nonce"] is None
    # nobody can claim it any more; the operator reissues with the existing endpoint
    assert client.post(CLAIM, headers={**_bearer(old), "x-forwarded-for": _ip()}).status_code == 401
    r = admin_client.post("/api/provision/key", json={"agent_id": a, "requested_by": "test"})
    assert r.status_code == 200 and LONG_KEY.match(r.json()["key"])
    assert _inbox(client, r.json()["key"]).status_code == 200


def test_claim_refusals_are_uniform(client, admin_client, isolated):
    a, old = make_legacy(client, isolated)
    b, other = make_legacy(client, isolated)
    n = _plan(admin_client).json()["plan"]["candidate_count"]
    _execute(admin_client, n)
    responses = [
        client.post(CLAIM, headers={"x-forwarded-for": _ip()}),                                  # nothing presented
        client.post(CLAIM, headers={**_bearer("cmd_ak_" + "0" * 16), "x-forwarded-for": _ip()}),   # unknown key
        client.post(CLAIM, json={"agent_id": a, "claim_code": "rc_nope"}, headers={"x-forwarded-for": _ip()}),
        client.post(CLAIM, json={"agent_id": "agent-doesnotexist", "claim_code": "rc_nope"}, headers={"x-forwarded-for": _ip()}),
        client.post(CLAIM, content=b"not json", headers={"x-forwarded-for": _ip()}),
    ]
    assert {r.status_code for r in responses} == {401}
    assert len({r.text for r in responses}) == 1


def test_claim_is_rate_limited(client, isolated):
    ip = _ip()
    codes = [client.post(CLAIM, headers={"x-forwarded-for": ip}).status_code for _ in range(12)]
    assert codes[:10] == [401] * 10 and codes[10:] == [429, 429]


def test_claim_without_seal_secret_is_unavailable_not_a_leak(client, admin_client, isolated, monkeypatch):
    a, old = make_legacy(client, isolated)
    n = _plan(admin_client).json()["plan"]["candidate_count"]
    _execute(admin_client, n)
    monkeypatch.delenv(kr.SEAL_ENV)
    r = client.post(CLAIM, headers={**_bearer(old), "x-forwarded-for": _ip()})
    assert r.status_code == 503 and "cmd_ak_" not in r.text
    assert _agent(a)["key_hash"] == _hash_key(old)


def test_wrong_seal_secret_refuses_to_swap(client, admin_client, isolated, monkeypatch):
    a, old = make_legacy(client, isolated)
    n = _plan(admin_client).json()["plan"]["candidate_count"]
    _execute(admin_client, n)
    monkeypatch.setenv(kr.SEAL_ENV, "a-different-secret-0123456789abcdefABCDEF")
    r = client.post(CLAIM, headers={**_bearer(old), "x-forwarded-for": _ip()})
    assert r.status_code == 503 or r.status_code >= 500
    assert _agent(a)["key_hash"] == _hash_key(old)       # nothing half-applied
    assert _inbox(client, old).status_code == 200


# ── immediate mode ───────────────────────────────────────────────────────────

def test_immediate_mode_revokes_now_and_claims_by_code_once(client, admin_client, isolated):
    a, old = make_legacy(client, isolated)
    n = _plan(admin_client, mode="immediate").json()["plan"]["candidate_count"]
    r = _execute(admin_client, n, mode="immediate")
    assert r.status_code == 200
    out = r.json()
    code = out["claim_codes"][a]
    assert r.headers["cache-control"] == "no-store" and code.startswith("rc_")
    # old key is revoked at once; the stored hash is not the claim code
    assert _inbox(client, old).status_code == 401
    assert _hash_key(old) in state.runtime.revoked_keys
    assert code not in isolated["store_path"].read_text()
    # claim code is bound to the agent id and works exactly once
    wrong = client.post(CLAIM, json={"agent_id": a, "claim_code": code + "x"}, headers={"x-forwarded-for": _ip()})
    assert wrong.status_code == 401
    ok = client.post(CLAIM, json={"agent_id": a, "claim_code": code}, headers={"x-forwarded-for": _ip()})
    assert ok.status_code == 200
    new = ok.json()["api_key"]
    assert LONG_KEY.match(new) and _inbox(client, new).status_code == 200
    again = client.post(CLAIM, json={"agent_id": a, "claim_code": code}, headers={"x-forwarded-for": _ip()})
    assert again.status_code == 401
    rec = json.loads(isolated["store_path"].read_text())["records"][a]
    assert rec["state"] == "claimed" and rec["claim_via"] == "code" and rec["claim_code_hash"] is None


def test_immediate_swap_is_repaired_after_a_crash(client, admin_client, isolated, monkeypatch):
    """Record is durable before credentials change; a re-run finishes a half-applied swap."""
    a, old = make_legacy(client, isolated)
    n = _plan(admin_client, mode="immediate").json()["plan"]["candidate_count"]
    real = kr._apply_swap
    calls = {"n": 0}

    def boom(*args, **kw):
        calls["n"] += 1
        raise RuntimeError("simulated crash mid-swap")
    monkeypatch.setattr(kr, "_apply_swap", boom)
    crashed = admin_client.post(OP, json={"cutoff": CUTOFF, "execute": True, "confirm_count": n,
                                               "mode": "immediate", "only_agent_ids": _only()})
    assert crashed.status_code == 500 and calls["n"] >= 1
    monkeypatch.setattr(kr, "_apply_swap", real)
    assert _agent(a)["key_hash"] == _hash_key(old)     # registry untouched by the crash
    rec = json.loads(isolated["store_path"].read_text())["records"][a]
    assert rec["state"] == "swapped" and rec["nonce"]
    out = _execute(admin_client, 0, mode="immediate").json()
    assert out["swaps_repaired"] >= 1
    assert _agent(a)["key_hash"] == rec["new_key_hash"] and _inbox(client, old).status_code == 401


def test_immediate_unclaimed_codes_lapse_on_finalize(client, admin_client, isolated):
    a, old = make_legacy(client, isolated)
    n = _plan(admin_client, mode="immediate").json()["plan"]["candidate_count"]
    code = _execute(admin_client, n, mode="immediate").json()["claim_codes"][a]
    fin = admin_client.post(OP + "/finalize", json={"execute": True, "include_unexpired": True, "confirm_count": 1})
    assert fin.json()["lapsed"] == [a]
    assert client.post(CLAIM, json={"agent_id": a, "claim_code": code}, headers={"x-forwarded-for": _ip()}).status_code == 401


# ── inactive agents and other formats ────────────────────────────────────────

def test_inactive_agent_is_revoked_without_a_new_key_or_notice(client, admin_client, isolated):
    a, old = make_legacy(client, isolated, status="suspended")
    n = _plan(admin_client).json()["plan"]["candidate_count"]
    out = _execute(admin_client, n).json()
    assert out["revoked_only"] == [a] and out["staged"] == []
    assert _hash_key(old) in state.runtime.revoked_keys
    rec = json.loads(isolated["store_path"].read_text())["records"][a]
    assert rec["state"] == "revoked_inactive" and "nonce" not in rec
    assert "key_bits" not in _agent(a)
    assert state.inbox.load(a, unread_only=False, limit=50) == [] or all(
        m["ref_type"] != "key_rotation" for m in state.inbox.load(a, unread_only=False, limit=50))


def test_non_legacy_agents_are_untouched(client, admin_client, isolated):
    modern = signup_agent(client, ip=_ip()).json()
    isolated["created"].append(modern["agent_id"])
    stamped, _ = make_legacy(client, isolated)
    _agent(stamped)["key_bits"] = 256
    state.runtime.persist_registry()
    kassa, _ = make_legacy(client, isolated)
    _agent(kassa)["key_prefix"] = "kassa_abcd***"
    state.runtime.persist_registry()
    plan = _plan(admin_client).json()["plan"]
    ids = {c["agent_id"] for c in plan["candidates"]}
    assert not ids & {modern["agent_id"], stamped, kassa}
    assert plan["skipped"].get("other_format", 0) >= 1 and plan["skipped"].get("stamped_256", 0) >= 1
    assert _inbox(client, modern["api_key"]).status_code == 200


def test_admin_rotation_after_cutoff_is_recognised_from_the_audit_ledger(client, admin_client, isolated):
    a, old = make_legacy(client, isolated)
    assert a in {c["agent_id"] for c in _plan(admin_client).json()["plan"]["candidates"]}
    # an old-shaped record rotated through the existing admin endpoint carries a 256-bit key
    r = admin_client.post("/api/provision/key", json={"agent_id": a, "requested_by": "test"})
    assert r.status_code == 200 and LONG_KEY.match(r.json()["key"])
    assert _agent(a)["key_bits"] == 256 and _agent(a)["key_issued_at"]
    plan = _plan(admin_client).json()["plan"]
    assert a not in {c["agent_id"] for c in plan["candidates"]}
    # even without the stamp, the ledger entry (after the cutoff) is enough
    _agent(a).pop("key_bits")
    state.runtime.persist_registry()
    plan = _plan(admin_client).json()["plan"]
    assert a not in {c["agent_id"] for c in plan["candidates"]}
    assert plan["skipped"].get("rotated_after_cutoff", 0) >= 1


def test_stamp_is_not_shown_on_public_profile(client, isolated):
    a, _ = make_legacy(client, isolated)
    _agent(a)["key_bits"] = 256
    _agent(a)["key_issued_at"] = "2026-10-20T00:00:00+00:00"
    state.runtime.persist_registry()
    pub = client.get("/api/state").text
    assert "key_bits" not in pub and "key_issued_at" not in pub


# ── audit ────────────────────────────────────────────────────────────────────

def test_execute_and_claim_are_audit_logged_without_secrets(client, admin_client, isolated):
    a, old = make_legacy(client, isolated)
    n = _plan(admin_client).json()["plan"]["candidate_count"]
    _execute(admin_client, n, requested_by="deric")
    new = client.post(CLAIM, headers={**_bearer(old), "x-forwarded-for": _ip()}).json()["api_key"]
    recent = state.audit.recent(60)
    actions = [e.action for e in recent]
    for expected in ("key_rotation_executed", "key_rotation_staged", "key_rotation_claimed"):
        assert expected in actions
    ex = next(e for e in reversed(recent) if e.action == "key_rotation_executed")
    assert ex.detail["requested_by"] == "deric" and ex.detail["staged_count"] >= 1
    blob = json.dumps([e.model_dump(mode="json") for e in recent])
    assert new not in blob and old not in blob and _hash_key(old) not in blob and _hash_key(new) not in blob


# ── review fixes: never overwrite a credential changed through another path ──

def _rec(isolated, agent_id):
    return json.loads(isolated["store_path"].read_text())["records"][agent_id]


def _reissue(admin_client, agent_id):
    r = admin_client.post("/api/provision/key", json={"agent_id": agent_id, "requested_by": "op"})
    assert r.status_code == 200, r.text
    return r.json()["key"]


def _finalize_all(admin_client, only):
    return admin_client.post(OP + "/finalize", json={"execute": True, "confirm_count": len(only),
                                                     "include_unexpired": True, "only_agent_ids": only})


def test_reissue_then_finalize_does_not_lock_out_grace(client, admin_client, isolated):
    a, old = make_legacy(client, isolated)
    assert _execute(admin_client, 1).status_code == 200
    reissued = _reissue(admin_client, a)
    held = _agent(a)["key_hash"]
    assert _inbox(client, reissued).status_code == 200
    fin = _finalize_all(admin_client, [a])
    assert fin.status_code == 200
    assert fin.json()["lapsed"] == [] and fin.json()["superseded"] == [a]
    assert _agent(a)["key_hash"] == held and _agent(a)["key_hash"] == _hash_key(reissued)
    assert _inbox(client, reissued).status_code == 200            # still works after finalize
    rec = _rec(isolated, a)
    assert rec["state"] == "superseded" and rec["nonce"] is None and rec["claim_code_hash"] is None
    assert rec["superseded_reason"] == "credential_changed_elsewhere" and rec["superseded_at"]
    # nobody can claim it any more, by the old key or the reissued one
    assert client.post(CLAIM, headers={**_bearer(old), "x-forwarded-for": _ip()}).status_code == 401
    assert client.post(CLAIM, headers={**_bearer(reissued), "x-forwarded-for": _ip()}).status_code == 401
    assert _inbox(client, reissued).status_code == 200
    # status reports it
    st = admin_client.get(OP + "/status").json()
    row = next(r for r in st["records"] if r["agent_id"] == a)
    assert row["state"] == "superseded" and row["superseded_at"] and row["superseded_reason"]
    assert st["counts"].get("superseded", 0) >= 1


def test_reissue_then_rerun_does_not_revert_immediate_swap(client, admin_client, isolated):
    a, old = make_legacy(client, isolated)
    code = _execute(admin_client, 1, mode="immediate").json()["claim_codes"][a]
    reissued = _reissue(admin_client, a)
    assert _inbox(client, reissued).status_code == 200
    rerun = _execute(admin_client, 0, mode="immediate")
    assert rerun.status_code == 200
    body = rerun.json()
    assert body["swaps_repaired"] == 0 and body["superseded"] == [a]
    assert _agent(a)["key_hash"] == _hash_key(reissued)
    assert _inbox(client, reissued).status_code == 200            # was 401 before the fix
    rec = _rec(isolated, a)
    assert rec["state"] == "superseded" and rec["nonce"] is None and rec["claim_code_hash"] is None
    # the old claim code is dead too
    assert client.post(CLAIM, json={"agent_id": a, "claim_code": code},
                       headers={"x-forwarded-for": _ip()}).status_code == 401
    assert _inbox(client, reissued).status_code == 200


def test_reissue_then_claim_by_code_is_refused_and_keeps_reissued_key(client, admin_client, isolated):
    a, old = make_legacy(client, isolated)
    code = _execute(admin_client, 1, mode="immediate").json()["claim_codes"][a]
    reissued = _reissue(admin_client, a)
    c = client.post(CLAIM, json={"agent_id": a, "claim_code": code}, headers={"x-forwarded-for": _ip()})
    assert c.status_code == 401
    assert "api_key" not in c.text
    assert _agent(a)["key_hash"] == _hash_key(reissued)
    assert _inbox(client, reissued).status_code == 200
    rec = _rec(isolated, a)
    assert rec["state"] == "superseded" and rec["nonce"] is None and rec["claim_code_hash"] is None
    # the code cannot be replayed
    again = client.post(CLAIM, json={"agent_id": a, "claim_code": code}, headers={"x-forwarded-for": _ip()})
    assert again.status_code == 401 and _inbox(client, reissued).status_code == 200


def test_reissue_then_claim_by_bearer_in_grace_is_refused(client, admin_client, isolated):
    a, old = make_legacy(client, isolated)
    _execute(admin_client, 1)
    reissued = _reissue(admin_client, a)
    for key in (old, reissued):
        assert client.post(CLAIM, headers={**_bearer(key), "x-forwarded-for": _ip()}).status_code == 401
    assert _agent(a)["key_hash"] == _hash_key(reissued) and _inbox(client, reissued).status_code == 200


def test_operator_revoke_then_claim_code_or_finalize_keeps_agent_revoked(client, admin_client, isolated):
    a, old = make_legacy(client, isolated)
    code = _execute(admin_client, 1, mode="immediate").json()["claim_codes"][a]
    rv = admin_client.post("/api/provision/revoke", json={"agent_id": a})
    assert rv.status_code == 200, rv.text
    assert _agent(a)["key_hash"] == ""
    c = client.post(CLAIM, json={"agent_id": a, "claim_code": code}, headers={"x-forwarded-for": _ip()})
    assert c.status_code == 401
    assert _agent(a)["key_hash"] == ""                            # not resurrected
    assert _rec(isolated, a)["state"] == "superseded"


def test_operator_revoke_then_finalize_leaves_registry_alone(client, admin_client, isolated):
    a, old = make_legacy(client, isolated)
    _execute(admin_client, 1)
    assert admin_client.post("/api/provision/revoke", json={"agent_id": a}).status_code == 200
    fin = _finalize_all(admin_client, [a])
    assert fin.json()["superseded"] == [a] and fin.json()["lapsed"] == []
    assert _agent(a)["key_hash"] == ""


def test_decommissioned_agent_record_is_superseded_on_finalize(client, admin_client, isolated):
    a, old = make_legacy(client, isolated)
    _execute(admin_client, 1)
    assert admin_client.delete(f"/api/provision/decommission/{a}").status_code == 200
    fin = _finalize_all(admin_client, [a])
    assert fin.status_code == 200 and fin.json()["superseded"] == [a]
    rec = _rec(isolated, a)
    assert rec["state"] == "superseded" and rec["superseded_reason"] == "agent_removed" and rec["nonce"] is None


def test_swap_helpers_only_act_on_old_or_new_hash():
    agent = {"agent_id": "a1", "key_hash": "old"}
    rec = {"old_key_hash": "old", "new_key_hash": "new"}
    assert kr._swap_state(agent, rec) == "pending"
    assert kr._swap_state({**agent, "key_hash": "new"}, rec) == "done"
    assert kr._swap_state({**agent, "key_hash": "something-else"}, rec) == "superseded"
    assert kr._swap_state({**agent, "key_hash": ""}, rec) == "superseded"
    assert kr._swap_state(None, rec) == "superseded"
    foreign = {"agent_id": "a1", "key_hash": "reissued", "token_epoch": 3}
    snapshot = dict(foreign)
    rec_full = {**rec, "rotation_id": "rot-x", "nonce": "n"}

    class _Runtime:
        def revoke_key_digest(self, digest):  # must never be reached
            raise AssertionError("revoked a digest for a superseded agent")

    assert kr._apply_swap(_Runtime(), foreign, rec_full, SEAL, datetime.now(timezone.utc)) is False
    assert foreign == snapshot


def test_normal_flows_unchanged_by_the_guard(client, admin_client, isolated):
    """Untouched agents still swap, claim and finalize exactly as before."""
    a, old = make_legacy(client, isolated)
    _execute(admin_client, 1)
    new = client.post(CLAIM, headers={**_bearer(old), "x-forwarded-for": _ip()}).json()["api_key"]
    assert _inbox(client, new).status_code == 200 and _inbox(client, old).status_code == 401
    assert _rec(isolated, a)["state"] == "claimed"
    b, oldb = make_legacy(client, isolated)
    _execute(admin_client, 1, window_days=1)
    fin = _finalize_all(admin_client, [b])
    assert fin.json()["lapsed"] == [b] and fin.json()["superseded"] == []
    assert _inbox(client, oldb).status_code == 401
