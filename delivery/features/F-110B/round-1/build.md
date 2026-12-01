STATUS: READY
COMMIT: 319fe06a5a4252ae71174684856d103ac77c76a5
BUILDER: builder
LANE: full

## What works
Extends the F-110 payroll panel (frontend/src/features/payroll-run/) through its existing `Actions` slot; no backend, contract or workspace change.
- Publish totals: shown only with no publication and a complete aggregate run; asks first, then sends exactly {action, expected_revision, case_revision}; totals appear from the re-read.
- Replace these totals (successor): opens a picker (requests list up to 4 pages, the two inputs and snapshot from start-choices, "No snapshot" sends null), reason required, two distinct inputs enforced.
- Start a corrected run (restart): only when work state is cancelled/followup_needed and payroll-recovery.restart is set; uses restart's own values and tokens, `restart-<uuid>` instruction key, reason only.
- Ask HR to correct (corrections, finance-payroll/v1): only when the match run is complete and unmatched or conflict > 0 (null never counts); request preselected, reason is the ask.
- Confirm I received it (aggregate-receipt): only when the report says can_acknowledge and no receipt; body {publication_id}.
- Review cards (Approve/Return, Revoke approval on a published run, Approve draft match on a held match) and Withdraw are drawn but off.
- 409, csrf, 403, uncertain lock and "Done" toast are useWorkCommand's; success is told from the re-read only; no write on load.

## Held (not built live) and why
- Review decisions: contract needs an `evidence_id` and no 1.25 payroll read supplies one. Buttons off with "No review evidence is available yet."; body builder and descriptor exist and are unit tested. Backend answer needed (spec Q1).
- Withdraw: same gap (spec Q2). Off with "No evidence is available yet to withdraw these totals."
- Not drawn: any recipient list, Gross pay + Unknown, Not matched row (no source).
- The spec's id range (4621 to 4634) was replaced by 9401 to 9412 as assigned.

## Differences from the spec
- Real code structure differs from the spec's file list: forms are in PayrollRunForms.tsx and ReplacePicker.tsx, bodies and keys in payrollRunWrites.ts; descriptors for the new writes are in payrollRunModel.ts; the restart offer is read in payrollRunApi.ts only for cancelled/followup_needed runs.
- New mock is a separate file, frontend/mock/payroll-publish.mjs (exports PAYROLL_FOLLOWUP_PATH etc.), registered in mock/server.mjs and the next-config allow-list; payroll-run.mjs untouched, so F-108 will not clash. No finance/payments fixture changed.
- Part 1 tests and e2e narrowed: payroll-run.spec.ts NEVER regex and the 7801/7807 assertions no longer ban Approve/corrected-run (now F-110B's); heading 'Combined' made exact.
- Ask HR to correct also shows on a published run whose match run has unmatched rows (gate is the match run, per spec).

## Seen, not mine
- On phone (390) the "By business unit" table from F-110 clips its total column. Existing part 1 layout; worth a shared fix.

## Tests run (in frontend/)
- npx tsc --noEmit: clean. npx eslint . --max-warnings 0: clean.
- New: tests/payroll-publish-live.test.tsx (17), tests/payroll-run-writes.test.ts (13): all seven bodies, gates, 409, lost answer, effect_uncertain, csrf, 403, no-access, no write on load.
- e2e/payroll-run-publish.spec.ts plus part 1 payroll-run.spec.ts at 1440 and 390 through system Chrome on 4810/4811 (axe, no side scroll): all pass (28 first run; the 6 failures were test selector issues, rerun green).
- Whole suite `npx vitest run`: 239 files, 5362 tests passed.
- Not run: live Django check (spec criteria 21-22), fidelity tool and checks.sh (per brief). Ports stopped.
