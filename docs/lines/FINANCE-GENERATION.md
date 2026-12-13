# Finance reports from raw records

## Start a reporting run

Choose the report under **Start work**, choose the Finance workspace and month, then **Generate from records**. For cash planning select the first forecast month. The checklist shows the current files and gaps before a draft exists. Open a source to download its column headings and see the available codes. A single worksheet or UTF-8 CSV is sufficient. Input amounts are in naira. Use YYYY-MM-DD dates or Excel dates. Provide line references that are unique within each source. Never put individual salaries in these files.

Upload the full extract for each source, including corrections. A replacement supersedes that source for the selected reporting run. Company accounts and unit financials share that month's inputs. The input screen asks you to confirm the coverage of the periods listed. A dated row containing only the reference **none** confirms no activity that month where allowed. Supply zero explicitly for a bank balance or ledger control. The Factory cannot discover transactions that an extract silently omits.

A draft can be generated before all inputs arrive. **Chidi** explains amounts, source references, differences and outstanding inputs. Try “What inputs are missing for 2026-04 management accounts?” in a single Finance workspace. The person preparing the report sends the draft for review. A different Finance Lead who did not supply its inputs can approve a current version after all required checks pass. Return a submitted draft before replacing it. Keep the prior version for comparison. Each Excel download is a fixed copy including the input schedules and review results. Update a file and generate again to change a calculation.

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
- **Debts**. Use a single opening debt including tax, or a new invoice with separate net and tax. For selected Factory invoices, enter type factory with issue date, customer and invoice number. The reader requires Finance access, resolves issued gross naira invoices at cutoff and includes accepted adjustments and live applied receipts. Keep those transactions out of the manual file. Unmatched receipts never reduce a debt automatically.
- **Cash plan**. Use the row numbers in the input guide. For each expected flow include the date and amount already reflected in opening cash. For a linked collection, enter the customer and invoice instead of an amount. Schedule an invoice once. The previous month's approved debt provides its outstanding amount. Confirm months with no flows explicitly.
- **Net BaaS**. The original cash plan includes a loss after deductions on line 3. Only this net inflow line accepts a negative amount. For a net loss of 100 with 20 already reflected in opening cash, enter -100 under amount and 20 under received. Only 80 remains to reduce cash. Leave the underlying deductions out of the spending list.

## Source boundaries

The four templates supply the report presentation, units and arithmetic. The generated files recreate current reporting sheets and substitute dated source schedules for private historical workings. They do not reproduce old customer tabs, individual staff details, external workbook links or every historical comparison. Existing reports remain available through **Check a completed workbook**.

The four-unit historical view is BaaS, IT Services, SaaS and Bank. Finance supplies classification, pricing, recognition and allocation decisions. New business-unit classifications require a confirmed mapping. The source interface accepts classified files today. QuickBooks discovery, the BaaS feed and HR records remain external inputs. The system has no authority to post to QuickBooks or infer a missing rate.

The CEO and Admin see approved daily earnings for their selected reporting workspace alongside operational fee estimates, invoice issues and verified collections. These measures can overlap. A new source makes the old earnings breakdown unavailable until a current report is approved.
