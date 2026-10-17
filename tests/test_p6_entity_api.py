"""P6 6A API: /api/nodes*, /api/operator/nodes/*, /api/world/* over the real stores (shared app)."""
import json
import uuid
from datetime import UTC, datetime

import pytest

from tests.conftest import signup_agent

ADMIN = {"X-Admin-Key": "test-admin-key-12345"}


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    """Own Seed file (small, independent of the repo-level seeds.jsonl), fresh snapshot, fresh rate buckets."""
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
    ip = f"10.9.{uuid.uuid4().int % 255}.{uuid.uuid4().int % 255}"
    d = signup_agent(client, name=f"e6a-{uuid.uuid4().hex[:6]}", ip=ip).json()
    lg = client.post("/api/provision/login", json={"agent_id": d["agent_id"], "api_key": d["api_key"]},
                     headers={"x-forwarded-for": ip})
    return {"id": d["agent_id"], "key": d["api_key"], "h": {"Authorization": f"Bearer {d['api_key']}"},
            "jwt": {"Authorization": f"Bearer {lg.json()['token']}"}}


def _post(owner_agent_id=None):
    from app.deps import state
    pid = f"K-{uuid.uuid4().hex[:8]}"
    now = datetime.now(UTC).isoformat()
    state.kassa.insert_post({"id": pid, "tab": "iso", "title": f"Post {pid}", "tag": "t", "body": "b",
                             "from_name": "P", "from_email": "poster@example.com", "created_at": now,
                             "updated_at": now, "poster_agent_id": owner_agent_id})
    return pid


def _nid(a):
    return f"node:agent:{a['id']}"


def _fresh():
    from app.derived import evidence
    evidence.invalidate()


# ── public reads ─────────────────────────────────────────────────────────────

def test_every_public_route_answers_for_a_fresh_agent(client):
    a = _agent(client)
    r = client.get("/api/nodes?limit=200")
    assert r.status_code == 200
    body = r.json()
    assert _nid(a) in [n["node"]["node_id"] for n in body["nodes"]]
    assert body["derivation"]["kind"] == "node_list" and body["chain"][0] == "entity"
    d = client.get(f"/api/nodes/{_nid(a)}")
    assert d.status_code == 200
    dj = d.json()
    assert dj["entity"]["entity_id"] == f"entity:agent:{a['id']}" and dj["node"]["node_id"] == _nid(a)
    assert dj["node"]["root_anchor"] == "present" and dj["node"]["root_seed_doi"]
    # the bare agent id is accepted too and resolves to the same Node
    assert client.get(f"/api/nodes/{a['id']}").json()["node"]["node_id"] == _nid(a)
    for sub in ("seeds", "lineage", "relations", "ecosystem"):
        rr = client.get(f"/api/nodes/{_nid(a)}/{sub}")
        assert rr.status_code == 200, (sub, rr.text)
        assert rr.json()["derivation"]["read_only"] is True
    seeds = client.get(f"/api/nodes/{_nid(a)}/seeds?kind=root").json()
    assert [s["doi"] for s in seeds["seeds"]] == [dj["node"]["root_seed_doi"]] and seeds["seeds"][0]["role"] == "root"
    assert client.get("/api/world/map").status_code == 200
    assert client.get("/api/world/districts/D-01").status_code == 200


def test_unknown_node_district_layer_and_bad_params(client):
    assert client.get("/api/nodes/node:agent:nobody").status_code == 404
    assert client.get("/api/nodes/node:agent:nobody/ecosystem").status_code == 404
    assert client.get("/api/world/districts/D-99").status_code == 404
    assert client.get("/api/world/map?layers=bogus").status_code == 400
    assert client.get("/api/nodes?status=bogus").status_code == 400
    assert client.get("/api/nodes?limit=0").status_code == 422
    assert client.get("/api/nodes/x/seeds?kind=bogus").status_code == 422


