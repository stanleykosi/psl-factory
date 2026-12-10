# Handover: PM lines 11 to 18 (10 Dec 2026)

From 10 Dec these eight lines are yours. Build each line's new station design, then live-test it end to end yourself. Lines 1 to 10 stay with the design engineer's lane.

| Line | Boards | Where it is now |
|---|---|---|
| L11 Leadership report | `L11-leadership-*` | **Built and live** (#314). Not yet live-tested. Differences from the boards are in finding 9. |
| L12 Emergency production fix | `L12-emergency-*` | **Built, PR #316 open** (API 1.102.0), not merged. Review it, merge it and deploy it yourself. |
| L13 Release decision | `L13-release-*` | **Being built** on `feat/stations-release`. A PR will be opened and left unmerged for you. |
| L14 Go-live | `L14-golive-*` | Not started. Old screens are live. |
| L15 Hypercare | `L15-hypercare-*` | Not started. |
| L16 Handover | `L16-handover-*` | Not started. |
| L17 Archive | `L17-archive-*` | Not started. |
| L18 Closure | `L18-closure-*` | Not started. |

## 1. Build to the boards
- **The spec is the boards.**
  - Desktop and phone: `design/canvas/pm-lines/project/L<nn>-<line>-<n>-<station>-{desktop,phone}.dc.html`.
  - Canvas: "PSL Factory · PM line stations", https://claude.ai/artifact/HSxGkxPJVPMKBvpHQSWZR9.
  - Brief and binding rules: `design/canvas/pm-lines/STATIONS-SPEC.md`.
- **Row rules from Costing:**
  - × is last, after Why?. No source chips and no addendum.
  - Click into a field to edit; no Keep/Edit/Remove buttons.
  - The summary is sticky and only as tall as its content.
  - Changed tags float on the field and never shift layout.
  - Tags, toggles and steppers are only as wide as their contents.
  - Leave room above the confirm bar.
- **Download PDF:** every report or client document has "Download PDF" at the top of the right panel on its review station, rendered from its template like Costing's SOW.
- **Reuse the shared station page:** `frontend/src/features/stations/`. It is wired per line in `frontend/src/features/work-item/live/LiveWorkItemView.tsx` and `apps/workflows/line_stations.py`. Good examples:
  - `features/engagement/` (Engagement, Planning)
  - `features/rfp/ReceivedBidStations.tsx`
  - the Leadership report (#314)
  - Issue and Change (#315)
- **Shared files:** several lines edit the same per-line wiring in `LiveWorkItemView.tsx`. A small lookup table there would stop the merge clashes.
- **API version:** each PR takes the next free API minor version. Check main just before pushing.
- **Business rules:**
  - Never invent business rules, approvers, amounts or authority.
  - A control the product can't support shows "PSL to confirm" and goes in the PR's list of differences.
  - Approvals keep their native policy and independence checks.
  - Authorization is unchanged. Past stations are read-only.
  - Plain business language throughout.

## 2. Deploy to live (this laptop)
1. Back up: `pg_dump -Fc -h 127.0.0.1 -p 55433 -U psl psl_fresh -f psl-factory-backups/psl_fresh-<date>-pre-<pr>.dump`.
2. Update `psl-factory-worktrees/fresh` and `psl-factory-worktrees/demo-live` to `origin/main`.
3. `manage.py migrate` with `PGDATABASE=psl_fresh PGUSER=psl PGHOST=127.0.0.1 PGPORT=55433 PSL_ENV=development`.
4. Restart the `fresh-backend` (8040) and `fresh-worker` previews. The app is on 3002.

## 3. Live-test end to end, the way the design engineer does
- Sign in as the PM (Camala Chelsea) and run the line start to finish on a real project (Lendora or Kickvale). Do it as each approver the line needs.
- At each station ask:
  - Does it look like the board, desktop and phone?
  - Can the person do their step in plain words?
  - Does the next person get it?
  - Does the record come out right?
- Write each finding in `delivery/connect/LIVE-TEST-FINDINGS-10DEC.md` under a numbered heading with three parts:
  - **Why:** what is wrong and why it matters.
  - **Where:** the page, work number and station.
  - **What:** the fix.
- Fix them, deploy, and test again.
- Test with at most one other build running. With three builders this laptop reached a load of 294 and pages took 20 to 40 s (finding 12).

## 4. Already known for these lines
- **Finding 9, Leadership.** Held for PSL:
  - project status and top risk;
  - money in;
  - recipient choice;
  - the covering note.

  Open question for the design engineer: should Draft stay editable after drafting?
- **Finding 11, Issue owner step.** It needs a plain person picker and no "proof". Watch for the same pattern in Hypercare and Closure.
- **Held business decisions:** ask the design engineer; don't decide them in code.
