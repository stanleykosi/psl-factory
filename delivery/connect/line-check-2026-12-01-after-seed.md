# Line check after the seed changes, 1 December 2026

Database `psl_demo7`, branch `be-demo-complete`. Every start went through `/api/v1/work` as `Client.force_login`, then the background steps (progress, native stations, specialists, documents, reports) ran 2 to 3 rounds. The assistant/LLM step was not run, so "Action needed: prepare/investigate" means the next worker is the LLM.

Caveat: `psl_demo7` was seeded in two steps (the first seed stopped at the staff roles; the rest was resumed and the new `seed_demo_lines` steps run on top). Seed tests on a clean database are the proof for a fresh seed; they were not finished when this was written.

Who gets which lines (`GET /api/v1/lines`): Folake 23 (every line except BU totals, payroll and received bid), Ngozi and Amaka only payroll (project PSL HR), Ada six Finance lines, Kemi 17 including received bid, Tunde and Chinedu 25 as before. BU totals is still offered to nobody new (Ada, Kemi, Folake, Ngozi get none).

| # | Line | Person, project | Result | Where it got to | Still blocks (lane) |
|---|---|---|---|---|---|
| 1 | pmo-issues | Tunde, Lagoon ISS-0233 | started, work 36 | Ready then "Investigate the current issue" (LLM step). It showed "blocked: no active grant" once mid-run and not on rerun. | Transient, not understood. |
| 2 | finance-ledger | Ada, ledger source check, November | started, work 37 | Action needed: investigate supplied identity (LLM step) | Independent reviewer has no login (be-staff-record) |
| 3 | engagement | Tunde, Ajah Water (route C) | started, work 38 | Stuck "Execution rules need review" in this database, because Ajah's engagement rules were added after the start. The seed now activates them with the project. | Not re-run clean |
| 4 | pmo-minutes | Tunde, Gbagada | started, work 39 | Confirm actual meeting record (human step) | Reference must equal the meeting code (be-start-contract) |
| 5 | pmo-escalation | Tunde raises, Kemi decides, Lagoon | work 54 started by the seed | Kemi is named PMO Lead, holds the assignment, and recorded the client decision through `/role-work/{id}/decision`: 200 | Raw `/work/{id}/escalation decide_client_action` still 403 for Kemi because a lead has no raw `issue.escalation_decide`. Her path is the assignment. Oshodi still has Tunde as every role except PMO Lead/Head of PMO now named Kemi, without an assignment (be-start-contract) |
| 6 | pmo-weekly-report | Tunde Kora, Chinedu Delta | started, works 40, 41 | Action needed: prepare the report (LLM step) | None |
| 7 | pmo-leadership-report | Kemi, Tuesday | 422 | "Choose the exact leadership theme template" | be-start-contract (leadership schema) |
| 8 | pmo-emergency | Tunde, Ikorodu Gas (second incident) | started, work 42 | Waiting: Incident Lead approval | Incident Lead, CTO have no login (be-staff-record) |
| 9 | pmo-change | Chinedu, Delta | started, work 55 | Ready: engineering, QA, infra and security assessments required | Role decisions for no-login roles (be-staff-record) |
| 10 | rfp-response | Kemi, Sabi Market | started, work 52 | Response inputs need follow-up: a source owner must reaffirm | Business step |
| 11 | received-bid | Kemi | Kemi now lists `psl-demo` in `/received-bids/organisations`; nobody else does | Not posted: no upload storage here | `PSL_UPLOAD_*` (design engineer is wiring) |
| 12 | planning | Tunde, Kora | returns existing work 3 | "A required source, rule or permission needs review" | One packet per project, no fresh source (not done) |
| 13 | commercial | Tunde, Kora | offered | not run | Wrong id in choice list (be-start-contract) |
| 14 | delivery-release | Tunde, Lekki | started, work 43 | Waiting: release already recorded | None |
| 15 | delivery-hypercare | Chinedu Yaba, Folake Lekki | started, works 44, 53 | "Stability rules need review": a stability period and metric rule is required | Business values; not invented |
| 16 | delivery-go-live | Tunde, Lekki | started, work 45 | Awaiting document review (human, client sign-off) | Client has no login (be-staff-record) |
| 17 | delivery-archive | Chinedu, Yaba | started, work 46 | Verified: archive index | None |
| 18 | delivery-handover | Chinedu, Yaba | existing work 19 | Waiting for Support receipt | Support has no login (be-staff-record) |
| 19 | delivery-closure | Tunde, Mushin Bank (second project) | started, work 47 | Action needed: prepare the PM report (LLM step) | None |
| 20 | pmo-finance | Ada, Lagoon | started, work 48 | Action needed (review) | Finance reviewer assignment |
| 21 | finance-schedules | Ada, income schedule | not run | The schedule payload could not be rebuilt from the evidence text in this pass | be-start-contract (payload) |
| 22 | finance-ppe | Ada, fixed asset schedule, November | started, work 50 | Action needed: calculate with configured PPE rules | Reference must be code style (be-start-contract) |
| 23 | finance-forecast | Ada, cash forecast, November | started, work 51 | Waiting: exact human forecast approval | Reviewer decision |
| 24 | finance-bu | nobody | stays closed | Offered to nobody new | By decision |
| 25 | finance-payroll | Ngozi, Amaka, PSL HR | start reaches the line (409 idempotency conflict: the seeded run belongs to the preparer account) | They list only this line, on this project only | A second payroll request would be needed for a fresh start |
| 26 | finance-accounts | Ada, management accounts, November | started, work 49 | Ready after reset; one run showed "blocked: no active grant" mid-way | Transient, not understood |

Also: the CEO (Folake) starts lines on any project and finds the work she started (works 53). Finance and PMO leads can now execute their own department's work.
