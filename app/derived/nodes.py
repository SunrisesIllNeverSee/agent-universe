"""6A: Entity -> Entity Node -> Root Seed -> Secondary Seeds -> Relations/Flows -> Ecosystem.

Read-only derivation over an EvidenceSnapshot. Nodes are VIRTUAL and declared: ``node:agent:<id>``
exists because the agent is registered; nothing is written (P6 plan Q1, built on the recommended
default). Entity and Node are always separate objects, the chain is never compressed, and a
candidate (emergent) Node is never a Node. No composite score is computed anywhere.

Audiences: public (allowlisted fields), self (caller-bound), operator (reasons and candidates).
"""
from __future__ import annotations

import hashlib
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Callable

from app.derived.evidence import EvidenceSnapshot, parse_ts
from app.derived.projection import (
    OPERATOR, OPERATOR_NODE_EXTRA_FIELDS, PUBLIC, PUBLIC_ENTITY_FIELDS, PUBLIC_NODE_FIELDS,
    PUBLIC_RELATION_FIELDS, PUBLIC_TEAM_FIELDS, SELF, SELF_NODE_EXTRA_FIELDS, derivation,
    digest_ids, load_config, project,
)
from app.public_projection import public_seed, scrub_private

CHAIN = ("entity", "entity_node", "root_seed", "secondary_seeds", "relations_flows", "ecosystem")
SIGNAL_DIMENSIONS = ("work", "economic", "network", "attention", "knowledge", "trust")
LIVE_STATUSES = ("provisional_active", "active")
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)

# Extension point for 6B: ``signal_provider(snapshot, node_id) -> {dimension: {...}}``. Until the
# Refinery exists the ecosystem says so honestly instead of inventing a value.
signal_provider: Callable[[EvidenceSnapshot, str], dict] | None = None


def node_id_for(agent_id: str) -> str:
    return f"node:agent:{agent_id}"


def entity_id_for(agent_id: str) -> str:
    return f"entity:agent:{agent_id}"


def _opaque_ref(principal_id: str) -> str:
    """Public form of a non-agent principal (poster / person): stable, one-way, groupable."""
    return "bi:" + hashlib.sha256(str(principal_id).strip().lower().encode()).hexdigest()[:16]


def _min_iso(values: list[str | None]) -> str | None:
    vals = [(parse_ts(v), v) for v in values if parse_ts(v)]
    return min(vals, key=lambda x: x[0])[1] if vals else None


def _max_iso(values: list[str | None]) -> str | None:
    vals = [(parse_ts(v), v) for v in values if parse_ts(v)]
    return max(vals, key=lambda x: x[0])[1] if vals else None


@dataclass
class Graph:
    cfg: dict
    cfg_hash: str
    nodes: dict[str, dict] = field(default_factory=dict)          # node_id -> internal node record
    relations: list[dict] = field(default_factory=list)           # internal relation records
    teams: dict[str, list[dict]] = field(default_factory=dict)    # agent_id -> teams
    dropped: Counter = field(default_factory=Counter)
    candidates: list[dict] = field(default_factory=list)
    candidate_rejections: list[dict] = field(default_factory=list)


def _config() -> tuple[dict, str]:
    return load_config("nodes.json")


# ── memoised per (snapshot, config) ──────────────────────────────────────────

def graph(snap: EvidenceSnapshot) -> Graph:
    cfg, cfg_hash = _config()
    memo = snap.__dict__.setdefault("_graphs", {})
    g = memo.get(cfg_hash)
    if g is None:
        g = _build_graph(snap, cfg, cfg_hash)
        memo[cfg_hash] = g
    return g


# ── nodes ────────────────────────────────────────────────────────────────────

def _independent_outcomes(snap: EvidenceSnapshot) -> Counter:
    """Per agent: completed Agreements with a counterparty other than the node itself; operator-assigned
    (force_assign) work is not independent acceptance (rule R7). One pass over the Agreements."""
    n: Counter = Counter()
    for a in snap.agreements:
        if a["state"] != "completed" or a.get("origin") == "force_assign":
            continue
        e, o = a.get("entrant"), a.get("owner")
        if e and o and e != o:
            n[e] += 1
            n[o] += 1
    return n


