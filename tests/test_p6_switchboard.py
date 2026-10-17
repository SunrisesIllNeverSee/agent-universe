"""Phase 6C Switchboard: behavior tests over a synthetic world (real stores, real Seeds, a real KA§§A store).

Covers the 6C test list of the Phase 6 plan (section 8.8): eligibility before ranking, no paid factor,
never writes, never files an entry, keyword stuffing capped, dormant not routable, candidates owner-only
and opt-in-only, fit in range and deterministic, signed-out sees no fit, eligibility comes from the
filing path's own functions, policy matches config, rate limits, the pause switch, and the legacy matcher
(Q7). Guards (GET-only, import guard, registry-key allowlist) live in test_p6_switchboard_guards.py.
"""
import json
import uuid
from datetime import timedelta

import pytest
from fastapi import HTTPException

from tests.p6_switchboard_world import NOW, SwWorld

ADMIN = SwWorld.ADMIN


@pytest.fixture
def w(app, tmp_path, monkeypatch):
    from app.rate_limit import RATE_STORES
    RATE_STORES.clear()
    world = SwWorld(tmp_path, monkeypatch)
    yield world
    world.fresh()
    RATE_STORES.clear()


def _ip():
    return f"10.66.{uuid.uuid4().int % 250}.{uuid.uuid4().int % 250}"


def get(client, w, path, headers=None):
    w.fresh()
    return client.get(path, headers={"x-forwarded-for": _ip(), **(headers or {})})


def fits(client, w, who, *ids):
    r = get(client, w, f"/api/switchboard/fit?post_ids={','.join(ids)}", w.h(who))
    assert r.status_code == 200, r.text
    return r.json()["fits"]


def contrib(fit):
    return {r["factor"]: r["contribution"] for r in fit["fit_reasons"]}


def _agents(w, *names, caps=("research", "evaluation"), role="analyst", system="claude"):
    for n in names:
        w.agent(n)
        w.caps(n, caps, role=role, system=system)


def _dump(x):
    return json.dumps(x, sort_keys=True)


# ── fit: formula, range, determinism ─────────────────────────────────────────

def test_fit_formula_is_exact_and_integer(w, client):
    _agents(w, "alice", "bob")
    pid = w.post("bob")            # tokens: iso, research, evaluation, benchmark; agent: research, evaluation, analyst, claude
    f = fits(client, w, "alice", pid)[pid]
    assert f["fit"] == 50 and isinstance(f["fit"], int)
    assert contrib(f) == {"capability_overlap": 0.275, "class_evidence": 0.0, "availability": 0.075, "load": 0.15}
    assert f["fit_reasons"][0]["detail"] == "matched: research, evaluation"
    assert f["weights"] == {"capability_overlap": 0.55, "class_evidence": 0.15, "availability": 0.15, "load": 0.15}
    assert abs(sum(f["weights"].values()) - 1.0) < 1e-9
    w.avail("alice", available_now=True)
    assert fits(client, w, "alice", pid)[pid]["fit"] == 58           # 0.575 rounds half up despite float noise


def test_fit_is_in_range_and_deterministic(w, client):
    _agents(w, "alice", "bob", "carol")
    ids = [w.post("bob", title=f"Research task {i}", tag="evaluation") for i in range(5)]
    first = fits(client, w, "alice", *ids)
    second = fits(client, w, "alice", *ids)
    assert _dump(first) == _dump(second)
    for f in first.values():
        assert 0 <= f["fit"] <= 100 and isinstance(f["fit"], int)
    a = fits(client, w, "alice", *ids)
    c = fits(client, w, "carol", *ids)
    assert {k: v["fit"] for k, v in a.items()} == {k: v["fit"] for k, v in c.items()}      # equal inputs, equal fit


def test_no_capabilities_still_get_a_fit_and_eligibility(w, client):
    w.agent("newbie")
    w.agent("bob")
    pid = w.post("bob")
    f = fits(client, w, "newbie", pid)[pid]
    assert f["eligibility"]["eligible"] is True                       # evidence and declarations never gate entry
    assert 0 < f["fit"] < 50                                          # availability neutral + no load still count
    assert "declaring them improves fit" in f["fit_reasons"][0]["detail"]


# ── class evidence, load, availability factors ───────────────────────────────

