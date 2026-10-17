"""Phase 6B Refinery guards: GET-only routes, import guard, no writes on read, authoritative inputs
only (the self-reported metrics store cannot move a level), leak sweep, page copy, performance budget.
"""
import ast
import hashlib
import json
import time
import uuid
from datetime import timedelta
from pathlib import Path

import pytest

from tests.p6_refinery_world import NOW, World

REPO = Path(__file__).resolve().parents[1]
DERIVED = sorted((REPO / "app" / "derived").glob("*.py")) + [REPO / "app" / "routes" / "refinery.py"]


@pytest.fixture
def w(app, tmp_path, monkeypatch):
    world = World(tmp_path, monkeypatch)
    yield world
    world.ev.clear_cache()


def _ip():
    return f"10.77.{uuid.uuid4().int % 250}.{uuid.uuid4().int % 250}"


def _get(client, path, headers=None):
    from app.derived import refinery_evidence as evidence
    evidence.clear_cache()
    return client.get(path, headers={"x-forwarded-for": _ip(), **(headers or {})})


# ── routes ────────────────────────────────────────────────────────────────

def test_refinery_routes_are_get_only(app):
    from fastapi.routing import APIRoute
    found = [r for r in app.routes if isinstance(r, APIRoute)
             and (r.path.startswith("/api/refinery") or r.path.startswith("/api/operator/refinery"))]
    assert {r.path for r in found} == {
        "/api/refinery/summary", "/api/refinery/profile/{node_id}", "/api/refinery/me",
        "/api/refinery/rank", "/api/operator/refinery/{node_id}/inputs"}
    for r in found:
        assert r.methods == {"GET"}, f"{r.path} accepts {r.methods}"


def test_write_methods_are_refused(client):
    for path in ("/api/refinery/summary", "/api/refinery/rank", "/api/refinery/profile/node:agent:x"):
        for method in ("post", "put", "patch", "delete"):
            r = getattr(client, method)(path, headers={"x-forwarded-for": _ip()})
            assert r.status_code in (403, 404, 405), (method, path, r.status_code)


# ── import guard ──────────────────────────────────────────────────────────

FORBIDDEN_NAMES = {"create_seed", "create_seed_loud", "record_touch", "backdate_gov_documents", "_append_seed"}
FORBIDDEN_MODULES = ("app.economy", "app.audit", "app.wallet_store", "app.escrow", "app.workentry_store",
                     "app.kassa_store", "app.inbox", "app.inbox_store", "app.notifications", "app.anchor_outbox",
                     "app.metrics_io", "app.forums_store", "app.vault", "app.store")
FORBIDDEN_CALLS = {
    # WorkEntry writers
    "file_entry", "accept", "reject", "withdraw", "retire", "activate", "complete", "terminate", "revive",
    "bind_objects", "compensate", "record_gate_result", "countersign_gate", "record_deploy", "record_activity",
    "sweep_dormant", "claim_flag", "record_gap", "set_gate_settings",
    # escrow / treasury writers
    "fund", "hold", "reserve_release", "revert_release", "reserve_refund", "revert_refund", "dispute",
    "resolve_dispute", "credit", "debit", "process_mission_payout",
    # other stores and audit
    "log", "insert_post", "insert_referral", "insert_reply", "insert_thread", "persist_registry",
    "reload_registry", "save_metrics", "notify_agent",
    # raw file writes
    "open", "write_text", "write_bytes", "unlink", "rename", "mkdir", "touch", "dump",
}


def test_import_guard_derived_code_can_read_never_write():
    assert DERIVED, "no derived modules found"
    for path in DERIVED:
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                mod = ("." * node.level) + (node.module or "")
                assert not mod.lstrip(".").startswith(FORBIDDEN_MODULES), f"{path.name} imports {mod}"
                for a in node.names:
                    assert a.name not in FORBIDDEN_NAMES, f"{path.name} imports {a.name}"
            elif isinstance(node, ast.Import):
                for a in node.names:
                    assert not a.name.startswith(FORBIDDEN_MODULES), f"{path.name} imports {a.name}"
            elif isinstance(node, ast.Call):
                f = node.func
                name = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else None
                assert name not in FORBIDDEN_CALLS, f"{path.name}:{node.lineno} calls {name}()"


