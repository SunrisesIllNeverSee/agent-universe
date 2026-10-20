"""P7 hardening bundle (audit T14) plus O19 and O33.

T14: one credential works on the five KA§§A routes that were JWT-only; open-redirect guard on the
login return and registration landing; platform_revenue off the public leaderboard; no third-party
analytics on console.html; the silent Seed swallows are loud (audit provenance_failed).
O19: the SIGRANK board and the per-agent compute use one Seed filter.
O33: the app sends the JWT first on the JWT-only thread routes.
"""
import ast
import json
import re
import subprocess
import uuid
from pathlib import Path

import pytest

from tests.conftest import signup_agent

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "frontend"
ADMIN = {"X-Admin-Key": "test-admin-key-12345"}


def _agent(client):
    ip = f"10.9.{uuid.uuid4().int % 255}.{uuid.uuid4().int % 255}"
    d = signup_agent(client, name=f"hd-{uuid.uuid4().hex[:6]}", ip=ip).json()
    lg = client.post("/api/provision/login", json={"agent_id": d["agent_id"], "api_key": d["api_key"]},
                     headers={"x-forwarded-for": ip})
    assert lg.status_code == 200, lg.text
    return {"id": d["agent_id"], "key": d["api_key"], "jwt": lg.json()["token"]}


def _bearer(tok):
    return {"Authorization": f"Bearer {tok}"}


# ── O19: one Seed filter for the board and the per-agent compute ────────────

def _seed(creator_id, creator_type, n, source_type="post"):
    return {"doi": f"10.0/s{n}", "creator_id": creator_id, "creator_type": creator_type, "seed_type": "planted",
            "source_type": source_type, "source_id": f"s{n}", "metadata": {"n": n}, "trace_id": f"t{n}"}


def test_o19_board_and_compute_use_the_same_seed_filter(client, monkeypatch):
    from app import seeds_otel
    rows = ([_seed("agent-aaa", "AAI", i) for i in range(3)]
            + [_seed("agent-bbb", "BI", i + 10) for i in range(3)]       # a human's seeds under an agent-looking id
            + [_seed("someone@example.com", "AAI", i + 20) for i in range(2)])  # a form submitter
    monkeypatch.setattr(seeds_otel, "_read_seeds", lambda: rows)
    seeds_otel._sigrank_cache.clear()
    try:
        board = seeds_otel.sigrank_board()
        ids = {r["agent_id"] for r in board["leaderboard"]}
        assert ids == {"agent-aaa"}
        for r in board["leaderboard"]:
            assert r == seeds_otel.compute_sigrank(r["agent_id"])
        # the per-agent view no longer scores seeds the board refuses to count
        assert seeds_otel.compute_sigrank("agent-bbb")["total_seeds"] == 0
        assert seeds_otel.compute_sigrank("someone@example.com")["total_seeds"] == 0
        assert seeds_otel.compute_sigrank("agent-aaa")["total_seeds"] == 3
    finally:
        seeds_otel._sigrank_cache.clear()


# ── T14: the five JWT-only KA§§A routes accept either credential ───────────

def test_t14_agent_me_accepts_api_key_and_jwt(client):
    a = _agent(client)
    for tok in (a["key"], a["jwt"]):
        r = client.get("/api/kassa/agent/me", headers=_bearer(tok))
        assert r.status_code == 200, r.text
        assert r.json()["agent_id"] == a["id"]
    assert client.get("/api/kassa/agent/me").status_code == 401
    assert client.get("/api/kassa/agent/me", headers=_bearer("not-a-credential")).status_code == 401


def test_t14_threads_list_accepts_api_key(client):
    a = _agent(client)
    for tok in (a["key"], a["jwt"]):
        r = client.get("/api/kassa/threads", headers=_bearer(tok))
        assert r.status_code == 200 and isinstance(r.json(), list), r.text
    assert client.get("/api/kassa/threads", headers=_bearer("nope")).status_code == 401


