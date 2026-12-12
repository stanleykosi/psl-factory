# PSL Finance | From records to four reports

**Working proposal for discussion · 12 December 2026**  
The 15 December meeting is a target for a historical demonstration. This document records the proposed design and the later QuickBooks discovery task. It makes no change to a report, approval, production connection or workflow.

## What Finance and management would see

Finance starts with **Generate management accounts**, **Generate business-unit financials**, **Generate receivables** or **Generate cash forecast**. Finance can also **Log or prepare an invoice** and **Record or match a payment** during the month. Existing schedules, staff-cost workings, adjustments and reviews remain reachable inside the relevant task. A discrepancy can also open its own assigned task.

The CEO opens **Daily revenue** independently of month-end. A service team can supply activity once and see whether Finance has checked it. Finance can close a period from approved accounting evidence even when operational detail is late, subject to the evidence required for that report. A missing operational breakdown remains clearly identified.

### What happens when someone clicks Generate

1. Select the period or cutoff and the reporting scope. Default to the user's permitted scope. For a forecast, add the starting date, horizon and audience. For a unit report, select a unit or company comparison.
2. The Factory finds the applicable template, prior approved period and accessible inputs. It shows the date, source and status of each item. A company report requires an authorised company view and a check that all expected sources are represented.
3. Finance sees actions only where needed. Examples include **Use saved figures**, **Upload working**, **Enter supported amount**, **Resolve difference** and **Request missing item**. A manual amount carries its period, unit, evidence, explanation and reviewer where required. A number copied from the finished output is labelled as a reported amount.
4. **Preview draft** shows supported figures, unresolved lines and their effect. Clicking any amount opens its calculation and the original cell, transaction or approved working. A line may be fully supported even when the report is incomplete.
5. Finance can correct a mapping, add evidence or return a question to the source team. The coordinator reruns affected calculations and shows the change. A late source revises the draft and invalidates affected reviews. A published version stays available alongside any formally reviewed correction.
6. The preparer checks the draft. Authorised reviewers handle the decisions applicable to that output. Publication pins the exact report version, audience and receipt. The staff view, exported file and Chidi's answer all use that same version.

## Why the four outputs need two kinds of evidence

| Question | Primary evidence | How the second view helps |
|---|---|---|
| What activity generated a fee? | Dated customer usage, service delivery, project progress or a contractual service period, with applicable terms | Compare the expected fee with what Finance recorded and investigate the difference. |
| What did PSL record as earned? | Finance's accounts, with reviewed adjustments and period decisions | A service breakdown explains which customers and products make up that amount. |
| What did PSL bill? | Issued invoice lines and any corrections | Compare bills to billable work. A draft or unsigned milestone does not establish an issued bill. |
| What reached the bank? | Verified bank or settlement evidence and matching payment records | Apply the receipt to one or more invoices. Keep unexplained cash separate until matched. |
| What does PSL expect next? | Dated collection expectations, obligations, financing and available bank cash | Compare forecast to actuals, then carry forward only outstanding items. |

Keep the agreed price, measured activity, earned amount, invoice and cash receipt linked but separate. These can occur in different months. An operational fee and its matching accounting entry represent one economic amount. Never add the two together.

### How a single BaaS charge travels

Suppose a customer has 10,000 chargeable checks at an illustrative ₦10 each. The activity supports ₦100,000 in expected fees. If Finance confirms the full fee as earned in April, both the company and the BaaS unit show that same ₦100,000 for April. An invoice for that fee in May creates a bill to track. A matched payment of ₦60,000 in June leaves ₦40,000 due at 30 June. Only the remaining ₦40,000 can enter July’s forecast, and only if Finance expects it in July. Ignore taxes and adjustments for this example. These are fictional figures and dates.

Work backwards from the report as well. If the April accounts are all we have, show the recorded amount and mark the usage check outstanding. If a later usage file calculates a different amount, show the difference to Finance. Preserve the recorded amount until an authorised correction is made.

## Four report definitions

Each definition needs a versioned layout, inputs, calculation, checks, permitted audience and repeatable example. Each figure should identify whether it came from a source total, a calculation, a reviewed adjustment or a forecast assumption. A single subtotal can support an overall answer while leaving individual customers or business units unknown.

### Management accounts

**Starting point.** The April company workbook contains the income statement, financial position, supporting notes, income and expense detail, historical cash flows and comparisons. In the income statement, column H is April and E is January through April. Some tabs report thousands of naira, others use whole naira.

