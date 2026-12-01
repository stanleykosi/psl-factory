STATUS: READY
COMMIT: adc619654d91dfab919ef26d822ec61e877fb1ef
BUILDER: builder
LANE: full

## What works
Branch `fe-fin-payroll-import-payroll-inputs-live`, frontend only, no backend change.
- Routes (all draw their own states; one refusal block "Payroll is restricted. You aren't admitted to this payroll record." for 403, "This payroll record wasn't found." for 404, same words and layout for an absent record and an invisible workspace; 401 gives the sign-in link):
  - `/projects/[caseId]/payroll`: request list, "No payroll requests yet." only after a 200, "New payroll request" form, one POST `{revision, reference, metadata, evidence_id}`, then opens the request.
  - `/payroll/[requestId]`: one row per provider file (version, accepted/held/refused, time, "Replaces version N", codes as served or raw), per-file Rows/Problems/Checked and the "rows need HR" table from `working-rows?status=held` (unknown amount reads "Unknown", quarantined reads Held with its source amount), multipart upload (size and provider-format checked before sending, optional fields only when filled, "This replaces an earlier file"), file error board (served findings, expected sheet only when a template names one, "Nothing was imported and nothing was changed." only when the response says held/refused, Upload again, Download template per listed format), template download saved as a file, "Continue to matching" (row count only when ready counts were served; one POST /work, then `/work/{work_id}`).
  - `/payroll/runs/[runId]?work=<id>` and `/payroll/inputs/[inputId]`: HR rows view (Staff, Component, Amount, Business unit, Result from served fields), match counts from `payroll-operations` for the keys sent (`counts: null` reads "Counts aren't available yet."), counts stay when rows answer 403, name checks (only when `configured`; compare, send difference, attest each by its own flag/side).
  - `/payroll/reports/[publicationId]`: Finance view: units, "Total (eligible)", "Individual pay is restricted.", no staff count, "Confirm you received this report" only with `can_acknowledge` (one POST to the report, never `aggregate-receipt`), questions with closed topics and per-flag buttons. Never requests rows, name checks or HR snapshots.
  - `error.tsx` boundary prints nothing of what was thrown.
- Data is in component state only: no query cache, no storage, row reads `cache: 'no-store'`, no name/amount/row key in any URL; errors never interpolate a row.
- Writes: one request per press via the scoped write lock, no retry, lost answer locks with "We couldn't confirm that this happened. Check the page before trying again.", success said only from the re-read (toast), 409 keeps typed values and re-reads, 403 never shows the server reason, csrf says "Press the button again.".
- Work-item panel (criteria 9, 10, 15): already provided by F-110's `payroll-operations` adapter (stage, finding, working rows, run combine/match/aggregate, `receive_hr`), so no second adapter was registered. Added two links there (`PayrollRunActions.tsx`): "See the match rows" (to the runs page with `?work=`) and "Open the report".

## Held (and why)
- Review verdicts on payroll input/run (criterion 11: Approve, Return, Withdraw approval, Approve draft match): no read serves which verdicts are allowed or the evidence id, so nothing is drawn. Needs a backend flag or a decision on where the evidence comes from.
- Create-request `evidence_id`: no live way to turn an upload into an evidence id (F-85 `fileToEvidence` is unconfirmed). The form asks for the evidence record number as a plain field. Replace with the picker once lane C confirms.
- Provider names on the create form are typed (the API offers no list), per Assumption 3.
- HR-side name attestation needs a snapshot id; it is taken from `payroll-operations` `selected.hr_snapshot_id` (so it works only on the runs page opened with `?work=`) and says so when unknown.
- "What we found" column of the error board is not drawn (the API serves expected sheet only). No HR record text, conflict reason or 136/2/2 strip beyond served counts.
- Criterion 31 (live Django on 8055) and the fidelity tool were not run (brief). Panel `key` for `finance-payroll/v1` is F-110's `payroll-operations`.
- Not done: screenshots against the boards by eye (axe, no side-scroll and DOM checks run at 1440 and 390).

## Spec vs code
- `startPayrollRun` in `payroll-run/payrollRunApi.ts` (F-110, unused) reads `.id` but the contract answers `work_id`; this feature has its own `startRun` that reads `work_id`. Coordinator may delete the F-110 one.
- Mock: persona `hr`/`hr_lead` are the admitted operators, `finance_lead` is aggregates only, `pm` is 403, `none` is 404; project 9202 = counts 200 / rows 403, 9203 = names not configured, 9204 = invisible workspace.

## Shared files touched
`mock/server.mjs` (one import, one reset line, one block), `tests/next-config.test.ts` (allow-list line), `src/api/types.ts` (payroll types appended), `src/features/payroll-run/PayrollRunActions.tsx` (the two links). No guard test needed narrowing.

## Tests run
- `npx tsc --noEmit`: clean. `npx eslint . --max-warnings 0`: clean.
- New: `tests/payroll-import-model.test.ts` (58, incl. the route-id/file-name families) and `tests/payroll-import-live.test.tsx` (25).
- Whole `npx vitest run`: 237 files, 5358 tests passed.
- Playwright `e2e/payroll-import.spec.ts` through system Chrome on 4850/4851 (production build): 18 passed (9 tests at 1440 and 390, axe wcag2a/aa/21/22, no sideways scroll). Servers stopped.
