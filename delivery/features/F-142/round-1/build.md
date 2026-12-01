STATUS: READY
COMMIT: 4a943fcf1c67c2192d5e2f6b001eb37aff0f79fe
BUILDER: builder
LANE: full

## Summary
- Start work refusals: a coded refusal now reads as our own sentence (22 codes) with the server's `next` step inside the problem callout: start_line (switches the drawer to that line with the project chosen), open_work, ask_person (text only), open_project. A code with no `next` shows only the sentence. 403s are untouched.
- Reference hints: schedules, ppe and pmo-finance check the served `pattern` before sending and show "Letters, numbers, dot, dash, colon or underscore. No spaces." under the box. Minutes' reference is optional (not required, not sent when empty); choosing a meeting fills it in and says so.
- Record their decision: change work pages show each no-login step with who may record or the held reason, the history ("Recorded by Tunde for Engineering Lead · 1 Dec, by email"), and "Record <role>'s decision" with a form (verdict, who reported, when, how, proof, note) posting `record_change_decision`. Go-live and handover keep their existing forms and gain the who-may-record / held-reason / history block.

## Changes
- `src/features/start-work/refusals.ts` (new): code to sentence, `next` parsing, ask-person words, link labels.
- `useStart.ts`, `LineForm.tsx`, `StartWorkDrawer.tsx`: new "refused" notice and the callout with its link; the drawer can open a line with a project already chosen. `lines/index.ts`: `Missing.message`.
- `engine/schema.ts, plan.ts, body.ts, engine.tsx, controls.tsx, minutes.ts`: reference rule (pattern, optional), hint, meeting prefill.
- `src/features/staff-records/` (new): read, helpers, `StaffRecordsBlock`, `StaffRecordForm`.
- `change-request/` (model, adapter, ChangeActions), `go-live/`, `delivery-handover/`: read the staff-records route into the readback and draw the block; change also gets the form and command `change.record_decision` (added to the lock list).
- Mocks: `mock/change-live.mjs` (ids 14201 to 14203, GET and POST staff-records), `mock/start-live.mjs` (scenarios refuse_intake, refuse_existing, refuse_person, refuse_stale; bounded reference on ppe, schedules, pmo-finance; minutes reference optional).
- Tests: `tests/staff-records.test.ts` (new); old tests updated for minutes' optional reference, the extra staff-records read on go-live, and the 409 notice kind. `e2e/staff-records-live.spec.ts` (new), `e2e/start-work-lines.spec.ts` (4 missing things, not 5).

## Fixes
- none (round 1)

## Acceptance criteria
1. [x] Refusal codes read in our words: unit test covers every code in `REFUSAL_SENTENCES`; unlisted codes fall back.
2. [x] Each `next` kind: unit tests for parsing and words; link drawn inside the callout (e2e spec written, not run, see Validation).
3. [x] Reference hints and the check before sending: unit tests for the family of refused forms (space, leading or trailing space, slash, dot segment, leading dot or dash, newline, NUL, full-width letters, percent-encoding, hash, 101 characters). There was no old code for the pattern check, so no "fails on old code" run.
4. [x] Minutes prefill: reference from the chosen meeting, optional, not sent when empty (unit tests).
5. [x] Record form: body, required proof and every held reason in unit tests; no button when `can_record` is false (the block says who may).
6. [ ] The Playwright spec at 1440 and 390 was not run (see Validation).

## Validation
- `npx tsc --noEmit` and `npx eslint . --max-warnings 0`: clean.
- Related vitest files (staff-records, next-config, mock-contract, line-adapter, live-work, start-work-*, change-model, go-live, handover): pass after fixes.
- Whole `npx vitest run` once: 5741 passed, 2 failed, both expected changes and fixed afterwards (go-live "nothing else is sent" now allows the staff-records read; leadership 409 now reads "refused"). The two files were re-run and pass (114 tests). The suite was not re-run in full after those two edits.
- Playwright (`e2e/staff-records-live.spec.ts`, `start-work-lines.spec.ts`, `change-request.spec.ts` on 3144/4144): NOT RUN. The permission system refused the command twice, so I stopped rather than work around it. The spec is written and committed but unproven. Nothing of mine is running.
- Fidelity tool and checks.sh: not run, as the lean brief says.

## Held
- Proof upload on the change decision form: the existing work-proof route makes private evidence, which the record route refuses, and no other route turns an upload into decision evidence. The form picks from the proof the change read lists (as the existing change decision does). If no proof is listed it says so and the button stays off.
- Link to the proof in the history: no evidence download address is served. The line reads "proof no. N" as text.
- Note: the spec says optional, the backend refuses an empty note on this record, so the form asks for it (backend wins).
- Go-live and handover: no new form; their existing forms are reused, with the block added above them.
- Minutes prefill reads the meeting's reference from its label "Purpose (REF), v2, date" because the sources list serves no separate reference. Backend question: serve it as its own field.
- Received-bid has its own route and its own refusals are not covered.

## Notes for the coordinator
- Shared code: `useWorkCommand` shows the server's message as `detail` on a 403 ("You can't do this."); ChangeActions, GoLiveActions and HandoverActions draw it. That breaks the "never show the server's reason" rule for every line and wants one fix in shared code.
- Mock id range: 14201 to 14203 are in `change-live.mjs` (the change id regex now also takes 142nn).
