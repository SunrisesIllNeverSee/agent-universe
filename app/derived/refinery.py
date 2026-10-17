"""Phase 6B Refinery: explainable, read-only evidence levels over authoritative evidence.

Subject = a declared Node, ``node:agent:<agent_id>`` (6A derives these virtually; the id is
deterministic from the agent id, so nothing is stored). Output = six separate dimensions, each
an ordinal evidence level with the counts, thresholds, freshness, plain-language reason and
cited inputs behind it. There is NO composite, no sum, no weight and no scale anywhere.

Inputs are authoritative stores only (see evidence.py). The public, self-reported
``/api/metrics/*`` store, heartbeats, registrations, messages and every ``touched`` Seed are
never read (rule R5). Tier, Black Card, boosts and fees are never inputs (R8).

Rules (deterministic; every exclusion is counted and named, never hidden):
  R1 independence      acceptor == entrant, owner == entrant, or the two share an operator contact
                       or signup origin: excluded. Private fields are compared, never output.
  R2 pair cap          at most ``pair_cap`` outcomes per counterparty pair count toward a level.
  R3 burst             outcomes with the same counterparty inside ``burst_hours`` count once.
  R4 provenance        only evidence whose Seed DOI resolves in the Seed store counts.
  R5 source exclusion  volume sources and the self-reported metrics store never count.
  R6 evidence floor    below ``thin`` the state is ``insufficient`` (shown as "Not yet measured").
  R7 operator-assigned force-assigned Agreements are tallied apart and are not independent acceptance.
  R8 no paid factor    tier / Black Card / boosts / fees are not inputs.

This module imports no writer (the guard test scans it). It makes no claim about how commitments
are weighted: that semantics is owner-gated (kernel gate U1/U9). Levels here are evidence tags only.
"""
from __future__ import annotations

import hashlib
import json
import threading
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from app.derived import refinery_evidence as ev
from app.derived import refinery_projection as proj

DIMENSIONS = ("work", "economic", "network", "attention", "knowledge", "trust")
LEVEL_RANK = {"none": 0, "thin": 1, "established": 2}
REASONS = ("operator_assigned", "self_acceptance", "not_independent", "unprovenanced",
           "burst_collapsed", "repeat_pair_overflow")
REASON_TEXT = {
    "operator_assigned": "operator-assigned",
    "self_acceptance": "same acceptor or same party",
    "not_independent": "shared operator or origin",
    "unprovenanced": "no resolvable Seed",
    "burst_collapsed": "same counterparty within the burst window",
    "repeat_pair_overflow": "over the per-pair cap",
}
NODE_PREFIX = "node:agent:"
_DELEGATES = ("operator:", "poster-link:")

# ── config ────────────────────────────────────────────────────────────────

_CFG_LOCK = threading.Lock()
_CFG: dict[str, Any] = {"stamp": None, "cfg": None, "hash": None}


def load_config() -> tuple[dict, str]:
    """Config + sha256 of the file bytes. Re-read when the file changes (config edit = no code change)."""
    path = ev.config_path()
    with _CFG_LOCK:
        stamp = ev._stat(path)
        if _CFG["cfg"] is None or _CFG["stamp"] != stamp:
            raw = path.read_bytes()
            _CFG.update(stamp=stamp, cfg=json.loads(raw), hash=hashlib.sha256(raw).hexdigest())
        return _CFG["cfg"], _CFG["hash"]


# ── items and rules ───────────────────────────────────────────────────────

@dataclass
class Item:
    kind: str
    ref: str
    subject: str
    counterparty: str
    at: str
    doi: str | None
    klass: str | None = None
    evidence_class: str | None = None
    agreement_id: str | None = None
    receipt_id: str | None = None
    relation_type: str | None = None
    self_flag: bool = False
    operator_assigned: bool = False
    anchored: bool = False
    decision: str = "counted"
    reason: str | None = None


def node_id_for(agent_id: str) -> str:
    return NODE_PREFIX + agent_id


def agent_id_of(node_ref: str) -> str:
    """Accepts ``node:agent:<id>`` (canonical) or a bare agent id."""
    return node_ref[len(NODE_PREFIX):] if node_ref.startswith(NODE_PREFIX) else node_ref


def _groups(snap: ev.EvidenceSnapshot, who: str) -> frozenset:
    if who in snap.agents:
        return snap.agents[who]["_groups"]
    if who in snap.poster_groups:
        return frozenset({snap.poster_groups[who]})
    if "@" in who:       # an email-shaped principal (BI closer or poster): compared by one-way token, never shown
        return frozenset({ev.group_token("oc", who)})
    return frozenset()


