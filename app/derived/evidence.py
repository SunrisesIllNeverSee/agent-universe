"""EvidenceSnapshot: the one reader of authoritative stores for derived views.

A snapshot is an immutable in-memory picture of the authoritative evidence at ``as_of``:
registry (public fields), Seeds, WorkEntry Agreements (with the Seed DOIs of their receipts),
missions, slots, open KA§§A posts (id/tab/status only) and governance counts. It is built in
one pass, indexed in memory, cached by a stamp of the backing files plus a 60 s ceiling, and
never persisted: discarding it cannot corrupt authoritative state.

This module only READS. The import-guard test (tests/test_p6_entity_guards.py) fails the build
if anything under ``app/derived`` imports a writer.
"""
from __future__ import annotations

import json
import threading
import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.derived.projection import digest_ids

SNAPSHOT_TTL_S = 60.0

# Registry fields a snapshot keeps. Everything else on a registry row (email, key hash/prefix,
# signup IP, operator contact, wallet, balances) is never copied into derived state.
_AGENT_FIELDS = ("agent_id", "name", "handle", "status", "role", "system", "provisioned", "last_seen")


def parse_ts(value: Any) -> datetime | None:
    """Tolerant ISO-8601 parse to an aware UTC datetime; None when absent/garbled."""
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
    agents: dict[str, dict] = field(default_factory=dict)
    seeds: list[dict] = field(default_factory=list)
    agreements: list[dict] = field(default_factory=list)
    missions: list[dict] = field(default_factory=list)
    slots: list[dict] = field(default_factory=list)
    posts: list[dict] = field(default_factory=list)          # {id, tab, status} only
    governance: dict[str, int] = field(default_factory=lambda: {"meetings": 0, "motions": 0, "votes": 0})
    built_ms: float = 0.0

    def __post_init__(self) -> None:
        self.seed_by_doi: dict[str, dict] = {s["doi"]: s for s in self.seeds if s.get("doi")}
        by_creator: dict[str, list[dict]] = defaultdict(list)
        for s in self.seeds:
            cid = s.get("creator_id")
            if cid:
                by_creator[cid].append(s)
        self.seeds_by_creator = by_creator
        self.missions_by_id = {m.get("id") or m.get("mission_id"): m for m in self.missions}
        self.inputs_digest = digest_ids(self.input_ids())

    # Every identifier that can influence a derived body. Mutable records carry their state so a
    # status change moves the digest; registry rows are fingerprinted by the fields we project.
    def input_ids(self) -> list[str]:
        ids = [f"seed:{s['doi']}" for s in self.seeds if s.get("doi")]
        ids += [f"agr:{a['agreement_id']}:{a['state']}:{a.get('last_activity_at')}" for a in self.agreements]
        ids += [f"slot:{s.get('id')}:{s.get('status')}:{s.get('agent_id')}" for s in self.slots]
        ids += [f"mission:{m.get('id') or m.get('mission_id')}:{m.get('status')}:{m.get('owner_agent_id')}"
                for m in self.missions]
        ids += [f"post:{p.get('id')}:{p.get('status')}" for p in self.posts]
        ids += [f"agent:{a['agent_id']}:{a.get('status')}:{a.get('name')}:{a.get('handle')}:{a.get('last_seen')}"
                for a in self.agents.values()]
        gov = self.governance
        ids.append(f"gov:{gov.get('meetings', 0)}:{gov.get('motions', 0)}:{gov.get('votes', 0)}")
        return ids

    @property
    def evidence_counts(self) -> dict[str, int]:
        return {"agents": len(self.agents), "seeds": len(self.seeds), "agreements": len(self.agreements),
                "missions": len(self.missions), "slots": len(self.slots)}


# ── building from the live stores (read-only) ────────────────────────────────

def _read_json_list(path: Path) -> list:
    try:
        data = json.loads(path.read_text()) if path.exists() else []
    except (OSError, ValueError):
        return []
    return data if isinstance(data, list) else []


def _file_stamp(path: Any) -> tuple[int, int] | None:
    try:
        st = Path(path).stat()
        return (st.st_mtime_ns, st.st_size)
    except (OSError, TypeError):
        return None


