"""P6 6A: Entity -> Entity Node -> Root Seed -> Secondary Seeds -> Relations/Flows -> Ecosystem.

Pure derivation tests over literal snapshots (pinned clock, no app, no stores)."""
import json
import time

import pytest

from app.derived import nodes
from app.derived.projection import (OPERATOR, PUBLIC, PUBLIC_ENTITY_FIELDS, PUBLIC_NODE_FIELDS,
                                    PUBLIC_RELATION_FIELDS, SELF, load_config)
from tests.p6_entity_fixtures import (NOW, agent, agreement, build, mission, reg_seed, seed, slot, ts,
                                      walk_keys)


def _node(snap, aid):
    return nodes.resolve(snap, aid)


# ── Entity is not Node; chain never compressed ───────────────────────────────

def test_entity_and_node_are_separate_objects_and_the_chain_is_named():
    snap = build(agents=[agent("a1")], seeds=[seed("au:s1", "a1")])
    body = nodes.node_detail(snap, _node(snap, "a1"))
    assert body["chain"] == ["entity", "entity_node", "root_seed", "secondary_seeds", "relations_flows", "ecosystem"]
    assert set(body["entity"]) == set(PUBLIC_ENTITY_FIELDS)
    assert set(body["node"]) <= set(PUBLIC_NODE_FIELDS)
    assert body["entity"]["entity_id"] == "entity:agent:a1" and body["node"]["node_id"] == "node:agent:a1"
    assert body["node"]["entity_id"] == body["entity"]["entity_id"]
    # the entity's name lives on the entity only; the node never restates it
    assert "canonical_name" not in body["node"] and "node_id" not in body["entity"]
    assert body["entity"]["entity_type"] == "agent"
    assert body["node"]["node_origin"] == "declared" and body["node"]["read_only"] is True
    eco = nodes.node_ecosystem(snap, _node(snap, "a1"))
    assert eco["chain"] == body["chain"] and eco["node_id"] == "node:agent:a1"


def test_pending_and_rejected_registrations_have_no_node():
    snap = build(agents=[agent("ok"), agent("p1", status="pending"), agent("r1", status="rejected")])
    assert set(nodes.graph(snap).nodes) == {"node:agent:ok"}


def test_bare_agent_id_and_node_id_both_resolve():
    snap = build(agents=[agent("a1")])
    assert nodes.resolve(snap, "a1") is nodes.resolve(snap, "node:agent:a1")
    assert nodes.resolve(snap, "nope") is None


# ── Root and Secondary Seeds ─────────────────────────────────────────────────

def test_root_is_the_registration_seed_and_secondary_excludes_noise():
    seeds = [reg_seed("a1"),
             seed("au:hb", "a1", source_type="heartbeat"), seed("au:msg", "a1", source_type="message"),
             seed("au:m1", "a1", source_type="mission"), seed("au:t1", "a1", source_type="task", days_ago=2),
             seed("au:reg2", "a1", source_type="registration", source_id="a1", days_ago=50),   # a later duplicate
             seed("au:other", "a2", source_type="mission")]
    snap = build(agents=[agent("a1"), agent("a2")], seeds=seeds)
    n = _node(snap, "a1")
    assert n["root_seed_doi"] == "au:reg-a1" and n["root_anchor"] == "present"
    assert n["secondary_seed_count"] == 2
    body = nodes.node_seeds(snap, n, kind="secondary")
    assert {s["doi"] for s in body["seeds"]} == {"au:m1", "au:t1"}
    assert all(s["role"] == "secondary" for s in body["seeds"])
    root = nodes.node_seeds(snap, n, kind="root")
    assert [s["doi"] for s in root["seeds"]] == ["au:reg-a1"] and root["seeds"][0]["role"] == "root"


def test_missing_root_is_shown_not_hidden_and_never_invented():
    snap = build(agents=[agent("a1")], seeds=[seed("au:m1", "a1")], with_registration=False)
    n = _node(snap, "a1")
    assert n["root_anchor"] == "missing" and n["root_seed_doi"] is None
    assert "root_anchor_missing" in n["exclusion_reasons"]
    assert nodes.node_seeds(snap, n, kind="root")["seeds"] == []
    assert nodes.node_detail(snap, n)["node"]["root_anchor"] == "missing"


