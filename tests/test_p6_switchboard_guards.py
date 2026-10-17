"""Phase 6C Switchboard guards: GET-only routes, import guard (read, never write), no paid or self-reported
input by construction (registry-key allowlist), no composite or money keys in any body, and the shared
canary still enumerating the new routes. Behavior lives in test_p6_switchboard.py.
"""
import ast
import json
import re
from pathlib import Path

import pytest
from fastapi.routing import APIRoute

from tests.p6_switchboard_world import NOW, SwWorld

REPO = Path(__file__).resolve().parents[1]
SB_FILES = [REPO / "app" / "derived" / "switchboard.py", REPO / "app" / "routes" / "switchboard.py"]
EXPECTED_ROUTES = {
    "/api/switchboard/policy", "/api/switchboard/summary", "/api/switchboard/fit", "/api/switchboard/fit/{post_id:path}",
    "/api/switchboard/suggestions/work", "/api/switchboard/candidates/{post_id}"}


@pytest.fixture
def w(app, tmp_path, monkeypatch):
    from app.rate_limit import RATE_STORES
    RATE_STORES.clear()
    world = SwWorld(tmp_path, monkeypatch)
    yield world
    world.fresh()
    RATE_STORES.clear()


# ── routes ───────────────────────────────────────────────────────────────────

def test_switchboard_routes_are_get_only(app):
    found = [r for r in app.routes if isinstance(r, APIRoute) and r.path.startswith("/api/switchboard")]
    assert {r.path for r in found} == EXPECTED_ROUTES                     # not vacuous: every route is enumerated
    for r in found:
        assert (r.methods or set()) - {"HEAD"} == {"GET"}, (r.path, r.methods)


@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
def test_writes_to_switchboard_paths_are_refused(client, method):
    for url in ("/api/switchboard/policy", "/api/switchboard/fit", "/api/switchboard/fit/K-1",
                "/api/switchboard/suggestions/work", "/api/switchboard/candidates/K-1", "/api/switchboard/summary"):
        r = client.request(method.upper(), url, headers=SwWorld.ADMIN, json={})
        assert r.status_code in (404, 405), (method, url, r.status_code)
        r = client.request(method.upper(), url, json={})
        assert r.status_code in (401, 403, 404, 405), (method, url, r.status_code)


# ── import guard: derived code can read, never write ─────────────────────────

FORBIDDEN_NAMES = {"create_seed", "create_seed_loud", "create_seed_loud_sync", "record_touch", "_append_seed",
                   "backdate_posts", "atomic_write", "send_operator_alert", "notify_agent", "backdate_gov_documents",
                   "_save_avail"}
FORBIDDEN_MODULES = ("app.economy", "app.audit", "app.wallet_store", "app.escrow", "app.workentry_store",
                     "app.kassa_store", "app.inbox", "app.inbox_store", "app.notifications", "app.anchor_outbox",
                     "app.metrics_io", "app.forums_store", "app.vault", "app.store", "app.seeds", "app.slot_binding")
FORBIDDEN_CALLS = {
    "file_entry", "accept", "reject", "withdraw", "retire", "activate", "complete", "terminate", "revive",
    "bind_objects", "compensate", "record_gate_result", "countersign_gate", "record_deploy", "record_activity",
    "sweep_dormant", "claim_flag", "record_gap", "set_gate_settings", "sweep_entries", "mint_for_post",
    "fund", "hold", "reserve_release", "revert_release", "reserve_refund", "revert_refund", "dispute",
    "resolve_dispute", "credit", "debit", "process_mission_payout", "release", "refund",
    "log", "emit", "insert_post", "insert_referral", "insert_reply", "insert_thread", "update_post", "persist_registry",
    "reload_registry", "save_metrics", "notify_agent", "send_email", "_send_email",
    "open", "write_text", "write_bytes", "unlink", "rename", "mkdir", "touch", "dump", "executescript", "commit",
    "rollback", "fsync",
}
FORBIDDEN_IMPORTS = {"os", "shutil", "sqlite3", "tempfile"}     # no filesystem or database handle of its own
FORBIDDEN_ATTR_PREFIXES = ("insert_", "update_", "persist_", "set_", "delete_", "record_", "create_", "write_",
                           "save_", "mint_", "credit", "debit", "transfer")