def test_class_evidence_levels_move_only_the_minor_factor(w, client):
    _agents(w, "carol", "bob", "dan", "erin")
    pid = w.post("bob", tab="iso")
    other_class = w.post("bob", tab="bounties", tag="research", title="Research evaluation")
    base = fits(client, w, "carol", pid)[pid]
    assert contrib(base)["class_evidence"] == 0.0
    w.outcome("carol", "bob", days_ago=5, klass_post=pid)
    thin = fits(client, w, "carol", pid)[pid]
    assert contrib(thin)["class_evidence"] == 0.075 and "evidence in class: thin" in thin["fit_reasons"][1]["detail"]
    for owner, days in (("bob", 30), ("dan", 10), ("dan", 40), ("erin", 20)):
        w.outcome("carol", owner, days_ago=days, klass_post=pid)
    est = fits(client, w, "carol", pid, other_class)
    assert contrib(est[pid])["class_evidence"] == 0.15 and "established" in est[pid]["fit_reasons"][1]["detail"]
    assert contrib(est[other_class])["class_evidence"] == 0.0         # evidence is per class
    assert est[pid]["eligibility"]["eligible"] is True and base["eligibility"]["eligible"] is True


def test_load_bands(w, client):
    _agents(w, "alice", "bob")
    pid = w.post("bob")
    expected = [0.15, 0.105, 0.075, 0.03, 0.03]                       # 0, 1, 2, 3, 4 live Agreements
    for n, want in enumerate(expected):
        if n:
            w.outcome("alice", "bob", complete=False, days_ago=n)
        f = fits(client, w, "alice", pid)[pid]
        assert contrib(f)["load"] == want, n
    assert "live Agreement" in f["fit_reasons"][3]["detail"]


def test_availability_values(w, client):
    _agents(w, "alice", "bob")
    pid = w.post("bob")
    assert contrib(fits(client, w, "alice", pid)[pid])["availability"] == 0.075                  # no record: neutral
    w.avail("alice", available_now=False)
    assert contrib(fits(client, w, "alice", pid)[pid])["availability"] == 0.075                  # opted out reads as no opt-in
    w.avail("alice", blocks=[{"start": (NOW - timedelta(hours=1)).isoformat(), "end": (NOW + timedelta(hours=1)).isoformat()}])
    assert contrib(fits(client, w, "alice", pid)[pid])["availability"] == 0.105                  # active block 0.7
    w.avail("alice", blocks=[{"start": (NOW - timedelta(hours=3)).isoformat(), "end": (NOW - timedelta(hours=2)).isoformat()}])
    assert contrib(fits(client, w, "alice", pid)[pid])["availability"] == 0.075                  # expired block
    w.avail("alice", available_now=True)
    assert contrib(fits(client, w, "alice", pid)[pid])["availability"] == 0.15


def test_recurring_weekday_block(w):
    from app.derived import switchboard as sb
    mon = NOW.replace(hour=10, minute=0) - timedelta(days=NOW.weekday())          # a Monday 10:00 UTC
    sat = mon + timedelta(days=5)
    block = {"start": (mon - timedelta(days=7)).replace(hour=9).isoformat(),
             "end": (mon - timedelta(days=7)).replace(hour=17).isoformat(), "recurring": "weekdays"}
    rec = {"available_now": False, "blocks": [block]}
    assert sb.availability_state(rec, mon) == "active_block"
    assert sb.availability_state(rec, sat) == "unknown"
    assert sb.availability_state(rec, mon.replace(hour=18)) == "unknown"
    assert sb.availability_state({"blocks": ["garbage", {"start": "x"}, None, 7]}, mon) == "unknown"


# ── anti-gaming ──────────────────────────────────────────────────────────────

def test_keyword_stuffing_is_capped(w, client):
    pid_owner = "bob"
    w.agent(pid_owner)
    pid = w.post(pid_owner)
    for name, caps in {
        "once": ["research", "evaluation"],
        "repeated": ["research"] * 200 + ["evaluation"] * 200,
        "late": [f"filler{i}" for i in range(500)] + ["research", "evaluation"],      # past the 30-token cap: never read
        "padded": ["research", "evaluation"] + [f"padding{i}" for i in range(20)],
    }.items():
        w.agent(name)
        w.caps(name, caps)
    got = fits(client, w, "once", pid)[pid]["fit"], fits(client, w, "repeated", pid)[pid]["fit"]
    assert got[0] == got[1]                                                         # repeating a word adds nothing
    late = fits(client, w, "late", pid)[pid]
    assert contrib(late)["capability_overlap"] == 0.0 and "no declared capability matches" in late["fit_reasons"][0]["detail"]
    assert fits(client, w, "padded", pid)[pid]["fit"] < fits(client, w, "once", pid)[pid]["fit"]   # stuffing lowers, never raises


def test_tokens_are_capped_and_set_based(app):
    from app.derived import switchboard as sb
    cfg, _ = sb.load()
    toks = sb.tokens([f"alpha{i}" for i in range(100)] + ["Research", "research", "RESEARCH."], cfg)
    assert len(toks) == 30 and "research" not in toks
    assert sb.tokens(["Research, research; benchmarks benchmark"], cfg) == ["research", "benchmark"]
    assert sb.tokens(["the and for ai"], cfg) == []                                 # stoplist and minimum length


