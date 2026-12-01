STATUS: READY
COMMIT: a0d1f121eefcfd5369a0169833a1396ca6e29464
BUILDER: builder
LANE: full

## What works
Extends F-105's accounting panel (`frontend/src/features/accounts-intake/`) with the five boards, chosen by `accountingBoard()` (publishModel.ts) from the one accounting read:
- Reviews: table of parts and subjects (status as returned, reviewed time or "Not recorded"), "after all N reviews" line, per-task panels (ReviewPanels.tsx): "Take this review" (claim, task revision), verdict buttons only from `verdicts[]`, "Reviewed against" evidence select (preselected when one; disabled with "No review evidence is available yet." when none), note (required for return/reject, max 2000). Unsent note is shown back after a 409. Recheck reviewers and Reassess (F-105) now also refuse a reason over 2000 chars; Reassess shows "No source to reassess" when `source_id` is null.
- Drafting: calculated time or "Not calculated yet", id-backed done lines, "Needed before it can be published". No money, steps, Ask Chidi.
- Publishing: "Delivery n" with raw status, "Receipts recorded", no tick, no control.
- Uncertain: headline, "nobody gets it twice", what we know. No resend/retry/cancel.
- Verified: only with `state: verified` and a publication; facts, "Reviews: N subjects, all approved" only when true, ledger "Not posted" on every board with a publication.
- Mock: `frontend/mock/accounts-publish.mjs` (work 8501-8509, tasks 8801-8804), registered in server.mjs and the allow-list (one line).

## Held / deviations
- "Check what happened": the work item's own controls row already draws it from `item.actions` (same as the archive page). I did not add a second button, to avoid two reconcile senders. The uncertain board points to it when `can_reconcile`. If the server lists `can_reconcile` without the `reconcile` action, no button shows.
- Polling: the page polls only on `processing` (shared `needsPolling`, not touched). Publishing/drafting boards in `waiting` state do not poll. A change would be in the shared work-item model.
- Evidence link on a decided subject: no evidence route exists, so "Evidence {id}" is plain text.
- 403 never shows the server reason (brief rule overrides spec criterion 7). 409 wording is F-105's existing "This changed while you were working. Check and try again."
- Predecessor/successor lines are F-105's existing links.
- Task `claim` success text is the shared "Done. This item is now: ..." toast.
- No live Django check done (criterion 23 not run). No fidelity run (per brief).
- I changed two F-105 unit tests in `tests/accounts-model.test.ts` that asserted the old deferral (review text hidden; reassess absent without a source).

## Tests
- `npx tsc --noEmit`, `npx eslint . --max-warnings 0`: clean.
- `tests/accounts-publish.test.tsx` (20 tests), accounts-live, accounts-model: pass.
- Whole `npx vitest run`: 229 files, 5149 tests passed.
- Playwright (system Chrome, ports 4850/4851), `e2e/accounts-publish.spec.ts` at 1440 and 390 with axe: 14 passed (12 in the first run, the two reviews tests fixed and rerun green).
