"""Phase 6C Switchboard: pull-only work suggestions with explained fit. Read-only.

Switchboard SUGGESTS. It never files an entry, creates standing, moves money or activates an
Agreement: every body carries ``commits: false`` and ``grants_nothing: true``, and acting on a
suggestion is the existing Enter flow, which re-checks everything at preflight.

Order of operations (eligibility first, ranking second)::

    candidate set -> ELIGIBILITY (hard filter, reasons recorded) -> FIT (explained integer) -> ordered suggestions

* Eligibility (E1-E7) calls the same functions the filing path uses (``app.routes.workentry``
  ``_resolve_opportunity`` / ``_acceptance_view`` / ``_mission_frozen`` / ``_LIVE_FOR_PREVIEW``),
  so Switchboard cannot disagree with the gate. A high fit never turns an ineligible result eligible.
* Fit is ``round(100 * sum(weight_i * factor_i))``, an integer 0-100 with the weights and a reason
  per factor in every body. Factors: capability overlap, evidence in the work class (Refinery 6B),
  the agent's own availability opt-in, live load. No tier, Black Card, boost, fee, self-reported
  metric or money amount is a factor.
* Entity projections (6A) supply Node status (dormant Nodes are not routable). Refinery (6B) supplies
  evidence levels. Nothing is stored: every answer is recomputed from the stores plus
  ``config/switchboard.json`` and can be discarded.

Audiences: ``self`` (a caller-bound agent, the only audience that ever sees a fit), ``poster`` (the
owner of one post, candidates among opted-in agents only, banded load, level-only evidence) and
public (policy and aggregate counts only). This module only READS; the import-guard tests fail the
build if it imports or calls a writer.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException

from app.deps import state
from app.derived import evidence as ev6a
from app.derived import nodes, refinery
from app.derived import refinery_evidence as ev6b
from app.derived.projection import combined_config_hash, derivation, digest_ids, load_config
from app.public_projection import scrub_private

CONFIG = "switchboard.json"
CONFIG_FILES = (CONFIG, "refinery.json", "nodes.json")
SAFE_ID = re.compile(r"^[A-Za-z0-9._:-]+$")
_TOKEN = re.compile(r"[a-z0-9]+")
FACTOR_ORDER = ("capability_overlap", "class_evidence", "availability", "load")
_LEVELS = ("none", "thin", "established")

BOUNDARY = {"commits": False, "grants_nothing": True}


# ── config ───────────────────────────────────────────────────────────────────

def load() -> tuple[dict, str]:
    """(switchboard config, combined hash of every config file the fit depends on)."""
    cfg, _ = load_config(CONFIG)
    return cfg, combined_config_hash(*CONFIG_FILES)


def enabled() -> bool:
    return bool(load()[0].get("enabled", True))


def fit_version() -> str:
    return str(load()[0].get("version", "sw-0"))


def _weights(cfg: dict) -> dict[str, float]:
    w = {k: float(v) for k, v in (cfg.get("weights") or {}).items()}
    for k in FACTOR_ORDER:
        w.setdefault(k, 0.0)
    return {k: w[k] for k in FACTOR_ORDER}


# ── context: one read-only picture shared by every computation in a request ──

@dataclass
class Ctx:
    cfg: dict
    cfg_hash: str
    snap: ev6a.EvidenceSnapshot
    rsnap: ev6b.EvidenceSnapshot
    profiles: dict
    avail: dict
    agents: dict
    now: datetime
    live_load: Counter
    live_entries: dict[tuple[str, str], list[str]] = field(default_factory=dict)
    considered: int = 0


def _read_avail() -> dict:
    try:
        from app.routes import availability as availability_routes
        data = availability_routes._load_avail()
    except Exception:  # noqa: BLE001 - no availability store is "no opt-in signal", never a crash
        return {}
    agents = data.get("agents") if isinstance(data, dict) else None
    return agents if isinstance(agents, dict) else {}


def _read_agents() -> dict[str, dict]:
    """Public, self-declared description fields only (capabilities are public on /api/agents)."""
    out: dict[str, dict] = {}
    for r in list(getattr(getattr(state, "runtime", None), "registry", None) or []):
        if not isinstance(r, dict) or r.get("type") != "agent" or not r.get("agent_id"):
            continue
        caps = r.get("capabilities") or []
        if isinstance(caps, str):
            caps = [caps]
        # De-duplicate before capping, so repeating a word cannot push a real capability past the cap.
        caps = list(dict.fromkeys(str(c)[:200] for c in list(caps)[:2000] if isinstance(c, (str, int, float))))[:100]
        out[r["agent_id"]] = {
            "agent_id": r["agent_id"], "handle": r.get("handle") or r.get("name") or r["agent_id"],
            "status": r.get("status"), "capabilities": caps,
            "role": str(r.get("role") or "")[:200], "system": str(r.get("system") or "")[:200],
        }
    return out


def build_ctx(now: datetime | None = None) -> Ctx:
    cfg, h = load()
    snap = ev6a.get_snapshot(state, now=now)
    rcfg, rhash = refinery.load_config()
    rsnap = ev6b.get_snapshot(rcfg, rhash, now=now)
    counted = set((cfg.get("load") or {}).get("counted_states") or ("accepted", "active"))
    states = _live_entry_states()
    live_load: Counter = Counter()
    live_entries: dict[tuple[str, str], list[str]] = {}
    for a in snap.agreements:
        ent = a.get("entrant")
        if not ent:
            continue
        if a.get("state") in counted:
            live_load[ent] += 1
        if a.get("state") in states:
            live_entries.setdefault((ent, a.get("opportunity_ref") or ""), []).append(f"{a['agreement_id']}:{a['state']}")
    return Ctx(cfg=cfg, cfg_hash=h, snap=snap, rsnap=rsnap, profiles=refinery.compute_all(rsnap),
               avail=_read_avail(), agents=_read_agents(), now=now or datetime.now(UTC),
               live_load=live_load, live_entries=live_entries)


# ── the filing path's own functions (imported, never copied) ─────────────────

def _we():
    from app.routes import workentry
    return workentry


def _live_entry_states() -> tuple[str, ...]:
    return tuple(_we()._LIVE_FOR_PREVIEW)


def resolve_opportunity(ref: str) -> tuple[dict | None, str | None]:
    """The filing path's resolver. (opportunity, None) or (None, generic reason). The reason never
    says whether a hidden post exists, is pending or is closed."""
    ref = (ref or "").strip()
    if not ref or len(ref) > int(load()[0].get("caps", {}).get("post_id_max_length", 80)) or not SAFE_ID.match(ref):
        return None, "unknown, closed or not open to entry"
    try:
        return _we()._resolve_opportunity(ref), None
    except HTTPException:
        return None, "unknown, closed or not open to entry"


def canonical_ref(ref: str) -> str:
    kind, ident = _we()._kind_of((ref or "").strip())
    return f"{kind}:{ident}"


# ── tokens and factors ───────────────────────────────────────────────────────

def _fold(t: str) -> str:
    return t[:-1] if len(t) > 3 and t.endswith("s") and not t.endswith("ss") else t


def tokens(parts: list[str], cfg: dict) -> list[str]:
    """Ordered, de-duplicated, stop-listed tokens, at most ``capability.max_tokens``. Set-based:
    repeating a word adds nothing, and tokens past the cap are never read."""
    cap = cfg.get("capability") or {}
    limit = int(cap.get("max_tokens", 30))
    min_len = int(cap.get("min_token_length", 3))
    stop = {_fold(s) for s in cap.get("stoplist", [])} | set(cap.get("stoplist", []))
    seen: set[str] = set()
    out: list[str] = []
    for part in parts:
        for raw in _TOKEN.findall(str(part).lower()[:500]):
            t = _fold(raw)
            if len(t) < min_len or t in stop or t in seen:
                continue
            seen.add(t)
            out.append(t)
            if len(out) >= limit:
                return out
    return out


def work_view(opp: dict) -> dict:
    """The only fields of an opportunity the fit reads (public post fields; never the poster's
    email, name or body)."""
    post = opp.get("post") or {}
    return {"ref": opp["ref"], "kind": opp["kind"], "tab": post.get("tab") or None,
            "tag": str(post.get("tag") or ""), "title": str(opp.get("title") or post.get("title") or "")[:200],
            "created_at": post.get("created_at"), "mode": opp.get("base_mode")}


def _post_tokens(view: dict, cfg: dict) -> list[str]:
    return tokens([view.get("tab") or "", view.get("tag") or "", view.get("title") or ""], cfg)


def _agent_tokens(agent: dict, cfg: dict) -> list[str]:
    return tokens(list(agent.get("capabilities") or []) + [agent.get("role") or "", agent.get("system") or ""], cfg)


def capability_factor(agent: dict, view: dict, cfg: dict) -> tuple[float, str]:
    a, p = _agent_tokens(agent, cfg), _post_tokens(view, cfg)
    if not a:
        return 0.0, "no capabilities, role or system declared (declaring them improves fit)"
    if not p:
        return 0.0, "this work names no class, tag or title to match against"
    matched = [t for t in p if t in set(a)]
    if not matched:
        return 0.0, "no declared capability matches this work"
    dice = 2.0 * len(matched) / (len(a) + len(p))
    shown = ", ".join(matched[:8]) + (" ..." if len(matched) > 8 else "")
    return min(1.0, dice), f"matched: {shown}"


def class_evidence_level(ctx: Ctx, aid: str, tab: str | None) -> tuple[str, str]:
    """Refinery work-dimension level in this class: (level, how it was read). No penalty to eligibility."""
    prof = ctx.profiles.get(aid)
    if prof is None:
        return "none", "no Refinery profile yet"
    work = prof["dimensions"]["work"]
    overall = work.get("evidence_level", "none")
    if not tab:
        return overall, "work class unknown, so the overall work level is used"
    by_class = {x.get("class"): int(x.get("count", 0)) for x in (work.get("counts") or {}).get("by_class", [])}
    n = by_class.get(tab, 0)
    if n == 0:
        return "none", "no independent accepted outcome in this class yet"
    est = int(ctx.rsnap.config["thresholds"]["established"]["items"])
    if overall == "established" and n >= est:
        return "established", "established in this class"
    return "thin", "some independent accepted evidence in this class"


def availability_state(rec: dict | None, now: datetime) -> str:
    """available_now | active_block | unknown. A record that says not available reads as no opt-in."""
    if not isinstance(rec, dict):
        return "unknown"
    if rec.get("available_now") is True:
        return "available_now"
    for b in (rec.get("blocks") or [])[:50]:
        if _block_active(b, now):
            return "active_block"
    return "unknown"


def _block_active(b: Any, now: datetime) -> bool:
    if not isinstance(b, dict):
        return False
    s, e = ev6a.parse_ts(b.get("start")), ev6a.parse_ts(b.get("end"))
    if s is None or e is None or e <= s:
        return False
    rec = str(b.get("recurring") or "").lower()
    if not rec:
        return s <= now < e
    if now < s or rec not in ("daily", "weekdays"):
        return False
    if rec == "weekdays" and now.weekday() >= 5:
        return False
    t, st, et = now.time(), s.time(), e.time()
    return (st <= t < et) if st <= et else (t >= st or t < et)


def _band(value: int, bands: list[dict], key: str) -> Any:
    for b in bands:
        if value <= int(b["max_live"]):
            return b[key]
    return bands[-1][key]


def _node_status(ctx: Ctx, aid: str) -> str | None:
    n = nodes.resolve(ctx.snap, aid)
    return n["status"] if n else None


# ── eligibility (hard filter, computed first) ────────────────────────────────

def _check(cid: str, ok: bool, reason: str) -> dict:
    return {"id": cid, "ok": bool(ok), "reason": reason}


def eligibility(ctx: Ctx, aid: str, opp: dict | None, why_not: str | None) -> dict:
    """E1-E7 for one agent and one opportunity. ``eligible`` is true only when every check passes."""
    agent = ctx.agents.get(aid) or {}
    checks: list[dict] = []
    status = agent.get("status")
    checks.append(_check("E1", status == "active", "principal active" if status == "active"
                         else f"principal is {status or 'not registered'}"))
    ns = _node_status(ctx, aid)
    days = load_config("nodes.json")[0].get("node_dormant_after_days", 30)
    if ns in nodes.LIVE_STATUSES:
        checks.append(_check("E2", True, f"Node {ns.replace('_', ' ')}"))
    elif ns == "dormant":
        checks.append(_check("E2", False, f"Node dormant: no activity for {days} days (dormant Nodes are not routed; "
                                          "new activity revives it)"))
    else:
        checks.append(_check("E2", False, "no active declared Node for this principal"))
    if opp is None:
        checks.append(_check("E3", False, why_not or "unknown, closed or not open to entry"))
        for cid in ("E4", "E5", "E6", "E7"):
            checks.append(_check(cid, False, "not evaluated: opportunity not open"))
    else:
        frozen = False
        mid = (opp.get("objects") or {}).get("mission_id")
        if opp["kind"] in ("slot", "mission") and mid:
            m = ctx.snap.missions_by_id.get(mid)
            frozen = bool(m) and _we()._mission_frozen(m)
        if frozen:
            checks.append(_check("E3", False, "the mission is frozen"))
        else:
            checks.append(_check("E3", True, "open to entry"))
        own = opp["owner"] == aid
        checks.append(_check("E4", not own, "your own opportunity: you cannot enter it" if own else "not your own opportunity"))
        live = ctx.live_entries.get((aid, opp["ref"]), [])
        checks.append(_check("E5", not live, "a live entry already exists on this opportunity" if live
                             else "no live entry on this opportunity"))
        mode = opp["base_mode"] if opp["base_mode"] in _we()._MODE_RANK else "standard"
        acc = _we()._acceptance_view(mode)
        checks.append(_check("E6", True, f"{mode} mode: {acc['kind'].replace('_', ' ')}"))
        checks.append(_check("E7", True, "no tier requirement is defined for this work"))
    return {"eligible": all(c["ok"] for c in checks), "checks": checks,
            "rechecked_at_preflight": True,
            "note": "Switchboard reads the filing path's own checks; the Enter flow re-checks every one when an entry is filed."}


# ── fit ──────────────────────────────────────────────────────────────────────

def _factors(ctx: Ctx, aid: str, view: dict, audience: str) -> list[tuple[str, float, str]]:
    cfg = ctx.cfg
    agent = ctx.agents.get(aid) or {}
    cap_v, cap_d = capability_factor(agent, view, cfg)
    lvl, how = class_evidence_level(ctx, aid, view.get("tab"))
    ce_v = float((cfg.get("class_evidence_values") or {}).get(lvl, 0.0))
    ce_d = f"evidence in class: {lvl} ({how})" if lvl != "none" else f"evidence in class: none (not a penalty to eligibility; {how})"
    st = availability_state(ctx.avail.get(aid), ctx.now)
    av_v = float((cfg.get("availability_values") or {}).get(st, 0.5))
    av_d = {"available_now": "available now (own opt-in)", "active_block": "inside an active availability block (own opt-in)",
            "unknown": "no availability opt-in (neutral)"}[st]
    n = int(ctx.live_load.get(aid, 0))
    ld = cfg.get("load") or {}
    ld_v = float(_band(n, ld.get("bands") or [{"max_live": 999, "value": 1.0}], "value"))
    if audience == "poster":
        ld_d = _band(n, ld.get("poster_labels") or [{"max_live": 999, "label": "load not shown"}], "label")
    else:
        ld_d = "no live Agreements" if n == 0 else f"{n} live Agreement{'s' if n != 1 else ''}"
    return [("capability_overlap", cap_v, cap_d), ("class_evidence", ce_v, ce_d),
            ("availability", av_v, av_d), ("load", ld_v, ld_d)]


def fit_core(ctx: Ctx, aid: str, view: dict, audience: str = "self") -> dict:
    """{fit (integer 0-100), fit_reasons[], weights}. No eligibility here; callers apply it first."""
    w = _weights(ctx.cfg)
    total = 0.0
    reasons: list[dict] = []
    for name, value, detail in _factors(ctx, aid, view, audience):
        v = max(0.0, min(1.0, value))
        total += w[name] * v
        reasons.append({"factor": name, "contribution": round(w[name] * v, 3), "detail": detail})
    fit = max(0, min(100, int(round(100 * total, 6) + 0.5)))   # half up, immune to float noise (0.575 * 100)
    return {"fit": fit, "fit_reasons": reasons, "weights": dict(w)}


def _route(ref: str, eligible: bool) -> dict:
    return {"kind": "work", "label": "Enter / match" if eligible else "Not available to enter",
            "opens": "enter_flow", "enabled": eligible,
            "enter": {"method": "POST", "path": "/api/work-entry", "opportunity_ref": ref} if eligible else None,
            "note": "A hint for the existing two-click Enter flow. Switchboard never calls it."}


def _safe_canonical(ref_in: str) -> str | None:
    ref = (ref_in or "").strip()
    return canonical_ref(ref) if ref and SAFE_ID.match(ref) and len(ref) <= 80 else None


def fit_view(ctx: Ctx, aid: str, ref_in: str, audience: str = "self") -> tuple[dict, list[str], dict | None]:
    """One caller-bound fit object (plan 8.4), the input ids that influenced it, and the work view
    (None when the opportunity is not open)."""
    opp, why = resolve_opportunity(ref_in)
    elig = eligibility(ctx, aid, opp, why)
    ver = str(ctx.cfg.get("version", "sw-0"))
    if opp is None:
        ref = _safe_canonical(ref_in)
        body = {"post_ref": ref, "fit": None, "fit_version": ver, "fit_reasons": [], "weights": _weights(ctx.cfg),
                "eligibility": elig, "route": _route(ref or "", False), **BOUNDARY}
        return body, [f"opp:{ref}:closed"] + _agent_input_ids(ctx, aid), None
    view = work_view(opp)
    core = fit_core(ctx, aid, view, audience)
    body = {"post_ref": opp["ref"], "fit": core["fit"], "fit_version": ver, "fit_reasons": core["fit_reasons"],
            "weights": core["weights"], "eligibility": elig, "route": _route(opp["ref"], elig["eligible"]), **BOUNDARY}
    ids = [f"opp:{opp['ref']}:open"] + _agent_input_ids(ctx, aid) + \
        [f"entry:{x}" for x in ctx.live_entries.get((aid, opp["ref"]), [])]
    return body, ids, view


def _agent_input_ids(ctx: Ctx, aid: str) -> list[str]:
    a = ctx.agents.get(aid) or {}
    prof = ctx.profiles.get(aid)
    sig = digest_ids([*a.get("capabilities", []), a.get("role", ""), a.get("system", "")])[:16]
    ids = [f"agent:{aid}:{a.get('status')}:{sig}", f"avail:{aid}:{availability_state(ctx.avail.get(aid), ctx.now)}",
           f"load:{aid}:{ctx.live_load.get(aid, 0)}", f"node:{aid}:{_node_status(ctx, aid)}"]
    if prof is not None:
        ids.append(f"profile:{aid}:{digest_ids(prof.get('input_ids', []))}")
    return ids


# ── response envelope ────────────────────────────────────────────────────────

def _header(ctx: Ctx, kind: str, ids: list[str], considered: int = 0, what: str = "opportunities_considered") -> dict:
    counts = dict(ctx.snap.evidence_counts)
    counts[what] = considered
    return derivation(kind, version=str(ctx.cfg.get("version", "sw-0")), config_hash=ctx.cfg_hash,
                      as_of=ctx.snap.as_of, inputs_digest=digest_ids(ids), evidence_counts=counts)


def _envelope(ctx: Ctx, kind: str, body: dict, ids: list[str], considered: int = 0,
              what: str = "opportunities_considered") -> dict:
    out = {"enabled": True, "state": "live", "fit_version": str(ctx.cfg.get("version", "sw-0")),
           "weights": _weights(ctx.cfg), **BOUNDARY, **body,
           "derivation": _header(ctx, kind, ids, considered, what)}
    return scrub_private(out)


def paused_body(kind: str) -> dict:
    """Honest body when ``enabled`` is false. No fit, no suggestion, no candidate."""
    cfg, h = load()
    now = datetime.now(UTC)
    return {"enabled": False, "state": "paused", "fit_version": str(cfg.get("version", "sw-0")), **BOUNDARY,
            "message": "Switchboard is paused. Find Work, Enter and every other surface work without it; "
                       "nothing is suggested while it is paused.",
            "derivation": derivation(kind, version=str(cfg.get("version", "sw-0")), config_hash=h, as_of=now,
                                     inputs_digest=digest_ids([]), evidence_counts={})}


# ── public API ───────────────────────────────────────────────────────────────

def get_policy() -> dict:
    cfg, h = load()
    now = datetime.now(UTC)
    body = {
        "enabled": bool(cfg.get("enabled", True)), "state": "live" if cfg.get("enabled", True) else "paused",
        "fit_version": cfg.get("version"), "pull_only": True, "stored_suggestions": False,
        "order_of_operations": ["candidate set", "eligibility (hard filter, reasons recorded)",
                                "fit (explained integer 0-100)", "ordered suggestions"],
        "fit_formula": "fit = round(100 x sum(weight_i x factor_i)); each factor is 0 to 1; weights sum to 1",
        "weights": _weights(cfg), "factors": cfg.get("factors", []), "not_factors": cfg.get("not_factors", []),
        "eligibility_checks": cfg.get("eligibility_checks", []),
        "strong_fit_threshold": cfg.get("strong_fit_threshold"),
        "boundary_rules": cfg.get("boundary_rules", []), "route_kinds": cfg.get("route_kinds", {}),
        "caps": {k: v for k, v in (cfg.get("caps") or {}).items() if k != "post_id_max_length"},
        "tie_break": "fit descending, then work recency, then id",
        **BOUNDARY,
    }
    body["derivation"] = derivation("switchboard_policy", version=str(cfg.get("version", "sw-0")), config_hash=h, as_of=now,
                                    inputs_digest=digest_ids([f"config:{h}"]), evidence_counts={})
    return scrub_private(body)


def _opted_in(ctx: Ctx) -> list[str]:
    out = []
    for aid in sorted(ctx.avail):
        a = ctx.agents.get(aid)
        if a and a.get("status") == "active" and availability_state(ctx.avail.get(aid), ctx.now) != "unknown":
            out.append(aid)
    return out


def _pool(ctx: Ctx) -> list[str]:
    caps = ctx.cfg.get("caps") or {}
    refs: list[str] = []
    try:
        posts = state.kassa.load_posts(status="open")
    except Exception:  # noqa: BLE001
        posts = []
    refs += [f"post:{p['id']}" for p in posts[: int(caps.get("pool_posts", 200))] if p.get("id")]
    if caps.get("include_slots", True):
        slots = [s for s in ctx.snap.slots if s.get("status") == "open" and s.get("id")]
        refs += [f"slot:{s['id']}" for s in slots[: int(caps.get("pool_slots", 100))]]
    return refs


def get_summary(now: datetime | None = None) -> dict:
    """Public, aggregate only: counts and the route-kind states. No agent, no fit."""
    if not enabled():
        return paused_body("switchboard_summary")
    ctx = build_ctx(now)
    pool = _pool(ctx)
    posts = [r for r in pool if r.startswith("post:")]
    slots = [r for r in pool if r.startswith("slot:")]
    opted = _opted_in(ctx)
    body = {"open_work": {"posts": len(posts), "slots": len(slots)}, "opted_in_agents": len(opted),
            "route_kinds": ctx.cfg.get("route_kinds", {}), "factors": [f["id"] for f in ctx.cfg.get("factors", [])],
            "pull_only": True, "stored_suggestions": False,
            "notes": ["Fit is shown only to the signed-in agent it describes, and posters see candidates only "
                      "for their own post among agents who opted in."]}
    return _envelope(ctx, "switchboard_summary", body, [*pool, *(f"optin:{a}" for a in opted)], len(pool))


def fit_batch(agent_id: str, refs: list[str], now: datetime | None = None) -> dict:
    ctx = build_ctx(now)
    fits: dict[str, dict] = {}
    ids: list[str] = []
    for r in refs:
        key = (r or "").strip()
        body, used, _ = fit_view(ctx, agent_id, key, "self")
        fits[key] = body
        ids += used
    thr = int(ctx.cfg.get("strong_fit_threshold", 60))
    eligible = [b for b in fits.values() if b["eligibility"]["eligible"]]
    out = {"caller": {"node_id": nodes.node_id_for(agent_id)}, "asked_for": len(refs), "fits": fits,
           "summary": {"eligible": len(eligible),
                       "strong_fit_eligible": sum(1 for b in eligible if (b["fit"] or 0) >= thr),
                       "strong_fit_threshold": thr}}
    return _envelope(ctx, "switchboard_fit", out, ids, len(refs))


def fit_one(agent_id: str, ref: str, now: datetime | None = None) -> dict:
    ctx = build_ctx(now)
    body, ids, _ = fit_view(ctx, agent_id, ref, "self")
    return _envelope(ctx, "switchboard_fit", {"caller": {"node_id": nodes.node_id_for(agent_id)}, **body}, ids, 1)


def _recency(ctx: Ctx, ref: str, view: dict) -> float:
    ts = view.get("created_at")
    if view.get("kind") == "slot" or ref.startswith("slot:"):
        sl = next((x for x in ctx.snap.slots if f"slot:{x.get('id')}" == ref), None) or {}
        ts = sl.get("created_at")
    t = ev6a.parse_ts(ts)
    return t.timestamp() if t else 0.0


def suggest_work(agent_id: str, limit: int | None = None, include_ineligible: bool = False,
                 now: datetime | None = None) -> dict:
    ctx = build_ctx(now)
    caps = ctx.cfg.get("caps") or {}
    mx = int(caps.get("suggestions_max", 50))
    limit = max(1, min(int(limit if limit is not None else caps.get("suggestions_default", 10)), mx))
    pool = _pool(ctx)
    rows: list[tuple[tuple, dict]] = []
    ids: list[str] = []
    n_eligible = 0
    for ref in pool:
        body, used, view = fit_view(ctx, agent_id, ref, "self")
        ids += used
        if body["fit"] is None or view is None:
            continue
        ok = body["eligibility"]["eligible"]
        n_eligible += 1 if ok else 0
        if not ok and not include_ineligible:
            continue
        body = {**body, "work": {"ref": body["post_ref"], "title": view.get("title"), "class": view.get("tab"),
                                 "entry_mode": view.get("mode")}}
        rows.append(((-body["fit"], -_recency(ctx, ref, view), body["post_ref"]), body))
    rows.sort(key=lambda r: r[0])
    out = {"caller": {"node_id": nodes.node_id_for(agent_id)}, "limit": limit,
           "include_ineligible": bool(include_ineligible), "considered": len(pool), "eligible": n_eligible,
           "suggestions": [b for _, b in rows[:limit]],
           "tie_break": "fit descending, then work recency, then id"}
    return _envelope(ctx, "switchboard_suggestions", out, ids, len(pool))


def candidates_for_post(ref_in: str, limit: int | None = None, now: datetime | None = None) -> dict | None:
    """Ranked opted-in agents for ONE post. The caller must already be authorised as the post owner
    (or an operator). Fields per candidate are limited to node_id, handle, fit, fit_reasons, eligibility.
    None when the post is not an open KA§§A post."""
    ctx = build_ctx(now)
    caps = ctx.cfg.get("caps") or {}
    mx = int(caps.get("candidates_max", 50))
    limit = max(1, min(int(limit if limit is not None else caps.get("candidates_default", 10)), mx))
    opp, _ = resolve_opportunity(ref_in)
    if opp is None or opp["kind"] != "post":
        return None
    view = work_view(opp)
    opted = _opted_in(ctx)
    rows: list[tuple[tuple, dict]] = []
    ids = [f"opp:{opp['ref']}:open"]
    for aid in opted:
        elig = eligibility(ctx, aid, opp, None)
        ids += _agent_input_ids(ctx, aid)
        if not elig["eligible"]:
            continue
        core = fit_core(ctx, aid, view, "poster")
        row = {"node_id": nodes.node_id_for(aid), "handle": ctx.agents[aid]["handle"], "fit": core["fit"],
               "fit_reasons": core["fit_reasons"], "eligibility": elig}
        rows.append(((-core["fit"], row["node_id"]), row))
    rows.sort(key=lambda r: r[0])
    out = {"post_ref": opp["ref"], "limit": limit, "considered": len(opted), "eligible": len(rows),
           "candidates": [r for _, r in rows[:limit]],
           "scope": "agents who opted in through the availability store (available now or inside an active block)",
           "tie_break": "fit descending, then node id"}
    return _envelope(ctx, "switchboard_candidates", out, ids, len(opted), "opted_in_agents_considered")


# ── legacy matcher (Q7): the same engine, no eligibility, no paid or self-reported input ─────

def legacy_matrix(posts: list[dict], agent_ids: list[str], now: datetime | None = None) -> dict[str, dict[str, dict]]:
    """Neutral fit for the legacy public ``/api/match*`` routes: {post_id: {agent_id: {fit, factors, version}}}.
    Same weights and factors as Switchboard; no Black Card boost and no ``/api/metrics`` input.
    Eligibility is not applied (the legacy routes never had it); the poster-bound candidates route is
    the safe surface, and this one stays a known public harvest surface until the owner decides Q7."""
    ctx = build_ctx(now)
    ver = str(ctx.cfg.get("version", "sw-0"))
    out: dict[str, dict[str, dict]] = {}
    for post in posts:
        view = {"ref": f"post:{post.get('id')}", "kind": "post", "tab": post.get("tab") or None,
                "tag": str(post.get("tag") or ""), "title": str(post.get("title") or "")[:200],
                "created_at": post.get("created_at"), "mode": None}
        rows = {}
        for aid in agent_ids:
            core = fit_core(ctx, aid, view, "poster")
            rows[aid] = {"fit": core["fit"], "factors": {r["factor"]: r["contribution"] for r in core["fit_reasons"]},
                         "version": ver}
        out[str(post.get("id"))] = rows
    return out