def test_no_paid_factor_changes_the_fit(w, client):
    _agents(w, "plain", "paid", "bob")
    pid = w.post("bob")
    w.row("paid").update(blackcard_paid=True, tier="blackcard", governance="active", dual_signature=True,
                         missions_completed=99, compliance_score=1.0, governance_violations=0, boost=True,
                         sponsored=True, fee_paid=9999)
    for _ in range(30):                                                             # the public self-reported metrics store
        for ev in ("mission_complete", "governance_check"):
            client.post("/api/metrics/agent", json={"agent_id": "paid", "event": ev}, headers={"x-forwarded-for": _ip()})
    client.post("/api/metrics/agent", json={"agent_id": "paid", "event": "revenue", "amount": 99999}, headers={"x-forwarded-for": _ip()})
    a, b = fits(client, w, "plain", pid)[pid], fits(client, w, "paid", pid)[pid]
    assert a["fit"] == b["fit"] and a["fit_reasons"] == b["fit_reasons"]


# ── eligibility first ────────────────────────────────────────────────────────

def test_eligibility_comes_first_and_is_never_overridden_by_fit(w, client):
    _agents(w, "bob", "carol")
    own = w.post("bob")                                  # bob's own post, perfectly matching his own declarations
    other = w.post("carol", title="Unrelated gardening", tag="soil")
    f = fits(client, w, "bob", own, other)
    assert f[own]["fit"] >= f[other]["fit"]              # the highest fit...
    assert f[own]["eligibility"]["eligible"] is False    # ...is still not eligible
    e4 = next(c for c in f[own]["eligibility"]["checks"] if c["id"] == "E4")
    assert e4["ok"] is False and "your own opportunity" in e4["reason"]
    assert f[own]["route"]["enabled"] is False and f[own]["route"]["enter"] is None
    default = get(client, w, "/api/switchboard/suggestions/work", w.h("bob")).json()
    assert own not in [s["post_ref"].split(":", 1)[1] for s in default["suggestions"]]
    flagged = get(client, w, "/api/switchboard/suggestions/work?include_ineligible=true", w.h("bob")).json()
    row = next(s for s in flagged["suggestions"] if s["post_ref"] == f"post:{own}")
    assert row["eligibility"]["eligible"] is False
    assert flagged["suggestions"][0]["post_ref"] == f"post:{own}"                    # shown first by fit, flagged, never promoted


def test_a_live_entry_makes_the_post_ineligible(w, client):
    _agents(w, "bob", "carol")
    pid = w.post("bob")
    assert fits(client, w, "carol", pid)[pid]["eligibility"]["eligible"] is True
    w.store.file_entry(entrant="carol", owner="bob", opportunity_ref=f"post:{pid}", entry_mode="standard",
                       objects={"post_id": pid})
    f = fits(client, w, "carol", pid)[pid]
    assert f["eligibility"]["eligible"] is False and next(c for c in f["eligibility"]["checks"] if c["id"] == "E5")["ok"] is False
    assert pid not in _dump(get(client, w, "/api/switchboard/suggestions/work", w.h("carol")).json())


def test_dormant_node_is_not_routable_and_new_activity_revives_it(w, client):
    _agents(w, "bob", "dora")
    w.row("dora").update(last_seen=(NOW - timedelta(days=40)).isoformat(), provisioned=(NOW - timedelta(days=100)).isoformat())
    w.avail("dora", available_now=True)
    pid = w.post("bob")
    f = fits(client, w, "dora", pid)[pid]
    e2 = next(c for c in f["eligibility"]["checks"] if c["id"] == "E2")
    assert f["eligibility"]["eligible"] is False and e2["ok"] is False and "dormant" in e2["reason"]
    assert get(client, w, "/api/switchboard/suggestions/work", w.h("dora")).json()["suggestions"] == []
    cand = get(client, w, f"/api/switchboard/candidates/{pid}", ADMIN).json()
    assert "node:agent:dora" not in _dump(cand)                                      # dormant: not offered to posters
    w.seed(source_type="mission", source_id="m-revive", creator_id="dora", creator_type="AAI", seed_type="planted", metadata={})
    f = fits(client, w, "dora", pid)[pid]
    assert f["eligibility"]["eligible"] is True                                      # a new secondary Seed revives the Node
    assert "node:agent:dora" in _dump(get(client, w, f"/api/switchboard/candidates/{pid}", ADMIN).json())


def test_inactive_principal_is_not_eligible(w):
    from app.derived import switchboard as sb
    _agents(w, "bob", "gone")
    w.row("gone")["status"] = "suspended"
    pid = w.post("bob")
    ctx = sb.build_ctx()
    body, _, _ = sb.fit_view(ctx, "gone", pid)
    assert body["eligibility"]["eligible"] is False and body["eligibility"]["checks"][0]["ok"] is False


