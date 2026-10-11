"""D-F: two PENDING P4 evidence stubs; scheduler behavior around manual gates.

Pure structural checks against the real roadmap.json plus a synthetic-project
check of the engine's manual-gate scheduling. Nothing is attested or executed.
"""
import copy
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from roadmap_engine import core

SRC = Path(__file__).resolve().parents[2]
PROJECT = SRC / "workflows" / "signomy"
BASE_COMMIT = "c5c9b6f"  # authoritative runtime tip before the D-F stubs
NEW = {"P4_BASELINE", "P4_REPAIR_MISSION_INTEGRITY"}

P4_WORKENTRY_VERIFIED = {
    "executor": {"type": "manual"},
    "goal": "Full Phase 2 QA plus frozen Agreement/WorkEntry workflow with authoritative bindings and receipts",
    "id": "P4_WORKENTRY_VERIFIED",
    "needs": ["P3_SHELL_VERIFIED", "P2_FINAL", "VOTE_RECORD"],
    "phase": "P4",
    "scope": "approval",
}


def roadmap():
    return json.loads((PROJECT / "roadmap.json").read_text(encoding="utf-8"))


def base_roadmap():
    r = subprocess.run(["git", "show", f"{BASE_COMMIT}:workflows/signomy/roadmap.json"], cwd=SRC, capture_output=True, text=True)
    if r.returncode:
        return None
    return json.loads(r.stdout)


class P4StubTests(unittest.TestCase):
    def setUp(self):
        self.data = roadmap()
        self.idx = {t["id"]: t for t in self.data["tasks"]}

    def test_roadmap_validates(self):
        core.validate_contract(self.data, PROJECT.resolve())

    def test_exactly_two_new_tasks(self):
        base = base_roadmap()
        if base is None:
            self.skipTest("base commit not available")
        self.assertEqual(set(self.idx) - {t["id"] for t in base["tasks"]}, NEW)
        self.assertEqual({t["id"] for t in base["tasks"]} - set(self.idx), set())

    def test_existing_tasks_byte_identical_to_base(self):
        base = base_roadmap()
        if base is None:
            self.skipTest("base commit not available")
        for t in base["tasks"]:
            self.assertEqual(self.idx[t["id"]], t, t["id"])

    def test_stub_structure_and_deps(self):
        b, r = self.idx["P4_BASELINE"], self.idx["P4_REPAIR_MISSION_INTEGRITY"]
        for t in (b, r):
            self.assertEqual(t["phase"], "P4")
            self.assertEqual(t["executor"], {"type": "manual"})
            self.assertEqual(t["scope"], "approval")
            self.assertNotIn("outputs", t)
            self.assertIn("PARTIAL", t["goal"])
            self.assertIn("NOT P4_WORKENTRY_VERIFIED", t["goal"])
        self.assertEqual(set(b["needs"]), {"P3_SHELL_VERIFIED", "P2_FINAL", "VOTE_RECORD"})
        self.assertEqual(r["needs"], ["P4_BASELINE"])
        self.assertIn("nine 1F requirements are NOT satisfied", b["goal"])

    def test_no_one_depends_on_stubs(self):
        for t in self.data["tasks"]:
            self.assertFalse(NEW & set(t.get("needs", [])) and t["id"] not in NEW, t["id"])

    def test_p4_workentry_verified_unchanged(self):
        self.assertEqual(self.idx["P4_WORKENTRY_VERIFIED"], P4_WORKENTRY_VERIFIED)

    def test_manual_gates_unaltered_and_stubs_not_eligible_initially(self):
        st = core.blank_state(self.data)
        self.assertFalse(NEW & {t["id"] for t in core.candidates(self.data, st)})

    def test_stubs_cannot_run_without_prereqs_or_self_pass(self):
        # Even with all prerequisites passed, a manual stub is never executed
        # to PASSED by the scheduler: it can only be held awaiting attest.
        data = copy.deepcopy(self.data)
        st = core.blank_state(data)
        for k in st["tasks"]:
            st["tasks"][k]["status"] = core.SUCCESS
        for k in NEW:
            st["tasks"][k]["status"] = "pending"
        with tempfile.TemporaryDirectory() as d:
            proj = Path(d)
            ready = core.candidates(data, st)
            self.assertEqual({t["id"] for t in ready}, {"P4_BASELINE"})
            self.assertFalse(core.execute_one(proj, data, st, ready[0]))
            self.assertEqual(st["tasks"]["P4_BASELINE"]["status"], "blocked")
            self.assertEqual(st["tasks"]["P4_REPAIR_MISSION_INTEGRITY"]["status"], "pending")
            self.assertFalse((proj / ".roadmap" / "receipts" / "P4_BASELINE.json").exists())


class SchedulerManualGateTests(unittest.TestCase):
    """Documents (does not change) engine behavior: a pending manual gate that
    is eligible consumes one --max-tasks slot and becomes BLOCKED; a blocked
    gate is skipped on later cycles so later executable tasks still advance."""

    def test_blocked_manual_gate_is_skipped_and_executable_advances(self):
        data = {"project": "synthetic", "tasks": [
            {"id": "GATE", "phase": "P", "goal": "g", "needs": [], "scope": "approval", "executor": {"type": "manual"}},
            {"id": "WORK", "phase": "P", "goal": "w", "needs": [], "scope": "local"},
        ]}
        st = core.blank_state(data)
        self.assertEqual([t["id"] for t in core.candidates(data, st)], ["GATE", "WORK"])
        with tempfile.TemporaryDirectory() as d:
            self.assertFalse(core.execute_one(Path(d), data, st, data["tasks"][0]))
        self.assertEqual(st["tasks"]["GATE"]["status"], "blocked")
        self.assertEqual([t["id"] for t in core.candidates(data, st)], ["WORK"])

    def test_blocked_gate_can_still_be_attested_in_synthetic_project(self):
        from roadmap_engine import cli
        with tempfile.TemporaryDirectory() as d:
            proj = Path(d)
            data = {"schema_version": 2, "project": "synthetic", "tasks": [
                {"id": "GATE", "phase": "P", "goal": "g", "needs": [], "scope": "approval", "executor": {"type": "manual"}}]}
            (proj / "roadmap.json").write_text(json.dumps(data), encoding="utf-8")
            ev = proj / "evidence.md"
            ev.write_text("synthetic evidence\n", encoding="utf-8")
            self.assertEqual(cli.main(["--project", str(proj), "run"]), 0)
            self.assertEqual(json.loads((proj / ".roadmap" / "state.json").read_text())["tasks"]["GATE"]["status"], "blocked")
            self.assertEqual(cli.main(["--project", str(proj), "attest", "GATE", "--evidence", str(ev)]), 0)
            self.assertEqual(json.loads((proj / ".roadmap" / "state.json").read_text())["tasks"]["GATE"]["status"], "passed")
            self.assertEqual(cli.main(["--project", str(proj), "verify"]), 0)


if __name__ == "__main__":
    unittest.main()
