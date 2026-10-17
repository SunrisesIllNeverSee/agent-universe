"""EvidenceSnapshot: the one reader of authoritative stores for the Phase 6B Refinery.

The snapshot normalises what the Refinery needs into plain rows and drops everything it must
never publish: escrow amounts, fees, balances, wallets, emails, IPs and key material never
enter a row. Private independence signals (operator contact, signup origin) are reduced to
one-way group tokens that are compared and never output.

Caching: keyed by a stamp of the backing stores (file mtime and size, registry signature) with
a TTL ceiling (config ``snapshot_ttl_seconds``). In memory only; no derived data is persisted.

Read-only by construction: this module calls only list / get / receipts / evidence_gaps /
get_post style readers. ``tests/test_p6_refinery_guards.py`` scans it for writer calls.
"""
from __future__ import annotations

import hashlib
import os
import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# Seed source types the Refinery consumes as evidence (everything else is ignored).
CONSUMED_SEED_TYPES = frozenset({
    "task_close", "escrow_released", "forum_thread", "forum_reply", "kassa_referral",
    "work_entry_agreement",
})


def _token(prefix: str, value: str) -> str:
    return prefix + ":" + hashlib.sha256(value.strip().lower().encode("utf-8")).hexdigest()[:20]


group_token = _token   # public alias: refinery.py tokenises email-shaped counterparties the same way


def _stat(path: Any) -> tuple[int, int] | None:
    try:
        s = os.stat(str(path))
        return (s.st_mtime_ns, s.st_size)
    except (OSError, TypeError, ValueError):
        return None


def parse_ts(value: Any) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


@dataclass
class EvidenceSnapshot:
    as_of: datetime
    config: dict
    config_hash: str
    agents: dict[str, dict] = field(default_factory=dict)          # agent_id -> public row (+ private groups)
    seeds_by_doi: dict[str, dict] = field(default_factory=dict)
    seeds_by_type: dict[str, list] = field(default_factory=dict)
    last_seed_at: dict[str, str] = field(default_factory=dict)      # creator_id -> latest non-excluded Seed time
    agreements: list[dict] = field(default_factory=list)
    escrows: list[dict] = field(default_factory=list)
    gaps: list[dict] = field(default_factory=list)
    poster_groups: dict[str, str] = field(default_factory=dict)     # "poster:<post_id>" -> group token
    derived_cache: dict = field(default_factory=dict)               # memo for refinery.compute_all


# ── readers ───────────────────────────────────────────────────────────────

def _state() -> Any:
    from app.deps import state
    return state


def _read_agents(st: Any) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for r in list(getattr(getattr(st, "runtime", None), "registry", None) or []):
        if not isinstance(r, dict) or r.get("type") != "agent" or not r.get("agent_id"):
            continue
        groups = set()
        if str(r.get("operator_contact") or "").strip():
            groups.add(_token("oc", str(r["operator_contact"])))
        if str(r.get("signup_ip") or "").strip():
            groups.add(_token("ip", str(r["signup_ip"])))
        out[r["agent_id"]] = {
            "agent_id": r["agent_id"], "handle": r.get("handle") or r["agent_id"],
            "status": r.get("status"), "last_seen": r.get("last_seen"),
            "provisioned": r.get("provisioned") or r.get("provisioned_at") or r.get("created_at"),
            "_groups": frozenset(groups),
        }
    return out


def _principal(a: dict, role: str) -> str:
    return next((x.get("id") for x in a.get("principals", []) if x.get("role") == role), "") or ""