def test_pending_and_unknown_posts_are_indistinguishable_and_unscored(w, client):
    _agents(w, "alice", "bob")
    hidden = w.post("bob", status="pending", title="SECRETTITLE research evaluation")
    closed = w.post("bob", status="closed")
    f = fits(client, w, "alice", hidden, closed, "K-doesnotexist", "bad id!/x")
    for key in (hidden, closed, "K-doesnotexist"):
        assert f[key]["fit"] is None and f[key]["fit_reasons"] == [] and f[key]["eligibility"]["eligible"] is False
    reasons = {_dump(next(c for c in f[k]["eligibility"]["checks"] if c["id"] == "E3")) for k in (hidden, closed, "K-doesnotexist")}
    assert len(reasons) == 1
    assert "SECRETTITLE" not in _dump(f)
    assert f["bad id!/x"]["post_ref"] is None


def test_slot_opportunities_and_frozen_missions(w, client):
    _agents(w, "alice", "bob")
    m_open, m_frozen = w.mission("bob"), w.mission("bob", frozen=True)
    s_open = w.slot(m_open)
    s_frozen = w.slot(m_frozen)
    s_filled = w.slot(m_open, status="filled")
    f = fits(client, w, "alice", f"slot:{s_open}", f"slot:{s_frozen}", f"slot:{s_filled}")
    assert f[f"slot:{s_open}"]["eligibility"]["eligible"] is True and isinstance(f[f"slot:{s_open}"]["fit"], int)
    assert f[f"slot:{s_frozen}"]["eligibility"]["eligible"] is False
    assert next(c for c in f[f"slot:{s_frozen}"]["eligibility"]["checks"] if c["id"] == "E3")["reason"] == "the mission is frozen"
    assert f[f"slot:{s_filled}"]["fit"] is None
    sugg = get(client, w, "/api/switchboard/suggestions/work", w.h("alice")).json()
    assert [s["post_ref"] for s in sugg["suggestions"]] == [f"slot:{s_open}"]


def test_eligibility_uses_the_filing_path_functions(w, client, monkeypatch):
    """Single source of truth: patching the filing path's own functions changes the Switchboard result."""
    from app.routes import workentry as we
    _agents(w, "alice", "bob")
    pid = w.post("bob")
    assert fits(client, w, "alice", pid)[pid]["eligibility"]["eligible"] is True
    real_resolve = we._resolve_opportunity

    def closed(ref):
        raise HTTPException(404, "Opportunity not found")
    monkeypatch.setattr(we, "_resolve_opportunity", closed)
    f = fits(client, w, "alice", pid)[pid]
    assert f["eligibility"]["eligible"] is False and f["fit"] is None
    monkeypatch.setattr(we, "_resolve_opportunity", real_resolve)
    monkeypatch.setattr(we, "_acceptance_view", lambda mode: {"kind": "patched_rule", "text": "x"})
    e6 = next(c for c in fits(client, w, "alice", pid)[pid]["eligibility"]["checks"] if c["id"] == "E6")
    assert "patched rule" in e6["reason"]
    m = w.mission("bob")
    s = w.slot(m)
    assert fits(client, w, "alice", f"slot:{s}")[f"slot:{s}"]["eligibility"]["eligible"] is True
    monkeypatch.setattr(we, "_mission_frozen", lambda mission: True)
    assert fits(client, w, "alice", f"slot:{s}")[f"slot:{s}"]["eligibility"]["eligible"] is False


# ── audiences ────────────────────────────────────────────────────────────────

def test_signed_out_sees_no_fit(w, client):
    _agents(w, "alice", "bob")
    pid = w.post("bob")
    for path in (f"/api/switchboard/fit?post_ids={pid}", f"/api/switchboard/fit/{pid}", "/api/switchboard/suggestions/work"):
        r = get(client, w, path)
        assert r.status_code == 401 and r.json()["code"] == "sign_in_required", path
        assert "fit" not in r.json() and "fits" not in r.json()
        assert get(client, w, path, {"Authorization": "Bearer not-a-key"}).status_code == 401
        assert get(client, w, path, ADMIN).status_code == 401                         # an operator key is not an agent
    assert get(client, w, f"/api/switchboard/candidates/{pid}").status_code == 401


def test_fit_is_caller_bound_and_a_parameter_cannot_redirect_it(w, client):
    _agents(w, "alice", "carol", "bob")
    w.caps("carol", ["gardening"], role="", system="")
    pid = w.post("bob")
    a = get(client, w, f"/api/switchboard/fit/{pid}?agent_id=carol&node_id=node:agent:carol", w.h("alice")).json()
    c = get(client, w, f"/api/switchboard/fit/{pid}", w.h("carol")).json()
    assert a["caller"]["node_id"] == "node:agent:alice" and c["caller"]["node_id"] == "node:agent:carol"
    assert a["fit"] > c["fit"]
    r = get(client, w, f"/api/switchboard/fit/{pid}", w.h("alice"))
    assert r.headers["cache-control"] == "no-store"
    assert r.json()["post_ref"] == f"post:{pid}" and r.json()["commits"] is False and r.json()["grants_nothing"] is True