def _shared(snap: ev.EvidenceSnapshot, a: str, b: str) -> bool:
    ga, gb = _groups(snap, a), _groups(snap, b)
    return bool(ga and gb and (ga & gb))


def _cluster_roots(snap: ev.EvidenceSnapshot, cps: set[str]) -> dict[str, str]:
    """Merge counterparties that share an operator contact or origin (a Sybil operator with several
    identities is ONE counterparty). Returns counterparty -> cluster root."""
    parent = {c: c for c in cps}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    owner: dict[str, str] = {}
    for c in sorted(cps):
        for t in _groups(snap, c):
            if t in owner:
                parent[find(c)] = find(owner[t])
            else:
                owner[t] = c
    return {c: find(c) for c in cps}


def _clusters(snap: ev.EvidenceSnapshot, cps: set[str]) -> int:
    """Distinct counterparties after merging identities of one operator."""
    return len(set(_cluster_roots(snap, cps).values()))


def apply_rules(items: list[Item], snap: ev.EvidenceSnapshot) -> list[Item]:
    """Decide every item (R1-R4, R7). Returns the counted items; mutates ``decision``/``reason``."""
    cfg = snap.config
    pair_cap = int(cfg.get("pair_cap", 3))
    burst = timedelta(hours=float(cfg.get("burst_hours", 24)))
    bucket_start: dict[str, datetime | None] = {}
    per_cp: dict[str, int] = {}
    counted: list[Item] = []
    roots = _cluster_roots(snap, {i.counterparty for i in items})
    for it in sorted(items, key=lambda i: (i.at or "", i.ref)):
        cp = roots[it.counterparty]        # R2/R3 are per counterparty CLUSTER, so extra identities add nothing
        t = ev.parse_ts(it.at)
        if it.operator_assigned:
            reason = "operator_assigned"
        elif it.self_flag or it.counterparty == it.subject:
            reason = "self_acceptance"
        elif _shared(snap, it.subject, it.counterparty):
            reason = "not_independent"
        elif not it.doi or it.doi not in snap.seeds_by_doi:
            reason = "unprovenanced"
        elif cp in bucket_start and bucket_start[cp] is not None and t is not None and t - bucket_start[cp] < burst:
            reason = "burst_collapsed"
        elif per_cp.get(cp, 0) >= pair_cap:
            reason = "repeat_pair_overflow"
        else:
            reason = None
        if reason:
            it.decision, it.reason = "excluded", reason
            continue
        it.decision, it.reason = "counted", None
        bucket_start[cp] = t
        per_cp[cp] = per_cp.get(cp, 0) + 1
        counted.append(it)
    return counted


def _excluded_counts(items: list[Item]) -> dict[str, int]:
    out = {r: 0 for r in REASONS}
    for it in items:
        if it.reason:
            out[it.reason] += 1
    return out


# ── evidence collection ───────────────────────────────────────────────────

def _effective(actor: str | None, acting_for: str | None) -> str | None:
    if actor and actor.startswith(_DELEGATES):
        return acting_for or None
    return actor


def _subjects(snap: ev.EvidenceSnapshot) -> set[str]:
    return {aid for aid, a in snap.agents.items() if a.get("status") == "active"}


def _work_items(snap: ev.EvidenceSnapshot, subjects: set[str]) -> dict[str, list[Item]]:
    out: dict[str, list[Item]] = {s: [] for s in subjects}
    for a in snap.agreements:
        c = a.get("complete")
        if a.get("state") != "completed" or not c or a["entrant"] not in subjects:
            continue
        eff = _effective(c.get("actor"), c.get("acting_for"))
        out[a["entrant"]].append(Item(
            kind="agreement", ref=a["agreement_id"], subject=a["entrant"], counterparty=a["owner"] or "unknown",
            at=c.get("at") or "", doi=None if c.get("gap_id") else c.get("seed_doi"),
            klass=a.get("kassa_class") or "unclassified",
            evidence_class=a.get("delivery_evidence_class") or "solution",
            agreement_id=a["agreement_id"], receipt_id=c.get("receipt_id"),
            self_flag=(eff == a["entrant"]) or (a["owner"] == a["entrant"]),
            operator_assigned=a.get("origin") == "force_assign",
            anchored=(c.get("anchor") == "anchored")))
    for s in snap.seeds_by_type.get("task_close", []):
        md = s.get("metadata") or {}
        agent = md.get("agent_id")
        if agent not in subjects:
            continue
        closer = s.get("creator_id") or "unknown"
        out[agent].append(Item(
            kind="task", ref=str(md.get("task_id") or s.get("source_id")), subject=agent, counterparty=closer,
            at=s.get("created_at") or "", doi=s.get("doi"), klass="task", self_flag=(closer == agent)))
    return out


