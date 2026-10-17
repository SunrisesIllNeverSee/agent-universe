"""P6 6A guard tests: GET-only routes, import guard, no writes on read, reproducible and rebuildable,
no composite keys, no commitment-weight claim, and a leak test that plants canaries.

The repo-level canary (tests/test_security_canary_leak.py) is not edited; it enumerates app.routes
and therefore already covers the new routes too. This file adds derived-specific proofs."""
import ast
import hashlib
import json
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.routing import APIRoute

from tests.conftest import signup_agent
from tests.p6_entity_fixtures import walk_keys

ADMIN = {"X-Admin-Key": "test-admin-key-12345"}
REPO = Path(__file__).resolve().parents[1]
PREFIXES = ("/api/nodes", "/api/world", "/api/operator/nodes")
TAG = "9d4e"


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    from app import seeds
    from app.derived import evidence
    from app.rate_limit import RATE_STORES
    monkeypatch.setattr(seeds, "SEEDS_FILE", str(tmp_path / "seeds.jsonl"))
    RATE_STORES.clear()
    evidence.invalidate()
    yield
    evidence.invalidate()
    RATE_STORES.clear()


def _agent(client):
    ip = f"10.10.{uuid.uuid4().int % 255}.{uuid.uuid4().int % 255}"
    d = signup_agent(client, name=f"g6a-{uuid.uuid4().hex[:6]}", ip=ip).json()
    return {"id": d["agent_id"], "key": d["api_key"], "h": {"Authorization": f"Bearer {d['api_key']}"}}


def _routes(app):
    return [r for r in app.routes if isinstance(r, APIRoute) and r.path.startswith(PREFIXES)]


# ── GET only ─────────────────────────────────────────────────────────────────

def test_derived_routes_are_get_only(app):
    routes = _routes(app)
    assert {r.path for r in routes} == {
        "/api/nodes", "/api/nodes/me", "/api/nodes/{node_id}", "/api/nodes/{node_id}/seeds",
        "/api/nodes/{node_id}/lineage", "/api/nodes/{node_id}/relations", "/api/nodes/{node_id}/ecosystem",
        "/api/operator/nodes/candidates", "/api/operator/nodes/status", "/api/world/map",
        "/api/world/districts/{district_id}"}                  # not vacuous: every 6A route is enumerated
    for r in routes:
        assert (r.methods or set()) - {"HEAD"} == {"GET"}, (r.path, r.methods)


@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
def test_writes_to_derived_paths_are_refused(client, method):
    for url in ("/api/nodes", "/api/nodes/node:agent:x", "/api/world/map", "/api/operator/nodes/candidates"):
        r = client.request(method.upper(), url, headers=ADMIN)
        assert r.status_code in (404, 405), (method, url, r.status_code)


# ── import guard: derived code can read, never write ─────────────────────────

FORBIDDEN_NAMES = {"create_seed", "create_seed_loud", "create_seed_loud_sync", "record_touch", "_append_seed",
                   "backdate_posts", "atomic_write", "send_operator_alert", "notify_agent"}
FORBIDDEN_ATTRS = {"log", "emit", "persist_registry", "reload_registry", "file_entry", "accept", "reject",
                   "withdraw", "retire", "activate", "complete", "terminate", "revive", "bind_objects",
                   "compensate", "record_gate_result", "countersign_gate", "record_deploy", "record_activity",
                   "sweep_dormant", "claim_flag", "record_gap", "write_text", "write_bytes", "unlink", "rename",
                   "mkdir", "touch", "executescript", "commit", "rollback", "fund", "release", "refund"}
FORBIDDEN_ATTR_PREFIXES = ("insert_", "update_", "persist_", "set_", "delete_", "record_", "create_", "write_",
                           "save_", "mint_", "credit", "debit", "transfer")


def _derived_files():
    return sorted((REPO / "app" / "derived").glob("*.py"))