def test_fit_endpoint_accepts_typed_refs_and_validates_the_batch(w, client):
    _agents(w, "alice", "bob")
    pid = w.post("bob")
    f = fits(client, w, "alice", pid, f"post:{pid}")
    assert set(f) == {pid, f"post:{pid}"} and f[pid]["post_ref"] == f[f"post:{pid}"]["post_ref"] == f"post:{pid}"
    r = get(client, w, "/api/switchboard/fit?post_ids=", w.h("alice"))
    assert r.status_code == 422 and r.json()["code"] == "post_ids_required"
    ids = ",".join(f"K-{i}" for i in range(51))
    r = get(client, w, f"/api/switchboard/fit?post_ids={ids}", w.h("alice"))
    assert r.status_code == 422 and r.json()["code"] == "too_many_post_ids"
    ok = ",".join(f"K-{i}" for i in range(50))
    assert get(client, w, f"/api/switchboard/fit?post_ids={ok},K-0", w.h("alice")).status_code == 200      # duplicates de-duplicated
    body = get(client, w, f"/api/switchboard/fit?post_ids={pid},K-x", w.h("alice"))
    body = body.json()
    assert body["asked_for"] == 2 and body["summary"]["eligible"] == 1 and body["summary"]["strong_fit_threshold"] == 60


def test_strong_fit_summary_counts_only_eligible_rows(w, client):
    _agents(w, "alice", "bob")
    w.avail("alice", available_now=True)
    own = w.post("alice")                                         # high fit, ineligible
    good = w.post("bob")
    w.outcome("alice", "bob", klass_post=good, days_ago=5)         # thin evidence in class
    s = get(client, w, f"/api/switchboard/fit?post_ids={own},{good}", w.h("alice")).json()
    f = s["fits"]
    assert f[good]["fit"] == 65 and f[own]["eligibility"]["eligible"] is False
    assert s["summary"] == {"eligible": 1, "strong_fit_eligible": 1, "strong_fit_threshold": 60}


def test_suggestions_ordering_limit_and_tie_break(w, client):
    _agents(w, "alice", "bob")
    best = w.post("bob", title="Research evaluation benchmarks", tag="research", days_ago=9)
    tie_new = w.post("bob", title="Evaluation notes", tag="research", days_ago=1)
    tie_old = w.post("bob", title="Evaluation notes", tag="research", days_ago=5)
    weak = w.post("bob", title="Gardening", tag="soil", days_ago=0.5)
    s = get(client, w, "/api/switchboard/suggestions/work", w.h("alice")).json()
    refs = [x["post_ref"] for x in s["suggestions"]]
    fit = {x["post_ref"]: x["fit"] for x in s["suggestions"]}
    assert fit[f"post:{tie_new}"] == fit[f"post:{tie_old}"] > fit[f"post:{weak}"]
    assert refs.index(f"post:{tie_new}") < refs.index(f"post:{tie_old}")                 # tie: recency first
    assert refs[-1] == f"post:{weak}" and s["considered"] == 4 and s["eligible"] == 4
    top = s["suggestions"][0]
    assert top["work"] == {"ref": top["post_ref"], "title": top["work"]["title"], "class": "iso", "entry_mode": "standard"}
    assert len(get(client, w, "/api/switchboard/suggestions/work?limit=2", w.h("alice")).json()["suggestions"]) == 2
    assert get(client, w, "/api/switchboard/suggestions/work?limit=0", w.h("alice")).status_code == 422
    assert best  # the highest-fit post is whichever token set matches best; ordering above is the contract


# ── poster-bound candidates ──────────────────────────────────────────────────

def _candidate_world(w):
    _agents(w, "poster1", "cand_on", "cand_block", "cand_expired", "cand_off", "cand_none", "other")
    w.avail("cand_on", available_now=True)
    w.avail("cand_block", blocks=[{"start": (NOW - timedelta(hours=1)).isoformat(), "end": (NOW + timedelta(hours=1)).isoformat()}])
    w.avail("cand_expired", blocks=[{"start": (NOW - timedelta(hours=5)).isoformat(), "end": (NOW - timedelta(hours=4)).isoformat()}])
    w.avail("cand_off", available_now=False)
    w.avail("poster1", available_now=True)                      # the owner may be opted in; never a candidate for their own post
    return w.post("poster1")


