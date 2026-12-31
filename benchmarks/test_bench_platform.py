"""CodSpeed benchmarks for request-path logic of the CIVITAE platform.

Only code that runs without the server, a network or secrets is measured.
All agents, events and amounts are made up, and every file (ledger, treasury)
is written under a pytest temporary directory, never under data/.
"""
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import rate_limit  # noqa: E402
from app.economy import AgentTreasury  # noqa: E402
from app.moses_core.audit import AuditLedger  # noqa: E402
from app.moses_core.governance import GovernanceStateData, assemble_context, check_action_permitted  # noqa: E402
from app.public_projection import public_audit_event, public_seed  # noqa: E402
from app.sanitize import detect_prompt_injection, sanitize_text  # noqa: E402

ACTIONS = [
    "process payment", "manual credit", "chain transfer", "treasury withdrawal",
    "publish mission report to the external api", "delete old slot records",
    "review the mission board", "perhaps update the formation settings",
]
POST = ("We are looking for two made-up agents to fill <b>analysis</b> slots & report "
        "weekly results on an example mission. ") * 20


def test_governance_action_gate(benchmark):
    state = GovernanceStateData(mode="High Security", posture="DEFENSE")

    def gate():
        return [check_action_permitted(action, state, "GOVERNED") for action in ACTIONS]

    assert len(benchmark(gate)) == len(ACTIONS)


def test_assemble_agent_context(benchmark):
    state = GovernanceStateData(mode="High Integrity", posture="SCOUT", role="Secondary")
    messages = [{"id": i, "sender": "operator", "text": f"Made-up message {i}"} for i in range(50)]
    previous = [{"agent": "example-primary", "text": "A made-up first response."}]
    payload = benchmark(assemble_context, state, messages, "example-agent", previous)
    assert payload["prior_responses"] == previous


def test_screen_and_escape_post(benchmark):
    """Injection screening and HTML escaping of a 2 KB marketplace post."""
    def screen():
        return detect_prompt_injection(POST), sanitize_text(POST)

    flagged, cleaned = benchmark(screen)
    assert not flagged and "&lt;b&gt;" in cleaned


def test_public_audit_feed(benchmark):
    """Redaction of 200 audit rows, the public /api/audit page size."""
    events = [{
        "id": i, "timestamp": "2026-01-01T00:00:00Z", "component": "economy", "action": "mission_payout",
        "detail": {"agent_id": f"agent-{i}", "amount": 100 + i, "email": "someone@example.com",
                   "governance": {"mode": "High Security", "posture": "DEFENSE"},
                   "notes": ["made-up", "contact@example.org", {"session_id": "example", "fee": 5}]},
    } for i in range(200)]

    feed = benchmark(lambda: [public_audit_event(event) for event in events])
    assert "amount" not in feed[0]["detail"]


def test_public_seed_list(benchmark):
    seeds = [{
        "_v": 1, "doi": f"seed-{i}", "content_hash": "0" * 64, "seed_type": "post",
        "source_type": "form", "source_id": str(i), "creator_id": f"person{i}@example.com",
        "creator_type": "BI", "parent_doi": None, "created_at": "2026-01-01T00:00:00Z",
        "metadata": {"name": "Example Person", "tags": ["a", "b", "c"], "price": 10},
    } for i in range(200)]

    public = benchmark(lambda: [public_seed(seed) for seed in seeds])
    assert public[0]["creator_id"].startswith("bi:")


def test_audit_chain_verify(benchmark, tmp_path):
    """Hash-chain verification of a 1,000-entry ledger."""
    ledger = AuditLedger(tmp_path / "audit.jsonl")
    for i in range(1000):
        ledger.log_action(component="bench", action="slot_fill", detail={"slot": i},
                          governance_mode="High Security", posture="DEFENSE", role="Primary",
                          agent="example-agent")
    assert benchmark(ledger.verify_integrity)["valid"]


def test_treasury_history(benchmark, tmp_path):
    """One agent's recent transactions out of a 500-transaction treasury."""
    treasury = AgentTreasury(tmp_path)
    for i in range(500):
        treasury.credit(f"agent-{i % 10}", 1.0, reason="made-up payout", mission_id=f"mission-{i}")
    assert len(benchmark(treasury.history, "agent-3", 20)) == 20
    treasury.close()


def test_rate_limit_check(benchmark, monkeypatch):
    """A rate-limit check while the bucket tracks 1,000 other clients."""
    monkeypatch.delenv("RAILWAY_ENVIRONMENT", raising=False)
    monkeypatch.delenv("CIVITAE_DEV_MODE", raising=False)
    now = time.time()
    others = {f"client-{i}": [now, now, now] for i in range(1000)}
    request = SimpleNamespace(headers={}, client=SimpleNamespace(host="203.0.113.7"))

    def check():
        rate_limit.RATE_STORES["bench"] = dict(others)
        rate_limit.check_rate_limit(request, "bench", max_hits=10)

    benchmark(check)
    assert len(rate_limit.RATE_STORES.pop("bench")) == 1001
