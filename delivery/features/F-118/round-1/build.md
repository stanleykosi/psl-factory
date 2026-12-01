STATUS: READY
COMMIT: 0af52a341c4256d84d13bee68c6e0c5f57609549
BUILDER: builder
LANE: full

## Summary
- The closure work item (`delivery-closure/v1`, panel key `closure-checklist`, SCR-49) now draws the live checklist: eight checks with their live titles, the state tag, the "Next" line, the returned note from history, the Finance block and, once closed, "Still open after closure".
- Plugs in as F-113B to F-117 do: one adapter (`closureAdapter.ts`) registered with one import line in `workspace/lines/index.ts`; writes go through `useWorkCommand` (one request per press, no retry, lost answer locks, result said from the re-read).
- Replace the report (`POST /work/{id}/closure-report`) is fully built and tested. Confirm milestone notifications and Close/Return are built and tested but HELD live, because no read serves the proofs they need (see Blocked and Held).
- Mock: `frontend/mock/closure-live.mjs`, work ids 6201 to 6209 (the spec's 4301 to 4308 are taken), dossier = id + 800.

## Changes
- `frontend/src/features/delivery-closure/closureModel.ts`: check words (all six statuses; unknown and unavailable never Done; Finance reads Confirmed), state (blocked, ready, awaiting, decision, returned, closed), headline and next line, debt section ("Amount not recorded" for a null amount, never 0; null debt draws nothing; as-of date; limited note), Finance section, the three write descriptors (`closure.decide`, `closure.replace-report`, `closure.finance-confirm`, `action: null`, `idempotency.field` null, null tokens disable with "Reload to continue"), form checks, and the page's words for a changed record, a refusal to decide and a too-large report.
- `closureAdapter.ts`: reads the checklist (panel url gives case and dossier), the work item (tasks, tokens), the decision history, and the Finance read only while the finance check is not current. A 403 or 404 on the Finance read hides the block with no message.
- `ClosureActions.tsx`, `ClosureForms.tsx`, `Press.tsx`: Close/Return, Replace the report, Confirm milestone notifications, "Write the retrospective" link (to the F-119 page `/projects/{case}/retrospective?dossier=`). A changed record (409) leaves a lasting "This changed. Review the latest report." and the person's unsent note, with no decide buttons if the fresh read no longer offers them.
- `frontend/src/features/workspace/lines/index.ts`: one import line. No other shared file changed (`makeCommand`'s `action: null` bug avoided: nothing is put in `fixed` as `action`).
- `frontend/mock/closure-live.mjs`, `frontend/mock/server.mjs` (route, reset), `frontend/tests/next-config.test.ts` (allow-list entry, one line).
- Tests: `tests/closure-model.test.ts` (21), `tests/closure-live.test.tsx` (29), `e2e/delivery-closure.spec.ts` (7 tests x 2 viewports).

## Fixes
None (round 1).

## Acceptance criteria
Scope note: the spec's DeliveryTab "Closure step" (blocked and ready-to-start states with no work item, "Start closure") is not built; this build follows F-113B to F-117 (the live work item page). Those states exist only before a work item does.
1. [~] Not yet state on the work item (6201): "Closure · Not yet", eight rows, held retrospective with its finding as Next, finance Unknown, no Tola, no "read-only" - e2e and `closure-live.test.tsx`. Not on DeliveryTab.
2. [ ] Against Django 8030: not possible; `psl_demo5` has no closure work item (checked through the work list for two users, GET only). Shapes follow contract 1.26 and the backend source.
3. [x] Six statuses mapped, unknown/unavailable never Done, held shows its finding - `closure-model.test.ts`.
4. [ ] "Start closure" on DeliveryTab: not built (see above).
5. [ ] Start work options: not built (see above).
6. [~] Decision buttons drawn from the task's verdicts; Return off until a note is typed - tested. Close and Return are held live (see Held).
7. [~] Exactly one `POST /work/{id}/reviews` with the board's body and no claim; closed from the re-read - tested with the two ids supplied to the readback. Held live.
8. [~] Return sends the typed note, page returns from the re-read - tested (same hold).
9. [x] A viewer with `can_decide:false` (6203) sees no decision buttons and "The Head of PMO decides on closure." (Q4 option a, "Head of PMO"; the spec text says "PMO Lead").
10. [x] Null token disables with "Reload to continue" and stays null in the body; missing ids disable with "The closure report isn't ready to decide yet" - model test and e2e.
11. [x] 409 re-reads, shows "This changed. Review the latest report.", no repeat; double press sends one; real two-reviewer sequence (another person closes first) leaves the lasting notice and the unsent note with no decide buttons.
12. [x] 403 csrf: session refreshed once (counted), "Press the button again.", no second write.
13. [x] 403 says "You can't decide this closure." and never the server's reason; 404 on a read says "This record is unavailable.".
14. [x] Returned state shows who, date and note from the latest decision row; without a row (or a reason) the sentence loses that part, nothing invented. Note: live `history?kind=decision` only serves `reason` for invoice reviews, so on live the reason will usually be absent.
15. [x] Replace the report: `previous_evidence_id` from the report check (null stays null, several ids give null), 16 000 passes, 16 001 refused before sending, 413 says "The report is too long.", 201 re-reads.
16. [~] Finance block appears when the read answers and is absent with no message on 403; the form is held live (see Held).
17. [x] Confirm is off until the box, a proof and a note are set; a finding is the reason and keeps it off.
18. [~] Confirm body `{revision, milestone_ids (all), inventory_complete:true, evidence_id, note}`; row becomes Confirmed from the re-read; 409 says "Finance confirmation changed. Review it again." - tested with a proof supplied to the readback. Held live.
19. [x] No text says debts are confirmed (DOM checks in unit and e2e tests).
20. [x] Closed state shows "Still open after closure", the as-of date, "Amount not recorded" for a null amount, and "List is limited; more may exist.".
21. [x] Null debt draws no heading or placeholder; empty list says "No open invoices recorded as of 20 Nov 2026.".
22. [x] No read-only, "moves to Closed" or Support contract text.
23. [x] 401/429/503/network wording is the shared sender's; typed text is kept on a failed write.
24. [~] Adapter registered under the live panel key `closure-checklist` (the spec said `delivery-closure`; the backend's panel key is `closure-checklist`). Descriptors carry tokens and `idempotency.field === null`.
25. [x] No file under `workspace/` other than `lines/index.ts` (one import line) and nothing under `work-item/` changed.
26. [ ] No fidelity run (see Validation).
27. [x] axe clean at 1440 and 390 on every state; every control has a label; disabled controls say why beside themselves.
28. [x] lint, typecheck and tests pass.

## Held (and why)
- Close the project / Return with a note: `POST /work/{id}/reviews` kind closure needs the closure document `version_id` and the decision `evidence_id`. D-26 says the report, decision proof and document version each keep their own reference, and the checklist's `report` check `references` is the report evidence, not either of these. Sending it as `version_id` or `evidence_id` would be a guess. The buttons are drawn from `tasks[].verdicts` and held with "The closure report isn't ready to decide yet". Backend question LD-2 is already in `backend-questions.md` and needs an answer saying which read serves both ids. When one does, the only change is in `closureAdapter.ts` `read()` (`decision: null`).
- Confirm milestone notifications: the Finance read lists no evidence, and the POST needs a public evidence id. The form is drawn from the read and held with "No Finance evidence available to attach" (spec Q6 option a). It needs the same kind of backend answer (a list of Finance proofs on the read); `financeEvidence: []` in `read()`.
- "Checked against report <ref>" and choosing another report or retrospective: no served list to choose from.
- DeliveryTab "Closure" step, "Start closure" and the blocked/ready states without a work item (criteria 1 states, 4, 5): not built here; they need a DeliveryTab change the brief did not name.
- Replace the report is drawn in the returned state for anyone who can open the item; the work read has no `can_correct` or action for it (`actions` only lists background/reconcile/release_invoice), so the server's 403 ("You can't do this.") is the check. Flag for backend: a flag on the work read would let the form be hidden.
- Correct sources form (Q7): not drawn, as the spec says.

## Validation
- `npx tsc --noEmit`: pass. `npx eslint . --max-warnings 0`: pass.
- `npx vitest run` (whole suite): 4874 tests, 4873 passed. The one failure (`project-sections.test.tsx`, "a failed Show more keeps every row") is outside this feature, timed out under load and passes alone (26 of 26 on rerun). Includes `next-config`, `demo-mock`, `mock-contract`, `line-adapter`, `live-work-item`.
- New: 21 model tests and 29 panel tests (each safety rule: one request, double press, 409 with lasting notice and note kept, two-reviewer sequence, csrf once, 403 without reason, 422/429/503, lost answer locks and does not resend, lost answer for a write that ran is told from the re-read, 16 001 refused, stale/null tokens).
- Playwright on the mock, ports 4870 and 4871, 14 passed (7 states x 1440 and 390), axe clean, no sideways scroll. Both servers stopped by Playwright; nothing left listening.
- Fidelity tool: not run. The closure boards' decision states cannot be reached live (Close/Return held) and the page is the shared work-item frame, so a score would compare the wrong thing; suggest the design engineer review the 6201 to 6208 pages by eye once LD-2 lands.
- Demo database `psl_demo5`: read only, GET only; no closure work item exists, so no live comparison was possible.

## Blocked
Not blocked. Close/Return and Confirm are held as above; the backend owner can unblock them (LD-2, and a Finance proof list on the finance-confirmation read).

Notes for the coordinator: mock ids 6201 to 6209 and dossiers 7001 to 7009 are used (spec ids clashed). Recurring shared-code point: `useWorkCommand`'s 403 notice prints the server's detail ("You can't do this." + reason); closure hides it in its own mapper; other lines may want the same.