def test_seed_projection_is_the_public_seed_allowlist():
    s = seed("au:m1", "a1", meta={"email": "leak@example.invalid", "amount": 9, "note": "ok",
                                  "wallet_address": "0xabc"})
    s["internal_note"] = "secret"
    snap = build(agents=[agent("a1")], seeds=[s])
    out = json.dumps(nodes.node_seeds(snap, _node(snap, "a1")))
    assert "leak@example.invalid" not in out and "internal_note" not in out and "0xabc" not in out
    assert '"amount"' not in out and '"note": "ok"' in out


# ── status: declared genesis, provisional -> active, dormancy ────────────────

def test_status_provisional_until_independent_completed_outcome():
    snap = build(agents=[agent("a1"), agent("a2")], seeds=[seed("au:g1", "a1")])
    assert _node(snap, "a1")["status"] == "provisional_active"
    ag = agreement("g1", "a1", "a2", "completed", ["au:g1"])
    snap = build(agents=[agent("a1"), agent("a2")], seeds=[seed("au:g1", "a1")], agreements=[ag])
    assert _node(snap, "a1")["status"] == "active" and _node(snap, "a2")["status"] == "active"


def test_force_assigned_and_self_dealt_outcomes_are_not_independent():
    forced = agreement("g1", "a1", "a2", "completed", ["au:g1"], origin="force_assign")
    selfdeal = agreement("g2", "a3", "a3", "completed", ["au:g2"])
    snap = build(agents=[agent("a1"), agent("a2"), agent("a3")],
                 seeds=[seed("au:g1", "a1"), seed("au:g2", "a3")], agreements=[forced, selfdeal])
    assert {a: _node(snap, a)["status"] for a in ("a1", "a2", "a3")} == {
        "a1": "provisional_active", "a2": "provisional_active", "a3": "provisional_active"}


def test_dormancy_is_config_driven_hides_from_live_views_and_never_touches_the_root():
    old = agent("old", last_seen_days=45)
    seeds = [seed("au:old-m", "old", days_ago=40), seed("au:new-m", "new", days_ago=1)]
    snap = build(agents=[old, agent("new")], seeds=seeds)
    n = _node(snap, "old")
    assert n["status"] == "dormant" and n["root_seed_doi"] == "au:reg-old"
    live = [x["node"]["node_id"] for x in nodes.list_nodes(snap)["nodes"]]
    assert "node:agent:old" not in live and "node:agent:new" in live
    dormant = nodes.list_nodes(snap, status="dormant")
    assert [x["node"]["node_id"] for x in dormant["nodes"]] == ["node:agent:old"]
    # the dormant Node's own page still answers (hidden, never deleted)
    assert nodes.node_detail(snap, n)["node"]["status"] == "dormant"
    # a new secondary Seed revives it; the Root Seed is unchanged
    snap2 = build(agents=[agent("old", last_seen_days=45)], seeds=seeds + [seed("au:old-m2", "old", days_ago=2)])
    n2 = _node(snap2, "old")
    assert n2["status"] != "dormant" and n2["root_seed_doi"] == "au:reg-old"


def test_dormancy_window_comes_from_config(monkeypatch):
    snap = build(agents=[agent("old", last_seen_days=45)], seeds=[seed("au:m", "old", days_ago=40)])
    assert _node(snap, "old")["status"] == "dormant"
    cfg, h = load_config("nodes.json")
    longer = {**cfg, "node_dormant_after_days": 90}
    monkeypatch.setattr(nodes, "_config", lambda: (longer, "h-longer"))
    snap_b = build(agents=[agent("old", last_seen_days=45)], seeds=[seed("au:m", "old", days_ago=40)])
    assert _node(snap_b, "old")["status"] == "provisional_active"
    assert nodes.node_detail(snap_b, _node(snap_b, "old"))["derivation"]["config_hash"] == "h-longer"


def test_suspended_agents_are_inactive_and_hidden():
    snap = build(agents=[agent("a1"), agent("s1", status="suspended"), agent("d1", status="decommissioned")])
    assert {_node(snap, a)["status"] for a in ("s1", "d1")} == {"inactive"}
    live = [x["node"]["node_id"] for x in nodes.list_nodes(snap)["nodes"]]
    assert live == ["node:agent:a1"]


# ── relations: provenance, privacy, kinds ────────────────────────────────────

