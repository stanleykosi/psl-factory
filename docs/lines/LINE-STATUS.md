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
| 2 | RFP response and project handoff | Design engineer | Pre-sale | ⛔ Your decision | Review: it repeats Costing's price chain, scope and client decision, and its inputs can't be filled by any screen. Proposal (PR #289, held): show it as "This happens on the Costing line" in Start work. PSL: do they want a Tola-written bid response document as its own step? |
| 3 | Costing and commercial submission | Design engineer | Pre-sale → SOW signed | ✅ Tested | Work 4 verified 8 Dec. #280–#283. |
| 4 | Engagement identity and planning handoff | Design engineer | After SOW signed | 🟢 Ready to test | #285 + #287 live: starts from the Costing win; the PM is recorded from the project's appointment (no PMO Lead step when one PM is named); one form for details and the project ID; company-wide role rule (D-236). Dry run on a copy of live reached verified + Planning hand-off. |
| 5 | Planning and delivery handoff | Design engineer | After Engagement | ⏳ Not checked yet | Engagement now hands off; next in the queue. |
| 6 | Log an issue (was "Issue investigation and owner follow-up") | Design engineer | Delivery | 🟢 Ready to test | One action records the issue and starts the follow-up; the workbook link or upload syncs. Dry run on a copy of live (AMG, as chealsea): logged AMG-RFP-2026-015-ISS-002, follow-up reached the owner wait, the owner acknowledged, verified. Only chealsea holds `issue.own` on AMG, so she is both PM and owner there. PR pending. |
| 7 | Request a change (was "Controlled change and signed closure") | Design engineer | Delivery | 🔨 Building | Add or change a module; the project's modules update when the change is closed. |
| 8 | Formal minutes and action handoff | Design engineer | Delivery | 🟢 Ready to test | Run end to end 9 Dec on a fresh copy of live as the PM and the PMO Lead: internal minutes verified with an action in the project list; client minutes returned once, confirmed again, approved, send recorded by the PM, client answer recorded, verified. Meeting and action references and the template are automatic (template is a demo one, PSL to replace). Held: Tola reading the notes (PSL question). |
| 9 | Escalation decisions and verified communication | Design engineer | Delivery | ⏳ Not checked yet | Client-facing: check the sending step. |
| 10 | Reviewed weekly client report | Design engineer | Delivery (weekly) | ⏳ Not checked yet | Client-facing: check the sending step. |
| 11 | Internal Tuesday and monthly leadership report | Backend engineer | Delivery (weekly/monthly) | ⏳ Not checked yet | Internal only. |
| 12 | Emergency preauthorization and retrospective evidence | Backend engineer | Delivery | ⏳ Not checked yet | Check the overlap with Request a change (line 7). |
| 13 | Delivery gates and release evidence | Backend engineer | Release | ⏳ Not checked yet | |
| 14 | Release observations and hypercare | Backend engineer | After release | ⏳ Not checked yet | |
| 15 | Go-live acceptance | Backend engineer | Go-live | ⏳ Not checked yet | |
| 16 | Support and Operations handover | Backend engineer | After go-live | ⏳ Not checked yet | |
| 17 | Project artifact archive | Backend engineer | Closing | ⏳ Not checked yet | |
| 18 | Project closure | Backend engineer | Closing | ⏳ Not checked yet | |
| 19 | Invoice preparation and delivery | — | Milestone done → Finance | 💤 Deferred | |
| 20 | Supplied incumbent transaction reference | — | Finance | 💤 Deferred | |
| 21 | Income detail and schedule inventory | — | Finance | 💤 Deferred | |
| 22 | Asset schedule and reviewed accounting note | — | Finance | 💤 Deferred | |
| 23 | Reviewed cash forecast and actual follow-up | — | Finance | 💤 Deferred | |
| 24 | Accounting preparation and reviewed reports | — | Finance | 💤 Deferred | |
| 25 | Reviewed BU exception and event aggregates | — | Finance | 💤 Deferred | |
| 26 | Restricted payroll and BU staff-cost receipt | — | HR / Finance | 💤 Deferred | |

## Change log
- 9 Dec (01:00): Engagement ready to test (#287). RFP response reviewed; the proposal to fold it into Costing is held for the design engineer (PR #289).
- 9 Dec: Formal minutes ready to test (PR #291): confirm form, PM action rights, automatic references, return to the PM, PM-recorded client send. Tola reading notes held for PSL.
- 8 Dec (night): Split agreed. Design engineer: lines 1–10. Backend engineer: lines 11–18. Finance and HR (19–26) deferred until after the demo. Playbook written.
- 8 Dec (late): #285 merged and live (Engagement starts from the Costing win). A dry run on a copy of live stopped before verified; sent back for round 2.
- 8 Dec: Table created. Costing and Log a received bid tested.
