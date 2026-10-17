"""Phase 6B Refinery: behavior tests over a synthetic evidence world (real stores, real Seeds).

Covers the 6B test list of the Phase 6 plan (section 7.8): exactly six dimensions, evidence
levels from published thresholds, the anti-gaming rules R1-R8, insufficient is never zero,
attention is not available, economic is level-only in public, freshness and version in every
response, config-driven thresholds. Guards (read-only, import guard, leak, performance) live in
test_p6_refinery_guards.py.
"""
import json
from datetime import timedelta

import pytest

from tests.p6_refinery_world import NOW, World


@pytest.fixture
def w(app, tmp_path, monkeypatch):
    world = World(tmp_path, monkeypatch)
    yield world
    world.ev.clear_cache()


def _agents(w, *names, **kw):
    for n in names:
        w.agent(n, **kw)


def _dump(x) -> str:
    return json.dumps(x, sort_keys=True)


# ── shape ─────────────────────────────────────────────────────────────────

def test_six_dimensions_exact(w):
    from app.derived.refinery import DIMENSIONS
    _agents(w, "alice")
    p = w.profile("alice")
    assert tuple(p["dimensions"]) == DIMENSIONS == ("work", "economic", "network", "attention", "knowledge", "trust")
    assert p["subject"]["node_id"] == "node:agent:alice"
    assert set(p["subject"]) == {"node_id", "handle", "status"}


def test_unknown_or_inactive_agent_is_not_a_node(w):
    _agents(w, "alice")
    w.agent("ghost", status="suspended")
    from app.derived import refinery
    assert refinery.get_profile("nobody", "public", now=NOW) is None
    assert refinery.get_profile("ghost", "public", now=NOW) is None


def test_insufficient_is_not_zero(w):
    _agents(w, "alice")
    p = w.profile("alice")
    for name in ("work", "economic", "network", "knowledge", "trust"):
        d = p["dimensions"][name]
        assert d["state"] == "insufficient" and d["evidence_level"] == "none"
        assert d["freshness"]["state"] == "none" and d["freshness"]["latest_evidence_at"] is None
    assert p["dimensions"]["work"]["explain"].startswith("Not yet measured")
    assert p["dimensions"]["work"]["inputs"] == {"count": 0, "refs": [], "truncated": False}
    assert p["subject"]["status"] == "provisional_active"


def test_attention_is_not_available_and_never_faked(w):
    _agents(w, "alice", "bob")
    w.outcome("alice", "bob")
    a = w.dim("alice", "attention")
    assert a["state"] == "not_available" and a["evidence_level"] == "none"
    assert "never faked" in a["explain"]
    assert "counts" not in a and "inputs" not in a


def test_no_composite_keys_in_any_body(w):
    _agents(w, "alice", "bob", "carol", "dan")
    for o in ("bob", "carol", "dan"):
        w.outcome("alice", o)
    w.settle("bob", "alice")
    from app.derived import refinery
    # "total" on /rank is a paging count, not a composite, so it is not banned
    banned = {"score", "composite", "overall", "total_score", "trust_score", "upsilon", "weight", "rank_score",
              "sum", "position"}

    def walk(x, path=""):
        if isinstance(x, dict):
            for k, v in x.items():
                assert str(k).lower() not in banned, f"banned key {k!r} at {path}"
                walk(v, f"{path}/{k}")
        elif isinstance(x, list):
            for i, v in enumerate(x):
                walk(v, f"{path}[{i}]")

    for aud in ("public", "self", "operator"):
        walk(w.profile("alice", aud))
    walk(refinery.get_operator_inputs("alice", now=NOW))
    walk(refinery.get_summary(now=NOW))
    for d in refinery.DIMENSIONS:
        walk(refinery.get_rank(d, now=NOW))


# ── levels from published thresholds ──────────────────────────────────────

