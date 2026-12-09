"""Enrolment gate: one admission decision for REST, KASSA and MCP signup."""
import asyncio
import secrets
from datetime import datetime, timedelta, timezone

import pytest

from app.deps import state
from app.registration_guard import signup_mode
from app.routes import provision

ADMIN = {"X-Admin-Key": "test-admin-key-12345"}


@pytest.fixture(autouse=True)
def isolated(client, monkeypatch):
    original_registry = state.runtime.registry
    original_provision = dict(state.runtime.provision)
    state.runtime.registry = []
    state.runtime.provision.pop("invites", None)
    state.runtime.persist_registry()
    provision._rate_stores.clear()
    monkeypatch.delenv("SIGNUP_APPROVAL_MODE", raising=False)
    yield
    state.runtime.registry = original_registry
    state.runtime.provision.clear()
    state.runtime.provision.update(original_provision)
    state.runtime.persist_registry()
    provision._rate_stores.clear()


def _ip():
    return f"203.0.113.{secrets.randbelow(250) + 1}"


def rest(client, **extra):
    return client.post("/api/provision/signup", headers={"x-forwarded-for": _ip()},
                       json={"name": f"gate-{secrets.token_hex(5)}", "system": "claude", **extra})


def kassa(client, **extra):
    return client.post("/api/kassa/agent/register", headers={"x-forwarded-for": _ip()},
                       json={"name": f"gate-k-{secrets.token_hex(5)}", **extra})


def mcp(**extra):
    tool = state.mcp_bridge.build_fastmcp()
    return str(asyncio.run(tool.call_tool("agent.register", {
        "handle": f"gate-m-{secrets.token_hex(5)}", "name": f"gate-m-{secrets.token_hex(5)}", **extra,
    })))


def issue(client, count=1, **extra):
    resp = client.post("/api/provision/invites", headers=ADMIN, json={"count": count, **extra})
    assert resp.status_code == 200, resp.text
    return [i["invite_code"] for i in resp.json()["invites"]]


def test_mode_resolution(monkeypatch):
    assert signup_mode({}) == "auto"
    assert signup_mode({"approval_mode": "manual"}) == "manual"
    assert signup_mode({"approval_mode": "require_approval"}) == "manual"  # legacy non-auto
    monkeypatch.setenv("SIGNUP_APPROVAL_MODE", "invite")
    assert signup_mode({"approval_mode": "auto"}) == "invite"  # env overrides config


def test_auto_mode_unchanged(client):
    assert rest(client).json()["status"] == "active"
    assert kassa(client).json()["status"] == "active"


def test_invite_mode_refuses_all_three_paths_without_creating(client, monkeypatch):
    monkeypatch.setenv("SIGNUP_APPROVAL_MODE", "invite")
    assert rest(client).status_code == 403
    assert rest(client, invite_code="inv_wrong").status_code == 403
    for junk in (123, ["inv_x"], {"code": "inv_x"}):
        assert rest(client, invite_code=junk).status_code == 403
    assert kassa(client).status_code == 403
    assert "invite-only" in mcp()
    assert state.runtime.registry == []


def test_invite_is_single_use_across_paths(client, monkeypatch):
    monkeypatch.setenv("SIGNUP_APPROVAL_MODE", "invite")
    code_rest, code_kassa, code_mcp = issue(client, count=3)
    ok = rest(client, invite_code=code_rest)
    assert ok.status_code == 200 and ok.json()["status"] == "active"
    assert rest(client, invite_code=code_rest).status_code == 403
    assert kassa(client, invite_code=code_rest).status_code == 403
    assert kassa(client, invite_code=code_kassa).json()["status"] == "active"
    mcp_result = mcp(invite_code=code_mcp).replace(" ", "")
    assert "'status':'active'" in mcp_result or '"status":"active"' in mcp_result
    assert len(state.runtime.registry) == 3
    listed = client.get("/api/provision/invites", headers=ADMIN).json()
    assert listed["signup_mode"] == "invite"
    assert {i["state"] for i in listed["invites"]} == {"used"}
    assert all("code_hash" not in i and "invite_code" not in i for i in listed["invites"])


def test_expired_and_revoked_invites_refused(client, monkeypatch):
    monkeypatch.setenv("SIGNUP_APPROVAL_MODE", "invite")
    expired, revoked = issue(client, count=2)
    invites = state.runtime.provision["invites"]
    invites[0]["expires"] = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
    state.runtime.persist_registry()
    assert rest(client, invite_code=expired).status_code == 403
    r = client.post("/api/provision/invites/revoke", headers=ADMIN, json={"invite_id": invites[1]["invite_id"]})
    assert r.status_code == 200
    assert rest(client, invite_code=revoked).status_code == 403
    assert state.runtime.registry == []


def test_manual_mode_pends_every_path(client, monkeypatch):
    monkeypatch.setenv("SIGNUP_APPROVAL_MODE", "manual")
    assert rest(client).json()["status"] == "pending"
    k = kassa(client)
    assert k.json()["status"] == "pending"
    # A pending agent's key does not authenticate.
    from app.auth import active_agent_from_bearer

    class _Req:
        headers = {"Authorization": f"Bearer {k.json()['api_key']}"}
    assert active_agent_from_bearer(_Req(), state.runtime.registry) is None
    assert "pending operator approval" in k.json()["note"]
    # ...and neither does its JWT.
    from app.auth import agent_token_alive
    agent = next(a for a in state.runtime.registry if a["agent_id"] == k.json()["agent_id"])
    assert agent_token_alive(agent, {"epoch": 0}) is False


def test_invite_admin_endpoints_require_admin(client):
    assert client.post("/api/provision/invites", json={"count": 1}).status_code in (401, 403)
    assert client.get("/api/provision/invites").status_code in (401, 403)


def test_public_state_hides_invites(client):
    issue(client)
    body = client.get("/api/state").json()
    assert "invites" not in body["provision"]