def _build_nodes(snap: EvidenceSnapshot, cfg: dict) -> dict[str, dict]:
    exclude = set(cfg.get("secondary_seed_exclude_source_types", []))
    dormant_after = timedelta(days=int(cfg.get("node_dormant_after_days", 30)))
    need_outcomes = int(cfg.get("provisional_until_independent_outcomes", 1))
    out: dict[str, dict] = {}
    outcomes = _independent_outcomes(snap)
    for agent_id in sorted(snap.agents):
        reg = snap.agents[agent_id]
        if reg.get("status") in ("pending", "rejected"):
            continue                                   # not yet part of the network: no Node
        seeds = snap.seeds_by_creator.get(agent_id, [])
        regs = sorted((s for s in seeds if s.get("source_type") == "registration"
                       and s.get("source_id") == agent_id),
                      key=lambda s: (s.get("created_at") or "", s.get("doi") or ""))
        root = regs[0] if regs else None
        secondary = [s for s in seeds if s is not root and s.get("source_type") not in exclude]
        last_secondary = _max_iso([s.get("created_at") for s in secondary])
        last_seen = reg.get("last_seen")
        last_activity = _max_iso([last_secondary, last_seen])
        created_at = (root or {}).get("created_at") or reg.get("provisioned") or None
        reasons: list[str] = []
        indep = outcomes[agent_id]
        if reg.get("status") in ("suspended", "decommissioned"):
            status = "inactive"
            reasons.append(f"inactive:registry_{reg.get('status')}")
        else:
            ref = parse_ts(last_activity) or parse_ts(created_at)
            if ref is not None and snap.as_of - ref > dormant_after:
                status = "dormant"
                reasons.append(f"dormant:no_activity_in_{cfg.get('node_dormant_after_days', 30)}_days")
            elif indep >= need_outcomes:
                status = "active"
            else:
                status = "provisional_active"
                reasons.append(f"provisional:{indep}_of_{need_outcomes}_independent_outcomes")
        if root is None:
            reasons.append("root_anchor_missing")
        name = scrub_private(reg.get("name") or agent_id)
        out[node_id_for(agent_id)] = {
            "agent_id": agent_id,
            "entity": {"entity_id": entity_id_for(agent_id), "entity_type": "agent",
                       "canonical_name": name, "verification_state": "platform_registered"},
            "node_id": node_id_for(agent_id), "entity_id": entity_id_for(agent_id),
            "root_seed_doi": (root or {}).get("doi"),
            "root_anchor": "present" if root else "missing",
            "node_origin": "declared", "status": status,
            "created_at": created_at, "last_activity_at": last_activity,
            "read_only": True, "derived": True,
            "secondary_seed_count": len(secondary),
            "exclusion_reasons": reasons,
            "_root": root, "_secondary": secondary,
            "_independent_outcomes": indep,
        }
    return out


# ── relations ────────────────────────────────────────────────────────────────

def _is_system_principal(pid: str | None) -> bool:
    p = str(pid or "")
    return not p or p == "platform" or p == "system" or p.startswith(("platform", "operator"))