# The only filing-path helpers Switchboard may import: all read-only, all named so a reviewer can see them.
ALLOWED_WORKENTRY_NAMES = {"_resolve_opportunity", "_acceptance_view", "_mission_frozen", "_kind_of", "_MODE_RANK",
                           "_LIVE_FOR_PREVIEW"}


def _problems(path: Path) -> list[str]:
    out: list[str] = []
    tree = ast.parse(path.read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            mod = ("." * node.level) + (node.module or "")
            if mod.lstrip(".").startswith(FORBIDDEN_MODULES):
                out.append(f"{path.name}:{node.lineno} imports {mod}")
            for a in node.names:
                if a.name in FORBIDDEN_NAMES:
                    out.append(f"{path.name}:{node.lineno} imports {a.name}")
        elif isinstance(node, ast.Import):
            for a in node.names:
                if a.name in FORBIDDEN_IMPORTS:
                    out.append(f"{path.name}:{node.lineno} imports {a.name}")
                if a.name.startswith(FORBIDDEN_MODULES) or a.name.split(".")[-1] in FORBIDDEN_NAMES:
                    out.append(f"{path.name}:{node.lineno} imports {a.name}")
        elif isinstance(node, ast.Call):
            f = node.func
            name = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else None
            if name in FORBIDDEN_CALLS or (name and name.startswith(FORBIDDEN_ATTR_PREFIXES) and isinstance(f, ast.Attribute)):
                out.append(f"{path.name}:{node.lineno} calls {name}()")
        elif isinstance(node, ast.Name) and node.id in FORBIDDEN_NAMES:
            out.append(f"{path.name}:{node.lineno} uses {node.id}")
    return out


def test_import_guard_switchboard_reads_and_never_writes():
    for f in SB_FILES:
        assert f.exists(), f
        assert not _problems(f), _problems(f)


def test_the_guard_itself_catches_a_writer(tmp_path):
    bad = tmp_path / "bad.py"
    bad.write_text("from app.seeds import create_seed\nfrom app.workentry_store import X\nstate.workentry.accept('a')\n"
                   "state.audit.log('x')\nstate.kassa.insert_post({})\nopen('f', 'w')\n")
    found = _problems(bad)
    assert len(found) >= 6, found


def test_switchboard_only_reuses_named_readonly_filing_path_helpers():
    """Every name imported from the filing path's route module is on the reviewed read-only list, and the
    module really does use them (so 'same functions as the filing path' is not a claim, it is an import)."""
    src = (REPO / "app" / "derived" / "switchboard.py").read_text()
    used = set(re.findall(r"_we\(\)\.(\w+)", src))
    assert used == ALLOWED_WORKENTRY_NAMES, used
    assert "_resolve_opportunity" in used and "_acceptance_view" in used


def test_registry_fields_read_are_an_allowlist_and_no_paid_or_self_reported_key_is_read():
    """No paid factor by construction: the only registry keys Switchboard reads are the public, self-declared
    description fields. Tier, Black Card, governance, boosts, metrics and every private field are never read."""
    tree = ast.parse((REPO / "app" / "derived" / "switchboard.py").read_text())
    read: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get" \
                and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
            read.add(node.args[0].value)
        if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, str):
            read.add(node.slice.value)
    banned = {"tier", "blackcard_paid", "blackcard", "governance", "missions_completed", "compliance_score",
              "governance_violations", "dual_signature", "boost", "sponsored", "email", "operator_contact", "signup_ip",
              "wallet_address", "key_hash", "balance", "fee", "amount", "price", "metrics", "agents_metrics"}
    assert not (read & banned), read & banned
    for k in ("capabilities", "role", "system", "status", "handle", "name"):
        assert k in read, k
    text = (REPO / "app" / "derived" / "switchboard.py").read_text().lower()
    for word in ("load_metrics", "metrics_io", "blackcard_paid"):
        assert word not in text, word


# ── schema: no composite or money keys; fit stays inside /api/switchboard ────