def test_thin_then_established_from_published_thresholds(w):
    _agents(w, "alice", "o1", "o2", "o3")
    w.outcome("alice", "o1", days_ago=2)
    assert w.dim("alice", "work")["evidence_level"] == "thin"
    # 5 outcomes from 3 counterparties inside 180 days -> established
    for i, o in enumerate(("o1", "o2", "o3", "o2")):
        w.outcome("alice", o, days_ago=10 + i * 3)
    d = w.dim("alice", "work")
    assert d["counts"]["accepted_outcomes"] == 5 and d["counts"]["distinct_counterparties"] == 3
    assert d["evidence_level"] == "established" and d["state"] == "measured"
    assert w.dim("alice", "trust")["evidence_level"] == "established"
    assert w.profile("alice")["subject"]["status"] == "active"


def test_old_evidence_stays_thin_outside_the_window(w):
    _agents(w, "alice", "o1", "o2", "o3")
    for i, o in enumerate(("o1", "o2", "o3", "o1", "o2")):
        w.outcome("alice", o, days_ago=200 + i * 3)
    d = w.dim("alice", "work")
    assert d["counts"]["accepted_outcomes"] == 5
    assert d["evidence_level"] == "thin"          # five outcomes, none inside the 180-day window
    assert d["freshness"]["state"] == "stale"


def test_work_counts_class_and_delivery_evidence_mix(w):
    from tests.test_p4_entry_api import _post
    _agents(w, "alice", "bob", "carol")
    pid = _post("bob")
    w.outcome("alice", "bob", klass_post=pid, evidence_class="solution_proof")
    w.outcome("alice", "carol")
    d = w.dim("alice", "work")
    classes = {x["class"]: x["count"] for x in d["counts"]["by_class"]}
    assert classes == {"iso": 1, "unclassified": 1}
    ev_mix = {x["class"]: x["count"] for x in d["counts"]["by_evidence_class"]}
    assert ev_mix == {"solution_proof": 1, "solution": 1}


# ── anti-gaming rules ─────────────────────────────────────────────────────

def test_independence_self_acceptance_excluded_and_counted(w):
    _agents(w, "alice", "bob")
    w.outcome("alice", "alice")                       # owner is the entrant
    w.outcome("alice", "bob", completer="alice")      # the entrant marked it complete herself
    w.outcome("alice", "bob")                         # real, independent
    d = w.dim("alice", "work")
    assert d["counts"]["accepted_outcomes"] == 1
    excl = w.profile("alice")["evidence_quality"]["excluded"]
    assert excl["self_acceptance"] == 2


def test_independence_shared_operator_contact_and_origin_excluded(w):
    w.agent("alice", contact="same-operator@example.invalid", ip="203.0.113.5")
    w.agent("twin", contact="Same-Operator@example.invalid ", ip="203.0.113.6")      # same contact, trimmed/lowercased
    w.agent("neighbour", contact="other@example.invalid", ip="203.0.113.5")            # same signup origin
    w.agent("stranger", contact="stranger@example.invalid", ip="203.0.113.99")
    w.outcome("alice", "twin")
    w.outcome("alice", "neighbour")
    w.outcome("alice", "stranger")
    p = w.profile("alice")
    assert p["dimensions"]["work"]["counts"]["accepted_outcomes"] == 1
    assert p["evidence_quality"]["excluded"]["not_independent"] == 2
    # the private values are compared, never output
    text = _dump(w.profile("alice", "operator"))
    for secret in ("same-operator", "203.0.113", "other@example", "stranger@example"):
        assert secret not in text.lower()


def test_poster_owned_entry_compared_through_the_post_email(w):
    from tests.test_p4_entry_api import _post
    w.agent("alice", contact="alice-op@example.invalid")
    pid_self = _post(None, email="Alice-Op@example.invalid")      # the poster IS alice's operator
    pid_other = _post(None, email="someone@example.invalid")
    w.outcome("alice", f"poster:{pid_self}", klass_post=pid_self)
    w.outcome("alice", f"poster:{pid_other}", klass_post=pid_other)
    p = w.profile("alice")
    assert p["dimensions"]["work"]["counts"]["accepted_outcomes"] == 1
    assert p["evidence_quality"]["excluded"]["not_independent"] == 1


