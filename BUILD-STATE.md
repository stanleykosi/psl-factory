# PSL Operations Factory build state


## 2 January 2027 - Management accounts draft

On `fix/accounts-draft-complete` a complete read's blank months count as ₦0 with the label "No postings in QuickBooks this month", an income account keeps one report line all year, an unread supporting count no longer empties figures, the report cards name only what will be filled and keep the next step, a draft stays current when no amount changed, and the review screen and workbook use plain words. API 1.172.0, no migration. Gap rules are `listed-gaps/v3`: unapproved drafts show as out of date once; approved editions are not changed.

## 26 December 2026 - Final five High findings

On `fix/final-5-high-root-causes` from `3d2dce6a7`, forecast intake enforces calendar dates. Legacy ISO dates stay in monthly calculations and reconciliation. Verified receipts follow Month End in Lagos. API 1.168.0 supplies separate case-scoped actual and match choices. The work page handles held and uncertain deliveries and lets business unit recipients acknowledge the published totals. Finance Leads retain authority to approve their own and their team's work. No migration or live settings change.

## 26 December 2026 - Option A post-merge hardening

The follow-up covers five backend and four frontend Medium findings from the pre-push gate. Release access, effective schedule ownership, forecast account scope and opening eligibility now drive the station reads. Group publication distinguishes document preparation from reviewed delivery. The existing workbook guard remains in force.

On `fix/postmerge-22-hardening` (merged via #493), the review changes cover forecast evidence, reconciliation, approval, release, redrafting, record-age safeguards and schedule assignments. Finance pages check read revisions, preserve draft origins and distinguish incomplete amounts from zero. CI requires the whole group forecast module. API 1.167.0 and the database schema are unchanged. See BUILD-TESTS for verification scope. Finance Lead approval authority (own work and Finance team work) is the permanent PSL standard.

## 26 December 2026 - Finance audit remediation

Round 2 changes cover all nine findings. Asset freshness follows the company's consent history. Approval checks compare current receivables and queues to the signed run. Empty accounts, known-zero assets and group disclosure waits have distinct handling. The editor requires a valid remainder and tracks invoice warnings and draft direction independently. The API stays at 1.167.0.

Branch `fix/dec26-once-and-for-all` starts at `51a8e8aef`. API 1.167.0 includes review permissions by verdict, current approval status, linked account balances and remaining amounts, a full quarter of weeks, asset layout restrictions and reading details for individual register choices. No database migration. Forecast edits create new source revisions. Release and roll-forward require a current approval of the exact run. Forecast documents recheck the signed gaps. Historical asset reviews survive disconnection and token expiry. The month ledger distinguishes unknown balances from zero. Asset checks use company-specific reviews, confirmed classifications and the latest complete read.

Finance Lead approval authority (own work and Finance team work) is the permanent PSL standard. No live policies, recipients, grants or connections were changed. See BUILD-TESTS.md for verification limits.

## 24 December 2026 - Cash forecast to approval

On `fix/cash-forecast-to-approval` the Finance Lead can approve a month's cash forecast. Sending the internal version still needs settings PSL has not decided. See HANDOFF.md.

## 24 December 2026 - Accounts not listed at the start of the year

On `fix/opening-not-listed`, the month's balance sheet can be made when the listed openings balance without the unlisted accounts. See BUILD-TESTS.md. Choosing report lines for unplaced accounts remains the Finance Lead's action.

## 24 December 2026 - Finance verification round 4

Unit reports enforce pool account exclusions and posting metrics on manual choices, refreshed ledger rows and uploaded costs. Forecast conflicts remain visible after a source change clears old edits. Finance pool keys reserve `unassigned`. See BUILD-TESTS.md for verification.


## 24 December 2026 - Eight Finance verification fixes

On `fix/codex-final-8-zero-issues`, verified schedules can adopt a confirmed successor, and MonthHub checks current evidence. Unit reports enforce exact pools and exclusions, preserve manual choices outside policy and accept the full policy key length. Sales and payroll detail independently retire fallback rows. Month comparisons include qualifications. Forecast edits follow their source version. See BUILD-TESTS.md for local evidence.

## 24 December 2026 - Finance verification round 3

The 23 findings against `9c6f81cf5` are addressed on `fix/codex-zero-issues-round3`. Forecasts use the opening cutoff for monthly drafts. Schedule recovery, register replay, report approvals and unit allocations now check their source records more precisely. API 1.161.0 includes both regenerated contracts. The locked frontend checks remain open. See BUILD-TESTS.md for the offline coverage.

## 24 December 2026 - Finance audit remediation

The Finance fixes are on `fix/codex-finance-audit-zero-issues` from `a306c5e54`. The API is 1.160.0. No migration, change to H-01, role expansion or process inventory change was made. See BUILD-TESTS.md for the PostgreSQL and offline frontend checks. Locked frontend verification remains a CI task.

## 23 December 2026 - Regression hotfix

The QuickBooks, settlement, forecast recovery, payroll, assistant, pre-sale and payment display fixes are on `fix/codex-final-regressions`. The API contract is unchanged. Locked frontend verification is outstanding.

## 23 December 2026 - Final verification polish

The 22 rescan items are implemented on `fix/final-rescan-polish`. Coverage declarations, delivery recovery, worker expiry, assistant actions and Finance review now have focused regressions. The only wire-format addition is the required nullable business unit on paginated account rows. H-01 and the 122-process inventory are unchanged.

## 22 December 2026 - PSL business decisions closed (H-01, M3, M4)

Management signed off on `H-01` (Finance Lead self-review stays ON until a second Finance person joins; `self_review: true` remains recorded). Branch `fix/m3-m4-synthetic-separation` implements `M3` (`core.0010_client_workspace_link_synthetic`, `client_workspace_links.py`, `client_directory.py`, `clients.py`) and `M4` (`identity.0026_pmo_head_synthetic_scope`, `teams.py`) so real (`operational`) and sample/test (`synthetic`) client groups and PMO heads stay strictly separated in both application code and PostgreSQL triggers. Only upstream vendor waits (`pillow CVE-2026-137940`, dev-only moderate `minimatch`) and optional future engineering polish (`M7`, `M-03`) remain deferred.

## 22 December 2026 - Enterprise audit closeout

All enterprise codebase audit phases are merged on `main`: PMO/Workflows/BaaS (`#444`), Phase 0 (`#446`, `#447`, `#448`), Phase 1 (`#450`, `#451`), Phase 2 Enterprise Ops (`#453`) and Track 3 Medium/Low remediation (`#454`, `#455`, `#456`, `#457`). The final closeout branch `fix/audit-final-closeout` completes the remaining `M1` API scoping updates in `apps/core/factory_api/commercial.py` and `apps/core/factory_api/client_uat.py`, bumps `cross-spawn` to `7.1.2` in `frontend/package-lock.json`, and removes `continue-on-error: true` from `npm-audit` (`--audit-level=high`) in `.github/workflows/security-checks.yml`. Explicitly deferred non-code or upstream items: `H-01` (Finance Lead direct confirmation / Option B, PSL to confirm), `M3`/`M4` (sample-vs-operational uniqueness boundaries), `M7` (optional `PolicyState` DB lifecycle constraint migration), `M-03` (cross-platform `--require-hashes` lockfile; exact `==` pins enforced by `scripts/check_dependency_pins.py`), `pillow==13.0.0` `CVE-2026-137940` (no upstream fix available yet), and the dev-only moderate `minimatch` advisory under `@typescript-eslint/*`. All 122 process IDs across 13 families remain intact, with BaaS deferred.

## 22 December 2026 - Enterprise audit Phase 2

Enterprise Ops remediation is implemented on `fix/audit-p2-ops`. Mandatory backend CI now selects 193 suites or individual checks. API and worker startup, migrations, worker monitoring, trial provisioning and request logging are hardened. Local checks are recorded in BUILD-TESTS.md. Linux, PostgreSQL and deployed runtime verification remain open. Finance Lead self-review and all 122 process IDs across 13 families are unchanged.

## 21 December 2026 · PMO and Workflows audit H01-H10

H01-H10 cover Finance handoff ownership, planning inbox recovery and replacement authority, commercial lock order, background pauses and cancellation, corrected file archives, receipt reconciliation, recovery availability and merged Support intake. The 122 process IDs and 13 families are unchanged. BaaS remains deferred.

## 19 December 2026 · The Finance Lead reviews and approves every Finance step, her own work included (API 1.148.0)

Design engineer decision (19 Dec 2026, PSL to confirm): PSL has one Finance person, the Finance Lead. She reviews and approves the Finance steps she prepared, confirmed or verified herself: ledger checks (review, resolution and conflict reviews, unit totals), schedules, fixed assets, management accounts and other D05 Finance reviews, cash forecast and its actuals, the business-unit report, payments (check, apply, correct) and the Finance side of payroll costs. Invoices already worked this way (14 Dec) and are unchanged.

Through her role: `FINANCE_LEAD_REVIEWS` in `LEAD_ACTIONS['finance-lead']` and guard migration `workflows.0144` (schedules and PPE grant lists, plus the ledger, ledger resolution, BU, forecast and first-payment-check guards). Shared helper `finance_lead_self_review` in `apps/identity/factory_access.py`; each self-review records `self_review: true` on the decision. Independence settings stay on and still hold everyone else; named reviewer settings (F01 `user_ids`, line assignments, resolution reviewer) still choose who may review. Finance team members gain nothing.

Screens: ledger Review the check, ledger side panel ("You, or another Finance person"), unit totals review and the monthly hub show review on for the Finance Lead with a plain note on her own work; everyone else keeps the old text.

## 18 December 2026 · Account maps: business units on income and costs only (API 1.147.0)

Setup › Finance rules › Management accounts saves a whole chart in one version: balance-sheet accounts are company-wide; each income and cost account takes a unit, a shared pool or Company level. Chidi suggests from PSL's Notes and account names (BaaS, IT Services, SaaS by name; app build and implementation left to Finance; shared pools for unnamed costs; Company level for other income and tax) and "Accept Chidi’s suggestions" fills only those rows. Business units default to BaaS, IT Services, SaaS and Core Banking. Month books, the mapping run, the business-unit allocation and the formulas keep balance-sheet and company-level accounts out of every unit; pooled costs wait for PSL's split (unknown, never 0). Ledger sources start the freshness choice on our 31-day suggestion; the maps month starts on the latest month read.

Open: the shared pools' split weights (D07.allocation_pool_rules) and the BU catalogue (D10.report_category_effective_dates) are PSL to confirm.

## 18 December 2026 · Finance rules for the QuickBooks records (API 1.146.0)

Setup › Finance rules (organisation workspace only) shows and sets the three rules `apps/finance/month_books.py` needs, in the hub's words: Ledger sources (F01.verification_rules: provider and company filled in from the live QuickBooks connection, the company never shown; all postings in the company are checked through the fixed `quickbooks-company-all` reference, as only Finance posts; the Finance treatment is chosen or described once and kept, never prefilled; a new treatment is a `finance_treatment` evidence record), Management accounts (D06 convention for one month, `D06.source_schema_ref` set to the controlled-CSV constant, account maps drafted by Chidi from the stored chart of accounts with a Why? per row, unclear accounts unmapped; "Use these maps for {month}" carries the confirmed maps and income rule forward as new versions) and Income schedules (F12.detail_rules: NGN, major units as QuickBooks gives them, report line chosen by Finance from the maps' lines). `apps/finance/books_rules.py` saves through the policy app's register/validate/activate path with a `policy_decision` record; the Finance Lead saves through the organisation's set-up account (as costing rules do), an administrator as themself, everyone else reads. API `GET/POST /setup/{case}/finance-rules`, `GET .../finance-rules/maps-draft`. Hub: each rule PSL confirms links to its Setup section, no structured-file upload for Ledger checks and Schedules except for administrators, no doubled "the", stations name the person or "A Finance reviewer (not you)", no BU/PPE on screen.