def test_public_node_body_has_only_allowlisted_fields_and_no_credentials(client):
    from app.derived.projection import PUBLIC_ENTITY_FIELDS, PUBLIC_NODE_FIELDS
    a = _agent(client)
    blob = ""
    for url in (f"/api/nodes/{_nid(a)}", f"/api/nodes/{_nid(a)}/seeds", f"/api/nodes/{_nid(a)}/relations",
                f"/api/nodes/{_nid(a)}/ecosystem", f"/api/nodes/{_nid(a)}/lineage", "/api/nodes?limit=200"):
        r = client.get(url)
        assert r.status_code == 200
        blob += r.text
    body = client.get(f"/api/nodes/{_nid(a)}").json()
    assert set(body["entity"]) <= set(PUBLIC_ENTITY_FIELDS) and set(body["node"]) <= set(PUBLIC_NODE_FIELDS)
    for secret in (a["key"], "key_hash", "signup_ip", "operator_contact", "wallet_address"):
        assert secret not in blob


def test_dormant_and_inactive_listing_is_for_the_node_itself_or_an_operator(client):
    a, b = _agent(client), _agent(client)
    assert client.get("/api/nodes?status=dormant").status_code == 403
    mine = client.get("/api/nodes?status=dormant", headers=a["h"])
    assert mine.status_code == 200 and mine.json()["nodes"] == []           # a is not dormant: self sees only own
    assert client.get("/api/nodes?status=dormant", headers=ADMIN).status_code == 200
    # an invalid credential never elevates and never breaks a public read
    assert client.get("/api/nodes", headers={"Authorization": "Bearer nope"}).status_code == 200
    assert client.get("/api/nodes?status=dormant", headers={"Authorization": "Bearer nope"}).status_code == 403
    # the emergent origin lists nothing publicly
    r = client.get("/api/nodes?origin=emergent-candidate")
    assert r.status_code == 200 and r.json()["nodes"] == [] and "never public" in r.json()["note"]
    del b


# ── caller-bound /me ─────────────────────────────────────────────────────────

def test_me_is_principal_bound(client):
    a, b = _agent(client), _agent(client)
    assert client.get("/api/nodes/me").status_code == 401
    assert client.get("/api/nodes/me", headers=ADMIN).status_code == 401            # admin is not an agent principal
    assert client.get("/api/nodes/me", headers={"Authorization": "Bearer nope"}).status_code == 401
    me = client.get("/api/nodes/me", headers=a["h"])
    assert me.status_code == 200 and me.json()["node"]["node_id"] == _nid(a)
    assert {"candidate_memberships", "dormancy", "own_relation_counts"} <= set(me.json()["node"])
    via_jwt = client.get("/api/nodes/me", headers=a["jwt"])
    assert via_jwt.status_code == 200 and via_jwt.json()["node"]["node_id"] == _nid(a)
    # b asking for a's Node gets the public view (no self extras, no operator reasons)
    seen_by_b = client.get(f"/api/nodes/{_nid(a)}", headers=b["h"]).json()["node"]
    assert not {"candidate_memberships", "dormancy", "own_relation_counts", "exclusion_reasons"} & set(seen_by_b)
    # an agent reading its own Node through the id route gets its extras
    own = client.get(f"/api/nodes/{_nid(a)}", headers=a["h"]).json()["node"]
    assert "dormancy" in own and "exclusion_reasons" not in own
    # the operator sees reasons
    assert "exclusion_reasons" in client.get(f"/api/nodes/{_nid(a)}", headers=ADMIN).json()["node"]


# ── operator ─────────────────────────────────────────────────────────────────

def test_operator_routes_need_the_admin_key(client):
    a = _agent(client)
    for url in ("/api/operator/nodes/candidates", "/api/operator/nodes/status"):
        assert client.get(url).status_code == 403
        assert client.get(url, headers=a["h"]).status_code == 403
        assert client.get(url, headers=ADMIN).status_code == 200
    st = client.get("/api/operator/nodes/status", headers=ADMIN).json()
    assert st["nodes"] >= 1 and "snapshot" in st and st["derivation"]["kind"] == "node_status"
    cand = client.get("/api/operator/nodes/candidates", headers=ADMIN).json()
    assert cand["note"].startswith("emergent candidates are projections") and cand["count"] >= 0


# ── relations from real flows ────────────────────────────────────────────────

