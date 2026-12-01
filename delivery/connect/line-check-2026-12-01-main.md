# Line check on merged main, 1 December 2026

Code: main at 0bd9c775 (includes #200 queue fix and #202 demo data and access decisions). Data: a copy of the live demo database `psl_demo6` (taken 1 December, restored into `psl_verify2`, since dropped). The live database was not touched. Method as before: each start went through `POST /api/v1/work` as the right demo person (`Client.force_login`), with a body built from `/api/v1/lines`, `/lines/projects` and each project's `intake-sources`. Then the background steps ran 6 rounds (progress, native stations, specialists, documents, reports). The assistant/LLM step was not run, so "Action needed: prepare/investigate" means the next worker is the LLM. The script is `linecheck2.py` in the session scratch folder (phases: start, start2, rounds, report, extras, extras2).

Who gets which lines (`GET /api/v1/lines`): Ada 6 Finance lines, Amaka and Ngozi only payroll, Kemi 17 including received bid, Folake 23, Tunde and Chinedu 25. Chinedu only sees Delta, Epe and Yaba for the change and delivery lines, so those were run as Tunde.

Totals: 20 lines started a new piece of work, 1 returned existing work (commercial), 2 were refused with a coded "existing work" or "ask someone else" answer, 1 was refused for missing structured data, 1 cannot be started yet, and received bid works. 1 line reached a verified output. 9 lines reached a clear human decision or wait. The others stopped on a missing grant, missing or stale evidence, or a missing business rule (listed below).

| # | Line | Person, project | Result | Where it got to | Still blocks (who owns it) |
|---|---|---|---|---|---|
| 1 | pmo-issues | Tunde, Oshodi (ESC-001) | started, work 40 | Waiting for the issue owner's update (human step) | Issue owner |
| 2 | finance-ledger | Ada, ledger source check, November | started, work 41 | Investigate step is next (LLM), but the run flipped to blocked: "no active grant". Ada has no `agent.ledger` grant on this project | Access decision for Ada's agent grants (be-seed / access) |
| 3 | engagement | Tunde, Ajah Water (route C) | started, work 42 | Waiting: record the source-owned PM assignment | PMO authority names the PM (business step) |
| 4 | pmo-minutes | Tunde, Kora | started, work 43 | "Confirm actual meeting record" (human). Agent step blocked: Tunde has no `agent.meetings` grant on Kora | Meeting record confirmation; access decision for the agent grant |
| 5 | pmo-escalation | Tunde, Oshodi | 409 `existing_work` | Refusal carries `next: open_work 23`. Work 23 is the seeded one, ready | None (the coded refusal works) |
| 6 | pmo-weekly-report | Tunde, Kora | started, work 44 | Run held: "Choose records from the selected reporting period and project inventory" | Someone picks the period's records (human step); start body has no field for it |
| 7 | pmo-leadership-report | Kemi, Tuesday report | started, work 45 (was 422 before) | Held: "The exact project coverage could not be checked. Review access, current records and the coverage rule." | Coverage rule / Kemi's project coverage (access decision) |
| 8 | pmo-emergency | Tunde, Ikorodu Gas | started, work 46 | Waiting: Incident Lead approval | Incident Lead has no login; emergency has no staff-record route |
| 9 | pmo-change | Tunde, Lagoon (DEMO-CR-LAGOON) | started, work 55 | "Required current change evidence is missing or stale: change_request". Staff-records lists no steps for it | Fresh change request evidence on Lagoon; then the no-login role decisions |
| 10 | rfp-response | Kemi, Agege / Kora / Lagoon / Badagry / Ikorodu / Lekki / Mushin / Surulere | refused, no work | Kemi on Kora and Lagoon: `other_initiator`, next: ask Tunde Bello. Tunde on Kora/Lagoon: `existing_work`, next: open work 1 and 9. Others: `rfp_intake_missing`, next: start line received-bid for that project | Log the bid first (line 11); then Tunde starts the response |
| 11 | received-bid | Kemi, psl-demo | recorded, receipt 5, new project created | A real Word file (marked as a test) went through the live upload storage. A hand-made one-page PDF was rejected as unreadable, as it should be | None |
| 12 | planning | Tunde, Agege | started, work 47 | Waiting: department scope and estimates observations | The two planning owners (human) |
| 13 | commercial | Tunde, Kora | start returns the existing work 4 | "Required source evidence is stale: requirements" | Fresh requirements evidence on Kora |
| 14 | delivery-release | Tunde, Mushin | started, work 48 | Waiting: "An actual release is already recorded; use native exception controls" | None (by design for this project) |
| 15 | delivery-hypercare | Tunde, Lekki | started, work 56 | "Current required source evidence is missing or stale: requirements". The stability period and metric rule is still not reached | Fresh evidence; business values for stability rule (not invented) |
| 16 | delivery-go-live | Tunde, Lekki | started, work 49 | Missing or stale: requirements, deployment checklist, incident reporting, rollback plan. Staff-records shows a seeded client sign-off but "No Project Manager with delivery access is assigned", so no one can record it | Fresh evidence; assign a delivery PM on Lekki (process owner) |
| 17 | delivery-archive | Tunde, Mushin | started, work 57 | Verified: archive index at `/work/57/archive-files` | None |
| 18 | delivery-handover | Tunde, Mushin | started, work 58 | "Human role is not assigned by current policy". Staff-records: "Review who may record Support replies and the accepted reply channels" | Support-reply recorder roles and channels (process owner decision) |
| 19 | delivery-closure | Tunde, Mushin | started, work 50 | Prepare the PM report is next; run blocked: "Human role is not assigned by current policy" | Closure role assignment (process owner) |
| 20 | pmo-finance | Ada, Lagoon (completion) | started, work 51 | Run blocked: "no active grant". Ada lacks `finance.billing.prepare` on Lagoon | Access decision for Ada on Lagoon |
| 21 | finance-schedules | Ada, income schedule | 422 `schedule_evidence_invalid` | "Send the schedule detail with the request, or choose evidence that holds it" | The demo's income schedule evidence is plain text, not structured detail; the numbers are a business input, so not filled |
| 22 | finance-ppe | Ada, fixed asset schedule, November | started, work 52 | Run blocked: "no active grant". Ada lacks `ppe.prepare` on that project | Access decision for Ada |
| 23 | finance-forecast | Ada, cash forecast, November | started, work 53 | Waiting: exact human forecast approval | The configured forecast approver (human) |
| 24 | finance-bu | Tunde and Chinedu only | not started | The project list has no usable choices: the business unit intake has no payroll, rules or events. Start on the BU totals project returns 404 | BU rules and source (business decision) |
| 25 | finance-payroll | Amaka, PSL HR December | started, work 59 (request 4, its two accepted inputs, no HR snapshot) | "Current exact payroll review required". Background is `held` because Amaka has no `factory.execute` grant on that project. Ngozi and Amaka get 404 from the payroll request and choice endpoints | Payroll reviewer; grant decision for the preparer |
| 26 | finance-accounts | Ada, management accounts, November | started, work 54 | "Execution rules need review": `OPS.factory_accounting_execution` has no activated component version | Accounting execution rule (business configuration) |

## Real code bugs and inconsistencies

1. **Payroll source endpoints 404 for the people the line is offered to.** `apps/core/factory_api/payroll_sources.py:41-44` (`workspace`) uses `visible_cases`, which needs a `case.read` grant. Ngozi and Amaka hold `payroll.read` on PSL HR but no `case.read`, so `/projects/{id}/payroll/requests` and `.../start-choices` return 404 although `/lines/projects` lists the project and the start itself works. Fix is either a `case.read` grant for them (seed) or letting `workspace` accept the payroll read grant.
2. **A missing grant during a run is stored as a raw, sticky "blocked: This record/action has no active grant".** This is the "transient" seen in the last check. It is not transient and reproduces on works 41, 43, 51, 52. Cause: the agent step calls `require(...)` for an action the starter does not hold: `agent.ledger` (`apps/workflows/factory_ledger.py:187`), `agent.meetings` (`apps/agents/meetings.py:23` via `apps/workflows/factory_minutes.py:348`), `finance.billing.prepare`, `ppe.prepare`. The call comes from `apps/workflows/factory.py:728` (`specialists.dispatch`). A fresh start later passes the access check, which is why it looked random. The work then shows "Action needed" with no next step or link to the missing permission. The grants are an access decision (Ada and Kemi hold no `agent.*` grants at all), but the run should say which permission and who can give it.
3. Not confirmed as a bug: `staff_records.change_steps` (`apps/core/factory_api/staff_records.py:48`) returns no steps for change work 55 because the change evidence is stale. Re-check after fresh evidence.

## Refusal `next` links (API 1.29.0)

Seen working: `existing_work` with `open_work` and a work id (escalation, rfp), `other_initiator` with `ask_person` and a name (rfp, Kemi), `rfp_intake_missing` with `start_line received-bid` and the project id. Payroll, schedules and BU refusals (404, 422 `schedule_evidence_invalid`) carry no `next`.

## Staff record for no-login roles

`GET /work/{id}/staff-records` answers 200 for change (55, no steps listed), go-live (49) and handover (58), and 422 for emergency (46, not a staff-recorded line). Go-live: a client sign-off is already recorded by Tunde, and the step is held until a delivery PM is assigned. Handover: held until the Support recorder roles and channels are configured. I did not record any decision, because each needs a real report and proof from the role. Folake gets 404 on all three; Kemi can read change.

## Compared with the previous check (psl_demo7, older code)

- Leadership now starts (was 422). Planning, release, archive and handover start on fresh projects. Received bid now stores a real file.
- Still stopped by business values: hypercare stability rule, accounts execution rule, BU rules, schedule detail, the weekly report's record selection.
- Newly clear: the "no active grant" stop is a missing agent or prepare grant for Ada and, on Kora, for Tunde.