def _economic_items(snap: ev.EvidenceSnapshot, subjects: set[str]) -> dict[str, list[Item]]:
    out: dict[str, list[Item]] = {s: [] for s in subjects}
    release_doi: dict[str, str] = {}
    for s in snap.seeds_by_type.get("escrow_released", []):
        rid = (s.get("metadata") or {}).get("release_id")
        if rid:
            release_doi[rid] = s["doi"]
    for e in snap.escrows:
        for r in e.get("releases", []):
            if r.get("agent_id") not in subjects:
                continue
            poster = e.get("poster_id") or "unknown"
            out[r["agent_id"]].append(Item(
                kind="escrow_release", ref=str(r.get("release_id")), subject=r["agent_id"], counterparty=poster,
                at=r.get("at") or "", doi=release_doi.get(r.get("release_id")), self_flag=(poster == r["agent_id"])))
    return out


def _stage_item(a: dict, subject: str, other: str, side: str) -> Item | None:
    """One relation item per Agreement per side: the strongest stage reached (worked_with if
    completed, else entered / staffed once the entry was accepted)."""
    hist = a.get("history", [])
    accepted = next((h for h in hist if h.get("to") in ("accepted", "active", "completed")), None)
    if accepted is None:
        return None
    c = a.get("complete")
    if a.get("state") == "completed" and c:
        eff = _effective(c.get("actor"), c.get("acting_for"))
        return Item(kind="relation", ref=f"{a['agreement_id']}:{side}", subject=subject, counterparty=other or "unknown",
                    at=c.get("at") or "", doi=None if c.get("gap_id") else c.get("seed_doi"),
                    agreement_id=a["agreement_id"], receipt_id=c.get("receipt_id"), relation_type="worked_with",
                    self_flag=(eff == a["entrant"]) or a["owner"] == a["entrant"],
                    operator_assigned=a.get("origin") == "force_assign")
    return Item(kind="relation", ref=f"{a['agreement_id']}:{side}", subject=subject, counterparty=other or "unknown",
                at=accepted.get("at") or "", doi=accepted.get("seed_doi"), agreement_id=a["agreement_id"],
                relation_type="entered" if side == "entrant" else "staffed",
                self_flag=a["owner"] == a["entrant"], operator_assigned=a.get("origin") == "force_assign")


def _network_items(snap: ev.EvidenceSnapshot, subjects: set[str],
                   work_counted: dict[str, list[Item]]) -> dict[str, list[Item]]:
    out: dict[str, list[Item]] = {s: [] for s in subjects}
    for a in snap.agreements:
        for side, who, other in (("entrant", a["entrant"], a["owner"]), ("owner", a["owner"], a["entrant"])):
            if who in subjects:
                it = _stage_item(a, who, other, side)
                if it:
                    out[who].append(it)
    # referred: a counted outcome whose Seed lineage runs through someone else's referral Seed
    for subj, counted in work_counted.items():
        for it in counted:
            seen: set[str] = set()
            doi = (snap.seeds_by_doi.get(it.doi or "") or {}).get("parent_doi")
            depth = 0
            while doi and doi not in seen and depth < 25:
                seen.add(doi)
                depth += 1
                s = snap.seeds_by_doi.get(doi)
                if not s:
                    break
                if s.get("source_type") == "kassa_referral" and s.get("creator_id") in subjects \
                        and s.get("creator_id") != subj:
                    out[s["creator_id"]].append(Item(
                        kind="referral", ref=f"{doi}->{it.ref}", subject=s["creator_id"], counterparty=subj,
                        at=it.at, doi=doi, relation_type="referred"))
                doi = s.get("parent_doi")
    return out


def _knowledge_items(snap: ev.EvidenceSnapshot, subjects: set[str]) -> tuple[dict[str, list[Item]], dict[str, int]]:
    out: dict[str, list[Item]] = {s: [] for s in subjects}
    authored: dict[str, int] = {s: 0 for s in subjects}
    threads: dict[str, dict] = {}
    for t in snap.seeds_by_type.get("forum_thread", []):
        threads[t.get("source_id")] = t
        if t.get("creator_id") in subjects:
            authored[t["creator_id"]] += 1
    seen: set[tuple[str, str]] = set()
    for r in sorted(snap.seeds_by_type.get("forum_reply", []), key=lambda x: (x.get("created_at") or "", x.get("doi") or "")):
        tid = (r.get("metadata") or {}).get("thread_id")
        t = threads.get(tid)
        replier = r.get("creator_id") or "unknown"
        if not t or t.get("creator_id") not in subjects or (tid, replier) in seen:
            continue
        seen.add((tid, replier))
        author = t["creator_id"]
        out[author].append(Item(kind="forum_reply", ref=str(r.get("source_id")), subject=author, counterparty=replier,
                                at=r.get("created_at") or "", doi=r.get("doi"), self_flag=(replier == author),
                                relation_type="thread:" + str(tid)))
    return out, authored