def test_agreement_relations_cite_seed_provenance_and_unprovenanced_ones_are_dropped_and_counted():
    seeds = [seed("au:g1", "a1"), seed("au:g1b", "a2")]
    good = agreement("g1", "a1", "a2", "active", ["au:g1", "au:g1b"])
    dangling = agreement("g2", "a1", "a2", "active", ["au:does-not-exist"])
    none = agreement("g3", "a1", "a2", "active", [])
    snap = build(agents=[agent("a1"), agent("a2")], seeds=seeds, agreements=[good, dangling, none])
    g = nodes.graph(snap)
    assert g.relations and all(r["provenance"] for r in g.relations)
    assert all(d in snap.seed_by_doi for r in g.relations for d in r["provenance"])
    assert g.dropped["agreement_without_provenance"] == 2
    wk = [r for r in g.relations if r["relation_type"] == "worked_with"]
    assert len(wk) == 1 and wk[0]["evidence_count"] == 1 and wk[0]["economic_terms_id"] is None


def test_entered_is_private_and_worked_with_is_public_once_committed():
    seeds = [seed("au:g1", "a1"), seed("au:p1", "a1")]
    pending = agreement("g1", "a1", "a2", "pending", ["au:g1"])
    live = agreement("g2", "a1", "a3", "active", ["au:p1"])
    snap = build(agents=[agent("a1"), agent("a2"), agent("a3")], seeds=seeds, agreements=[pending, live])
    n = _node(snap, "a1")
    pub = nodes.node_relations(snap, n, PUBLIC)["relations"]
    assert [(r["relation_type"], r["target_node_id"]) for r in pub] == [("worked_with", "node:agent:a3")]
    assert all(r["relation_type"] != "entered" for r in pub)
    mine = nodes.node_relations(snap, n, SELF, "a1")["relations"]
    assert {r["relation_type"] for r in mine} == {"entered", "worked_with"}
    # another agent's SELF view of a1 is the public view
    other = nodes.node_relations(snap, n, SELF, "a2")["relations"]
    assert all(r["relation_type"] != "entered" for r in other)
    assert len(nodes.node_relations(snap, n, OPERATOR)["relations"]) >= len(mine)


def test_relation_fields_are_exactly_the_allowlist_and_money_free():
    seeds = [seed("au:g1", "a1")]
    snap = build(agents=[agent("a1"), agent("a2")], seeds=seeds,
                 agreements=[agreement("g1", "a1", "a2", "completed", ["au:g1"])])
    for r in nodes.node_relations(snap, _node(snap, "a1"))["relations"]:
        assert set(r) <= set(PUBLIC_RELATION_FIELDS)
    keys = {str(k).lower() for k in walk_keys(nodes.node_ecosystem(snap, _node(snap, "a1")))}
    assert not keys & {"amount", "fee", "balance", "price", "payout", "reward", "wallet_address", "email"}


def test_poster_owned_work_uses_an_opaque_entity_ref_without_node_fields():
    seeds = [seed("au:g1", "a1")]
    snap = build(agents=[agent("a1")], seeds=seeds,
                 agreements=[agreement("g1", "a1", "poster:K-0001", "active", ["au:g1"])])
    pub = nodes.node_relations(snap, _node(snap, "a1"))["relations"]
    assert len(pub) == 1 and pub[0]["relation_type"] == "worked_with"
    r = pub[0]
    assert r["target_node_id"] is None and r["target_entity_ref"].startswith("bi:")
    assert "K-0001" not in json.dumps(nodes.node_ecosystem(snap, _node(snap, "a1")))
    assert "poster:" not in json.dumps(pub)


def test_platform_owned_agreements_make_no_relation():
    snap = build(agents=[agent("a1")], seeds=[seed("au:g1", "a1")],
                 agreements=[agreement("g1", "a1", "platform", "active", ["au:g1"])])
    g = nodes.graph(snap)
    assert g.relations == [] and g.dropped["platform_owned_agreement"] == 1