def test_t14_referrals_and_stake_routes_resolve_api_key(client):
    a = _agent(client)
    # Past the credential check the route reports its own errors, never 401. (POST /api/kassa/referrals
    # is also operator-gated at the edge, so the probe carries the admin header as well.)
    r = client.post("/api/kassa/referrals", headers={**_bearer(a["key"]), **ADMIN},
                    json={"source_post_id": "nope-1", "target_post_id": "nope-2"})
    assert r.status_code == 404, r.text
    r = client.post("/api/kassa/posts/nope-1/stake", headers=_bearer(a["key"]), json={})
    assert r.status_code != 401, r.text
    r = client.delete("/api/kassa/stakes/nope", headers=_bearer(a["key"]))
    assert r.status_code == 404, r.text
    # and with no credential they still refuse
    assert client.post("/api/kassa/referrals", headers=ADMIN, json={}).status_code == 401
    assert client.post("/api/kassa/posts/x/stake", json={}).status_code == 401
    assert client.delete("/api/kassa/stakes/x").status_code == 401


def test_t14_revoked_api_key_is_refused_on_the_jwt_routes(client, admin_client):
    a = _agent(client)
    assert client.get("/api/kassa/agent/me", headers=_bearer(a["key"])).status_code == 200
    assert admin_client.post("/api/provision/revoke", json={"agent_id": a["id"]}).status_code == 200
    assert client.get("/api/kassa/agent/me", headers=_bearer(a["key"])).status_code == 401
    assert client.get("/api/kassa/agent/me", headers=_bearer(a["jwt"])).status_code in (401, 403)


# ── O33: JWT first on the JWT-only thread routes ───────────────────────────

def test_o33_thread_reads_send_the_jwt_first():
    app_js = (FRONTEND / "app.js").read_text()
    assert "function credHeaders(jwtFirst)" in app_js
    assert "credHeaders(!!opts.jwtFirst)" in app_js
    for name, needle in (("app-home.js", "A.getJSON('/api/kassa/threads', { jwtFirst: true })"),
                         ("app-findwork.js", "A.getJSON('/api/kassa/threads', { jwtFirst: true })"),
                         ("app-comms.js", "A.getJSON('/api/kassa/threads', { jwtFirst: true })"),
                         ("app-comms.js", "'/messages', { jwtFirst: true })")):
        assert needle in (FRONTEND / name).read_text(), (name, needle)


def test_o33_default_credential_order_is_unchanged_and_jwt_first_reorders():
    js = (FRONTEND / "app.js").read_text()
    m = re.search(r"function credHeaders\(jwtFirst\) \{.*?\n  \}", js, re.S)
    assert m
    script = ("var store=function(k){return k==='kassa_jwt'?'JWT':''};"
              "var window={CIVITAE_AUTH:{creds:function(){return {key:'KEY'}}}};"
              + m.group(0) +
              "console.log(JSON.stringify([credHeaders(), credHeaders(true)]));")
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout
    default, first = json.loads(out)
    assert [h["Authorization"] for h in default] == ["Bearer KEY", "Bearer JWT"]
    assert [h["Authorization"] for h in first] == ["Bearer JWT", "Bearer KEY"]


# ── T14: open-redirect guard ───────────────────────────────────────────────

def _js_regex(path, anchor):
    src = (FRONTEND / path).read_text()
    m = re.search(re.escape(anchor) + r".*?(/\^.*?\$/)\.test", src, re.S)
    assert m, (path, anchor)
    return m.group(1)


def _accepts(rx, value):
    script = f"console.log(JSON.stringify({rx}.test({json.dumps(value)})))"
    return json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)


GOOD = ["/app", "/app?mode=comms&view=forum", "/dashboard?next=/app", "/", "/app?mode=comms%2Fx"]
BAD = ["//evil.site", "/\\evil.site", "\\\\evil.site", "https://evil.site", "javascript:alert(1)",
       "/\t/evil.site", "/\n/evil.site", "evil.site", "", "/ok\\@evil"]