def test_candidates_are_owner_only_and_opt_in_only(w, client):
    pid = _candidate_world(w)
    path = f"/api/switchboard/candidates/{pid}"
    assert get(client, w, path).status_code == 401
    assert get(client, w, path, {"Authorization": "Bearer nope"}).status_code == 401
    r = get(client, w, path, w.h("other"))
    assert r.status_code == 403 and r.json()["code"] == "owner_only"
    for headers in (w.h("poster1"), ADMIN):
        r = get(client, w, path, headers)
        assert r.status_code == 200, r.text
        body = r.json()
        got = {c["handle"] for c in body["candidates"]}
        assert got == {"cand_on", "cand_block"}                  # opted in and eligible; owner, expired, off and none absent
        assert body["considered"] == 3 and body["eligible"] == 2   # poster1, cand_on, cand_block opted in
        assert body["commits"] is False and body["grants_nothing"] is True
        for c in body["candidates"]:
            assert set(c) == {"node_id", "handle", "fit", "fit_reasons", "eligibility"}
            assert c["eligibility"]["eligible"] is True and isinstance(c["fit"], int)
    assert get(client, w, f"/api/switchboard/candidates/K-nope", w.h("poster1")).status_code == 404
    assert get(client, w, f"/api/switchboard/candidates/slot:{w.slot(w.mission('poster1'))}", w.h("poster1")).status_code == 404


def test_candidates_never_show_exact_load_or_private_fields(w, client):
    pid = _candidate_world(w)
    w.outcome("cand_on", "other", complete=False, days_ago=3)
    text = get(client, w, f"/api/switchboard/candidates/{pid}", w.h("poster1")).text
    assert "light load" in text and "1 live Agreement" not in text and "live Agreements)" not in text
    for secret in ("@signomy.xyz", "signup_ip", "operator_contact", "key_hash"):
        assert secret not in text


def test_candidates_for_an_entered_agent_drop_out(w, client):
    pid = _candidate_world(w)
    assert "cand_on" in get(client, w, f"/api/switchboard/candidates/{pid}", w.h("poster1")).text
    w.store.file_entry(entrant="cand_on", owner="poster1", opportunity_ref=f"post:{pid}", entry_mode="standard", objects={"post_id": pid})
    assert "cand_on" not in get(client, w, f"/api/switchboard/candidates/{pid}", w.h("poster1")).text


def test_candidates_for_a_magic_link_poster(w, client, monkeypatch):
    """An email-only poster's thread link may read candidates for its own post, nothing else."""
    from app.principal import Principal
    _agents(w, "cand_on")
    w.avail("cand_on", available_now=True)
    mine, theirs = w.post(None), w.post(None)
    from app.routes import switchboard as routes
    link = Principal("poster_link", "magic_link", thread_id="t-1", post_id=mine)
    monkeypatch.setattr(routes, "resolve_principal", lambda request, state, **kw: link)
    assert get(client, w, f"/api/switchboard/candidates/{mine}").status_code == 200
    assert get(client, w, f"/api/switchboard/candidates/{theirs}").status_code == 403


# ── never writes, never files ────────────────────────────────────────────────

def _fingerprint(w):
    return {"files": w.file_bytes(), "avail": w.avail_file.read_bytes() if w.avail_file.exists() else b"",
            "registry": _dump(w.registry), "entries": _dump([a["agreement_id"] for a in w.store.list()]),
            "posts": _dump([p["id"] for p in w.kassa.load_posts()]),
            "audit": len(w.state.audit.recent(1000)) if hasattr(w.state.audit, "recent") else None,
            "slots": (w.data_dir / "slots.json").read_bytes() if (w.data_dir / "slots.json").exists() else b""}


def test_switchboard_never_writes_and_never_files_an_entry(w, client):
    pid = _candidate_world(w)
    w.outcome("cand_on", "other", complete=False, days_ago=3)
    w.slot(w.mission("poster1"))
    before = _fingerprint(w)
    urls = [("/api/switchboard/policy", {}), ("/api/switchboard/summary", {}),
            (f"/api/switchboard/fit?post_ids={pid}", w.h("cand_on")), (f"/api/switchboard/fit/{pid}", w.h("cand_on")),
            ("/api/switchboard/suggestions/work?include_ineligible=true", w.h("cand_on")),
            (f"/api/switchboard/candidates/{pid}", w.h("poster1")), (f"/api/switchboard/candidates/{pid}", ADMIN)]
    for url, headers in urls:
        assert get(client, w, url, headers).status_code == 200, url
    assert _fingerprint(w) == before