def test_staffed_and_team_relations_from_slots_with_fill_seeds():
    seeds = [seed("au:f1", "a2", source_type="slot_fill", source_id="slot-1", seed_type="touched"),
             seed("au:f2", "a3", source_type="slot_fill", source_id="slot-2", seed_type="touched")]
    snap = build(agents=[agent("own"), agent("a2"), agent("a3")], seeds=seeds,
                 missions=[mission("m1", owner="own")],
                 slots=[slot("slot-1", "m1", "a2"), slot("slot-2", "m1", "a3"), slot("slot-3", "m1", None, status="open")])
    rels = nodes.graph(snap).relations
    kinds = sorted((r["relation_type"], r["basis"]) for r in rels)
    assert kinds == [("staffed", "slot"), ("staffed", "slot"), ("worked_with", "team")]
    team = next(r for r in rels if r["basis"] == "team")
    assert set(team["provenance"]) == {"au:f1", "au:f2"}
    eco = nodes.node_ecosystem(snap, _node(snap, "a2"))
    assert eco["teams"] == [{"team_id": "team:mission:m1", "mission_id": "m1", "label": "Mission m1",
                             "role": "primary", "member_count": 2, "status": "active"}]
    assert {x["relation_type"] for x in eco["related_nodes"]} == {"staffed", "worked_with"}


def test_slot_fill_without_a_fill_seed_is_dropped_not_guessed():
    snap = build(agents=[agent("own"), agent("a2")], missions=[mission("m1", owner="own")],
                 slots=[slot("slot-1", "m1", "a2")])
    g = nodes.graph(snap)
    assert g.relations == [] and g.dropped["slot_without_provenance"] == 1


def test_recruitment_and_lineage_relations():
    seeds = [seed("au:r1", "a1", source_type="recruitment", meta={"recruited_id": "a2", "buyer_id": "x"}),
             seed("au:doc1", "a1", source_type="document"),
             seed("au:doc2", "a2", source_type="document", parent="au:doc1"),
             seed("au:same", "a2", source_type="document", parent="au:doc2")]          # same creator: no edge
    snap = build(agents=[agent("a1"), agent("a2")], seeds=seeds)
    rels = {(r["relation_type"], r["source_node_id"], r["target_node_id"]): r for r in nodes.graph(snap).relations}
    assert ("referred", "node:agent:a1", "node:agent:a2") in rels
    built = rels[("built_on", "node:agent:a2", "node:agent:a1")]
    assert set(built["provenance"]) == {"au:doc1", "au:doc2"} and built["directed"] is True
    assert len(rels) == 2


def test_agreement_chain_seeds_do_not_create_lineage_edges():
    seeds = [seed("au:w1", "a1", source_type="work_entry_agreement"),
             seed("au:w2", "a2", source_type="work_entry_agreement", parent="au:w1")]
    snap = build(agents=[agent("a1"), agent("a2")], seeds=seeds)
    assert nodes.graph(snap).relations == []


def test_dormant_counterparties_are_hidden_from_live_relation_views():
    seeds = [seed("au:g1", "a1"), seed("au:d1", "dorm", days_ago=60)]
    snap = build(agents=[agent("a1"), agent("dorm", last_seen_days=60)], seeds=seeds,
                 agreements=[agreement("g1", "a1", "dorm", "active", ["au:g1"])])
    assert _node(snap, "dorm")["status"] == "dormant"
    assert nodes.node_relations(snap, _node(snap, "a1"))["relations"] == []
    assert nodes.node_ecosystem(snap, _node(snap, "a1"))["related_nodes"] == []
    # the dormant Node's own page keeps its edges
    assert len(nodes.node_relations(snap, _node(snap, "dorm"))["relations"]) == 1


# ── lineage ──────────────────────────────────────────────────────────────────

def test_lineage_walks_parent_doi_backward_and_empty_stays_empty():
    seeds = [seed("au:d1", "a1", source_type="document", days_ago=9),
             seed("au:d2", "a2", source_type="document", parent="au:d1", days_ago=8),
             seed("au:d3", "a2", source_type="document", parent="au:d2", days_ago=7)]
    snap = build(agents=[agent("a1"), agent("a2")], seeds=seeds)
    lin = nodes.node_lineage(snap, _node(snap, "a2"))
    assert lin["chain_count"] == 1 and lin["chains"][0]["head_doi"] == "au:d3"
    assert [s["doi"] for s in lin["chains"][0]["chain"]] == ["au:d3", "au:d2", "au:d1"]
    empty = nodes.node_lineage(snap, _node(snap, "a1"))
    assert empty["chains"] == [] and empty["chain_count"] == 0 and empty["root_seed_doi"] == "au:reg-a1"


