"""Audience allowlists for derived Refinery views (public | self | operator).

Explicit field tuples, never a deny list (mirrors ``app/public_projection.py``): a response is
built by copying only listed keys, then passed through ``scrub_private`` as defence in depth.
Nothing here can carry an email, wallet, balance, amount, fee, key or IP: the evidence rows
never contained them, and the counts are counts.
"""
from __future__ import annotations

from typing import Any

from app.public_projection import scrub_private

AUDIENCES = ("public", "self", "operator")

# Per-dimension public fields. Economic is level + freshness only (owner Q10, ledger privacy).
PUBLIC_DIMENSION_FIELDS: dict[str, tuple[str, ...]] = {
    "work": ("state", "evidence_level", "counts", "freshness", "explain", "inputs"),
    "economic": ("state", "evidence_level", "freshness"),
    "network": ("state", "evidence_level", "counts", "freshness", "explain", "inputs"),
    "attention": ("state", "evidence_level", "freshness", "explain"),
    "knowledge": ("state", "evidence_level", "counts", "freshness", "explain", "inputs", "proxy"),
    "trust": ("state", "evidence_level", "counts", "freshness", "explain", "inputs", "derived_from"),
}
PUBLIC_COUNT_FIELDS: dict[str, tuple[str, ...]] = {
    "work": ("accepted_outcomes", "distinct_counterparties", "by_class", "by_evidence_class"),
    "economic": (),
    "network": ("distinct_counterparties", "repeat_relationships", "referrals_led_to_outcome", "by_type"),
    "attention": (),
    "knowledge": ("authored", "replied_by_others"),
    "trust": ("accepted", "terminated", "disputed", "open_disputes", "evidence_gaps", "anchored_completed"),
}
PUBLIC_INPUT_FIELDS = ("count", "refs", "truncated")
SELF_EXTRA_DIMENSION_FIELDS = ("counts", "explain", "inputs", "excluded")      # economic gains these for self/operator
SELF_INPUT_FIELDS = PUBLIC_INPUT_FIELDS + ("agreement_ids", "receipt_ids")
FRESHNESS_FIELDS = ("latest_evidence_at", "recent_window_days", "recent_count", "state")
PUBLIC_ECONOMIC_FRESHNESS = ("latest_evidence_at", "state")    # day precision, no recent count

PUBLIC_SUBJECT_FIELDS = ("node_id", "handle", "status")

RANK_ORDER: dict[str, list[str]] = {
    "work": ["evidence_level", "accepted_outcomes", "distinct_counterparties"],
    "economic": ["evidence_level"],
    "network": ["evidence_level", "distinct_counterparties", "repeat_relationships"],
    "attention": [],
    "knowledge": ["evidence_level", "replied_by_others"],
    "trust": ["evidence_level", "accepted", "disputed (fewer first)"],
}
_LEVEL = {"none": 0, "thin": 1, "established": 2}


def _pick(src: dict, keys: tuple[str, ...]) -> dict:
    return {k: src[k] for k in keys if k in src}


def project_dimension(name: str, d: dict, audience: str) -> dict:
    if audience == "public":
        out = _pick(d, PUBLIC_DIMENSION_FIELDS[name])
        if "counts" in out:
            out["counts"] = _pick(d["counts"], PUBLIC_COUNT_FIELDS[name])
        if "inputs" in out:
            out["inputs"] = _pick(d["inputs"], PUBLIC_INPUT_FIELDS)
        if name == "economic":
            out["freshness"] = _pick(d["freshness"], PUBLIC_ECONOMIC_FRESHNESS)
            if out["freshness"].get("latest_evidence_at"):
                out["freshness"]["latest_evidence_at"] = str(out["freshness"]["latest_evidence_at"])[:10]
        else:
            out["freshness"] = _pick(d["freshness"], FRESHNESS_FIELDS)
        return out
    out = _pick(d, PUBLIC_DIMENSION_FIELDS[name] + SELF_EXTRA_DIMENSION_FIELDS)
    out["freshness"] = _pick(d["freshness"], FRESHNESS_FIELDS)
    if "inputs" in out:
        out["inputs"] = _pick(d["inputs"], SELF_INPUT_FIELDS)
    return out


def project_profile(snap: Any, prof: dict, audience: str, *, status: str, node_id: str, handle: str | None,
                    thresholds: dict, notes: list[str], derivation: dict, excluded_work: dict) -> dict:
    if audience not in AUDIENCES:
        raise ValueError("unknown audience")
    dims = {n: project_dimension(n, prof["dimensions"][n], audience) for n in prof["dimensions"]}
    by_dim = {n: dict(prof["dimensions"][n]["excluded"]) for n in ("work", "network", "knowledge")}
    if audience != "public":
        by_dim["economic"] = dict(prof["dimensions"]["economic"]["excluded"])
    body = {
        "subject": _pick({"node_id": node_id, "handle": handle, "status": status}, PUBLIC_SUBJECT_FIELDS),
        "dimensions": dims,
        "evidence_quality": {"excluded": dict(excluded_work), "excluded_by_dimension": by_dim},
        "thresholds": thresholds,
        "notes": list(notes),
        "derivation": derivation,
    }
    return scrub_private(body)


def rank_row(dim: str, node_id: str, handle: str | None, d: dict) -> dict:
    row: dict[str, Any] = {"node_id": node_id, "handle": handle, "dimension": dim,
                           "evidence_level": d["evidence_level"], "state": d["state"],
                           "freshness": {"state": d["freshness"]["state"]}}
    keys = PUBLIC_COUNT_FIELDS[dim]
    if keys:
        row["counts"] = _pick(d["counts"], keys)
    return scrub_private(row)


def rank_sort_key(dim: str, row: dict) -> tuple:
    lvl = -_LEVEL.get(row["evidence_level"], 0)
    c = row.get("counts") or {}
    if dim == "work":
        return (lvl, -c.get("accepted_outcomes", 0), -c.get("distinct_counterparties", 0), row["node_id"])
    if dim == "network":
        return (lvl, -c.get("distinct_counterparties", 0), -c.get("repeat_relationships", 0), row["node_id"])
    if dim == "knowledge":
        return (lvl, -c.get("replied_by_others", 0), row["node_id"])
    if dim == "trust":
        return (lvl, -c.get("accepted", 0), c.get("disputed", 0), row["node_id"])
    return (lvl, row["node_id"])        # economic: level only; counts are private, so no count tie-break


_OPERATOR_ITEM_FIELDS = ("kind", "ref", "counterparty", "at", "doi", "klass", "evidence_class", "agreement_id",
                         "receipt_id", "relation_type", "operator_assigned", "decision", "reason")


def operator_item(item: Any) -> dict:
    return scrub_private({k: getattr(item, k) for k in _OPERATOR_ITEM_FIELDS})
