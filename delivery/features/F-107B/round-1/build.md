STATUS: READY
COMMIT: 41568f372054b8c084664916d1c07d52cd07d35e
BUILDER: builder
LANE: full

## What works
- BU totals page (finance-bu/v1) now draws publish, receipts (Finance and recipient) and verified, chosen only from the served read (`viewOf`/`receiptOf` in `model.ts`). F-107's "Sent." note is gone.
- Publish totals: one POST `business-units` `{action:'publish',expected_revision,case_revision}`, no key. Confirm I received it: one POST `aggregate-receipt` `{publication_id}`. Both via `makeCommand` + `useWorkCommand`. Done is said only from the re-read; otherwise "Recorded. The page will update when the publication/receipt is applied." Uncertain results lock (revision-keyed) and never resend.
- Finance waiting board shows "Receipts recorded: N" (length of `receipt_ids`) only. Verified shows "Verified {local time}" only when `verified_at` is set; a stage word "verified" with no `verified_at` is not drawn at all.
- Mock: `frontend/mock/work-bu.mjs` ids 8710-8721 (not 4710; assigned range 8700-8799), canary keys in raw responses, scenarios forbidden, missing, rate, already, noapply plus the existing stale/drop/drop0/invalid/csrf. No `mock/finance*` change. No change to `server.mjs` or the allow-list (work-bu.mjs already registered).

## Held / hidden (D-182/D-187) and why
Recipient names and counts, per-recipient list, "7 OF 7"/denominator, Coverage, Private data, Posted to the ledger, "Cancelling now..." (1.25.0 serves no cancel/withdraw/retract after publish; none drawn), the BU publisher line, the "Adaeze"/"6"/disclosure tags, "Staff 58", abbreviated money. Not served by the API.
Not run: live Django proof (criteria 25, 26). I did not start Django; a live publish messages real recipients. Mock proof stands. Needs the coordinator or a seeded test project.

## Notes
- Added stage-hiding: `statusSection` skips a served stage containing "verified" when `verified_at` is null (acceptance 9/10).
- Receipt mock does not bump the work revision, so a lost receipt answer stays locked until the re-read shows `receipt_id` or the page is reloaded.
- No toasts or success callouts added; guard tests pass unchanged.
- Spec says 4710-4719; used 8710-8719 (+8720 job claim, 8721 unknown amount/null period).

## Tests run (from the worktree frontend/)
- `npx tsc --noEmit`, `npx eslint . --max-warnings 0`: clean.
- `tests/business-units-model.test.ts`: 22 pass (state table, bodies, null-token holds, canary, Unknown).
- Whole `npx vitest run`: 231 files, 5204 tests pass.
- Playwright (system Chrome, ports 4850/4851) `e2e/finance-bu-publish.spec.ts`: 36 pass at 1440 and 390 (axe, no side scroll, one POST on double click, exact bodies, scenarios). One test-side fix (textContent for case-sensitive check) re-run: pass. I did not run the older finance-bu e2e or the fidelity tool (per brief).
- Servers on 4850/4851 stopped by PID.