def _build_relations(snap: EvidenceSnapshot, cfg: dict, nodes: dict[str, dict],
                     dropped: Counter) -> list[dict]:
    rel_cfg = cfg.get("relations", {})
    commit_states = set(rel_cfg.get("agreement_commitment_states", ["accepted", "active", "completed"]))
    entry_excluded = set(rel_cfg.get("agreement_entry_states_excluded", ["intent"]))
    lineage_excl = set(rel_cfg.get("lineage_exclude_source_types", []))
    public_types = set(rel_cfg.get("public_types", []))
    public_bases = set(rel_cfg.get("public_bases", []))
    agents = set(snap.agents)

    agg: dict[tuple, dict] = {}

    def endpoint(pid: str) -> tuple[str | None, str | None]:
        if pid in agents and node_id_for(pid) in nodes:
            return node_id_for(pid), None
        return None, _opaque_ref(pid)

    def add(rtype: str, basis: str, src_pid: str, tgt_pid: str, *, directed: bool, prov: list[str],
            unit: str, created: str | None, last: str | None) -> None:
        sn, sref = endpoint(src_pid)
        tn, tref = endpoint(tgt_pid)
        if sn is None and tn is None:
            dropped["no_node_endpoint"] += 1
            return
        if sn is None:
            if directed:                                # direction would flip: no relation without a source Node
                dropped["directed_without_source_node"] += 1
                return
            sn, sref, tn, tref = tn, tref, None, sref   # undirected: keep the Node on the source side
        if sn == tn:
            return
        if not directed and tn is not None and tn < sn:
            sn, tn = tn, sn
        key = (rtype, basis, sn, tn or tref)
        rec = agg.get(key)
        if rec is None:
            rec = agg[key] = {"relation_type": rtype, "basis": basis, "directed": directed,
                              "source_node_id": sn, "target_node_id": tn, "target_entity_ref": tref,
                              "prov": set(), "units": set(), "created": [], "last": []}
        rec["prov"].update(prov)
        rec["units"].add(unit)
        rec["created"].append(created)
        rec["last"].append(last or created)

    def known(dois: list[str]) -> list[str]:
        return sorted({d for d in dois if d in snap.seed_by_doi})

    # Agreements: entered (private history) and worked_with (a commitment was formed).
    for a in snap.agreements:
        e, o = a.get("entrant"), a.get("owner")
        if not e or not o or e == o or a["state"] in entry_excluded:
            continue
        if _is_system_principal(o):
            dropped["platform_owned_agreement"] += 1
            continue
        prov = known(a.get("seed_dois", []))
        if not prov:
            dropped["agreement_without_provenance"] += 1
            continue
        unit = f"agr:{a['agreement_id']}"
        add("entered", "agreement_entry", e, o, directed=True, prov=prov, unit=unit,
            created=a.get("created_at"), last=a.get("last_activity_at"))
        if a["state"] in commit_states:
            add("worked_with", "agreement_commitment", e, o, directed=False, prov=prov, unit=unit,
                created=a.get("created_at"), last=a.get("last_activity_at"))

    # Slots: staffed (owner -> filler) and team pairs (co-fillers of one mission).
    fills = [s for s in snap.slots if s.get("status") == "filled" and s.get("agent_id") in agents]
    fill_seed: dict[tuple[str, str], str] = {}
    for s in snap.seeds:
        if s.get("source_type") == "slot_fill" and s.get("doi"):
            fill_seed.setdefault((str(s.get("source_id")), str(s.get("creator_id"))), s["doi"])
    by_mission: dict[str, list[dict]] = defaultdict(list)
    for s in sorted(fills, key=lambda s: str(s.get("id"))):
        mid = s.get("mission_id")
        doi = fill_seed.get((str(s.get("id")), str(s.get("agent_id"))))
        if not doi:
            dropped["slot_without_provenance"] += 1
            continue
        by_mission[mid].append({**s, "_doi": doi})
        mission = snap.missions_by_id.get(mid) or {}
        owner = mission.get("owner_agent_id")
        if owner and owner in agents and owner != s["agent_id"]:
            add("staffed", "slot", owner, s["agent_id"], directed=True, prov=[doi],
                unit=f"slot:{s['id']}", created=s.get("filled_at"), last=s.get("filled_at"))
        elif not owner:
            dropped["platform_owned_slot"] += 1
    for mid, rows in by_mission.items():
        members = sorted({r["agent_id"] for r in rows})
        for i, a_id in enumerate(members):
            for b_id in members[i + 1:]:
                ra = next(r for r in rows if r["agent_id"] == a_id)
                rb = next(r for r in rows if r["agent_id"] == b_id)
                add("worked_with", "team", a_id, b_id, directed=False, prov=[ra["_doi"], rb["_doi"]],
                    unit=f"mission:{mid}", created=_min_iso([ra.get("filled_at"), rb.get("filled_at")]),
                    last=_max_iso([ra.get("filled_at"), rb.get("filled_at")]))

    # Recruitment Seeds: referred (recruiter -> recruited).
    for s in snap.seeds:
        if s.get("source_type") != "recruitment" or not s.get("doi"):
            continue
        rid = (s.get("metadata") or {}).get("recruited_id")
        cid = s.get("creator_id")
        if cid in agents and rid in agents and rid != cid:
            add("referred", "recruitment", cid, rid, directed=True, prov=[s["doi"]],
                unit=f"seed:{s['doi']}", created=s.get("created_at"), last=s.get("created_at"))

    # Lineage: a Seed that builds on another actor's Seed (credit flows backward).
    for s in snap.seeds:
        pd = s.get("parent_doi")
        if not pd or s.get("source_type") in lineage_excl:
            continue
        parent = snap.seed_by_doi.get(pd)
        if not parent or parent.get("source_type") in lineage_excl:
            continue
        cid, pid = s.get("creator_id"), parent.get("creator_id")
        if cid in agents and pid in agents and cid != pid:
            add("built_on", "lineage", cid, pid, directed=True, prov=[s["doi"], pd],
                unit=f"seed:{s['doi']}", created=s.get("created_at"), last=s.get("created_at"))

    out = []
    for key in sorted(agg, key=lambda k: tuple(str(x) for x in k)):
        r = agg[key]
        prov = sorted(r["prov"])
        rid = "rel:" + hashlib.sha256(
            f"{r['source_node_id']}|{r['target_node_id'] or r['target_entity_ref']}|{r['relation_type']}|{prov[0]}"
            .encode()).hexdigest()[:12]
        out.append({
            "relation_id": rid, "source_node_id": r["source_node_id"],
            "target_node_id": r["target_node_id"], "target_entity_ref": r["target_entity_ref"],
            "relation_type": r["relation_type"], "basis": r["basis"], "directed": r["directed"],
            "economic_terms_id": None,                  # edge economics are not built; never invented
            "provenance": prov, "evidence_count": len(r["units"]),
            "created_at": _min_iso(r["created"]), "last_activity_at": _max_iso(r["last"]),
            "public": r["relation_type"] in public_types and r["basis"] in public_bases,
        })
    return out