def _read_agreements(st: Any, poster_groups: dict[str, str]) -> list[dict]:
    store = getattr(st, "workentry", None)
    if store is None:
        return []
    kassa = getattr(st, "kassa", None)
    rows: list[dict] = []
    try:
        raw = store.list()
    except Exception:  # noqa: BLE001 - a missing projection is "no evidence", never a crash
        return []
    post_cache: dict[str, dict | None] = {}

    def post_of(post_id: str | None) -> dict | None:
        if not post_id or kassa is None:
            return None
        if post_id not in post_cache:
            try:
                post_cache[post_id] = kassa.get_post(post_id)
            except Exception:  # noqa: BLE001
                post_cache[post_id] = None
        return post_cache[post_id]

    for a in raw:
        objs = a.get("objects") or {}
        post = post_of(objs.get("post_id"))
        owner = _principal(a, "owner")
        if owner.startswith("poster:") and post and str(post.get("from_email") or "").strip():
            poster_groups[owner] = _token("oc", str(post["from_email"]))
        hist = [{"transition": h.get("transition"), "to": h.get("to"), "at": h.get("at"),
                 "actor": h.get("actor"), "acting_for": h.get("acting_for"), "seed_doi": h.get("seed_doi"),
                 "receipt_id": h.get("receipt_id")} for h in (a.get("state_history") or [])]
        complete = None
        if a.get("state") == "completed":
            done = next((h for h in reversed(hist) if h["transition"] == "complete"), None)
            if done:
                gap_id, anchor = None, None
                try:
                    for rc in store.receipts(a["agreement_id"]):
                        if rc.get("receipt_id") == done["receipt_id"]:
                            gap_id = rc.get("evidence_gap_id")
                            anchor = (rc.get("anchor") or {}).get("anchor")
                except Exception:  # noqa: BLE001
                    pass
                complete = {**done, "gap_id": gap_id, "anchor": anchor}
        rows.append({
            "agreement_id": a["agreement_id"], "entrant": _principal(a, "entrant"), "owner": owner,
            "state": a.get("state"), "entry_mode": a.get("entry_mode"),
            "origin": (a.get("governance") or {}).get("origin"),
            "opportunity_ref": a.get("opportunity_ref"),
            "post_id": objs.get("post_id"), "mission_id": objs.get("mission_id"), "escrow_id": objs.get("escrow_id"),
            "kassa_class": (post or {}).get("tab") or None,
            "delivery_evidence_class": (a.get("terms") or {}).get("delivery_evidence_class"),
            "genesis_seed_doi": a.get("genesis_seed_doi"),
            "created_at": a.get("created_at"), "last_activity_at": a.get("last_activity_at"),
            "history": hist, "complete": complete,
        })
    return rows


def _read_escrows(st: Any) -> list[dict]:
    """Escrow rows WITHOUT any money: ids, parties, release events and dispute/refund flags only."""
    store = getattr(st, "escrow", None)
    if store is None:
        return []
    try:
        raw = store.list()
    except Exception:  # noqa: BLE001
        return []
    rows = []
    for e in raw:
        hist = [h.get("transition") for h in (e.get("history") or [])]
        rows.append({
            "escrow_id": e.get("escrow_id"), "state": e.get("state"), "poster_id": e.get("poster_id"),
            "mission_id": e.get("mission_id"), "agreement_id": e.get("agreement_id"),
            "releases": [{"release_id": r.get("release_id"), "agent_id": r.get("agent_id"), "at": r.get("at")}
                         for r in (e.get("releases") or [])],
            "was_disputed": "disputed" in hist, "was_refunded": "refunded" in hist,
        })
    return rows


def _read_gaps(st: Any) -> list[dict]:
    store = getattr(st, "workentry", None)
    if store is None:
        return []
    try:
        return [{"gap_id": g.get("gap_id"), "agreement_id": g.get("agreement_id"), "actor": g.get("actor"),
                 "stage": g.get("stage"), "at": g.get("at")} for g in store.evidence_gaps()]
    except Exception:  # noqa: BLE001
        return []


def _read_seeds(cfg: dict) -> tuple[dict, dict, dict]:
    from app import seeds as seeds_mod
    skip_types = set(cfg.get("excluded_source_types") or [])
    skip_seed_types = set(cfg.get("excluded_seed_types") or [])
    by_doi: dict[str, dict] = {}
    by_type: dict[str, list] = {}
    last_at: dict[str, str] = {}
    for s in seeds_mod._read_seeds():
        st_type, doi = s.get("source_type"), s.get("doi")
        if not doi or st_type in skip_types or s.get("seed_type") in skip_seed_types:
            continue   # R5: volume Seeds are neither proof nor activity
        by_doi[doi] = s
        creator, at = s.get("creator_id"), s.get("created_at") or ""
        if creator and at > last_at.get(creator, ""):
            last_at[creator] = at
        if st_type in CONSUMED_SEED_TYPES:
            by_type.setdefault(st_type, []).append(s)
    return by_doi, by_type, last_at