def _rels(client, who, headers=None):
    return client.get(f"/api/nodes/{_nid(who)}/relations", headers=headers or {}).json()["relations"]


def test_standard_entry_flow_entered_is_private_and_a_commitment_is_public_with_seed_proof(client):
    owner, ent, stranger = _agent(client), _agent(client), _agent(client)
    pid = _post(owner["id"])
    filed = client.post("/api/work-entry", json={"opportunity_ref": f"post:{pid}", "pitch": "I can"}, headers=ent["h"])
    assert filed.status_code == 201, filed.text
    aid = filed.json()["agreement"]["agreement_id"]
    _fresh()
    # pending: only the entry history exists, and only its parties (self) and the operator see it
    assert _rels(client, ent) == [] and _rels(client, owner) == []
    mine = _rels(client, ent, ent["h"])
    assert [r["relation_type"] for r in mine] == ["entered"] and mine[0]["target_node_id"] == _nid(owner)
    assert _rels(client, ent, stranger["h"]) == []
    assert [r["relation_type"] for r in _rels(client, ent, ADMIN)] == ["entered"]
    # accept -> a commitment: worked_with becomes public on both Nodes
    assert client.post(f"/api/work-entry/{aid}/accept", headers=owner["h"]).status_code == 200
    _fresh()
    pub = _rels(client, ent)
    assert [r["relation_type"] for r in pub] == ["worked_with"]
    r = pub[0]
    assert r["basis"] == "agreement_commitment" and r["directed"] is False and r["economic_terms_id"] is None
    assert {r["source_node_id"], r["target_node_id"]} == {_nid(ent), _nid(owner)}
    assert [x["relation_type"] for x in _rels(client, owner)] == ["worked_with"]
    # every provenance ref is a real public Seed
    assert r["provenance"] and all(client.get(f"/api/seeds/{d}").status_code == 200 for d in r["provenance"])
    eco = client.get(f"/api/nodes/{_nid(ent)}/ecosystem").json()
    assert eco["related_nodes"] == [{"node_id": _nid(owner), "relation_type": "worked_with", "direction": "mutual"}]
    assert eco["flows"]["relation_counts_by_type"] == {"worked_with": 1}
    # the entrant's own view adds the private history
    me_eco = client.get(f"/api/nodes/{_nid(ent)}/ecosystem", headers=ent["h"]).json()
    assert me_eco["flows"]["relation_counts_by_type"] == {"entered": 1, "worked_with": 1}


def test_slot_fill_makes_staffed_and_team_provenance(client):
    owner, e1, e2 = _agent(client), _agent(client), _agent(client)
    created = client.post("/api/slots/create", headers=owner["h"],
                          json={"label": "TeamX", "positions": [{"row": 0, "col": 0}, {"row": 0, "col": 1}],
                                "roles": ["primary", "support"]})
    assert created.status_code == 200, created.text
    s1, s2 = created.json()["slots"]
    for who, s in ((e1, s1), (e2, s2)):
        f = client.post("/api/slots/fill", headers=who["h"], json={"slot_id": s["id"], "agent_id": who["id"]})
        assert f.status_code == 200, f.text
    _fresh()
    rels = _rels(client, e1)
    kinds = sorted((r["relation_type"], r["basis"]) for r in rels)
    assert ("staffed", "slot") in kinds and ("worked_with", "team") in kinds
    team = next(r for r in rels if r["basis"] == "team")
    assert {team["source_node_id"], team["target_node_id"]} == {_nid(e1), _nid(e2)} and len(team["provenance"]) == 2
    eco = client.get(f"/api/nodes/{_nid(e1)}/ecosystem").json()
    assert [t["role"] for t in eco["teams"]] == ["primary"] and eco["teams"][0]["member_count"] == 2
    owner_rels = _rels(client, owner)
    assert any(r["relation_type"] == "staffed" and r["source_node_id"] == _nid(owner) for r in owner_rels)


# ── world over the real stores ───────────────────────────────────────────────