def _build_teams(snap: EvidenceSnapshot, cfg: dict) -> dict[str, list[dict]]:
    cap = int(cfg.get("caps", {}).get("teams", 25))
    members: dict[str, set[str]] = defaultdict(set)
    for s in snap.slots:
        if s.get("status") == "filled" and s.get("agent_id") in snap.agents:
            members[s.get("mission_id")].add(s["agent_id"])
    teams: dict[str, list[dict]] = defaultdict(list)
    for s in sorted(snap.slots, key=lambda s: str(s.get("id"))):
        if s.get("status") != "filled" or s.get("agent_id") not in snap.agents:
            continue
        mid = s.get("mission_id")
        mission = snap.missions_by_id.get(mid) or {}
        teams[s["agent_id"]].append({
            "team_id": f"team:mission:{mid}", "mission_id": mid,
            "label": scrub_private(mission.get("label") or s.get("mission_label") or ""),
            "role": scrub_private(s.get("role") or ""), "member_count": len(members[mid]),
            "status": mission.get("status"),
        })
    return {k: v[:cap] for k, v in teams.items()}


# ── candidates (operator + participating agents; never public, never a map marker) ──

def _build_candidates(snap: EvidenceSnapshot, cfg: dict, nodes: dict[str, dict],
                      relations: list[dict]) -> tuple[list[dict], list[dict]]:
    c = cfg.get("candidates", {})
    min_actors = int(c.get("min_actors", 3))
    min_outcomes = int(c.get("min_outcomes", 3))
    min_opps = int(c.get("min_distinct_opportunities", 2))
    min_span = timedelta(days=int(c.get("min_span_days", 14)))
    live = {nid for nid, n in nodes.items() if n["status"] in LIVE_STATUSES}   # dormant never joins
    adj: dict[str, set[str]] = defaultdict(set)
    for r in relations:
        if (r["relation_type"] == "worked_with" and r["basis"] in ("agreement_commitment", "team")
                and r["target_node_id"] and r["source_node_id"] in live and r["target_node_id"] in live):
            adj[r["source_node_id"]].add(r["target_node_id"])
            adj[r["target_node_id"]].add(r["source_node_id"])
    seen: set[str] = set()
    components: list[list[str]] = []
    for start in sorted(adj):
        if start in seen:
            continue
        stack, comp = [start], []
        seen.add(start)
        while stack:
            cur = stack.pop()
            comp.append(cur)
            for nxt in sorted(adj[cur]):
                if nxt not in seen:
                    seen.add(nxt)
                    stack.append(nxt)
        components.append(sorted(comp))

    cands: list[dict] = []
    rejected: list[dict] = []
    for comp in components:
        members = {nodes[n]["agent_id"] for n in comp}
        units: list[tuple[str, str, str | None, str | None]] = []          # (unit, opportunity, start, end)
        for a in snap.agreements:
            if (a["state"] == "completed" and a.get("origin") != "force_assign"
                    and a.get("entrant") in members and a.get("owner") in members):
                units.append((f"agr:{a['agreement_id']}", str(a.get("opportunity_ref")),
                              a.get("created_at"), a.get("last_activity_at")))
        mission_members: dict[str, list[dict]] = defaultdict(list)
        for s in snap.slots:
            if s.get("status") == "filled" and s.get("agent_id") in members:
                mission_members[s.get("mission_id")].append(s)
        for mid, rows in mission_members.items():
            if len({r["agent_id"] for r in rows}) >= 2:
                units.append((f"mission:{mid}", f"mission:{mid}",
                              _min_iso([r.get("filled_at") for r in rows]), _max_iso([r.get("filled_at") for r in rows])))
        opps = {u[1] for u in units}
        starts = [parse_ts(u[2]) for u in units if parse_ts(u[2])]
        ends = [parse_ts(u[3]) or parse_ts(u[2]) for u in units if parse_ts(u[3]) or parse_ts(u[2])]
        span = (max(ends) - min(starts)) if starts and ends else timedelta(0)
        why: list[str] = []
        if len(comp) < min_actors:
            why.append(f"actors<{min_actors}")
        if len(units) < min_outcomes:
            why.append(f"outcomes<{min_outcomes}")
        if len(opps) < min_opps:
            why.append(f"distinct_opportunities<{min_opps}")
        if span < min_span:
            why.append(f"span<{min_span.days}d")
        digest = hashlib.sha256("|".join(comp).encode()).hexdigest()[:12]
        if why:
            rejected.append({"candidate_id": f"cand:{digest}", "member_count": len(comp), "reasons": why})
            continue
        cands.append({
            "candidate_id": f"cand:{digest}", "origin": "emergent-candidate", "is_node": False,
            "commercial_status": None, "members": comp,
            "evidence": {"outcomes": len(units), "distinct_opportunities": len(opps),
                         "span_days": span.days, "actors": len(comp)},
            "reasons": ["connected through worked_with relations",
                        f"{len(units)} outcomes across {len(opps)} opportunities over {span.days} days"],
        })
    return cands, rejected