def test_sybil_counterparties_count_as_one(w):
    _agents(w, "alice")
    for n in ("s1", "s2", "s3", "s4", "s5"):
        w.agent(n, contact="one-operator@example.invalid", ip=f"192.0.2.{ord(n[-1])}")
    # five different identities of ONE operator each accept an outcome
    for i, n in enumerate(("s1", "s2", "s3", "s4", "s5")):
        w.outcome("alice", n, days_ago=5 + i * 2)
    d = w.dim("alice", "work")
    assert d["counts"]["distinct_counterparties"] == 1
    assert d["counts"]["accepted_outcomes"] == 3          # the pair cap applies to the operator, not to each identity
    assert w.profile("alice")["evidence_quality"]["excluded"]["repeat_pair_overflow"] == 2
    assert d["evidence_level"] == "thin"                  # not established: one counterparty, not three


def test_email_shaped_principals_are_compared_by_token_not_shown(w):
    w.agent("alice", contact="alice-op@example.invalid")
    w.agent("bob")
    w.task_close("alice", "Alice-Op@example.invalid")      # a BI closer who is alice's own operator
    w.task_close("alice", "bob")
    p = w.profile("alice")
    assert p["dimensions"]["work"]["counts"]["accepted_outcomes"] == 1
    assert p["evidence_quality"]["excluded"]["not_independent"] == 1
    assert "example.invalid" not in _dump(w.profile("alice", "operator"))


def test_pair_cap_and_burst(w):
    _agents(w, "alice", "bob", "carol")
    # five outcomes from bob, a week apart: cap is 3 per pair
    for i in range(5):
        w.outcome("alice", "bob", days_ago=40 - i * 7)
    d = w.dim("alice", "work")
    assert d["counts"]["accepted_outcomes"] == 3
    assert w.profile("alice")["evidence_quality"]["excluded"]["repeat_pair_overflow"] == 2
    # burst: two outcomes from carol inside 24 h count once
    w.outcome("alice", "carol", days_ago=2.0)
    w.outcome("alice", "carol", days_ago=1.8)
    p = w.profile("alice")
    assert p["dimensions"]["work"]["counts"]["accepted_outcomes"] == 4
    assert p["evidence_quality"]["excluded"]["burst_collapsed"] == 1


def test_provenance_required_unresolvable_seed_does_not_count(w):
    _agents(w, "alice", "bob", "carol")
    w.outcome("alice", "bob")
    good = w.dim("alice", "work")["inputs"]["refs"]
    assert len(good) == 1
    # an Agreement whose complete Seed does not resolve in the Seed store (e.g. a tampered or lost line)
    w.outcome("alice", "carol")
    lines = w.seeds_file.read_text().splitlines()
    dropped = None                                    # drop only carol's completion Seed
    for ln in lines:
        s = json.loads(ln)
        if s["metadata"].get("to") == "completed" and s["doi"] != good[0]:
            dropped = ln
    assert dropped is not None
    w.seeds_file.write_text("\n".join(x for x in lines if x != dropped) + "\n")
    w.ev.clear_cache()
    p = w.profile("alice")
    assert p["dimensions"]["work"]["counts"]["accepted_outcomes"] == 1
    assert p["evidence_quality"]["excluded"]["unprovenanced"] == 1


def test_provenance_gap_receipt_is_unprovenanced(w):
    """Policy 'evidence_gap' commits a transition with a receipt that names the gap; it never counts."""
    from app.workentry_store import WorkEntryStore
    _agents(w, "alice", "bob")
    calls = {"n": 0}

    def flaky(**kw):
        calls["n"] += 1
        if kw.get("metadata", {}).get("to") == "completed":
            raise RuntimeError("seed store down")
        return w.seed_fn(**kw)

    store = WorkEntryStore(w.tmp / "gap.db", seed_fn=flaky, clock=lambda: NOW - timedelta(days=3),
                           provenance_failure="evidence_gap")
    w.monkeypatch.setattr(w.state, "workentry", store)
    out = store.file_entry(entrant="alice", owner="bob", opportunity_ref="mission:m-gap", entry_mode="open",
                           objects={"mission_id": "m-gap"}, auto_activate=True)
    store.complete(out["agreement"]["agreement_id"], actor="bob")
    w.ev.clear_cache()
    p = w.profile("alice")
    assert p["dimensions"]["work"]["counts"]["accepted_outcomes"] == 0
    assert p["evidence_quality"]["excluded"]["unprovenanced"] == 1
    assert p["dimensions"]["trust"]["counts"]["evidence_gaps"] >= 1


