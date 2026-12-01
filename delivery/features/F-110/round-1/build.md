STATUS: READY
COMMIT: e820f068feb1a0732e773a3473ee0201886db052
BUILDER: builder
LANE: full

## What works
- Payroll work items (`finance-payroll/v1`) draw a "Payroll run" panel from the live `payroll-operations` read: stage and finding, the two inputs (provider and version from the request inputs read; Rows and Checks from `working-rows`, reduced to total and held, rows dropped on arrival), a block per combine, match and aggregate run (counts; null reads "Not recorded", never 0; hold codes in words), the HR snapshot receipt, the held notice ("Matching can't start."), and the totals (eligible total "NGN 99,200,000.00" as returned, business-unit rows in API order, version, own receipt). Totals refused: "The totals aren't available to you." and the rest stays.
- `payroll-recovery` is its own panel adapter, read only when the state is cancelled or followup_needed: "Totals version N were withdrawn {date}" and the receipt line.
- Writes (via `useWorkCommand`): "Run combine / Run match / Run aggregate" (`working`) and "Confirm I received it" (`receive_hr`, radio when several proofs, none preselected, off with a reason when none). Tokens from the read; null/0 disables. 409, 403, 403 csrf, 422, lost answer (lock), effect_uncertain (buttons off) all follow the brief.
- 403 and 404 on the first read draw only "This record is unavailable." and no later read is made. 
- `startPayrollRun` client function with tests (not rendered anywhere).
- Mock `frontend/mock/payroll-run.mjs`, ids 7801 to 7816 (spec's 4601 to 4612 shifted to the assigned range, plus 7813 two proofs, 7814 report 403, 7815 one input 403, 7816 inputs read 500). Note: the mock server rewrites project uuids to P-nnnn before routing; the mock accepts both.

## Held / differences from the spec
- Panel keys on the live backend are `payroll-operations` and `payroll-recovery` (checked in `apps/core/factory_api/work.py`); two adapters registered, no URL-suffix fallback needed.
- Next-station rule: the first of combine, match, aggregate with no COMPLETE run (spec said "not yet in working[]"); a held match therefore shows "Run match", off with the hold reason while the HR snapshot is unconfirmed (matches acceptance 3 for fixture 7803). No station button in verified or cancelled states.
- `working-rows` is not called for a run with null `counts` (the table says "Not recorded"); only the inputs use it.
- 401 on the panel read is not given its own sign-in state (the work item's own read handles it).
- Not drawn, as specced: station strip, STATE column, split totals, per-recipient rows, decision cards, publish/withdraw/corrections/restart (F-110B). No shared-code or backend changes; no bug found in shared code. `mock/finance*` untouched.
- Fidelity tool and checks.sh not run (brief). Screenshots at 1440 and 390 viewed for 7803 and 7805: no gaps; inputs table stacks on phone (Checks is a tag column).

## Tests run
- `npx tsc --noEmit`, `npx eslint . --max-warnings 0`: clean.
- New: `tests/payroll-run-model.test.ts` (18), `tests/payroll-run-live.test.tsx` (22: reads, no-leak with names injected into the row read, both write bodies, 409, lost answer, 7812, csrf, 403/422, start call).
- `npx vitest run` whole suite: 220 files, 5000 tests pass (the 2 `mock-contract` failures seen earlier in a loaded run also failed on untouched main and pass in the full run: flaky/timing).
- Playwright e2e `e2e/payroll-run.spec.ts` via system Chrome on 4830/4831 at 1440 and 390, with axe: 18/18 pass (one first-load cold-start timeout passed on rerun). The last small tweak (Checks as a tag column, "Held because" label) was run in unit tests and eslint/tsc but the e2e was not re-run after it.
- Live Django check (acceptance 19, 20, 17 with two accounts) not run.
- Servers stopped; worktree clean and pushed.