def _build_graph(snap: EvidenceSnapshot, cfg: dict, cfg_hash: str) -> Graph:
    g = Graph(cfg=cfg, cfg_hash=cfg_hash)
    g.nodes = _build_nodes(snap, cfg)
    g.relations = _build_relations(snap, cfg, g.nodes, g.dropped)
    g.teams = _build_teams(snap, cfg)
    g.candidates, g.candidate_rejections = _build_candidates(snap, cfg, g.nodes, g.relations)
    return g


# ── id resolution ────────────────────────────────────────────────────────────

def resolve(snap: EvidenceSnapshot, ident: str) -> dict | None:
    """``node:agent:<id>`` or the bare agent id -> internal node record (None if there is none)."""
    g = graph(snap)
    if ident in g.nodes:
        return g.nodes[ident]
    return g.nodes.get(node_id_for(ident))


# ── header helper ────────────────────────────────────────────────────────────

def _header(snap: EvidenceSnapshot, g: Graph, kind: str, input_ids: list[str] | None = None) -> dict:
    digest = snap.inputs_digest if input_ids is None else digest_ids(input_ids)
    return derivation(kind, version=g.cfg.get("_version", "n0"), config_hash=g.cfg_hash,
                      as_of=snap.as_of, inputs_digest=digest, evidence_counts=snap.evidence_counts)