**Work backwards.** Profit before tax comes from core income less direct costs, plus other income, less staff, depreciation, operating expenses and applicable remaining charges. Map each line to the right accounts. Use month movements where the source is cumulative and the two periods have the same accounting basis. An April-only export already contains April's movement. The balance sheet uses a closing position.

**What can work first.** Read saved historical results and reconstruct selected lines from the underlying notes or account balances. Show where a typed amount or linked workbook ends the trace. Preserve the separation between the recorded company amount and a supplementary product split. The income detail includes a transfer between application development and maintenance. That transfer must change the split only.

**Checks.** Verify account coverage, signs, units, adjustments, budget basis, the balance sheet and the historical cash statement separately. The sample cash-flow tab has different dates in its title and current column, and its closing cash fails its own comparison. Permit a supported income statement preview while that cash statement awaits explanation. Ask Finance whether the performance view is issued separately before creating another output.

### Business-unit financials

**Starting point.** The April monthly unit blocks, company comparison, payroll working and source notes. The separate prorated April view is a different calculation from the full-month result.

**Work backwards.** Identify the commercial owner of each sale, then trace the direct delivery costs, direct payroll and common costs. Apply the dated sharing rule for each pool. Count company-only other income once. Keep any amount awaiting classification in an explicit unassigned line. Compare units plus unassigned and company-only items with the company accounts by category, month and year to date.

**What can work first.** Reproduce the historical BaaS, IT Services, SaaS and Bank presentation. Offer a second view under the December structure once the mapping is agreed. Bank contains mixed services. Map those engagements individually. Keep Core Banking separately selectable while its place within SaaS is confirmed. Preserve both the original and any restated classification with dates.

**Checks.** The April example contains offsetting differences in revenue and costs. A profit-only check misses them. The January and February comparison links also need period checks. Finance described headcount and individual shares and the files contain salary-based and fixed-share examples. Use approved aggregate staff allocations when available. Restrict any employee matching to the authorised payroll flow.

### Receivables

**Starting point.** The June workbook has a January–June ledger, monthly service tabs, a customer summary and separate adjustments. Read the invoice, settlement, withholding and correction records available at the cutoff.

**Work backwards.** Start with an opening list of unpaid invoices and add subsequent invoices and signed corrections. Deduct applied receipts, accepted credits and other supported reductions once. Withholding evidence and cash received are distinct. Count a pre-cutoff invoice in the opening list or the subsequent transactions, never both. For a historical report include only activity effective by the requested date. Keep due dates separate from invoice dates when ageing debt.

**What can work first.** Rebuild June's running ledger and customer-schedule totals independently from the workbook. Where only a monthly total exists, use it for the comparison and mark invoice-level coverage incomplete. Resolve the June API line to its customer billing batch before claiming the full customer split. A payment in July must never settle a June invoice in the original 30 June view.

**Checks.** Compare the customer list with the ledger, identify unapplied money, duplicated invoice references, missing invoice lines and reversals. Distinguish a later correction to an earlier event from a new payment. Preserve the originally issued report and identify subsequent restatements.

### Rolling cash forecast

**Starting point.** Finance's rough sheet has a monthly forecast, a separate list of obligations and alternative payment selections. A historical cash-flow statement in the accounts answers a different question.

**Work backwards.** Start with available cash at a stated date. Add expected collections and other inflows, then deduct planned payments. Carry closing cash into the next month. An expected receipt needs a date or an explicit undated status. A customer balance alone cannot supply that date. Keep assumptions and actual transactions separate, with one link per amount matched.

**What can work first.** Show a draft from the supplied monthly arithmetic and let Finance move a receipt or change a payment selection in a new scenario. Explain the effect on subsequent closing balances. Keep the original projection. Reconcile the opening amount to the bank before presenting spendable cash as verified.

**Checks.** Detect the blank initial bank link, text in a salary cell and January inputs beyond the last calculated closing balance. Avoid adding the obligations list twice. Keep a separate Group output with only the approved rows. Bank actuals replace the settled portion of an expectation. If a new opening balance already includes a receipt, exclude that receipt from future inflows.

## Daily revenue for the CEO

Give the CEO a current view of activity without waiting for Finance to finish the month. For each business and date show **estimated fees from activity**, **Finance-confirmed earnings**, **invoiced** and **cash received**. These measures have different dates. They are never summed. Display the as-of time, reporting period, currency, coverage and unpriced activity alongside the totals.