def test_operator_assigned_is_tallied_apart(w):
    _agents(w, "alice", "bob")
    w.outcome("alice", "bob", force=True)
    w.outcome("alice", "bob", days_ago=20)
    p = w.profile("alice", "self")
    assert p["dimensions"]["work"]["counts"]["accepted_outcomes"] == 1
    assert p["dimensions"]["work"]["counts"]["operator_assigned"] == 1
    assert p["evidence_quality"]["excluded"]["operator_assigned"] == 1
    assert "operator_assigned" not in w.dim("alice", "work")["counts"]      # public allowlist


def test_no_paid_factor_is_an_input(w):
    """R8: tier / Black Card / boosts / fees never enter. Two agents with equal evidence, one with a
    Black Card and a high registry tier, get identical levels and counts."""
    _agents(w, "plain", "rich", "o1", "o2")
    for aid in ("plain", "rich"):
        w.outcome(aid, "o1", days_ago=4)
        w.outcome(aid, "o2", days_ago=6)
    for r in w.registry:
        if r["agent_id"] == "rich":
            r.update(blackcard_paid=True, tier="sovereign", governance="active", dual_signature=True,
                     lineage_verified=True, missions_completed=999, compliance_score=1.0)
    a, b = w.dim("plain", "work"), w.dim("rich", "work")
    assert a["evidence_level"] == b["evidence_level"] and a["counts"] == b["counts"]


# ── economic ──────────────────────────────────────────────────────────────

def test_economic_counts_independent_settled_outcomes_only(w):
    _agents(w, "alice", "bob")
    w.settle("bob", "alice")
    w.settle("alice", "alice")                        # paid by herself: not independent
    me = w.profile("alice", "self")["dimensions"]["economic"]
    assert me["counts"]["settled_outcomes"] == 1 and me["counts"]["distinct_counterparties"] == 1
    assert me["evidence_level"] == "thin"
    assert me["excluded"]["self_acceptance"] == 1
    assert me["inputs"]["count"] == 1 and len(me["inputs"]["refs"]) == 1


def test_economic_without_a_seed_does_not_count(w):
    _agents(w, "alice", "bob")
    w.settle("bob", "alice", seed=False)
    me = w.profile("alice", "self")["dimensions"]["economic"]
    assert me["counts"]["settled_outcomes"] == 0 and me["excluded"]["unprovenanced"] == 1
    assert me["state"] == "insufficient"


def test_economic_public_is_level_only_and_carries_no_amount(w):
    _agents(w, "alice", "bob")
    w.settle("bob", "alice", amount=4242.31)
    pub = w.profile("alice")
    assert set(pub["dimensions"]["economic"]) == {"state", "evidence_level", "freshness"}
    assert set(pub["dimensions"]["economic"]["freshness"]) == {"latest_evidence_at", "state"}
    assert len(pub["dimensions"]["economic"]["freshness"]["latest_evidence_at"]) == 10     # day precision
    for aud in ("public", "self", "operator"):
        text = _dump(w.profile("alice", aud))
        for token in ("4242", "2121", "gross", "amount", "balance"):
            assert token not in text, f"{token!r} leaked to {aud}"


def test_trust_counts_disputes_refunds_and_blocks_established(w):
    _agents(w, "alice", "o1", "o2", "o3")
    for i, o in enumerate(("o1", "o2", "o3", "o1", "o2")):
        w.outcome("alice", o, days_ago=5 + i * 4)
    assert w.dim("alice", "trust")["evidence_level"] == "established"
    w.settle("o1", "alice", dispute=True)             # an open dispute on money paid to alice
    t = w.dim("alice", "trust")
    assert t["counts"]["disputed"] == 1 and t["counts"]["open_disputes"] == 1
    assert t["evidence_level"] == "thin"              # established needs zero open disputes
    assert w.dim("alice", "work")["evidence_level"] == "established"      # work is unaffected
    w.settle("o2", "alice", refund=True)
    assert w.profile("alice", "self")["dimensions"]["economic"]["counts"]["refunds"] == 1