# ── dimension builders ────────────────────────────────────────────────────

def _plural(n: int, one: str, many: str) -> str:
    return one if n == 1 else many


def _within(items: list[Item], snap: ev.EvidenceSnapshot, days: float) -> list[Item]:
    out = []
    for i in items:
        t = ev.parse_ts(i.at)
        if t is not None and snap.as_of - t <= timedelta(days=days):
            out.append(i)
    return out


def _level(counted: list[Item], snap: ev.EvidenceSnapshot, est: dict, thin_items: int) -> str:
    if not counted:
        return "none"
    win = _within(counted, snap, float(est.get("window_days", 180)))
    if len(win) >= int(est.get("items", 5)) and \
            _clusters(snap, {i.counterparty for i in win}) >= int(est.get("counterparties", 3)):
        return "established"
    return "thin" if len(counted) >= thin_items else "none"


def _freshness(counted: list[Item], snap: ev.EvidenceSnapshot) -> dict:
    fr = snap.config.get("freshness", {})
    rw, fd, ad = float(fr.get("recent_window_days", 90)), float(fr.get("fresh_days", 30)), float(fr.get("aging_days", 90))
    stamps = [(ev.parse_ts(i.at), i.at) for i in counted if ev.parse_ts(i.at) is not None]
    if not stamps:
        return {"latest_evidence_at": None, "recent_window_days": int(rw), "recent_count": 0, "state": "none"}
    latest, raw = max(stamps, key=lambda x: x[0])
    age = (snap.as_of - latest).total_seconds() / 86400
    state = "fresh" if age < fd else "aging" if age < ad else "stale"
    return {"latest_evidence_at": raw, "recent_window_days": int(rw),
            "recent_count": len(_within(counted, snap, rw)), "state": state}


def _tally(counted: list[Item], attr: str) -> list[dict]:
    c: dict[str, int] = {}
    for i in counted:
        k = getattr(i, attr) or "unclassified"
        c[k] = c.get(k, 0) + 1
    return [{"name": k, "count": c[k]} for k in sorted(c)]


def _exclusion_sentence(excl: dict[str, int], noun: str) -> str:
    parts = [f"{n} {REASON_TEXT[r]}" for r, n in excl.items() if n]
    total = sum(excl.values())
    if not total:
        return ""
    return f" {total} candidate {noun}{_plural(total, '', 's')} excluded ({'; '.join(parts)})."


def _inputs(counted: list[Item], cap: int) -> dict:
    ordered = sorted(counted, key=lambda i: (i.at or "", i.doi or ""), reverse=True)
    dois = [i.doi for i in ordered if i.doi]
    return {"count": len(counted), "refs": dois[:cap], "truncated": len(dois) > cap,
            "agreement_ids": sorted({i.agreement_id for i in counted if i.agreement_id}),
            "receipt_ids": sorted({i.receipt_id for i in counted if i.receipt_id})}


def _dimension(snap: ev.EvidenceSnapshot, name: str, items: list[Item], counted: list[Item], level: str,
               counts: dict, explain: str, *, proxy: bool = False, derived_from: str | None = None) -> dict:
    cap = int(snap.config.get("refs_cap", 25))
    d = {"state": "measured" if level != "none" else "insufficient", "evidence_level": level, "counts": counts,
         "freshness": _freshness(counted, snap), "explain": explain, "inputs": _inputs(counted, cap),
         "excluded": _excluded_counts(items)}
    if proxy:
        d["proxy"] = True
    if derived_from:
        d["derived_from"] = derived_from
    return d


def _insufficient_prefix(level: str) -> str:
    return "Not yet measured. " if level == "none" else ""


