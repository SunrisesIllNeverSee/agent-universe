# Controller reconcile: P3_SHELL_IMPL invocation + D-F P4 stubs (2026-10-11)

Base: `feat/signomy-p3-shell @ c5c9b6f`. Branch: `claude/controller-p3-p4-evidence`.
All command runs below were done in a THROWAWAY sandbox: a copy of the authoritative
`.roadmap/` and `out/` placed in this worktree's gitignored paths. Nothing was copied back,
no receipt was hand-edited, nothing was attested. Not an owner attestation.

## 1. Engine findings (roadmap_engine/core.py, cli.py; no engine change made)

- There is NO task-specific invocation. `run`/`resume` take only `--max-tasks` and `--parallel`.
- `candidates()` = tasks with status `pending` whose needs are all `passed`, in roadmap order.
- `execute_one()` on a manual task sets it `blocked` ("OWNER_AUTHORIZATION_REQUIRED"), returns False
  and the cycle counts it against `--max-tasks`. A `blocked` task is NOT a candidate, so on later
  cycles it is skipped and executable tasks behind it DO advance. This is intended behavior
  (a manual gate held awaiting attest), not a scheduler defect: no gate is ever passed without
  `attest`, and a BLOCKED gate remains attestable (`attest` checks prerequisites passed and
  status != passed; covered by a synthetic-project test).
- Why the earlier `run --max-tasks 1` did not reach `P3_SHELL_IMPL`: it consumed its single slot
  on the first eligible manual gate in roadmap order (P2_FINAL). In the authoritative state
  P2_FINAL is now BLOCKED, but `P3_SHELL_VERIFIED` (manual, needs only P3_AUTHORIZE) is still
  PENDING and precedes `P3_SHELL_IMPL`, so `--max-tasks 1` would again be spent on a manual gate.
- Side effect: P3_SHELL_VERIFIED becomes BLOCKED (not PASSED). That is the same state P2_FINAL is
  in; still requires owner attest. No unintended pass, no receipt.
- Conclusion: no engine defect, no `roadmap_engine/` edit.
- Stale artifact note: authoritative `out/p3-shell-implementation.json` (dated 2026-10-10 03:21)
  has `source_sha256` 4090e70e..., but current `frontend/shell.html` hashes 95361db3...
  (shell fixed in 98fc256/0f038d6). The executor `produce p3_shell` regenerates the file before the
  check, so the run overwrites it with current evidence; the stale file is not a blocker.

## 2. Recommended authoritative command (lead, in main checkout)

    cd /Users/dericmchenry/Developer/_5_Signomy/1_agent-universe
    python3 -m roadmap_engine --project workflows/signomy verify    # expect PASS
    python3 -m roadmap_engine --project workflows/signomy drift     # expect drift-free
    python3 -m roadmap_engine --project workflows/signomy run --max-tasks 2

(`--max-tasks 2`, not 1: slot 1 = P3_SHELL_VERIFIED -> HELD/BLOCKED, slot 2 = P3_SHELL_IMPL.
Default `--max-tasks 100` is equivalent today because nothing else is eligible.)
Settings `runtime_repo` already points at that checkout, so no `SIGNOMY_RUNTIME_REPO` needed
there. The producer requires frontend/shell.html, app/routes/pages.py, tests/test_p3_shell.py
on the checkout's current branch (feat/signomy-p3-shell). If the roadmap.json with the D-F stubs
has been merged there first, P4 stubs stay PENDING (not eligible: needs unmet).

Expected status deltas:

| Task | Before | After |
|---|---|---|
| P3_SHELL_IMPL | PENDING | PASSED (receipt w/ output hash, check exit 0) |
| P3_SHELL_VERIFIED | PENDING | BLOCKED (owner attest still required) |
| P2_FINAL | BLOCKED | BLOCKED |
| P4_BASELINE / P4_REPAIR_MISSION_INTEGRITY (if stubs merged) | n/a | PENDING |
| all other tasks | unchanged | unchanged |

Totals (before stubs: 14 PASSED / 8 PENDING / 1 BLOCKED) -> 15 PASSED / 6 PENDING / 2 BLOCKED;
with stubs merged add 2 PENDING (25 tasks).