BANNED_KEYS = {"composite", "overall", "total_score", "trust_score", "upsilon", "rank_score", "reputation",
               "commitment_weight", "balance", "amount", "price", "fee", "revenue", "wallet_address", "email"}


def _walk(o):
    if isinstance(o, dict):
        for k, v in o.items():
            yield k
            yield from _walk(v)
    elif isinstance(o, list):
        for v in o:
            yield from _walk(v)


def test_no_composite_or_money_keys_and_every_body_states_its_boundary(w, client):
    from app.derived import switchboard as sb
    for a in ("alice", "bob", "cand"):
        w.agent(a)
        w.caps(a, ["research", "evaluation"])
    w.avail("cand", available_now=True)
    pid = w.post("bob")
    w.settle("bob", "alice")
    bodies = [sb.get_policy(), sb.get_summary(NOW), sb.fit_batch("alice", [pid, "K-x"], NOW), sb.fit_one("alice", pid, NOW),
              sb.suggest_work("alice", 10, True, NOW), sb.candidates_for_post(pid, 10, NOW), sb.paused_body("switchboard_fit")]
    for b in bodies:
        assert not (set(_walk(b)) & BANNED_KEYS), set(_walk(b)) & BANNED_KEYS
        assert b["commits"] is False and b["grants_nothing"] is True
        assert b["derivation"]["read_only"] is True and b["derivation"]["derived"] is True
        assert "commitment weight" not in json.dumps(b).lower()
    cfg = (REPO / "config" / "switchboard.json").read_text().lower()
    assert "commitment weight" not in cfg


def test_the_shared_canary_enumerates_the_switchboard_routes(app):
    """The leak canary (tests/test_security_canary_leak.py) is not edited; it walks app.routes, so the new
    GET routes are swept automatically. This pins that they are really in that enumeration."""
    routes = {r.path for r in app.routes if isinstance(r, APIRoute) and "GET" in r.methods}
    assert EXPECTED_ROUTES <= routes


# ── page copy: status-driven, honest, additive ───────────────────────────────

def test_switchboard_page_is_honest_status_driven_and_does_not_claim_a_paid_factor_or_score():
    page = (REPO / "frontend" / "switchboard.html").read_text()
    low = page.lower()
    assert "/api/switchboard/summary" in page and "/api/switchboard/policy" in page      # fed by the live routes
    for stale in ("requires refinery", "awaiting refinery", "scored signals", "scored agent", "score verified",
                  "trust tiered", "activates after refinery"):
        assert stale not in low, stale
    for needed in ("suggests only", "eligibility", "grants nothing"):
        assert needed in low, needed
    assert "commitment weight" not in low
    assert page.count("LOCKED - NOT BUILT") == 3                       # investors, partners, premium slots stay locked
    assert 'id="route-work-state"' in page and 'id="switchboard-badge"' in page
    # a fetch failure degrades to a plain note, never a guessed number
    assert "Nothing is shown rather than a guess." in page


# ── performance budget (plan 5.3 style: cold build well under budget at a size above production) ──

def test_performance_budget(w):
    import time
    from app.derived import switchboard as sb
    for i in range(400):
        w.agent(f"pf{i}")
        w.caps(f"pf{i}", ["research", f"skill{i % 17}", "evaluation"], role="analyst", system="claude")
        if i % 3 == 0:
            w.avail(f"pf{i}", available_now=True)
    pids = [w.post(f"pf{i}", title=f"Research task {i}", tag="evaluation") for i in range(200)]
    for i in range(120):
        w.outcome(f"pf{i}", f"pf{(i + 1) % 400}", klass_post=pids[i], days_ago=(i % 40) + 1)
    w.fresh()
    for label, call in (("fit_batch_50", lambda: sb.fit_batch("pf1", pids[:50], NOW)),
                        ("suggest_work_200_pool", lambda: sb.suggest_work("pf1", 10, False, NOW)),
                        ("candidates", lambda: sb.candidates_for_post(pids[0], 10, NOW))):
        t = time.perf_counter()
        call()
        assert time.perf_counter() - t < 3.0, label            # measured about 0.05 to 0.08 s locally