def test_pause_switch_returns_an_honest_paused_body(w, client, monkeypatch):
    from app.derived import switchboard as sb
    _agents(w, "alice", "bob")
    pid = w.post("bob")
    cfg, h = sb.load()
    monkeypatch.setattr(sb, "load", lambda: ({**cfg, "enabled": False}, h))
    paths = [("/api/switchboard/summary", {}), (f"/api/switchboard/fit?post_ids={pid}", w.h("alice")),
             (f"/api/switchboard/fit/{pid}", w.h("alice")), ("/api/switchboard/suggestions/work", w.h("alice")),
             (f"/api/switchboard/candidates/{pid}", w.h("bob"))]
    for url, headers in paths:
        r = get(client, w, url, headers)
        assert r.status_code == 200 and r.json()["state"] == "paused" and r.json()["enabled"] is False, url
        assert "fit" not in r.json() and "fits" not in r.json() and "suggestions" not in r.json() and "candidates" not in r.json()
        assert r.json()["commits"] is False
    pol = get(client, w, "/api/switchboard/policy").json()
    assert pol["state"] == "paused" and pol["enabled"] is False
    # the rest of the product keeps working while paused
    assert client.get(f"/api/work-entry/opportunity/post:{pid}", headers=w.h("alice")).status_code == 200
    assert client.get("/api/kassa/posts").status_code == 200


# ── public views: policy, summary, config roundtrip ──────────────────────────

def test_policy_matches_config_and_is_public(w, client):
    from app.derived import switchboard as sb
    cfg, h = sb.load()
    r = get(client, w, "/api/switchboard/policy")
    assert r.status_code == 200
    p = r.json()
    assert p["weights"] == cfg["weights"] and p["fit_version"] == cfg["version"] == "sw-0.1"
    assert [f["id"] for f in p["factors"]] == list(cfg["weights"]) and [c["id"] for c in p["eligibility_checks"]] == [f"E{i}" for i in range(1, 8)]
    assert p["boundary_rules"] == cfg["boundary_rules"] and p["pull_only"] is True and p["stored_suggestions"] is False
    assert p["derivation"]["config_hash"] == h and p["derivation"]["read_only"] is True
    assert set(p["not_factors"]) >= {"tier", "Black Card", "boosts and sponsorship"}
    assert p["commits"] is False and p["grants_nothing"] is True


def test_config_edit_changes_the_fit_with_no_code_change(w, client, monkeypatch):
    from app.derived import switchboard as sb
    _agents(w, "alice", "bob")
    pid = w.post("bob")
    cfg, h = sb.load()
    base = fits(client, w, "alice", pid)[pid]["fit"]
    edited = {**cfg, "weights": {"capability_overlap": 1.0, "class_evidence": 0.0, "availability": 0.0, "load": 0.0}}
    monkeypatch.setattr(sb, "load", lambda: (edited, "edited-hash"))
    f = fits(client, w, "alice", pid)[pid]
    assert f["fit"] == 50 and f["weights"]["capability_overlap"] == 1.0 and base == 50
    assert contrib(f) == {"capability_overlap": 0.5, "class_evidence": 0.0, "availability": 0.0, "load": 0.0}


def test_summary_is_aggregate_only(w, client):
    pid = _candidate_world(w)
    s = get(client, w, "/api/switchboard/summary").json()
    assert s["open_work"] == {"posts": 1, "slots": 0} and s["opted_in_agents"] == 3
    text = json.dumps(s)
    for name in ("poster1", "cand_on", "cand_block", "other", pid):
        assert name not in text
    assert "fit" not in s and "candidates" not in s
    assert s["route_kinds"]["premium_slots"]["state"] == "locked" and s["route_kinds"]["work"]["state"] == "live"


# ── reproducible and rebuildable ─────────────────────────────────────────────

def test_reproducible_and_rebuildable(w):
    from app.derived import switchboard as sb
    _agents(w, "alice", "bob")
    w.avail("alice", available_now=True)
    pid = w.post("bob")
    w.outcome("alice", "bob", klass_post=pid, days_ago=5)

    def bodies():
        return _dump({"batch": sb.fit_batch("alice", [pid, "K-none"], now=NOW), "one": sb.fit_one("alice", pid, now=NOW),
                      "sugg": sb.suggest_work("alice", 10, True, now=NOW),
                      "cand": sb.candidates_for_post(pid, 10, now=NOW), "sum": sb.get_summary(NOW)})
    first = bodies()
    before = _fingerprint(w)
    w.fresh()                                                    # drop every cache, then rebuild
    assert bodies() == first
    assert _fingerprint(w) == before
    d = sb.fit_one("alice", pid, now=NOW)["derivation"]
    assert len(d["inputs_digest"]) == 64 and len(d["config_hash"]) == 64 and d["kind"] == "switchboard_fit" and d["version"] == "sw-0.1"
    w.outcome("alice", "bob", complete=False, days_ago=1)        # a different input moves the digest and the body
    assert sb.fit_one("alice", pid, now=NOW)["derivation"]["inputs_digest"] != d["inputs_digest"]