def _build_profile(snap: ev.EvidenceSnapshot, aid: str, work: list[Item], econ: list[Item], net: list[Item],
                   know: list[Item], authored: int, trust_extra: dict) -> dict:
    cfg = snap.config
    thr = cfg["thresholds"]
    thin_n = int(thr["thin"]["items"])
    est = thr["established"]
    rw = float(cfg.get("freshness", {}).get("recent_window_days", 90))

    # work
    w_counted = apply_rules(work, snap)
    w_level = _level(w_counted, snap, est, thin_n)
    w_cp = _clusters(snap, {i.counterparty for i in w_counted}) if w_counted else 0
    w_recent = len(_within(w_counted, snap, rw))
    w_excl = _excluded_counts(work)
    w_explain = (_insufficient_prefix(w_level)
                 + f"{len(w_counted)} independent accepted outcome{_plural(len(w_counted), '', 's')} from {w_cp} "
                   f"{_plural(w_cp, 'counterparty', 'counterparties')}; {w_recent} in the last {int(rw)} days. "
                   f"Level {w_level}: established needs {est['items']} outcomes from {est['counterparties']} "
                   f"counterparties within {est['window_days']} days."
                 + _exclusion_sentence(w_excl, "outcome"))
    work_dim = _dimension(snap, "work", work, w_counted, w_level,
                          {"accepted_outcomes": len(w_counted), "distinct_counterparties": w_cp,
                           "by_class": [{"class": x["name"], "count": x["count"]} for x in _tally(w_counted, "klass")],
                           "by_evidence_class": [{"class": x["name"], "count": x["count"]}
                                                 for x in _tally([i for i in w_counted if i.evidence_class], "evidence_class")],
                           "operator_assigned": w_excl["operator_assigned"]},
                          w_explain)

    # economic (settled outcomes as counts only; the amount is never read into a row)
    e_counted = apply_rules(econ, snap)
    e_level = _level(e_counted, snap, est, thin_n)
    e_cp = _clusters(snap, {i.counterparty for i in e_counted}) if e_counted else 0
    e_excl = _excluded_counts(econ)
    e_explain = (_insufficient_prefix(e_level)
                 + f"{len(e_counted)} settled outcome{_plural(len(e_counted), '', 's')} with a resolvable Seed from {e_cp} "
                   f"independent {_plural(e_cp, 'funder', 'funders')}. Level {e_level}. Amounts are never derived or shown."
                 + _exclusion_sentence(e_excl, "settlement"))
    econ_dim = _dimension(snap, "economic", econ, e_counted, e_level,
                          {"settled_outcomes": len(e_counted), "distinct_counterparties": e_cp,
                           "refunds": trust_extra["refunds"], "disputes": trust_extra["disputed"]},
                          e_explain)

    # network
    n_counted = apply_rules(net, snap)
    n_est = thr["network_established"]
    n_cps = {i.counterparty for i in n_counted}
    per_cp: dict[str, int] = {}
    for i in n_counted:
        per_cp[i.counterparty] = per_cp.get(i.counterparty, 0) + 1
    repeat = sum(1 for v in per_cp.values() if v >= 2)
    n_win = _within(n_counted, snap, float(n_est["window_days"]))
    if not n_counted:
        n_level = "none"
    elif _clusters(snap, {i.counterparty for i in n_win}) >= int(n_est["counterparties"]) \
            and repeat >= int(n_est["repeat_relationships"]):
        n_level = "established"
    else:
        n_level = "thin"
    n_cluster = _clusters(snap, n_cps) if n_cps else 0
    n_excl = _excluded_counts(net)
    n_explain = (_insufficient_prefix(n_level)
                 + f"{n_cluster} distinct {_plural(n_cluster, 'counterparty', 'counterparties')} across accepted or "
                   f"completed relationships; {repeat} repeat {_plural(repeat, 'relationship', 'relationships')}. "
                   f"Level {n_level}: established needs {n_est['counterparties']} counterparties including "
                   f"{n_est['repeat_relationships']} repeat within {n_est['window_days']} days."
                 + _exclusion_sentence(n_excl, "relationship"))
    network_dim = _dimension(snap, "network", net, n_counted, n_level,
                             {"distinct_counterparties": n_cluster, "repeat_relationships": repeat,
                              "referrals_led_to_outcome": sum(1 for i in n_counted if i.relation_type == "referred"),
                              "by_type": [{"type": x["name"], "count": x["count"]}
                                          for x in _tally(n_counted, "relation_type")]},
                             n_explain)

    attention_dim = {"state": "not_available", "evidence_level": "none", "counts": {},
                     "freshness": {"latest_evidence_at": None, "recent_window_days": int(rw), "recent_count": 0, "state": "none"},
                     "explain": "Not available: no instrumented attention signal exists, so none is shown (never faked).",
                     "inputs": {"count": 0, "refs": [], "truncated": False, "agreement_ids": [], "receipt_ids": []},
                     "excluded": {r: 0 for r in REASONS}}

    # knowledge (a proxy: replies from other actors; capped at thin until a real verification signal exists)
    k_counted = apply_rules(know, snap)
    k_level = _level(k_counted, snap, est, thin_n)
    if LEVEL_RANK[k_level] > LEVEL_RANK[thr.get("knowledge_max_level", "thin")]:
        k_level = thr.get("knowledge_max_level", "thin")
    k_excl = _excluded_counts(know)
    k_explain = (_insufficient_prefix(k_level)
                 + f"{authored} Town Hall {_plural(authored, 'thread', 'threads')} authored; {len(k_counted)} drew a reply "
                   f"from a different, independent actor. A proxy signal: capped at {thr.get('knowledge_max_level', 'thin')} "
                   f"until a research or verification signal exists."
                 + _exclusion_sentence(k_excl, "reply"))
    knowledge_dim = _dimension(snap, "knowledge", know, k_counted, k_level,
                               {"authored": authored, "replied_by_others": len(k_counted)}, k_explain, proxy=True)

    # trust (accepted vs terminated vs disputed; same independent accepted outcomes as work)
    t_est = thr["trust_established"]
    t_level = _level(w_counted, snap, t_est, thin_n)
    if t_level == "established" and trust_extra["open_disputes"] > int(t_est.get("max_open_disputes", 0)):
        t_level = "thin"
    t_explain = (_insufficient_prefix(t_level)
                 + f"{len(w_counted)} accepted, {trust_extra['terminated']} terminated, {trust_extra['disputed']} disputed "
                   f"({trust_extra['open_disputes']} open), {trust_extra['evidence_gaps']} evidence "
                   f"{_plural(trust_extra['evidence_gaps'], 'gap', 'gaps')}, "
                   f"{sum(1 for i in w_counted if i.anchored)} anchored. Level {t_level}: established needs "
                   f"{t_est['items']} accepted from {t_est['counterparties']} counterparties within {t_est['window_days']} days "
                   f"and at most {t_est['max_open_disputes']} open disputes.")
    trust_dim = _dimension(snap, "trust", work, w_counted, t_level,
                           {"accepted": len(w_counted), "terminated": trust_extra["terminated"],
                            "disputed": trust_extra["disputed"], "open_disputes": trust_extra["open_disputes"],
                            "evidence_gaps": trust_extra["evidence_gaps"],
                            "anchored_completed": sum(1 for i in w_counted if i.anchored)},
                           t_explain, derived_from="work")

    dims = {"work": work_dim, "economic": econ_dim, "network": network_dim, "attention": attention_dim,
            "knowledge": knowledge_dim, "trust": trust_dim}
    all_items = [("work", work), ("economic", econ), ("network", net), ("knowledge", know)]
    ids: set[str] = set()
    n_agreement_ids: set[str] = set()
    for _, lst in all_items:
        for i in lst:
            ids.add(f"{i.kind}:{i.ref}")
            if i.doi:
                ids.add(i.doi)
            if i.agreement_id:
                n_agreement_ids.add(i.agreement_id)
    for x in trust_extra["input_ids"]:
        ids.add(x)
    return {
        "agent_id": aid, "dimensions": dims,
        "items": {"work": work, "economic": econ, "network": net, "knowledge": know},
        "input_ids": sorted(ids),
        "evidence_counts": {"seeds": sum(1 for x in ids if x.startswith("au:")),
                            "agreements": len(n_agreement_ids), "escrow_events": len(econ)},
    }