Open: the Finance treatment (PSL's booking guide) and the report-control tolerance (convention v2) stay PSL to confirm. The maps hold up to 500 accounts per version, so all 141 fit.

## 18 December 2026 · Finance lines start from the QuickBooks read and register files (API 1.145.0)

Ledger checks and Schedules start from Chidi's records of the stored QuickBooks month read (`ReportLedgerReading`, organisation home), not hand-made JSON. `apps/finance/month_books.py` keeps a private copy of the read (`qbo_month_read`), makes the month's `ledger_source` (validated by the ledger line's own schema and adapter), drafts the account mapping through `analysis.capture_source`/`map_source`, and makes `income_detail` from the month's sales lines. Records are labelled "Read from QuickBooks by Chidi, {time}"; a newer read is a new version and only the newest is offered. Fields the read does not carry (entity, realm, incumbent user, treatment evidence, units and report line) come only from active Finance rules (F01, D06, F12); when one is missing the hub says which rule to set and links to Setup. The mapping waits for a Finance reviewer named in the Finance rules (the mapping service's own review). The fixed asset register may be an Excel, CSV or PDF file: Chidi reads it into a draft register, lists rows it could not read, and the Register station and its second-person review run as before. The page opens on the organisation workspace, workspace names are distinct, a waiting report names what it waits for, and the Overview custom range opens on the previous and current month with future days unavailable.

Open: Finance staff hold no `finance.review` through their role, so on production the mapping confirm stays disabled until PSL decides who reviews mappings (or a review route for staff is added).

## 18 December 2026 · Concurrent checks

All three simultaneous migration pushes passed within 7m13s. Four passed in 5m58s–8m33s, averaging 7m28.5s. The 80% reduction against 38m19s holds for three and for the four-way mean. Two of four exceeded 7m39s. GitHub checks use Arm backend runners and x64 frontend builds. No policy changes.

## 17 December 2026 · Finance chat latency

Dated month-close readiness uses the existing four-report pack. Current invoice opportunities stay in billing. QuickBooks prefetch is bounded and runs after commit.

## 17 December 2026 · GitHub check time

Full checks choose a matrix after scope discovery. One change gets 16 backend jobs and three frontend jobs. Two overlapping changes get nine backend jobs and one frontend job each. The first backend group checks a clean install against the upgraded parent in separate databases on appended migrations. A missing baseline triggers clean installs. Policy validation and history reads also use the faster paths in the running application.

## 17 December 2026 · Automated main updates

Railway tracks GitHub main directly with Wait for CI on the six app services. The Windows task updates the local checkout at sign-in and every five minutes.

## 17 December 2026 · Chat response time

A single requested draft now loads only the selected card. Comparison requests retain access to the conversation.

An ordinal draft reference in the current chat resolves to one verified preview before a model call. A default current-month reading cannot replace it.

The model can compare cash with other measures without treating the request as a prior-month comparison.

Questions about earlier drafts in the conversation can use the model’s recall tool instead of reopening the report selector.

Approved report searches include earlier signed editions. A follow-up on a tracked invoice can read the selected project’s billing and allocations together.

The model can request all month-close checks in one read. A private preview stays distinct from a saved version across topic changes.

Chidi can reuse the most recent verified report checklist for follow-up analysis. Active answer polling accounts for network time.

## 17 December 2026 · Finance continuity

Chidi now receives the QuickBooks period on each reported figure. Forecast opening balances still need spendable cash evidence.

Historical payroll recovery uses an already reserved provider operation. New work uses the internal coordinator.

The counts-only payroll assertions now also cover loss of private permission and a publication tied to another request.

Railway traced all 45 references across multiple current-policy journeys. See [the six outcomes and their test evidence](docs/runbooks/finance-handoffs-2026-12-17.md). Production verification ends at incomplete workbooks, a cancelled proposal and an existing settlement.

A fresh report takes precedence over an older clarification when interpreting a short follow-up. Recent supporting figures can remain available over a short digression, subject to current access.

Chidi can carry the verified amounts shown on a report into conversation. Source and connection changes invalidate dependent answers.

## 17 December 2026 · Railway release parity

Local cleanup and published Finance changes reconciled through 54baeff16. The release check now detects differences across main and the two Railway workspaces.

## 16 December 2026 · Finance handoffs

Month-end chat shows reconciliation differences, changed editions and the link from planned collections to the previous approved receivables. Management accounts work uses the shared station API for preparation and publication.

## 17 December 2026 · Local cleanup and PMO reconciliation

Railway `design-acceptance` is the design and demo workspace. Local main no longer creates a parallel sample company. Existing accounts, projects, permissions, migrations and screens are unchanged by this removal.

Local main includes the published staff chat, QuickBooks Setup, revenue overview, payroll, business-unit, ledger and Management accounts changes through `c1a2964e0` (including #397 and #395). The cleanup removed 47 unused Python modules, seven unused frontend modules and one duplicate build log. The forecast return reader now has a caller in work history. All 122 process entries remain, with 108 release processes and 14 deferred BaaS entries.

The signed agreement and ordinary and emergency change screens show comparisons against authorised records. A comparison cannot approve a bid, sign a document, change a baseline or clear a release. Older checks without proof of the exact file and approval remain available for audit and require review of the originals. Bid pricing recognises the historical Head of PMO decision under its original authority.

The combined API at `e96d02332` is version `1.140.0` with 535 operations on 389 paths. It retains all 534 operations from the previous combined version and adds the Finance schedule reply. The app, standalone Next.js handoff, generated types and screen map agree. If a refresh fails after an upload, the client preserves the receipt or flags the uncertain result. A successful read is required before another attempt. See [Railway checks](BUILD-TESTS.md).

## 16 December 2026 · Finance journeys

Invoice lookup includes eligible signed billing stages alongside applied cash. Calculator cards shorten recurring fractions without changing numeric evidence.

Chidi can trace active allocations to the receipt and verification behind an invoice. A forecast reviewer can mention payments in their note without starting a different task.

Four reports and two billing choices are visible in production. See docs/runbooks/finance-chat-coverage.md for ownership, conditional branches and required evidence. Native report preparations and source workflows have independent receipts.

## 16 December 2026 · Finance chat execution

Chidi can open the same fixed asset, schedule and forecast checks as the work page. Recording an inspection requires the current work revision and explicit confirmation.

The 45 Finance start commands enter native tools. Accessible work is listed for payroll, forecast, business units and contract coverage. Empty results are recorded as source holds.

Private Finance forms now cover adjustments, HR requests, restatements, forecast capture and reconciliation, reviewed delivery and contract terms. Payroll and business unit stations show permitted steps after intake.

## 16 December 2026 · Finance conversations and month-end preparation

Chidi can select tools through OpenRouter, combine dated accounting controls with department facts, inspect report readiness and use exact arithmetic. Staff can inspect four month-end preparations together and a configured reviewer can handle a short payment. Each decision remains subject to the native policy.

## 16 December 2026 · Move retired page tests to current services

The audit covers 641 test methods in 226 modules. Staff actions now exercise the session API, with direct service checks for operations that have no public route. All 640 retained tests passed on Railway. One test covered only a retired return URL. The independent recovery URL configuration and protected downloads remain in service.

## 15 December 2026 · Verify staff and recovery boundaries

Both Railway environments use the same application code. The former staff Django archive, preview switch and static client are gone. Staff sign-in and navigation run in Next.js. The [test ledger](BUILD-TESTS.md) records the separate recovery checks, workbook verification and live chat rehearsal.

## 15 December 2026 · Explain the age of a QuickBooks answer

When a reading expires during a conversation, Chidi checks that input again. The chat and Excel download now show how many readings were reused and the earliest reading time. A missing result still has its own warning. Refresh requests a new observation for every input in the selected view.

## 15 December 2026 · Private drafts after matching the books

Chidi can finish a follow-up comparison or an incomplete report directly from the encrypted QuickBooks cache. The same workspace, dates, report, source selection and current Finance authority must still apply. An explicit refresh or a missing entry goes to the worker. The time in a cached reading belongs to its source. Each staff server process also loads the API routes before taking its first request.

## 15 December 2026 · Ask about client payments and invoice preparation

Chidi’s daily check includes signed stages available to prepare and the known outstanding balance on issued invoices. A user can ask which milestones are ready, choose a stage and inspect the exact proposal before confirming. The client payment view separates verified money received, amounts applied to invoices, reported payments awaiting checks and remaining debt. Overdue subtotals cover only the displayed verified rows, separated by currency and amount basis. The status card can open the registered invoice and download the current PDF.

## 15 December 2026 · Personal and team assignments in chat

Use Show my assignments or Show team assignments in either department. Active work is filtered by the person’s current role and workspaces before paging. Tola and Chidi can go forward and back through those lists. Open a numbered item to see the full review, record a note and confirm. A change of assignee invalidates the earlier view. The signed-in dashboard retains completed work.

## 15 December 2026 · Working from the assigned queue

Chidi and Tola can open an assignment in the current workspace. The assignee can propose an action, give a note, cancel or explicitly confirm the exact action. A decision shows the evidence and current role. Weekly approvals carry the current source check. Tola also starts an issue or change from quoted email, lists up to five recent active escalations and keeps client decisions and message review separate. These paths use the same services that staff use on the work pages.

## 15 December 2026 · Current priorities and private conversation history

After Finance #377, both staff deployments and their APIs matched the combined release. A Finance conversation now has a live regression check for two pages of earlier messages, personal organisation and sign-out from a second tab. PMO priority reads still check each native decision and exception. Within one read, repeated checks can reuse the active actor and plain case grants. Scope changes, commands and later observations get fresh checks.

## 15 December 2026 · Authorised staff links and exact payment displays

Assignment alerts and work guidance now open the active action list, exact document version, bid, payroll, accounts or Money destination. The signed-in scope still controls each record. A missing reference on an older project is nullable in the API and staff client. Invoice balances use Finance’s exact amount formatting, including a positive amount below one hundredth.

## 15 December 2026 · Bring invoice numbers and month-end checks into chat

Chidi accepts both an earlier work reference and the registered invoice number. Work choices, balances and reminder previews use the issued number when available. Finance visibility and PMO milestone access remain separate. The company template check now overlaps year-to-date journal reads with independent statements and batches monthly activity counts. Ordinary list reads retain their original page sizes.

## 15 December 2026 · Session boundaries and dated report answers

The assistant rechecks the private list and active conversation after a tab resumes. A different sign-in resets the entire workspace. Reviewing a stale question only copies it into an empty composer. An uncertain send checks once and preserves its original request and file identities. Chidi excludes later month-end records from interim explanations and workbooks. Tola and Chidi use the lighter release queue view when counting project decisions.

## 15 December 2026 · Finance evidence and corrections

### Invoice and payment comparison

The receivables draft and workbook distinguish a matching closing balance from matching transactions. A Finance Lead selects the control accounts. The reader checks opening, running and closing balances in the connected books. The report flags repeated and absent entries. Chidi identifies rows needing reference checks and can point to the bank or income side of a related journal for investigation. Partial account detail is identified explicitly. A saved report and its submission prompt distinguish successful balance checks from unresolved bill references. The six Finance choices and the existing approval route are unchanged.

### Issued invoices in project work

The Finance register, project stages, payment capture, recovery and reminders use the printed number when present. Search still accepts the original reference. Signed stages align with invoice links, and a service bill remains visible without a signed schedule. Finance can distinguish a registered charge from a confirmed send and a payment. The project summary withholds invoice details in a milestone-only view. Monetary display preserves exact nonzero fractions and distinguishes zero from unavailable evidence.

A correction starts from the latest signed report. The worker checks the updated source versions and passes the result back to Finance for a new decision. An identical upload leaves the approved edition intact.

### Reusing sales and invoice records

In the two company reports, a Finance Lead can review a year-to-date sales sheet generated from the connected company's postings. Signed splits reconcile to each journal and to each monthly income account. Accepted rows feed the same report calculations and approved daily sales view as file intake. The sales worksheet joins the cost, position, customer debt and bank schedules as an alternative to preparing a separate source file. See [the operating guide](docs/lines/FINANCE-GENERATION.md).

The company invoice register can now supply verified project invoices, allocations and corrections to receivables. A five-month cash forecast uses approved outstanding amounts. The payment record, external delivery and recognition of income are distinct decisions. External sources, historic allocations and confirmation of period adjustments are still needed for live reports.

## 15 December 2026 · Private template comparison

Chidi can compare the live company ledger with the registered Finance template for management accounts and business-unit reports. The comparison distinguishes opening and closing account matches, typed monthly statements, mapped postings and missing classifications. Ask for unmatched accounts, monthly sales or open checks using the same reading. The private workbook gives an audit trail for the conversation while leaving Finance inputs and editions unchanged.

## 15 December 2026 · Signed records and reviewed journal sales

Finance Leads can review posted sales, download the private review sheet and submit a checked breakdown for a closed month from Chidi. Ledger schedules, source replacements, completed workbook imports and invoice links identify the signed edition they affect. A signed recheck reads the books. A corrected draft uses the Finance coordinator and needs new approval. PMO readiness can show the first planning hold and open the existing work.

## 15 December 2026 · Personal work, project records and collections

Ask Tola or Chidi for visible projects. Ask Tola for unresolved issues or release readiness. Natural report and project questions go to the available intakes, with the audience and entry point left to the user where necessary. Ask Chidi for unpaid invoices to read the Finance payments register. Ask for overdue customers or suppliers to check the named QuickBooks ageing bands. The latest transaction dates, cash and profit questions read actuals.

## 15 December 2026 · From receivables to issued invoices

A Finance Lead can move from the monthly receivables check to the authorised invoice register in Chidi. A row or a full invoice number opens a preview. Linking the chosen rows and confirming all payments and corrections require separate, dated statements. Return to receivables to recheck the inputs. QuickBooks can compare the number of transactions in two periods and export both counts.

## 15 December 2026 · What makes up a balance

Ask who owes the company or who the company owes, then ask “Show entries and offsets”. Chidi checks the open balance column for each entry against the ageing summary. It distinguishes negative entries and zero net totals. Ask for the previous month after a single monthly reading, or specify a calendar quarter. The separate Finance report templates remain monthly.

## 15 December 2026 · Priorities, corrections and safe continuation

Finance and PMO use the signed-in person’s queue. Delivery lists check both planning prerequisites and the first held condition. The work item and its decisions still use the full evidence. Tola keeps the manager’s confirmed time when minutes are returned for edits. A paused publication with outstanding delivery evidence must reconcile its original operation before continuing. The staff API and agent investigation both check access to the source of a policy.

## 15 December 2026 · Finance briefings and changed delivery evidence

Ask Chidi what to tell the CEO after checking a single month. The briefing labels working figures and QuickBooks separately, describes open inputs and keeps an interim reading separate from a monthly report. Tola can ask the authorised manager for the reason to reassess a verified delivery when its evidence has changed. A second check under lock is required for that exact confirmation.

## 15 December 2026 · Personal history and live work

API 1.126.0 lets staff page through recent, pinned and archived conversations and load the earlier messages of long exchanges. Only the owner can organise a thread. Read access is checked again with each page. The work overview avoids preparing unused delivery detail panels. PMO still sees outstanding client decisions after a statement of work is verified. Finance includes the latest Lagos reporting dates and issue-before-send checks.

## 14 December 2026 · One request for the first question

API 1.125.0 supports an optional agent on the first message. Existing conversations and project-scoped openings retain their original contract. The source guide uses the active report and checked ledger evidence, with a new check if the source changes.

## 14 December 2026 · Staff interface and assisted operations

API 1.124.0 serves Next.js, the signed follow-up inbox, health checks and seven protected downloads. Staff accounts use the JSON session flow in every environment. Chidi checks work, company accounting records, monthly inputs and invoice progress. Tola checks assignments and starts authorised PMO intake. The Finance draft export carries the dates, gaps and available statement schedules. The eligibility and permission checks in the domain services still control what can be executed.

## 14 December 2026 · Finance and project integration

### Accounting source connected to report preparation

The four Finance reports share reviewed records. A scoped worker reads the organisation books and compares the monthly result to the trial balance. The Finance Lead can substitute confirmed costs, financial position, receivables control and available bank schedules for four uploads. The April reference provides account suggestions and six separate sales comparisons. Chidi reports coverage, differences and the remaining inputs. The lead confirms how to resolve uncertain accounts. The approved report keeps its source versions. See [the operating guide](docs/lines/FINANCE-GENERATION.md).

Invoice checks use the accepted billing partition. Finance can prepare, approve and issue, confirm the recipient and send the reviewed client copy. Paid amounts still require evidence. An issue receipt alone cannot prove a client received a copy. Live company books were read without posting, approving real reports or inferring missing sales.

### Earlier work on the same day

The accepted usage invoice reached verified internal delivery after Finance Lead review in Railway design. Its payment remains separate. Combined the new project Money tab and billing milestones with the Finance outcomes. New usage checks are tied to the accepted batch and original pricing decisions. API version 1.116.0 includes the visible source review.

## 14 December 2026 · First production assistant rehearsal

Chidi and Tola passed their first production browser rehearsal. The Finance Lead reached a private incomplete workbook from the live company reading. Chidi can revisit a missing service activity with the selected report period and workspace, then request a fresh readiness check. Tola can review the actual proposal and milestones before a project plan is confirmed. The same native role, evidence and delivery checks apply on every route.

## 14 December 2026 · Finance evidence and the assistant

QuickBooks company reads now pair customer and supplier balances with the entries behind them, reuse recent authorised reads, and compare dates with explicit values for both periods. The draft workbook can carry separate profit and loss, balance sheet and cash flow schedules, plus numbered trial balance rows. Each schedule stays separate from PSL figures that still need a Finance classification. An empty company queue can point the Finance Lead at the inputs missing for last month without opening or assigning any work.

The reviewed delivery rules from the Finance branch are integrated. Approval and private draft controls are distinct. A month-end balance must refer to the actual closing date. Historic acknowledgements stay readable. The shared contract is 1.120.0. Deployment and live browser results are recorded separately from the private Railway checks.

## 14 December 2026 · Finance and PMO in chat

The Assistant can open governed Finance and PMO work, explain source-driven steps, find personal decisions, check company figures, prepare the four report families and return private Excel workbooks. Its catalogue preserves the 108 release process IDs. Start choices come from the actor’s current role and records. BaaS stays outside this release.

A live production read verified the Intuit grant, accounting reports and all three attached files. The November trial balance exposed 141 detailed lines with 140 account numbers linked by provider ID. A blank, an unmatched number and zero have different meanings. The company books alone cannot certify the report templates. Readiness calls out missing classifications, approved inputs and checks. A deliberate incomplete draft remains private.

The private Railway browser rehearsal covered a Finance Lead and PMO Lead on desktop and phone. Production browser verification and release reconciliation are tracked separately. See [the presenter walkthrough](docs/runbooks/agent-chat-demo.md).

## 13 December 2026 · Finance Lead outcomes

Finance Lead Start work now offers four reports, invoice preparation and invoice review with payments. Members see the reports and scoped invoice queue. Evidence checks, source linking, allocation calculations, recovery and delivery tracking run within those journeys. Finance Lead can prepare, approve and explicitly send an invoice, and can approve a checked report they prepared. PMO still owns completion evidence. Daily earnings remain restricted to CEO and Admin.

Railway design has a separate 221-row synthetic month. Its accounting controls reconcile. The updated provider credential works. All four reports have been approved and exported with verified live coordinator and specialist responses. Invoice source questions can be resolved against an exact, current reading before preparation resumes. See BUILD-TESTS and HANDOFF for the evidence boundary.

## 13 December 2026 · Generate Finance reports from records

Verified the four reports on design with synthetic transactions and two distinct Finance logins. The CEO saw the approved daily total. The source forecast contains a signed net BaaS line. The follow-up handles that loss separately from positive collections and spending.

Start work and Finance reports now accept classified source extracts without a prefilled output workbook. The report engine prepares all four private Excel drafts. Approval depends on the selected input versions, issue and allocation evidence, report checks and a separate reviewer. See [Finance generation](docs/lines/FINANCE-GENERATION.md) for inputs and limitations. Source coverage is attested by the uploader. A live close and live accounting reads still need source access and Finance verification.

## 12 December 2026 · Finance work and daily revenue

Released in #353. Four report layouts passed anonymised Railway rehearsals. Production visual checks covered both Finance roles and both executive tracker roles. The billing and payroll evidence still needs business confirmation.

Implemented four report formats, preserved project invoice preparation and Finance lines, added payment, service activity and month-end navigation, reviewed fee entry, private Excel copies, Chidi citations and separate CEO/Admin tracking. The reader checks selected workbook totals and fills supported missing outputs with complete inputs. Saved figures and generated amounts remain distinct. Live source coverage and payroll amounts are still pending. These checks do not constitute an approved close.

## 12 December 2026 · Finance work and daily revenue

Implemented four report formats, preserved project invoice preparation and Finance lines, added payment, service activity and month-end navigation, reviewed fee entry, private Excel copies, Chidi citations and separate CEO/Admin tracking. The reader checks selected workbook totals and fills supported missing outputs with complete inputs. Saved figures and generated amounts remain distinct. Live source coverage and payroll amounts are still pending. These checks do not constitute an approved close.

## 11 December 2026 · QuickBooks Online connection in Admin Setup

The Admin can start consent, verify the configured company, reconnect and revoke access. The Finance invoice reader consumes the managed grant and handles token rotation. Both environments have separate company configuration. A live connection requires that environment’s Intuit client ID, client secret, company ID and company administrator consent.

## 10 December 2026 · Live round 6: bid reading and Costing approvals/estimates (API 1.107.0, no migration)

Tola reads the uploaded RFP when a received bid is logged and proposes the project name, reference, client, deadline and how to submit, each with the quote it came from; the PMO Lead confirms or changes. Contacts and requirements are shown as her reading only (not stored). Costing approvals need a note only to return or refuse. The estimates station says when milestones are missing, re-reads and retries a stale milestone draft, and shows "PSL to confirm" in a running cost Tola had no basis for.

## 10 December 2026 · Live round 6: plain Engagement start and contact (API 1.108.0, no migration)

Findings 30, 40, 41, 42. 30: Log an engagement asks only for the project; the won bid and its signed record are found automatically ("Won on 10 Dec 2026 · signed SOW") and a project with nothing signed says so and Start is disabled with the reason. 40: the PM adds the primary contact (client, name, title, email, email required) on the Engagement Project details station; the server records it with the engagement's own source as evidence (`contact` on the details/register bodies; the work read's `contact` gained `email`); the client page's email is no longer optional. 41: the contract value falls back to the signed proposal's price (`sow_document.signed_price`) when no separate SOW document was kept. 42: the delivery work Planning's hand-off starts reads "Delivery · <project>" in My work and the project journey (display name only). Tests: `tests/test_engagement_round6.py`; frontend start-work, clients and engagement-live tests.

## 10 December 2026 · Live round 5: acknowledging does not finish the issue line (no contract change)

The issue line's stations follow the issue's own status: only Resolved reaches Close and only Closed is Done. The work's `verified` status still means "the owner's update was checked"; it no longer shows the line as Done. Django tests run in CI.

## 10 December 2026 · Live round 6: Planning hand-off and the project's milestones (API 1.108.0, no migration)

The planned milestones PM confirms (with their billing stages) were saved but nothing read them: the project's Milestones tab and header read only milestones bound to signed stage terms. The `money` read now lists the confirmed plan's milestones, each with its billing stage, and the project header counts the billing stages and names the next milestone, when no signed stage terms are bound yet; amounts stay unknown ("PSL to confirm"). Tola sizes phases by team-day share even on a very short build and the Why? states the share. The old agreed-plan upload block is gone from the Plan station. The baseline form reads the record's current version before it submits, asks for page references only for a signed copy (the one-signature-per-document rule is unchanged), and the receipt reads "Agreed by <signer> (<client>), recorded by <PM>". No "Why it is stuck" banner while the factory hands off. Not done: Finance invoicing from a completed planned milestone still needs signed stage terms and billing predicates (policy). Django tests run in CI.

## 10 December 2026 · Live round 4: the owner's update needs no proof (API 1.106.0, no migration)

An internal owner posts an update with only the type and what they found; the proof is optional. External teams keep their proof rule. Django tests run in CI.

## 10 December 2026 · Live round 2, group A: plain language and the issue owner step (API 1.105.0, no migration)

Findings 13, 16, 17, 18, 19. Setting an issue's owner through the API now adopts the issue's new version at once (`sync_owner`, as the page form already did), so the work moves on to the owner's acknowledgement instead of stopping on a stale source. The work read gained `project` (title, client, the project's one appointed PM); the header names those and labels the person the work waits on as "Waiting on". Start menu shows plain line names; the Planning form asks for the "Signed SOW to plan from"; Client signs shows the SOW's own total when the live proposal has been superseded by the signed baseline; a Costing work verified before its baseline was signed is no longer flagged "needs review" for that alone; the Planning handoff reads "Planning handoff, <date>"; Change's "PSL to confirm" keeps its words. Held: the Decide station excludes whoever raised the escalation (existing independence rule), so a PM who raised it cannot decide it; not changed.

## 10 December 2026 · Billing stages, phases and milestones (API 1.104.0, pmo.0113)

Costing: Tola suggests the billing stages (name and trigger event; every share "PSL to confirm" because the policy configuration has no billing template); the PM edits them, × last, and they must add up to 100%. Planning: Tola splits the phases from Costing's modules and team days by role (rule fallback when no model; a configured model splits once when the plan is drafted), each with a milestone, weeks and a Why? with the numbers. Each billing stage sits on the milestone that delivers its trigger and the PM moves it with a dropdown; the initial payment is the read-only first row; a stage unplaced, on two milestones or not adding to the SOW is refused on save and confirm. Confirming makes the delivery and PMO milestones from the confirmed plan, each with its stage. Tests: `tests/test_plan_split.py`, `tests/test_planning_revision.py` (not run locally; CI), vitest `planning-edit`, `planning-stations`, `costing-boards`, `psl-sow`, `engagement-live`, `costing-live`.

## 10 December 2026 · Issue line: the PM sets the owner without a proof (API 1.102.0, no migration)

An issue with no owner now shows "No owner yet" in the work banner and a plain person picker with a "Set the owner" button (on the first station and on the owner station). Setting an internal owner no longer asks for a proof or a typed reason: the issue's own record is the source, and the assignment keeps who set it and when. An external team still needs its source proof. The people listed are those the existing rules let own an issue (active "issue.own" grant on the project); access is not widened. Not done: the board's project, client and bid line under the title (no work read carries client or bid; held for a shared project-context read).

## 10 December 2026 · L05 Plan is editable; L07 notice, execution and close follow their boards (API 1.103.0, pmo.0111)

The Plan station draws Tola's phases as rows the PM changes in place (drag to reorder, retype names, step weeks, Add a phase, × last, "Changed · was" tags, summary with was values and "Changed from Tola"); a save is a numbered plan revision (who, when) and Confirm saves first. Baseline shows the client's title and date from the recorded response, else "PSL to confirm". On Change, the notice, execution and close stations draw their forms as panel rows with the buttons in the confirm bar; the writes and safety rules are unchanged. Held: re-pricing, notice wording, Download PDF for the notice, per-step Tola evidence, touch dragging on a phone (keyboard and mouse only).

## 10 December 2026 · Station pages for L09 Escalation (API 1.103.0, no migration)

Escalation (PM, PMO Lead) now looks and works like its five boards, desktop and phone, on the shared station page: The problem, Decide to escalate, Draft the message, Review, Send and confirm. The line was seven stations; the delivery check and the factory's own check are now part of Send. The Problem station reads the issue's own record and the reason given at the one-step start (new `problem` on `GET /work/{id}/escalation`); the Review station draws the note as the client will see it with Download PDF at the top of the right panel (print-ready page, no PDF renderer exists for this note). The read also carries `trail` (drafted, latest review) and who decided each decision (`history[].by`); the sender (PM recording the send) may now read the approved note's text. Authorization, the one-step start, PMO Lead review, the PM recording the send and the independence checks are unchanged. Held as "PSL to confirm": urgency, reply-by date, copy-to, tone, follow-up days, Plan/mail/change evidence, per-recipient "received" ticks, uploading the client's reply as a file. Not built (no native record): choosing the recipient, editing paragraphs (return for rework and Tola rewrites instead), removing evidence rows. Tests: frontend/tests/escalation-stations.test.tsx (run); tests/test_factory_escalation.py updated for the five stations (CI).

## 10 December 2026 · Station pages for L10 Weekly client report (API 1.102.0, no migration)

The weekly client report now looks and works like its boards, desktop and phone, on the shared station page. The line is four stations: The week, The update, PMO Lead review, Send to the client (the delivery and receipts checks are part of the send). The week is Tola's collection, read only (the records by kind with their dates, and counts). The update is the report's sections as growing text boxes edited by clicking into them (the existing correction write, with a reason; "Changed · was" floats on the field); Tola can be asked to write it from the template. The review shows what changed from Tola's update (the PM's edits since Tola last prepared it), the report as the client will see it, the native source checks, and Approve, Return, Refuse in the right panel with "Download PDF" at the top (the product has no PDF renderer for this report, so the report's page is printed from the browser). The send shows the recipients and receipts, and, where sending is not set up, the PM's record of the send and the client's answer. Finding 3: when the records changed since Tola drafted, the page says "Sources changed since Tola drafted" with a plain "Review the changed sources" button on the station, backed by the existing correction write with the words unchanged (the server takes a fresh snapshot); the read gained `sources_changed`. The read also gained `week`, `collected_at` and `changes` (all optional). Held as PSL to confirm: each area's green/amber/red colour and the overall colour, choosing or putting back records, Send/Copy/Skip per person, the subject and covering note, WhatsApp. The PMO Lead's Approve sends the note "Approved." when no reason is typed (the server needs a note). Tests: `frontend/tests/weekly-stations.test.tsx`, `frontend/tests/weekly-report-review.test.tsx`, `tests/test_line_stations.py`, two in `tests/test_factory_reporting.py`.

## 10 December 2026 · Station pages for Issue and Change (API 1.101.0, no migration)

Issue (3 stations) and Change (7 stations) now follow their boards using the shared station pattern. Authorization unchanged; past stations open read only. Held as "PSL to confirm" or hidden: issue fix date and one-click close (closure stays the QA plus PM log in Registers), change re-pricing, notice wording and Download PDF, Tola comparison tags, go-live dates.

## 10 December 2026 · Station pages for L13 Release (no API change, no migration)

Release readiness (`delivery-release/v1`, PM / PMO Lead) now looks and works like its boards, desktop and phone, on the shared station page in `frontend/src/features/stations/`. The line is three stations: Progress (Tola's readiness check, read from the project's Planning and Execution checks: Ready only when a check's records are current, otherwise Missing, with the owner and Why?), Readiness decision (the PMO Lead's Planning exit decision under its native authority and independence checks, drawn as "Ready to release" or "Return") and Record the release (prepare release readiness, then the release with its checked PDF). The tracking read's stations are those three; `row['delivery']` gained `released` and `can_record` so the last station knows its turn. Nothing about who may decide, the packet, the evidence rule or the writes changed. Held as "PSL to confirm": setting a check Ready or Missing by hand, sending the list to the PMO Lead by hand, whether a release may go with checks missing, what was released and who is told. Not drawn because the product cannot do them: go-live date and days to go, build released, the release window's end, the date tile, Tola's per-check findings from build or test documents.

## 10 December 2026 · Station pages for L11 Leadership report (API 1.100.0, no migration)

The Leadership report (PMO Lead / CEO) now looks and works like its boards, desktop and phone, on the shared station page in `frontend/src/features/stations/`. The line is four stations (The period, Draft, Review, Publish; the delivery check and receipts check are part of Publish). The period is Tola's gathering and is read only: the period, the projects covered with the sources left out, and the record counts; each project's status, top risk and money in read "PSL to confirm" because the factory does not record them. The draft's sections are growing text boxes edited by clicking into them (the existing correction write, with a reason; "Changed · was" floats on the field). Review draws the report as it will read with the decision in the right panel (Approve, Return, Refuse, reason held until needed) and "Download PDF" at the top: the product has no PDF renderer for this report, so the report's own page is rendered and printed ("Save as PDF"). Publish lists the recipients and their receipts and says "Received by every recipient" only from the re-read. `GET /work/{id}/leadership-report` gained a read-only `document` (the retained report's sections and its latest decision). Held for PSL: choosing or skipping a recipient, the covering note, project status and money in. Not drawn: the board's "what changed from Tola's draft" (the first draft is not kept apart from its correction).

## 10 December 2026 · Station pages for L12 Emergency (API 1.102.0, no migration)

Emergency (5 stations: What happened, Preauthorise, Outcome, Retrospective decision, Report) now looks and works like its boards, desktop and phone, on the shared station page in `frontend/src/features/stations/`. The tracking read's emergency line is now those 5 stations (the preauthorisation decision and the explicit authorisation are one station; recording the outcome and its mandatory review are one; Tola's report, its review and the publication check are the last); the work behaves as before. `GET /work/{id}/emergency` gained read-only `module`, `plan`, `incident`, `implemented_at`, `outcome_note` and `report` (the drafted report's sections, for a reader who may read documents), and `GET /work/{id}/emergency/report.pdf` renders the drafted report's template sections with the existing PDF renderer (`adapters/rfp_pdf`); the Report station has "Download PDF" at the top of its right panel. No new writes: the boards' edits (the incident timeline, the likely cause, severity, result, vehicle counts, checks, report text) have no record to store them in, so they are not drawn. Held for PSL: the limits on what an emergency may change ("PSL to confirm"). Authorization and the independence checks are unchanged.

## 10 December 2026 · Station pages for L05 Planning (API 1.98.0, no migration)

Planning (3 stations: Plan, Baseline agreed, Hand off to delivery) now looks and works like its boards, desktop and phone, on the shared station page in `frontend/src/features/stations/`. The tracking read's planning line is now those 3 stations with a per-station "your turn" (the PM confirms the plan, the PM agrees the baseline; the factory hands off). `GET /projects/{case}/planning` gained a read-only `schedule` (Costing's milestones by week, its billing split, the planned start, who confirmed the plan, agreed the baseline and when, and when the hand-off was recorded). The plan itself is Costing's, so its rows are plain words: phases, weeks and dates cannot be edited in Planning (no server write exists; held). Not drawn because the product cannot do them: the client's title and date, a proof upload, "Asked for changes", "Team told", "Release work created", Tola's per-row reasons. Authorization unchanged.

## 10 December 2026 · Station pages for Log a received bid and Engagement (API 1.97.0, no migration)

Log a received bid (2 stations) and Engagement (3 stations: Project details, Assign the PM, Registered) now look and work like their boards, desktop and phone, using Costing's station pattern lifted into `frontend/src/features/stations/`. The Engagement read gained plain read fields (project name, contact, contract total, billing stages, PM, step times); the tracking read's engagement line is now 3 stations with a per-station "your turn". The queue's Unassigned rows open `/received-bids/<case>`. Authorization unchanged. The Confirm step on L01 saves nothing (the bid is recorded when logged).

## 9 December 2026 · Minutes from a transcript: Tola suggests, the PM confirms (D-250, API 1.96.0, pmo 0109)
- **Works (tests ran, see BUILD-TESTS.md):** the PM uploads a transcript or notes (PDF, Word, Excel, text) at Start work; the line's background step reads them through Tola (OpenRouter, like the SOW drafts) and keeps a summary, the purpose, the date held, the decisions and the actions, each with the words it comes from, a suggested PSL or client owner and a due date only when the notes state one. The confirm form opens filled in; each row can be kept, edited or removed, and the PM adds more or types everything (the client sent the actions). Nothing is recorded until the PM confirms. Client attendees can own an action (`client_owner`). Provider failure, no model, notes too long or the setting off: plain words and typing.
- **PSL permission:** the minutes setting's `extraction_provider` `tola_notes_v1`, put in force by `manage.py apply_minutes_reading --tenant psl [--apply]` (list by default; records the decision citing "PSL approval relayed by the design engineer, 9 Dec 2026").
- **Dry run:** on a copy of live (Lendora, PM Camala Chelsea, Kickvale transcript PDF, model provider MOCKED) to verified through the PMO Lead's approval and the PM's recorded send.
- **Not done:** no real-provider evaluation (no OpenRouter key was available to this build); no retry button after a provider failure.

## 8 December 2026 · Request a change: one Start work line, module list follows closure (D-240, API 1.88.0)
- **9 Dec decider rule:** the PM or any PMO Lead decides a change with one decision; PM or PMO Lead can log it; "Logged by" shows the role on the project. Dry run on a live copy ran PM and PMO Lead changes to verified.
- **Works (tests ran, see BUILD-TESTS.md):** Start work > Request a change records the change and starts the `pmo-change/v1` work in one call (add or change a module, automatic CR number); the line runs every station (Assess impact, Decide, Authorise, Change notice, Execution evidence, Go-live note, Close with signatures, Verify closure) through the API; only a closed-and-verified change appends to or replaces a module in the project's current module list (`GET /projects/{case}/modules`, Start work "Module to change" list); refused changes leave it unchanged; the Changes tab lists number, Add/Change, module, requested by, date, stage and a link to the work; "Log a change" is gone.
- **Awaiting PSL:** how a price or timeline impact is re-priced (shown, not computed); who may refuse a change (D05 decision action matrix).
- **Not done here:** uploading a new file inside the form (the optional file is one already on the project); the Costing scope is not rewritten by closed changes (by design).

## 9 December 2026 · PMO Lines 11–18 end-to-end completion, D-233 Go-live sent fallback & 6-role guards (D-238, API 1.83.0)
Completed backend, PostgreSQL guards, OpenAPI `1.83.0` contracts, Next.js UI, and end-to-end CI verification for PMO Lines 11–18 (`pmo-leadership-report/v1`, `pmo-emergency/v1`, `delivery-release/v1`, `delivery-hypercare/v1`, `delivery-go-live/v1`, `delivery-handover/v1`, `delivery-archive/v1`, `delivery-closure/v1`):
- **Migrations (reversible):** `pmo.0101_go_live_sent_record` (`GoLiveSentRecord` mirroring D-233 `SowSentRecord`) and `workflows.0124_lines_11_to_18_guards` (D-218 null-principal + PMO Lead + CEO leadership report guards, D-233 `psl_gl_attestation()` & `psl_factory_identity()` Go-live `sent_record_id` support, and extended `psl_schedules_grants` for PMO Lead, Finance Lead closure, and CTO standalone actions).
- **Lines 11–12 (Leadership & Emergency production fix):** Derived references & `background=True` default on Leadership intake, `pmo-emergency/v1` renamed to `Emergency production fix` and excluded from ordinary Changes register, one-step `POST /api/v1/projects/{case_id}/emergency-start`, `PreauthForm` added, optional proof auto-evidence across Emergency actions, auto-advancing `source_head`, and CTO/PMO Lead/CEO 6-role access.
- **Lines 13–18 (Delivery release → Go-live → Hypercare / Archive → Handover → Closure):** Auto-handoffs (`Planning → Release → Go-live → Hypercare`, `SupportContract → Handover`, `Archive/Handover → wake Closure`), clean 200 pre-send `GET /go-live-signoff` + D-233 `POST /go-live-sent` + simplified optional-proof/signer sign-off (`GO_LIVE_SIGNER` isolated from Line 7 `SIGNER`), operational observation/gate verification, `/archive-inventory` & `/closure-inputs` recovery endpoints, fixed `delivery_closure.decide_closure` `binding.actor_id` 500 crash (`binding.version.created_by_id`), Finance Lead 0-milestone & optional-proof confirmation, `PMO Lead` label canonicalization, shared `<DateField>` across all Lines 11–18 forms, and zero typed `Reference` required on Lines 11–18.
- **Verification:** 100% green post-merge with PR #291 on GitHub Actions `backend-checks` (`48208867551`, PostgreSQL 16 + migration drift + `check --deploy` + OpenAPI `1.83.0` `ContractTests` + `test_lines_11_to_18_e2e` + `test_finance_lead_guards` + `test_lines_by_role`) and `frontend-checks` (`48208852539`, ESLint 0 warnings, `tsc --noEmit`, Vitest including `api-live-schema-drift`, and `next build`).

## 8 December 2026 · Unified PSL Issue & Incident Tracker template, .xlsx import, live sync & Jira linking (D-234, API 1.79.0)
Implemented PSL's canonical Issue & Incident Tracker format across direct Factory entry, manual `.xlsx` upload (including embedded Excel 365 Place-in-Cell and anchored screenshots), dual-mode live Microsoft 365 Excel sync, blank `.xlsx` template download, and hand-in-hand Jira ticket linking:
- **Canonical template & parser (`adapters/pmo_issue_workbook.py`):** Standardises PSL's 8 columns (`SCREENSHOT`, `ISSUE/ INCIDENT`, `DETAILED DESCRIPTION`, `TYPE`, `STATUS`, `Engineer ASSIGNED`, `DATE OPENED`, `DATE CLOSED`) plus optional `ISSUE ID`, `MODULE`, `PROJECT`, and `JIRA TICKET`. Normalises known dropdown quirks (`Enhancment` → `Enhancement`, `"Closed "` → `Closed`, `"In progress"` → `In Progress`), parses ISO/`DD/MM/YYYY`/Excel serial dates while keeping partial dates like `"19th Feb"` as honest raw text without inventing years (`unknown != 0`), supports `/`-separated engineers, extracts embedded Excel 365 Place-in-Cell and drawing screenshots (validated by image magic bytes), and generates a clean blank 2-tab `.xlsx` template (`General`, `Module 2`) with fixed dropdowns and zero sample data.
- **Native Factory register, upload & template download (`apps/pmo/issue_models.py`, `pmo.0098_issue_tracker_template_fields`, `apps/pmo/issues.py`, `apps/pmo/issue_workbook_import.py`, `apps/core/factory_api/issues.py`):** Extended append-only `IssueState` with optional template fields (`module`, `description`, `assigned_engineer`, `date_opened`, `date_opened_text`, `date_closed`, `date_closed_text`, `jira_ticket`, `screenshot`). Added `GET /api/v1/projects/{case_id}/issues/template`, `POST /api/v1/projects/{case_id}/issues/import` (idempotent project-isolated `.xlsx` import up to 25 MiB storing embedded screenshots in private `CaseUpload`), `POST /api/v1/projects/{case_id}/issues/screenshots`, and authorised `GET /api/v1/projects/{case_id}/issues/{issue_id}/screenshot`.
- **Dual-mode live M365 Excel sync & hand-in-hand Jira (`adapters/pmo_trackers.py`, `sync_pmo_trackers.py`, `apps/pmo/activity_feeds.py`, `support_contract.py`):** Supports both shared multi-project Excel tables (compulsory `Project` column + optional PSL/Jira columns) AND project-dedicated multi-tab workbooks (`mode: "project_workbook"`, plain worksheets without an Excel Table or `Project` column, enforced single-project ownership). Both native Factory issues and synced workbook rows store optional Jira keys as plain text now and automatically verify into clickable Jira Cloud links once `PSL_JIRA_CONNECTIONS` is configured and the viewer holds `delivery.progress.read`.
- **Factory UI (`RecordIssueDrawer.tsx`, `ImportIssueWorkbookDrawer.tsx`, `RegistersTab.tsx`, `SupportContract.tsx`, `issue-followup/model.ts`):** Added optional PSL template fields and shared `FileUpload` screenshot attachment to Record Issue, added **Import Excel tracker** drawer and **Download template (.xlsx)** action to the Issues register, and surfaced rich PSL metadata alongside Jira links in Support Contract and Issue Follow-up.
- **Verification:** Verified green on GitHub Actions `backend-checks` (`48089239565`, PostgreSQL 16 + migration drift + `check --deploy` + OpenAPI `1.79.0` `ContractTests` + `test_issue_workbook_template` + `test_contract_support` + `test_pmo_meeting_trackers` + legacy issue register suites) and `frontend-checks` (`48091718316`, ESLint 0 warnings, `tsc --noEmit`, 272/272 Vitest files including `api-live-schema-drift`, and `next build`).

## 8 December 2026 · Post-handover Support

Delivery opens the Support issues section when the PM confirms a contractual handover. Staff see issues from the project's rows in the PMO-owned workbook. They can open the Engineering ticket when the current, authorised Jira import confirms it. Connecting PSL's live workbook and Jira project is the remaining setup for this feature. [Meeting handoff](docs/acceptance/PMO-MEETING-2026-12-02.md)

## 8 December 2026 · Phase 2 scale, PostgreSQL indexes, caching, CI & repo hygiene (D-232)
Following the 4-way sync and production promotion of Phase 1 (`8b6aaa97`, API `1.77.0`), all Phase 2 scale, performance, CI, and hygiene improvements are implemented and verified against real Django 5.2 + Railway PostgreSQL 16 and Next.js ESLint (OpenAPI `1.77.0` contract parity preserved; all 6 new index migrations verified apply -> reverse -> re-apply):
- **PostgreSQL composite, queue & pattern indexes (6 reversible migrations across 10 hot tables):** Added `core.0009_phase2_audit_indexes` (`core_audit`: `(case, id)`, `(case, action, id)`, `action varchar_pattern_ops`), `identity.0023_phase2_identity_indexes` (`identity_grant`: `(user, active, action)`; `identity_staffaccountchange`: `(user, -id)`), `policy.0035_phase2_policy_state_indexes` (`policy_policystate`: `(configuration, -id)`, `(configuration, state, -id)`), `workflows.0118_phase2_workflow_indexes` (`workflows_outbox`, `workflows_humantask` + `factory_key varchar_pattern_ops`, `workflows_factorywork`, `workflows_factoryattempt`), `documents.0033_phase2_publication_job_index` (`documents_publicationjob`), and `finance.0091_phase2_invoice_job_index` (`finance_invoicejob`). Kept existing 443 applied migrations immutable (zero risk to live `production` / `design-acceptance` trigger-order history; `manage.py migrate` on live DBs only executes the 6 fast index migrations).
- **Content-addressed caching, S3 pooling & hot-query optimization:** Added exact-content SHA-256 Django cache for immutable SOW PDFs (`adapters/sow_pdf.py`) and weekly PPTX decks (`apps/pmo/weekly_deck.py`); pooled `boto3.client('s3', ...)` per config tuple in `adapters/case_uploads.py`; eliminated 20+ N+1 queries in `apps/pmo/gates.py` (`_latest_gates()`) and N+1 loops in `apps/pmo/progress.py` (`report()`); eliminated head-of-line blocking on busy projects in `apps/pmo/schedules.py` (`run_report_once()`); batched `_rfp_managers()` and added exact-revision/task/policy/grant-invalidated `_counts()` caching in `apps/core/project_list.py`.
- **CI gate & repository hygiene:** Added `.github/workflows/backend-checks.yml` running `makemigrations --check --dry-run`, `PSL_ENV=production check --deploy`, OpenAPI `ContractTests`, and Phase 0/1/2 + core suites on `postgres:16`; ignored auto-generated 1.54 MB `src/api/live-schema.d.ts` in `frontend/eslint.config.mjs`; pruned 106 orphaned files under `backups/nonapplied/` while retaining `scripts/impact79*`/`80*` (actively imported by 42 test suites). Updated `tests/test_pmo_gates.py:82` to assert `SyntheticGateAdapter` refusal alongside operational `OperationalOwnerGateAdapter` default (matching D-230).
- **Status:** Ready to commit, push to `origin/main`, deploy & run `manage.py migrate` on `design-acceptance` (with smoke verification), and promote to `production`.

## 8 December 2026 · Phase 1 functional, AI/file security, 6-role authorization, PMO math & Next.js reliability fixes (D-231)
Following the 4-way sync of Phase 0 (`813cef42`, API `1.77.0`) across GitHub `origin/main`, local `main`, Railway `design-acceptance`, and Railway `production`, all four Phase 1 remediation workstreams are implemented and verified against real Railway PostgreSQL and Next.js production build checks (no schema migration required; OpenAPI `1.77.0` contract parity preserved):
- **AI, file & Finance security hardening:** Replaced unbounded `ZipFile.read()` in `adapters/upload_text.py` with chunked cumulative `XML_LIMIT` decompression (zip-bomb defense) and safe handling of corrupt ZIP/XML/PDF/bad `sharedStrings`/Latin-1 text; kept deterministic `bind_row()`/`verify()`/`control_citation` verification on text-extractable digital Finance PDFs carrying embedded logos/images in `adapters/finance_documents.py` (with explicit Finance image-check notice) while preserving visual OCR for scanned PDFs; fixed `MONEY` negative-currency/parentheses parsing (`-$500`, `-₦1,000`, `($500)`, `(₦1,000)`) in `adapters/amount_evidence.py` and bare-noun `"units"` scale override in `adapters/finance_source.py`; hardened `adapters/openrouter.py` (`ProxyHandler({})`, `_NoRedirect`, HTTP-200 error & empty-content rejection, >1 MiB guard, `Retry-After` parsing, blank-line `on_truncation` fix) and classified deterministic `HTTPError` codes `(400, 401, 402, 403, 404, 429, 503)` as `"held"` in `apps/agents/specialist_coordination.py`; enforced active `OPS.payroll_chat_totals` `fields` in `assistant.totals_reply()` and added O(1) cache invalidation markers (`BidSharingDecision`, `BidConversationNote`, `ScopeState`, `PolicyState`, `Evidence`, `FactoryWork`, Finance/Payroll/BU receipts) to `assistant.cached_tool_context()` (closing 120s bid-revocation lag); added deterministic price/percentage/margin leak guard, `temperature=0`, `HTTPException` handling, usage audit telemetry, and revision checks to `apps/agents/sow_writer.py` / `factory_api/sow.py`; added uploader != reviewer independence, null `control_total` safety, Unicode minus normalization, and `prec=512` to `apps/finance/document_review.py`; enforced `preparation_access()` across `reminders.py`, `corrections.py`, `financial_reviews.py`, `cash.py`, and Chidi `department_context.py`; fixed `bank_receipt_views.download()` to serve the active non-reversed `CashSuccessor` lot, hardened `reminder_views.download()` with unsent-attachment authorization + `Cache-Control: no-store`, fixed `factory_api/reminders.py:proof_choices()` for private `payment_reminder_receipt`, and unified `apps/core/evidence_access.py:public_timeline()` to reuse `other_private_query()` and hide sensitive Finance/Payroll/BU/HR audit prefixes.
- **Six-role authorization unification:** Added canonical `can(actor, case, action)` helper in `apps/identity/services.py` and replaced raw `Grant.objects` / `active_case_grants()` / `visible_cases()` checks across `apps/core/factory_api/` (`payroll_sources.py`, `work.py`, `documents.py`, `planning.py`, `staff_access.py`, `workspaces.py`, `bank_payments.py`, `reminders.py`, `business_units.py`, `payroll_questions.py`), `apps/workflows/` (`factory_rfp_adjustments.py`, `factory_rfp_pricing.py`), `apps/documents/template_access.py`, all 4 PM Assistant call sites (`assistant_access.py`, `assistant_views.py`, `bid_sharing.py`, `design_views.py`), 10 PMO services (`costing.py`, `hypercare_issues.py`, `engagement.py`, `issues.py`, `progress.py`, `change_impacts.py`, `change_stage_links.py`, `leadership_reporting.py`, `handover_replies.py`, `recoveries.py`), Finance services/views (`statement_ppe.py`, `ppe_dates.py`, `payments_overview.py`, `month_end.py`, `payroll_questions.py`, `payroll_views.py`, `bank_receipt_views.py`, `reminder_views.py`, `bu_views.py`, `payroll_question_views.py`), and `apps/policy/` (`delegation_views.py`, `scopes.py`, `project_use.py`, `go_live_milestone_validators.py`, `pilot.py`, `pilot_views.py`, `reviewer_availability_validators.py`, `short_payment_validators.py`, and all 9 `factory*_validators.py` files).
- **PMO math, SOW & edge-case polish:** Added PSL costing-line guard, below-floor CEO-only enforcement, and multi-currency support in `apps/pmo/bid_negotiation.py` & `factory_api/bid_review.py`; fixed `sow_document.signed_billing_stages()` penny-exact remainder allocation (eliminating ±0.01 rounding drift), `sow_document.money()` rounding/negative formatting, empty-milestones blocker, and `adapters/sow_pdf.py` zero-division guards; aligned `commercial_stations.checked_estimates()`, `sow_writer.py`, `sow_document.py`, and `factory_api/sow.py` with active `rate_card.running_lines()` (rejecting non-zero unsupported running costs on legacy cards); updated `rate_card.daily_rate()` to `ROUND_HALF_UP`; fixed `weekly_deck.py` missing `next_steps` `KeyError` & duplicate `status` slide; decoupled `escalations.scan_due()` from single cross-project transaction with active-actor fallback and added `role_managed` requester != approver check in `decide_escalation()`; preserved quiet-week Jira/Support snapshots in `weekly_client_sources.py`, fixed `jira_projects.py` pagination `more` flag, passed `kept=kept` in `factory_commercial.projection()`, and fixed the two pre-existing test quirks (`tests/test_payments.py:194`, `tests/test_organisation_templates.py:120`).
- **Next.js live 404s, panels, security & state leaks:** Registered readback adapters for all 7 previously dropped `STATION_PANELS` (`minutes`, `invoice-milestone-proof`, `invoice-draft-stop`, `invoice-preparation`, `bid-outcomes`, `security-estimate`, `client-testing-pack`) via `frontend/src/features/workspace/lines/stationReadbacks.ts`; blocked retired Django HTML URLs in `PaymentsView.tsx`/`payments/model.ts` (mapping settlement links to `/projects/<case_id>`) and `LineChooser.tsx`; redirected live integer work IDs on `/work/[id]/respond` and `/work/[id]/outcome` to `/work/[id]`; sanitized all API-sourced `<a href>` sinks (`LineChooser`, `AssetsActions`, `WeeklyReportActions`, `CostingRuleView`, `ChatMessage`); added `clearRfpFrameMemory()` + `resetReleaseMarks()` on sign-out (`useSignOut.ts`), added `'/verified'` to `FRAME_ROUTES`, and added tab-visibility `/api/v1/me` refresh in `AppShell.tsx`; added root `src/app/error.tsx` & `src/app/global-error.tsx`, paused/deduplicated `WeeklyReportActions` background polling with memoized `reloadPanel`, and replaced `Toast.tsx` 400ms full-DOM polling with rAF-coalesced `MutationObserver`.
- **Status:** Ready to commit, push to `origin/main`, and promote `design-acceptance` -> `production`.

## 7 December 2026 · Phase 0 production-readiness hardening, PMO Lead canonicalization, operational verification & production Postgres resilience (D-230)
Following the full codebase and Railway cloud audit, all Phase 0 production blockers are implemented and verified on isolated Railway PostgreSQL (`design-acceptance` ephemeral sandbox, cleaned up):
- **Production PostgreSQL resilience (live on `production`):** Enabled PITR (daily + weekly schedule, bucket wired), 3-node HA cluster (`psl-production-postgres` root + 2 replicas + 3 etcd coordinators + HA edge), and PgBouncer in `session` pool mode (3 replicas, compatible with `rfp_staged_uploads.py` session advisory locks). Repaired `PGDATABASE=${{PgBouncer.POSTGRES_DB}}` on `psl-production-api` and `psl-production-worker` plus added `POSTGRES_DB` fallback in `config/settings.py`; verified `https://psl-web-production.up.railway.app/health/` -> `ok HTTP:200`.
- **Database guard repairs (`workflows.0117_phase0_guard_and_pmo_lead_fixes`, reversible):** Restored `0110`'s assigned Finance preparer branch in `psl_schedules_grants` (overwritten by `0113`) while keeping `0113`'s `policy.read` and adding Finance Lead BU actions (`bu.read`, `bu.private.read`, `bu.calculate`, `bu.capture`); updated `psl_factory_identity()` to accept `PMO Lead` alongside legacy `Head of PMO` on bid costing step 2; hardened `psl_reporting_document()` (`0114`) to use exception-safe `psl_escalation_json(content.body)`; updated `psl_delivery_ui_verified` and `psl_delivery_ui_verification_guard` to permit non-synthetic operational UI verifications while still blocking retained synthetic receipts/adapters.
- **Security & API hardening:** Added 12-char `AUTH_PASSWORD_VALIDATORS`, `django.security`/`apps` loggers, HTTPS/HSTS/proxy SSL redirect whenever `not DEBUG` (exempting `/health/`), production-only `CONN_MAX_AGE=60` + `CONN_HEALTH_CHECKS`, real cached `MigrationExecutor` check in `config/health.py`, strict RFC 3339 timezone-aware `date-time` validation in `factory_api/http.py` and `apps/policy/{services,scopes}.py`, Next.js security headers + constrained download routes in `frontend/next.config.ts`, auth-gated `/api/v1/openapi.json` when `PSL_ENV=production`, Django-cache rate limiting (`429 rate_limited`) on sign-in/recovery/invitation endpoints, and receipt/access re-verification on `weekly_reports.deck()` and `bid_submission.received_pdf()`.
- **PMO Lead canonicalization (PSL decision — no separate Head of PMO):** Unified `commercial.RFP_ROLES` to `['PM', 'PMO Lead', 'Finance', 'CEO']`, added `'Head of PMO'` to `INDEPENDENT_ROLES` (closing bid SoD bypass), fixed `valid_approvals()` discount-hold check for both project and legacy bid chains, updated closure (`delivery_closure.py`, `factory_closure.py`, `factory_api/closure.py`, `role_factory_decisions.py`) and bid negotiation/pricing/SOW labels to `'PMO Lead'` while keeping backward-compatible legacy `'Head of PMO'` read/authority fallback, and enforced `role_managed` preparer != approver independence on closure decisions. Fixed `bid_negotiation.price_after()` invalid-mode and 100%-discount (0.00) bugs, and `sow.signed_stages` visibility for Finance Lead.
- **Operational (`synthetic=False`) document/gate verification & uploads (PSL decision):** Added `OperationalOwnerSourceAdapter` (`owner-attested-operational-v1`) and `OperationalOwnerGateAdapter` (`owner-attested-gate-v1`) verifying exact SHA-256 evidence/payload bindings with explicit `external_adapter_verified=False` audit provenance while strictly refusing synthetic adapters/receipts on operational cases; removed blanket non-synthetic refusal in `approvals.export_gate()` (blocking only synthetic source receipts); enabled operational file review in `upload_jobs.authorize()` gated by active `OPS.specialist_source_reading` policy for the configured `OPENROUTER_MODEL`.
- **Finance, concurrency & worker reliability:** Fixed D13 `payments.assessment_current()` midnight rollover invalidation by passing the assessment's recorded `as_of` date; fixed `factory.reconcile()` (`pmo-escalation/v1` undefined `adapter` NameError + added `finance-accounts/v1` routing); removed full-table `auth_user FOR UPDATE` locks (`engagement.py`, `baas/summaries.py`, `cold_recovery.py`) and read-only `GET` row locks (`factory_api/assets.py`); hardened `organisation_rules._grant()` with `update_or_create` and `role_sync.sync_safely()` against `OperationalError`; hardened `scripts/railway-worker.sh` (`run_child` error isolation, added `work_escalations`, `work_delivery_obligations`, `work_emergency_obligations`, fixed empty env check), batched `work_assistant` / `work_agent_uploads`, fixed outbox/reminder poison-item starvation and expired-fence crashes, and added `PSL_BUILD_IDENTITY` / cached digest in `config/build_identity.py`.
- **Status:** Changes are verified on Railway PostgreSQL and ready in the local `main` working tree (uncommitted/undeployed pending user go-ahead to commit, push, and promote `design-acceptance` -> `production`).

## 7 December 2026 · The received bid counts as the requirements (fix/bid-as-requirements, D-227)
Confirming the estimate on a bid's PSL line links the bid's current document as `requirements` and the confirmed scope as the `sow` source, so the proposal is made after the calculation and the billing split station follows. `link_psl_estimate_sources` does it for work already calculated (live work 3).

## 7 December 2026 · A costing rule draft never stops the rule in use (fix/rule-in-use-while-draft, D-228)
Live bug: after Administration changed Setup → Costing rule, the unconfirmed draft stopped every project's costing (Estimates showed role keys, every cost Unknown, Costing waiting). What works now:
- While a new version waits for the PMO Lead and Finance, every project, the Setup "in use" version, the estimates' role list and the calculation keep the version in use. This holds when the version in use is a card saved before 7 Dec (live) as well as a daily card.
- After both confirm and Use for PSL is pressed, projects that have priced nothing follow the new version. A priced project keeps its version: it still reads its card and calculates with it (this was also broken before: the project lost its rule as soon as the new version was in use).
- When the costing rule cannot be read, Estimates shows the station's reason in place of the roles, never role keys.
- Live needs no command: the fix lets the existing records read correctly again.


## 7 December 2026 · Official costing workbook

Setup → Costing rule accepts PSL’s workbook layout and shows the source file, monthly and daily role rates, margins and contingency. An authorised upload activates the version for new and unpriced projects. Each saved costing retains its source version. A monthly rate without a role name now blocks the upload and identifies the cell to fix.

## 7 December 2026 · Costing pages follow the confirmed boards; the line moves from the estimate to the calculation (fix/costing-pages-to-boards, D-226)
The design engineer's review of the live Costing line (PRs #266, #267). What works now:
- **The calculation runs after the estimate (bug on live work 3).** A received bid on PSL's line starts with only PSL's SOW template in its commercial inputs. The calculation (ACT08) needs a plan, an engineering estimate and a security estimate, so the line waited at Costing for ever ("Costing awaits source information: plan, engineering_estimate, security_estimate"). Confirming the estimate now links the confirmed estimate as each of those the inputs do not name (D-226, engineering proposal). A line confirmed before this is moved on by `manage.py link_psl_estimate_sources --work <id> --apply` (run by a person; live work 3 needs it once).
- **The Costing station says what it is doing:** "Calculating the cost from PSL's costing rule", or the exact reason and who acts (the PMO Lead and Finance confirm the rule; the PM adds a source), never a bare "Waiting". The current block and the header say Calculating / Calculated / Waiting.
- **Pages are the boards' elements:** header, station bar (current block orange in every state, no pale blue), the work, the receipt. The item's blocker, the client's response panel, the agent, the observation and panels a reader may not see are behind Reference or in the receipt. Why? opens a full-width row under its own role. Running costs are one aligned strip of label and ₦ box (the ones at ₦0 fold behind one line). Every ₦ box groups thousands as it is typed, the caret stays put, and the value sent is plain (Estimates running costs, Setup daily rates). Milestones are a name and From week · to week, with "Payment per milestone is set at Price & billing split." Billing stages pick a confirmed milestone (name and weeks shown; the milestones are the default stages) with % and amount adding to 100%. Approvals have the chain in the receipt. SOW is the twelve sections of PSL's layout. No waiting words or "Done. This item is now…" toast after a primary action; a failed press is one line under the button.

Open, for PSL or the design engineer:
- **After the calculation the proposal still waits on a received bid:** the proposal (`commercial.propose`) needs the requirements and a SOW source on the commercial inputs, which a bid assigned on PSL's line does not have. The Costing station says so in words ("The cost is calculated. The proposal waits for the requirements and the SOW source document…; the PM adds them"). Whether the received bid document counts as the requirements, and whether PSL's own SOW stations replace the SOW source, is PSL's decision (not invented here).
- **A billing stage is not linked to a milestone in the API** (a stage is name, %, when it is billed). Picking a milestone fills the name and "When <milestone> is complete (week N)"; the PM can change the wording under Why?. A real link needs an API field (1.72.0) if PSL wants it.
- Board elements not drawn because no action exists for them: the Costing "Recalculate" button and per-row Why? links; choosing Baseline or Floor on Price (a lower price is the discount record); the Bid outcome Won/Lost form and the Client signs form in the board's shape (they are the RFP response line's and the client response panel's own forms; the latter now draws on the Client signs station).

## 7 December 2026 · Costing stations in the Live receipt layout (CON-SP-F, feat/costing-live-receipt)
Every station of the Costing line draws in one shared layout (`work-item/live/StationLayout`, `StationBlocks`): block station bar, the work on the left, a live receipt with the one primary action on the right (after the work on a phone), Overview | History and a three-dot More actions button in the header. Scope, Estimates, Costing, Price & billing split, Approvals, Bid outcome, SOW, SOW review and Client signs all use it; no API change. Not built (no API): choosing between the three prices, Tola's per-row sources and Suggest one, recording the bid outcome and the client's signature (with the award letter and signed SOW) on this page.

## 6 December 2026 · Every line's work page shows its own stations and the real next step (D-219)

Every line now shows its own stations and one real next step for the reader on its work page. This replaces the generic five-step bar and the Drafted/Reviewed figures. The stations follow each line's board (LINE-* boards on both canvases). The work tracking read serves them for every line (`line`, API 1.65.0), read from the line's own records through the registry in `apps/workflows/line_stations.py`. On the Costing line, the SOW review is now its own station (SOW → SOW review → Client signs). Department evidence handoffs have no work page bar, so they are unchanged. The Costing stations were agreed earlier. Every other line's stations are proposed from its board and wait for the design engineer's OK.

## 6 December 2026 · Tola proposes the estimate

On the Costing line's Estimates station the PM asks Tola to propose the estimate from the confirmed scope: per role of PSL's rate card the people, the days each and a one-line reason, plus a running cost only where the scope clearly needs it (never an invented amount). The PM adjusts and confirms; total days = people × days each goes to Costing as before, and the confirmation (who, when) is the record; no proof upload is asked (design engineer, 6 December: internal records need none), and an older estimate that carries proof still reads. An empty running cost blocks the confirmation ("enter 0 if there is none"). The form shows an indicative duration beside the milestones as a planning hint. API 1.67.0. [Decision D-225](BUILD-DECISIONS.md) [Tests](tests/test_psl_sow.py)

## 6 December 2026 · Execution settings are the organisation's, for every line

Every line's execution setting and the governed coordinator are set once for the organisation and used by every project, existing and new: the governed coordinator and the platform's limits, recorded as engineering defaults (D-218). No person is named; each line takes its person from the project's Who does what at every run (the PM for project lines, Finance for the invoice publisher, forecast and accounts, the PMO Lead for the leadership report). A project with no PM waits with a plain "Waiting for a project manager" message. Setup → Execution settings shows what is in force (read only). On the live PSL run `manage.py apply_execution_settings --tenant psl`, then `--apply`. Escalation's people stay per project (database guard). API 1.62.0. [Tests](tests/test_execution_settings.py)

The Costing line runs PSL's stations (scope, estimates and milestones, costing, billing split, approvals, bid outcome for RFP projects, SOW overview) and drafts the client SOW in PSL's own layout as a landscape PDF. Needs PSL's office address recorded for the organisation and PSL's template loaded on the organisation's home workspace (every project copies it). [Decision](BUILD-DECISIONS.md)


## 5 December 2026 · Templates and PSL's office address are the organisation's

Setup → Templates shows the organisation's templates once, from its home workspace, with no workspace to choose; the Admin and the PMO Lead open it (the Admin's role now includes reading documents on the home workspace). Loading or replacing a template there gives every project of the organisation the same current version, existing and new, by the set-up account. PSL's office address (10B Admiralty Way, Lagos) is permanent: recorded when a PSL organisation is started, or for an existing one with `manage.py record_organisation_address --tenant psl --apply`; there is no field to type it. API 1.58.0. [Tests](tests/test_organisation_templates.py)
## 6 December 2026 · Full Railway design check for the eight specialists and the coordinator

The Railway design worker passed all 128 main model checks, all 12 additional Finance checks and all 144 application checks. Across the 140 model checks, every planted mistake and missing record received its expected result, and every correct record was accepted.

[Full per-case results and earlier failures](docs/acceptance/evidence/specialist-full-release-design-2026-12-06.json)

The coordinator limits its routing and review replies to each packet's assigned roles and cited lines. Factual readers use low-variation model settings. Finance checks complete allocations, exact bank postings and the labelled period column for printed totals. Payroll handoff review flags an individual-pay claim against an expressly aggregate-only report.

Finance document readings specify the main table scale and each row's scale separately. Specialist readings of short evidence packets select the source lines they used, including when they need more information. API 1.58.0 includes Finance file review, commercial costing and client statements of work.

Intake, handoff review and Finance now compare exact filing details, the recorded approval version and signed amounts for the three previously held records. Both the upload and workflow readers use those checks. [Three-record follow-up](docs/handoffs/FACTORY-SPECIALIST-RELIABILITY-IMPLEMENTATION.md#follow-up-on-three-correct-records)

The eight specialists now distinguish a draft claim from its evidence. Finance checks the signed source amount, printed total and calculated total before human approval. Staff search ranks permitted records by reference and wording. [Implementation and design results](docs/handoffs/FACTORY-SPECIALIST-RELIABILITY-IMPLEMENTATION.md)

The Costing line runs PSL's stations (scope, estimates and milestones, costing, billing split, approvals, bid outcome for RFP projects, SOW overview) and drafts the client SOW in PSL's own layout as a landscape PDF. Needs PSL's office address in Setup and the PSL template on each project. [Decision](BUILD-DECISIONS.md)


## 5 December 2026 · Finance approves costing before the CEO

Commercial costing approval runs PM → PMO Lead → Finance → CEO on project costing and bids, from one chain. The Finance Lead reads the proposal and decides in her turn; a Finance return sends the revision back for rework. Proposals the CEO approved before the change stay approved. API 1.50.0; workflows 0116.

Production agents use a shared 5,000-token reply allowance. Long cited chat answers reach staff in full. [Factory agent roles and allowances](docs/handoffs/TOLA-PROMPTS-AND-ALLOWANCES.md)

Weekly report approval requires six current section verdicts, including scope and dependencies checked against the confirmed plan file. A change to the project records refreshes the review state in the weekly work list. [PMO report and prompt review](docs/handoffs/TOLA-PROMPTS-AND-ALLOWANCES.md)

Weekly review flags show the PMO lead the cited draft section, the concern and its client impact. [Tola’s exact prompts and allowances](docs/handoffs/TOLA-PROMPTS-AND-ALLOWANCES.md)

Harbour work 2 completed the final comparison of three source reviews before the PMO lead could approve. The approved report reached the test inbox. [Railway browser check](docs/acceptance/PMO-MEETING-2026-12-02.md#hosted-weekly-report-check-on-4-december)

On Railway design, the PMO lead approved Tola’s Harbour weekly report. Factory recorded delivery and the recipient downloaded the approved eleven-slide PowerPoint. [Railway browser check](docs/acceptance/PMO-MEETING-2026-12-02.md#hosted-weekly-report-check-on-4-december)

## 5 December 2026 · Assigning a bid starts its costing work (API 1.54.0)
Works: the Assign PM drawer asks for the person and a reason only; the bid's own received document is the assignment's evidence (`proofs` is no longer served; a request carrying `evidence` or an upload is refused). Assigning also starts the bid's costing line (`commercial/v1`, "Costing and commercial submission") as the new PM, so it is in their My work → Needs me and Started by me; the PMO Lead who assigned it is recorded in the case audit (`rfp.bid_work_started`) and sees it in Active work. A line already on the project is never started twice; if the PM may not start it the assignment stands and `rfp.bid_work_not_started` records why. `manage.py start_assigned_bid_work --tenant psl [--apply]` starts it for bids assigned earlier (lists only without `--apply`). Not built: a Waiting on others entry for the assigner (that tab holds only work whose status is waiting).

## 5 December 2026 · Assign PM offers the PMO team
Works: on My work → Unassigned the PMO Lead's **Assign PM** drawer offers the organisation's active PMO staff (members and the PMO Lead), plus anyone Who does what already names PM on the bid. Assigning a PMO staff member names them PM in the project's Who does what (a manual row, drafted and put in force by the set-up account on a recorded decision naming the assignment; automatic and exception rows kept; one eligibility window when they hold 2+ roles) and stores their PM project grants, both audited with the PMO Lead as actor, then records the assignment as before. Rows and the drawer header show the bid's name with its reference beneath (API 1.52.0 `title`). Closes "a plain PM still needs stored permissions to work a new bid as its PM".

## 6 December 2026 · Costing contingency on Railway design

Railway design starts new rate cards with 10% contingency on resource cost. The saved contingency and operational costs feed the prices and the independent price checks. [Decision](BUILD-DECISIONS.md#6-december-2026--restore-the-10-costing-contingency)
## 4 December 2026 · Pre-sale decisions
Works: Setup's Pre-sale decisions tab drafts the bid assignment and bid outcome roles (PSL's decisions: PMO Lead assigns; PM and PMO Lead record outcomes) on the home workspace, keeping the matrix's other sections. Mark reviewed and Put in force use the usual version list. **Use for every project** makes it the organisation rule and gives it to existing projects that never had one; `manage.py apply_organisation_rules --tenant <key>` does the same for every organisation rule. The PMO Lead holds `rfp.prepare` and `rfp.outcome` through the role and appears as a PM nominee when Who does what also names them PM. Depends on Who does what naming the PMO Lead as PM with an eligibility window (auto-fill is a separate change).

## 4 December 2026 · Weekly report writing

The API queues Tola’s draft and the worker uses OpenRouter. The report keeps its source references, the model and generation receipt. The PMO review still controls release.

## 4 December 2026 · Project handover to Support

On the project Delivery page and handover work item, PMO records the contract route. The PM can confirm Support received the handover after go-live and archive checks. Closure uses the saved outcome. Tracker issues continue through the project’s Excel feed. Local browser evidence is in the [meeting handoff](docs/acceptance/PMO-MEETING-2026-12-02.md).

## 4 December 2026 · Weekly reports and formal bids

The weekly work page can prepare a client report from current project records, take corrections and independent approval, and give the recipient a PowerPoint. The bid page supports discount requests, management counteroffers, fresh reviews of the revised price, and submission of the approved pack. Jira is ready for a test account. These changes are local. [PMO handoff](docs/acceptance/PMO-MEETING-2026-12-02.md)

## 4 December 2026 · PMO meeting and Jira project tracking

New operational registrations accept the original request and require the client, contact, PM, brief and proposed start. The project engineering page can link Jira Cloud, read engineering work by assignee and report dated progress. Private reviewer inputs and client publication remain separate. [PMO meeting answers and outstanding items](docs/acceptance/PMO-MEETING-2026-12-02.md)

## Frontend backend questions · 23 November 2026

The frontend handoff pairs all 224 original screen questions with their answers. API 1.26.0 lets both leads request either leadership report format at any time using the current information across all PSL projects that their role permits. The same release reads back bid loss notes, applies naira bid changes after Finance Lead approval and records the PMO Lead's exact go-live milestone confirmation. [Backend Answers](delivery/connect/backend-answers.md)

All 13 priority questions and five follow-ups have PSL answers. OpenAPI 1.24.0 includes private Assistant images, review-only weekly report notes, the in-app daily alert summary, direct PMO Lead approval on eligible Planning exit, and the known amount and source required for new receipts. The OpenRouter image check used a test response. [Consolidated answers](delivery/connect/backend-answers-2026-11-23.md)

The previous OpenAPI 1.24.0 release reached Railway production and design acceptance at application revision `a766d84b74b7d8ca6ffb4529df4f539022232053`. The production in-app browser returned health `ok`, the deployed contract and `page_retired` for the former login page. The Next.js connection belongs to the frontend developer. [Production contract](https://psl-web-production.up.railway.app/api/v1/openapi.json) · [Test ledger](BUILD-TESTS.md)

## Django page separation

The November cutover moved staff navigation to Next.js. The temporary Django archive and its preview switch were removed on 15 December. The signed Finance inbox and protected downloads remain available through the [staff routes](config/urls.py). See the [frontend handoff](handoffs/nextjs/README.md) and [test ledger](BUILD-TESTS.md).

## Next.js handoff prepared

The [frontend handoff folder](handoffs/nextjs/README.md) includes the OpenAPI 1.26.0 snapshot, the map for all 59 screen groups, the 262-state crosswalk and the six-role access model. The 262 replays keep their original revision and deployment references.

## API state acceptance complete · 22 November 2026

All 262 design states have passing Railway PostgreSQL API replay evidence. The last 16 state assertions passed in the targeted retest after the stale invoice conflict, live accounting, Business Unit and Emergency read fixes. Railway preview web and worker run the verified application revision `8439d321`. Preview health, the Django sign-in form, unauthenticated API denial and the exact OpenAPI 1.22.0 contract passed. HOD policies remain deferred. [State results](docs/design/api-state-replay-results.csv) · [Actual tests](BUILD-TESTS.md)

## Focused API replay retest · 22 November 2026

Railway verified 246 of 262 states. The 16 recorded failures are in stale invoice approval, accounting, Business Unit and Emergency. The current changes restore live accounting activity and remove repeated exact authority and source checks from bounded reporting reads. [Per-state ledger](docs/design/api-state-replay-results.csv)

## Full-inventory API replay checkpoint · 22 November 2026

Railway has verified 177 of 262 states. The replay manifest defines exact assertions for all 262. The latest application changes fix active delegation lookup and expose bid team inputs, invoice source replacement, reviewer recipient comparison and scoped worker activity. The next acceptance batch covers the 85 unverified states on isolated PostgreSQL. [State results](docs/design/api-state-replay-results.csv)

## Individual API state replay · 22 November 2026

Railway verified 87 of 262 named API states. Seven cases need stronger API response evidence and 168 remain pending. The replay plan grows the explicit assertions to 183 states. OpenAPI 1.21.0 adds readback for private personal notification receipts and pending bid dates and supports an unsupported-by-evidence outcome remaining Unknown. [State results](docs/design/api-state-replay-results.csv) · [Actual tests](BUILD-TESTS.md)

## Screen API implementation and Railway acceptance · 22 November 2026

Added the API actions recorded as missing in 41 screen groups. All 59 groups now resolve to mounted operations for the 262-state inventory, with no remaining group-level route gap. The Railway preview serves OpenAPI 1.20.0, with 376 operations across 266 paths, and its Django sign-in and worker polling checks passed. The contract is available on GitHub main. [Contract](contracts/psl-factory.openapi.json) · [Screen map](contracts/factory-api-screen-map.json)

Railway PostgreSQL recorded successful responses for all 186 added operations and 290 operations overall. The original group regression passed 809 of 812 tests, and all three corrected cases passed in the 22-test retest. The final Go-live and Change batch passed 15 tests. The existing 262 scoped Django walkthroughs passed their ledger audit. Fresh API evidence for every individual design state remains open. HOD choices remain deferred. [Actual tests](BUILD-TESTS.md)

## OpenAPI client testing pack and state replay · 22 November 2026

OpenAPI 1.20.0 defines 376 operations on 266 paths. Reviewing exact state evidence surfaced the need for a testing pack receipt, reminder successor and private file operations alongside the existing client testing response. The complete screen map still resolves all 59 groups across 262 states. The latest test ledger records explicitly replayed cases and the broader regression. [Screen map](contracts/factory-api-screen-map.json) · [Actual tests](BUILD-TESTS.md)

## OpenAPI consolidated screen groups · 22 November 2026

OpenAPI 1.19.0 defines 373 operations on 264 paths. The remaining eleven groups have mapped API paths for source queues, information and recovery, work decisions and outputs, Assistant source selection, project journey and registers, Money details, commercial witnesses, client testing and signed-stage links. The route inventory resolves all 59 groups across 262 states. Railway workflow regression and individual API state acceptance have their own evidence in the test ledger. [Screen map](contracts/factory-api-screen-map.json) · [Actual tests](BUILD-TESTS.md)

## OpenAPI Start work evidence, Setup and Planning clarification · 22 November 2026

OpenAPI 1.18.0 defines 356 operations on 250 paths. The screen map covers SCR-04, SCR-13 and SCR-42 with exact authorised intake, Setup drafts and review, and Planning owner clarification. Eleven groups covering 54 states still need API work. The full Railway acceptance across 262 states remains pending. [Screen map](contracts/factory-api-screen-map.json) · [Actual tests](BUILD-TESTS.md)

## OpenAPI business units and incumbent lineage · 22 November 2026

OpenAPI 1.17.0 defines 341 operations on 241 paths. Eleven additions cover private incumbent records, exact observation proof, independent duplicate review and correction, and business-unit intake, review and delivery receipts. The screen map covers SCR-57 and SCR-58 and leaves 14 groups across 84 states with API gaps. The full 262-state Railway API acceptance remains pending. [Screen map](contracts/factory-api-screen-map.json) · [Actual tests](BUILD-TESTS.md)

## OpenAPI bid response, pricing and submission · 22 November 2026

OpenAPI 1.16.0 defines 330 operations on 234 paths. Ten additions expose source-owned requirement answers and outcome comparison, independent pricing adjustments and reviewed Security estimates, and exact private PDF and submission receipts. The screen map covers SCR-26, SCR-27 and SCR-40. Sixteen groups covering 97 design states still need API work. Full Railway API acceptance across all 262 states remains pending. [Screen map](contracts/factory-api-screen-map.json) · [Actual tests](BUILD-TESTS.md)

## OpenAPI issue ownership and controlled change · 22 November 2026

OpenAPI 1.15.0 defines 320 operations on 228 paths. Fourteen additions cover issue capture, team assignment, exact responses and reviewed message receipts, plus Standard and Normal Change intake, assessment, approval, authorized execution evidence, delivery and signed closure. The map covers SCR-30 and SCR-31. Nineteen groups covering 111 states still need API work. Full Railway API acceptance of the 262 design states remains pending. [Screen map](contracts/factory-api-screen-map.json) · [Actual tests](BUILD-TESTS.md)

## OpenAPI forecast and management accounts · 22 November 2026

OpenAPI 1.14.0 defines 306 operations on 220 paths. Eleven additions expose current forecast and actuals records, separate group disclosure, exact uncertain delivery recovery and management-account review, corrected extract and publication receipt. The map covers SCR-53 and SCR-56 and leaves 21 groups across 124 states with API gaps. Full Railway API acceptance of the 262 design states remains pending. [Screen map](contracts/factory-api-screen-map.json) · [Actual tests](BUILD-TESTS.md)

## OpenAPI income schedules, assets and accounting intake · 22 November 2026

OpenAPI 1.13.0 defines 295 operations on 212 paths. Sixteen additions cover duplicate and returned schedule corrections, bounded inventory, reporting adjustment export and receiving review, versioned asset registers and PDF proof, and source import through unit confirmation and mapping. The map covers SCR-54 and SCR-55. Management accounts remains open for corrected file upload and publication, allocation and formula controls. Twenty-three groups covering 142 design states still need API work. The full 262-state Railway API acceptance remains pending. [Screen map](contracts/factory-api-screen-map.json) · [Actual tests](BUILD-TESTS.md)

## OpenAPI policy scopes, impact and exact intake sources · 22 November 2026

OpenAPI 1.12.0 lists 279 operations on 201 paths. Eight new operations cover scope applications, policy reassessment and exact forecast intake. Existing intake options also provide scoped invoice, ordinary change and Emergency sources. Twenty-five groups covering 156 states still need API work. Full acceptance of all 262 states through the API remains pending. [Contract](contracts/psl-factory.openapi.json) · [Screen map](contracts/factory-api-screen-map.json)

## OpenAPI engagement registration and independent costing · 22 November 2026

OpenAPI 1.11.0 lists 271 operations on 196 paths. Nine added operations map SCR-39 and SCR-41, covering engagement source and assigned PM, verified registration and Planning handoff, calculator rule and independent example review, proposed comparisons and scoped calculation readback. The map lists 25 outstanding groups across 156 states. Full API acceptance across all 262 design states remains pending. [Screen map](contracts/factory-api-screen-map.json) · [Actual tests](BUILD-TESTS.md)

## OpenAPI reports and escalation communication · 22 November 2026

OpenAPI 1.10.0 lists 262 operations on 190 paths. Twelve added operations cover weekly client report drafts, returned revisions and original receipts, leadership source coverage and narrative plus separate settings, and escalation requests through reviewed communication. The map covers SCR-25, SCR-51 and SCR-52 and lists 27 outstanding groups across 162 states. The number of OpenAPI operations is a separate measurement from completed acceptance of the 262 design states. [Screen map](contracts/factory-api-screen-map.json) · [Actual tests](BUILD-TESTS.md)

## OpenAPI payment exceptions and Emergency decisions · 22 November 2026

OpenAPI 1.9.0 lists 250 operations on 184 paths. Sixteen additions connect independent payment assessment and release checks, incident intake and Emergency decisions, actual implementation and retrospective evidence, ordinary follow-up and historical authority recovery. The Django and API actions use the same domain services. Thirty groups covering 179 states still have at least one API gap in the map. The 262-state API acceptance run remains pending. [Screen map](contracts/factory-api-screen-map.json) · [Actual tests](BUILD-TESTS.md)

## OpenAPI payment adjustments and cash successors · 22 November 2026

OpenAPI 1.8.0 lists 234 operations on 174 paths. Six new operations cover short-payment decision evidence, corrections, verified cash lineage, and independent review and application. SCR-20 has mapped APIs. Thirty-one groups containing 184 states have at least one remaining group-level API gap. [Screen map](contracts/factory-api-screen-map.json) · [Actual tests](BUILD-TESTS.md)

Railway passed all 11 cash and invoice correction tests and served the exact generated snapshot. The web sign-in and worker queues passed hosted checks. [Actual tests](BUILD-TESTS.md)

## OpenAPI account and staff access · 22 November 2026

OpenAPI 1.7.0 lists 228 operations on 170 paths. Same-origin credential, invitation and recovery commands use the current Django session and verification services. Staff administration includes exact roster and account readback, invitations and renewals, technical profile and delegation review, workspace departure and full deactivation or restoration. The screen map has 32 groups with API gaps across 186 states. [Screen map](contracts/factory-api-screen-map.json) · [Actual tests](BUILD-TESTS.md)

Railway passed all 17 tests in the staff and account suite and served the exact generated contract. The matching worker started and polled its queues. [Actual tests](BUILD-TESTS.md)

## OpenAPI payroll recovery, reminder settings and release closeout · 22 November 2026

OpenAPI 1.6.0 lists 202 operations on 152 paths. Twelve additional operations and extended commands cover versioned payroll import replacement, same-staff identity checks and HR correction, the original receipt after withdrawal and protected restart. Reminder delivery settings and Go-live response settings can be drafted and reviewed separately. Independently started stability work accepts an observed release and the exact PM and client signatures. The screen map records 35 groups covering 198 states with remaining API actions. [Screen map](contracts/factory-api-screen-map.json) · [Actual tests](BUILD-TESTS.md)

## OpenAPI HR handoffs and payroll questions · 22 November 2026

OpenAPI 1.5.0 covers 190 operations on 145 paths. The twelve additions cover Finance needs, reviewed HR disclosures, exact private export capture and readback, corrections and recipient receipts, and HR questions on aggregate payroll. The API and Django share source checks and current human authority. The 41 screen groups with outstanding API actions cover 223 states. [Contract](contracts/psl-factory.openapi.json) · [Screen map](contracts/factory-api-screen-map.json)

Railway design acceptance serves the generated contract. The 1.4.0 and 1.5.0 test batches recorded successful responses for all 49 operations added in this build session. The prior Django browser ledger still records 262 scoped journeys. Full API acceptance of all 262 states is pending. [Actual tests](BUILD-TESTS.md)

## OpenAPI Delivery and restricted payroll · 22 November 2026

OpenAPI 1.4.0 covers 178 operations on 137 paths. The 37 added operations connect Planning sources and approvals, release readiness, Go-live replies and milestone mapping, stability observations, archive receipts, Support replies, corrected closure and restricted payroll imports and working rows. Setup exposes business appointment drafts and policy lifecycle actions. Received bids expose an exact original receipt with an authenticated download. Existing Django forms and API routes use the same workflow services. [Contract](contracts/psl-factory.openapi.json) · [Actual tests](BUILD-TESTS.md)

Seven further groups have their mapped JSON actions. The 42 remaining groups include 224 states with at least one group-level gap. Continue with the gaps in the screen map. HOD choices on live values, authority and destinations remain deferred. [Screen map](contracts/factory-api-screen-map.json) · [Backlog](BUILD-BACKLOG.json)

Railway design acceptance serves the exact 1.4.0 contract. Isolated PostgreSQL checks recorded successful API responses for all 37 additions across the tested journeys. The prior 262-state Django walkthrough ledger passed its inventory audit. End-to-end API acceptance for the entire inventory is still pending. [Actual tests](BUILD-TESTS.md)

## OpenAPI project records and recovery · 22 November 2026

OpenAPI 1.3.0 adds 26 operations for authorised source selection, private minutes upload and receipts, meeting and retrospective records, project commitments, client legal identity and organisation links, controlled report revisions and release receipts, opaque work access requests and invoice evidence and draft-stop recovery. The Django and JSON paths share their authority, source and revision checks. No migration is required. [Contract](contracts/psl-factory.openapi.json) · [Test ledger](BUILD-TESTS.md)

The API has 141 operations on 111 paths. Four further groups, representing six design states, now have the mapped JSON actions. The remaining 49 groups cover 250 states and retain at least one Django action. Continue specialist decision and recovery packets, remaining intake sources, private payroll, Finance imports and reporting, and staff and policy commands. This checkpoint has its own PostgreSQL evidence. HOD-owned values, appointments and real delivery destinations are deferred. [Screen map](contracts/factory-api-screen-map.json) · [Handoff](HANDOFF.md)

Railway design acceptance serves the OpenAPI 1.3.0 snapshot from application revision `1d180859`. Health and sign-in passed, and the signed-out API required authentication. [Hosted contract](https://psl-design-web-design-acceptance.up.railway.app/api/v1/openapi.json)

## Frontend API cutover increment · 22 November 2026

OpenAPI 1.2.0 adds 42 registered operations and updates 37 screen groups. The added paths cover project actions, milestones, signed change links, bid assignment, portal receipts, bid follow-up, templates, client contact history, payments and bank receipts, reminders, receivables and Finance close, rules and delegation drafts, invoice comments, 17 typed workflow source corrections, Planning exit decisions, Go-live sign-off and Support receipt. The same Django services own permissions, versions and operational effects. [Frontend handoff](docs/design/frontend-api.md) · [Screen map](contracts/factory-api-screen-map.json)

The map retains remaining JSON work for 53 groups across 256 states. Major engineering gaps include source pickers, specialist decision packets and recovery commands, detailed payroll and Finance work, account administration and policy authoring. HOD decisions on values, approvers and live destinations are deferred. [Build backlog](BUILD-BACKLOG.json)

The local PostgreSQL runs observed a schema-valid success for all 42 added operations. All 3,629 frontend tests passed. The worker now polls upload and Assistant queues separately from effects and workflow progression. [Test ledger](BUILD-TESTS.md)

Railway design acceptance serves the matching OpenAPI 1.2.0 contract. The web health and sign-in routes returned 200, and the unauthenticated session API returned 401. The updated worker started the separate pollers. [Hosted OpenAPI](https://psl-design-web-design-acceptance.up.railway.app/api/v1/openapi.json)

## Live frontend API contract · 22 November 2026

OpenAPI 1.1.1 describes the 73 registered JSON operations across 63 paths. The versioned snapshot matches the Django registry and generates TypeScript types. Start work now supplies its submission URL and a scoped project picker with the current revision. Multipart fields, HTTP errors and path constraints have explicit contracts. The received-bid contract preserves the existing Django form and its original-document replay. [OpenAPI snapshot](contracts/psl-factory.openapi.json) · [Frontend handoff](docs/design/frontend-api.md)

Railway serves the exact OpenAPI 1.1.1 snapshot on `main` and passed the final 25-test PostgreSQL suite. The inventory maps 262 design states in 59 groups and all 108 release processes. The map records native Django steps in 57 groups. Source selection, exact domain approvals and recovery, detailed Finance and payroll operations, and staff and policy setup still need additional JSON coverage for a full frontend replacement. HOD decisions remain deferred. [Hosted schema](https://psl-design-web-design-acceptance.up.railway.app/api/v1/openapi.json) · [Screen map](contracts/factory-api-screen-map.json) · [Actual checks](BUILD-TESTS.md)

## Management workspace access · 22 November 2026

PMO Lead, Finance Lead, CEO and CTO can open every project workspace in their organisation. The department leads can use their existing preparation permissions across those projects. **Projects**, **Find a process** and **Department handoffs** share that scope. If a source action requires separate permission, the guide still opens the workspace and its tracking view. Team, approval and protected-source checks continue to apply. [Role operating model](guide/11-FULL-PRODUCT.md#role-based-work-and-supervision)

Railway design acceptance serves `3b798055` on web deployment `5638b51c-c360-4153-ab1b-5bbd3c08d7cb` and worker deployment `c5ddd5df-1c15-4005-902a-e9d730127c3f`. All 22 Railway PostgreSQL tests passed. No schema migration was required. [Actual checks](BUILD-TESTS.md)

## Automatic process navigation · 22 November 2026

Start work → **Find a process** now explains exactly which action or source receipt starts each of the 63 automatic processes. Each entry links to its native action and to the project’s **Department handoffs** filtered to that process. The 108-entry catalogue, the 25 Start work types and the separately delegated received-bid intake all remain available under their existing access rules. The API exposes the same guide and filter. [Frontend contract](docs/design/frontend-api.md#pmo-and-finance-process-access)

Railway design acceptance serves revision `810d1f27` on web deployment `b58453d5-09ab-437e-856e-2c251fe866fe`. The matching isolated Railway suite passed all 18 tests and verified all 63 routes across 22 real action screens and all six roles’ access to the 108-entry directory. Tracking checked a populated project with two automatic handoffs and a reader from the other department. Operational source access, reviewer appointments and decision policies still follow the existing authority settings. [Acceptance site](https://psl-design-web-design-acceptance.up.railway.app/factory/start/?directory=1#process-directory) · [Actual checks](BUILD-TESTS.md)

## OpenRouter coordinator · 22 November 2026

The coordinator now orders the required specialists and can focus their reading on exact, permitted lines. It checks the team’s private reports and routes supported citations or questions to the native workflow. The retired planner’s original receipts remain available for historical reconciliation. Railway design acceptance runs `8346a89c` and verified the complete loop with Tola, Chidi and Zainab using DeepSeek V4.1 Flash, independent test decision principals and the original receiving records. [Coordinator contract](docs/design/coordinator-specialists.md) · [Test ledger](BUILD-TESTS.md)

## Six-role release checks · 22 November 2026

Start work and the JSON API share one 108-process directory. Railway verified the actual records via both interfaces for six roles, including separate PMO and Finance member accounts. Of the 108, 63 were tested at their native receiving record, 25 at an observed process dispatch, 19 at intake and one at the investigation. Twenty-six sampled records required a separate appointment or private-source permission. [Process and role results](docs/design/role-process-acceptance.md)

Design acceptance runs application revision `6569e316` on web deployment `16a25723-3080-46f2-b306-3fc266743279` and worker deployment `2fc2f226-3547-42de-8a31-592a24a11ce8`. Both reported success. The worker started two background source readers. The preceding rollout applied migration `workflows.0101`. The final web service returned HTTP 200 for health, sign-in and its API schema, which includes all seven new directory, bid and handoff operations. The protected endpoints returned HTTP 401 before sign-in. All eight specialists exercised real OpenRouter and private storage on synthetic data. Two returned supported findings on the source-bound trial-balance check, while the remaining gap reached its named reviewer before approval and mapping. [Acceptance site](https://psl-design-web-design-acceptance.up.railway.app/) · [Specialist receipts](docs/design/specialist-role-acceptance.md)

## Native department handoffs · 21 November 2026

The remaining 34 PMO and 29 Finance processes now enter O01 from their own department records. Each produces a versioned source reading, an assigned specialist packet and a link to the actual downstream record. The 25 staff-facing Start work types remain the entry points for the original 45 IDs. The internal department-handoff definition covers the other 63. The process catalogue retains all 14 deferred BaaS IDs. Operational disclosure, named reviewers and business authority remain project decisions. [Routing book](docs/design/specialist-process-routes.md)

Railway synthetic acceptance reached all 63 downstream records with the domain commands, human decisions and PostgreSQL receipt guards active. Two additional synthetic flows used OpenRouter and private storage end to end, for department approval routing and an HR-authorised Finance handoff. Missing specialist reports hold the affected handoff. The per-process evidence identifies the receiving record for each ID. [Receipt ledger](docs/design/native-department-receipts.md) · [Test runs and recovery](BUILD-TESTS.md)

## Earlier checkpoint — embedded specialist coordination · 21 November 2026

The routing book defines the trigger, inputs, specialist responsibilities, domain controls, owner decisions and expected outputs for all 122 source processes. Within the release, 25 native Start work types bind 45 distinct process IDs directly or through an exact native investigation. The other 63 release IDs have documented assignments. Their individual O01 bindings still need engineering and acceptance. The 14 BaaS IDs remain deferred. [Per-process routing](docs/design/specialist-process-routes.md)

Start work requests background progression. O01 retains a separate task for each permitted specialist and source, combines their cited results and records which native action received the packet. Open findings reach the designated information reviewer on the work item. Native approvals and external receipts remain separately required. Department assistants can retrieve eligible source excerpts and verified native outcomes under current access. [Execution design](docs/design/coordinator-specialists.md)

## Staff alerts · 21 November 2026

Staff can find their alerts under the bell or on the Alerts page. Railway has no real email or WhatsApp destinations configured for staff alerts. PSL deferred connecting both channels.

## Talking to an assistant · 21 November 2026

In a conversation with a message box, staff can dictate on a supported device, stop, edit the words, and press Send. The browser handles the audio locally. A browser that lacks local speech recognition offers typing. [Browser checks](docs/design/assistant-dictation-checks-2026-11-21.md)

## Staff names and employment · 21 November 2026

PSL chose the live HR system as Zainab’s source for checking staff names and employment dates. Both checks are on hold until it is connected.

## Finance document review · 21 November 2026

Finance can upload a PDF, spreadsheet, Word or text file from its project records. Chidi proposes the figures, units and source locations. A Finance member or Finance lead reviews the original and approves or returns the file. Approved figures become available to Chidi and can be submitted to management accounts. [Checks](docs/design/finance-document-checks-2026-11-21.md)

## Payroll totals in Zainab · 21 November 2026

A named recipient who acknowledges a current report can ask Zainab for both the overall staff cost and every published business-unit amount. The answer links to that exact report. A person on the same Finance team who did not receive it cannot open the link. [Browser checks](docs/design/payroll-chat-checks-2026-11-21.md)

## Original bids and client conversations · 21 November 2026

The bid owner can record a client conversation and choose who can use the original bid. Other PMO teams can open a public bid and ask Tola about it from their own workspace. Switching back to Private closes the shared link and hides earlier replies that relied on it. [Browser checks](docs/design/bid-sharing-checks-2026-11-21.md)

## Department assistants · 21 November 2026

Tola, Chidi and Zainab use the signed-in person's role. PMO and Finance heads can open one conversation for their whole department or choose a project. Project staff see just their assigned projects. Staff using the new roles can read departmental records on incoming projects without an individual project approval. The database enforces one PMO head per organisation. HR's live connection is pending. [Browser checks and test scope](docs/design/department-role-checks-2026-11-21.md)

## My work and role headings · 21 November 2026

The existing My work page is the signed-in workspace for every staff role. It shows the person's role as its heading. Team invitation and staff administration links sit beside the heading, and scoped assignments and decisions use the workspace's existing work views. The former Role dashboard address redirects to My work. Existing workspace access, decision authority and team invitation rules govern the actions shown.

## Frontend handoff repairs · 21 November 2026

The separate frontend now opens the signed-in work desk, pages through authorised records and displays Finance decisions with their evidence. The two clients share the same desk. Source selection, specialist reviews and complex intakes open their existing factory forms. The screen map correctly assigns the weekly update to SCR-25 and Planning to SCR-42. The new document review and replacement template operations call the existing document services.

The original handoff added four project settings under **Business rule settings → Project data permissions and Finance units**. PSL’s subsequent decisions appear above. The older, direct trial-balance import still supports source-specific conversion rules. [Checks and screenshots](docs/design/frontend-handoff-review-2026-11-21.md)

## Shared factory navigation for role accounts · 21 November 2026

All signed-in staff use the standard factory shell and see the complete Start work catalogue. Workspace and record checks determine which projects and actions they can actually use. Staff keep their own assignments, and leads see the native work started by current people in their exact team and workspace. Django and the API use the same scope. Lead access to private file drafts is limited to the actor's own uploads and human review of the pinned output. Native decision and external effect permissions still govern approvals and release.

This change uses the existing test workspace and accounts. No policy values or nominations were added. The current Railway check is recorded in the test ledger and handoff.

Current release108 PMO/Finance IDs; preserve122 IDs/13 families and existing14 BaaS IDs/behaviour. HOD people/policies deferred. No main merge.

## Current implementation and verification

The Railway test site has a clean **PSL Role Testing** workspace with three active accounts. Admin lands on staff and team management. PMO Lead and Finance Lead land on their own team dashboards. All three public sign-ins and five focused PostgreSQL checks passed. The former test database and 42 private test uploads were removed after verifying the new site. The new workspace starts without work or business policy appointments. [Current handoff](HANDOFF.md#clean-railway-role-testing--21-november-2026).

The Railway staff application requires a workspace role for new accounts. Current PMO, Finance, HR and Admin team leads invite members of their own team from the role dashboard. Delegated Admins set up teams and appoint their leads and standalone CEO and CTO roles. Team lead authority is checked again at acceptance. Older access-only links need a role invitation before account setup. Scoped-only staff appear in the authorised roster and person details. The expanded run and fixture retest verified 60 distinct PostgreSQL checks. The web and worker are active, and Codex checked the live account setup, Staff and invitation contract. Existing grants, admissions and HOD decisions remain subject to their own reviewed paths.

Existing staff can move to a team or standalone scope through an Admin review. The move shows the permissions removed and the open actions carried forward. It preserves the person’s account, action ownership, history and separately authorised workspaces. Active work handovers and claimed decisions must be resolved first. Role dashboards now expose assigned native decisions and link authorised specialist desks. The Railway PostgreSQL batch and targeted rerun verified 21 distinct checks, including separate publication and sign-off, with both preservation probes passing. The preview web applied the three identity migrations and the matching worker is active. Codex checked health, Staff, the role dashboard, the Payment exceptions link and the live API. See [handoff](HANDOFF.md) and the [frontend API](docs/design/frontend-api.md#primary-roles).

Setup lists six built-in primary roles, including HR. An Admin with current staff delegation can review and confirm a workspace role assignment or add a workspace role. The HR project tab and its API bring together the HR-to-Finance handoff, staff matching corrections, staff-cost questions and Zainab where available. The HR role grants handoff access for the assigned workspace. Private records and decisions require the existing policies and permissions. [Role setup and API](docs/design/frontend-api.md#primary-roles).

The Railway preview is serving this increment. All 69 isolated PostgreSQL tests and both preservation probes passed. Codex verified the six-role catalogue, the HR tab, the equivalent API links and the handoff, staff-cost questions and Zainab pages. Owner decisions still cover who authorises disclosure, who answers corrections and questions, and which source fields and recipients each purpose permits.

The initial [role-based team model](guide/11-FULL-PRODUCT.md#role-based-work-and-supervision) checkpoint introduced scoped invitations, six role dashboards and exact ownership checks for native action work. Leads see their team’s actions and decision status. Its initial role desk supported controlled documents, Finance schedules and HR corrections. All 89 focused PostgreSQL tests passed. Codex verified the live dashboard and API with the existing trial session.

The versioned Django contract covers 61 operations across 52 paths, with typed intake for the 25 current factory work definitions and an audited cutover map for all 262 design states. API and Django share native workflow services. The map identifies the remaining domain details and commands served by Django forms. [Frontend API](docs/design/frontend-api.md).

**262 of 262 scoped design walkthroughs complete.** Codex in-app browser acceptance used synthetic data and scoped accounts on Railway. The final bid pack Return on work 239 preserved its original rationale alongside the exact draft and document version. The returned pack had no submission or receipt. Candidate 292 passed all five focused commercial PostgreSQL tests and both preservation probes. Matching web and worker are healthy, with no new migrations. [State ledger](docs/design/screen-state-acceptance.md).

The 233 Railway preview wakes the existing background request after human minutes confirmation. All 48 grouped PostgreSQL tests and both preservation probes passed. Web and worker are healthy. Work 177 verified the exact private client test pack, independently checked delivery and removed the due reminder after the fictional client replied. Work 176 reached verified internal minutes version 113 with the action's owner and deadline still unknown. Work 178 exercised valid, missing and unsupported notes at phone width. Identity `0011`, Finance `0082` and Project `0074` remain applied and immutable.

Implementation and acceptance now run in [workflow batches](docs/design/batch-acceptance.md). Candidate 201 finished all 487 PostgreSQL tests across 36 modules in 7,478.882 seconds. The final result was four failures, three errors and exit 1. The seven traces cover the bid form, Standard Change fixture authority, invoice test setup and database scope, and the fixed-asset linked-note authority check.

Candidate 202 groups the corrections, release and archive progress, in-page handling of unsaved edits, exact bid costing, Finance progress and same-file unit confirmation. All seven baseline failures passed their focused reruns. Candidate 203 completed 518 tests with 517 passes and one returned forecast disclosure error. Candidate 204 passed its three Finance tests and 30 project tests, including the returned forecast, accounting queue, change closure and escalation authority. One older escalation test still expected the old heading. Candidate 205 corrects that assertion and adds the missing private opening-source readback. Bid costing adjustments, Security estimate dispatch and additional source scales remain engineering. Authority, limits, routes and unit conversion remain owner choices.

The grouped 205 PostgreSQL regression passed all 520 tests. Candidate 206 passed all four Finance tests and found three Project test setup errors. Candidate 207 corrected them together and passed all ten Project tests and both original receipt probes. The 208 PostgreSQL regression verified that preparation finds the original sample after a second native report was created in its workspace.

Railway 236 passed 20 grouped PostgreSQL tests and both original preservation probes. It separates the customer's expected decision date from the internal follow-up and wakes the existing Finance schedule or Business Unit worker after reviewed source changes. Schedule verification now accepts exact supplied input without an optional override. The 237 group adds schedule history privacy, precise reminder times, staff access and explicit minutes submission for review. [Actual test evidence](BUILD-TESTS.md).

The final grouped Trial session verified both invoice reviews, corrected Accounting source, Payroll replacement receipt and staff match Return, corrected project closure, both asset schedules and the bid pack Return rationale. The last asset and staff-match actions ran at desktop width after the in-app phone viewport control timed out. Device widths are recorded in the state ledger.

Candidate 287b passed 25 PostgreSQL checks and applied core 0008 and Finance 0086. Candidate 288 passed 13 for private bank receipt, independent costing examples and exact Emergency decision. Candidate 289 had two isolated fixture errors and hosted only its checked 25-file subset. Candidate 290 corrected both fixtures and passed all 131 PostgreSQL tests and both preservation probes. Railway applied Finance 0087. All five guarded setup commands passed. Actual owner, route and financial values remain deferred.

Candidate 291 completed the Project and Commercial groups with one fixture error each. The broad Finance tail was replaced after half an hour. Candidate 291b hosted the checked sign-in, invitation and bid paths. Candidate 291c passed eight PostgreSQL tests and both preservation probes and is hosted. Both guarded Payroll samples passed. The separately admitted preparer completed the corrections. Trial completed the independent decisions and receipt without another sign-in.

Verified 274 is running on the isolated web preview and applied additive core 0006. Seven PostgreSQL cases and both preservation probes passed for role-aware usage controls, client billing identity and the next leadership and cash specimens. The project directory is being checked separately after 273 returned Unknown on one bounded review count. The Finance corrections and Go-live evidence in the preparer’s queue remain assigned to that account. Live owner choices remain deferred. [Actual test evidence](BUILD-TESTS.md).

In the signed-agreement browser journey, sample case11f14978 retained the exact receipt and private Word proof. It refused future response time and adoption before both signatures were checked. The model cited the original sample file, a human reviewed the draft, and separate human signature checks preceded adoption and the Finance intake receipt. Desktop and phone checks passed. The revised-agreement branch, historical recovery and browser correction cases stay open.

The previously pushed recovery and agent handoffs are recorded in checkpoint 02bee295. See BUILD-TESTS.md for the PostgreSQL and browser results.

All eight file agents have explicit original-uploader recovery with current account/source checks, exact stopped-attempt pin, reason and acknowledgement of an unknown earlier provider result. Fresh claims/matching settlement fence stale workers; late replies stay interrupted, old workers cannot reserve new work, reviewed evidence cannot reset. Bounded readable history and automatic progress preserve unsaved edits. Native human-reviewed output still needs its separate downstream business controls.

18614PGPASS/25.963s;18718PASS/65.263s.18921PASS/26.131s but later fixture failed/final1;190 corrected only the isolated fixture assumption, passed2/1.168s/migration/fixture/final0 on identical app runtime.188’s fixture failure is also retained.1914PASS/23.011s/provenance/final0. External failures are mocked in automated tests; native services/DB/concurrency are real.

Actual browser: initial A02 outage explicitly simulated in additive fixture; human recovery→real DeepSeek Flash attempt2→human-edited evidence2089→current validation source3. A08 draft arrived automatically, typed quality edits survived while A04 ran, evidence2090→quality package2. A04 evidence2091 correctly held without initial intake; after the label correction, actual A01job25/evidence2092→intake21 then A04job24→Planning2094 succeeded. Native Planning showed all five carried questions unresolved with unknown sources/stakeholders. Original source/model/human edits remain. Desktop/phone fit, screenshots inspected, viewport reset/CUA complete. No business authority bypassed.

Client ordinary testing is complete for its synthetic scope: exact target224 and approved/changes/rejected/workaround responses225–228, private proof/real A07 advice/fresh human review, immutable corrections/history and reason-required delivery successor. Work119 waits for independent GLPI approvals. No release, go-live, milestone, invoice or payment inferred. Active SAMPLE1045 unchanged by undecided draftversion2.

Agents0012/0013, pmo0070–0072 and Finance0080/0081 are applied in testDB and preview, immutable. Preserve all prior migrations, especially identity0006–0010/pmo0064–0069. Never reset test_design_archive_20261117 or older synthetic/source clocks.

## Broader product and pilot work

The design inventory has zero open functional walkthroughs. Separate follow-up includes aggregate-only Payroll access through the Assistant, authorised HR source extensions, reviewed reuse of past winning bid answers and further simplification of supporting Planning forms. Live private-file model access and provider delivery need approved source and destination contracts. Track infrastructure readiness and wider role and device coverage separately in the [backlog](BUILD-BACKLOG.json).

## Owner decisions and external evidence

Actual owners/admin scopes/login profiles, audiences, calendars, financial oracles/rules, thresholds, requiredness and permitted source/disclosure contracts await HOD answers. Live integration/destination evidence is separate. Missing configuration holds only dependent operations; these choices do not excuse remaining engineering.

[HANDOFF.md](HANDOFF.md) has exact restart steps/records. [BUILD-TESTS.md](BUILD-TESTS.md) keeps actual passes, failures and mock/live distinctions. Earlier state is preserved byte-for-byte in [the before192 archive](docs/build-history/BUILD-STATE-2026-11-19-before-192-agent-forms.md).

## 5 December 2026 · The assigner waits on the bid costing work
Works: the PMO Lead who assigned a received bid also sees the PM's open costing work (`commercial/v1`, key `bid-work:`) in My work, Waiting on others, and the tab count includes it. The assigner is the actor of the latest assignment on the bid (`with_bid_assigner`, `bid_work_waits` in `apps/workflows/factory_views.py`; used by the Django queue and the API queue and counts). It is not shown to the PM (theirs is Needs me), to a lead who took the bid themselves, once the work is verified or cancelled, or to someone who can no longer read it (the shared work scope). API shape unchanged (stays 1.54.0); no migration.

## 6 December 2026 · Costing rule and Pre-sale decisions are the organisation's

Both Setup tabs open the organisation's home workspace with no workspace to choose. A pre-sale version put in force reaches existing and new projects without a separate step.

## 6 December 2026 · Projects follow the organisation's new costing rule

When the organisation puts a new costing rule version in use (Setup, Costing rule, "Use for the organisation"), every project that has not priced work yet moves onto it at once, through the organisation's set-up account, with the organisation's change recorded as the decision. A project that has priced work (a costing calculation, costing evidence, a rate request, a proposed rule version or a signed SOW) keeps its earlier rule and figures; its "Rates on this project" says "PSL's costing rule changed on <date>; this project still uses the earlier rule." New projects start on the current rule as before. `manage.py follow_organisation_costing_rule --tenant psl [--apply]` does the same for existing data. Not built: a guided step to move a priced project onto the new rule (see HANDOFF).

## 6 December 2026 · Replace the bid document
Anchoria and Bvndle App were logged with the wrong file. On their Costing work page the PM (Camala, Gato) and the PMO Lead now have "Replace the bid document": file (Word or PDF, 5 MB), reason, deadline (kept unless changed). The new file becomes the bid's current document (Tola reads it from then on); the old one stays in the bid's history. The same PM, the same costing work and the assigner's waiting view carry on. Only before the bid response is started. Engineering: the assignment is copied to the new intake (same PM, role, authority and assigner; the note says it was carried forward, by whom and why), team inputs and source context are copied, and `bound_attachment` accepts a replacement added by someone without the intake action.

## 7 December 2026 · Costing rule in daily rates
PSL's costing rule is set in daily rates: one row per role with its daily rate, the three margins and a 10% contingency on the team cost. The sample check (Developer 10 days, QA Tester 5 days) works itself out from the saved rule with the costing calculator. Any change makes a new draft and clears both confirmations; the PMO Lead and Finance (or Administration) change it; the PMO Lead confirms, then Finance (two different people); either confirmer or Administration then uses it for PSL and unpriced projects follow it. Nothing is uploaded: the confirmations are the record. A card saved before in monthly rates shows as daily rates (to the kobo, as its rule already had them) and keeps working unchanged. To confirm with PSL: the two-people rule and who presses Use for PSL.

## 10 December 2026 · Station pages for L08 Minutes (API 1.102.0, migration pmo 0111)

Minutes now look and work like their boards, desktop and phone, on the shared station page (`frontend/src/features/minutes/`). Five stations; Decisions & actions holds Tola's suggestions (edit by clicking in, × to remove, Put back, floating Changed tag) and the confirm; "Who was there" (Meeting station, and shown at the confirm) now includes the project's client contacts. Review has Download PDF (print-ready, no server PDF). Not built, shown as PSL to confirm: draft wording edits, per-person send/copy/skip, subject and covering note, Email/WhatsApp choice. Mock: `frontend/mock/minutes-live.mjs` (work 5601 to 5608). Local Django tests and the visual check were skipped by instruction; CI runs the backend suite.