| Commercial line | Evidence that can support a daily amount | If the evidence is incomplete |
|---|---|---|
| Banking as a Service | Chargeable payment counts or values, contractual limits and commissions, verification checks, or lending-partner interest and PSL's agreed share | Show activity counts where available. Hold the amount if pricing is absent. Show partner-confirmed income for its actual period. Confirm whether account creation earns a fee. |
| Software as a Service | Contracted setup, migration, project progress, accepted changes, subscription coverage, billable engineering assignments and support retainers | Keep delivery progress visible. Use an approved time or milestone basis before turning it into daily earnings. |
| IT Operations | Delivery or activation of hardware and licences, active mailboxes, recurring service periods, product components and accepted project work | Distinguish equipment, setup, recurring support and delivery cost. Identify the owner of bundled sales. |
| Security & Control | Paid assessment, cloud review, delivery-process review, advisory engagement, training or active managed service | Keep internal assurance separate. A planned service or a team helping with another sale creates no extra revenue. |

Maintain an expected-source list by period and business. For each source record its last successful update, coverage, correction status and whether the amount is measured, estimated, confirmed or unknown. A blank feed cannot establish zero. A monthly total belongs to that month and must never be divided into daily figures without an approved basis. Compare targets only with matching dates, scope and measure. A BaaS-only day displays a BaaS subtotal and missing businesses. It cannot stand for all PSL.

### Connecting a file today and an API later

Use the same intake for a spreadsheet, an evidenced manual calculation or the future service feed. Record the original file or response, source reference, effective date, customer, agreement, service, quantity or transaction value, status, currency, fee and partner cost where supplied. Distinguish funds moving through a service from PSL's fee and from the provider's cost.

Record cleaning steps such as corrected customer names, exclusions, duplicate removal and reversals. Keep raw rows and the corrected result linked. A manual override records who made it, the reason and the evidence. If the feed already provides a calculated fee, compare it with any independent calculation. Keep one selected amount. When the API arrives, compare its overlapping period with the manual working, identify duplicates and agree a cutover date before switching sources.

## Chidi and the coordinator

Chidi answers from the same figures shown in the report. Each answer includes the period, scope, source reference, calculation and any material gap. Chidi can prepare a short report from supported figures, explain a difference, propose a mapping or ask for a missing record. A question about a draft should say which draft was read. A source total can be quoted as reported even when its original working is missing.

| Meeting question | Expected behaviour in the proposed demonstration |
|---|---|
| “How much did we earn on verification in April?” | Quote the amount in the income detail, open that cell, and identify the missing billable counts and dated price list. Do not infer the customer split. |
| “Why do the two April profit figures match?” | Compare sales and expenses separately. Show the equal differences that cancel out and open an investigation into their cause. |
| “Who makes up June’s API invoice total?” | Show the matching June ledger and summary, the empty customer detail and the exact billing batch needed to complete it. |
| “What happens if this customer pays a month late?” | Make a separate forecast scenario. Show the change in each month’s cash and keep the original approved forecast intact. |

Every figure needs two separate labels. **Evidence** identifies what was quoted from a report, independently recalculated, or assumed for a scenario. **Review** identifies whether Finance has checked and released that version. Reproducing a workbook total cannot prove that every customer was charged correctly.

The coordinator determines which of the eight existing specialist roles the question requires. Intake identifies the file and period. Document analysis locates the evidence. Finance analysis checks the calculation. Investigation follows discrepancies. Workflow coordination tracks missing items. Management drafting prepares the explanation. Control review checks authority and release conditions. Quality review independently checks the result against its evidence. Use only the necessary roles for each request.

The model proposes actions and explanations. Finance services calculate the numbers and enforce permissions, review and release. Give the model only the permitted evidence needed for the question. Keep private payroll, raw customer records and credentials outside broad management answers. No report output or document text can grant extra access.

## Engineering plan

Build within the current Django application and PostgreSQL workflow system. The existing Start work choices, Finance APIs and coordinator bindings are the migration base. Keep existing work IDs and all underlying process IDs. Give the Next.js screen and Chidi the same permission-checked operations for finding sources, inspecting readiness, tracing figures, generating drafts, reviewing changes and retrieving the approved output.

