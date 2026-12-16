# Chidi Finance workflow coverage

Source review at cebe7a438. This is a checklist for live verification. No row certifies a successful production run. The historical names come from reference/08-agent-architecture/process-agent-assignments.json. Current entry points come from apps/workflows/factory_processes.py and process_triggers.py.

## Acceptance by outcome

The signed-in Finance Lead sees six choices on Start work. Start with a business question. Follow the resulting evidence through review, independent decisions and receipt. An incomplete download verifies only a private draft. Process numbers below are audit references.

| Goal | What must join | Condition to verify |
| --- | --- | --- |
| Close the month | Ledger and trial balance, adjustments, mapping, notes, assets, schedules, performance and budget (F01–13), earned work (F33) | Reconcile dated sales, pay, expenses, position, cash and budget. Check the approved workbook. QuickBooks access alone cannot confirm manual evidence. |
| Explain unit results | Company controls, revenue, direct and shared costs, payroll, headcount, allocation, performance, scope changes (F14–27), HR disclosure (F35), attribution (F44) | Reconcile totals and review the allocation basis. HR starts restricted payroll work. Reopening history is conditional. |
| Find outstanding debt | Invoices, opening debt, applied cash, reversals, tax and ledger control (F02, F30, F32) | Reconcile at the requested cutoff. Check the register before linking records. |
| Plan next month's cash | Verified receipts and obligations, bank availability, assumptions, priorities and approvals (F32, F36–43) | Follow a reviewed scenario to the intended audience. Check actuals, carry-forward and delivery receipts separately. |
| Bill a client | Agreement, term coverage, accepted usage or completed milestone, pricing and preparation (F28–31, F33–34, F45) | Match a single eligible basis, independently review, then verify issue and delivery separately. Recognition and billing are distinct. |
| Verify a payment | Issued invoice, bank proof, verification and allocation (F30, F32), then optional forecast matching (F41) | Check remaining debt and exact allocation. A payment report alone cannot settle the invoice. |

The 16 line-bound processes share eight native definitions including payroll. Another 29 use a source event. The release deliberately suppresses hidden Finance reviews in native_stations.no_handoff_processes. Look for the domain record and visible decision. A missing background review row alone is expected. The template generator consumes versioned inputs. Generating a workbook does not execute all the upstream workflows or turn missing records into verified facts.

## December execution checks

Use the original process numbers to inspect the handoff in context. An empty list means no eligible match was found in the checked window. Approval, source ownership and receipt requirements still apply.

| Process | Current Chidi entry point | Railway coverage |
| --- | --- | --- |
| F04 | Capture a reporting adjustment | chat_finance_adjustments |
| F10, F24–26 | Build BU comparison | chat_performance |
| F11 | Capture budget version, Review budget version, Seal monthly output | chat_budget |
| F16–18, F21, F44 | Show my payroll work or Show BU stations | chat_finance_stations |
| F19–20 | Allocate staff costs by headcount or Prepare shared-service allocation | chat_allocations |
| F27 | Request restatement | chat_restatements |
| F28 | Client usage intake | chat_usage |
| F31, F45 | Show contract register | chat_contract_terms |
| F33 | Show progress packets | chat_progress |
| F35 | Request HR disclosure | chat_hr_disclosures |
| F36–38, F42 | Capture forecast scenario or Roll forward forecast | chat_scenarios |
| F39–41, F43 | Show forecast runs, then open a work number | chat_forecast_actuals, chat_forecast_publication |

The production Finance Lead walkthrough reached the private November draft, copied its contents and downloaded the file. The accounting checks agreed but six inputs remained outstanding. Neither the private company draft nor the BU draft is a signed report. No postings, invoice issues, external publications or live HR disclosures were performed. Missing forecast runs and sealed periods require source preparation before real review.

## How to read the checklist