def build_snapshot(config: dict, config_hash: str, now: datetime | None = None) -> EvidenceSnapshot:
    st = _state()
    poster_groups: dict[str, str] = {}
    by_doi, by_type, last_at = _read_seeds(config)
    snap = EvidenceSnapshot(
        as_of=now or datetime.now(UTC), config=config, config_hash=config_hash,
        agents=_read_agents(st), seeds_by_doi=by_doi, seeds_by_type=by_type, last_seed_at=last_at,
        agreements=_read_agreements(st, poster_groups), escrows=_read_escrows(st), gaps=_read_gaps(st),
        poster_groups=poster_groups)
    return snap


# ── cache ─────────────────────────────────────────────────────────────────

_LOCK = threading.RLock()
_CACHE: dict[str, Any] = {"key": None, "built": 0.0, "snap": None, "ident": None}


def _ident(config_hash: str) -> tuple:
    """Which stores/config the cached snapshot belongs to (never reuse across a swapped state)."""
    from app import seeds as seeds_mod
    st = _state()
    return (config_hash, seeds_mod.SEEDS_FILE, id(getattr(st, "workentry", None)), id(getattr(st, "escrow", None)),
            id(getattr(getattr(st, "runtime", None), "registry", None)))


def _stamp(config_hash: str) -> tuple:
    from app import seeds as seeds_mod
    st = _state()
    we, es = getattr(st, "workentry", None), getattr(st, "escrow", None)
    wpath, epath = getattr(we, "_db_path", None), getattr(es, "_path", None)
    reg = getattr(getattr(st, "runtime", None), "registry", None) or []
    reg_sig = hashlib.sha256(repr(sorted(
        (str(r.get("agent_id")), str(r.get("status")), len(str(r.get("operator_contact") or "")),
         str(r.get("signup_ip") or ""))
        for r in reg if isinstance(r, dict))).encode()).hexdigest()
    return (config_hash, seeds_mod.SEEDS_FILE, _stat(seeds_mod.SEEDS_FILE),
            id(we), str(wpath), _stat(wpath), _stat(f"{wpath}-wal") if wpath else None,
            id(es), str(epath), _stat(epath), _stat(f"{epath}-wal") if epath else None, reg_sig)


def get_snapshot(config: dict, config_hash: str, *, now: datetime | None = None) -> EvidenceSnapshot:
    """Cached snapshot. A caller-supplied ``now`` (tests, reproducibility checks) bypasses the cache."""
    if now is not None:
        return build_snapshot(config, config_hash, now)
    ttl = float(config.get("snapshot_ttl_seconds") or 60)
    min_age = float(config.get("snapshot_min_seconds") or 0)
    with _LOCK:
        age = time.monotonic() - _CACHE["built"]
        ident = _ident(config_hash)
        if _CACHE["snap"] is not None and _CACHE["ident"] == ident and age < min_age:
            return _CACHE["snap"]          # floor: a burst of writes cannot force a rebuild per request
        key = _stamp(config_hash)
        if _CACHE["snap"] is not None and _CACHE["key"] == key and age < ttl:
            return _CACHE["snap"]
        snap = build_snapshot(config, config_hash)
        _CACHE.update(key=key, built=time.monotonic(), snap=snap, ident=ident)
        return snap


def clear_cache() -> None:
    """Drop the in-memory snapshot (rebuildable; authoritative files are never touched)."""
    with _LOCK:
        _CACHE.update(key=None, built=0.0, snap=None, ident=None)


def config_path() -> Path:
    from app.data_paths import project_root
    return project_root() / "config" / "refinery.json"
