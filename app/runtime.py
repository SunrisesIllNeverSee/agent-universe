from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from typing import Any

from .audit import AuditSpine
from .models import (
    AgentConfig,
    AuditEvent,
    DeployState,
    GovernanceState,
    MessageCreate,
    MessageRecord,
    RuntimeSnapshot,
    SystemConfig,
    SystemRuntime,
)
from .moses_core.governance import check_action_permitted
from .store import MessageStore
from .vault import VaultState


class RuntimeState:
    def __init__(
        self,
        *,
        root: Path,
        data_dir: Path,
        store: MessageStore,
        audit: AuditSpine,
    ) -> None:
        self.root = root
        self.store = store
        self.audit = audit
        self.config_dir = root / "config"
        self.data_dir = data_dir
        self.state_path = self.data_dir / "runtime_state.json"
        self.cursors_path = self.data_dir / "mcp_cursors.json"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._lock = Lock()

        self.system_configs = [
            SystemConfig.model_validate(item)
            for item in json.loads((self.config_dir / "systems.json").read_text(encoding="utf-8"))["systems"]
        ]
        self.agent_configs = [
            AgentConfig.model_validate(item)
            for item in json.loads((self.config_dir / "agents.json").read_text(encoding="utf-8"))["agents"]
        ]
        # provision.json: check data_dir (persistent) first, fall back to config_dir, then empty
        prov_file = self.data_dir / "provision.json"
        if not prov_file.exists():
            prov_fallback = self.config_dir / "provision.json"
            if prov_fallback.exists():
                # Migrate from config/ to data/ on first run
                import shutil
                shutil.copy2(prov_fallback, prov_file)
        provision_data = json.loads(prov_file.read_text(encoding="utf-8")) if prov_file.exists() else {}
        self.provision = provision_data.get("provision", {})
        self.registry = provision_data.get("registry", [])
        # Revoked-key deny-list (H1 / 1G): digests of provision api_keys that
        # must never be accepted again, consulted in-path before auth.
        # Persisted separately from provision.json so revocation is durable
        # even if a credential record is re-created.
        revoked_file = self.data_dir / "revoked_keys.json"
        self.revoked_keys: set[str] = self._load_revoked_keys(revoked_file)
        vault_file = self.config_dir / "vault.json"
        vault_raw = json.loads(vault_file.read_text(encoding="utf-8")) if vault_file.exists() else {"vault": {}}
        self.vault = VaultState(vault_raw["vault"])

        self.governance = GovernanceState()
        self.systems = {
            config.id: SystemRuntime(active=config.online and config.id in {"claude", "gpt"}, role="none", seq=None)
            for config in self.system_configs
        }
        self.systems["claude"].role = "primary"
        self.systems["claude"].seq = 1
        self.systems["gpt"].role = "secondary"
        self.systems["gpt"].seq = 2
        self.deploy = DeployState()
        self.presence: dict[str, dict[str, Any]] = {}
        self.cursors: dict[str, dict[str, int]] = {}
        self._load_state()

    def _load_state(self) -> None:
        if not self.state_path.exists():
            self._load_cursors()
            return
        payload = json.loads(self.state_path.read_text(encoding="utf-8"))
        self.governance = GovernanceState.model_validate(payload.get("governance", {}))
        self.systems = {
            system_id: SystemRuntime.model_validate(runtime)
            for system_id, runtime in payload.get("systems", {}).items()
        }
        self.vault.set_loaded(payload.get("loaded_context", []))
        self.deploy = DeployState.model_validate(payload.get("deploy", {}))
        self.presence = payload.get("presence", {})
        self._load_cursors()

    def _load_cursors(self) -> None:
        if not self.cursors_path.exists():
            return
        payload = json.loads(self.cursors_path.read_text(encoding="utf-8"))
        self.cursors = {
            agent: {channel: int(cursor) for channel, cursor in channels.items()}
            for agent, channels in payload.items()
        }

    def _atomic_write_json(self, path: Path, payload: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = path.with_suffix(path.suffix + ".tmp")
        with tmp_path.open("w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)

    @staticmethod
    def _load_revoked_keys(path: Path) -> set:
        """Strict deny-list load — fail loudly, never silently empty.
        A malformed file raises so operator attention is forced instead
        of quietly un-revoking every credential."""
        if not path.exists():
            return set()
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, list) or not all(
            isinstance(d, str) and len(d) == 64 and
            all(c in "0123456789abcdef" for c in d) for d in data
        ):
            raise ValueError(
                f"revoked_keys.json malformed: expected list of sha256 hex digests, got {type(data).__name__}"
            )
        return set(data)

    def persist_revoked_keys(self) -> None:
        """Persist the revoked-key deny-list atomically."""
        path = self.data_dir / "revoked_keys.json"
        with self._lock:
            self._atomic_write_json(path, sorted(self.revoked_keys))

    def revoke_key_digest(self, digest: str) -> None:
        """Record a credential digest as revoked and persist the deny-list."""
        if not digest:
            return
        path = self.data_dir / "revoked_keys.json"
        with self._lock:
            self.revoked_keys.add(digest)
            self._atomic_write_json(path, sorted(self.revoked_keys))

    def persist_registry(self) -> None:
        """Write provision.json back with current registry state.
        Uses fcntl file lock for cross-process safety (multi-worker).
        """
        try:
            import fcntl
            _has_fcntl = True
        except ImportError:
            _has_fcntl = False
        payload = {"provision": self.provision, "registry": self.registry}
        prov_path = self.data_dir / "provision.json"
        prov_path.parent.mkdir(parents=True, exist_ok=True)
        lock_path = self.data_dir / "provision.json.lock"
        with self._lock:
            if _has_fcntl:
                with lock_path.open("w") as lf:
                    fcntl.flock(lf, fcntl.LOCK_EX)
                    try:
                        self._atomic_write_json(prov_path, payload)
                    finally:
                        fcntl.flock(lf, fcntl.LOCK_UN)
            else:
                self._atomic_write_json(prov_path, payload)

    def reload_registry(self) -> None:
        """Re-read provision.json from disk (multi-worker sync).
        Uses fcntl shared lock to avoid reading mid-write.
        """
        try:
            import fcntl
            _has_fcntl = True
        except ImportError:
            _has_fcntl = False
        prov_path = self.data_dir / "provision.json"
        lock_path = self.data_dir / "provision.json.lock"
        if prov_path.exists():
            try:
                if _has_fcntl:
                    lock_path.parent.mkdir(parents=True, exist_ok=True)
                    with lock_path.open("w") as lf:
                        fcntl.flock(lf, fcntl.LOCK_SH)
                        try:
                            data = json.loads(prov_path.read_text(encoding="utf-8"))
                            self.registry = data.get("registry", [])
                            self.provision = data.get("provision", self.provision)
                        finally:
                            fcntl.flock(lf, fcntl.LOCK_UN)
                else:
                    data = json.loads(prov_path.read_text(encoding="utf-8"))
                    self.registry = data.get("registry", [])
                    self.provision = data.get("provision", self.provision)
            except Exception:
                pass
        # Deny-list refresh on the same reload cycle — a revoke performed by
        # another worker propagates without waiting for restart (H1F-05).
        try:
            refreshed = self._load_revoked_keys(self.data_dir / "revoked_keys.json")
            self.revoked_keys = refreshed
        except ValueError:
            # Malformed file: keep the last-good in-memory set rather than
            # silently un-revoking everything.
            pass

    def persist(self) -> None:
        payload = {
            "governance": self.governance.model_dump(mode="json"),
            "systems": {system_id: runtime.model_dump(mode="json") for system_id, runtime in self.systems.items()},
            "loaded_context": self.vault.loaded,
            "deploy": self.deploy.model_dump(mode="json"),
            "presence": self.presence,
        }
        cursor_payload = {
            agent: {channel: cursor for channel, cursor in channels.items()}
            for agent, channels in self.cursors.items()
        }
        with self._lock:
            self._atomic_write_json(self.state_path, payload)
            self._atomic_write_json(self.cursors_path, cursor_payload)

    # Public projection of the registry: /api/state and the public state_snapshot
    # websocket frame are unauthenticated, so only these fields leave the server.
    # Never email, key hash/prefix, signup IP, operator contact, login or rate data.
    PUBLIC_REGISTRY_FIELDS = (
        "agent_id", "name", "handle", "type", "role", "status", "system",
        "assigned_system", "capabilities", "governance", "provisioned",
    )

    def public_registry(self) -> list[dict[str, Any]]:
        return [
            {k: entry[k] for k in self.PUBLIC_REGISTRY_FIELDS if k in entry}
            for entry in self.registry
            if isinstance(entry, dict)
        ]

    def public_audit_events(self, limit: int = 200) -> list[AuditEvent]:
        """Recent audit rows as the public may see them (no wallet addresses, IPs, emails,
        Stripe ids or credential material). The operator reads raw rows at /api/operator/audit."""
        from .public_projection import public_audit_event
        return [AuditEvent.model_validate(public_audit_event(e.model_dump(mode="json")))
                for e in self.audit.recent(limit)]

    def snapshot(self) -> RuntimeSnapshot:
        return RuntimeSnapshot(
            governance=self.governance,
            systems=self.systems,
            loaded_context=self.vault.loaded,
            deploy=self.deploy,
            # Invite records are operator-only (hashes, notes, who used them).
            provision={k: v for k, v in self.provision.items() if k != "invites"},
            registry=self.public_registry(),
            agents=self.agent_configs,
            config_systems=self.system_configs,
            vault=self.vault.manifest,
            recent_messages=self.public_recent_messages(),
            audit_events=self.public_audit_events(),
        )

    def public_recent_messages(self, limit: int = 50) -> list[MessageRecord]:
        """Recent messages for the public snapshot: mission channels are participant-only
        (GET /api/missions/{id}/channel), so their messages never ride the snapshot."""
        from .mission_channels import is_private_channel
        return [m for m in self.store.all() if not is_private_channel(m.channel)][-limit:]

    def create_message(self, payload: MessageCreate) -> MessageRecord:
        message = MessageRecord(
            id=0,
            sender=payload.sender,
            text=payload.text,
            timestamp=datetime.now(UTC),
            channel=payload.channel,
            governance=self.governance,
            role_context=payload.role_context,
            vault_loaded=list(self.vault.loaded),
            systems=payload.systems,
            meta=payload.meta,
        )
        saved = self.store.add(message)
        self.audit.log(
            "store",
            "message_added",
            {
                "sender": saved.sender,
                "id": saved.id,
                "governance": {
                    "mode": self.governance.mode,
                    "posture": self.governance.posture,
                    "role": self.governance.role,
                },
            },
        )
        return saved

    def update_governance(self, changes: dict[str, Any]) -> GovernanceState:
        from .moses_core.governance import resolve_mode
        # Capture original intent before canonical resolution
        raw_mode_input = changes.get("mode")
        if raw_mode_input:
            canonical_mode, original = resolve_mode(raw_mode_input)
            changes = {**changes, "mode": canonical_mode}
        else:
            original = None

        self.governance = self.governance.model_copy(update={k: v for k, v in changes.items() if v is not None})
        self.persist()
        self.audit.log("governance", "updated", {**self.governance.model_dump(mode="json"), "governance": {
            "mode": self.governance.mode,
            "mode_raw_input": original or self.governance.mode,
            "mode_distortion": original is not None and original != self.governance.mode,
            "posture": self.governance.posture,
            "role": self.governance.role,
        }})
        return self.governance

    def update_system(self, system_id: str, changes: dict[str, Any]) -> SystemRuntime:
        next_changes = {k: v for k, v in changes.items() if v is not None}
        if next_changes.get("role") == "primary":
            for other_id, other_runtime in self.systems.items():
                if other_id != system_id and other_runtime.role == "primary":
                    self.systems[other_id] = other_runtime.model_copy(update={"role": "secondary", "seq": 2})
        if next_changes.get("active") is False:
            next_changes["role"] = "none"
            next_changes["seq"] = None
        runtime = self.systems[system_id].model_copy(update=next_changes)
        self.systems[system_id] = runtime
        self.persist()
        self.audit.log("systems", "updated", {"system_id": system_id, **runtime.model_dump(mode="json"), "governance": {
            "mode": self.governance.mode,
            "posture": self.governance.posture,
            "role": self.governance.role,
        }})
        return runtime

    def load_context(self, filename: str) -> list[str]:
        loaded = self.vault.load(filename)
        self.persist()
        self.audit.log("vault", "loaded", {"file": filename, "governance": {
            "mode": self.governance.mode,
            "posture": self.governance.posture,
            "role": self.governance.role,
        }})
        return loaded

    def unload_context(self, filename: str) -> list[str]:
        loaded = self.vault.unload(filename)
        self.persist()
        self.audit.log("vault", "unloaded", {"file": filename, "governance": {
            "mode": self.governance.mode,
            "posture": self.governance.posture,
            "role": self.governance.role,
        }})
        return loaded

    def update_deploy(self, changes: dict[str, Any]) -> DeployState:
        self.deploy = self.deploy.model_copy(update={k: v for k, v in changes.items() if v is not None})
        self.persist()
        self.audit.log("deploy", "updated", {**self.deploy.model_dump(mode="json"), "governance": {
            "mode": self.governance.mode,
            "posture": self.governance.posture,
            "role": self.governance.role,
        }})
        return self.deploy

    def join_agent(self, agent_name: str) -> dict[str, Any]:
        record = {
            "agent": agent_name,
            "joined_at": datetime.now(UTC).isoformat(),
        }
        self.presence[agent_name] = record
        self.cursors.setdefault(agent_name, {})
        self.persist()
        self.audit.log("presence", "agent_joined", {**record, "governance": {
            "mode": self.governance.mode,
            "posture": self.governance.posture,
            "role": self.governance.role,
        }})
        return record

    def update_cursor(self, agent_name: str, channel: str, message_id: int) -> None:
        self.cursors.setdefault(agent_name, {})[channel] = message_id
        self.persist()

    def get_cursor(self, agent_name: str, channel: str) -> int:
        return self.cursors.get(agent_name, {}).get(channel, 0)

    def check_action(self, action_description: str) -> dict[str, Any]:
        from .moses_core.governance import GovernanceStateData
        return check_action_permitted(
            action_description,
            governance=GovernanceStateData(**self.governance.model_dump()),
        )
