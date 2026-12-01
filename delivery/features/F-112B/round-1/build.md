STATUS: READY
COMMIT: 3dd98c099accbc00c430e078f925d401893d758b
BUILDER: builder
LANE: full

## What works
- Steps 2 to 5 of a change on its work page, extending F-112 (`frontend/src/features/change-request/`). Sections added: Change notice, Execution, Go-live note, Delivery jobs, Closure (`followSections.ts`). "Delivered" is drawn only when the document's `receipt_ids` is non-empty; otherwise "Not delivered yet"; the job status is shown as served; no time, name, "verified" or agent card.
- Five writes in `FollowActions.tsx` (inside `ChangeActions`), pure bodies in `changeBodies.ts`: `document_review` (Approve/Return/Reject per the row's `verdicts`, note required, confirm on Return/Reject), `execution` (only at stage execution; kind, note, proof from `evidence[]`, optional scope items; dossier_id and candidate_id null), `close` (behind "Record signatures"; mode, receipt from the union of receipts, two proof choices, six fields per signer, ISO time with offset; owner applicability hides the client part, sends both null and confirms; fresh `operation_key` per command), `operate_delivery` (Retry when `can_retry`, Cancel when status is not delivered/cancelled/complete; reason and confirm), `restart` (only when `can_restart`; reason and confirm).
- Sending, locking, error words and 409/403/csrf/422/429/503 are the shared `useWorkCommand`. A lost answer locks and a "Check again" button re-reads only. Success is told from the re-read.
- Mock: `mock/change-live.mjs` ids 7701 to 7711 and 7799 (404), with validation of all five bodies; route regex extended (registered in server.mjs comment only).

## Held / differences
- Per-kind execution state is not in the read: the four rows read "Unknown"; after a send the form says what this page sent.
- 422 field messages show in the one notice (useWorkCommand), not beside each field.
- Spec says execution `kind` enum labels; live code values are plan_updated, implemented, testing_validated, documentation_updated (used).
- Not built (out of scope): milestone link, Tola cards, delivery times. Spec fixture ids 4301.. replaced by 7701.. (assigned range).
- Live Django check (criterion 25) not run; no backend run. Mock only.

## Shared-code notes
- Old guard narrowed: `tests/rfp-submission.test.tsx` DELIVERED_ALLOWED gained the two new files (one comment line). `tests/change-model.test.ts` part-1 guard skips the three F-112B files for the action names (timers still banned everywhere).
- No change to `src/features/workspace`.

## Tests run
- `npx tsc --noEmit`, `npx eslint . --max-warnings 0`: clean.
- New: tests/change-bodies.test.ts, tests/change-followthrough.test.tsx (28), plus change-live/model/log: pass.
- Playwright (system Chrome, temp config outside repo, production build, ports 4820/4821) e2e/change-followthrough-live.spec.ts at 1440 and 390: 10 of 10 pass, includes axe; screenshots checked for 7708 at 390.
- Whole `npx vitest run`: 5001 of 5002 passed; the one failure (rfp-submission guard) fixed and re-run: pass (with next-config.test.ts, 56 pass).
- Servers stopped; ports 4820/4821 free.
