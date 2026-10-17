"""Synthetic evidence world for the Phase 6B Refinery tests.

Builds REAL authoritative records (a real WorkEntryStore with real Seeds in a temp Seed file, a
real EscrowStore, registry rows) and points the app singleton at them, so the Refinery is
tested over the same stores production uses. Everything is restored on teardown.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

NOW = datetime(2026, 10, 17, 12, 0, tzinfo=UTC)


def _default_ip(aid: str) -> str:
    """Stable, distinct-per-agent signup IP. (builtin hash() is salted per process, so two agents
    could collide on one IP and be treated as one operator: a flaky fixture, not a rule.)"""
    d = hashlib.sha256(aid.encode()).digest()
    return f"198.51.{d[0]}.{d[1] % 250 + 1}"


class World:
    def __init__(self, tmp: Path, monkeypatch):
        from app import seeds as seeds_mod
        from app.deps import state
        from app.derived import refinery_evidence as ev
        from app.escrow import EscrowStore
        from app.workentry_store import WorkEntryStore, default_seed_fn

        self.tmp = tmp
        self.state = state
        self.clock = {"now": NOW}
        self.seeds_file = tmp / "seeds.jsonl"
        monkeypatch.setattr(seeds_mod, "SEEDS_FILE", str(self.seeds_file))
        clock = self.clock

        class _ClockDatetime(datetime):
            @classmethod
            def now(cls, tz=None):          # Seeds are stamped by the world clock, not the wall clock
                return clock["now"]

        monkeypatch.setattr(seeds_mod, "datetime", _ClockDatetime)
        self.seed_fn = default_seed_fn
        self.we_db = tmp / "workentry.db"
        self.esc_db = tmp / "escrow.db"
        self.store = WorkEntryStore(self.we_db, seed_fn=default_seed_fn, clock=lambda: self.clock["now"])
        self.escrow = EscrowStore(self.esc_db)
        self.registry: list[dict] = []
        monkeypatch.setattr(state, "workentry", self.store)
        monkeypatch.setattr(state, "escrow", self.escrow)
        monkeypatch.setattr(state.runtime, "registry", self.registry)
        ev.clear_cache()
        self.ev = ev
        self.monkeypatch = monkeypatch

    # ── agents ────────────────────────────────────────────────────────────
    def agent(self, aid: str, *, contact: str | None = None, ip: str | None = None, status: str = "active",
              last_seen: datetime | None = None, provisioned: datetime | None = None) -> str:
        self.registry.append({
            "agent_id": aid, "handle": aid, "name": aid, "type": "agent", "status": status,
            "email": f"{aid}@signomy.xyz", "provisioned": (provisioned or NOW - timedelta(days=60)).isoformat(),
            "last_seen": (last_seen or NOW - timedelta(days=1)).isoformat(),
            "operator_contact": contact if contact is not None else f"{aid}-op@example.invalid",
            "signup_ip": ip if ip is not None else _default_ip(aid),
            "key_hash": hashlib.sha256(aid.encode()).hexdigest(),
        })
        return aid

    def real_agent(self, client) -> dict:
        """Sign up a real agent through the API (real key), then attach its registry row to the world.
        Signup reloads the registry from disk, so the world list is re-attached afterwards."""
        from tests.test_p4_entry_api import _agent
        a = _agent(client)
        entry = next(r for r in self.state.runtime.registry if r.get("agent_id") == a["id"])
        self.state.runtime.registry = self.registry
        self.registry.append(entry)
        return a

    # ── Agreements ────────────────────────────────────────────────────────
    def outcome(self, entrant: str, owner: str, *, days_ago: float = 5, completer: str | None = None,
                mission: str | None = None, klass_post: str | None = None, evidence_class: str | None = None,
                complete: bool = True, force: bool = False, seed_fn=None) -> str:
        """An open-mode Agreement filed, accepted, activated and (optionally) completed at NOW - days_ago."""
        self.clock["now"] = NOW - timedelta(days=days_ago, hours=1)
        mission = mission or f"mission-{uuid.uuid4().hex[:8]}"
        kw = dict(entrant=entrant, owner=owner, opportunity_ref=f"mission:{mission}", entry_mode="open",
                  objects={"mission_id": mission, **({"post_id": klass_post} if klass_post else {})},
                  terms={"delivery_evidence_class": evidence_class} if evidence_class else None)
        if force:
            kw.update(entry_mode="standard", origin="force_assign", assigned_by="operator:admin")
            out = self.store.file_entry(**kw)
            aid = out["agreement"]["agreement_id"]
            self.store.accept(aid, actor=entrant)
            self.store.activate(aid, actor=entrant)
        else:
            kw["auto_activate"] = True
            out = self.store.file_entry(**kw)
            aid = out["agreement"]["agreement_id"]
        if complete:
            self.clock["now"] = NOW - timedelta(days=days_ago)
            self.store.complete(aid, actor=completer or owner)
        return aid

    # ── other evidence ────────────────────────────────────────────────────
    def seed(self, **kw) -> dict:
        return self.seed_fn(**kw)

    def task_close(self, agent: str, closer: str, task_id: str | None = None) -> dict:
        task_id = task_id or f"task-{uuid.uuid4().hex[:8]}"
        return self.seed(source_type="task_close", source_id=task_id, creator_id=closer, creator_type="BI",
                         seed_type="grown", metadata={"task_id": task_id, "agent_id": agent, "exp_awarded": 10,
                                                      "payout": 123.45})

    def forum_thread(self, author: str) -> str:
        tid = f"th-{uuid.uuid4().hex[:8]}"
        self.seed(source_type="forum_thread", source_id=tid, creator_id=author, creator_type="AAI",
                  seed_type="planted", metadata={"title": "t", "category": "general"})
        return tid

    def forum_reply(self, thread_id: str, replier: str) -> dict:
        return self.seed(source_type="forum_reply", source_id=f"rp-{uuid.uuid4().hex[:8]}", creator_id=replier,
                         creator_type="AAI", seed_type="grown", metadata={"thread_id": thread_id})

    def settle(self, poster: str, agent: str, *, amount: float = 4242.31, mission: str | None = None,
               dispute: bool = False, refund: bool = False, seed: bool = True) -> dict:
        """Fund + hold an escrow and release to ``agent`` (with the escrow_released Seed)."""
        mission = mission or f"mission-{uuid.uuid4().hex[:8]}"
        e = self.escrow.fund(poster_id=poster, amount=amount, source="operator", mission_id=mission)
        self.escrow.hold(e["escrow_id"], mission_id=mission)
        res = self.escrow.reserve_release(e["escrow_id"], agent_id=agent, gross=amount / 2)
        rel = res["release"]
        if seed:
            self.seed(source_type="escrow_released", source_id=e["escrow_id"], creator_id="operator",
                      creator_type="BI", seed_type="grown",
                      metadata={"action": "escrow_released", "escrow_id": e["escrow_id"], "agent_id": agent,
                                "release_id": rel["release_id"], "amount": amount, "gross": amount / 2})
        if dispute:
            self.escrow.dispute(e["escrow_id"], by=poster, reason="x")
        if refund:
            self.escrow.reserve_refund(e["escrow_id"])
        return {"escrow_id": e["escrow_id"], "release_id": rel["release_id"], "mission": mission}

    # ── views ─────────────────────────────────────────────────────────────
    def profile(self, aid: str, audience: str = "public") -> dict:
        from app.derived import refinery
        return refinery.get_profile(aid, audience, now=NOW)

    def dim(self, aid: str, name: str, audience: str = "public") -> dict:
        return self.profile(aid, audience)["dimensions"][name]

    def file_bytes(self) -> dict[str, bytes]:
        out = {}
        for p in (self.seeds_file, self.we_db, Path(f"{self.we_db}-wal"), self.esc_db, Path(f"{self.esc_db}-wal")):
            out[p.name] = p.read_bytes() if p.exists() else b""
        return out


def strip_as_of(body):
    """Drop derivation.as_of (the only wall-clock field) for reproducibility comparisons."""
    return json.loads(json.dumps(body, sort_keys=True).replace(NOW.isoformat(), "NOW"))
