STATUS: READY
COMMIT: 8c987171f8514e2f4c8ccbcef4463f91050e37b2
BUILDER: builder
LANE: full

## What works
- A work item whose panels hold `emergency` draws the emergency line from `GET /work/{id}/emergency` (new `frontend/src/features/emergency/`: model, adapter, Actions). Registered with one import line in `workspace/lines/index.ts`.
- Boards follow the read's stage and actions: refused (role only, no name/time/reason, track marks step 1 refused), authorise (asks first) and record outcome, review (one button "Confirm outcome", no return), retrospective decision (Product / Engineering Lead; approve or return, never reject), follow-up list and create form (only when `can_manage`), report with verdicts and receipts ("closed" only at `complete`), report review (Approve / Return / Refuse; note needed for the last two).
- Impact: null reads Unknown, 0 reads 0, blank form fields send null. Critical production / P1 null reads "Not classified".
- Writes: one press, one request, result from the re-read; a 201 whose re-read is not newer says "We couldn't confirm that this change was recorded" with "Check again"; 409 keeps typed text with the spec wording; 403 never shows the server reason; 403 on report review says "You can't review this report."; a lost answer locks (useWorkCommand).
- Proof is chosen only from the read's `evidence[]` of the right kind; none means disabled with "No proof is available yet."

## Held
- "Raise a new emergency change" link on the refused board: no existing way to open the Start work drawer from a work item, so omitted (spec allows omission).
- No proof upload (no backend route); no refuser name/time/reason, outcome note or implemented_at (not on the read).
- Follow-up `link_revision` and `complete` not built (out of scope).
- Spec said emergency types go in `src/api/types.ts`; I kept aliases in `emergencyModel.ts` (same pattern as escalation) to avoid touching shared files.

## Spec vs code
- Writes answer 201 (emergency) and 200 (reviews); the live schema is the contract and the mock matches it.
- Mock ids are 8001 to 8009 (assigned range) instead of 4301 to 4309; each has its own case id so the follow-up route can tell them apart.
- Follow-up fields use "Follow-up note" / "Follow-up proof" labels so they don't clash with the decision form's.

## Tests run
- `npx tsc --noEmit`, `npx eslint . --max-warnings 0`: clean.
- `tests/emergency-live.test.tsx` (22 tests: model rules, each board, each write body, 409, 403, double press, lost answer, unchanged re-read): pass.
- Whole `npx vitest run`: 218 files, 4931 tests pass (includes next-config allow-list and guard tests; no guard edits needed).
- Playwright via system Chrome on 4840/4841 (`e2e/emergency.spec.ts`, 16 tests at 1440 and 390: each board, no sideways scroll, axe WCAG 2.2 AA clean, empty form sends nothing, report approve from re-read): 16 passed.
- Not run: live Django check, fidelity tool and checks.sh (per brief).
- Servers stopped; worktree clean and pushed.