def test_lineage_cycles_terminate():
    seeds = [seed("au:x", "a1", source_type="document", parent="au:y"),
             seed("au:y", "a1", source_type="document", parent="au:x")]
    snap = build(agents=[agent("a1")], seeds=seeds)
    assert nodes.node_lineage(snap, _node(snap, "a1"))["tips_total"] == 0   # no tip in a pure cycle


# ── ecosystem ────────────────────────────────────────────────────────────────

def test_ecosystem_flows_are_counts_and_growth_uses_the_window():
    seeds = [seed("au:m1", "a1", days_ago=2), seed("au:m2", "a1", days_ago=3, source_type="task"),
             seed("au:m3", "a1", days_ago=200, source_type="task"), seed("au:g1", "a1", days_ago=4)]
    snap = build(agents=[agent("a1"), agent("a2")], seeds=seeds,
                 agreements=[agreement("g1", "a1", "a2", "active", ["au:g1"], days_ago=4, last_days_ago=1)])
    eco = nodes.node_ecosystem(snap, _node(snap, "a1"))
    assert eco["secondary_seed_count"] == 4
    assert eco["growth_metrics"] == {"new_secondary_seeds_30d": 3, "active_relationships_30d": 1, "new_nodes_30d": 1}
    assert eco["flows"]["seed_events_by_source_type"] == {"mission": 2, "task": 2}
    assert all(isinstance(v, int) for v in eco["flows"]["seed_events_by_source_type"].values())
    assert eco["flows"]["relation_counts_by_type"] == {"worked_with": 1}
    assert eco["related_nodes"] == [{"node_id": "node:agent:a2", "relation_type": "worked_with", "direction": "mutual"}]


def test_ecosystem_signals_are_honestly_pending_until_the_refinery_exists(monkeypatch):
    snap = build(agents=[agent("a1")])
    sig = nodes.node_ecosystem(snap, _node(snap, "a1"))["signals"]
    assert sig["state"] == "pending_refinery"
    assert set(sig["dimensions"]) == {"work", "economic", "network", "attention", "knowledge", "trust"}
    assert all(v == {"state": "not_computed_here"} for v in sig["dimensions"].values())
    monkeypatch.setattr(nodes, "signal_provider", lambda s, nid: {"work": {"evidence_level": "thin"}})
    assert nodes.node_ecosystem(snap, _node(snap, "a1"))["signals"] == {"work": {"evidence_level": "thin"}}


def test_me_extras_are_self_only_and_never_in_the_public_view():
    snap = build(agents=[agent("a1")])
    n = _node(snap, "a1")
    pub = nodes.node_detail(snap, n, PUBLIC, nodes.me_extras(snap, n))["node"]
    assert not {"candidate_memberships", "dormancy", "own_relation_counts", "exclusion_reasons"} & set(pub)
    me = nodes.node_detail(snap, n, SELF, nodes.me_extras(snap, n))["node"]
    assert {"candidate_memberships", "dormancy", "own_relation_counts"} <= set(me)
    assert "exclusion_reasons" not in me
    op = nodes.node_detail(snap, n, OPERATOR)["node"]
    assert "exclusion_reasons" in op


# ── candidates: diversity and coherence, never raw counts ────────────────────

def _cluster_world(days=(40, 30, 10), opps=("post:A", "post:B", "post:C"), *, n_actors=3, extra=()):
    ids = ["c1", "c2", "c3", "c4"][:n_actors]
    pairs = list(zip(ids, ids[1:] + ids[:1]))[:max(len(ids), 1)]
    agr, seeds = [], []
    for i, ((e, o), d, opp) in enumerate(zip(pairs, days, opps)):
        seeds.append(seed(f"au:w{i}", e))
        agr.append(agreement(f"c{i}", e, o, "completed", [f"au:w{i}"], days_ago=d, last_days_ago=d - 1, opp=opp))
    return build(agents=[agent(a) for a in ids], seeds=seeds + list(extra), agreements=agr)