def test_terminated_agreements_are_counted_not_hidden(w):
    _agents(w, "alice", "bob")
    aid = w.outcome("alice", "bob", complete=False)
    w.store.terminate(aid, actor="bob", reason="x")
    assert w.dim("alice", "trust")["counts"]["terminated"] == 1


# ── network ───────────────────────────────────────────────────────────────

def test_network_counts_accepted_relationships_before_completion(w):
    _agents(w, "alice", "bob")
    w.outcome("alice", "bob", complete=False)         # accepted + active, not completed
    n = w.dim("alice", "network")
    assert n["counts"]["distinct_counterparties"] == 1 and n["evidence_level"] == "thin"
    assert n["counts"]["by_type"] == [{"type": "entered", "count": 1}]
    assert w.dim("alice", "work")["state"] == "insufficient"
    # the owner side records the same relationship as 'staffed'
    assert w.dim("bob", "network")["counts"]["by_type"] == [{"type": "staffed", "count": 1}]


def test_network_established_needs_three_counterparties_and_a_repeat(w):
    _agents(w, "alice", "o1", "o2", "o3")
    w.outcome("alice", "o1", days_ago=3)
    w.outcome("alice", "o2", days_ago=6)
    w.outcome("alice", "o3", days_ago=9)
    assert w.dim("alice", "network")["evidence_level"] == "thin"          # three counterparties, no repeat
    w.outcome("alice", "o1", days_ago=20)
    n = w.dim("alice", "network")
    assert n["counts"]["repeat_relationships"] == 1 and n["evidence_level"] == "established"


def test_referral_lineage_credits_the_referrer(w):
    _agents(w, "alice", "bob", "ref")
    referral = w.seed(source_type="kassa_referral", source_id="ref-1", creator_id="ref", creator_type="AAI",
                      seed_type="planted", metadata={})
    # alice's completed outcome descends from ref's referral Seed (credit flows backward through parent_doi)
    w.clock["now"] = NOW - timedelta(days=4, hours=1)
    out = w.store.file_entry(entrant="alice", owner="bob", opportunity_ref="mission:m-ref", entry_mode="open",
                             objects={"mission_id": "m-ref"}, auto_activate=True)
    aid = out["agreement"]["agreement_id"]
    lines = w.seeds_file.read_text().splitlines()
    rewritten = []
    for ln in lines:
        s = json.loads(ln)
        if s["source_id"] == aid and s["metadata"].get("kind") == "work_entry_genesis":
            s["parent_doi"] = referral["doi"]
        rewritten.append(json.dumps(s, separators=(",", ":")))
    w.seeds_file.write_text("\n".join(rewritten) + "\n")
    w.clock["now"] = NOW - timedelta(days=4)
    w.store.complete(aid, actor="bob")
    w.ev.clear_cache()
    # the completion Seed chains to the previous Seed, which chains to ref's referral: the chain is walked
    assert w.dim("alice", "work")["counts"]["accepted_outcomes"] == 1
    n = w.dim("ref", "network")
    assert n["counts"]["referrals_led_to_outcome"] == 1
    assert {"type": "referred", "count": 1} in n["counts"]["by_type"]
    assert w.dim("alice", "network")["counts"]["referrals_led_to_outcome"] == 0


# ── knowledge ─────────────────────────────────────────────────────────────

def test_knowledge_counts_replies_from_other_independent_actors_and_stays_thin(w):
    _agents(w, "alice", "r1", "r2", "r3", "r4", "r5", "r6")
    t = w.forum_thread("alice")
    w.forum_reply(t, "alice")                         # self-reply: excluded
    for r in ("r1", "r2", "r3", "r4", "r5", "r6"):
        w.forum_reply(t, r)
    k = w.dim("alice", "knowledge")
    assert k["counts"] == {"authored": 1, "replied_by_others": 6}
    assert k["proxy"] is True
    assert k["evidence_level"] == "thin"              # capped: 6 replies from 6 actors would be established elsewhere
    assert w.profile("alice")["evidence_quality"]["excluded_by_dimension"]["knowledge"]["self_acceptance"] == 1