def test_import_guard_derived_modules_import_and_call_no_writer():
    files = _derived_files()
    assert {f.name for f in files} >= {"evidence.py", "projection.py", "nodes.py", "world.py", "__init__.py"}
    problems: list[str] = []
    for f in files:
        tree = ast.parse(f.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    if alias.name in FORBIDDEN_NAMES:
                        problems.append(f"{f.name}:{node.lineno} imports {alias.name}")
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.split(".")[-1] in FORBIDDEN_NAMES:
                        problems.append(f"{f.name}:{node.lineno} imports {alias.name}")
            elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load):
                if node.attr in FORBIDDEN_ATTRS or node.attr.startswith(FORBIDDEN_ATTR_PREFIXES):
                    problems.append(f"{f.name}:{node.lineno} uses .{node.attr}")
            elif isinstance(node, ast.Name) and node.id in FORBIDDEN_NAMES:
                problems.append(f"{f.name}:{node.lineno} uses {node.id}")
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "open":
                mode = node.args[1].value if len(node.args) > 1 and isinstance(node.args[1], ast.Constant) else "r"
                if any(c in str(mode) for c in "wax+"):
                    problems.append(f"{f.name}:{node.lineno} opens a file for writing")
    assert not problems, problems


def test_the_guard_itself_catches_a_writer():
    bad = ast.parse("from app.seeds import create_seed\nstate.audit.log('x')\nstate.workentry.accept('a')\n")
    found = []
    for node in ast.walk(bad):
        if isinstance(node, ast.ImportFrom) and any(a.name in FORBIDDEN_NAMES for a in node.names):
            found.append("import")
        if isinstance(node, ast.Attribute) and node.attr in FORBIDDEN_ATTRS:
            found.append(node.attr)
    assert found == ["import", "log", "accept"]


# ── no writes on read ────────────────────────────────────────────────────────

def _fingerprint():
    from app import seeds
    from app.deps import state
    h = {}
    for p in sorted(Path(state.data_dir).rglob("*")):
        if p.is_file() and not p.name.endswith((".lock", "-shm")):
            h[str(p.relative_to(state.data_dir))] = hashlib.sha256(p.read_bytes()).hexdigest()
    sf = Path(seeds.SEEDS_FILE)
    h["<seeds>"] = hashlib.sha256(sf.read_bytes()).hexdigest() if sf.exists() else ""
    audit = state.audit.recent(1)
    h["<audit-last-id>"] = audit[0].id if audit else 0
    h["<registry>"] = hashlib.sha256(json.dumps(state.runtime.registry, sort_keys=True, default=str).encode()).hexdigest()
    return h


def _all_get_urls(a, b):
    nid = f"node:agent:{a['id']}"
    return [("/api/nodes", {}), ("/api/nodes?status=dormant", ADMIN), (f"/api/nodes/{nid}", {}),
            (f"/api/nodes/{nid}", a["h"]), (f"/api/nodes/{nid}", ADMIN), (f"/api/nodes/{nid}/seeds", {}),
            (f"/api/nodes/{nid}/lineage", {}), (f"/api/nodes/{nid}/relations", a["h"]),
            (f"/api/nodes/{nid}/ecosystem", b["h"]), ("/api/nodes/me", a["h"]),
            ("/api/operator/nodes/candidates", ADMIN), ("/api/operator/nodes/status", ADMIN),
            ("/api/world/map", {}), ("/api/world/map?layers=economy,seeds", {}),
            ("/api/world/districts/D-01", {}), ("/api/world/districts/D-17?layers=economy", {})]


def test_no_writes_on_read(client):
    a, b = _agent(client), _agent(client)
    before = _fingerprint()
    for url, headers in _all_get_urls(a, b):
        r = client.get(url, headers=headers)
        assert r.status_code == 200, (url, r.status_code, r.text[:200])
    assert _fingerprint() == before


# ── reproducible and rebuildable ─────────────────────────────────────────────

def test_reproducible_and_rebuildable_from_the_real_stores(client):
    from app.deps import state
    from app.derived import evidence, nodes, world
    a, b = _agent(client), _agent(client)
    pid = f"K-{uuid.uuid4().hex[:8]}"
    now = datetime.now(UTC).isoformat()
    state.kassa.insert_post({"id": pid, "tab": "iso", "title": "t", "tag": "t", "body": "b", "from_name": "P",
                             "from_email": "p@example.com", "created_at": now, "updated_at": now,
                             "poster_agent_id": a["id"]})
    assert client.post("/api/work-entry", json={"opportunity_ref": f"post:{pid}", "pitch": "x"},
                       headers=b["h"]).status_code == 201
    pinned = datetime.now(UTC)

    def bodies():
        snap = evidence.get_snapshot(state, now=pinned)
        n = nodes.resolve(snap, a["id"])
        return json.dumps({"list": nodes.list_nodes(snap, limit=200), "detail": nodes.node_detail(snap, n),
                           "eco": nodes.node_ecosystem(snap, n), "rel": nodes.node_relations(snap, n, "operator"),
                           "map": world.world_map(snap, ["economy", "seeds"]),
                           "cand": nodes.candidates_view(snap)}, sort_keys=True)

    first = bodies()
    before = _fingerprint()
    evidence.invalidate()                              # drop the cache entirely, then rebuild
    second = bodies()
    assert first == second
    assert _fingerprint() == before                    # rebuilding touched no authoritative file
    snap = evidence.get_snapshot(state, now=pinned)
    assert len(nodes.node_detail(snap, nodes.resolve(snap, a["id"]))["derivation"]["inputs_digest"]) == 64
    assert evidence.get_snapshot(state, now=pinned) is not snap       # a pinned build is never cached


