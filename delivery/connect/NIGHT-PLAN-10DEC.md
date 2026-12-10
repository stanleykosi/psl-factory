# Night plan, 10 Dec 2026 (the design engineer is asleep)

The ask: phone boards for every PM line station, then build every line exactly as its boards show, then test every line end to end on live, asking the why, where and what questions as the design engineer does. Keep a list of fixes and fix them. By the end of 10 Dec every line should have its new stations built and tested; the design engineer only does their own live run.

## Order of work
1. **Phone boards** (canvas "PSL Factory · PM line stations", `design/canvas/pm-lines/project/*-phone.dc.html`), in two batches:
   - A: L01 bid, L04 engagement, L05 planning, L06 issue, L07 change, L11 leadership, L12 emergency, L13 release.
   - B: L14 go-live, L15 hypercare, L16 handover, L17 archive, L18 closure, L08 minutes, L09 escalation, L10 weekly.
2. **Build each line** to its desktop and phone boards, reusing Costing's station page (`frontend/src/features/costing/stationPage.tsx`, `StationRows.tsx`, `ReferenceDrawer.tsx`). One line per builder; small lines go in pairs. Order: L01+L04, L05, L06+L07, L11, L12, L13, L14, L15, L16+L17, L18. L08, L09 and L10 come after the escalation PR (#307) and the sending fix merge, because those touch the same screens.
3. **Live test each line** once it's deployed: as Camala (PM) and the approvers, run it start to finish on live, on Lendora or Kickvale. Write every finding with the why, where and what in `LIVE-TEST-FINDINGS-10DEC.md`.
4. **Fix** from that list, one builder per group of findings, then test again.

## Rules for the night
- At most 3 agents at once (7 rebooted the laptop on 30 Nov). The ones waiting in the queue start when one finishes.
- Check disk before each agent and stop below 3 GB. Remove merged worktrees.
- One Django test run at a time (the shared lock in `psl-factory-backups/.django-test-lock`).
- Builders use Sonnet; the one fidelity check per line uses the fidelity tool.
- Merge on green with `--match-head-commit` for UI builds that follow the boards. Anything that changes a business rule, approval authority, money or security is held for the design engineer.
- Before each deploy: back up `psl_fresh`, update the fresh and demo-live checkouts, migrate, then restart the backend and worker.
- Never invent PSL rules, approvers or amounts. Unknown shows "PSL to confirm".

## Already in flight at the start
- Escalation, PR #307: being moved onto main with the design engineer's approved decisions.
- Sending fix (minutes, weekly report, escalation): when a project has no named sender, the project's PM is accepted (approved 10 Dec).

## Change at 09:30 (design engineer)
Lines 11 to 18 go to the backend developer, who builds the new design and then live-tests each line. The note is `HANDOVER-LINES-11-18.md`.
- This lane does not merge #316 (Emergency) or the coming Release PR. They are handed over open.
- This lane builds no new lines in 11 to 18.

This lane now covers lines 1 to 10:
1. Merge the restored Change tests (#317).
2. Live-test L01, L04, L05, L06 and L07 on live, with at most one builder running.
3. Fix groups from the findings, starting with finding 11 (Issue owner step) and finding 8 (editable plan; the approval rule is held).
4. Build Minutes (L08), Escalation (L09) and Weekly report (L10) to their boards, then live-test them.

## Change at 09:50 (design engineer): build lines 1–10 end to end first, then live-test
Build queue, at most 3 builders. Release is for the backend developer and finishes on its own.
1. Running: Issue owner step (finding 11), Weekly report L10 (also fixes finding 3).
2. Next: Minutes L08 and Escalation L09 to their boards.
3. Then: the Change notice, execution and close forms restyled to the boards (finding 10), and Planning's editable plan (finding 8). The PM records plan changes; no approval (design engineer, 10:05).
4. Then live-test lines 1–10 end to end with at most one builder running.

## Change at 10:30 (design engineer): build everything first, test all together
- Builders skip local Django runs and screenshot checks; CI runs the suite. Each build runs only tsc, eslint and its touched vitest files, then opens its PR.
- Merge each PR when CI is green, and deploy them in batches.
- After every line 1–10 is built, live-test all of them together and fix everything in one pass.
