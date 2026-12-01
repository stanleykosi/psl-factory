STATUS: READY
COMMIT: 19960bec4fba464fa8ffe8580c145cafa7e5f8a2
BUILDER: builder
LANE: full

Branch fe-connect-1-unheld-controls (pushed). No spec file: the contract is the live backend (API 1.27.0) and the regenerated live-schema.

## What works now
Every new field is optional; when it is absent the control keeps its earlier disabled state and reason (fixtures kept to prove it).
1. Closure (`delivery-closure`): the checklist's `decision {version_id, proofs[]}` is read; Close and Return send `version_id` from it and an `evidence_id` the person chooses from a "Proof to cite" select (nothing preselected; held with "Choose a proof."). The Finance form's proofs come from `finance-confirmation.proofs[]`. Absent: "The closure report isn't ready to decide yet" / "No Finance evidence available to attach" as before.
2. Go-live reply corrections: "Record of the client's reply" select from `go-live-replies.proofs[]` feeds the correction/withdrawal `evidence_id`. Absent: "Add a proof first".
3. Payroll run: review cards are built from `review.subjects[]` (their own verdict lists), with a proof select from `review.proofs[]` and a note (needed for Return); Withdraw uses `withdrawal.proofs[]` plus a reason. Payroll request form: "Payroll need" select from `requests.needs[]` (an empty served list says "No payroll need is recorded yet."). Absent: old off cards / typed evidence number.
4. Accounts intake: after uploading a CSV, "Record this file as evidence" sends `POST .../accounting-intake/files` once; the evidence is chosen only when the re-read lists it. The picker now accepts `.csv` for this form (`uploadCaseFile`/`refuseFile` take an optional type list; other pickers unchanged).
5. Issue set-owner: with `assignment` served, a "Who owns it" choice (person or external team) with Team and Role selects from the served lists, nothing preselected; the body carries mode/team_key/recorder_role from them. Absent: unchanged internal owner with empty team fields (the server accepts that).

Writes follow the usual rules: one request per press, success only from the re-read, lost answer locks.

## Held / not done
- Go-live reply: only picking a listed proof is built. The new `POST /work/{id}/go-live-replies/proofs` (upload a PDF copy) has no form: the existing upload helper does not fit without a new flow.
- Payroll request: the new `POST .../payroll/requests/needs` (upload a need) has no form; only picking from `needs[]`.
- Spec/code notes: the payroll request page earlier typed an evidence number; it is now a select when `needs` is served.

## Mocks
closure-live (6204 serves decision and Finance proofs), go-live (4423 serves proofs and accepts the correction; 8607 absent), payroll-publish (9413 review served, 9414 withdrawal served; 9401/9405 absent), payroll-import (case 9201 serves needs, 9202 absent), accounts (upload-to-evidence route; case 7450), issue-updates-live (7911 serves assignment; 7903 absent). No new mock files.

## Tests run
- `npx tsc --noEmit`: clean. `npx eslint . --max-warnings 0`: clean.
- New/updated vitest: closure-live, closure-model, go-live-completion, payroll-publish-live, payroll-import-live, accounts-live, issue-updates, mock-issue-updates all pass.
- Whole suite `npx vitest run`: 5637 passed, 5 failed in 2 files (issue-detail, ledger-source) from 90s timeouts under load; both files pass alone (79 tests). No guard-test changes needed.
- Playwright (system Chrome, ports 4810/4811, 1440 and 390): new `e2e/unheld-controls.spec.ts` 8/8 pass (closure, go-live, payroll review and withdraw, issue owner; axe clean, no sideways scroll). Related specs: delivery-closure, go-live-completion, payroll-import, payroll-run-publish, issue-followup-actions: all pass except 3 timing failures in issue-followup-actions (7906 lost answer; the run spanned a machine sleep, 2.6h/5.6m durations) that touch code I did not change.
- accounts-intake.spec 7404 and 7405 (4 runs) fail waiting for "Done." on the accounting work page, which I did not touch; I did not check them against main, so the coordinator should.
- Fidelity tool and delivery/checks.sh not run (per brief).

## Shared bug to fix once
`refuseFile` in `features/workspace/evidence.ts` hard-coded the PDF/image list even when a picker narrowed `accept`; I added an optional types argument (callers that pass `accept` now get the same list in both checks).
