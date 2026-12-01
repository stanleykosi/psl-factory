STATUS: READY
COMMIT: 19840c65cb45a714a11951fcadb39ecf5fa5787f
BUILDER: builder
LANE: full

## Acceptance I built to
1. The deciding board (`/work/17/decide?task=41`) draws a Basis row from `invoice_packet.basis` and a "Prepared by {name} · {time}" row from `prepared_by` and `prepared_at`, exactly as served.
2. When `changes_from_previous` has changes, a "Changed since v{n}" row lists each served change as "Field: before to after" (empty side reads "Not given", amounts formatted from the decimal string); with none, no row is drawn.
3. When the task read has `review_stations_url`, the page reads `GET /work/{id}/accounting` and draws `review_stations` (label, then subject statuses as served) above the rows; no link or a failed read draws nothing and the board still works.
4. Not-yours board: the sentence comes from `decision_hold_code` (task_closed, claimed_by_other, review_needs_update, not_assigned, decision_unavailable) in plain words; a null code gives the old generic sentence with no reason. The page never computes who may act: controls and claim still follow only `can_decide`, `can_claim`, `claimed_by_you`.
5. Not-yours board also shows a Basis box and "Prepared by {name}, {time}" from the packet; on a phone amount and basis share the first row, Waiting spans the second.
6. Evidence choices come only from `review_evidence`: no radio is pre-selected and Approve, Return and Reject stay off until one is chosen (unchanged, re-tested).
7. Stale board says "Version {n} was drafted at {time}." from the current read's `prepared_at`, then "Version {m} can no longer be approved."; no cause or agent note.
8. The done board still says approved, returned or rejected only after the re-read (unchanged, existing tests pass); no new success callout.
9. Tests: `tests/decide.test.tsx` (new "details the API now serves" block, 13 tests), `tests/mock-live-decide.test.ts`, `e2e/decide-details.spec.ts` at 1440 and 390.

## Summary
- API 1.24.0+ serves what D-182 hid in F-64; per D-185 the decision desk now draws it, with no invented names, chain or reasons.
- The "approval chain" is what the server serves: `review_stations` via `review_stations_url`. The backend sets that link only for accounting reviews (`apps/core/factory_api/work.py` task read), so Finance invoice tasks show no steps.
- Cannot-act reason is the server's `decision_hold_code`, worded plainly; null means no reason.
- Backend code (`apps/core/factory_api/work.py`) is the real contract and matches the openapi 1.27.0; A-19 and A-21 answers agree.

## Changes
- `frontend/src/features/decide/LiveContent.tsx`: Basis, Changed since, Prepared by rows; `ReviewSteps` list (reuses the existing `.decide-steps` CSS).
- `frontend/src/features/decide/useLiveDecision.ts`: `useReviewSteps` (one GET on the accounting read when linked; failure draws nothing).
- `frontend/src/features/decide/DecideView.tsx`: draws steps; passes drafted time to the stale view.
- `frontend/src/features/decide/LiveStates.tsx`: hold-code sentences, basis box and preparer line on not-yours, drafted time on stale.
- `frontend/src/features/decide/decide.css`: phone strip layout with a basis box.
- `frontend/mock/live-decide.mjs`: task 42 carries `not_assigned`; cookie `psl_mock_decide=chain` adds a change list, `review_stations_url` and the accounting route.
- Tests as above.

## Fixes
None (no earlier round).

## Held
- Chidi "agent note", "was alerted at" line, and the stale "cause" (billing contact changed): still no served source; left out.
- Own board (prepared by you): still unreachable; the read gives no `prepared_by_you` flag, and the preparer name is not compared with the signed-in person.
- Invoice review steps for Finance invoice tasks: `review_stations_url` is null for them (backend), so no chain strip there.
- Fidelity tool not run (brief).

## Acceptance criteria
All nine lines above met; evidence is the tests listed and screenshots I looked at (default 1440, not-yours 390).

## Validation
- `npx tsc --noEmit` clean; `npx eslint . --max-warnings 0` clean.
- Related vitest (decide, mock-live-decide, next-config, mock-contract*, line-adapter*, live-work-item*): 438 passed.
- Whole `npx vitest run`: 249 files, 5656 tests passed (machine under heavy load, no flakes seen). No old guard needed narrowing.
- Playwright (system Chrome, temp config in /private/tmp/claude-501/pw-f124/, ports 4840/4841, production build): `e2e/decide.spec.ts` and `e2e/decide-details.spec.ts` at 1440 and 390, 12 passed.
- Servers on 4840 and 4841 stopped; Django not started.
