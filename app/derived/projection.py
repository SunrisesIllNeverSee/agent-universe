"""Audience allowlists, config loading and the derivation header for derived views.

Mirrors ``app.public_projection``: every response is built by copying an explicit field tuple
(never a deny list), and free-form text passes through ``scrub_private``. Three audiences:

* ``public``   - no credential. Allowlisted public fields only.
* ``self``     - an agent credential on a caller-bound route (no id parameter).
* ``operator`` - ``X-Admin-Key`` on an ``/api/operator/...`` route.

Never in any public field: emails, wallets, balances, amounts, fees, IPs, key material.
"""
from __future__ import annotations

import hashlib
import json
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

from app.data_paths import project_root
from app.public_projection import scrub_private

PUBLIC, SELF, OPERATOR = "public", "self", "operator"

# ── config (hashed into every response) ──────────────────────────────────────

_cfg_lock = threading.Lock()
_cfg_cache: dict[str, tuple[tuple[int, int], dict, str]] = {}


def config_path(name: str) -> Path:
    """Config lives in the repo's ``config/`` (not the data dir), like the other runtime configs."""
    return project_root() / "config" / name


def load_config(name: str) -> tuple[dict, str]:
    """(parsed JSON, sha256 of the file bytes). Re-read only when the file changes."""
    path = config_path(name)
    st = path.stat()
    stamp = (st.st_mtime_ns, st.st_size)
    with _cfg_lock:
        hit = _cfg_cache.get(name)
        if hit and hit[0] == stamp:
            return hit[1], hit[2]
        raw = path.read_bytes()
        cfg = json.loads(raw.decode("utf-8"))
        digest = hashlib.sha256(raw).hexdigest()
        _cfg_cache[name] = (stamp, cfg, digest)
        return cfg, digest


def combined_config_hash(*names: str) -> str:
    """One hash for a view that depends on several config files (names hashed in given order)."""
    h = hashlib.sha256()
    for n in names:
        h.update(n.encode())
        h.update(load_config(n)[1].encode())
    return h.hexdigest()


# ── derivation header ────────────────────────────────────────────────────────

def digest_ids(ids: Iterable[str]) -> str:
    """sha256 over the sorted, de-duplicated input identifiers (the reproducibility anchor)."""
    h = hashlib.sha256()
    for i in sorted(set(str(x) for x in ids)):
        h.update(i.encode("utf-8"))
        h.update(b"\n")
    return h.hexdigest()


def derivation(kind: str, *, version: str, config_hash: str, as_of: datetime,
               inputs_digest: str, evidence_counts: dict[str, int]) -> dict[str, Any]:
    """The header every derived response carries (plan 5.2)."""
    return {
        "read_only": True,
        "derived": True,
        "kind": kind,
        "version": version,
        "config_hash": config_hash,
        "as_of": as_of.isoformat(),
        "inputs_digest": inputs_digest,
        "evidence_counts": dict(evidence_counts),
    }


# ── allowlist projection ─────────────────────────────────────────────────────

def project(view: dict[str, Any], fields: tuple[str, ...]) -> dict[str, Any]:
    """Copy only the listed keys; free-form values are scrubbed of private keys / external emails."""
    return {k: scrub_private(view[k]) if isinstance(view[k], (dict, list, str)) else view[k]
            for k in fields if k in view}


# 6A: public node view (plan 6.3). Self adds candidate_memberships / own counts; operator adds
# exclusion_reasons. Nothing else is ever copied from the registry row.
PUBLIC_ENTITY_FIELDS = ("entity_id", "entity_type", "canonical_name", "verification_state")
PUBLIC_NODE_FIELDS = (
    "node_id", "entity_id", "root_seed_doi", "root_anchor", "node_origin", "status",
    "created_at", "last_activity_at", "read_only", "derived", "secondary_seed_count",
)
SELF_NODE_EXTRA_FIELDS = ("candidate_memberships", "dormancy", "own_relation_counts")
OPERATOR_NODE_EXTRA_FIELDS = ("exclusion_reasons",)

PUBLIC_RELATION_FIELDS = (
    "relation_id", "source_node_id", "target_node_id", "target_entity_ref", "relation_type",
    "basis", "directed", "economic_terms_id", "provenance", "evidence_count",
    "created_at", "last_activity_at",
)

PUBLIC_TEAM_FIELDS = ("team_id", "mission_id", "label", "role", "member_count", "status")

PUBLIC_DISTRICT_FIELDS = (
    "id", "label", "zone", "blurb", "tile_count", "status_counts", "layers",
    "active_agents_30d", "pulse_24h",
)
PUBLIC_TILE_FIELDS = ("id", "hex", "label", "district", "surface", "kind", "status")
# Seeds-as-stars (World sky): public Seed fields only. No creator, no amounts, no metadata, no free text.
PUBLIC_STAR_FIELDS = ("id", "kind", "district_id", "created_day", "recent", "parent_ids", "source_type")
PUBLIC_TILE_ACTIVITY_FIELDS = ("seeds", "seeds_30d", "pulse_24h")