def test_a_coherent_cluster_becomes_an_operator_candidate_never_a_node():
    snap = _cluster_world()
    view = nodes.candidates_view(snap)
    assert view["count"] == 1
    c = view["candidates"][0]
    assert c["origin"] == "emergent-candidate" and c["is_node"] is False and c["commercial_status"] is None
    assert c["evidence"]["actors"] == 3 and c["evidence"]["distinct_opportunities"] == 3
    assert c["evidence"]["span_days"] >= 14
    # not a Node anywhere public
    assert all(not str(n["node"]["node_id"]).startswith("cand:") for n in nodes.list_nodes(snap)["nodes"])
    assert nodes.list_nodes(snap, origin="emergent-candidate")["nodes"] == []
    assert nodes.resolve(snap, c["candidate_id"]) is None
    # participating agents see their own membership, nobody else does
    me = nodes.me_extras(snap, _node(snap, "c1"))["candidate_memberships"]
    assert me == [{"candidate_id": c["candidate_id"], "member_count": 3}]


@pytest.mark.parametrize("kwargs,reason", [
    (dict(n_actors=2, days=(40, 30), opps=("post:A", "post:B")), "actors<3"),
    (dict(days=(40, 30, 10), opps=("post:A", "post:A", "post:A")), "distinct_opportunities<2"),
    (dict(days=(12, 11, 10), opps=("post:A", "post:B", "post:C")), "span<14d"),
])
def test_candidate_thresholds_reject_with_reasons(kwargs, reason):
    snap = _cluster_world(**kwargs)
    view = nodes.candidates_view(snap)
    assert view["count"] == 0
    assert any(reason in r["reasons"] for r in view["rejected_components"]), view["rejected_components"]


def test_one_thousand_meaningless_seeds_for_one_actor_make_no_candidate():
    spam = [seed(f"au:spam{i}", "solo", source_type="mission", days_ago=(i % 90) + 1) for i in range(1000)]
    snap = build(agents=[agent("solo")], seeds=spam)
    assert nodes.candidates_view(snap)["count"] == 0 and nodes.candidates_view(snap)["rejected_components"] == []
    assert _node(snap, "solo")["secondary_seed_count"] == 1000     # volume is counted, never promoted


def test_force_assigned_work_does_not_build_a_candidate():
    ids = ["c1", "c2", "c3"]
    agr = [agreement(f"c{i}", e, o, "completed", [f"au:w{i}"], days_ago=d, last_days_ago=d - 1, opp=f"post:{i}",
                     origin="force_assign")
           for i, ((e, o), d) in enumerate(zip(zip(ids, ids[1:] + ids[:1]), (40, 30, 10)))]
    snap = build(agents=[agent(a) for a in ids], seeds=[seed(f"au:w{i}", ids[i]) for i in range(3)], agreements=agr)
    assert nodes.candidates_view(snap)["count"] == 0


def test_dormant_members_never_join_a_candidate():
    assert nodes.candidates_view(_cluster_world())["count"] == 1
    # same evidence, but c3 has been silent for 60 days (its own Seeds and last_seen are old)
    ids = ["c1", "c2", "c3"]
    seeds = [seed("au:w0", "c1"), seed("au:w1", "c2"), seed("au:w2", "c3", days_ago=60)]
    agr = [agreement(f"c{i}", e, o, "completed", [f"au:w{i}"], days_ago=d, last_days_ago=d - 1, opp=f"post:{i}")
           for i, ((e, o), d) in enumerate(zip(zip(ids, ids[1:] + ids[:1]), (40, 30, 10)))]
    snap = build(agents=[agent("c1"), agent("c2"), agent("c3", last_seen_days=60)], seeds=seeds, agreements=agr)
    assert _node(snap, "c3")["status"] == "dormant"
    view = nodes.candidates_view(snap)
    assert view["count"] == 0 and all("actors<3" in r["reasons"] for r in view["rejected_components"])


# ── reproducibility, no composite, no commitment weight ──────────────────────

def _world():
    seeds = [seed("au:g1", "a1"), seed("au:g1b", "a2"), seed("au:m1", "a1", source_type="task")]
    return build(agents=[agent("a1"), agent("a2")], seeds=seeds,
                 agreements=[agreement("g1", "a1", "a2", "completed", ["au:g1", "au:g1b"])])