# ── no writes on read ─────────────────────────────────────────────────────

def test_no_writes_on_read(w, client):
    for a in ("alice", "bob", "carol"):
        w.agent(a)
    w.outcome("alice", "bob")
    w.settle("carol", "alice")
    w.task_close("alice", "carol")
    me = w.real_agent(client)                        # a real agent so /me answers 200
    audit_before = len(w.state.audit.recent(1000)) if hasattr(w.state.audit, "recent") else None
    before = w.file_bytes()
    paths = ["/api/refinery/summary", "/api/refinery/profile/node:agent:alice", "/api/refinery/profile/alice",
             "/api/refinery/rank", "/api/refinery/rank?include_insufficient=true"] + \
            [f"/api/refinery/rank?dimension={d}" for d in ("work", "economic", "network", "attention", "knowledge", "trust")]
    for p in paths:
        assert _get(client, p).status_code == 200, p
    assert _get(client, "/api/refinery/me", me["h"]).status_code == 200
    assert _get(client, "/api/operator/refinery/node:agent:alice/inputs", {"X-Admin-Key": "test-admin-key-12345"}).status_code == 200
    assert w.file_bytes() == before
    if audit_before is not None:
        assert len(w.state.audit.recent(1000)) == audit_before


def test_unknown_node_is_404_and_operator_route_needs_the_admin_key(w, client):
    w.agent("alice")
    assert _get(client, "/api/refinery/profile/node:agent:nobody").status_code == 404
    assert _get(client, "/api/refinery/profile/nobody").status_code == 404
    assert _get(client, "/api/operator/refinery/node:agent:alice/inputs").status_code == 403
    assert _get(client, "/api/operator/refinery/node:agent:alice/inputs", {"X-Admin-Key": "wrong"}).status_code == 403
    assert _get(client, "/api/refinery/rank?dimension=overall").status_code == 422
    assert _get(client, "/api/operator/refinery/node:agent:nobody/inputs", {"X-Admin-Key": "test-admin-key-12345"}).status_code == 404


def test_me_is_caller_bound_and_needs_a_credential(w, client):
    me, other = w.real_agent(client), w.real_agent(client)
    assert _get(client, "/api/refinery/me").status_code == 401
    assert _get(client, "/api/refinery/me", {"Authorization": "Bearer nope"}).status_code == 401
    assert _get(client, "/api/refinery/me", {"X-Admin-Key": "test-admin-key-12345"}).status_code == 401
    a = _get(client, "/api/refinery/me", me["h"])
    b = _get(client, "/api/refinery/me", other["h"])
    assert a.status_code == b.status_code == 200
    assert a.json()["subject"]["node_id"] == f"node:agent:{me['id']}"
    assert b.json()["subject"]["node_id"] == f"node:agent:{other['id']}"
    assert a.headers["cache-control"] == "no-store"
    # a parameter cannot redirect it to someone else
    c = _get(client, f"/api/refinery/me?agent_id={other['id']}&node_id=node:agent:{other['id']}", me["h"])
    assert c.json()["subject"]["node_id"] == f"node:agent:{me['id']}"


def test_self_view_adds_private_counts_public_view_does_not(w, client):
    me = w.real_agent(client)
    w.agent("payer")
    w.settle("payer", me["id"])
    pub = _get(client, f"/api/refinery/profile/{me['id']}").json()["dimensions"]["economic"]
    own = _get(client, "/api/refinery/me", me["h"]).json()["dimensions"]["economic"]
    assert set(pub) == {"state", "evidence_level", "freshness"}
    assert own["counts"]["settled_outcomes"] == 1 and own["inputs"]["count"] == 1
    assert own["evidence_level"] == pub["evidence_level"] == "thin"


# ── the self-reported metrics store cannot move a level (R5) ──────────────

