STATUS: READY
COMMIT: aaa09a842f77286a7e2d5280bab5695139054e5a
BUILDER: builder
LANE: full

## Summary
- Setup now reads and writes through the live API (1.24.0). It opens on the company (`GET /setup/scopes`); Rules and Delegation read through the company's authority workspace; Templates always chooses a workspace.
- Rules show label, area, version, value or role names, and a status word on every row. The "not set" badge counts MISSING only. Each rule has an Open link (own-site paths only) and a Versions disclosure with one review button per action the server returns. No Edit control; `typed-drafts` is never called.
- Delegation reads with names, reason and status. Add delegation saves a draft: signed PDF, then decision record, then draft, with the submission key reused on retry. The draft shows under "Waiting for review" with the server's review buttons; the list does not gain the row.
- Templates show kind, who and when, test tag and banner, download link; a new version is sent with its proof and shows only once the re-read lists it.
- Old v7 Setup writes and the "Set a rule" panel are removed from `src/features/setup`; a vitest greps for them.

## Changes
- `src/features/setup/api.ts` (rewritten): live calls only. `scope.ts`, `SetupScope.tsx`: scopes loader (10 pages), company and workspace choice, selectors, address handling, states. `src/app/setup/layout.tsx` (new) holds the one scopes read; `(tabs)/layout.tsx` adds a Suspense boundary.
- `rules.ts`, `RulesView.tsx`, `AreaRules.tsx` (Finance and Delivery pages, now thin wrappers), `VersionList.tsx`, `useSetupRules.ts`.
- `delegation.ts`, `DelegationView.tsx`, `DelegationForm.tsx`, `ProofFields.tsx` (shared proof step), `templates.ts`, `TemplatesView.tsx`, `TemplateUploadPanel.tsx`, `useTemplates.ts`, `writes.ts` (one write at a time, failure words), `read.ts` (read hook), `Notice.tsx`, `ReadStates.tsx`.
- `SetupFrame.tsx`: tab links and the phone back link keep `company`/`workspace`; the old read-state helper was removed. `format.ts` trimmed to dates. `setup.css`: selector bar, versions, waiting panel; old column widths removed.
- Deleted: `SetRulePanel.tsx`, `contract-proposal.ts`, `useRuleSave.ts`, `useDelegationAdd.ts`, `useDelegations.ts`, `useTemplateUpload.ts`, and the old UI tests and e2e specs for the v7 screens (`setup-rules`, `setup-delegation`, `setup-templates` tests and specs). The v7 mock files and their mock tests stay.
- Mock: `mock/setup-live.mjs` (ids 7301 to 7303; variants by cookie `psl_mock_setup`: default, two, nopolicy, nocompany, readonly, empty), registered in `mock/server.mjs`, one line in `tests/next-config.test.ts`. The mock also exposes `/__mock/setup-live-replacements` because a browser cannot read a streamed multipart body.

## Fixes
- None (round 1).