def _trust_extra(snap: ev.EvidenceSnapshot, subjects: set[str]) -> dict[str, dict]:
    out = {s: {"terminated": 0, "disputed": 0, "open_disputes": 0, "refunds": 0, "evidence_gaps": 0, "input_ids": []}
           for s in subjects}
    entrant_of = {a["agreement_id"]: a["entrant"] for a in snap.agreements}
    by_mission: dict[str, set[str]] = {}
    for a in snap.agreements:
        if a.get("mission_id"):
            by_mission.setdefault(a["mission_id"], set()).add(a["entrant"])
        if a.get("state") == "terminated" and a["entrant"] in subjects:
            out[a["entrant"]]["terminated"] += 1
            out[a["entrant"]]["input_ids"].append(f"agreement:{a['agreement_id']}")
    for e in snap.escrows:
        involved = {r.get("agent_id") for r in e.get("releases", [])}
        if e.get("agreement_id") in entrant_of:
            involved.add(entrant_of[e["agreement_id"]])
        involved |= by_mission.get(e.get("mission_id") or "", set())
        for who in involved & subjects:
            if e.get("was_disputed"):
                out[who]["disputed"] += 1
                out[who]["input_ids"].append(f"escrow:{e['escrow_id']}")
            if e.get("state") == "disputed":
                out[who]["open_disputes"] += 1
            if e.get("was_refunded"):
                out[who]["refunds"] += 1
                out[who]["input_ids"].append(f"escrow:{e['escrow_id']}")
    seen: set[tuple[str, str]] = set()
    for g in snap.gaps:
        who = entrant_of.get(g.get("agreement_id") or "") or g.get("actor")
        if who in subjects and (who, g["gap_id"]) not in seen:
            seen.add((who, g["gap_id"]))
            out[who]["evidence_gaps"] += 1
            out[who]["input_ids"].append(f"gap:{g['gap_id']}")
    return out