def _node_inputs(snap: EvidenceSnapshot, node: dict) -> list[str]:
    ids = [f"seed:{s['doi']}" for s in ([node["_root"]] if node["_root"] else []) + node["_secondary"] if s.get("doi")]
    aid = node["agent_id"]
    ids += [f"agr:{a['agreement_id']}:{a['state']}:{a.get('last_activity_at')}" for a in snap.agreements
            if aid in (a.get("entrant"), a.get("owner"))]
    reg = snap.agents[aid]
    ids.append(f"agent:{aid}:{reg.get('status')}:{reg.get('name')}:{reg.get('handle')}:{reg.get('last_seen')}")
    return ids


# ── views ────────────────────────────────────────────────────────────────────

def _node_fields(node: dict, audience: str, extras: dict | None = None) -> dict:
    out = project(node, PUBLIC_NODE_FIELDS)
    if audience == OPERATOR:
        out.update(project(node, OPERATOR_NODE_EXTRA_FIELDS))
    if audience == SELF and extras:
        out.update(project(extras, SELF_NODE_EXTRA_FIELDS))
    return out


def node_detail(snap: EvidenceSnapshot, node: dict, audience: str = PUBLIC, extras: dict | None = None) -> dict:
    g = graph(snap)
    nid = node["node_id"]
    return {
        "chain": list(CHAIN),
        "entity": project(node["entity"], PUBLIC_ENTITY_FIELDS),
        "node": _node_fields(node, audience, extras),
        "links": {"seeds": f"/api/nodes/{nid}/seeds", "lineage": f"/api/nodes/{nid}/lineage",
                  "relations": f"/api/nodes/{nid}/relations", "ecosystem": f"/api/nodes/{nid}/ecosystem"},
        "derivation": _header(snap, g, "node", _node_inputs(snap, node)),
    }


def list_nodes(snap: EvidenceSnapshot, *, status: str | None = None, origin: str = "declared",
               limit: int = 50, offset: int = 0, only_agent: str | None = None,
               audience: str = PUBLIC) -> dict:
    """Live (provisional_active/active) Nodes by default. ``status`` may name any one status; the
    route gates dormant/inactive to the node itself or an operator. ``only_agent`` narrows to self."""
    g = graph(snap)
    cfg_caps = g.cfg.get("caps", {})
    limit = max(1, min(int(limit), int(cfg_caps.get("list_max_limit", 200))))
    offset = max(0, int(offset))
    rows: list[dict] = []
    if origin == "declared":
        for node in g.nodes.values():
            if only_agent is not None and node["agent_id"] != only_agent:
                continue
            if status is None:
                if node["status"] not in LIVE_STATUSES:
                    continue
            elif node["status"] != status:
                continue
            rows.append(node)
    rows.sort(key=lambda n: (-(parse_ts(n["last_activity_at"]) or parse_ts(n["created_at"]) or _EPOCH).timestamp(),
                             n["node_id"]))
    page = rows[offset:offset + limit]
    return {
        "chain": list(CHAIN),
        "nodes": [{"entity": project(n["entity"], PUBLIC_ENTITY_FIELDS), "node": _node_fields(n, audience)}
                  for n in page],
        "total": len(rows), "limit": limit, "offset": offset,
        "derivation": _header(snap, g, "node_list"),
    }


def node_seeds(snap: EvidenceSnapshot, node: dict, *, kind: str = "all", limit: int = 50, offset: int = 0) -> dict:
    g = graph(snap)
    caps = g.cfg.get("caps", {})
    limit = max(1, min(int(limit), int(caps.get("seeds_max_limit", 200))))
    offset = max(0, int(offset))
    root = [node["_root"]] if node["_root"] and kind in ("root", "all") else []
    secondary = sorted(node["_secondary"], key=lambda s: (s.get("created_at") or "", s.get("doi") or ""),
                       reverse=True) if kind in ("secondary", "all") else []
    rows = root + secondary
    page = rows[offset:offset + limit]
    return {
        "node_id": node["node_id"], "kind": kind, "root_anchor": node["root_anchor"],
        "seeds": [{**public_seed(s), "role": "root" if node["_root"] is s else "secondary"} for s in page],
        "total": len(rows), "limit": limit, "offset": offset,
        "derivation": _header(snap, g, "node_seeds", _node_inputs(snap, node)),
    }


