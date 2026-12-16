# Finance handoffs tested on Railway · 17 December 2026

A Finance Lead used Chidi on production. The four workbooks were downloaded as incomplete private drafts. The invoice proposal was cancelled before issue. A separate settled invoice was inspected. No company invoice, receipt, approval, delivery or posting was created for this check.

## What each request reached

| User goal | Exercised in isolated Railway PostgreSQL with synthetic evidence | Production boundary |
|---|---|---|
| Close the month | A single request prepared four jobs. The chat test submitted each report for independent approval and checked amounts and evidence versions. Separate tests followed ledger, mapping, notes and schedules through review and publication. | Missing sales, expenses, staff, balances, historical cash adjustments and targets |
| Explain unit results | Revenue, direct costs and staff allocation were checked against the original records. Payroll required its own authorised handoff. Tests include rework, review and receipt. | Missing sales, cost and staff inputs |
| Find outstanding debt | Selected invoices and coverage decisions led to a signed receivables report. Payment changes left signed bytes untouched. | Missing opening invoice schedule, cash and correction records, and ledger control |
| Plan cash | Signing receivables released the dependent forecast. A later allocated payment required a new reading. The separate scenario journey tested management delivery, partial reconciliation and rollover. | Missing available opening cash and plan |
| Bill a client | Different paths covered accepted usage, service terms and completed milestones. Independent review preceded issue. Delivery was checked against the issued document. | Proposal only |
| Verify a payment | The invoice journey checked partial cash and the Finance Lead test reached paid. The register test checked that only linked plans changed after allocation. | Existing settlement inspected |

The template workflow consumes evidence. A request for four reports does not itself post transactions, launch restricted payroll or decide an approval. Some steps, such as historical revision and disputed payments, require a separate condition or decision. The tests exercise different branches and roles across multiple cases.

## Tests that can catch a skipped dependency

- [One month-end request](../../tests/test_chat_reports.py) · `test_one_month_end_request_through_four_independent_approvals` checked four jobs, four independent approvals, the exact source versions and four workbook cells. Approving accounts or units left the forecast waiting. Approving receivables queued it exactly once. The forecast audit named the approved debt edition.
- [Linked cash](../../tests/test_chat_report_register.py) · `test_selected_project_cash_reopens_only_invoice_linked_forecasts` used chat for the register, the authenticated API for sign-off and the settlement service for allocation. Assigning cash left the forecast unchanged. Allocation made it stale. The worker returned it to waiting and preserved the signed debt workbook byte for byte.
- [Billing](../../tests/test_chat_line_invoice_state.py) · `test_review_and_separate_issue_then_exact_pdf_client_send_and_partial_cash` exercised review, issue, PDF delivery and partial payment. [The role-based journey](../../tests/test_finance_lead_invoice_permissions.py) independently reached paid.
- [Accounts](../../tests/test_finance_coordinator_accounts.py) · `FinanceCoordinatorAccountsTests` checked the exact receiver for each native source. The same scenarios also run with historical waits enabled in `HistoricalAccountStations`. Only the first class contributes evidence below.

## Evidence by process

A temporary Django post-save observer recorded the first occurrence of each distinct event per passing test. The table excludes the legacy specialist-review replay. A class name records a source object matching a route. ACT numbers record saved agent activities. Source matches can include fixture setup or writes later rolled back. Verification depends on the receiving assertions in the named tests. These observations alone cannot establish causation or a production receipt. Titles are historical catalogue names and make no claim of an external posting.