Note: `run` rewrites `workflows/signomy/ROADMAP_STATUS.md` (tracked). Commit it only from the
authoritative checkout after the run; a sandbox-rendered copy was deliberately NOT committed.

## 3. Sandbox transcript (fresh copy of authoritative receipts + this branch's roadmap.json)

    validate -> VALID schema/DAG: 25 tasks
    verify   -> PASS: all recorded completions have consistent contracts, dependency receipts and output hashes
    drift    -> drift-free
    next     -> P3_SHELL_VERIFIED ; P3_SHELL_IMPL     (P4 stubs absent: needs unmet)
    run --max-tasks 2:
      EXECUTING P3_SHELL_VERIFIED  -> HELD P3_SHELL_VERIFIED
      EXECUTING P3_SHELL_IMPL      -> PASS P3_SHELL_IMPL
      Cycle complete; tasks processed: 2   (rc=0)
    after: verify PASS, drift-free; blockers = P2_FINAL, P3_SHELL_VERIFIED (both OWNER_AUTHORIZATION_REQUIRED)
    P4_BASELINE, P4_REPAIR_MISSION_INTEGRITY: PENDING throughout

An earlier sandbox run with `--max-tasks 1` reproduced the finding: it HELD P3_SHELL_VERIFIED
and stopped (P3_SHELL_IMPL stayed PENDING).

Adding the stubs does NOT invalidate receipts: receipts bind to `contract_digest()` of each
task's own core fields (id/goal/needs/scope/executor/checks/outputs), not to the roadmap file;
`read_state` back-fills new tasks as pending. Existing task objects are byte-identical to base
(test-enforced), so verify/drift stay clean (shown above).

## 4. D-F change (workflows/signomy/roadmap.json, +34 lines, 0 deletions)

Two PENDING tasks appended; no existing task touched (P4_WORKENTRY_VERIFIED needs/meaning unchanged,
asserted verbatim in tests).

- `P4_BASELINE`: manual, scope=approval, authority=implementation, risk low, lane hardening.
  needs [P3_SHELL_VERIFIED, P2_FINAL, VOTE_RECORD]. Goal states PARTIAL baseline and that the
  nine 1F requirements are NOT satisfied.
- `P4_REPAIR_MISSION_INTEGRITY`: manual, scope=approval, authority=implementation, risk medium,
  lane hardening. needs [P4_BASELINE]. Goal states PARTIAL slice, no backfill, supplied-unknown
  id behavior unchanged. Acceptance notes candidate branch `claude/p4-mission-integrity`, Q13 unresolved.

Deviations from the proposed task graph, deliberate:
1. Graph's `P4_AUTHORIZE` is not in the roadmap and D-F allows exactly two new tasks. P4_BASELINE
   therefore mirrors P4_WORKENTRY_VERIFIED's entry prerequisites (P3_SHELL_VERIFIED, P2_FINAL,
   VOTE_RECORD) instead of the graph's `needs: [P4_AUTHORIZE]`: no fast-tracking. If the owner later adds
   P4_AUTHORIZE, P4_BASELINE needs should be revisited via a controlled amendment.
2. Graph specifies command executors (`steps/signomy.py produce p4_baseline` / `p4_repair_mission`).
   No such producers exist, and a command check on the vulnerable base could not verify real
   evidence. Manual executors were used so neither can pass without an operator `attest` against a
   real evidence file; the scheduler can only HOLD them. If automated producers are built later,
   amend with `prior_contract_sha256` per the engine's amendment path.

Neither stub can be PASSED by `run`; both are PENDING and not eligible until prerequisites are
attested.

## 5. Tests

- New: `tests/roadmap_engine/test_roadmap_p4_stubs.py` (10 tests): validate; exactly two new ids;
  all pre-existing tasks equal to base commit; stub structure/deps/PARTIAL wording/manual executor;
  nothing depends on stubs; P4_WORKENTRY_VERIFIED verbatim; stubs not initially eligible and held
  (never passed) by scheduler; synthetic checks that a BLOCKED manual gate is skipped on later cycles
  and remains attestable.
- `tests/roadmap_engine`: 38 passed. Full suite: 540 passed.