def node_lineage(snap: EvidenceSnapshot, node: dict) -> dict:
    """Backward chains from the tips of this Node's own Seed lineage (credit flows backward).
    Empty chains stay empty: production holds no parent_doi yet and the view says so."""
    g = graph(snap)
    caps = g.cfg.get("caps", {})
    max_chains, max_len = int(caps.get("lineage_chains", 50)), int(caps.get("lineage_chain_length", 50))
    own = ([node["_root"]] if node["_root"] else []) + node["_secondary"]
    parents_used = {s.get("parent_doi") for s in own if s.get("parent_doi")}
    tips = sorted((s for s in own if s.get("parent_doi") and s.get("doi") not in parents_used),
                  key=lambda s: (s.get("created_at") or "", s.get("doi") or ""), reverse=True)
    chains = []
    for tip in tips[:max_chains]:
        chain, cur, seen = [], tip, set()
        while cur and cur.get("doi") not in seen and len(chain) < max_len:
            seen.add(cur.get("doi"))
            chain.append(public_seed(cur))
            cur = snap.seed_by_doi.get(cur.get("parent_doi")) if cur.get("parent_doi") else None
        chains.append({"head_doi": tip.get("doi"), "length": len(chain), "chain": chain})
    return {
        "node_id": node["node_id"], "root_seed_doi": node["root_seed_doi"], "chains": chains,
        "chain_count": len(chains), "tips_total": len(tips),
        "note": "credit flows backward along parent_doi; an empty list means no Seed of this Node has a parent yet",
        "derivation": _header(snap, g, "node_lineage", _node_inputs(snap, node)),
    }


def _visible(g: Graph, r: dict, node_id: str, audience: str, include_private: bool) -> bool:
    if node_id not in (r["source_node_id"], r["target_node_id"]):
        return False
    if audience == OPERATOR or include_private:
        return True
    if not r["public"]:
        return False
    other = r["target_node_id"] if r["source_node_id"] == node_id else r["source_node_id"]
    if other is not None and g.nodes.get(other, {}).get("status") not in LIVE_STATUSES:
        return False                                    # dormant / inactive Nodes are hidden from live projections
    return True


def node_relations(snap: EvidenceSnapshot, node: dict, audience: str = PUBLIC,
                   self_agent: str | None = None) -> dict:
    g = graph(snap)
    cap = int(g.cfg.get("caps", {}).get("provenance_refs", 25))
    nid = node["node_id"]
    include_private = audience == SELF and self_agent == node["agent_id"]
    rows = []
    for r in g.relations:
        if _visible(g, r, nid, audience, include_private):
            view = project(r, PUBLIC_RELATION_FIELDS)
            view["provenance"] = view["provenance"][:cap]
            rows.append(view)
    return {"node_id": nid, "relations": rows, "count": len(rows),
            "economics": "not derived: economic_terms_id is null on every edge",
            "derivation": _header(snap, g, "node_relations", _node_inputs(snap, node))}


def _signals(snap: EvidenceSnapshot, node_id: str) -> dict:
    if signal_provider is not None:
        return signal_provider(snap, node_id)
    return {"state": "pending_refinery",
            "dimensions": {d: {"state": "not_computed_here"} for d in SIGNAL_DIMENSIONS},
            "note": "Refinery (6B) fills these as evidence levels; Ecosystem never holds a score"}


