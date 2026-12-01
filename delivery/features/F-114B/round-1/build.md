STATUS: READY
COMMIT: 4ace9b23709c7088b95cf799ff9a0ac009091f03
BUILDER: builder
LANE: full

## What works
- On the go-live work item, "Confirm and complete milestone" is drawn only when the replies read says `can_confirm`, an acceptance exists, and nothing is recorded or confirmed. Name: shown unchanged when the read has it, typed (1 to 200 printable, no prefill) when null. Evidence: chosen from `proof_ids` ("Completion evidence #id"), nothing preselected; empty list shows "No completion evidence is available yet." and the button stays off. Note optional, key omitted when blank. One POST `go-live-milestone` with `action:"confirm_and_complete"`, both revisions, `acceptance_id` from the read. No draft_mapping or record_completion.
- After the re-read, a "Milestone completed" block shows the name, "Confirmed by the PMO Lead {time}", the note and "Recorded #id"; the "Milestone" row reads "Recorded". Nothing about hypercare or handover.
- Correct and Withdraw buttons on a reply only where `corrections[]` has an entry whose `previous_id` is that reply (never on withdrawn rows). Forms offer only changes_requested/declined (correct), the read's channels, the entry's roles, a "Reply being replaced" quote, the attestation tick; body builder sends `record_reply` with `receipt_id`/`previous_id` from the entry, `outcome` withdrawn for withdraw.
- Writes use `useWorkCommand` (one request per press, locked on a lost answer, 409/403/csrf words as in F-114); success toast through `useToastWhen`.

## Held
- Correct/withdraw cannot be sent: no read or route supplies a recorded proof id (F-114's open question, Spec Q2). The form is drawn but its button is disabled with "Add a proof first"; no evidence id is invented or reused. Unblocks when a proof source exists (set `EVIDENCE_ID` in `ReplyCorrectionActions.tsx`).
- Live Django check (AC19) not run; mock only.

## Differences from the spec
- Page is the existing work item workspace (adapter `goLiveAdapter.ts`, `GoLiveActions.tsx`), not new files registered on `goLiveRepliesAdapter.ts`; F-114's mock ids 4401 to 4410 were taken, so mine are 8601 to 8609 in `frontend/mock/go-live.mjs` (regex widened, `/go-live-milestone` route and fixtures added; existing 4411 to 4429 unchanged). 8601 can confirm; 8602 name given; 8603 cannot; 8604 no evidence; 8605 409 once; 8606 completed; 8607 correctable reply 301; 8608 withdrawn; 8609 milestone 403.
- Board parts hidden: the board's "Hypercare STARTED", "Archive and handover STARTED" and "Open the document review" are not drawn (as F-114). The board's single "Mark milestone 3 complete" button is replaced by the name, evidence, note form (API needs them).
- Fidelity tool not run (brief). No shared code changed beyond `goLiveModel.ts`, `GoLiveActions.tsx`, the `go-live-model.test.ts` route list.

## Tests run
- `npx tsc --noEmit`, `npx eslint . --max-warnings 0`: clean.
- `tests/go-live-completion.test.tsx` (20 new: bodies, double click, 409 revisions, 403, csrf, lost answer, completed, hidden detail, correction rules), plus go-live-live, go-live-model, next-config: pass.
- Playwright (system Chrome, own config) `e2e/go-live-completion.spec.ts` at 1440 and 390 on 4810/4811: 12 passed.
- Whole `npx vitest run`: 232 files, 5216 tests passed.
- Servers on 4810/4811 were started by Playwright and stopped by it.
