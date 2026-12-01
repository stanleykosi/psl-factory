STATUS: READY
COMMIT: 76b3c3d2321c0186d4df97bd37452f132c4a2521
BUILDER: builder
LANE: full

## What works
- New restricted page `/finance/payroll/corrections/[caseId]` (SCR-37), no menu entry (spec A2). The HR Lead sees the waiting corrections (`pending_corrections`) as "Correction #id", "Requested 10 Nov", "Waiting for you", with an "As of" line (the time this page read the list, since the API gives none).
- Opening one shows entity, period, shared fields, open questions and findings for that snapshot from the disclosure read, a verdict choice (Approve, Return, Reject), a proof select from `proofs.decide_correction`, and "Record decision". Disabled with a visible reason when `actions[]` lacks `decide_correction` or no proof is served, and until a verdict and proof are chosen.
- One request per press. Body built with `makeCommand` (`correctionCommands.ts`). After the 200 the list and disclosure are re-read; "Decision recorded: Approved/Returned/Rejected" (toast) comes from the re-read's `corrections[].decision`. Re-read failure says "Recorded. We couldn't refresh the list." 409 keeps the verdict, says "This changed while you were looking. Check it and decide again." and re-reads. csrf asks for another press and is not the no-access state. 403 never shows the server reason; 422 shows the first field message.
- Named Finance reader: "HR export awaiting your confirmation" for a handoff whose read has `finance_acknowledgement`: snapshot, entity, period, As of, completeness ("Not known" for unknown), "N rows", rows table 25 a page with Next/Previous page, null cells "Not recorded", nothing summed. "Confirm receipt" sends exactly `{snapshot_id, revision}`, re-reads the handoff, and says "Receipt recorded" only when `receipt` is not null.
- No access (403/404 on the list): one sentence "This isn't available to you.", no data. Rows 403/404: same sentence inside the section only. Mobile 390: list rows, decision opens as its own view with "Back to the list", no sideways scroll.

## Held / differences
- Hidden because the API gives none: masked staff reference, "3 corrections" count, story text, Proof line, Note, Filter, decided rows on the list (a decided correction shows its verdict only inside an opened disclosure). Header strip reads "Restricted to HR roles and the named Finance reader" (spec Question 3 option a, recommended).
- A decided correction's date is not drawn: no field links a decision record to a correction, so no date is shown.
- Request a correction (`action: correction`) not built (out of scope).
- Lost answer on decide: spec criterion 7 (same `operation_key` re-sent on the next press, "We couldn't confirm. Check before trying again.") is followed rather than the brief's lock, because the route is idempotent by key. Confirm receipt has no key, so a lost answer there locks the button with "We couldn't confirm that this happened. Check the page before trying again." (brief wording).
- Types come from the live schema (`types.ts` derives them), so `src/api/types.ts` is unchanged. `useWorkCommand` is not used (it is bound to a work item); the page has its own sender (`sendCommand`) using `call()`, `isPanelUrl` and `makeCommand`.
- Spec vs board: board's "Finance never sees these records" line replaced as above. Spec vs code: none found; `hr_handoffs_detail` `corrections[].id` is matched to the request id (A4). Not checked against live Django (8051 not started).
- Shared note for the coordinator: no shared-code bug found. Shared files touched: `mock/server.mjs` (one import line, one reset line, one route block), `tests/next-config.test.ts` (one allow-list line). No old guard test needed narrowing; whole suite found no board-word or callout failures.

## Tests run (in `frontend/`)
- `npx tsc --noEmit`, `npx eslint . --max-warnings 0`: clean.
- `tests/payroll-corrections-model.test.ts` (20: pending mapper, command bodies for approve/return/reject, successor 88, key handling, disabled reasons, error mapping, rows mapper nulls) and `tests/payroll-corrections-live.test.tsx` (18, against the mock: single press with a deferred answer, lost answer same key then success, 409 keeps verdict and new key/revision, re-read failure, csrf, no-action, no-proof, empty, plain member, 404, finance rows/paging/null/unknown, confirm receipt, receipt stays null, lost receipt answer, rows 403): all pass.
- Playwright (system Chrome, own config in /private/tmp/claude-501/pw-f109/, production build on 4810, mock 4811): `e2e/payroll-corrections.spec.ts`, 7 passed at 1440 and 390 (list, banned strings absent, decide with exact body, no rows/ack request as HR Lead, 409, no-access, Finance rows and no leak into URL/title/storage, rows 403, phone list-then-panel, phone Finance no side scroll). Screenshots checked by eye.
- Full `npx vitest run`: 5312 passed, 1 failed (`delivery-release-live.test.tsx` AC16, not mine); it passes alone (34/34). Timing flake on a laptop at load ~38.
- Fidelity tool and `checks.sh` not run (per brief). Servers stopped.