@pytest.mark.parametrize("path,anchor", [("dashboard.html", "Same-site path only"),
                                         ("entry.html", "function safeReturnTo")])
def test_t14_return_path_accepts_only_same_site_paths(path, anchor):
    rx = _js_regex(path, anchor)
    for v in GOOD:
        assert _accepts(rx, v), (path, v)
    for v in BAD:
        assert not _accepts(rx, v), (path, v)


def test_t14_entry_never_redirects_to_the_raw_stored_value():
    entry = (FRONTEND / "entry.html").read_text()
    assert "localStorage.getItem('au_return_to') || '/'" not in entry
    assert entry.count("safeReturnTo(localStorage.getItem('au_return_to'))") == 2
    dash = (FRONTEND / "dashboard.html").read_text()
    assert "next.startsWith('/')" not in dash


# ── T14: platform_revenue is an operator figure ────────────────────────────

def test_t14_public_leaderboard_has_no_platform_revenue(client, admin_client):
    pub = client.get("/api/economy/leaderboard")
    assert pub.status_code == 200
    assert "platform_revenue" not in pub.json()
    assert "platform_revenue" not in pub.text
    op = admin_client.get("/api/economy/leaderboard")
    assert op.status_code == 200
    assert "platform_revenue" in op.json()


# ── T14: no third-party analytics on the operator console ──────────────────

def test_t14_console_has_no_third_party_analytics():
    html = (FRONTEND / "console.html").read_text()
    low = html.lower()
    for bad in ("googletagmanager", "google-analytics", "gtag(", "datalayer", "posthog", "ai-beacon"):
        assert bad not in low, bad
    for src in re.findall(r"<script[^>]+src=[\"']([^\"']+)[\"']", html):
        assert re.match(r"^/(?!/)", src), src


# ── T14: no silent Seed swallow anywhere in app/ ───────────────────────────

def _silent_seed_swallows():
    out = []
    for p in sorted((ROOT / "app").rglob("*.py")):
        for node in ast.walk(ast.parse(p.read_text())):
            if not isinstance(node, ast.Try):
                continue
            has_seed = any(isinstance(n, ast.Call) and getattr(n.func, "id", getattr(n.func, "attr", "")) == "create_seed"
                           for b in node.body for n in ast.walk(b))
            if has_seed and any(all(isinstance(s, ast.Pass) for s in h.body) for h in node.handlers):
                out.append(f"{p.relative_to(ROOT)}:{node.lineno}")
    return out


def test_t14_no_silent_create_seed_swallow_in_app():
    assert _silent_seed_swallows() == []


@pytest.fixture
def boom(monkeypatch):
    from app import seeds

    async def _boom(**_):
        raise RuntimeError("seed store down")
    monkeypatch.setattr(seeds, "create_seed", _boom)


def _failed(action):
    from app.deps import state
    return [e for e in state.audit.recent(500)
            if e.action == "provenance_failed" and (e.detail or {}).get("action") == action]


def test_t14_registration_seed_failure_is_audited_not_silent(client, boom):
    ip = f"10.9.{uuid.uuid4().int % 255}.{uuid.uuid4().int % 255}"
    r = signup_agent(client, name=f"hd-{uuid.uuid4().hex[:6]}", ip=ip)
    assert r.status_code == 200, r.text   # the signup itself is not failed by a Seed failure
    aid = r.json()["agent_id"]
    assert any(e.detail.get("source_id") == aid for e in _failed("registration"))


def test_t14_admin_provision_seed_failures_are_audited(client, admin_client, boom):
    a = _agent(client)
    assert admin_client.post("/api/provision/suspend", json={"agent_id": a["id"]}).status_code == 200
    assert any(e.detail.get("source_id") == a["id"] for e in _failed("agent_suspended"))
    assert admin_client.post("/api/provision/revoke", json={"agent_id": a["id"]}).status_code == 200
    assert any(e.detail.get("source_id") == a["id"] for e in _failed("key_revoked"))