| Reference | Historical purpose | Observed in this test | Passing test |
|---|---|---|---|
| F01 | Individual transaction posting in QuickBooks | ACT04, ACT08, ACT13 | `test_chat_accounting_journey.LedgerJourney.test_ledger_capture_requires_a_second_person_before_verification` |
| F02 | Trial-balance extraction from QuickBooks | FinanceSource | `test_chat_accounting_journey.TrialBalanceJourney.test_staff_upload_hands_off_a_receipt_with_an_explicit_units_hold` |
| F03 | Trial-balance lookup alignment in management-account workbook | ACT04, agent, ACT08 | `test_factory_accounting.FactoryAccountingTests.test_controlled_trial_balance_reaches_reviewed_report_and_native_recipient_receipt` |
| F04 | Trial-balance adjustments movement and total check | FinanceAdjustment | `test_finance_coordinator_accounts.FinanceCoordinatorAccountsTests.test_reviewed_import_adjustment_notes_and_allocations_enter_the_exact_period` |
| F05 | Notes aggregation for income cost and expenses | FinanceRun | `test_finance_coordinator_accounts.FinanceCoordinatorAccountsTests.test_reviewed_import_adjustment_notes_and_allocations_enter_the_exact_period` |
| F06 | Cash and other-asset note aggregation and scaling | FinanceRun | `test_finance_coordinator_accounts.FinanceCoordinatorAccountsTests.test_reviewed_import_adjustment_notes_and_allocations_enter_the_exact_period` |
| F07 | Property plant equipment and depreciation schedule | ACT04, ACT08, ACT13 | `test_chat_asset_journey.AssetJourney.test_register_to_verified_depreciation_schedule` |
| F08 | Liability note aggregation and sign reversal | FinanceRun | `test_finance_coordinator_accounts.FinanceCoordinatorAccountsTests.test_reviewed_import_adjustment_notes_and_allocations_enter_the_exact_period` |
| F09 | Balance-sheet construction and equity linkage | ACT08 | `test_factory_accounting.FactoryAccountingTests.test_controlled_trial_balance_reaches_reviewed_report_and_native_recipient_receipt` |
| F10 | Income-statement actuals and comparison presentation | FinancePerformance | `test_finance_coordinator_accounts.FinanceCoordinatorAccountsTests.test_budget_and_year_to_date_comparisons_require_actual_audience_receipts` |
| F11 | Manual management-account budget import and monthly update | FinanceBudget | `test_chat_accounting_journey.AccountingJourney.test_revised_budget_to_current_seal_comparison_and_decision` |
| F12 | Detailed income breakdown and manual supplemental adjustments | ACT04, ACT08, ACT13 | `test_chat_asset_journey.ScheduleJourney.test_mapping_and_evidence_to_verified_income_detail` |
| F13 | Other management-account workbook schedules | ACT04, ACT08, ACT13 | `test_chat_asset_journey.ScheduleJourney.test_inventory_owners_requests_and_independent_scoped_verification` |
| F14 | BU revenue classification from management accounts | FinanceRun | `test_finance_coordinator_accounts.FinanceCoordinatorAccountsTests.test_reviewed_import_adjustment_notes_and_allocations_enter_the_exact_period` |
| F15 | BU cost-of-sales and direct cost attribution | FinanceRun | `test_finance_coordinator_accounts.FinanceCoordinatorAccountsTests.test_reviewed_import_adjustment_notes_and_allocations_enter_the_exact_period` |
| F16 | Combine two payroll inputs into a finance working sheet | ACT04, ACT08 | `test_chat_finance_stations.PayrollChat.test_handoffs_reviews_publication_receipt_and_staff_costs` |
| F17 | Match payroll to HR staff and BU membership | ACT04, ACT08 | `test_chat_finance_stations.PayrollChat.test_handoffs_reviews_publication_receipt_and_staff_costs` |
| F18 | Filter BU staff costs and manually bring totals into BU report | ACT04, ACT08, ACT13 | `test_chat_finance_stations.PayrollChat.test_handoffs_reviews_publication_receipt_and_staff_costs` |
| F19 | Allocate other staff costs by headcount | FinanceRun | `test_finance_coordinator_accounts.FinanceCoordinatorAccountsTests.test_reviewed_import_adjustment_notes_and_allocations_enter_the_exact_period` |
| F20 | Standard shared-service staff allocation | BUWork | `test_finance_coordinator_accounts.FinanceCoordinatorAccountsTests.test_standard_staff_allocation_waits_for_its_named_aggregate_recipient` |
| F21 | Individual executive and exceptional shared-service allocation | ACT04, ACT08, ACT13 | `test_factory_bu.FactoryBUTests.test_focused_staff_reviews_publication_and_private_recipient_receipt` |
| F22 | Operating-expense sharing across BUs | ACT08 | `test_factory_accounting.FactoryAccountingTests.test_controlled_trial_balance_reaches_reviewed_report_and_native_recipient_receipt` |
| F23 | Monthly BU totals and comparison with management accounts | agent, ACT04, ACT10, ACT09, ACT11, ACT13 | `test_factory_accounting.FactoryAccountingTests.test_controlled_trial_balance_reaches_reviewed_report_and_native_recipient_receipt` |
| F24 | BU year-to-date aggregation | FinancePerformance | `test_finance_coordinator_accounts.FinanceCoordinatorAccountsTests.test_budget_and_year_to_date_comparisons_require_actual_audience_receipts` |
| F25 | BU year-to-date budget linkage and prorating | FinancePerformance | `test_finance_coordinator_accounts.FinanceCoordinatorAccountsTests.test_budget_and_year_to_date_comparisons_require_actual_audience_receipts` |
| F26 | BU performance metrics and bar-chart presentation | FinancePerformance | `test_finance_coordinator_accounts.FinanceCoordinatorAccountsTests.test_budget_and_year_to_date_comparisons_require_actual_audience_receipts` |
| F27 | Business-unit reporting scope change and historical rework | FinanceRestatement | `test_finance_coordinator_accounts.FinanceCoordinatorAccountsTests.test_restatement_preserves_the_predecessor_and_requires_review_before_sealing` |
| F28 | BaaS monthly client-usage report handoff | UsageIntakeSource | `test_usage_intake.UsageIntakeTests.test_f28_u1_c1_c2_september_approved_controls_two_deliveries_one_partition_set_feeds_native_pricing` |
| F29 | Manual client pricing and invoice amount calculation | agent, ACT08 | `test_chat_line_invoice_state.InvoiceStations.test_review_and_separate_issue_then_exact_pdf_client_send_and_partial_cash` |
| F30 | Invoice generation with existing Power Automate work | ACT09, ACT10, ACT11, ACT13 | `test_chat_line_invoice_state.InvoiceStations.test_review_and_separate_issue_then_exact_pdf_client_send_and_partial_cash` |
| F31 | IT service client-list and mixed billing cadence | CoveragePreparationRequest | `test_chat_contract_terms.ContractChatTests.test_draft_validate_activate_assess_and_receipt_no_invoice` |
| F32 | Receivable paid/unpaid tracking and IT collection issues | CashReceipt | `test_chat_report_register.RegisterChatTests.test_selected_project_cash_reopens_only_invoice_linked_forecasts` |
| F33 | Manual project-progress handoff for revenue recognition | ProgressPacket | `test_chat_progress.ProgressChatTests.test_capture_attest_request_receive_review_without_posting` |
| F34 | PMO finance-layer integration and milestone notifications | Milestone | `test_chat_lines.InvoiceJourney.test_exact_milestone_to_invoice_review_requires_each_human_action` |
| F35 | HR-to-finance information interface and proposed HR integration | HRDisclosure | `test_chat_finance_stations.PayrollChat.test_handoffs_reviews_publication_receipt_and_staff_costs` |
| F36 | Select expected cash inflows from receivables and other sources | ForecastScenario | `test_chat_forecast_journey.ForecastJourneyTests.test_project_cash_forecast_to_verified_management_delivery_and_partial_reconciliation` |
| F37 | Estimate recurring and newly reported cash outflows | ForecastScenario | `test_chat_forecast_journey.ForecastJourneyTests.test_project_cash_forecast_to_verified_management_delivery_and_partial_reconciliation` |
| F38 | Establish cash opening balance and near-term obligation view | ForecastScenario | `test_chat_forecast_journey.ForecastJourneyTests.test_project_cash_forecast_to_verified_management_delivery_and_partial_reconciliation` |
| F39 | Calculate projected monthly cash balance and carry forward | ACT04, ACT08, ACT09, ACT11, ACT13 | `test_chat_forecast_journey.ForecastJourneyTests.test_project_cash_forecast_to_verified_management_delivery_and_partial_reconciliation` |
| F40 | Management cash prioritization and client follow-up decisions | ForecastReview | `test_chat_forecast_journey.ForecastJourneyTests.test_project_cash_forecast_to_verified_management_delivery_and_partial_reconciliation` |
| F41 | Update forecast after actual receipts and payments | ForecastMatch | `test_chat_forecast_journey.ForecastJourneyTests.test_project_cash_forecast_to_verified_management_delivery_and_partial_reconciliation` |
| F42 | Roll unresolved cash items to next month and adjust horizon | ForecastScenario | `test_chat_scenarios.ScenarioChatTests.test_roll_forward_requires_approved_parent_and_fresh_opening` |
| F43 | Separate internal and group cash-flow reporting | ForecastBinding | `test_chat_forecast_journey.ForecastJourneyTests.test_project_cash_forecast_to_verified_management_delivery_and_partial_reconciliation` |
| F44 | Transaction-level BU attribution and company roll-up | ACT04, ACT08, ACT13 | `test_chat_finance_stations.BusinessUnitChat.test_rework_independent_review_publication_and_receipt` |
| F45 | Business-line client/service register and billing-period coverage | CoverageTerms | `test_chat_contract_terms.ContractChatTests.test_draft_validate_activate_assess_and_receipt_no_invoice` |
