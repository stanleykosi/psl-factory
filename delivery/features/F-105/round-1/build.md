STATUS: READY
COMMIT: 403680d6142ff4a93ab65a3e94e8463398933166
BUILDER: builder
LANE: full

## What works
- New page `/projects/[caseId]/accounts` (SCR-53 intake): submissions newest first; a held file shows "The file wasn't accepted.", "{n} findings. Nothing has started." (list length only), one row per finding (code, message, "Line n" or "Field x"); a legacy submission with only `findings` strings shows its text. No row table, no "File held until corrected" column.
- Submit form: file picker (shared EvidencePicker), evidence picked from the intake read's `extracts[]`, reference, entity, period, currency, basis, extracted-at, completeness (no default), control total (blank sent as `null`, hint "Not given if left empty."), source evidence. `case_revision` from the latest read, one key per attempt; after a lost answer the same key is reused. 409, 422 (message beside the field), 403 csrf, 403 (never the server reason), 401, 404 mapped. Inputs stay on a refused press.
- Units: shown from `can_confirm_units`; unit has no default ("Naira" only if the currency declared in this session is NGN, else "Whole units"); needs unit + note + evidence; sends `confirm_units`; the first submission then reads "Replaced by a newer submission" and is read only.
- Start line: accepted source with no work shows "Start management accounts" (reference field prefilled "Management accounts, submission N", editable; `adjustment_ids: []`; no `background`); then "Open the work".
- Work page panel `accounting` (adapter `accountingAdapter`, registered in `lines/index.ts`): investigating, owner needed (link to /setup/delegation), setup needed (each missing setting "Not set", link to /setup/rules/finance), returned (reason in quotes, declared scope read only, corrected-extract upload, multipart), other states show finding and next action only. Mapping rows (null amount "Not recorded", "Show more rows" only when the last row has a numeric `source_line`, "Not posted to the ledger"). Recheck reviewers / Reassess only where the read allows. Earlier and later version links. Link back to the project's trial balances.
- Done is said only from a re-read; one request per press; no automatic retry.

## Held (and why)
- Evidence for an uploaded file (LD-1): the form cannot turn an upload into an evidence id, so it needs an existing evidence in `extracts[]` and says "This file is not yet recorded as evidence." otherwise. Same for units evidence (no picker there) and the corrected-extract source evidence (taken from `extracts[]` of the intake read).
- Corrected extract: `useWorkCommand` does not hand back the 201 body, so the page shows "Done" from the re-read but does not show the new submission or its `work_id` link; the person follows "Trial balances for this project".
- The intake page cannot show a mapping (no `mapping_id` on submissions); the mapping shows on the work page only.
- Currency for the "Naira" label: the intake read carries none, so it uses the currency typed at the last submit in this page session; otherwise "Whole units".
- Not built (spec out of scope): resume action, adjustments, review/claim/decide/publish/delivery/recover (F-106), start drawer entry, a project-page link to the new page.
- Strings from the 4-station track, agent card, "412 rows", etc. are not drawn (D-182).
- Criterion 18 (live Django check) not run.

## Spec vs live contract
- `accounting_mapping` types `unit` as the single constant `major_currency`; the page shows any unit text as sent via a word map.
- Mock case numbers 7450 to 7453 and work ids 7401 to 7410, 7499 used (not the spec's ...0053 and 5301 ids) because those are the ids in my allowed range.

## Shared issues for the coordinator
- `LoadingState` (`src/shell/FrameStates.tsx`) used as a server-component `<Suspense fallback>` throws "Attempted to call cx() from the server" in `next start`; `/projects/[caseId]/retrospective/page.tsx` does the same. My page avoids it by not using Suspense. Worth one fix in FrameStates or Skeleton.
- Playwright browsers are not installed on this machine; I ran the spec through a scratch config with Chrome (`channel: 'chrome'`) outside the repo.

## Changes
- `frontend/src/features/accounts-intake/` (new): `model.ts` (shapes, words, bodies), `useIntake.ts`, `AccountsIntakeView.tsx`, `Submissions.tsx`, `SubmitForm.tsx`, `accountingAdapter.ts`, `AccountingActions.tsx`, `accounts.css`.
- `frontend/src/app/projects/[caseId]/accounts/page.tsx` (new route).
- `frontend/src/features/workspace/lines/index.ts`: one import line at the end of the import block.
- `frontend/mock/accounts.mjs` (new), `frontend/mock/server.mjs` (import, reset, one routing block incl. the `finance-accounts/v1` branch of POST /work), `frontend/tests/next-config.test.ts` (one allow-list line).
- Tests: `tests/accounts-model.test.ts`, `tests/accounts-live.test.tsx`, `e2e/accounts-intake.spec.ts`.

## Tests run (from `frontend/`)
- `npx tsc --noEmit`: clean. `npx eslint . --max-warnings 0`: clean (and on the new files again at the end).
- `npx vitest run tests/next-config.test.ts tests/mock-contract.test.ts tests/line-adapter.test.tsx tests/live-work-item.test.tsx tests/accounts-model.test.ts tests/accounts-live.test.tsx`: 401 passed (28 model + 22 live of mine).
- Playwright `e2e/accounts-intake.spec.ts` on production build, ports 4840/4841, 1440 and 390: 20 of 20 passed (list, held findings, units, start, submit null control total, 409/422, 7401 to 7405, 7499; no horizontal scroll; axe clean on the states tested).
- Servers stopped; worktree clean and pushed.
- Follow-up: success results are toasts (useToastWhen); whole vitest suite run once: 4990 of 4991 passed, the one failure (a test of mine that looked for the toast text inside a card) fixed and re-run green with no-success-callouts.