| Reuse from the repository | New work needed |
|---|---|
| Finance import, source review, account mapping, adjustments, statement and performance services | A reporting period that gathers eligible evidence across authorised workspaces. Map each template line to its source, time basis, sign, unit, rule, checks and destination. |
| Business-unit and restricted payroll calculations | Versioned ownership history, cost-pool rules, category comparisons and explicit unassigned amounts. |
| Usage intake, billing, issued invoices, cash matching and corrections | File normalization and supported manual working, cross-source customer identity, historical opening balances and cutoff reconstruction. Current receivables snapshots explicitly cover one case and today. |
| Forecast, actual matching, Group publication and document reviews | Map the supplied layouts, show scenario changes and preserve the exact approved export. |
| Chidi, the eight specialist roles and existing workers | Report-aware tools with citations, source coverage and automatic resumption when missing evidence arrives. |

Keep the financial records, source indexes, rules, task state and approvals in PostgreSQL. Keep original workbooks and generated versions in private storage. Build a clean output template for each approved audience, preserving the required headings, formulas and layout. Exclude old hidden worksheets, stale linked files and private source material from distributed copies. Reopen the generated file and check its totals against the saved calculation before release.

For retries, identify a run by its organisation, period, cutoff, scope, template, selected source versions, rules and scenario. Freeze what the run saw. Deduplicate an imported QuickBooks invoice already in the Factory by company and source identity. When an external action has an uncertain result, check the destination before retrying. The same report request must never issue an invoice or move money.

## 15 December demonstration target

| Sequence | Evidence of success | Fallback if a dependency is unavailable |
|---|---|---|
| 12–13 Dec · Establish the report definitions | A repeatable historical example for each template, including known differences and missing inputs. | Use authorised historical extracts or anonymised copies. Keep the relevant report periods visible. |
| 13–14 Dec · Prove one connected path deeply | Finance selects April, previews profit, opens the BaaS calculation and asks Chidi why the unit and company totals differ. A revised source creates a new draft and a visible comparison. | Use workbook evidence and recorded subtotals. Label every amount whose raw activity is unavailable. |
| 14–15 Dec · Demonstrate the other views | June customer balance versus ledger, a partial payment carried into the forecast, and a CEO view that identifies missing sources. Check role boundaries and that repeated import leaves totals unchanged. | Present historical or clearly labelled synthetic scenarios. Keep live daily revenue unavailable where dated activity is absent. |

The main demonstration succeeds when a reviewer can ask “Where did this come from?”, “What is missing?” and “What changes if this input is corrected?” and verify the answer. Four fully automated live reports depend on source access, approved treatment and successful output checks.

## Deferred task · QuickBooks discovery after connection

**Pending.** Begin once PSL connects the intended company and authorises the read-only review. The current direct reader checks a supplied invoice ID and records its version and transaction date. Company consent and this check alone cannot populate the reports.

1. Inventory available reports, record types, attachment access, periods, currencies, accounting basis, account codes, customer and product identifiers, class or department labels and last updates. Record actual access limitations.
2. Compare March/April closing balances and April movements to the supplied April trial balance and notes. Inspect the posting detail behind broad revenue, cost and adjustment accounts. Check whether the saved accounts include manual changes outside QuickBooks.
3. Compare June invoice lines, customer balances, allocations, adjustments and unapplied receipts with the June ledger and customer schedule. Identify the source of the June API invoice amount. Test historical cutoff behaviour against a later payment.
4. Identify which bank balances, open bills, payments and other inputs can support forecasting. Ask Finance where expected dates and spendable-cash decisions live.
5. Classify each report line as available directly, derivable from checked entries, supplied by another team, manually evidenced, or still missing. Remove any duplicate file requests. Only then specify the additional read connectors.

## Evidence used

- PSL Business Structure and Operating Model, 7 December 2026, pages 1–5. Current commercial groupings, customer and engagement distinctions, planned services and management measures.
- Finance discovery meeting, 7 October 2026. Pricing around 02:26, project progress around 20:00, monthly accounts and unit work from 31:11 and forecast from 43:07.
- April management accounts, April business-unit financials, June receivables and the rolling cash working. Source files stay in the private Finance review location.
- [Current line register](LINE-STATUS.md), [company connection](../runbooks/quickbooks-connection.md), [receivables calculation](../../apps/finance/receivables.py), [Finance observations](../../apps/finance/coordinator_accounts.py), [department records](../../apps/agents/department_context.py) and [specialist roles](../../reference/08-agent-architecture/process-agent-assignments.json).
