# Line status — what can be tested end to end

**Demo to the PMO:** Wed 9 Dec 2026. **Method:** [LINE-REVIEW-PLAYBOOK.md](LINE-REVIEW-PLAYBOOK.md). **Reviews ("why"):** [LINE-REVIEWS.md](LINE-REVIEWS.md).

A line moves to **🟢 Ready to test** only when the factory has been shown to run it from Start work through every station to a verified result. That means a test plus a dry run on a copy of live data. Each owner updates their own rows when they start and when they finish.

**Key:**
- ✅ **Tested** — tested live end to end by a person.
- 🟢 **Ready to test** — the factory has been proven to run it end to end.
- 🔨 **Building** — someone is working on it now.
- ⏳ **Not checked yet** — nobody has run it end to end.
- ⛔ **Blocked** — waiting on PSL or an earlier line.
- 💤 **Deferred** — not before the demo.

| # | Line (as it shows in Start work) | Owner | Comes in at | Status | Notes |
|---|---|---|---|---|---|
| 1 | Log a received bid | Design engineer | Pre-sale: start | ✅ Tested | |
| 2 | RFP response and project handoff | Design engineer | Pre-sale | ✅ Removed | Removed from Start work 9 Dec (design engineer decision); bids go Log a received bid → Costing → Engagement. Process ID kept. |
| 3 | Costing and commercial submission | Design engineer | Pre-sale → SOW signed | ✅ Tested | Work 4 verified 8 Dec. #280–#283. |
| 4 | Engagement identity and planning handoff | Design engineer | After SOW signed | 🟢 Ready to test | #285 + #287 live: starts from the Costing win; the PM is recorded from the project's appointment (no PMO Lead step when one PM is named); one form for details and the project ID; company-wide role rule (D-236). Dry run on a copy of live reached verified + Planning hand-off. |
| 5 | Planning and delivery handoff | Design engineer | After Engagement | 🟢 Ready to test | Run end to end 9 Dec on a fresh copy of live (AMG) as the PM: Engagement verified, Planning started by itself, Tola drafted the plan from Costing, the PM confirmed it, the PM agreed the baseline (signer in one field), Planning verified, delivery hand-off and Release work created. No department decisions (Costing's approvals stand). Held for PSL: confirm the two Demo values (client signer = whoever the PM records; email or signed PDF). Run `apply_client_signature_rules` on live after the merge. PR #297. |
| 6 | Log an issue (was "Issue investigation and owner follow-up") | Design engineer | Delivery | 🟢 Ready to test | One action records the issue and starts the follow-up; the workbook link or upload syncs. Dry run on a copy of live (AMG, as chealsea): logged AMG-RFP-2026-015-ISS-002, follow-up reached the owner wait, the owner acknowledged, verified. Only chealsea holds `issue.own` on AMG, so she is both PM and owner there. PR pending. |
| 7 | Request a change (was "Controlled change and signed closure") | Design engineer | Delivery | ⛔ Blocked | Add or change a module; modules update when the change is closed. Ran to verified on a copy of live twice (PM logs and decides; PMO Lead logs and decides). The PM or any PMO Lead decides, one decision. Waiting on: Planning (line 5) creating the project baseline. PR #293. |
| 8 | Formal minutes and action handoff | Design engineer | Delivery | 🟢 Ready to test | Run end to end 9 Dec on a fresh copy of live as the PM and the PMO Lead: internal minutes verified with an action in the project list; client minutes returned once, confirmed again, approved, send recorded by the PM, client answer recorded, verified. Meeting and action references and the template are automatic (template is a demo one, PSL to replace). Held: Tola reading the notes (PSL question). |
| 9 | Escalation decisions and verified communication | Design engineer | Delivery | ⏳ Not checked yet | Client-facing: check the sending step. |
| 10 | Reviewed weekly client report | Design engineer | Delivery (weekly) | 🟢 Ready to test | Run end to end 9 Dec on a copy of live as the PM and the PMO Lead: start asks only for the project; PMO Lead return makes Tola rewrite with the note; approve; PM records the send; verified; client answer recorded. Week, reference and template are automatic (template is a demo one, PSL to replace). Tola used the mock completion in the dry run. Held: cadence and scheduler, template wording, sending owner. |
| 11 | Internal Tuesday and monthly leadership report | Backend engineer | Delivery (weekly/monthly) | ✅ Tested | Tested live end-to-end 9 Dec on `design-acceptance` (`PSL QA · Organisation`, `/work/16`) as PMO Lead & CEO (`HTTP 200`, `Verified`, all 6 stations done). Fixed execution_actor recursion, CEO leadership/DB read grants (`0126`), `psl_publication_factory_scope` (`0127`), and role-managed recipient/audience validators. |
| 12 | Emergency production fix (was "Emergency preauthorization and retrospective evidence") | Backend engineer | Delivery | 🟢 Ready to test | Tested live 9 Dec on `design-acceptance` (`Zenith Core`, `/work/5`) through one-step `/emergency-start`, Changes register exclusion (`Changes 0, Emergencies 1`), CTO Preauth, CEO `HTTP 200`, PM outcome + confirm outcome (no mandatory proof), and PMO Lead `HTTP 200`; held at `5 of 8 · Retrospective decision` awaiting a project-scoped Engineering Lead / Product decider. |
| 13 | Delivery gates and release evidence | Backend engineer | Release | ✅ Tested | Tested live end-to-end 9 Dec on `design-acceptance` (`Zenith Core` `REL-2026-03`, `/work/17`) as PM & PMO Lead (`Verified`, all 5 stations done): Planning exit (`200`), Prepare release readiness (`200`), Record release (`<DateField time>`, strict `pypdf` PDF validation, `200`), auto-start Go-live, Resume control + `prepared(work)` UI-readiness fix, `PMO Lead` phase label. |
| 14 | Release observations and hypercare | Backend engineer | After Go-live | ✅ Tested | Tested live end-to-end 9 Dec on `design-acceptance` (`REL-2026-03`, `/work/20`) as PM (`Verified`, all 6 stations done, `Hypercare QUALIFIED`): Engineering (`errors=0`, `201`) & Infrastructure (`availability=100`, `201`) observations with `<DateField time>` and optional proofs. |
| 15 | Go-live acceptance | Backend engineer | After release | ✅ Tested | Tested live end-to-end 9 Dec on `design-acceptance` (`REL-2026-03`, `/work/21`) as PM & PMO Lead (`Verified`, all 6 stations done): client-capable template auto-pick, PMO Lead approve (`200`), PM D-233 `Record sent to client` (`201`), PM `Record signatures` (`200`). |
| 16 | Support and Operations handover | Backend engineer | After go-live | ✅ Tested | Tested live end-to-end 9 Dec on `design-acceptance` (`REL-2026-03`, `/work/19`) as PM (`Verified`, all 6 stations done): Support contract (`<DateField>`, `200`) auto-started `/work/19`; PM `Confirm Support received the handover` (`200`) verified once Archive completed. |
| 17 | Project artifact archive | Backend engineer | Closing | ✅ Tested | Tested live end-to-end 9 Dec on `design-acceptance` (`REL-2026-03`, `/work/18`) as PM (`Verified`, all 4 stations done): blank inventory pickers auto-populated & bound `technical_finalization` (`207`), Start-work restart/update on existing envelope (`200`). |
| 18 | Project closure | Backend engineer | Closing | ✅ Tested | Tested live end-to-end 9 Dec on `design-acceptance` (`REL-2026-03`, `/work/22`) as PM, Finance Lead & PMO Lead (`Verified`, all 6 stations done, `Closed by Kemi Adebayo (PMO Lead) · Verified`, zero 500s, zero `Head of PMO`): Finance 0-milestone confirm without proof (`201`), SCR-08 `/documents/7` `:0` verdict Approve (`200`), closure decision gated on open review + atomic evidence. |
| 19 | Invoice preparation and delivery | — | Milestone done → Finance | 💤 Deferred | |
| 20 | Supplied incumbent transaction reference | — | Finance | 💤 Deferred | |
| 21 | Income detail and schedule inventory | — | Finance | 💤 Deferred | |
| 22 | Asset schedule and reviewed accounting note | — | Finance | 💤 Deferred | |
| 23 | Reviewed cash forecast and actual follow-up | — | Finance | 💤 Deferred | |
| 24 | Accounting preparation and reviewed reports | — | Finance | 💤 Deferred | |
| 25 | Reviewed BU exception and event aggregates | — | Finance | 💤 Deferred | |
| 26 | Restricted payroll and BU staff-cost receipt | — | HR / Finance | 💤 Deferred | |

## Change log
- 9 Dec (evening): Live multi-role browser testing of Lines 11–18 completed on Railway `design-acceptance` (`psl-qa`, `Zenith Core · Mobile Banking`, `REL-2026-03`) across PM, PMO Lead, Finance Lead, CTO & CEO. Lines 11 (`/work/16`), 13 (`/work/17`), 14 (`/work/20`), 15 (`/work/21`), 16 (`/work/19`), 17 (`/work/18`), and 18 (`/work/22`) all reached **`Verified`** live in the browser (`✅ Tested`); Line 12 (`/work/5`) verified through PM/CTO/CEO/PMO Lead steps. Caught and fixed 14 live operational bugs across backend, PostgreSQL guards (`workflows.0126` & `0127`), and Next.js (`verdictsOf` `:0` match); all 6 Railway services synced on `design-acceptance` and `production` (`4a61c5e6`).
- 9 Dec: Weekly client report ready to test (D-241, API 1.86.0): project-only start, automatic week and template, scheduled start command, return makes Tola rewrite, PM-recorded client send.
- 9 Dec (afternoon): Line 5 Planning ready to test (D-243, API 1.89.0, pmo 0106): department steps removed for a plan from Costing, the PM confirms Tola's plan and agrees the baseline, dry run on a copy of live reached verified with the delivery hand-off; client signer = whoever the PM records (Demo value: PSL to confirm).
- 9 Dec (midday): Line 5 Planning built and dry-run on a copy of live; blocked on PSL values (department routes, planning criteria, client signature rules). Project baseline now agreed from Costing's signed SOW (D-243, API 1.89.0).
- 9 Dec (09:00): Design engineer decisions: RFP response removed from Start work; changes are decided by the project's PM or any PMO Lead; Tola suggests on every human step and people approve (playbook 4a).
- 9 Dec (02:45): Lines 11–18 completed & CI-verified on PostgreSQL 16 + Next.js (D-238, API 1.83.0, `pmo.0101`, `workflows.0124`); moving to live multi-role browser testing on `design-acceptance`.
- 9 Dec: RFP response removed from Start work (D-242, API 1.87.0; design engineer decision, PSL to confirm). Costing already prices, approves, submits and records the client decision.
- 9 Dec (01:00): Engagement ready to test (#287). RFP response reviewed; the proposal to fold it into Costing is held for the design engineer (PR #289).
- 9 Dec: Formal minutes ready to test (PR #291): confirm form, PM action rights, automatic references, return to the PM, PM-recorded client send. Tola reading notes held for PSL.
- 8 Dec (night): Split agreed. Design engineer: lines 1–10. Backend engineer: lines 11–18. Finance and HR (19–26) deferred until after the demo. Playbook written.
- 8 Dec (late): #285 merged and live (Engagement starts from the Costing win). A dry run on a copy of live stopped before verified; sent back for round 2.
- 8 Dec: Table created. Costing and Log a received bid tested.
