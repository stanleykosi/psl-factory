STATUS: READY
COMMIT: 695ecc2985f55a48849481647c16825d609f255c
BUILDER: builder
LANE: full

## What works
- Start (SCR-52 setup): "Leadership report" is a registered start line (`pmo-leadership-report/v1`), in `frontend/src/features/start-work/lines/leadershipReport.tsx`. It uses the shell's project picker and then Report, Audience (Tuesday fixed "Internal", monthly two options with none chosen), Period (From/To), six Include boxes (all ticked), Template (one preselected, "No template" when none, a choice when several) and Reference. The intake read gives the two fixed no-access/all-projects sentences. The press sends exactly `{action:"start", case_revision, key, reference, background:false, selection:{template_id,start_at,end_at,kind,audience,scope:{domains}}, sections:null}` to `POST /projects/{case_id}/leadership-report-intake` with the CSRF header. The shell's existing states apply (409, 422 to the control, 429/503, a lost answer keeps the same key, `csrf_failed` refreshes once).
- Work item panel: `frontend/src/features/leadership-report/` (model, adapter, actions) registered under panel key `leadership-report` (one import line in `workspace/lines/index.ts`). It draws the left-out sentence while drafting, then scope / as-of / projects covered / six per-source counts ("Not recorded" when absent, a real 0 reads 0), left-out rows, the sections with coverage tags and "n records cited", recipients with receipts, "Received by every recipient" only when the item is verified and every row has a receipt, and `next_action`.
- Review: one button per verdict the readback offers (Approve and send, Return with a note, Refuse), note required to return or refuse, one request per press, a stale decision shows a lasting notice with the unsent note and no buttons, a lost answer locks. Edit the report (when `can_correct`): all sections, evidence and coverage unchanged, selection with the scope mode/actor/configuration dropped, a required reason, typed text kept on a 409.
- Check what happened for an uncertain delivery is the existing F-87 control; this feature adds none and no resend.

## Held / differences from the spec
- Panel key: the backend lists `leadership-report` (`apps/core/factory_api/work.py:401`). I did not run live Django (optional); `all_projects_available` and `automatic_project_scope` live values are not recorded here.
- Item revision null (mock 7105): the shared `useWorkCommand` never sends when the work item's `revision` is null, so the decide and edit buttons are disabled with "This report can't be decided right now." rather than using the readback tokens alone. Not changed (shared sender).
- Times are drawn in WAT with the shared `formatDateTime`, not the viewer's timezone (app-wide rule in `components/format.ts`). The period is sent as local midnight of From to local midnight after To (same helper as the weekly report).
- The output link on a received report is the page's existing "Open the output" link (spec said "Open the report").
- Recipient status is drawn in the row text ("Amaka Eze · Checking") because the recipients row has no detail line.
- A 403 on the start shows the shell's existing role-refused words with the server's message (shared start shell, used by every line); not changed.
- Not built, as the spec says: request-review, Setup drafts, record pickers, reviewer/audience naming.

## Changes outside the new files (shared)
- `src/api/types.ts`: two leadership types. `start-work/lines/index.ts`: `Prepared` gains `LeadershipPrepared`, one entry in `FORMS`. `mock/start-live.mjs`: leadership added to `PROJECT_LINES`. `mock/server.mjs`: one handler and reset. `tests/next-config.test.ts`: allow-list line.
- Existing tests updated because the leadership line is now startable: `tests/start-work-live.test.tsx`, `tests/start-work-engine.test.ts`, `e2e/start-work.spec.ts` (10 lines, 1 "full form" link), `e2e/start-work-lines.spec.ts`.
- Mock work ids 7101 to 7108 (7106 not yours; the spec's 4201-4206 numbers are not used).

## Tests run (from `frontend/`)
- `npx tsc --noEmit`: clean. `npx eslint . --max-warnings 0`: clean.
- vitest: `tests/leadership-report-live.test.tsx` (36), `next-config`, `start-work-live`, `start-work-engine`, `start-work-engine-ui`, `overview-lines`, `line-adapter`, `live-work-item`, `mock-contract`: all pass.
- Playwright (system Chrome via a temporary config, ports 4810/4811): `e2e/leadership-report-live.spec.ts` at 1440 and 390 (axe wcag2a/aa/21/22aa, no side scroll, 44 px buttons on phone), plus `start-work`, `start-work-lines`, `work-item-weekly-report`: 58 passed. The temporary config was deleted.
- Not run: `delivery/checks.sh`, the fidelity tool (per the brief), live Django.
