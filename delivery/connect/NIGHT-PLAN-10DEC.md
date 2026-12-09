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