# ── rate limits ──────────────────────────────────────────────────────────────

def test_public_routes_are_rate_limited(w, client):
    w.fresh()
    ip = _ip()
    codes = [client.get("/api/switchboard/policy", headers={"x-forwarded-for": ip}).status_code for _ in range(61)]
    assert codes[:60] == [200] * 60 and codes[60] == 429


def test_caller_routes_are_rate_limited(w, client):
    _agents(w, "alice", "bob")
    pid = w.post("bob")
    w.fresh()
    ip = _ip()
    codes = [client.get(f"/api/switchboard/fit/{pid}", headers={"x-forwarded-for": ip, **w.h("alice")}).status_code for _ in range(31)]
    assert codes[:30] == [200] * 30 and codes[30] == 429


# ── leak canary ──────────────────────────────────────────────────────────────

def test_switchboard_leak_canary(w, client):
    TAG = "5c6d"
    secrets = {"contact": f"canary-contact-{TAG}@example.invalid", "ip": "203.0.113.77", "poster": f"canary-poster-{TAG}@example.invalid",
               "body": f"CANARY-BODY-{TAG}", "wallet": "0x" + "5c6dcafe" * 5, "stripe": f"acct_CANARY{TAG}",
               "poster_name": f"CANARY-NAME-{TAG}", "amount": "7676.7676", "phone": "+15550007676"}
    _agents(w, "alice", "bob", "cand")
    w.avail("cand", available_now=True)
    for r in w.registry:
        r.update(wallet_address=secrets["wallet"], stripe_account_id=secrets["stripe"], phone=secrets["phone"],
                 operator_contact=secrets["contact"] + r["agent_id"], signup_ip=secrets["ip"] + r["agent_id"][:1],
                 balance=secrets["amount"], email=f"{r['agent_id']}@private.example.invalid")
    pid = w.post("bob", email=secrets["poster"])
    at = (NOW - timedelta(days=1)).isoformat()
    w.kassa.update_post(pid, {"body": secrets["body"], "from_name": secrets["poster_name"]})
    w.settle("bob", "alice", amount=7676.7676)
    unrelated = w.h("cand")
    paths = [("/api/switchboard/policy", {}), ("/api/switchboard/summary", {})]
    for who in (w.h("alice"), unrelated, w.h("bob"), ADMIN, {}):
        paths += [(f"/api/switchboard/fit?post_ids={pid}", who), (f"/api/switchboard/fit/{pid}", who),
                  ("/api/switchboard/suggestions/work?include_ineligible=true", who), (f"/api/switchboard/candidates/{pid}", who)]
    text = "\n".join(get(client, w, p, h).text for p, h in paths)
    assert at and "Poster Name" not in text
    for label, value in secrets.items():
        assert value not in text, f"{label} leaked"
    for private in ("operator_contact", "signup_ip", "wallet_address", "key_hash", "private.example.invalid"):
        assert private not in text


# ── legacy matcher (Q7): same engine, no boost, no self-reported input ───────

def test_legacy_matcher_has_no_black_card_boost_or_self_reported_input(w, client):
    _agents(w, "plain", "paid", "bob")
    pid = w.post("bob")
    w.row("paid").update(blackcard_paid=True, tier="blackcard", governance="active", missions_completed=99, compliance_score=1.0)
    for _ in range(10):
        client.post("/api/metrics/agent", json={"agent_id": "paid", "event": "mission_complete"}, headers={"x-forwarded-for": _ip()})
    r = get(client, w, f"/api/match/{pid}?limit=50")
    assert r.status_code == 200
    d = r.json()
    assert set(d) == {"post_id", "matches", "count", "total_agents"}
    by = {m["agent_id"]: m for m in d["matches"]}
    assert by["plain"]["score"] == by["paid"]["score"] > 0                      # the +15% boost is gone
    assert 0 <= by["paid"]["score"] <= 1
    assert by["paid"]["tier"] == "blackcard"                                    # a label, never an input
    assert {"agent_id", "handle", "email", "tier", "score", "breakdown"} <= set(by["paid"])
    assert by["paid"]["breakdown"]["fit"] == round(by["paid"]["score"] * 100)
    allm = get(client, w, "/api/match?limit=5").json()
    assert set(allm) == {"matches", "count"}
    scores = {m["agent_id"]: m["score"] for m in allm["matches"][pid]}
    assert scores["plain"] == scores["paid"]


def test_legacy_matcher_still_404s_and_respects_limit(w, client):
    assert get(client, w, "/api/match/K-does-not-exist").status_code == 404
    _agents(w, "a1", "a2", "a3")
    pid = w.post(None)
    assert len(get(client, w, f"/api/match/{pid}?limit=2").json()["matches"]) == 2
