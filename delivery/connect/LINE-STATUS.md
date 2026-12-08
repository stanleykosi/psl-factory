# Line status — what can be tested end to end

Updated 8 Dec 2026. Final PM meeting: Wed 9 Dec.

**Rule from 8 Dec:** a line only moves to "Ready to test" when the factory has been shown to run it from Start work through every station to a verified result, with a test that proves it. That way you test each line once and move on.

**Key:**
- ✅ **Tested** — you ran it end to end live.
- 🟢 **Ready to test** — the factory has been proven to run it end to end.
- 🔨 **Building** — a builder is working on it now.
- ⏳ **Not checked yet** — nobody has run it end to end.
- ⛔ **Blocked** — waiting on PSL or an earlier line.

| # | Line (as it shows in Start work) | Comes in at | Status | Building now | Notes |
|---|---|---|---|---|---|
| 1 | Log a received bid | Pre-sale: start | ✅ Tested | — | You tested it. |
| 2 | RFP response and project handoff | Pre-sale | ⏳ Not checked yet | — | The bid went straight to Costing; this line hasn't been run on its own. |
| 3 | Costing and commercial submission | Pre-sale → SOW signed | ✅ Tested | — | Work 4 verified 8 Dec. Fixes: #280–#283. |
| 4 | Engagement identity and planning handoff | After SOW signed | 🔨 Building | Engagement builder (round 2) | #285 live: starting works from the Costing win. A dry run on a copy of live found stops: missing setup (who confirms the PM, who registers the project ID), the register form asks for details one at a time, and the final check fails. Being fixed. |
| 5 | Planning and delivery handoff | After Engagement | ⛔ Blocked | — | Needs Engagement first. |
| 6 | Log an issue (was "Issue investigation and owner follow-up") | Delivery | 🔨 Building | References and issues builder | One action records and starts the follow-up; workbook link/upload syncs. |
| 7 | Request a change (was "Controlled change and signed closure") | Delivery | 🔨 Building | Change builder | Add or change a module; updates the project's modules when closed. |
| 8 | Formal minutes and action handoff | Delivery | ⏳ Not checked yet | — | Goes to the client, so it may hit "sending not set up". |
| 9 | Escalation decisions and verified communication | Delivery | ⏳ Not checked yet | — | Goes to the client, so it may hit "sending not set up". |
| 10 | Reviewed weekly client report | Delivery (weekly) | ⏳ Not checked yet | — | Goes to the client, so it may hit "sending not set up". |
| 11 | Internal Tuesday and monthly leadership report | Delivery (weekly/monthly) | ⏳ Not checked yet | — | Internal only, so no client sending. Next candidate. |
| 12 | Emergency preauthorization and retrospective evidence | Delivery | ⏳ Not checked yet | — | |
| 13 | Delivery gates and release evidence | Release | ⏳ Not checked yet | — | |
| 14 | Release observations and hypercare | After release | ⏳ Not checked yet | — | |
| 15 | Go-live acceptance | Go-live | ⏳ Not checked yet | — | |
| 16 | Support and Operations handover | After go-live | ⏳ Not checked yet | — | |
| 17 | Project artifact archive | Closing | ⏳ Not checked yet | — | |
| 18 | Project closure | Closing | ⏳ Not checked yet | — | |
| 19 | Invoice preparation and delivery | Milestone done → Finance | ⏳ Not checked yet | — | PMO starts; Finance prepares and decides. |
| 20 | Supplied incumbent transaction reference | Finance | ⏳ Not checked yet | — | |
| 21 | Income detail and schedule inventory | Finance | ⏳ Not checked yet | — | |
| 22 | Asset schedule and reviewed accounting note | Finance | ⏳ Not checked yet | — | |
| 23 | Reviewed cash forecast and actual follow-up | Finance | ⏳ Not checked yet | — | |
| 24 | Accounting preparation and reviewed reports | Finance | ⏳ Not checked yet | — | |
| 25 | Reviewed BU exception and event aggregates | Finance | ⏳ Not checked yet | — | |
| 26 | Restricted payroll and BU staff-cost receipt | HR / Finance | ⏳ Not checked yet | — | |

## Change log
- 8 Dec (late): #285 merged and live (Engagement starts from the Costing win, no Reference). A dry run on a copy of live stops before verified; sent back for round 2.
- 8 Dec: Table created. Costing and Log a received bid tested. Engagement, Log an issue and Request a change are building; each builder must now prove a full factory run before handing back.
