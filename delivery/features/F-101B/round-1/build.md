STATUS: READY
COMMIT: 6b18149047dd779d769daa0db593b5624d8032ff
BUILDER: builder
LANE: full

## What works
- On a live income schedule: "Correct and resubmit" per returned row (three-way choice, nothing preselected), "Rows to resolve" with "Save and prepare again" (every not-assessed row, one evidence, one reason of 1 to 2000 characters), and "Export as an adjustment" (kind, evidence). Each is POST /work/{id}/finance-schedule through useWorkCommand, one request per press, no retry. Forms appear only when the read offers them (returned, a not_assessed row, can_export); the three descriptors are added to the F-101 adapter and the review form is untouched.
- Export lists the rows of the chosen kind and the backend's own kind total (Unknown when null); the page adds nothing up. `exports[]` shows as "Exports" with links to the new read page /projects/{case}/accounting-adjustments/{id}?work={work}.
- Adjustment page: reference, version, kind, lines as served strings (no currency), review state (Not reviewed yet / Approved / Returned / Rejected), 404 and 401/403/429/503/network states, back link only with ?work=. No review form, no mapping control.
- Evidence only from evidence[]; empty list shows the message and no button; null tokens show the reason and send nothing; uncertain result locks the form; 409 keeps choices and drops a choice for a row that is gone, saying so; success is a toast from the re-read.

## Held and why
- Adjustment review form (needs a `role` no source supplies) and source mappings: not built (spec Q1/Q2).
- Not drawn, nothing on the read supplies them: "Posted to the ledger", "Units match the accounts", "A different Finance person must approve...", the export Note field and the board's single mixed 7-row export (kind first, one export per kind).
- Live Django check (criteria 17, 18 on 8030) not run; mock only. Fidelity tool not run (brief).

## Notes
- Mock ids 8410 to 8415 and 8499 (assigned range, not the spec's 4210 to 4215). `mock/income-schedules-actions-live.mjs`, registered in `mock/server.mjs`. Project paths must also accept the `P-` form because the mock normalises UUID paths.
- Fixture 8414 (null tokens) deliberately fails the contract schema (integers), so the contract test skips it.
- F-101's own fixtures 4201 to 4203 have a not_assessed row, so the settle form now shows there; I updated `tests/income-schedules.test.tsx` (evidence select scoped to "Your decision", the "one command" and "no Correct and resubmit" assertions). Only changes to shared test, nothing in shared source.
- The scratchpad folder is shared between builders; another builder overwrote my Playwright config once. I used a private subfolder afterwards.
- Phone toast sits over the "View adjustment" link, so the e2e follows the link's href.

## Tests run
- `npx tsc --noEmit`, `npx eslint . --max-warnings 0`: clean.
- `tests/income-schedules-actions.test.tsx` (25), `tests/income-schedules.test.tsx` (24): pass. Whole `npx vitest run`: 229 files, 5154 tests passed.
- Playwright (system Chrome, temp config outside the repo, ports 4840/4841): `e2e/income-schedules-actions.spec.ts` 10/10 at 1440 and 390 (44px targets checked on the phone, no overflow, zero writes on load).
- No success Callout used; results are toasts. grep for parseFloat/Number(/reduce( on new files: none.
