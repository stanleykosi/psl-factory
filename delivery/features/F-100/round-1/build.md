STATUS: READY
COMMIT: 77da35cea9c929704c39ed8342123e530ed83ea3
BUILDER: builder
LANE: full

## What works
- New page `/finance/payments/{caseId}/invoices/{issueId}/reminder` on live GET/POST `.../reminder` and `.../reminder/actions` (`src/features/finance/reminder/`: ReminderView, useReminder, model, types, css; route under `src/app/finance/payments/[caseId]/invoices/[issueId]/reminder/`).
- Payments rows link to it from `case_id` and `issue_id` (`reminderLink` in payments/model.ts), only when `reminder_url` is non-null; never parsed from the URL. Existing wording kept ("Open the reminder", "Draft ready").
- Facts: reference, owed with currency and basis (bad/missing = "Unknown"), due date, recipient, reminders sent. Editor with suggested text, attachment and "I checked" box, Save draft (revision sent as read). Send, Schedule (only when `can_schedule`, ISO time from the Lagos date-time field), Edit, Not now (reason required, checked before sending), Cancel schedule, Check mailbox, Record delivery (proof chosen from `receipt_proofs`, only when `can_confirm`).
- Hold text shown as given; Send/Schedule/Edit off with the reason. No recipient disables Send. Follow-up lines only from `timing`. Mode and send time in the Delivery block.
- One request per press (shared scoped write lock). Success is told only from the re-read ("Sent. Delivery not confirmed yet." only if the re-read shows the dispatch). A lost or 5xx/503 send locks Send for that revision and re-reads; no resend is ever offered. 403 shows a fixed "You do not have access to this invoice" (server reason not shown) and drops earlier data; 404/5xx show the server message; a malformed uuid or issue id shows not-found with no request.
- Mock `frontend/mock/reminders-live.mjs` (invoices 7501 to 7510, validated against the contract schema), registered in server.mjs and the next-config allow-list.

## Held / differences from the spec
- Rules read (`GET /setup/{case}/payment-reminder-rules`) not called: with `timing: null` the spec's screen states say show nothing, so the extra read adds nothing. No POST to it.
- `reminderAdapter.ts` (F-85 line adapter) not created: this is a page, not a work line, and `useWorkCommand` does not fit (it needs a work item). `src/features/workspace` is unchanged.
- Spec criterion 3 says no "7 days" text on fixture 5, but that fixture's `timing` is 7, so "Follow-up interval: 7 days" is drawn from the API. The banned hard-coded sentence is absent; source has no "days overdue" or hard-coded 7.
- "Prepare another reminder" button (when can_prepare and no open draft) is my addition so a later reminder can be started; remove if unwanted.
- Cancel schedule is offered whenever the dispatch has `scheduled_for` and no receipt, as the spec states.
- 403 e2e uses persona pm (a 403 scenario also blocks the app shell's /me).
- Criterion 18 (run against Django at 8055) NOT done: mock is the evidence.
- Old v7 `payment_reminder` line left in place; payments.spec.ts click-through assertion updated to the new href.

## Tests run (from frontend/)
- `npx tsc --noEmit`, `npx eslint . --max-warnings 0`: clean.
- vitest: tests/reminder-model.test.ts (new), next-config.test.ts, and the mock-contract/line-adapter/live-work-item files that exist: 5 files, 366 passed.
- Playwright (system Chrome, temporary config, deleted; production build on 4850/4851): e2e/payment-reminder.spec.ts (new, 40 tests at 1440 and 390, axe WCAG 2.2 AA, no sideways scroll, request-body checks, double-click one request, 503-after-ran and lost-answer locks) and e2e/payments.spec.ts: 77 passed.
- Fidelity tool and checks.sh not run, per brief. Ports 4850/4851/8055 free, worktree clean and pushed.

## Shared code
None changed other than the payments link and mock registration.

## Follow-up (before PR)
- Action results are now a toast via useToastWhen; only error Callouts remain (tests/no-success-callouts passes).
- tests/rfp-submission.test.tsx board-string guard: reminder files allowed for the server's own "Delivered" receipt state (one-line comment).
- tests/payments.test.tsx link assertion updated to the new reminder href.
- Whole `npx vitest run`: 4955 of 4956 passed; the one failure was the payments link test, fixed and re-run alone with the other three guard files (108 passed). cash-forecast and ledger-source did not fail in the full run. tsc and eslint clean.
