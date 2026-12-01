STATUS: READY
COMMIT: 2f21f79b653400289d0be18fd972601d466321de
BUILDER: builder
LANE: full

## Summary
- On a live work item, when the tracking read serves `can_record_delivery_observation: true`, this item's own `delivery_observation_url` and at least one uncertain effect, the page draws "Confirm what happened": three radios (none chosen), a Reason box (4000 max, counted), the shared proof picker and "Record and continue". It sits under the controls row (F-87).
- One press sends the proof (`POST {proofs_url}`, once, kept if the next call fails) and then `POST {delivery_observation_url}` through `useWorkCommand`. Success is said only after the re-read: "Recorded: It didn't arrive, <time>. This item is now: <state>."
- More than one effect gives one panel each, headed by the job type in words (never the job id). The page never offers or sends a resend; recording never changes anything else.
- Lost answers: the observation list (or the proofs list) is read to settle it; if not found or unreadable, the button locks with "We couldn't confirm that this was recorded. Check the page before trying again." and nothing is sent by itself.
- Mock ids are 9501 to 9506 (spec's 4112 to 4115 were taken); the backend code was not edited.

## Changes
- `frontend/src/features/work-item/live/DeliveryObservationPanel.tsx` and `.css`: the panel (new).
- `frontend/src/features/workspace/deliveryObservation.ts`: proof POST, proofs and observations reads, URL rule, list matching (new).
- `frontend/src/features/workspace/workItemCommands.ts`: new `observeCommands(item, tracking)`; one `work.observe.<job_id>` descriptor per effect (the id carries the job id so each effect has its own uncertain lock).
- `frontend/mock/observation-live.mjs` (new), `frontend/mock/server.mjs` (import, route block, reset), `frontend/tests/next-config.test.ts` (one allow-list line).
- `frontend/tests/delivery-observation.test.tsx` (19 tests), `frontend/e2e/work-item-controls.spec.ts` (new describe at the end, 15 cases at 1440 and 390).

## Shared-file changes (used by every line)
- `LiveWorkItemView.tsx`: one import and one `<DeliveryObservationPanel .../>` line after `<ItemControls/>` in `Overview`. It draws nothing unless the tracking read serves the flag, URL and an effect.
- `workItemCommands.ts`: additive export only; the existing commands are unchanged.
- `mock/server.mjs`, `tests/next-config.test.ts`: one registration each. `useWorkCommand`, `adapter.ts`, `EvidencePicker`, `src/api/*` are untouched.

## Fixes
- none (round 1)

## Acceptance criteria
1. [x] Panel on 9501, none on 9503/9506/4107: e2e, no radio or file input on 4107.
2. [x] Disabled reasons in order; 4001 chars refused (maxLength 4000): unit and e2e.
3. [x] Proof body then observation body, in order, exact JSON: e2e and unit.
4. [x] No resend/remind/verif/approv in the panel; footer and sublines as specified: e2e text search (the intro's own "Nothing is resent until a person confirms" is the spec wording and is excluded from the search).
5. [x] Retry after a 422 sends only the observation: unit and e2e count POSTs.
6. [x] 403 / 409 / 422 / 429 / 503 / csrf_failed words as given; no automatic second send (csrf: one session read, 30 s of fake time): e2e and unit.
7. [x] Dropped answer: list holds it = Recorded; list empty or list fails = locked, nothing sent over 60 s of fake time: unit and e2e.
8. [x] Dropped proof answer: proofs list read first, no second proof when held; not held = "The proof was not attached" and no observation; failing list locks: unit.
9. [x] 9504 (null case_revision) and 9505 (null revision): disabled, version reason beside it, no observation sent: unit and e2e.
10. [x] 9502 two panels, each its own effect (732 captured), no job id shown: e2e.
11. [x] No POST on load; the check button and the panel are independent; a double press sends one request (unit). `liveApi.POST` for the new calls is only in `deliveryObservation.ts` (proof) and `useWorkCommand` (observation).
12. [ ] Live Django check: NOT RUN (unproved). No local item with the flag true was looked for; the coordinator can run it.
13. [x] Looked at 1440 and 390 screenshots (`/private/tmp/claude-501/pw-f93/shots/`): no overlap, radios, Reason, proof and button fit on the phone, no gap on absent (e2e checks 9503).
14. [x] Whole vitest suite passes; I did not run `workspace.spec.ts` / `work-item.spec.ts` (not asked by the brief).
15. [x] Unit tests for `work.observe` and the panel exist.

## Held / differences from the spec
- Spec says the descriptor id is `work.observe`; it is `work.observe.<job_id>` so two panels do not share one lock.
- Unlock after an unknown answer is by the item `revision` changing or a page reload only; the page has no other trigger to re-read the list, so "list changed" cannot happen by itself.
- After a page reload the panel draws its inputs again (what was recorded is not read back into the panel; the server's revision check and the list are the guard). Not asked for by the spec.
- If the item has no valid `proofs_url`, the picker is drawn disabled with "We can't attach proof to this item."
- Phone: no pinned bottom bar; the button is full width in the flow. The board's "No receipt found after 6 checks" and "Chidi" are not drawn (no source), as the spec says.
- The proof picker's phone zone reads "Take a photo or choose a file" (shared FileUpload, PDF only).
- Fidelity tool and `checks.sh` not run, per the brief.

## Validation
- `npx tsc --noEmit` and `npx eslint . --max-warnings 0`: clean.
- `npx vitest run tests/delivery-observation.test.tsx`: 19 passed.
- Whole suite `npx vitest run`: 242 files, 5416 tests passed (no guard test needed narrowing; no success Callout is used, the result is a toast plus the Recorded line).
- Playwright via system Chrome, ports 4840/4841, `-g "uncertain send"`: 30 passed (15 at 1440, 15 at 390), including axe.
- Servers stopped; worktree clean and pushed to `fe-connect-1-uncertain-send-live`.
