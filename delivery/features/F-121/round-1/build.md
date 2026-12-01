STATUS: READY
COMMIT: 2b044b0071201da2b71bb73791ee346a023baac7
BUILDER: builder
LANE: full

## What works
The escalation work item page (panel key `escalation`, `GET /work/{id}/escalation`) draws:
- Asked for (direction and target, "Escalate to the client" for escalate/Client; other values shown as given) and the Next line.
- Declined / rework line with role, date and the note in quotes (no quote when the note is null); decisions list newest first.
- The message ("Message v{n}", each section as given, recipients as given, or "Recipients not available to you."); while a review is open the recipients sit in the heading.
- Delivery receipts, one row per `receipts[]` entry, with the "doesn't resolve the issue" sentence. "Verified" shows only when the page state is verified.
- Controls, only what the read lists: "Decide · {role}" with a note and the verdict buttons (approve "Escalate to the client", reject "Don't escalate", return "Return for rework"; note required to refuse or return); "Send for review"; "Approve and send" / "Return with a note" (`/reviews`, kind document); a Delivery block with Retry and Cancel (cancel asks yes/no, reason required) per job's `operations`; "Check original delivery" in `awaiting_reconciliation` / `effect_uncertain`.
- All writes go through `useWorkCommand` (one press, no retry, lost answer locks, 409/403 words, success told from the re-read). Notes survive refused presses.

## Differences from the spec (the live code is the contract)
- The spec's `Panel` member on `LineAdapter` was not needed: main already has the `Actions` slot (F-87), used as the closure line does. `adapter.ts` and `LiveWorkItemView.tsx` are unchanged.
- Files live in `src/features/escalation/` (the repo pattern), not `workspace/`.
- Live panel key checked in `apps/core/factory_api/work.py`: `pmo-escalation/v1` gives `escalation`, url `{root}/escalation`. Matches.

## Shared-file changes
- `src/features/workspace/useWorkCommand.ts`: `escalation.check_original_delivery` added to the LOOKUPS set (one id), so a lost answer never locks the lookup (spec criterion 14).
- `lines/index.ts`: one import line. `mock/server.mjs`: one import, one reset call, one route block. `tests/next-config.test.ts`: one allow-list line.

## Held
- A 404 or 401 on the panel read: `PanelView` (shared) swallows every panel error into the "We couldn't load this part of the page." callout, so a 404 on this panel does not replace the page with "This record is unavailable." (spec criterion 18, first half). This is the same for every line; fix once in `PanelView`'s catch (call `onAccessLost` for `not_found`/`unauthenticated`). The 500 case works and is tested.
- Review `reject` verdict draws no button (spec Question 3 recommendation).
- Live Django check (criterion 23) not run; the key and read shape were checked against the backend code.
- Design fidelity tool not run (brief says not to). Layout reuses the shared section and `wr-*` styles; screenshots not compared to the SCR-51 artboards.

## Mock
`frontend/mock/escalation-live.mjs`, ids 7201 to 7212 (7201 investigating, 7202 decide, 7203 declined, 7204 rework, 7205 drafted, 7206 review, 7207 received/verified, 7208 uncertain, 7209 no rights, 7210 hidden recipients, 7211 always 409, 7212 always 403).

## Tests run (from `frontend/`)
- `npx tsc --noEmit`: clean. `npx eslint . --max-warnings 0`: clean.
- `npx vitest run tests/next-config.test.ts tests/mock-contract* tests/line-adapter* tests/live-work-item* tests/escalation-model.test.ts`: 370 passed. `tests/work-commands.test.tsx`: 42 passed.
- New `tests/escalation-model.test.ts` (19): words, every board, null note, newest-decision rule, bodies, validators, no receipt means no delivered, tokens.
- `e2e/work-item-escalation.spec.ts` at 1440 and 390 on ports 4820/4821: 32 tests, all pass (ran with system Chrome through a temporary config, since Playwright's own browser is not installed on this machine; the temp config is removed). Includes zero writes on load, double-click sends one, blank-note holds, 409 keeps the note, 403, lost answer locks, axe clean, no side scroll.
- Servers stopped; worktree clean and pushed.
