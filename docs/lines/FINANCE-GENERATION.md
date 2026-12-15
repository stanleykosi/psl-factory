# Finance reports from raw records

## Start a reporting run

Choose one of the four reports under **Start work**, choose the Finance workspace and month, then **Prepare report**. For cash planning select the first forecast month. The checklist shows the current files and gaps before a draft exists. Open a source to download its column headings and see the available codes. A single worksheet or UTF-8 CSV is sufficient. Input amounts are in naira. Use YYYY-MM-DD dates or Excel dates. Provide line references that are unique within each source. Never put individual salaries in these files.

Upload the full extract for each source, including corrections. A replacement supersedes that source for the selected reporting run. Company accounts and unit financials share that month's inputs. The input screen asks you to confirm the coverage of the periods listed. A dated row containing only the reference **none** confirms no activity that month where allowed. Supply zero explicitly for a bank balance or ledger control. The Factory cannot discover transactions that an extract silently omits.

Preparation resumes when records arrive. Finance can preview an incomplete draft. **Chidi** explains amounts, source references, differences and outstanding inputs. Try “What inputs are missing for 2026-04 management accounts?” in a single Finance workspace. Submit the current draft for review. The Finance Lead can approve or return it, including when they supplied its records or prepared it personally. Required checks must still pass. Return a submitted draft before replacing it. Each approved Excel download is a fixed copy including the input schedules and review results.

Use **My work** for reviews and returns. **Prepare an invoice** starts from a completed project milestone, an existing preparation or accepted service usage. **Review invoices and record payments** brings together invoice decisions, sending, payment evidence and allocations. A Finance Lead can approve their own invoice. Approval, issue, delivery, verification and application each have separate records. A delivery receipt does not settle a debt.

## Using the company books

Choose the organisation workspace and a month as Finance Lead. In **Prepare report** the worker checks the active company and reads only the records required for the selected period. **Refresh books** requests a new check. Opening a report or reading its progress does not fetch from Intuit. Project work and the organisation ledger stay separate.

| Report | The system can use | Still needs review or another source |
| --- | --- | --- |
| Management accounts | Signed monthly sales and costs, opening and closing balances, balance sheet and historical cash checks | Confirm the sales breakdown, positions and expenses. Provide team pay, monthly targets and cash adjustments. |
| Business-unit financials | The same reviewed sales, confirmed expenses and salary controls | Which unit earned each sale, which unit carried a cost and how each shared amount is divided |
| Receivables | Candidate customer control balances, counts of invoices, payments, credits and ageing details | Select the control accounts and match the outstanding bills and settlements by customer and invoice. A deposit or a journal entry does not prove that a particular bill was settled. |
| Cash forecast | The bank balances at the close of the day before the plan begins | Select the spendable accounts and supply dated plans for five months. Link confirmed receivables for collections already in the system. |

**See what Chidi found** shows the date, controls, posted totals and differences. The optional April reference matches unique account codes to rows. Before accepting an account, check its type, period, proposed classification and any difference from the reference. Review staff accounts against authorised team totals. The salary control does not add a second wage expense. A reviewed account choice can be suggested in a later month if its identity is unchanged. Finance must confirm the new amounts.

A closed schedule can replace a file for the same input. Its version records the account choices, reading, source fingerprint and reviewer. Confirmation restarts the affected work. The workbook records the source version. A changed read withholds stale amounts until checked again. A newer manual extract can replace that schedule. An unavailable provider does not prevent file intake.

Posted income checks the sales breakdown. Adding both would count the same work twice. The company cash flow statement checks past bank movements, while the management report also tracks placements. The next five months still need expected dates. Chidi can explain a missing input before a draft is ready. The external model receives source types and coverage states for preparation. The scoped Finance service computes the amounts and checks.

### Confirm posted sales once

Use **Connected books → Sales by customer and unit**. The private sheet is available when every year-to-date income posting matches a unique report line and the signed postings agree with each account in each month. A line with no supported breakdown stays open. The ordinary complete sales file remains available for adjusting entries, empty months and sources outside the books.