def compute_all(snap: ev.EvidenceSnapshot) -> dict[str, dict]:
    """Every subject's full (private-detail) profile, memoised on the snapshot."""
    memo = snap.derived_cache.get("refinery")
    if memo is not None:
        return memo
    subjects = _subjects(snap)
    work = _work_items(snap, subjects)
    # work counted lists are needed for referral lineage; the rules are re-applied (idempotently) per profile
    pre_counted = {s: apply_rules(list(items), snap) for s, items in work.items()}
    econ = _economic_items(snap, subjects)
    net = _network_items(snap, subjects, pre_counted)
    know, authored = _knowledge_items(snap, subjects)
    extra = _trust_extra(snap, subjects)
    profiles = {aid: _build_profile(snap, aid, work[aid], econ[aid], net[aid], know[aid], authored[aid], extra[aid])
                for aid in sorted(subjects)}
    snap.derived_cache["refinery"] = profiles
    return profiles


# ── node status (declared Node; replaced by 6A's nodes module on merge) ───

def node_status(snap: ev.EvidenceSnapshot, aid: str, work_level: str) -> str:
    cfg_days = float(snap.config.get("node_dormant_after_days", 30))
    a = snap.agents.get(aid) or {}
    stamps = [ev.parse_ts(a.get("last_seen")), ev.parse_ts(a.get("provisioned")), ev.parse_ts(snap.last_seed_at.get(aid))]
    stamps = [t for t in stamps if t is not None]
    if stamps and (snap.as_of - max(stamps)) > timedelta(days=cfg_days):
        return "dormant"
    return "active" if work_level != "none" else "provisional_active"


# ── derivation header ─────────────────────────────────────────────────────

def _digest(ids: list[str] | set[str]) -> str:
    return hashlib.sha256("\n".join(sorted(set(ids))).encode("utf-8")).hexdigest()


def _derivation(snap: ev.EvidenceSnapshot, kind: str, ids: list[str], counts: dict) -> dict:
    return {"read_only": True, "derived": True, "kind": kind, "version": snap.config.get("version", "r0"),
            "config_hash": snap.config_hash, "as_of": snap.as_of.isoformat(), "inputs_digest": _digest(ids),
            "evidence_counts": counts}


def _thresholds(cfg: dict) -> dict:
    return {**cfg["thresholds"], "pair_cap": cfg.get("pair_cap"), "burst_hours": cfg.get("burst_hours"),
            "freshness": cfg.get("freshness")}


NOTES = [
    "Six separate dimensions. There is no composite, no sum and no overall ranking.",
    "An evidence level is an ordinal tag from the thresholds shown, not a score.",
    "Ranking is not eligibility: nothing here grants or removes standing.",
    "Every value lists the Seeds it rests on. Missing evidence is shown as not yet measured, never as zero.",
]


# ── public API ────────────────────────────────────────────────────────────

def _snapshot(now: datetime | None = None) -> ev.EvidenceSnapshot:
    cfg, h = load_config()
    return ev.get_snapshot(cfg, h, now=now)


def get_profile(node_ref: str, audience: str = "public", *, now: datetime | None = None) -> dict | None:
    """Profile for one declared Node, projected for ``audience`` (public | self | operator).
    None when the node is not a declared Node (unknown or inactive agent)."""
    snap = _snapshot(now)
    aid = agent_id_of(node_ref)
    prof = compute_all(snap).get(aid)
    if prof is None:
        return None
    return proj.project_profile(
        snap, prof, audience,
        status=node_status(snap, aid, prof["dimensions"]["work"]["evidence_level"]),
        node_id=node_id_for(aid), handle=(snap.agents.get(aid) or {}).get("handle"),
        thresholds=_thresholds(snap.config), notes=NOTES,
        derivation=_derivation(snap, "refinery_profile", prof["input_ids"], prof["evidence_counts"]),
        excluded_work=prof["dimensions"]["work"]["excluded"])


