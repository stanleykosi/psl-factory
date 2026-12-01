STATUS: READY
COMMIT: aef81068d92889a345134bf229b26952ecb1348c
BUILDER: builder
LANE: full

## What works
On the live `cash_forecast` page (forecast adapter's `Actions` slot, sending through `useWorkCommand`; nothing sent by load, month change or navigation):
- Review verdicts (Approve / Return with a note / Reject): role from `review_roles` only (one = fixed text, several = empty select, none = no control and no "not set" text), one evidence item picked from `GET /work/{id}/history?kind=evidence` rows that carry an evidence id (labelled by time, station, status), note always required. Group audience sends `group_review` with `version_id` and no evidence. Heading is the role as read ("Finance review", "Group version review"), not the board's literal "Forecast reviewer" (kept out of src by the old guard test).
- Actuals by month: month select (initial from `?month=`, else none), rows from the month read; Match only on rows not matched (actual from the month's `actuals[]`, null-amount actual cannot be picked, amount typed and checked as decimal only, never filled/summed, `operation_key` made once per open form and renewed after success or a new revision); Leave unmatched (month route, reason required); Record an actual (evidence, `lot_id:null`). "Matched" shows only from the re-read (month and forecast both re-requested).
- Group rows (disclosure): rows/recipients/oracle/decision only from the read's lists, fields/details from the contract's closed list, reviewer and publisher roles chosen by the person (nothing preselected), preparer waiver off, date-time entered. One press sends for group review; page says it sends nothing to the group. Staff name/pay in a row object is never read.
- Delivery recovery: per not-finished job (or all jobs while outcome is unknown): record what happened (delivered / not delivered / can't tell, multipart with `proof`; file needed for the first two), then Retry / Cancel delivery behind an inline confirm step with a typed reason. Off with "Record what happened first." when nothing is recorded, retry off with "It was recorded as delivered." after delivered, otherwise follow `can_retry` / `can_operate`. No restart control, no attempt counts.
- Null `expected_revision` or `case_revision`: every control off with the loading reason, zero requests.
- Success is a toast from the re-read (`useToastWhen`); problems are a Callout. 401/403/404/409/422/429/503/lost answer use `useWorkCommand`'s words and locks.

## Held (listed, not built)
- Withdraw, post, restart: no contract action / no readable restart selection (spec Q2).
- Upload a new file as evidence (`fileToEvidence` proposal): needs a draft-review UI and a role the page cannot choose; the forms say "No evidence is on file for this work yet." and stay off instead. Backend question 1 stays open.
- 422 field messages beside the matching control (spec AC 17): `useWorkCommand` exposes only the notice and the first field message, so the server message plus first field message show in the Callout above/below the form, not beside each control. Needs `fields[]` from the shared hook (lane C).
- "Rows N of M", station track, agent card, template, "reviewer not set": hidden per D-182 / spec.
- Design-fidelity run: not run (brief: do not run the fidelity tool). Forms were seen at 1440 and 390 only through the e2e (axe clean, 44 px buttons at 390), no board comparison.

## Notes for the coordinator
- Spec says to extend ids 4302/4305/4308/4309; per the task the new mock uses ids 8201 to 8212 in `mock/forecast-actions-live.mjs` (registered in `mock/server.mjs`, one line in `tests/next-config.test.ts`). 8206 is the deliberately contract-breaking poisoned fixture. The F-103 mocks and e2e ids 4301 to 4308 are unchanged except below.
- Pre-existing break fixed: F-103's live e2e failed on main because `/work/43xx/tracking` answered 404 (the work frame now reads tracking); added `tracking_url: null` to `mock/forecast-live.mjs` items (one line).
- F-103's own tests edited because the page now has write controls: `e2e/cash-forecast-live.spec.ts` (4302 expects the review form, 4304 expects the Group rows form, 4305 drops the "no recovery buttons" loop and keeps "no resend/restart", two `.first()`/exact locators), `tests/forecast-live.test.tsx` (adapter now has `commands` and `Actions`).
- Backend code differs from spec nowhere I found; contract request bodies are validated against `contracts/psl-factory.openapi.json` in `tests/mock-forecast-actions.test.ts`.
- Nothing under `src/features/workspace` or `work-item` changed. No shared bug found to fix once. Scratchpad is shared between builders (another builder overwrote my Playwright config once): use per-feature subfolders.

## Tests run (all from the worktree's `frontend/`)
- `npx tsc --noEmit`: clean. `npx eslint . --max-warnings 0`: clean.
- New vitest: `tests/forecast-commands.test.ts` (21: tokens null for every action area, bodies, closed lists, amount family `abc`/`1,000`/empty/`-5`/`1.234`/` 5`/`5.`/`.5`, operation key, multipart body, recovery order, evidence mapper, month-route family `../x`, `2026-11/../..`, `2026-11?x=1`), `tests/mock-forecast-actions.test.ts` (13: mock reads and request bodies valid against the contract; stale 409; state changes only on accepted write).
- Whole `npx vitest run`: 3 old guards failed (`cash-forecast.test.tsx` board string "Forecast reviewer", `rfp-submission.test.tsx` a source identifier containing "Delivered", `forecast-live.test.tsx` "sends no command"); fixed in code (heading wording, identifier renamed) and by updating the F-103 adapter test. Re-ran those three plus `forecast-commands`, `mock-forecast-actions`, `next-config`, `mock-forecast-live`, `cash-forecast-mock`: 9 files, 170 tests pass. Final full run before those fixes: 220 files passed, 3 failed (the ones above). I did not re-run the whole suite after the fixes.
- Playwright through system Chrome (temporary config outside the repo, ports 4810/4811, production build): `e2e/cash-forecast-writes.spec.ts` 15 tests at 1440 and 390 = 30, all pass (one request on a double click, bodies, 409/403/422, lost answer locks, month flow with network order, disclosure, poisoned fixture, recovery, multipart, axe on the main pages). `e2e/cash-forecast.spec.ts` (v7) all pass; `e2e/cash-forecast-live.spec.ts` all pass after the edits above (the two edited tests re-run alone, the rest in the earlier full run).
- Proof file bytes cannot be read from the browser's request log; the e2e checks the multipart content type and that the mock (which parses the part) reported "Proof on file" after the re-read.
- Servers started for debugging were stopped by PID; ports 4810/4811 free; worktree clean and pushed.