## Acceptance criteria
1. [x] Opens on the first company, rewrites the address: Playwright (log shows `GET /setup/scopes` then `GET /setup/<case>/rules`, no `/projects` call).
2. [x] Company selector only with more than one company; change re-reads and updates address; reload keeps it: Playwright, variant `two`.
3. [x] Tab links keep `company`: Playwright.
4. [x] No policies: text shown, no rules or delegation request: Playwright.
5. [x] No company: workspace selector on Rules; Templates always has it: Playwright.
6. [x] Status text on every row, badge = MISSING count: Playwright and unit tests.
7. [x] Finance and Delivery pages filter by area: Playwright, unit test.
8. [x] 404 shows the no-access text with the selector usable; 500 shows "We couldn’t load the rules." with Try again; signed out shows the signed-out state: Playwright.
9. [x] No Edit, no `typed-drafts` request; Open link present: Playwright. (Not asserted on every Setup flow, only Rules.)
10. [x] Versions: draft shows only "Mark reviewed", active only "Withdraw", none shows no button: Playwright.
11. [x] Review asks first, posts `{case_revision, state_id, transition}`; 409, 403, 422 handled: Playwright with the body asserted.
12. [x] Delegation rows, "Person not listed", blank reason, status words: Playwright and unit test.
13. [x] Three requests in order with the right bodies, `checked: true` only after the tick, `effective` = `starts`, draft wording, list unchanged: Playwright at 1440 and 390.
14. [x] Failed then retried save reuses the key; proof and file are not repeated; 422 marks the field and keeps entries; 413 shows the file message: Playwright.
15. [x] Add delegation and Upload new version disabled with their reason, no write: Playwright.
16. [x] Templates fields, test tag and banner, download only when set, no Line column or versions count, page two uses the first cursor: Playwright.
17. [x] Replacement posts previous, proof, revision, request_key, file; re-read shows the new version; 409 shows message and re-reads: Playwright (fields read by the mock).
18. [x] No v7 save, upload or SetRulePanel under `src/features/setup`: vitest grep.
19. [x] Mock shows all three tabs and selectors: screenshots checked at 1440 and 390.
20. [x] Unit tests (count, status maps, company resolution, scopes paging, proof sequence, own-site links), Playwright specs in the three spec files.
21. [ ] Live check against Django: not run (optional in the brief).

## Validation
All from `frontend/`:
- `npx tsc --noEmit`: clean. `npx eslint . --max-warnings 0`: clean.
- vitest: `setup-live`, `setup-delegation-mock`, `setup-mock`, `setup-templates-mock`, `setup-proposal`, `next-config`, `mock-contract`, `line-adapter`, `live-work-item`, `shell-live`, `focus-rules`: 11 files, 464 tests passed.
- Playwright `e2e/setup.spec.ts`, `setup-delegation.spec.ts`, `setup-templates.spec.ts` on ports 4830/4831: 28 passed (includes axe at 1440 and 390 on the list pages). This machine has no downloaded Playwright browser, so I ran it through system Chrome with a throwaway config that I deleted; nothing of it is committed.
- Fidelity tool and `checks.sh` not run, as the brief says.
- Servers I started are stopped.

## Where the live code or the brief differs from the spec
- `GET /setup/{case}/delegations/options` returns `people` and `proofs` only when `?role=` is given (backend `setup.py`). The form reads roles first, then re-reads with the chosen role. Spec said "no role".
- The brief says a 403 never shows the server's reason; the spec says reviews show it. I followed the brief ("You can’t do this."). A refusal for a missing separate reviewer therefore reads as a plain refusal. Coordinator to confirm.
- The draft's `starts` and `ends` are date-times with an offset. The form has dates only, so `starts` is the start of that day and `ends` the end of that day in Lagos (+01:00), and `effective` equals `starts`. This is my mapping, not from the board.
- The delegation add button on the form reads "Save as draft"; the opening control is "Add delegation".
- After a lost answer the control locks and shows "We couldn’t confirm that this happened. Check the page before trying again." with Check again (a re-read). The retry then resends the same body and key. Review presses lock the same way. The spec's separate "We couldn’t confirm the save." wording is not used.
- Test banner: "Every document currently uses a test template…" when all loaded rows are samples and there is no later page, otherwise a "Some documents…" variant I wrote. Coordinator may want the design engineer to confirm.
- The old `setup-delegation.test.tsx` (flaky under load) is gone with the v7 delegation UI; its replacement checks are Playwright specs and unit tests, which do not depend on timing.

## Held
- Rule value edits (no draft path), first-template registration, roles, staff accounts, costing rule, payroll visibility, policy scopes/impact, ending a delegation early: not built, as in the spec.
- Template Line column and versions count: no source, not drawn.
- Versions disclosure and review buttons are on desktop only; phone cards are read-only as drawn.

## Shared code
- Recurring: `useScopedWriteLock` and `useWorkCommand` fit work items only, so Setup has its own small write lock (`writes.ts`). If other features need the same for non-work pages, it could move to a shared place.
- `uploadCaseFile` from `src/features/workspace/evidence.ts` is used as is, with no change to shared files.