def _all_bodies(snap):
    n = _node(snap, "a1")
    return {"list": nodes.list_nodes(snap), "detail": nodes.node_detail(snap, n),
            "seeds": nodes.node_seeds(snap, n), "lineage": nodes.node_lineage(snap, n),
            "rel": nodes.node_relations(snap, n), "eco": nodes.node_ecosystem(snap, n),
            "cand": nodes.candidates_view(snap), "status": {k: v for k, v in nodes.status_view(snap).items()
                                                          if k != "snapshot"}}


def test_same_evidence_and_config_give_identical_bodies_and_digests():
    a, b = _all_bodies(_world()), _all_bodies(_world())      # two independent builds
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
    for body in a.values():
        d = body["derivation"]
        assert d["read_only"] is True and d["derived"] is True
        assert len(d["inputs_digest"]) == 64 and len(d["config_hash"]) == 64 and d["version"] == "n0.1.0"
    # a different input moves the digest
    other = build(agents=[agent("a1"), agent("a2")], seeds=[seed("au:g1", "a1"), seed("au:extra", "a1")])
    assert other.inputs_digest != _world().inputs_digest


def test_no_composite_or_score_keys_anywhere_in_6a_bodies():
    banned = {"score", "composite", "overall", "total_score", "trust_score", "upsilon", "weight", "rank_score",
              "rank", "reputation"}
    for name, body in _all_bodies(_world()).items():
        bad = {str(k).lower() for k in walk_keys(body)} & banned
        assert not bad, (name, bad)


def test_no_commitment_weight_claim_in_6a_output_or_config():
    blob = json.dumps(_all_bodies(_world())).lower()
    assert "commitment weight" not in blob and "commitment_weight" not in blob
    for name in ("nodes.json", "world_districts.json"):
        assert "commitment weight" not in json.dumps(load_config(name)[0]).lower()


def test_no_money_amounts_or_private_markers_in_public_bodies():
    s = seed("au:m1", "a1", meta={"amount": 12.5, "email": "x@example.invalid"})
    snap = build(agents=[agent("a1", name="bob@example.invalid")], seeds=[s])
    blob = json.dumps(_all_bodies(snap))
    assert "12.5" not in blob and "x@example.invalid" not in blob and "bob@example.invalid" not in blob
    assert nodes.node_detail(snap, _node(snap, "a1"))["entity"]["canonical_name"] == "[redacted]"


# ── paging and the perf budget ───────────────────────────────────────────────

def test_list_paging_limits_and_order():
    agents = [agent(f"a{i:03d}", last_seen_days=i % 20 + 1) for i in range(30)]
    snap = build(agents=agents)
    page1 = nodes.list_nodes(snap, limit=10, offset=0)
    page2 = nodes.list_nodes(snap, limit=10, offset=10)
    assert page1["total"] == 30 and len(page1["nodes"]) == 10 and len(page2["nodes"]) == 10
    ids = [n["node"]["node_id"] for n in page1["nodes"] + page2["nodes"]]
    assert len(set(ids)) == 20
    assert nodes.list_nodes(snap, limit=10_000)["limit"] == 200            # config cap
    assert nodes.list_nodes(snap, limit=10, offset=0) == nodes.list_nodes(snap, limit=10, offset=0)


def test_performance_budget_cold_under_1500ms_warm_under_100ms_at_10k_seeds_500_agents():
    agents = [agent(f"p{i:04d}", last_seen_days=i % 25 + 1) for i in range(500)]
    seeds = [seed(f"au:perf{i}", f"p{i % 500:04d}", source_type=("mission", "task", "forum_reply")[i % 3],
                  days_ago=(i % 60) + 1) for i in range(10_000)]
    agr = [agreement(f"pa{i}", f"p{i % 500:04d}", f"p{(i * 7 + 1) % 500:04d}", ("completed", "active")[i % 2],
                     [f"au:perf{i}"], days_ago=(i % 50) + 1) for i in range(400)]
    t0 = time.perf_counter()
    snap = build(agents=agents, seeds=seeds, agreements=agr)
    nodes.graph(snap)
    cold = (time.perf_counter() - t0) * 1000
    t1 = time.perf_counter()
    nodes.list_nodes(snap, limit=50)
    nodes.node_ecosystem(snap, _node(snap, "p0001"))
    warm = (time.perf_counter() - t1) * 1000
    assert cold < 1500, f"cold build {cold:.0f} ms"
    assert warm < 100, f"warm read {warm:.0f} ms"