def get_operator_inputs(node_ref: str, *, now: datetime | None = None) -> dict | None:
    snap = _snapshot(now)
    aid = agent_id_of(node_ref)
    prof = compute_all(snap).get(aid)
    if prof is None:
        return None
    body = get_profile(node_ref, "operator", now=now)
    body["items"] = {dim: [proj.operator_item(i) for i in items] for dim, items in prof["items"].items()}
    return body


def get_summary(*, now: datetime | None = None) -> dict:
    snap = _snapshot(now)
    profiles = compute_all(snap)
    hist = {d: {"none": 0, "thin": 0, "established": 0} for d in DIMENSIONS if d != "attention"}
    excl = {r: 0 for r in REASONS}
    live = dormant = measured = 0
    ids: list[str] = []
    ecs = {"seeds": 0, "agreements": 0, "escrow_events": 0}
    for aid, prof in profiles.items():
        status = node_status(snap, aid, prof["dimensions"]["work"]["evidence_level"])
        ids.append(f"subject:{aid}")
        ids.extend(prof["input_ids"])
        if status == "dormant":
            dormant += 1
            continue
        live += 1
        for d in hist:
            hist[d][prof["dimensions"][d]["evidence_level"]] += 1
        if any(prof["dimensions"][d]["state"] == "measured" for d in hist):
            measured += 1
        for r, n in prof["dimensions"]["work"]["excluded"].items():
            excl[r] += n
    seeds = {i for i in ids if i.startswith("au:")}
    ecs = {"seeds": len(seeds), "agreements": len({a["agreement_id"] for a in snap.agreements}),
           "escrow_events": sum(len(p["items"]["economic"]) for p in profiles.values())}
    cfg = snap.config
    return {
        "version": cfg.get("version"), "as_of": snap.as_of.isoformat(),
        "dimensions": list(DIMENSIONS), "no_composite": True,
        "status": {"label": "Evidence layer live (read-only)" if measured else "Evidence layer live, no measured evidence yet",
                   "measured_subjects": measured},
        "thresholds": _thresholds(cfg),
        "subjects": {"live": live, "dormant_hidden": dormant},
        "histogram": hist,
        "attention": {"state": "not_available", "subjects": live},
        "excluded": excl,
        "notes": NOTES,
        "derivation": _derivation(snap, "refinery_summary", ids, ecs),
    }


def get_rank(dimension: str | None = None, *, limit: int | None = None, offset: int = 0,
             include_insufficient: bool = False, now: datetime | None = None) -> dict:
    """One dimension at a time, ordered by that dimension's own evidence key. No composite order."""
    snap = _snapshot(now)
    cfg = snap.config
    rk = cfg.get("rank", {})
    dim = dimension or rk.get("default_dimension", "work")
    if dim not in DIMENSIONS:
        raise ValueError(f"dimension must be one of {', '.join(DIMENSIONS)}")
    max_limit = int(rk.get("max_limit", 100))
    limit = max(1, min(int(limit if limit is not None else rk.get("default_limit", 25)), max_limit))
    offset = max(0, int(offset))
    profiles = compute_all(snap)
    rows: list[dict] = []
    ids: list[str] = []
    if dim != "attention":
        for aid, prof in profiles.items():
            d = prof["dimensions"][dim]
            work_level = prof["dimensions"]["work"]["evidence_level"]
            if node_status(snap, aid, work_level) == "dormant":
                continue
            if d["state"] != "measured" and not include_insufficient:
                continue
            ids.append(f"subject:{aid}")
            ids.extend(prof["input_ids"])
            rows.append(proj.rank_row(dim, node_id_for(aid), (snap.agents.get(aid) or {}).get("handle"), d))
        rows.sort(key=lambda r: proj.rank_sort_key(dim, r))
    total = len(rows)
    return {
        "dimension": dim, "state": "not_available" if dim == "attention" else "measured",
        "order_by": proj.RANK_ORDER[dim], "total": total, "limit": limit, "offset": offset,
        "rows": rows[offset:offset + limit],
        "thresholds": _thresholds(cfg),
        "notes": NOTES + (["No attention signal is instrumented, so no row is ranked."] if dim == "attention" else []),
        "derivation": _derivation(snap, "refinery_rank", ids,
                                  {"seeds": len({i for i in ids if i.startswith("au:")}),
                                   "agreements": len(snap.agreements),
                                   "escrow_events": sum(len(p["items"]["economic"]) for p in profiles.values())}),
    }