1. Download the sheet for the intended period. Include descriptions only if needed for your private review. Check those descriptions against the source records. They do not establish a customer, team or delivery date.
2. Confirm customer, product, business unit and date earned. Use the lists in columns G and H. The displayed posting date is a starting point. If a sale belongs in another month, use the complete adjusted sales file.
3. To split a posting, copy the row and divide **Share NGN** between the copies. Preserve the journal, line, date posted, original amount and reference. Every part must have the original sign. The shares must add back exactly, including reductions.
4. A checked fee can support one share. Enter its reference under **Activity**. If the operational team differs from the reporting unit, give the supporting classification reference in column M. A fee mismatch blocks the dependent figures.
5. Upload the completed sheet in **Confirm the breakdown** and record what you checked. This creates one reviewed sales source for management accounts and unit financials. The **Source sales** tab traces it to journal lines. An identical posting can carry the last checked customer split forward for confirmation. A changed entry requires a new check.

### Compare invoices and payments

In **Generate receivables report** select the organisation and a closed month. A Finance Lead can refresh the books and confirm which accounts hold customer debt. Include opening bills, issued invoices and applied payments, including confirmed deductions and corrections. Prepare the draft. Check both the balance and the entry count. A pair of offsetting mistakes can hide behind the right total.

**Book comparison** covers this month only. **GL** column H shows how each line compares. Ask Chidi “Which amounts repeat?” or “What is missing?” to find the first rows to check.

| Result | What Finance should do |
| --- | --- |
| Possible match | Verify the customer and bill reference. A date and amount alone cannot prove payment. |
| Repeated amount | Check each occurrence, even if the number of entries agrees. |
| Check sales entry | The amount also appears on the income side of a journal with an unmatched debt posting. Check the bill breakdown and any tax separately. |
| Check bank entry | Check the payment and deductions against the bank record. The journal may include more than one customer. |
| Check sales and bank | Check both records. Neither pointer proves a match. |
| Check date or batch | Check the posting date, a combined payment, a correction or tax the customer held back. |
| Opening or earlier | Check the preceding period and the amount carried forward. |
| Incomplete | Fill in the missing records or check the selected accounts against the statement. |

Sales and bank pointers are part of the unmatched rows. A row can have both. Do not add those counts to the number of missing entries. The two excess counts include unmatched occurrences of repeated amounts. A book-only item has no row in the invoice list. Use the account statement to find it. Resolve any payment against the actual invoice, then refresh the source and prepare a new draft. The comparison never records cash or edits the company books.

### Correct a signed report

Select **Update records** on the latest approved copy. For connected books, **Refresh books** rechecks the underlying data. This action alone cannot issue a replacement or call the model for another review. Confirm changed schedules, link missing invoices or replace a complete file. **Prepare corrected draft** uses the current evidence and requires submission and a fresh approval. An unchanged source set cannot issue another edition. The approved file remains in **Report history**.

A submitted report must be returned before its approval can continue with corrections. A correction to customer balances may change next month's forecast. Recheck that plan against the latest approved receivables. Check related company and unit figures together.

## Invoice checks

In **Project Money** you can follow each signed billing stage and open the related invoice. Service bills and earlier versions also appear even without a signed stage. Under **Review invoices and record payments**, search by either the draft reference or the number on the issued invoice. The printed number stays the same in the invoice, payment, reminder, receivables and recovery views. Older bills with no registered number keep their original reference.

**Issued** means the bill has entered the register. A confirmed send records the recipient. A failed or uncertain send stays open for investigation. A payment reduces the debt only when Finance has applied the money to that bill. A project handoff, an overdue date or the name of the person who can follow up cannot establish delivery.

The Finance Lead can prepare a bill, check the source and approve their own draft. Choose **Issue invoice** to assign its number. **Send invoice** asks you to confirm the copy and recipient. Check the sending result before following up. Recording a payment is another action. Use **Put it together again** if rules or assignments change before approval. Project work starts with PMO's completion evidence and the corresponding signed billing stage. For usage billing the system checks the saved draft against the accepted customer, due date, currency, price lines, tax and gross charge. An agreement stated before tax can still produce an invoice including tax. A changed line or a replacement draft invalidates the old check.