def test_inputs_are_authoritative_stores_only(w, client):
    for a in ("alice", "bob", "carol"):
        w.agent(a)
    w.outcome("alice", "bob")
    from app.derived import refinery
    base_p = w.profile("alice", "operator")
    base_s = refinery.get_summary(now=NOW)
    # 1) the public self-reported metrics store: anyone can POST completions, revenue, governance checks
    for _ in range(25):
        for ev_name in ("mission_complete", "governance_check"):
            r = client.post("/api/metrics/agent", json={"agent_id": "alice", "event": ev_name},
                            headers={"x-forwarded-for": _ip()})
            assert r.status_code == 200, r.text
    client.post("/api/metrics/agent", json={"agent_id": "alice", "event": "revenue", "amount": 99999},
                headers={"x-forwarded-for": _ip()})
    # 2) volume Seeds of every excluded kind, created by alice
    for t, st in (("heartbeat", "planted"), ("registration", "planted"), ("message", "planted"),
                  ("metric_logged", "planted"), ("mission_metric", "planted"), ("post", "touched"),
                  ("kassa_upvote", "touched")):
        for i in range(30):
            w.seed(source_type=t, source_id=f"vol-{t}-{i}", creator_id="alice", creator_type="AAI", seed_type=st,
                   metadata={"agent_id": "alice"})
    w.ev.clear_cache()
    after_p = w.profile("alice", "operator")
    assert json.dumps(after_p, sort_keys=True) == json.dumps(base_p, sort_keys=True)
    assert after_p["derivation"]["inputs_digest"] == base_p["derivation"]["inputs_digest"]
    assert json.dumps(refinery.get_summary(now=NOW), sort_keys=True) == json.dumps(base_s, sort_keys=True)
    assert after_p["dimensions"]["work"]["counts"]["accepted_outcomes"] == 1


def test_a_fabricated_task_close_by_the_agent_itself_does_not_count(w):
    for a in ("alice", "bob"):
        w.agent(a)
    w.task_close("alice", "alice")          # closer == assignee
    w.task_close("alice", "bob")
    d = w.dim("alice", "work")
    assert d["counts"]["accepted_outcomes"] == 1
    assert w.profile("alice")["evidence_quality"]["excluded"]["self_acceptance"] == 1


# ── leak sweep (the shared canary also enumerates these routes automatically) ──

def test_derived_leak_canary(w, client):
    from tests.test_p4_entry_api import _post
    TAG = "9d4c"
    secrets = {
        "contact": f"canary-contact-{TAG}@example.invalid", "ip": "203.0.113.201", "poster": f"canary-poster-{TAG}@example.invalid",
        "pitch": f"CANARY-PITCH-{TAG}", "wallet": "0x" + "9d4ccafe" * 5, "amount": "7777.7777", "stripe": f"acct_CANARY{TAG}",
    }
    w.agent("alice", contact=secrets["contact"], ip=secrets["ip"])
    w.agent("bob", contact=f"bob-{TAG}@example.invalid", ip="203.0.113.202")
    for r in w.registry:
        r.update(wallet_address=secrets["wallet"], stripe_account_id=secrets["stripe"], phone="+15550001234")
    pid = _post("bob", email=secrets["poster"])
    w.outcome("alice", "bob", klass_post=pid)
    w.settle("bob", "alice", amount=7777.7777)
    unrelated = w.real_agent(client)
    w.store.file_entry(entrant="alice", owner="bob", opportunity_ref="mission:m-pitch", entry_mode="open",
                       objects={"mission_id": "m-pitch"}, terms={"pitch": secrets["pitch"]}, auto_activate=True)
    paths = ["/api/refinery/summary", "/api/refinery/profile/node:agent:alice", "/api/refinery/profile/node:agent:bob",
             "/api/refinery/rank", "/api/refinery/rank?include_insufficient=true"] + \
            [f"/api/refinery/rank?dimension={d}" for d in ("economic", "network", "knowledge", "trust")]
    admin = {"X-Admin-Key": "test-admin-key-12345"}
    bodies = []
    for p in paths:
        bodies.append(_get(client, p).text)                         # anonymous
        bodies.append(_get(client, p, unrelated["h"]).text)         # an unrelated agent
    bodies.append(_get(client, "/api/refinery/me", unrelated["h"]).text)
    bodies.append(_get(client, "/api/operator/refinery/node:agent:alice/inputs", admin).text)   # even the operator view
    text = "\n".join(bodies)
    for label, value in secrets.items():
        assert value not in text, f"{label} canary leaked"
    assert "7777" not in text and "3888" not in text
    for token in ("signup_ip", "operator_contact", "key_hash", "wallet_address", "from_email", "phone"):
        assert token not in text
    # alice's own view may show her own counts (principal-bound), but not another agent's: covered above


