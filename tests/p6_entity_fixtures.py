"""Literal-record builders for the 6A (Entity / Ecosystem) derivation tests.

Snapshots are built from plain dicts, so the pure derivation is tested with no app, no stores and
a pinned clock. Seed DOIs are explicit so provenance can be asserted exactly.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.derived.evidence import EvidenceSnapshot

NOW = datetime(2026, 10, 17, 12, 0, tzinfo=UTC)


def ts(days_ago: float = 0.0) -> str:
    return (NOW - timedelta(days=days_ago)).isoformat()


def agent(aid: str, *, status: str = "active", last_seen_days: float | None = 1, name: str | None = None,
          provisioned_days: float = 120) -> dict:
    return {"agent_id": aid, "name": name or f"Name-{aid}", "handle": aid, "status": status,
            "role": "builder", "system": "claude", "provisioned": ts(provisioned_days),
            "last_seen": ts(last_seen_days) if last_seen_days is not None else None}


def seed(doi: str, creator: str, *, source_type: str = "mission", source_id: str | None = None,
         days_ago: float = 1, parent: str | None = None, seed_type: str = "planted",
         meta: dict | None = None, creator_type: str = "AAI") -> dict:
    return {"_v": 1, "doi": doi, "content_hash": "h-" + doi, "seed_type": seed_type, "source_type": source_type,
            "source_id": source_id or doi, "creator_id": creator, "creator_type": creator_type,
            "parent_doi": parent, "created_at": ts(days_ago), "metadata": meta or {}}


def reg_seed(aid: str, days_ago: float = 100) -> dict:
    return seed(f"au:reg-{aid}", aid, source_type="registration", source_id=aid, days_ago=days_ago)


def agreement(aid: str, entrant: str, owner: str, state: str, dois: list[str], *, days_ago: float = 10,
              last_days_ago: float | None = None, origin: str | None = None, opp: str | None = None,
              mission_id: str | None = None) -> dict:
    return {"agreement_id": aid, "entrant": entrant, "owner": owner, "state": state, "entry_mode": "standard",
            "opportunity_ref": opp or f"post:{aid}", "origin": origin, "created_at": ts(days_ago),
            "last_activity_at": ts(days_ago if last_days_ago is None else last_days_ago),
            "mission_id": mission_id, "slot_id": None, "post_id": None, "seed_dois": list(dois)}


def slot(sid: str, mission: str, agent_id: str | None, *, status: str = "filled", days_ago: float = 5,
         role: str = "primary") -> dict:
    return {"id": sid, "mission_id": mission, "mission_label": f"Mission {mission}", "role": role,
            "status": status, "agent_id": agent_id, "filled_at": ts(days_ago) if agent_id else None,
            "created_at": ts(days_ago + 1)}


def mission(mid: str, owner: str | None = None, status: str = "active") -> dict:
    return {"id": mid, "mission_id": mid, "label": f"Mission {mid}", "status": status,
            "owner_agent_id": owner, "created_at": ts(20)}


def build(*, agents: list[dict], seeds: list[dict] | None = None, agreements: list[dict] | None = None,
          slots: list[dict] | None = None, missions: list[dict] | None = None,
          posts: list[dict] | None = None, governance: dict | None = None,
          with_registration: bool = True) -> EvidenceSnapshot:
    seeds = list(seeds or [])
    if with_registration:
        have = {s["creator_id"] for s in seeds if s["source_type"] == "registration"}
        seeds += [reg_seed(a["agent_id"]) for a in agents if a["agent_id"] not in have]
    return EvidenceSnapshot(
        as_of=NOW, agents={a["agent_id"]: a for a in agents}, seeds=seeds, agreements=list(agreements or []),
        missions=list(missions or []), slots=list(slots or []), posts=list(posts or []),
        governance=governance or {"meetings": 0, "motions": 0, "votes": 0})


def walk_keys(obj):
    """Every dict key at any depth."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k
            yield from walk_keys(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from walk_keys(v)