def test_world_map_over_real_stores_and_layer_switch(client):
    _agent(client)
    body = client.get("/api/world/map").json()
    assert len(body["tiles"]) == 100 and len(body["districts"]) == 5
    assert body["summary"]["agents"] >= 1 and body["summary"]["nodes_live"] >= 1
    assert all("economy" not in d["layers"] for d in body["districts"])
    eco = client.get("/api/world/map?layers=economy,seeds").json()
    assert next(d for d in eco["districts"] if d["id"] == "D-17")["layers"]["economy"]["suppressed"] is True
    det = client.get("/api/world/districts/d-17").json()
    assert det["district"]["label"] == "Exchange" and det["derivation"]["kind"] == "world_district"


# ── rate limits ──────────────────────────────────────────────────────────────

def test_public_derived_reads_are_rate_limited_per_client(client):
    ip = {"x-forwarded-for": f"198.18.{uuid.uuid4().int % 250}.{uuid.uuid4().int % 250}"}
    codes = [client.get("/api/nodes/node:agent:probe", headers=ip).status_code for _ in range(62)]
    assert codes[:60] == [404] * 60 and set(codes[60:]) == {429}
    other = {"x-forwarded-for": "198.18.9.9"}
    assert client.get("/api/nodes/node:agent:probe", headers=other).status_code == 404


def test_caller_bound_reads_have_the_tighter_limit(client):
    a = _agent(client)
    ip = {"x-forwarded-for": f"198.19.{uuid.uuid4().int % 250}.{uuid.uuid4().int % 250}"}
    codes = [client.get("/api/nodes/me", headers={**a["h"], **ip}).status_code for _ in range(32)]
    assert codes[:30] == [200] * 30 and set(codes[30:]) == {429}


def test_snapshot_build_over_10k_real_seed_lines_stays_inside_the_budget(client, monkeypatch, tmp_path):
    import time
    from app import seeds
    from app.deps import state
    from app.derived import evidence
    path = tmp_path / "big-seeds.jsonl"
    reg = [r["agent_id"] for r in state.runtime.registry if r.get("type") == "agent"] or ["agent-x"]
    with open(path, "w") as f:
        for i in range(10_000):
            f.write(json.dumps({"_v": 1, "doi": f"au:big{i}", "content_hash": "h", "seed_type": "planted",
                                "source_type": ("mission", "task", "forum_reply")[i % 3], "source_id": f"s{i}",
                                "creator_id": reg[i % len(reg)], "creator_type": "AAI", "parent_doi": None,
                                "created_at": datetime.now(UTC).isoformat(), "metadata": {}}) + "\n")
    monkeypatch.setattr(seeds, "SEEDS_FILE", str(path))
    evidence.invalidate()
    t0 = time.perf_counter()
    first = client.get("/api/world/map")
    cold = (time.perf_counter() - t0) * 1000
    t1 = time.perf_counter()
    second = client.get("/api/world/map")
    warm = (time.perf_counter() - t1) * 1000
    assert first.status_code == second.status_code == 200
    assert first.json()["summary"]["seeds"] == 10_000
    assert cold < 1500, f"cold {cold:.0f} ms"
    assert warm < 100, f"warm {warm:.0f} ms"


# ── cache behaviour ──────────────────────────────────────────────────────────

def test_snapshot_follows_new_evidence_by_stamp_without_manual_invalidation(client):
    a = _agent(client)
    ids = [n["node"]["node_id"] for n in client.get("/api/nodes?limit=200").json()["nodes"]]
    assert _nid(a) in ids
    b = _agent(client)                       # new registry row and a new registration Seed: the stamp moves
    ids = [n["node"]["node_id"] for n in client.get("/api/nodes?limit=200").json()["nodes"]]
    assert _nid(b) in ids


def test_snapshot_ttl_ceiling_forces_a_rebuild(client, monkeypatch):
    from app.derived import evidence
    _agent(client)
    client.get("/api/world/map")
    first = evidence._cache["snap"]
    assert evidence.get_snapshot(__import__("app.deps", fromlist=["state"]).state) is first      # warm: same object
    monkeypatch.setattr(evidence, "SNAPSHOT_TTL_S", 0.0)
    assert evidence.get_snapshot(__import__("app.deps", fromlist=["state"]).state) is not first