- Trace the business outcome first. Use the directory only to diagnose an unexpected stop. Check the source, scope, outstanding decision and evidence for the output. See chat_processes.py and tests/test_chat_processes.py for the guide and existing event paths. A guide creates no source.
- Routes ending in /v1 group 16 IDs into eight lines. Thirteen IDs share seven chat starts through chat_processes.line_request and chat_line_inputs. The payroll line needs HR intake. A line start can serve several IDs. Check each output independently.
- For the other 29 IDs, the route names the native source that triggers work. The checklist describes the operation to verify. A row listing only processes has guide or tracking coverage identified in this review. Direct chat creation of that source still needs evidence. Related station actions, data reads and management report exports alone cannot establish completion.
- Test entries are suffixes of tests/test_chat_<suffix>.py. They identify related suites to inspect, sometimes only for a prerequisite. In particular finance_stations covers a source review and a reminder. For native coordinator checks see tests/test_finance_coordinator_accounts.py and tests/test_finance_coordinator_operations.py.

| ID | Historical process | Native route | Chat action or missing proof | Related test suffixes |
| --- | --- | --- | --- | --- |
| F01 | Individual transaction posting in QuickBooks | finance-ledger/v1 | Record ledger evidence. Check any actual QuickBooks posting separately. | lines, ledger_sales |
| F02 | Trial-balance extraction from QuickBooks | finance_analysis | Upload a trial balance and record extraction context. Verify the exact source event. | accounting |
| F03 | Trial-balance lookup alignment in management-account workbook | finance-accounts/v1 | Start accounting preparation and verify the selected source and mapping. | accounting, finance_desk |
| F04 | Trial-balance adjustments movement and total check | finance_analysis | Capture an adjustment against the trial balance. Selecting existing adjustments leaves this step open. | processes |
| F05 | Notes aggregation for income cost and expenses | finance_analysis | Calculate configured metrics containing income, cost or expense notes. | processes |
| F06 | Cash and other-asset note aggregation and scaling | finance_analysis | Calculate configured asset notes and check scale. | processes |
| F07 | Property plant equipment and depreciation schedule | finance-ppe/v1 | Start a fixed asset schedule against an existing register and assign review. | lines, finance_desk |
| F08 | Liability note aggregation and sign reversal | finance_analysis | Calculate configured liability notes and check signs. | processes |
| F09 | Balance-sheet construction and equity linkage | finance-accounts/v1 | Start accounting preparation and verify equity linkage in the result. | accounting |
| F10 | Income-statement actuals and comparison presentation | finance_performance | Build a period comparison with income statement actuals and budget. | processes |
| F11 | Manual management-account budget import and monthly update | finance_performance | Capture a specific budget version with evidence. Check the saved version after upload. | processes |
| F12 | Detailed income breakdown and manual supplemental adjustments | finance-schedules/v1 | Prepare an income schedule and assign review. Check any supplemental adjustment separately. | lines, finance_desk |
| F13 | Other management-account workbook schedules | finance-schedules/v1 | Prepare an inventory schedule and verify the selected schedule type. | lines, finance_desk |
| F14 | BU revenue classification from management accounts | finance_analysis | Build a BU allocation preview containing direct or pooled revenue. | processes |
| F15 | BU cost-of-sales and direct cost attribution | finance_analysis | Build a BU allocation preview containing direct costs. | processes |
| F16 | Combine two payroll inputs into a finance working sheet | finance-payroll/v1 | HR supplies payroll. Inspect existing work and hand over combined files. | finance_stations |
| F17 | Match payroll to HR staff and BU membership | finance-payroll/v1 | Match HR staff and BU membership on existing work. | finance_stations |
| F18 | Filter BU staff costs and manually bring totals into BU report | finance-payroll/v1 | Review staff costs and verify the aggregate handoff on existing work. | finance_stations |
| F19 | Allocate other staff costs by headcount | finance_analysis | Build a pooled staff allocation using the configured headcount basis. | processes |
| F20 | Standard shared-service staff allocation | bu | Allocate standard staff costs with exact pool exclusions. | finance_stations |
| F21 | Individual executive and exceptional shared-service allocation | finance-bu/v1 | Review BU inputs using a staff match and exception rules. Check the exceptional split. | finance_stations, lines |
| F22 | Operating-expense sharing across BUs | finance-accounts/v1 | Start accounting preparation and check expense allocation in the result. | accounting |
| F23 | Monthly BU totals and comparison with management accounts | finance-accounts/v1 | Start accounting preparation and reconcile the monthly BU totals. | accounting |
| F24 | BU year-to-date aggregation | finance_performance | Build a period comparison with monthly BU actuals. Check YTD output. | processes |
| F25 | BU year-to-date budget linkage and prorating | finance_performance | Build a BU comparison against the exact budget version. | processes |
| F26 | BU performance metrics and bar-chart presentation | finance_performance | Build a comparison containing BU chart rows. | processes |
| F27 | Business-unit reporting scope change and historical rework | finance_performance | Request evidenced replacement for a prior period and revised formula run. A scope draft alone is insufficient. | processes |
| F28 | BaaS monthly client-usage report handoff | finance_usage_intake | Receive actual usage with delivery controls or reconcile a retry before billing. | processes |
| F29 | Manual client pricing and invoice amount calculation | pmo-finance/v1 | Prepare an invoice against an eligible milestone and verify pricing inputs. | invoice_readiness, billing |
| F30 | Invoice generation with existing Power Automate work | pmo-finance/v1 | Review the invoice, check authority to issue and verify delivery separately. | billing, line_invoice_state |
| F31 | IT service client-list and mixed billing cadence | finance_contract_coverage | Request internal preparation for a specific assessed service obligation. | processes |
| F32 | Receivable paid/unpaid tracking and IT collection issues | finance_settlement | Record reported cash with evidence. Verify receipt, allocation and unpaid remainder separately. | payments, billing |
| F33 | Manual project-progress handoff for revenue recognition | recognition | Capture dated progress evidence and check independent Finance disposition. | processes |
| F34 | PMO finance-layer integration and milestone notifications | case | PMO completes an evidenced milestone. Verify separate Finance receipt. | lines |
| F35 | HR-to-finance information interface and proposed HR integration | hrfinance | Request minimal disclosure for a recorded need and await HR authorisation. | processes |
| F36 | Select expected cash inflows from receivables and other sources | finance_forecast | Capture expected inflows in a new scenario. | processes |
| F37 | Estimate recurring and newly reported cash outflows | finance_forecast | Capture recurring and new outflows in a scenario. | processes |
| F38 | Establish cash opening balance and near-term obligation view | finance_forecast | Capture the opening balance and upcoming obligations. | processes |
| F39 | Calculate projected monthly cash balance and carry forward | finance-forecast/v1 | Start a forecast from a saved scenario with template and audience. Verify calculation. | lines |
| F40 | Management cash prioritization and client follow-up decisions | finance_forecast | Review calculated forecast and check the authorised approval and priority handoff. | lines, processes |
| F41 | Update forecast after actual receipts and payments | finance_forecast | Match a verified receipt or payment to an expected item. | processes |
| F42 | Roll unresolved cash items to next month and adjust horizon | finance_forecast | Save a successor scenario with the prior approved run selected. | processes |
| F43 | Separate internal and group cash-flow reporting | finance_forecast | Prepare a reviewed draft for one audience and verify its publication checks. | processes |
| F44 | Transaction-level BU attribution and company roll-up | finance-bu/v1 | Review BU inputs for an accepted event and verify company roll-up. | finance_stations, lines |
| F45 | Business-line client/service register and billing-period coverage | finance_contract_coverage | Draft terms against matching client register and service contract sources. | processes |

## Production evidence to collect

Use a Finance account in the production browser and a fresh conversation for each independent case. Keep follow-ups in the same conversation to check references to periods, source versions and pending actions. Record deployment, role, redacted work reference, time to first useful text, completion time and verified output or exact blocking decision. Repeat with a warm cache and check that changed records invalidate stale answers. Exercise correction, cancellation, missing evidence and retry after interrupted confirmation. Verify scope again after changing roles. Preserve real approvals and external effects for authorised business decisions.

For management reports, check tests/test_chat_reports.py and tests/test_chat_finance_readings.py separately. Compare period, company, currency, evidence gaps and totals against the source before checking the downloaded file. Keep unknown values distinct from zero.