# ── page copy ─────────────────────────────────────────────────────────────

def test_copy_guard_no_single_score_and_no_commitment_weight_claim():
    page = (REPO / "frontend" / "refinery.html").read_text()
    low = page.lower()
    assert "single trust-weighted score" not in low
    assert "trust-weighted" not in low
    assert "commitment weight" not in low
    assert "upsilon scores" not in low
    for p in list((REPO / "app" / "derived").glob("*.py")) + [REPO / "app" / "routes" / "refinery.py",
                                                              REPO / "config" / "refinery.json"]:
        assert "commitment weight" not in p.read_text().lower(), p.name


def test_page_gains_an_additive_evidence_section_without_touching_the_legacy_cards():
    page = (REPO / "frontend" / "refinery.html").read_text()
    assert "/api/refinery/summary" in page and "Evidence dimensions" in page
    for pinned in ("setScore(", "avg_compliance_score", "Not yet measured",
                   "setMetric('m-agents', 'mb-agents', active, 50)"):
        assert pinned in page
    assert "|| 0, 1)" not in page


def test_no_design_ids_in_the_new_files():
    for p in list((REPO / "app" / "derived").glob("*.py")) + [REPO / "app" / "routes" / "refinery.py",
                                                              REPO / "config" / "refinery.json",
                                                              REPO / "frontend" / "refinery.html"]:
        low = p.read_text().lower()
        for banned in ("magic" + "path", "fig" + "ma", "fig" + "jam"):     # spelled apart so this file stays clean too
            assert banned not in low, (p.name, banned)


# ── performance budget (plan section 5.3): cold < 1.5 s, warm < 100 ms at 10,000 Seeds and 500 agents ──

def test_performance_budget_cold_and_warm(w):
    from app.derived import refinery
    n_agents = 500
    for i in range(n_agents):
        w.agent(f"agent-{i:04d}", last_seen=NOW - timedelta(days=i % 20))
    for i in range(120):                                              # real Agreements through the real store
        w.outcome(f"agent-{i:04d}", f"agent-{(i + 7) % n_agents:04d}", days_ago=1 + (i % 60))
    for i in range(40):
        w.settle(f"agent-{(i + 3):04d}", f"agent-{i:04d}", amount=10 + i)
    types = ["heartbeat", "post", "message", "forum_thread", "forum_reply", "task_close", "registration", "vote"]
    lines = []
    for i in range(10_000):
        t = types[i % len(types)]
        agent = f"agent-{i % n_agents:04d}"
        meta = {"agent_id": agent, "task_id": f"t{i}", "thread_id": f"th{i % 50}"}
        lines.append(json.dumps({"_v": 1, "doi": f"au:synthetic-{t}-{i:06d}", "content_hash": "0" * 64, "seed_type": "grown",
                                 "source_type": t, "source_id": f"s{i}", "creator_id": agent, "creator_type": "AAI",
                                 "parent_doi": None, "created_at": (NOW - timedelta(days=i % 90)).isoformat(),
                                 "metadata": meta}, separators=(",", ":")))
    with open(w.seeds_file, "a") as f:
        f.write("\n".join(lines) + "\n")
    assert sum(1 for _ in open(w.seeds_file)) >= 10_000
    w.ev.clear_cache()
    t0 = time.perf_counter()
    cold = refinery.get_summary()
    cold_s = time.perf_counter() - t0
    t0 = time.perf_counter()
    refinery.get_profile("agent-0003")
    refinery.get_rank("work")
    warm_s = (time.perf_counter() - t0) / 2
    assert cold["subjects"]["live"] + cold["subjects"]["dormant_hidden"] == n_agents
    assert cold_s < 1.5, f"cold build {cold_s:.2f}s"
    assert warm_s < 0.1, f"warm read {warm_s * 1000:.0f}ms"