**If a check pauses**, open the work item. Review the full finding and its supporting lines. A confirmed response and an unanswered request are different outcomes. Only the person controlling the work can request one more coordinator check for the same evidence. Record why a fresh check is needed. A request without a confirmed reply may already have incurred a charge. The check cannot approve or send a bill.

For a service bill, the accepted customer batch and the active price and tax rules must already agree. The specialist check uses just that customer's priced rows. Large batches show totals grouped by period, unit and rate, with an explicit totals-only notice if there are too many groups. For a real project the administrator must authorise the invoice_usage_check input for F29, the assigned specialists and the configured model before it can be shared. A signed project follows its own billing stages.

If the invoice asks for evidence, check the current terms and quantities, record what resolved the difference and continue. Leave the invoice on hold if the figures still disagree. Confirm the source billing reference, review the exact amount and recipient, then approve. Sending requires a separate confirmation. Record proof of payment, verify its amount and apply it to the invoice before treating the balance as settled.

## Use project invoices in the company report

Open **Generate receivables report**, choose the organisation workspace and select the closing month. As Finance Lead, choose **Use issued invoices**. Review the customer, project, invoice number, issue date, due date and gross amount. Older invoices keep their original references. Select each relevant bill once. A project workspace lists only its own bills.

Keep outside bills and opening debts in the invoice file. Supply that file before adding the project bills. Adding the selected bills preserves those rows. Replacing the whole file later requires reselecting any linked bills. Include a separate payment file for outside transactions. If the register covers the whole list, confirm that explicitly. Finance must confirm coverage again when the list changes.

The report brings in accepted corrections and payments applied to the selected bills by the Lagos cutoff. A bank deposit alone cannot settle a named invoice. Check **Invoice Report** for the charge, **GL** for each movement and **Open invoices** for the outstanding amount. Match the total against the independently reviewed ledger balance before approving. Changes to a bill's payments or corrections reopen a waiting calculation. A submitted report must be returned if its figures have changed. Approved copies retain their original review.

In the following month's cash forecast, give each expected collection its date, customer and invoice number. The report uses the unpaid amount from the approved schedule. Leave the amount empty for these linked rows. Counting the invoice again as income would overstate sales.

## Reproduce a Finance month

The model provider receives no application token limit. The coordinator returns structured assignments and findings. The server validates each role, source and citation and keeps the underlying calculations, approval and delivery separate. The provider still applies its own limits. An interrupted request is never evidence of a successful check. Verify model generation receipts separately from the private workbook and delivery receipts.

Run `python scripts/finance_month_example.py` in an empty working directory to write twelve CSV files. Import the ten April files and two May files into an isolated training workspace only. These prices, customers, cost splits and payment terms are synthetic. None define PSL policy.

* April management accounts use the sales, costs, pay, position, cash and budget files. Check April revenue of ₦960,000, expenses of ₦450,000 and profit of ₦510,000. January through April profit totals ₦1,920,000. The opening ₦800,000 plus that profit less ₦540,000 still to collect leaves ₦2,180,000 in the bank.
* Business-unit financials share sales, costs and pay. The split file divides the ₦350,000 monthly shared expense across four teams. April profit is ₦100,000 for BaaS, ₦235,000 for IT Services, ₦80,000 for SaaS and ₦95,000 for Bank.
* Receivables use bills, settlements and a separate ledger control. The April invoices total ₦960,000. Receipts total ₦440,000 and a ₦20,000 reversal brings debt to ₦540,000. Earlier invoices have been paid in full.
* The May forecast uses banks and plan. The four April collection rows intentionally contain no amount. They require approved April receivables. May and June collect ₦440,000 and ₦100,000 respectively. Monthly net fees are ₦300,000 and spending is ₦450,000. Expected May closing cash is ₦2,470,000 and September closing cash is ₦1,970,000.

For live acceptance, check the provider receipts for the coordinator and both specialists on each request. Local arithmetic, an incomplete preview or a provider refusal cannot establish that the model ran. If the provider refuses access, restore the worker configuration and choose **Retry preparation**. Verify the approved Excel copies against the figures above.

## Inputs Finance should gather

