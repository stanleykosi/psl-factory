STATUS: READY
COMMIT: 449f6ee62928b869f8fd072d976f0fcc69901361
BUILDER: builder
LANE: full

## What works
On a fixed-assets work item (`assets` panel) the page now draws the writes, all in `AssetsActions.tsx` (the existing `Actions` slot) with forms in `AssetsForms.tsx` and the rules in `assetsModel.ts`. Every control follows the read alone (`review_options`, `review_evidence`, `opening_return`, `register`).
- Review: one form per listed option ("Review the asset register" / "Review the dates" (basis) / "Review the schedule"), only the verdicts the option lists ("Withdraw approval" = revoke, only where listed). Evidence chosen from `review_evidence` with nothing preselected; buttons off with "No evidence is available to attach." when empty. Note required for return, reject, revoke; approve may go empty. Schedule body is `kind:'schedule'` with no `purpose`; register/basis are `kind:'asset'` with `purpose`. Revisions come from the read (`expected_revision`, `case_revision`) through `makeCommand`.
- Capture a register (only when `register` is null and evidence is listed): reference checked with the server pattern; case id from the item, no input for it.
- Record dates with a PDF proof (multipart): asset chosen from the unclear-date assets, optional dates left out when empty, fraction basis, evidence, PDF (wrong type or over `PROOF_MAX_BYTES` refused before sending).
- Correct and resubmit (multipart, only when `opening_return` is set): `target_id` and `review_id` come from the read, reason and PDF required.
- Sending, press lock, uncertain-write lock, CSRF refresh, 409 re-read and 403/404 wording are `useWorkCommand`'s (it already does multipart). "Recorded." is a toast from the re-read (`useToastWhen`), never a success callout. A server hold message (403) shows as returned; no client rule about who prepared or may review.
- The adapter now has `commands`; F-102's read mapping, panels and the proof/accounting-note links are unchanged. Nothing under `src/features/workspace/` changed.

## Held / not drawn (not served by the API)
- The returner's quoted note on the returned board, accounting-note text, "Chidi never reads asset values", phone short money form, review dates, "Feeds MANAGEMENT ACCOUNTS" (spec D-182). No evidence for these: grep for the two strings returns nothing.
- Capture has no board; it is a plain form under the empty-register line (spec assumption 2).
- 422 field messages show in the notice under the pressed form (text plus the first field message), not against the individual input.
- Live Django evidence (spec AC17): not run; no live case in a review state was available to me. Mock result only.

## Spec vs code
- Spec fixture ids (3901..3918, ports 4990/4991) are replaced by ids 8301..8312 on ports 4840/4841 as instructed. New mock `frontend/mock/assets-reviews-live.mjs` (reads and writes, keeps an accepted-write log at `GET /__mock/assets-log`, cleared by `/__mock/reset`); `assets-live.mjs` only gained `export` on some constants it shares. No `frontend/mock/finance*` or payments fixture touched.
- Spec says useWorkCommand may be JSON only; it now handles multipart, so no separate sender was built (Question 4 resolved as (b)).

## Tests run
- `npx tsc --noEmit` and `npx eslint . --max-warnings 0`: clean.
- `tests/assets-model.test.ts` (13: option-to-form mapping, bodies for both review variants, notes rule, reference pattern family, PDF refusals, commands/tokens), `tests/fixed-assets-writes.test.tsx` (18: real page and hook against the mock: disabled until evidence, one request per press, double press, empty-note refusals, hold, 409, lost answer locks, CSRF refresh, 422 keeps values, capture, dates, opening proof, no write on load, unknown never 0), `tests/next-config.test.ts` (allow-list line added).
- Whole suite `npx vitest run`: 224 of 225 files passed; the 2 failures were F-102's own read-only guards in `tests/assets-live.test.tsx` (commands undefined; no approve/return buttons on 3905). Updated to say the writes are now F-102B's; re-run of that file plus asset-schedule and next-config tests: 86 passed. No flakes seen.
- Playwright (system Chrome, temp config outside the repo, production build, ports 4840/4841): `e2e/fixed-assets-reviews.spec.ts`, 16 tests at 1440 and 390, all pass: bodies of the register and schedule reviews, multipart parts via the mock log, no POST on load, hold with no resend, 409, 422, capture, no horizontal scroll, axe clean. Screenshots looked at (8303 phone).
- Not run, per the brief: fidelity tool, `delivery/checks.sh`.

## Notes for the coordinator
- Servers started by me on 4840/4841 were stopped when Playwright exited; worktree is clean and pushed.
- `useWorkCommand` locks per command id, so one uncertain review write locks all review forms on the page until the item's revision changes (safe, slightly broad).