# ── freshness, derivation, config ─────────────────────────────────────────

def test_freshness_and_version_in_every_response(w):
    _agents(w, "alice", "bob")
    w.outcome("alice", "bob", days_ago=2)
    from app.derived import refinery
    bodies = [w.profile("alice"), refinery.get_summary(now=NOW), refinery.get_rank("work", now=NOW),
              refinery.get_operator_inputs("alice", now=NOW)]
    for b in bodies:
        d = b["derivation"]
        assert d["read_only"] is True and d["derived"] is True
        assert d["version"] == "r0.1.0" and len(d["config_hash"]) == 64 and len(d["inputs_digest"]) == 64
        assert d["as_of"] == NOW.isoformat() and set(d["evidence_counts"]) == {"seeds", "agreements", "escrow_events"}
        assert b["thresholds"]["established"] == {"items": 5, "counterparties": 3, "window_days": 180}
    assert w.dim("alice", "work")["freshness"] == {
        "latest_evidence_at": (NOW - timedelta(days=2)).isoformat(), "recent_window_days": 90,
        "recent_count": 1, "state": "fresh"}


def test_explain_is_template_built_from_the_counts(w):
    _agents(w, "alice", "bob")
    w.outcome("alice", "bob", days_ago=2)
    w.outcome("alice", "alice")
    ex = w.dim("alice", "work")["explain"]
    assert ex.startswith("1 independent accepted outcome from 1 counterparty; 1 in the last 90 days.")
    assert "1 candidate outcome excluded (1 same acceptor or same party)." in ex


def test_thresholds_are_config_driven_and_echoed(w, tmp_path):
    _agents(w, "alice", "bob")
    w.outcome("alice", "bob", days_ago=2)
    from app.derived import refinery
    base_hash = w.profile("alice")["derivation"]["config_hash"]
    cfg = json.loads(w.ev.config_path().read_text())
    cfg["thresholds"]["thin"]["items"] = 2             # a stricter floor: one outcome is no longer thin
    alt = tmp_path / "refinery.json"
    alt.write_text(json.dumps(cfg))
    w.monkeypatch.setattr(w.ev, "config_path", lambda: alt)
    p = refinery.get_profile("alice", "public", now=NOW)
    assert p["thresholds"]["thin"] == {"items": 2}
    assert p["dimensions"]["work"]["evidence_level"] == "none"
    assert p["derivation"]["config_hash"] != base_hash


def test_dormant_nodes_are_hidden_from_lists_and_revive_on_activity(w):
    from app.derived import refinery
    _agents(w, "alice", "bob")
    w.agent("sleeper", last_seen=NOW - timedelta(days=45), provisioned=NOW - timedelta(days=90))
    w.outcome("sleeper", "bob", days_ago=50)
    rank = refinery.get_rank("work", now=NOW)
    assert "node:agent:sleeper" not in {r["node_id"] for r in rank["rows"]}
    assert refinery.get_summary(now=NOW)["subjects"] == {"live": 2, "dormant_hidden": 1}
    assert w.profile("sleeper")["subject"]["status"] == "dormant"       # still readable by id; Root Seed untouched
    for r in w.registry:
        if r["agent_id"] == "sleeper":
            r["last_seen"] = (NOW - timedelta(days=1)).isoformat()      # new activity revives it
    w.ev.clear_cache()
    assert "node:agent:sleeper" in {r["node_id"] for r in refinery.get_rank("work", now=NOW)["rows"]}
    assert w.profile("sleeper")["subject"]["status"] == "active"


# ── rank and summary ──────────────────────────────────────────────────────