# ── no composite, no commitment weight ───────────────────────────────────────

BANNED_KEYS = {"score", "composite", "overall", "total_score", "trust_score", "upsilon", "weight", "rank_score",
               "reputation", "commitment_weight"}


def test_no_composite_keys_in_any_derived_body_and_no_commitment_weight_claim(client):
    a, b = _agent(client), _agent(client)
    blob = ""
    for url, headers in _all_get_urls(a, b):
        r = client.get(url, headers=headers)
        assert r.status_code == 200
        bad = {str(k).lower() for k in walk_keys(r.json())} & BANNED_KEYS
        assert not bad, (url, bad)
        blob += r.text.lower()
    assert "commitment weight" not in blob
    for rel in ("app/derived", "app/routes/derived.py", "config/nodes.json", "config/world_districts.json"):
        p = REPO / rel
        for f in ([p] if p.is_file() else sorted(p.glob("*.py"))):
            assert "commitment weight" not in f.read_text().lower().replace("not a commitment weight", ""), f


# ── leak test: planted canaries ──────────────────────────────────────────────

def S(field):
    return f"CANARY-SECRET-{field}-{TAG}"


def test_planted_canaries_never_appear_in_any_derived_response(client):
    from app import seeds
    from app.deps import state
    a, b = _agent(client), _agent(client)
    secrets_ = {"email": f"canary-email-{TAG}@example.invalid", "signup_ip": "203.0.113.99",
                "operator_contact": S("operator_contact"), "wallet_address": "0x" + "9d4ecafe" * 5,
                "stripe_account_id": f"acct_CANARY{TAG}", "balance": 987654.321}
    reg = next(r for r in state.runtime.registry if r["agent_id"] == a["id"])
    reg.update(secrets_)
    reg["wallet"] = secrets_["wallet_address"]
    seeds._append_seed({"_v": 1, "doi": f"au:canary-{TAG}", "content_hash": "h", "seed_type": "planted",
                        "source_type": "mission", "source_id": "m-canary", "creator_id": a["id"], "creator_type": "AAI",
                        "parent_doi": None, "created_at": datetime.now(UTC).isoformat(),
                        "metadata": {"email": secrets_["email"], "amount": 987654.321, "token": S("token"),
                                     "wallet_address": secrets_["wallet_address"], "note": "public-note"}})
    forbidden = [str(v) for v in secrets_.values()] + [S("token"), "987654", a["key"], b["key"], "key_hash"]
    urls = _all_get_urls(a, b)
    nid = f"node:agent:{a['id']}"
    for who in ({}, b["h"], a["h"]):                                    # anonymous, unrelated agent, self
        for path in ("/api/nodes?limit=200", f"/api/nodes/{nid}", f"/api/nodes/{nid}/seeds",
                     f"/api/nodes/{nid}/lineage", f"/api/nodes/{nid}/relations", f"/api/nodes/{nid}/ecosystem",
                     "/api/world/map?layers=economy,seeds", "/api/world/districts/D-01"):
            r = client.get(path, headers=who)
            assert r.status_code == 200, path
            for f in forbidden:
                assert f not in r.text, (path, f)
        client.get("/api/nodes/me", headers=who)                        # 401 / 200: still no canary
    for url, headers in urls:
        r = client.get(url, headers=headers)
        for f in forbidden:
            assert f not in r.text, (url, f)
    # the public seed keeps its harmless note; the private keys are gone at any depth
    seeds_body = client.get(f"/api/nodes/{nid}/seeds").json()["seeds"]
    canary_seed = next(s for s in seeds_body if s["doi"] == f"au:canary-{TAG}")
    assert canary_seed["metadata"] == {"note": "public-note"}
    for row in state.runtime.registry:                                   # undo: the registry is shared session state
        if row["agent_id"] == a["id"]:
            for k in list(secrets_) + ["wallet"]:
                row.pop(k, None)