def _stamp(state: Any) -> tuple:
    """Cheap fingerprint of the backing stores (file mtime+size; SQLite -wal included)."""
    from app import seeds as seeds_mod
    parts: list[Any] = [("seeds", str(seeds_mod.SEEDS_FILE), _file_stamp(seeds_mod.SEEDS_FILE))]
    for attr in ("workentry", "kassa"):
        store = getattr(state, attr, None)
        db = getattr(store, "_db_path", None)
        if db is not None:
            parts.append((attr, str(db), _file_stamp(db), _file_stamp(f"{db}-wal")))
    data_dir = getattr(state, "data_dir", None)
    if data_dir is not None:
        for name in ("slots.json", "missions.json", "meetings.json"):
            parts.append((name, str(Path(data_dir) / name), _file_stamp(Path(data_dir) / name)))
    reg = getattr(getattr(state, "runtime", None), "registry", None) or []
    parts.append(("registry", tuple(sorted(
        (str(r.get("agent_id")), str(r.get("status")), str(r.get("name")), str(r.get("handle")), str(r.get("last_seen")))
        for r in reg if isinstance(r, dict) and r.get("type") == "agent"))))
    return tuple(parts)


def _agreement_view(a: dict) -> dict:
    principals = {p.get("role"): p.get("id") for p in a.get("principals", []) if isinstance(p, dict)}
    hist = a.get("state_history") or []
    objs = a.get("objects") or {}
    return {
        "agreement_id": a["agreement_id"],
        "entrant": principals.get("entrant"),
        "owner": principals.get("owner"),
        "state": a["state"],
        "entry_mode": a.get("entry_mode"),
        "opportunity_ref": a.get("opportunity_ref"),
        "origin": (a.get("governance") or {}).get("origin"),
        "created_at": a.get("created_at"),
        "last_activity_at": a.get("last_activity_at"),
        "mission_id": objs.get("mission_id"),
        "slot_id": objs.get("slot_id"),
        "post_id": objs.get("post_id"),
        "seed_dois": [h["seed_doi"] for h in hist if h.get("seed_doi")] +
                     ([a["genesis_seed_doi"]] if a.get("genesis_seed_doi") else []),
    }


def build_snapshot(state: Any, now: datetime | None = None) -> EvidenceSnapshot:
    """One read-only pass over the authoritative stores."""
    from app import seeds as seeds_mod
    t0 = time.perf_counter()
    now = now or datetime.now(UTC)
    agents: dict[str, dict] = {}
    for r in (getattr(getattr(state, "runtime", None), "registry", None) or []):
        if isinstance(r, dict) and r.get("type") == "agent" and r.get("agent_id"):
            agents[r["agent_id"]] = {k: r.get(k) for k in _AGENT_FIELDS}
    seeds = seeds_mod._read_seeds()
    agreements: list[dict] = []
    wk = getattr(state, "workentry", None)
    if wk is not None:
        agreements = [_agreement_view(a) for a in wk.list()]
    data_dir = Path(state.data_dir)
    slots = [s for s in _read_json_list(data_dir / "slots.json") if isinstance(s, dict)]
    missions = [m for m in _read_json_list(data_dir / "missions.json") if isinstance(m, dict)]
    posts: list[dict] = []
    kassa = getattr(state, "kassa", None)
    if kassa is not None:
        posts = [{"id": p.get("id"), "tab": p.get("tab"), "status": p.get("status", "open")}
                 for p in kassa.load_posts()]
    gov = {"meetings": 0, "motions": 0, "votes": 0}
    for m in _read_json_list(data_dir / "meetings.json"):
        if not isinstance(m, dict):
            continue
        gov["meetings"] += 1
        for motion in m.get("motions", []) or []:
            gov["motions"] += 1
            votes = motion.get("votes", {})
            if isinstance(votes, dict):
                gov["votes"] += len(votes)
    snap = EvidenceSnapshot(as_of=now, agents=agents, seeds=seeds, agreements=agreements,
                            missions=missions, slots=slots, posts=posts, governance=gov)
    snap.built_ms = round((time.perf_counter() - t0) * 1000, 1)
    return snap


# ── cache ────────────────────────────────────────────────────────────────────

_lock = threading.RLock()
_cache: dict[str, Any] = {"snap": None, "stamp": None, "at": 0.0}


def get_snapshot(state: Any, *, now: datetime | None = None) -> EvidenceSnapshot:
    """Cached snapshot (stamp-keyed, 60 s ceiling). Passing ``now`` pins the clock and bypasses
    the cache entirely (tests and the reproducibility proof): a pinned build is never stored."""
    if now is not None:
        return build_snapshot(state, now)
    with _lock:
        stamp = _stamp(state)
        mono = time.monotonic()
        snap = _cache["snap"]
        if snap is not None and _cache["stamp"] == stamp and mono - _cache["at"] < SNAPSHOT_TTL_S:
            return snap
        snap = build_snapshot(state)
        _cache.update(snap=snap, stamp=stamp, at=mono)
        return snap


def invalidate() -> None:
    """Drop the in-memory snapshot. Authoritative state is untouched."""
    with _lock:
        _cache.update(snap=None, stamp=None, at=0.0)