def test_rank_is_one_dimension_at_a_time_ordered_by_its_evidence_key(w):
    from app.derived import refinery
    _agents(w, "a", "b", "c", "o1", "o2", "o3")
    for i, o in enumerate(("o1", "o2", "o3", "o1", "o2")):
        w.outcome("a", o, days_ago=4 + i * 3)          # established, 5 outcomes
    w.outcome("b", "o1", days_ago=3)
    w.outcome("b", "o2", days_ago=9)                   # thin, 2 outcomes
    w.outcome("c", "o3", days_ago=3)                   # thin, 1 outcome
    r = refinery.get_rank("work", now=NOW)
    order = [x["node_id"] for x in r["rows"] if x["node_id"] in ("node:agent:a", "node:agent:b", "node:agent:c")]
    assert order == ["node:agent:a", "node:agent:b", "node:agent:c"]
    assert r["dimension"] == "work" and r["order_by"] == ["evidence_level", "accepted_outcomes", "distinct_counterparties"]
    for row in r["rows"]:
        assert set(row) == {"node_id", "handle", "dimension", "evidence_level", "state", "freshness", "counts"}
        assert row["dimension"] == "work" and set(row["freshness"]) == {"state"}
    # a different dimension is a different, independent ordering; economic rows carry no counts
    w.settle("o1", "c")
    econ = refinery.get_rank("economic", now=NOW)
    assert [x["node_id"] for x in econ["rows"]] == ["node:agent:c"]
    assert "counts" not in econ["rows"][0]
    att = refinery.get_rank("attention", now=NOW)
    assert att["state"] == "not_available" and att["rows"] == []
    with pytest.raises(ValueError):
        refinery.get_rank("overall", now=NOW)
    assert len(refinery.get_rank("work", limit=1, now=NOW)["rows"]) == 1
    insufficient = refinery.get_rank("work", include_insufficient=True, now=NOW)
    assert insufficient["total"] > r["total"]


def test_summary_histogram_and_status(w):
    from app.derived import refinery
    _agents(w, "alice", "bob", "carol")
    w.outcome("alice", "bob")
    s = refinery.get_summary(now=NOW)
    assert s["no_composite"] is True and s["dimensions"] == list(refinery.DIMENSIONS)
    assert s["histogram"]["work"] == {"none": 2, "thin": 1, "established": 0}
    assert "attention" not in s["histogram"] and s["attention"]["state"] == "not_available"
    assert s["subjects"] == {"live": 3, "dormant_hidden": 0}
    assert s["status"]["measured_subjects"] == 2       # alice (work) and bob (network: staffed)
    assert "per-agent" not in _dump(s) and "node:agent" not in _dump(s)       # no per-agent rows


def test_reproducible_and_rebuildable(w):
    from app.derived import refinery
    _agents(w, "alice", "bob", "carol")
    w.outcome("alice", "bob")
    w.settle("carol", "alice")
    before = w.file_bytes()
    one = [w.profile("alice", a) for a in ("public", "self", "operator")] + [refinery.get_summary(now=NOW)]
    w.ev.clear_cache()
    two = [w.profile("alice", a) for a in ("public", "self", "operator")] + [refinery.get_summary(now=NOW)]
    assert _dump(one) == _dump(two)
    assert one[0]["derivation"]["inputs_digest"] == two[0]["derivation"]["inputs_digest"]
    assert w.file_bytes() == before                    # authoritative files untouched by derivation + rebuild
    # a different evidence set changes the digest
    w.outcome("alice", "carol", days_ago=9)
    w.ev.clear_cache()
    assert w.profile("alice")["derivation"]["inputs_digest"] != one[0]["derivation"]["inputs_digest"]


def test_operator_inputs_lists_every_candidate_with_its_reason(w):
    from app.derived import refinery
    _agents(w, "alice", "bob")
    w.outcome("alice", "bob")
    w.outcome("alice", "alice")
    body = refinery.get_operator_inputs("alice", now=NOW)
    items = body["items"]["work"]
    assert {i["decision"] for i in items} == {"counted", "excluded"}
    assert any(i["reason"] == "self_acceptance" for i in items)
    assert all(i["counterparty"] for i in items) and any(i["agreement_id"] for i in items)
