STATUS: READY
COMMIT: ba5546284480275a264fa45dd1aac420320f3b9f
BUILDER: builder
LANE: full

## What works
All six Finance lines are now choices in Start work (no "Not available here yet") and start through POST /api/v1/work, then open /work/{id}:
- finance-ledger/v1: engine form. Ledger source (required), Continues (optional). No reference (server derives it).
- finance-schedules/v1: engine form. Kind (Income detail / Inventory), Mapping note (optional), Proof, Reference. The optional `payload` is sent as null (server reads the rows from the proof).
- finance-forecast/v1: custom form. Scenario; its as-of date, months and source ids are read from `forecast-scenarios/{id}/intake` and sent back as read ("As of 31 Oct 2026 · 6 months · 3 sources" shown, no amounts). Audience (Internal/Management/Group), optional Template, Reference.
- finance-bu/v1: custom form. Mode Staff/Event. Staff: payroll match + optional exception rules (only those of that payroll). Event: event source + optional comparison run and metric. Choices from one read of `business-unit-intake`. "Description" is the reference (as the board words it).
- finance-payroll/v1: custom form. Payroll request (paged list), then `start-choices` gives the two accepted provider files (shown as read-only lines, both sent) and an optional HR snapshot. Reference. No pay or names read.
- finance-accounts/v1: custom form. Accounts source, optional Adjustments (multi, wait for the source), Reference.
Empty lists say "This project has nothing to start from yet."; missing checks, 422 name mapping, 409/403/404, lost-answer lock are the shared shell's.

## Where the code differs from the spec/boards (code followed)
- Boards show Key/Proof upload (ledger), period/currency/basis fields (accounts), "Sources: All 3 accepted" (forecast). The served schemas are different (see intake.py STARTS), so forms follow the schemas and keep the board's words/order where a matching control exists.
- Forecast, schedules, payroll, accounts and BU require a `reference` text (not derived); the boards do not draw one. Added a "Reference" box (BU: "Description").
- Payroll's board draws per-provider selects; the server gives exactly one accepted file per provider, so they are read-only lines.

## Held
- Mapping note is shown for an inventory too (the server refuses one there with a 422 shown on the control); no hide rule because `kind` is a plain choice, not a oneOf.
- Mock POST /work answers work id 4102 for all lines (start-live's shared `finish`), not the 14100 range; no work item mock was needed for the URL check.
- Fidelity tool not run (brief: lean mode).

## Changes
- New: src/features/start-work/lines/finance{Ledger,Schedules}.ts, finance{Forecast,Bu,Payroll,Accounts}.tsx, financeControls.tsx (shared controls, empty wording, 422 mapper).
- Engine (additive): `fixed` in EngineConfig (config.ts) and one line in plan.ts to send it. Used only by schedules.
- lines/index.ts: six imports and one `FORMS.push(...)` line.
- mock/start-finance-lines.mjs (new): schemas, intake-sources rows, the non-source reads. mock/start-live.mjs: small hooks (import, path regex, lists, removed the old payroll stub). mock/accounts.mjs: `isAccountsStart` now takes only that mock's cases (7450-7453) so other cases reach start-live.
- Tests updated: tests/start-work-live.test.tsx (no unavailable lines; chooser list), e2e/start-work.spec.ts (16 radios, 0 links).
- New tests: tests/start-work-finance-lines.test.ts (27, body vs served schema with ajv, missing, 422 map), e2e/start-work-finance.spec.ts (7 flows x 1440 and 390).

## Shared code note for the coordinator
The old shared-mock stub for finance-payroll and the accounts mock's catch-all POST /work match would also hide any other builder's starts for those lines. F-139/F-140 conflicts to expect: start-live.mjs (LINES/SCHEMAS/PROJECT_LINES/SOURCE_ROWS, path regex), lines/index.ts, and the chooser radio list in start-work-live.test.tsx / start-work.spec.ts (each builder changes the count).

## Tests run (from frontend/)
- npx tsc --noEmit: clean. npx eslint . --max-warnings 0: clean.
- npx vitest run (whole suite): 250 files, 5689 tests passed.
- Playwright at 1440 and 390 (ports 3143/4143; the machine has no Playwright browser, so run with the installed Google Chrome via a throwaway config outside the repo): start-work-finance.spec.ts 14/14 passed, start-work.spec.ts 10/10 passed (includes axe on the forecast form).
- e2e/accounts-intake.spec.ts: 4 failures (7404 returned upload, 7405 recheck "Done.") on the work item page, not on Start work; not touched by this change (only mock isAccountsStart POST /work changed). Not run on a clean main to confirm they pre-exist.
- Optional Django check skipped as told.
