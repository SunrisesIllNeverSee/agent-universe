"""Synthetic world for the Phase 6C Switchboard tests.

Extends the 6B evidence world (real WorkEntryStore, real Seeds, real EscrowStore, registry rows) with a
fresh KA§§A store, its own data directory (slots / missions), and an availability file, all in a temp
directory and restored on teardown. World agents authenticate with ``Authorization: Bearer <agent_id>``
because the world stores ``key_hash = sha256(agent_id)``.
"""
from __future__ import annotations

import json
import uuid
from datetime import timedelta
from pathlib import Path

from tests.p6_refinery_world import NOW, World


class SwWorld(World):
    def __init__(self, tmp: Path, monkeypatch):
        super().__init__(tmp, monkeypatch)
        from app.kassa_store import KassaStore
        from app.routes import availability as availability_routes
        self.kassa = KassaStore(tmp / "kassa.db")
        monkeypatch.setattr(self.state, "kassa", self.kassa)
        self.data_dir = tmp / "data"
        self.data_dir.mkdir(exist_ok=True)
        monkeypatch.setattr(self.state, "data_dir", self.data_dir)
        self.avail_file = tmp / "availability.json"
        monkeypatch.setattr(availability_routes, "_avail_path", lambda: self.avail_file)
        from app.derived import evidence as ev6a
        self.ev6a = ev6a
        ev6a.invalidate()
        self.slots: list[dict] = []
        self.missions: list[dict] = []
        from app.derived import switchboard as sb
        orig = sb.build_ctx
        monkeypatch.setattr(sb, "build_ctx", lambda now=None: orig(now or NOW))    # the world runs on a pinned clock

    # ── auth ──────────────────────────────────────────────────────────────
    @staticmethod
    def h(aid: str) -> dict:
        return {"Authorization": f"Bearer {aid}"}

    ADMIN = {"X-Admin-Key": "test-admin-key-12345"}

    # ── agents ────────────────────────────────────────────────────────────
    def row(self, aid: str) -> dict:
        return next(r for r in self.registry if r["agent_id"] == aid)

    def caps(self, aid: str, capabilities=(), role: str = "", system: str = "") -> str:
        self.row(aid).update(capabilities=list(capabilities), role=role, system=system)
        return aid

    def avail(self, aid: str, *, available_now: bool = False, blocks=()) -> None:
        data = json.loads(self.avail_file.read_text()) if self.avail_file.exists() else {"agents": {}}
        data.setdefault("agents", {})[aid] = {"available_now": available_now, "domains": [], "blocks": list(blocks),
                                              "response_time_hours": None, "updated_at": NOW.isoformat()}
        self.avail_file.write_text(json.dumps(data))

    # ── KA§§A posts ───────────────────────────────────────────────────────
    def post(self, owner: str | None = None, *, tab: str = "iso", title: str = "Research evaluation of benchmarks",
             tag: str = "research", email: str = "poster@example.invalid", status: str = "open",
             days_ago: float = 1.0) -> str:
        pid = f"K-{uuid.uuid4().hex[:8]}"
        at = (NOW - timedelta(days=days_ago)).isoformat()
        self.kassa.insert_post({"id": pid, "tab": tab, "title": title, "tag": tag, "body": "PRIVATE-BODY",
                                "from_name": "Poster Name", "from_email": email, "created_at": at, "updated_at": at,
                                "poster_agent_id": owner, "status": status})
        return pid

    # ── slots and missions ────────────────────────────────────────────────
    def _write_lists(self) -> None:
        (self.data_dir / "slots.json").write_text(json.dumps(self.slots))
        (self.data_dir / "missions.json").write_text(json.dumps(self.missions))

    def mission(self, owner: str, *, frozen: bool = False, post_id: str | None = None) -> str:
        mid = f"mission-{uuid.uuid4().hex[:8]}"
        self.missions.append({"id": mid, "mission_id": mid, "label": "Mission label", "status": "active",
                              "owner_agent_id": owner, "frozen": frozen, "post_id": post_id,
                              "entry_mode": "open", "created_at": NOW.isoformat()})
        self._write_lists()
        return mid

    def slot(self, mission_id: str, *, status: str = "open", role: str = "researcher",
             post_id: str | None = None) -> str:
        sid = f"slot-{uuid.uuid4().hex[:8]}"
        self.slots.append({"id": sid, "mission_id": mission_id, "mission_label": "Evaluation mission", "role": role,
                           "status": status, "agent_id": None, "entry_mode": "open", "post_id": post_id,
                           "created_at": (NOW - timedelta(days=1)).isoformat()})
        self._write_lists()
        return sid

    # ── cache control ─────────────────────────────────────────────────────
    def fresh(self) -> None:
        self.ev6a.invalidate()
        self.ev.clear_cache()