| Report | Input records | What they establish |
|---|---|---|
| Management accounts | Earned customer sales, non-payroll account entries, team payroll totals, opening and closing balances, historical cash adjustments and monthly targets | Monthly and year-to-date income, expenses, profit, financial position, cash bridge and target comparisons |
| Business-unit financials | Same sales, expenses and payroll from January through the reporting month, plus monthly allocation weights for shared pools | Costs and sales by unit, unassigned amounts, profit and agreement to company totals |
| Receivables | Opening unpaid invoices, newly issued invoices including tax, due dates, payments applied per invoice, withholding and accepted corrections, independent ledger balances | Amount still due by customer and invoice, overdue amounts and the ledger difference |
| Five-month cash forecast | Available opening bank balances and dated collections and spending, with amounts already settled | Monthly inflows, outflows, opening cash and closing cash. A linked invoice requires a current approved receivables report for the preceding month |

For the historical April demonstration use January to April activity, January opening and April closing balances, year-to-date cash details and the year's targets. The June receivables and September cash plan are separate periods. For a September forecast linked to open debt use the approved August position, or dated expectations supported independently.

## How to prepare each source

- **Sales**. Each row represents an amount earned. Use the product, accounting heading, unit and customer. Enter quantity and rate or reference an accepted service entry using the same customer and activity date. The sales record establishes recognition. The service entry alone cannot establish earnings. Fee, invoice and cash dates can differ.
- **Costs**. Map each account record to the corresponding code. Use positive amounts for ordinary expenses, tax and positive other income. Negative amounts reverse the effect. Include actual depreciation and amortisation charges. An equipment purchase belongs in the asset and cash records. Use Company for tax, revaluation, other income and exchange gain.
- **HR totals**. Give net salary, employee deductions, employer pension and allowances once. The staff sheet supports team identification only. Use an aggregate per unit or pool. No personal pay should be copied into a report.
- **Allocations**. Mark a shared cost with a name such as @office. Supply one approved weight per receiving unit and month for that pool. Each amount is multiplied by that unit's weight divided by total weights. If rounding changes the total, resolve the split at source. Never add an arbitrary balancing item.
- **Balances and cash**. Provide complete account balances at each date with the normal sign for assets, liabilities and equity. Closing equity before current-year earnings is separate from calculated profit after tax. Historical cash uses profit, non-cash add-backs, changes in other assets and liabilities, taxes, investments and financing. Include bank and placements separately. Cash in is positive and cash out negative. Reconcile closing cash with those accounts.
- **Targets**. Supply the twelve monthly targets classified consistently with actuals. Actuals can still be previewed without targets.
- **Debts**. Use a single opening debt including tax, or a new invoice with separate net and tax. Select project bills from the register. An existing local file can also use type factory with the issue date, customer and invoice number from that same workspace. The reader requires Finance access, resolves issued gross naira invoices at cutoff and includes accepted adjustments and live applied receipts. Keep those transactions out of the manual file. Unmatched receipts never reduce a debt automatically.
- **Cash plan**. Use the row numbers in the input guide. For each expected flow include the date and amount already reflected in opening cash. For a linked collection, enter the customer and invoice instead of an amount. Schedule an invoice once. The previous month's approved debt provides its outstanding amount. Confirm months with no flows explicitly.
- **Net BaaS**. The original cash plan includes a loss after deductions on line 3. Only this net inflow line accepts a negative amount. For a net loss of 100 with 20 already reflected in opening cash, enter -100 under amount and 20 under received. Only 80 remains to reduce cash. Leave the underlying deductions out of the spending list.

## Source boundaries

The four templates supply the report presentation, units and arithmetic. The generated files recreate current reporting sheets and substitute dated source schedules for private historical workings. They do not reproduce old customer tabs, individual staff details, external workbook links or every historical comparison. Existing reports remain available through **Check a completed workbook**.

The four-unit historical view is BaaS, IT Services, SaaS and Bank. Finance supplies classification, pricing, recognition and allocation decisions. New business-unit classifications require a confirmed mapping. The source interface accepts classified files today. The connected accounting reader is read-only. Detailed service sales and HR totals still need their own authorised sources. The system has no authority to post to QuickBooks or infer a missing rate.

The CEO and Admin see approved daily earnings for their selected reporting workspace alongside operational fee estimates, invoice issues and verified collections. These measures can overlap. A new source makes the old earnings breakdown unavailable until a current report is approved.
