STATUS: READY
COMMIT: 6a848b2a51842c004c4ab3df8d0bdceec2326045
BUILDER: builder
LANE: full

## Summary
- A `pmo-change/v1` work item at `/work/{id}` now draws the change request from live `GET /work/{id}/change`: category, reference and module (from the project's ordinary-changes list, only when a row has the same `change_version_id`), derived status tag, five-step track, four-team impact table, the deciders exactly as served, and Next / finding.
- Writes on `POST /work/{id}/change`: `assess` (one form per team in `assessors[]`), `decide` (only the verdicts each row lists; Return and Reject confirm first), `authorize` (confirm step; optional linked commercial item from `authorization_choices[]`).
- "Log a change" (`capture`) is a drawer on the Registers tab's Changes register, built from the Record an issue drawer.
- Write rules: one request per press, no automatic retry, a lost answer locks every change control with "We couldn’t confirm that this happened. Check the page before trying again.", results said only from the re-read, no client-side rule about who may act, proofs and commercial items chosen from served lists, unknown stays null.
- Not built (F-112B or held): see "Held". Panel key is `change` (backend `STATION_PANELS['pmo-change/v1'] = ('change',)`, so assumption 2 is settled).

## Changes
- `frontend/src/features/change-request/changeModel.ts`: types from the live schema, stage mapper (eight codes, unknown stage lights nothing), status tag, sections, assess/decide/authorize held-checks and body builders, `changeCommands` (only three commands; `fixed: { change_version_id }`, action from the id, so the `action: null` bug is not touched).
- `changeAdapter.ts` (registered on key `change`; the ordinary-changes read is an extra, a failure leaves reference and module out), `ChangeActions.tsx`, `AssessForm.tsx`.
- `logChange.ts`, `useLogChange.ts`, `LogChangeDrawer.tsx`: the capture form and its one write.
- `workspace/lines/index.ts`: one import line. `projects/RegistersTab.tsx`: a "Log a change" button on the Changes register and its drawer (shared file; limited to that). No change to any other shared file or API.
- `mock/change-live.mjs` (new), registered in `mock/server.mjs` (route plus reset).
- Tests: `tests/change-model.test.ts`, `tests/change-live.test.tsx`, `tests/change-log.test.tsx`, `tests/change-fixture.ts`, `e2e/change-request.spec.ts`; `tests/next-config.test.ts` allow-list gets `change-live.mjs` on its own line.
- Mock ids: the spec's 4201 to 4208 are taken, so fixtures are 4901 to 4912 and 4999 (not found). 4901 impact (3 of 4), 4902 deciding (five rows), 4903 rejected, 4904 can authorise (choices 11, 12), 4905 read only, 4906 authorised, 4907 notice step, 4908 no proof, 4909 stale decision (409 once), 4910 unknown stage and no list row, 4911 two deciders, 4912 nothing recorded. Project path serves any project (P-0101 has an empty list; P-49nn has one row for its fixture). Scenarios: status number, w403, w403csrf, w409, w422, w429, w503, w500, wdrop, wdrop0.

## Fixes
None (round 1).

## Acceptance criteria
1. [x] Title/category/track/four rows/Record an assessment only on Security: `change-live.test.tsx` "4901 opens with reads only"; e2e 4901.
2. [x] Stage grouping: `change-model.test.ts` "the stage track" (all eight codes, `complete`, unknown and prototype-name strings light nothing).
3. [x] Steps 2 to 5 have no control: 4907 test; model test greps the feature source for `document_review|operate_delivery|close|restart|execution|change-milestone-link|change-versions` (none).
4. [x] Deciders exactly as served (5, 2, 3 rows; no "all five" text): live test and model test.
5. [x] Only the listed verdicts; 4905 read only, no control, no banner: live test and e2e.
6. [x] Assess body has every contract key, unknown null, effort as typed (trimmed), re-read shows recorded: live test (exact body) and e2e (request body).
7. [x] Blank effort null and "Not recorded", never 0: live and model tests.
8. [x] Decide body has role, verdict, note, listed proof; empty note keeps the button off, no request: live test.
9. [x] Return and Reject confirm; Cancel sends nothing: live test and e2e.
10. [x] Rejected: REJECTED tag, finding, "You can log a new change later.", no authorise control; no quote or recorder (not in the read): 4903 tests, e2e. (Board's "closed as rejected" quote not drawn, per spec Q6a.)
11. [x] Authorise: choice from `authorization_choices[]`, confirm step "This commits the change. It cannot be undone here.", one request; no "Authorised by" field: live test, e2e.
12. [x] No authorise control when `can_authorize` is false or `authorization_id` set; authorised shows "Authorised" and the record number only: live tests 4905/4906.
13. [x] The page never says deployment is authorised: model test greps the sections text.
14. [x] 409 keeps typed text, says "This changed while you were working. Showing the latest version." (the shared hook's words; the spec's "This change was updated by someone else" is not used because the shared sender owns that wording), sends nothing automatically: live tests and 4909 (note kept, no decide button).
15. [x] 422 field messages, 403 csrf ("Press the button again.", session read once, no resend), 429/503 ("Try again shortly."), 403: live tests. 413 and 415 use the shared sender's words (not separately exercised on this page).
16. [x] Lost answer: locked, same words, never resent; dropped after the write ran: shown only because the re-read shows it; double click sends one: live tests.
17. [x] Failed re-read after a 201: controls stay off with "Reading the change again before the next entry.", the frame's "We couldn’t load this part of the page." and Try again; one POST only: live test (shown to fail when the guard is removed).
18. [x] 4999 shows "This record is unavailable.": live test and e2e.
19. [~] The change list: the Registers tab's existing Changes register keeps drawing its rows (not changed); the new ordinary-changes read is used for the drawer and for the reference/module on the work page. Live curl comparison not done (no demo change work item).
20. [x] Log a change: all fields required, proof only from the read's list, 201 then "Logged" only from the re-read, 409 keeps text: `change-log.test.tsx`, e2e.
21. [ ] HELD: `preapprove` and `bind_standard` (see Held).
22. [x] Empty `evidence[]`: "No proof file is recorded for this case yet", button off, nothing sent: 4908 tests (assess and decide), e2e.
23. [~] Live check: read-only only. The demo database has no `pmo-change/v1` work item for the three people (work list for that line is empty); no write was attempted live.
24. [x] Revisions: tokens come from the change read; after a 201 the next write uses the fresh pair: sequence test on 4912 (6/41 then 7/42).
25. [x] Null/absent shows "Not recorded"/"Not given yet", never 0: model test.
26. [x] No agent card, "Recorded by", names, "Authorised by", "milestone scope": tests grep the page text.
27. [~] Layout at 1440 and 390: e2e run at both, no side scroll; forms use the shared `wr-*` blocks (44px targets on phone). The fidelity tool was NOT run (no board reference for a live-page frame, as in F-114); no visual comparison with the 10 boards was done. The design engineer should look at it.
28. [x] Shared frame unchanged: `git diff origin/main -- frontend/src/features/workspace` is only the one import line in `lines/index.ts`.
29. [x] Unit tests for mapper, tag, body builders, null handling, error mapping.

## Held
- `preapprove` and `bind_standard` (Standard procedure path): the contract bodies exist, but the sequence (which comes first, which version `bind_standard` binds, when the catalogue applies) is not stated anywhere I can read, and the demo has no catalogue entries. Not drawn. Needs the backend to say how a Standard change flows.
- Opening a change-list row on its work page (assumption 5): the row has no work id and a project work-list lookup per row is not in the contract. Rows stay as the register draws them.
- `proof_upload` is always `null`: the proof is a recorded one chosen from `evidence[]`; no file is uploaded on this page (D-1 still open for turning an upload into an evidence id).
- Everything F-112B: notice, execution, go-live note, closure, retry, cancel, restart.

## Notes for the coordinator
- Recurring: `makeCommand` deletes an `action` placed in `fixed` when `action: null` (shared bug, not hit here; I used the id-derived action).
- `useWorkCommand`'s 409 words ("This changed while you were working. Showing the latest version.") differ from the spec's "This change was updated by someone else. Reload to see it." I kept the shared words.
- Product decisions for the design engineer: the four yes/no/unknown questions have no default (answering is required, "Not known" is a choice); the linked commercial item is optional and the confirm step says whether one is linked; the status tag is derived (a decider counts as approved only when its status starts with "approve"). The Log a change form and the placement of "Record an assessment" under the table (not inside the Security row) have no board.
- A shared Select, Dialog and Disclosure are used unchanged.

## Validation
- `tsc --noEmit`: clean. `eslint . --max-warnings 0`: clean. `node --check` on `mock/server.mjs` and `mock/change-live.mjs`: ok.
- `vitest run` (whole suite): 4890 passed, 1 failed (`tests/setup-delegation.test.tsx`, timing under load; passes alone, 35 of 35). My files: change-live 37, change-model 21, change-log 9 (67). `next-config`, `demo-mock`, `mock-contract`, `line-adapter`, `live-work-item`: all pass.
- Mutation check: removing the "read again before the next entry" guard makes the failed re-read test fail.
- Playwright `e2e/change-request.spec.ts` on the mock, ports 4860 (app) and 4861 (mock), 1440 and 390: 16 of 16 passed. Both ports free afterwards.
- `bash delivery/checks.sh` was not run locally (it waits for GitHub's frontend-checks on the pushed head).