def node_ecosystem(snap: EvidenceSnapshot, node: dict, audience: str = PUBLIC,
                   self_agent: str | None = None) -> dict:
    g = graph(snap)
    caps = g.cfg.get("caps", {})
    window = timedelta(days=int(g.cfg.get("growth_window_days", 30)))
    nid, aid = node["node_id"], node["agent_id"]
    include_private = audience == SELF and self_agent == aid
    visible = [r for r in g.relations if _visible(g, r, nid, audience, include_private)]
    related: dict[tuple[str, str], dict] = {}
    new_nodes: set[str] = set()
    active_rel = 0
    for r in visible:
        other = r["target_node_id"] if r["source_node_id"] == nid else r["source_node_id"]
        direction = ("mutual" if not r["directed"] else
                     "outbound" if r["source_node_id"] == nid else "inbound")
        if other is not None:
            related[(other, r["relation_type"])] = {"node_id": other, "relation_type": r["relation_type"],
                                                    "direction": direction}
            c = parse_ts(r["created_at"])
            if c and snap.as_of - c <= window:
                new_nodes.add(other)
        la = parse_ts(r["last_activity_at"])
        if la and snap.as_of - la <= window:
            active_rel += 1
    related_list = sorted(related.values(), key=lambda x: (x["node_id"], x["relation_type"]))[
        :int(caps.get("related_nodes", 100))]
    sec = node["_secondary"]
    new_secondary = sum(1 for s in sec if (parse_ts(s.get("created_at")) and
                                           snap.as_of - parse_ts(s.get("created_at")) <= window))
    by_type = Counter(s.get("source_type") for s in sec)
    rel_counts = Counter(r["relation_type"] for r in visible)
    return {
        "node_id": nid, "entity_id": node["entity_id"], "chain": list(CHAIN),
        "root_seed_doi": node["root_seed_doi"], "root_anchor": node["root_anchor"],
        "secondary_seed_count": node["secondary_seed_count"],
        "related_nodes": related_list,
        "active_relationships": active_rel,
        "teams": [project(t, PUBLIC_TEAM_FIELDS) for t in g.teams.get(aid, [])],
        "flows": {"seed_events_by_source_type": dict(sorted(by_type.items(), key=lambda kv: (-kv[1], str(kv[0])))[:20]),
                  "relation_counts_by_type": dict(sorted(rel_counts.items()))},
        "signals": _signals(snap, nid),
        "growth_metrics": {"new_secondary_seeds_30d": new_secondary,
                           "active_relationships_30d": active_rel,
                           "new_nodes_30d": len(new_nodes)},
        "calculated_at": snap.as_of.isoformat(),
        "derivation": _header(snap, g, "ecosystem", _node_inputs(snap, node)),
    }


def me_extras(snap: EvidenceSnapshot, node: dict) -> dict:
    g = graph(snap)
    nid = node["node_id"]
    dormant_days = int(g.cfg.get("node_dormant_after_days", 30))
    last = parse_ts(node["last_activity_at"]) or parse_ts(node["created_at"])
    left = None if last is None else max(0, dormant_days - (snap.as_of - last).days)
    own = Counter(r["relation_type"] for r in g.relations if nid in (r["source_node_id"], r["target_node_id"]))
    return {
        "candidate_memberships": [{"candidate_id": c["candidate_id"], "member_count": len(c["members"])}
                                  for c in g.candidates if nid in c["members"]],
        "dormancy": {"dormant_after_days": dormant_days, "days_until_dormant": left,
                     "note": "dormant hides the Node from live views; the Root Seed is never changed or deleted"},
        "own_relation_counts": dict(sorted(own.items())),
    }


def candidates_view(snap: EvidenceSnapshot) -> dict:
    g = graph(snap)
    return {"candidates": g.candidates, "count": len(g.candidates),
            "rejected_components": g.candidate_rejections,
            "thresholds": g.cfg.get("candidates", {}),
            "note": "emergent candidates are projections: origin emergent-candidate, is_node false, never public, never a map marker",
            "derivation": _header(snap, g, "node_candidates")}


def status_view(snap: EvidenceSnapshot) -> dict:
    g = graph(snap)
    by_status = Counter(n["status"] for n in g.nodes.values())
    return {"nodes": len(g.nodes), "by_status": dict(sorted(by_status.items())),
            "relations": len(g.relations), "relations_public": sum(1 for r in g.relations if r["public"]),
            "dropped": dict(sorted(g.dropped.items())), "candidates": len(g.candidates),
            "snapshot": {"as_of": snap.as_of.isoformat(), "built_ms": snap.built_ms,
                         "evidence_counts": snap.evidence_counts},
            "derivation": _header(snap, g, "node_status")}
