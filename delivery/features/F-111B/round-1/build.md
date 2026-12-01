STATUS: READY
COMMIT: 820a5d149ef194855979cb40c7cf207a2ea9b5c3
BUILDER: builder
LANE: full

## What works
On `/work/{id}` for an issue, the page now has four write forms, all in `IssueFollowupActions.tsx` (the adapter's `Actions` slot). Each is drawn only when the follow-up read's flags allow it.
- **Post an update** (`respond`): the type, update, next action (prefilled, editable) and a chosen proof. With a team owner it adds who, how, when and a source reference, sent as `team_reply` with one uuid per descriptor.
- **Record the owner's reply** (`team-replies`): drawn only when there is an assignment and no response task.
- **Set an owner** (`assignment`): opened by a button, and the register read happens only then. Owners and proofs come from that read; the mode is internal only.
- **Message the owner**: steps come from the structure of the newest message (`messageSteps.ts`): prepare, edit, review (approve, return, reject), send, check what happened, record by hand (begin, then attest) and cancel. "Acting as" is a choice from the schema's role list.
- Writes go through `useWorkCommand`. A press sends one request. The toast text ("Update recorded…", "Draft saved", "Sent. Waiting for the receipt", "Receipt recorded…") comes from the re-read, never from the 200 or 201.
- "Delivered" shows only when `receipt.delivered` is true.
- A lost answer on send, begin, attest, check or cancel locks the message controls until a re-read changes the case revision, dispatch or receipt, or the page is reloaded.
- No file upload anywhere.
- Nothing under `workspace` or `work-item` changed, and `lines/index.ts` is unchanged (the adapter was already registered).

## Held, and where I followed the code over the spec
- **Mock ids** are 7901 to 7910, not the spec's 5111 to 5119, as the task said. The mock is the new `mock/issue-updates-live.mjs`, not an extension of `issues.mjs`.
- **Contract limits.** The edit body limit is 3000 (the spec said 4000), because the 1.26.0 contract says 3000. The note limit is 2000 as the spec says (the contract allows 4000). The next action is limited to 1000.
- **Newest message first.** The backend serves messages newest first (`order_by('-number')`), so the first item is the current one. Part 1's mock 5102 lists them oldest first, which only affects that fixture.
- **Resolved or Closed issues** get no write control at all, including messages (Question 3, option A). The spec's table only excluded Closed for Set an owner.
- **A rejected draft** offers no step, because the spec's table names none. Held until the backend or the design engineer says what comes next.
- **Update and reply forms read the register on page load** (for their proofs). Set an owner reads it only when opened.
- **A lost "prepare" or "edit"** relies on `useWorkCommand`'s own lock plus the re-read. It has no separate lock.
- **"Check what happened" after a lost send with no change in the re-read.** The lock stays and no check is offered (there is no dispatch to look up). A reload unlocks it.
- **A failed "Check what happened"** stays locked by `useWorkCommand` until the work revision changes, because its lookup list is fixed in shared code (only `work.reconcile` and the escalation check). This is one for the coordinator if it matters.
- **A 503 on a send** is treated as uncertain for the message lock (`useWorkCommand` returns the same outcome for 503 and a lost answer). This is the safer choice.
- **Record it by hand** is two presses, because each write changes the case revision: "Begin recording by hand", then the form. The "begun" memory is component state, so after a reload the person presses Begin again and the server answers.
- **External team assignment, resolve, refresh/restart and raise an escalation** are not offered (spec out of scope).
- **Set an owner (B2).** It sends `team_key:''` and `recorder_role:''`. The contract's role enum has no empty value, so a strict server may refuse it. This is not tried against live Django, and the server's answer would be shown as given.
- **Live check (AC 17)** against Django was not run. The sandbox could not safely start the backend while three other builders ran. The mock bodies are validated against the 1.26.0 request schemas instead.
- **Board conflicts 1 to 5 and Questions 1 to 3.** The message panel has no board, so the design engineer should confirm the placement. I built the spec's recommended answers (A for each).
- **Fidelity tool** not run, as the brief says.

## Shared code
- `frontend/tests/rfp-submission.test.tsx`: "Delivered" allow-list extended by the two issue-followup files (one-line comment).
- `frontend/tests/issue-followup.test.tsx`: the part 1 assertion "describes no command" now uses the Resolved fixture 5104.
- `frontend/mock/server.mjs`: one import, one reset call and one route block.
- `frontend/tests/next-config.test.ts`: one allow-list line.

## Tests run (from `frontend/`)
- `npx tsc --noEmit`: clean.
- `npx eslint . --max-warnings 0`: clean.
- New unit and mock-contract tests: `tests/issue-updates.test.ts` (22) and `tests/mock-issue-updates.test.ts` (15). They cover descriptor bodies, tokens, null-token holds, the visibility table, step derivation for 7904 to 7908, form rules and limits, re-read confirmations, and the mock's reads and request bodies against the live contract schemas.
- Whole suite `npx vitest run`: 218 of 219 files passed on the first run. The one failure was the old "Delivered" guard in `rfp-submission.test.tsx`. I narrowed it and that file passes now (49 of 49); the suite was not re-run in full after that.
- Playwright through system Chrome (temporary config outside the repo, Next 4810, mock 4811), `e2e/issue-followup-actions.spec.ts` at 1440 and 390:
  - Passed: 7901 update (one POST with the contract body, no `team-replies`), 7902 reply, 7903 set an owner, message steps 7904 to 7909, release on 7906 (double click sends one request, then check what happened), errors 403/409/422, and a lost answer on release (both the "nothing ran" and "it did send" cases). All of these ran in both viewports, and axe was clean on 7901.
  - A first lost-answer test was timing-dependent. When the send had run, the re-read legitimately unlocked. I replaced it with two deterministic tests, and the final runs were 8 of 8.
- Servers on 4810 and 4811 are stopped. The worktree is clean and pushed.
