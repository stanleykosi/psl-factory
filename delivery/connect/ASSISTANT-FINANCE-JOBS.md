# Chidi's Finance jobs: every Finance job done from the chat

Design specification, 14 Dec 2026. No code. The Finance twin of `ASSISTANT-PM-JOBS.md` (Tola). Boards: canvas pages C1 to C9 on "PSL Factory · PM line stations", one board per job, desktop and phone (`design/canvas/pm-lines/jobs_c0N.py`).

Covers 44 of the 45 Finance processes. **F28 (BaaS usage hand-off) is deferred this release** and not drawn; F29 and F30 are drawn for milestone-share invoices only.

| Group | Processes |
|---|---|
| C1 Invoicing | F29, F30, F31, F33, F34, F45 |
| C2 Receivables and collections | F32, F40 |
| C3 Ledger and transactions | F01, F02, F44 |
| C4 Management accounts | F03 to F06, F08 to F12 |
| C5 Fixed assets and schedules | F07, F13 |
| C6 Payroll costs | F16 to F21, F35 |
| C7 Business-unit reporting | F14, F15, F22 to F27 |
| C8 Cash forecast | F36 to F39, F41 to F43 |
| C9 Questions | Read-only answers and two failure cases |

Sample people: Ada Okafor (Finance Lead), Bisi Ade (Finance), Adaeze Nwosu (the reviewer named on the payroll, BU, forecast and accounts boards), Camala Chelsea (PM), Kosisochukwu Eze (PMO Lead). Figures marked "sample" are made up for the boards.

## How Chidi works

- **A second front door to the same stations.** Each chat job runs the same step the station's button runs, as that person, with the same server-side permission check. No extra powers.
- **Five steps on every job:** Understand, Gather, Show (a check card with where each value came from and a Why?), Do (only on the person's own button press), Report.
- **Chidi reads, extracts, matches, checks totals, drafts and asks.** It never approves, posts to QuickBooks, publishes accounts or reports, sends anything to a client, records a payment or marks an invoice paid on its own, or moves money.
- **Totals that don't tie are shown as a difference with where it came from.** Never forced, never filled with zero.
- **Unknown stays unknown:** "PSL to confirm" (PSL side) or "[CLIENT TO CONFIRM]".
- Refusal pattern: **"You can't <do X>. <Name>, <role>, does. Shall I let them know it's ready?"** For records the person can't see: **"That isn't available to you."**

## Decided (applied on the boards)

- Finance owns the invoice line once the PM completes a milestone that bills a stage. Milestones that bill nothing never reach Finance.
- The Finance Lead approves invoices and corrections, including ones she prepared herself.
- Invoice numbers are given only when an invoice is issued and never reused. A correction voids the old invoice, and the replacement names it.
- An invoice is due on its milestone's planned end, or the day it is sent if later. No payment window. Overdue the next day; Finance is alerted once.
- Sent from PSL Factory by email, or "I sent it myself" recorded. Download PDF is always available.
- Finance records payments; part payments show the balance. QuickBooks can show a payment, but Finance records the status.
- Tax: not applied. Bank details, overpayments, reversing a payment and voiding a paid invoice: PSL to confirm.

## Still open for PSL (collected from the job lists below)

- **Invoicing:** who besides the Finance Lead may prepare, send and record payments (boards show "Finance (Ada or Bisi)"); whether invoice numbers restart each year (boards show PSL-INV-2026-0001, then PSL-INV-2027-0001); who decides the order of collection follow-ups.
- **Ledger and accounts:** who may post in QuickBooks; who publishes the management accounts (boards use the Finance Lead); accounting basis; allowed difference; rounding and scale; sign convention for liability debit balances; duplicate and manual income rules; depreciation for undated assets; budget owner and approval.
- **Payroll and business units:** two or three payroll files (boards show pay, tax and pension; the process map says two providers); which pay components count as staff cost; small-team threshold; headcount rule for held staff; shared-service ratio; executive exception rule; cost-sharing basis per cost type; reconciliation tolerance; prorating method; profit-before-tax definition; who approves a reporting category change; whether BU totals wait for published payroll; how many business units and their names (boards disagree: 4, 5 or 6).
- **Cash forecast:** the cash formula chain, naira-only scope, matching rules for actuals, and group-audience rules and recipients.

---

# C1 · Chidi: Invoicing (F29, F30, F31, F33, F34, F45)

## C1.1 Prepare the invoice for a completed milestone (F29, F30, F34)
- **Ask:** "Camala completed Pilot live, prepare the invoice." / "What's ready to prepare?" / "Start Harbourline's next invoice."
- **Who / refusal:** Finance (Ada Okafor or Bisi Ade). Refusal for anyone else: "You can't prepare invoices. Ada Okafor or Bisi Ade, Finance, do. Shall I let them know?"
- **Needs:** A milestone the PM completed that bills a stage (Finance is alerted then; milestones that bill nothing never arrive). The signed SOW and billing record.
- **Chidi fills:** Client and invoice contact from the signed SOW; stage and share from the billing record (Pilot live, 40%); milestone and who completed it; the line text; amount (40% of the SOW fee); Tax: not applied; due date (the milestone's planned end, or the day it is sent if later). Each with a Why?.
- **Chidi asks:** Only what is missing. Bank details are "PSL to confirm": "PSL's bank details aren't set. Leave them as PSL to confirm?" Optional: "Does Harbourline need a PO number on this invoice?"
- **Upload:** None. The PM's completed milestone is the proof.
- **Card:** Client, Contact, Stage, Milestone, Line on the invoice, Amount, Tax, Due date, Number (given when approved), Payment instructions (PSL to confirm). Under the button: "Records Bisi Ade and the time. Gives no number and sends nothing to Harbourline. Ada Okafor, Finance Lead, approves next."
- **Decision:** Finance prepares. Approval is C1.2.
- **Result:** Draft saved and Ada is asked to approve. Link "Open the invoice".

## C1.2 Approve an invoice (F30)
- **Ask:** "What's waiting for my approval?" / "Approve the Harbourline invoice." / "Send it back, the line is wrong."
- **Who / refusal:** The Finance Lead only, including her own drafts. Refusal for Bisi: "You can't approve invoices. Ada Okafor, Finance Lead, does. Shall I let her know it's ready?"
- **Needs:** A prepared draft.
- **Chidi fills:** The whole invoice as Bisi left it, and what Bisi changed from Chidi's draft, each with a Why?.
- **Chidi asks:** Nothing. If she sends it back: "What should Bisi fix?"
- **Upload:** None.
- **Card:** The invoice with amount, due date, tax, contract position (invoiced so far, left to invoice). Under the button: "Records Ada Okafor and the time and gives the invoice its number. You can approve it even if you prepared it yourself."
- **Decision:** **Human, the Finance Lead.** Chidi shows no "recommended" verdict.
- **Result:** The invoice gets the next number (PSL-INV-2027-0001), never reused. It is ready to send (C1.3).

## C1.3 Send the invoice from PSL Factory (F30)
- **Ask:** "Send the Harbourline invoice." / "Email it to Adaora." / "Show me the email first."
- **Who / refusal:** Finance. Refusal as C1.1 ("send invoices").
- **Needs:** An approved, numbered invoice. Email sending set up (otherwise C1.4).
- **Chidi fills:** The email to the invoice contact with the project's PM copied, subject, a short note, and the PDF attached.
- **Chidi asks:** "Copy Camala Chelsea?" only if the person wants to change the copy.
- **Upload:** None. Download PDF is always available.
- **Card:** To, Copy, Subject, Note, Attached, Due date. Under the button: "Emails Adaora Nwosu with the PDF and records Ada Okafor, the time and who it went to."
- **Decision:** The person's own press sends it. Chidi never sends.
- **Result:** The invoice reads Sent · due Fri 16 Apr. Overdue the next day if unpaid; Finance is alerted once.

## C1.4 Record that you sent it yourself (F30)
- **Ask:** "I sent it myself." / "Record that I emailed it." / "Email isn't working, I'll send it."
- **Who / refusal:** Finance. Refusal as C1.1.
- **Needs:** An approved invoice.
- **Chidi fills:** The invoice contact as "sent to"; today's date and time as "sent on".
- **Chidi asks:** "How did it go: email, by hand or other?" / "To whom?" / "When?" (one at a time).
- **Upload:** None.
- **Card:** How, Sent to, Sent on, Note. Under the button: "Records Bisi Ade, how it went, to whom and when. Nothing goes to Harbourline from here."
- **Decision:** Finance states a fact.
- **Result:** Reads Sent · due Fri 16 Apr, with how, to whom and when.

## C1.5 Correct a sent invoice (F30)
- **Ask:** "Harbourline want their PO number on the invoice." / "Correct PSL-INV-2027-0001." / "Void it and prepare a new one."
- **Who / refusal:** Finance asks; the Finance Lead approves, even if she asked. Refusal for Bisi: "You can't approve a correction. Ada Okafor, Finance Lead, does."
- **Needs:** A sent invoice (part-paid is allowed; payments stay with the voided invoice) and a reason.
- **Chidi fills:** The invoice being corrected, the replacement's number once approved (PSL-INV-2027-0002), and that the amount still owed carries over.
- **Chidi asks:** "Why is it being corrected?" (a reason is required). If the invoice is paid: "A paid invoice can't be corrected here. PSL to confirm how."
- **Upload:** None. The client's email can be attached as proof (optional).
- **Card:** Invoice, Reason, What happens in order (voided and kept in history, replacement prepared naming the old one, you approve and send it), Still owed. Under the button: "Records Ada Okafor, the time and your reason. Nothing goes to Harbourline until the replacement is sent."
- **Decision:** **Human, the Finance Lead.**
- **Result:** The old invoice reads Voided. Chidi prepares the replacement for approval.

## C1.6 Gather project progress for a Finance review (F33)
- **Ask:** "How far along is Harbourline?" / "Get the progress evidence for the month-end review." / "Ask Camala to confirm progress."
- **Who / refusal:** Finance (to ask); the PM supplies the progress statement. Refusal for others: "You can't ask for a Finance review. Ada Okafor or Bisi Ade do."
- **Needs:** A project with a signed SOW and plan.
- **Chidi fills:** The signed SOW and price, plan version, milestones completed and planned, the PM's last progress statement and its date, what conflicts or is missing.
- **Chidi asks:** "Shall I ask Camala Chelsea to confirm progress?" It does not decide how revenue is recognised: "Finance's recognition rule: PSL to confirm."
- **Upload:** None.
- **Card:** Project, Contract, Milestones done, PM's statement (date), Missing or conflicting, Recognition rule (PSL to confirm). Under the button: "Records Ada Okafor and the time. Sends Camala an internal request only."
- **Decision:** Finance asks. Finance reviews the packet itself.
- **Result:** Packet saved with a review request. Camala is asked. Link "Open the packet".

## C1.7 Check client and service billing coverage (F31, F45)
- **Ask:** "Which IT clients haven't been billed this period?" / "Check coverage for January." / "Who has no billing cadence?"
- **Who / refusal:** Finance. Refusal as C1.1 ("check billing coverage").
- **Needs:** The IT-maintained client and service list, contract evidence and cadence (monthly, quarterly, per milestone).
- **Chidi fills:** Each client's service, cadence, the periods due, the invoices that cover them, and the gaps. Clients with no recorded cadence show "[CLIENT TO CONFIRM]", never a guess.
- **Chidi asks:** "Shall I ask the list's owner to fix these?" (an internal request).
- **Upload:** None.
- **Card:** Table of client, cadence, period, invoice, state; the exceptions. Under the button: "Records Ada Okafor and the time. Asks the list's owner to fix the gaps. Creates no invoice."
- **Decision:** Finance. Preparing a missing invoice is a separate job (C1.1).
- **Result:** Correction tasks sent; the coverage view updates when fixed. **Sample data:** the register is not on the boards.

## C1.91 Refusals
Bisi asks to approve an invoice: "You can't approve invoices. Ada Okafor, Finance Lead, does." Then a request outside Finance's scope (payroll): "That isn't available to you."

---

# C2 · Chidi: Receivables and collections (F32, F40)

## C2.1 Record a payment in full (F32)
- **Ask:** "Harbourline paid Pilot live." / "Record the payment." / "Mark PSL-INV-2027-0001 as paid."
- **Who / refusal:** Finance. Refusal for the PM: "You can't record payments. Ada Okafor or Bisi Ade, Finance, do. Shall I let them know?"
- **Needs:** Amount, date, method, bank reference. Client payment advice is optional.
- **Chidi fills:** The invoice and what is still owed; from the advice PDF or QuickBooks the amount, date and reference. QuickBooks shows the payment; it never marks anything paid.
- **Chidi asks:** "How was it paid?" / "What is the bank reference, as on the statement?"
- **Upload:** The client's payment advice, optional.
- **Card:** Invoice, Amount received, Date, How, Bank reference, Advice, Result (Paid in full). Under the button: "Records Ada Okafor and the time. The invoice reads Paid in full."
- **Decision:** Finance records a fact.
- **Result:** Paid in full; the PM's Money tab shows it. Next stage is named. Link "Open the invoice".

## C2.2 Record a part payment (F32)
- **Ask:** "Harbourline sent ₦5,000,000." / "Record a part payment." / "They paid some."
- **Who / refusal:** Finance. Refusal as C2.1.
- **Needs:** As C2.1.
- **Chidi fills:** Received so far and the balance. It says "less than the invoice is Part-paid".
- **Chidi asks:** As C2.1. More than owed: "PSL to confirm how an overpayment is handled."
- **Upload:** Optional advice.
- **Card:** Amount, Date, How, Reference, Received so far, Still owed (overdue days). Under the button: "Records Bisi Ade and the time. The invoice stays open; the balance stays red while past due."
- **Decision:** Finance records a fact.
- **Result:** Part-paid, balance shown. Chidi offers to draft a reminder for the balance (C2.4).

## C2.3 Prepare the follow-up list for management (F40)
- **Ask:** "Who should we chase first?" / "Prepare the follow-up list." / "Cash priorities for this week."
- **Who / refusal:** Finance prepares. Management decides; who exactly: PSL to confirm. Refusal as C2.1.
- **Needs:** Overdue and open invoices, reminders already sent.
- **Chidi fills:** Each open invoice: amount, days overdue, reminders sent, last contact. Suggested order with Why? (oldest and largest first). Chidi suggests; the person picks.
- **Chidi asks:** "Who should follow up each one?" Who may assign follow-ups: PSL to confirm.
- **Upload:** None.
- **Card:** Table of client, amount, overdue, reminders, suggested order. Under the button: "Records Ada Okafor and the time. Sends nothing to any client."
- **Decision:** Finance prepares; **management decides** (who: PSL to confirm).
- **Result:** List saved for management with the reasons.

## C2.4 Draft a payment reminder (F32, F40)
- **Ask:** "Draft a reminder to Harbourline." / "Chase the balance." / "Make it softer."
- **Who / refusal:** Finance. Refusal as C2.1.
- **Needs:** A sent, unpaid or part-paid invoice.
- **Chidi fills:** To (invoice contact), copy (the PM), subject, note with amount and due date, invoice attached, and any part payment.
- **Chidi asks:** "Anything to change in the note?" (it redrafts).
- **Upload:** None.
- **Card:** To, Copy, Subject, Note, Attached, Reminders sent so far. Under the button: "Nothing is sent until you press Send. Records Ada Okafor, the time and who it went to."
- **Decision:** The person's own press sends it.
- **Result:** Reminder sent and recorded. Chidi checks delivery and drafts a second one after 7 days if no reply (sample rule from SCR-32).

## C2.5 Record a client dispute or collection note (F32)
- **Ask:** "Ibadan Dairies say the invoice is wrong." / "Add a note: the client is querying it." / "They haven't received it."
- **Who / refusal:** Finance. Refusal as C2.1.
- **Needs:** What the client said, who said it, when.
- **Chidi fills:** The invoice and its state.
- **Chidi asks:** "What did they say?" / "Who said it, and when?" / "What do you want to do next?"
- **Upload:** The client's email, optional.
- **Card:** Invoice, Client's words, Said by, Date, What happens next. Under the button: "Records Bisi Ade and the time. A note only: it does not change what is owed or stop the invoice being overdue."
- **Decision:** Finance records a fact. Credit notes and dispute rules: PSL to confirm.
- **Result:** Note on the invoice and in the follow-up list.

## C2.91 Refusals
The PM asks to mark an invoice paid: "You can't record payments. Ada Okafor or Bisi Ade, Finance, do." Then a request for another project's money: "That isn't available to you."

---

# C3 · Chidi: Ledger and transactions

## C3.1 Check a transaction against QuickBooks (F01, ledger line stations 1 to 3)
- **Ask:** "Check ledger reference 2026-11-0457." / "Temisan sent a reference to check, here's the bank advice." / "Is this transaction in QuickBooks?"
- **Who / refusal:** A Finance user with ledger access. Refusal: "You can't start a ledger check in this workspace. Ada Okafor, Finance Lead, can give you access. Shall I let her know?"
- **Needs:** The supplied reference, who supplied it and when, a source document as evidence.
- **Chidi fills:** The amount and date on the document, who supplied the reference and when (from the email), whether the same reference is already logged. The original wording is kept unchanged.
- **Chidi asks:** Chidi can't see QuickBooks, so it asks the person to look: "Is the reference there, and what amount does it show?" Choices: found with amount / not found / a different amount.
- **Upload:** The bank advice, invoice or other source document (PDF, Word or Excel).
- **Card:** Reference, Supplied by, Found in QuickBooks, Amount in QuickBooks, Amount on the document, Account and treatment (Finance's choice, not shown). Under the button: "Records Bisi Ade and the time. Nothing is posted or changed in QuickBooks. Nothing to upload."
- **Decision:** The person records what they saw (button "Confirm what I saw"). No approval yet.
- **Result:** The reference is recorded as seen. Link "Open the reference". Next: Adaeze Nwosu reviews (C3.2). Chidi offers to let her know.

## C3.2 Review a confirmed reference (F01, station 4)
- **Ask:** "What ledger references are waiting for me?" / "Review reference 2026-11-0457." / "Approve the ledger check."
- **Who / refusal:** The ledger reviewer, who must not be the person who confirmed it. Refusal: "You can't review a reference you confirmed. Adaeze Nwosu, Ledger reviewer, does. Shall I let her know it's ready?"
- **Needs:** A confirmed reference.
- **Chidi fills:** Who confirmed it and when, the amounts compared, whether the reviewer is independent.
- **Chidi asks:** Nothing unless sending back: "What doesn't match?"
- **Upload:** None.
- **Card:** Reference, Observed by, Amount, Independent. Under the button: "Records Adaeze Nwosu and the time. Send back goes to Bisi Ade with your reason. Nothing is posted."
- **Decision:** The reviewer approves or sends back with a reason. Chidi never decides.
- **Result:** Reference recorded with who confirmed, who reviewed and when. Nothing posted. The factory then checks the result.

## C3.3 Read the QuickBooks trial balance (F02)
- **Ask:** "Here's the November trial balance." / "Load the QuickBooks export." / "Is this trial balance complete?"
- **Who / refusal:** A Finance user who can start an accounts run. Refusal: "You can't accept a trial balance. Ada Okafor, Finance Lead, can. Shall I let her know?"
- **Needs:** The unchanged QuickBooks export, the company and period, the time it was exported.
- **Chidi fills:** Row count, accepted and rejected rows with the reason, debit and credit totals, the file's own control totals compared with Chidi's sum.
- **Chidi asks:** When the file was exported, if it doesn't say. Accounting basis is not asked or filled: PSL to confirm.
- **Upload:** The QuickBooks export (Excel or CSV). Kept unchanged with a fingerprint.
- **Card:** Company, Period, Exported from QuickBooks, Accounting basis (PSL to confirm), Accounts accepted, Totals, Original file. Under the button: "Records Bisi Ade and the time. Keeps the original file. Nothing is posted to QuickBooks."
- **Decision:** The person accepts the extract. Who may accept a source is PSL to confirm.
- **Result:** A registered snapshot and a list of accepted and rejected rows. Next: line the accounts up with the workbook (C4.1). A difference between the file's totals and Chidi's is shown, never smoothed over.

## C3.4 Attribute costs to business units (F44)
- **Ask:** "Which business unit does each November cost belong to?" / "Show unit totals." / "Why doesn't the roll-up match the ledger?"
- **Who / refusal:** A Finance user proposes. The BU reviewer reviews. Shares and the unit list belong to the BU rule owner. Refusal: "You can't change the shared-cost shares. Temisan Agbeyegbe, BU rule owner, does. Shall I let them know?"
- **Needs:** The accepted ledger extract, the unit list and shared-cost shares from the rule, payroll feeds where staff costs apply.
- **Chidi fills:** Each transaction as direct, shared or no unit, totals by unit, the roll-up compared with the ledger total and the reasons for the gap.
- **Chidi asks:** What to do with transactions that have no unit. Chidi suggests a unit from the same supplier's other costs. The person decides.
- **Upload:** None.
- **Card:** Suggested, for your check; Left without a unit; Roll-up after this; Shared-cost shares (unchanged). Under the button: "Records Bisi Ade and the time. Adaeze Nwosu, BU reviewer, reviews the totals next. Nothing is changed in QuickBooks."
- **Decision:** The person sends proposals for review. The reviewer approves the totals. Which events need attribution and the approval roles: PSL to confirm.
- **Result:** Proposed transaction-to-unit references and a roll-up that shows any remaining gap as "no unit". The roll-up ties only when every transaction has a unit.

## C3.91 Can't
- **Independent review:** Bisi asks to approve a reference she confirmed. "You can't review a reference you confirmed yourself. Adaeze Nwosu, Ledger reviewer, does. Shall I let her know it's ready?"
- **Posting:** "I can't post to QuickBooks." Chidi offers to draft posting details for an authorised person to check.
- **Not available:** What was paid to a named person. "That isn't available to you." Offers cost totals by business unit.

---

# C4 · Chidi: Management accounts

## C4.1 Line up the trial balance with the workbook (F03)
- **Ask:** "Line up the November trial balance with the accounts workbook." / "Which accounts aren't mapped?" / "Why does this line show 0?"
- **Who / refusal:** A Finance user starts. The Finance reviewer decides open accounts. Refusal: "You can't approve a mapping. Adaeze Nwosu, Finance reviewer, does."
- **Needs:** An accepted trial balance, the approved mapping version, the accounts workbook with its lookups.
- **Chidi fills:** Matches by account, accounts with no report line, lines in the workbook that would show 0 when an account is missing.
- **Chidi asks:** For each unmatched account, the report line. Chidi suggests one with a reason. The person can leave any open.
- **Upload:** The accounts workbook (Excel). Needed to read the lookups and external links.
- **Card:** Matched by the approved mapping, each chosen account, Open accounts, Lined up (count), Workbook gaps. Under the button: "Records Bisi Ade and the time. These choices are for this month only. The approved mapping in Setup doesn't change."
- **Decision:** The person sends for review. Mapping approval is the reviewer's (C4.3).
- **Result:** Mapped balances with lineage and a list of unmatched accounts. Missing is shown as "not matched", never 0.

## C4.2 Add adjustments and check the totals (F04)
- **Ask:** "Add the accrual and the prepayment." / "Compare November with October." / "Do the totals tie after adjustments?"
- **Who / refusal:** A Finance user proposes. The Finance reviewer reviews. Refusal: "You can't approve an adjustment. Adaeze Nwosu, Finance reviewer, does."
- **Needs:** Each adjustment with its evidence, reason, account and period; the approved comparison rule and allowed difference (PSL to confirm).
- **Chidi fills:** Amounts from the evidence, whether each entry balances, net effect, before and after totals, movements against last month with the reason found or "none found".
- **Chidi asks:** About any movement with no reason found.
- **Upload:** The schedule or invoice behind each adjustment.
- **Card:** Each adjustment, Net effect, Trial balance after, Unexplained movement, Allowed difference (PSL to confirm). Under the button: "Records Bisi Ade and the time. Saved as reporting adjustments only. Nothing is posted to QuickBooks."
- **Decision:** The person saves. The reviewer approves. A reporting adjustment is not a QuickBooks posting.
- **Result:** A versioned adjustment register and an unexplained-differences list.

## C4.3 Review source, mapping and adjustments (accounts line, review station)
- **Ask:** "What's waiting for me on the November accounts?" / "Approve the November source and mapping."
- **Who / refusal:** The Finance reviewer. Refusal: "You can't approve the November accounts. Adaeze Nwosu, Finance reviewer, does."
- **Needs:** Accepted source, mapping choices, adjustment register, settings.
- **Chidi fills:** A summary of each, open accounts, flags still showing.
- **Chidi asks:** Only about open items: "Which report line should staff loans go to?"
- **Upload:** None.
- **Card:** Source, Mapping, the open account the reviewer decides, Adjustments, Still flagged, Settings. Under the button: "Records Adaeze Nwosu and the time. Send back goes to Bisi Ade with your reason."
- **Decision:** The reviewer approves or sends back. Chidi never approves.
- **Result:** The factory maps, shares costs and adds up. Chidi then prepares the notes.

## C4.4 Prepare the notes (F05, F06, F08)
- **Ask:** "Prepare the notes for November." / "What's in the liabilities note?" / "Why is payables lower than the ledger?"
- **Who / refusal:** A Finance user prepares; the reviewer reviews. Refusal as C4.3.
- **Needs:** The approved review, mapping, adjustments, account-to-note grouping, unit and rounding rules (PSL to confirm).
- **Chidi fills:** Income, cost and expense totals; cash and other assets; liabilities shown as positives; every account used once; accounts with a sign that doesn't fit.
- **Chidi asks:** How an exceptional debit balance in liabilities should show. Options: negative payable, move it, leave it for the reviewer.
- **Upload:** None.
- **Card:** The three groups of notes with totals, the debit balance, Presentation units (PSL to confirm), Drill-through. Under the button: "Records Bisi Ade and the time. Adaeze Nwosu, Finance reviewer, reviews them. Nothing is posted."
- **Decision:** The person saves for review. Rounding, millions and sign convention: PSL to confirm.
- **Result:** Note snapshots with drill-through to accounts, and a list of exceptions.

## C4.5 Build the balance sheet (F09)
- **Ask:** "Build the balance sheet for November." / "Why doesn't it balance?" / "Show me the equity lines."
- **Who / refusal:** A Finance user drafts; Finance validates equity. Refusal: "You can't validate equity. Adaeze Nwosu, Finance reviewer, does."
- **Needs:** Reviewed asset and liability notes, the asset schedule, the equity schedule, the statement layout (PSL to confirm), balance checks.
- **Chidi fills:** Each line with its source, totals, the difference if it doesn't balance and a labelled guess at its source.
- **Chidi asks:** Who to ask to check the equity. Chidi never adjusts a figure to balance.
- **Upload:** None.
- **Card:** Total assets, Liabilities and equity, Difference, Likely source (my reading), Figures changed (None). Under the button: "Records Bisi Ade and the time. The draft keeps the difference showing. Nothing is posted."
- **Decision:** The person saves the draft with the flag. Equity treatment and publication are Finance's.
- **Result:** A balance sheet snapshot with traceable links and the difference flagged. Chidi rechecks when the equity schedule changes.

## C4.6 Import the budget and compare with actuals (F11, F10)
- **Ask:** "Import the 2026 budget and show November against it." / "Update the budget for December." / "Show actual against budget."
- **Who / refusal:** A Finance user imports. The budget owner (PSL to confirm who) confirms the version. Refusal: "You can't confirm a budget version. Ada Okafor, Finance Lead, does."
- **Needs:** The budget file, approval evidence, version, company, account and period dimensions, the comparison layout and metric definitions (PSL to confirm).
- **Chidi fills:** Rows and months, version, rows missing a dimension, actual against budget by line with the difference in naira.
- **Chidi asks:** For the approval evidence if the file has none. The budget owner is not guessed.
- **Upload:** The budget file (Excel); the approval email or note (PDF).
- **Card:** Budget file, Version, Approval evidence, Budget owner (PSL to confirm), Rows with no business unit, Compared in the income statement. Under the button: "Records Bisi Ade and the time. Keeps the original file and the version. Nothing is posted."
- **Decision:** The person imports; the reviewer reviews the statement.
- **Result:** A budget snapshot tied to each comparison. No prior-month column when no snapshot exists. Percentage definitions: PSL to confirm.

## C4.7 Break down income and handle a manual item (F12)
- **Ask:** "Break down November income by client." / "Move these rows to Kano Agro." / "Does this extra income count twice?"
- **Who / refusal:** A Finance user prepares; the schedules reviewer reviews. Refusal as C4.3.
- **Needs:** The income detail file, reviewed income-note links, duplication and adjustment rules (PSL to confirm).
- **Chidi fills:** Total against the trial balance, groups by client, rows with no client, credit notes, whether a manual item is a move inside income, a reclassification or an addition.
- **Chidi asks:** Whose the unassigned rows are. Chidi never assigns a client by itself.
- **Upload:** The income detail (Excel).
- **Card:** Total income, Clients, Manual item, Kind of change, Total after, Credit note, Rules (PSL to confirm). Under the button: "Records Bisi Ade and the time. Adaeze Nwosu, Finance reviewer, reviews it next. No extra income is added."
- **Decision:** The person saves. An addition to income needs its own separate approval.
- **Result:** A detailed breakdown and a manual-item register with parent and child coverage.

## C4.91 Can't
- **Publish:** Bisi asks to publish the accounts. "You can't publish the management accounts. Ada Okafor, Finance Lead, does. Shall I let her know it's ready?" Chidi also says it isn't ready yet if the balance sheet is out.
- **Not available:** What a named person was paid. "That isn't available to you." Offers the staff costs note.

---

# C5 · Chidi: Fixed assets and schedules

## C5.1 Start the asset schedule from the register (F07, stations 1 to 2)
- **Ask:** "Start the November asset schedule." / "Check the asset register." / "Why don't the costs tie to October?"
- **Who / refusal:** A Finance user starts. The PPE reviewer reviews. Refusal: "You can't start the asset schedule. Ada Okafor, Finance Lead, can. Shall I let her know?"
- **Needs:** The register, the previous approved schedule, additions and disposals with evidence, the depreciation, capitalisation and useful-life policy in Setup (PSL to confirm).
- **Chidi fills:** Asset count, cost roll-forward (opening, additions, disposals, closing), assets with no purchase date, what is new.
- **Chidi asks:** Whether the person has the missing dates or accepts them as unknown. Dates are never guessed.
- **Upload:** The register and last month's schedule (Excel).
- **Card:** Register, Cost roll-forward, New this month, Disposals, Purchase dates, Depreciation rates and rules (read from Setup, not changed). Under the button: "Records Bisi Ade and the time. Keeps both files. Adaeze Nwosu, PPE reviewer, reviews the register next."
- **Decision:** The person sends the register for review. The reviewer approves it.
- **Result:** A register sent for review with unknown dates flagged. Next: the factory prepares the schedule.

## C5.2 Review the asset schedule (F07, station 4)
- **Ask:** "Show me the November asset schedule." / "Approve the schedule." / "Why is depreciation this amount?"
- **Who / refusal:** The PPE reviewer. Refusal: "You can't approve the asset schedule. Adaeze Nwosu, PPE reviewer, does. Shall I let her know it's ready?"
- **Needs:** The prepared schedule, the accounting note, the reviewed register.
- **Chidi fills:** Cost, depreciation and net book value by class, what the undated assets do to the totals, a one-page accounting note. Chidi explains the calculation, it doesn't do it.
- **Chidi asks:** Only if the reviewer sends back: "What should change?"
- **Upload:** None.
- **Card:** Cost, Depreciation, Net book value, Four undated assets, Accounting note. Under the button: "Records Adaeze Nwosu and the time. Send back goes to the preparer with your reason. Nothing is posted."
- **Decision:** The reviewer approves or sends back.
- **Result:** A reviewed schedule and a closing schedule reference for the balance sheet. Assets with unknown dates show "not calculated", not zero.

## C5.3 List the other schedules in the workbook (F13)
- **Ask:** "Which schedules are missing from the accounts workbook?" / "We want more schedules in the monthly accounts." / "What do we need for the loan schedule?"
- **Who / refusal:** The Finance Lead decides inclusion. Refusal: "You can't decide which schedules are included. Ada Okafor, Finance Lead, does. Shall I let her know?"
- **Needs:** The workbook with all tabs and formulas, named owners, normal and exception examples.
- **Chidi fills:** Tabs covered and not covered, what each other schedule feeds, owners named, links to files not supplied, what each still needs.
- **Chidi asks:** Whether monthly performance reporting should be handled separately.
- **Upload:** The accounts workbook (Excel).
- **Card:** Tabs read, Owners named, Links to other files, Still needed per schedule, Monthly performance reporting, Rules and acceptance checks (PSL to confirm). Under the button: "Records Ada Okafor and the time. Nothing is added to the accounts yet."
- **Decision:** The Finance Lead saves the inventory and decides on monthly performance reporting.
- **Result:** A dependency inventory with each schedule's evidence gaps. Chidi offers to draft a request for each owner. The person sends it.

## C5.91 Can't
- **Approve:** Bisi asks to approve the schedule. "You can't approve the asset schedule. Adaeze Nwosu, PPE reviewer, does. Shall I let her know it's ready?"
- **Policy:** "I can't change depreciation rates." Policy lives in Setup under Finance. Chidi offers to ask Ada Okafor, Finance Lead, to look at it.
- **Not available:** A project estimate. "That isn't available to you."

---

# C6 · Chidi: Payroll costs (F16, F17, F18, F19, F20, F21, F35)

## C6.1 Combine the two payroll files (F16)
- **Ask:** "Here are the November payroll files." / "Combine the payroll inputs." / "Start November payroll."
- **Who / refusal:** Finance with payroll start rights (Bisi Ade, Ada Okafor). Others: "You can't start payroll. Ada Okafor or Bisi Ade, Finance, do. Shall I let them know?"
- **Needs:** Both provider files for one period, each with its control total. PSL to confirm whether the person who starts must also be an admitted reader.
- **Chidi fills:** Period, rows per file, control-total check, staff in both files, duplicates, held rows (shown by row number only to non-readers).
- **Chidi asks:** Only what the files do not say (period, currency). If a file can't be read: what was expected and what was found.
- **Upload:** Two files, one per provider. Originals kept; a corrected file replaces by lineage, never overwrites.
- **Card:** Period, each file's people and control total, Combined sheet (complete, held), Held row (amount Unknown, not 0), Who can open rows. Under the button: "Records Bisi Ade and the time. Both original files are kept as received. Adaeze Nwosu, Payroll reviewer, reviews the combined sheet next."
- **Decision:** Finance combines. The review is C6.3.
- **Result:** Combined restricted sheet. Link "Open the payroll run". Offers to draft a note to the provider for the held row (Finance sends it).

## C6.2 Match payroll to HR staff and confirm HR's snapshot (F17, F35)
- **Ask:** "Match the payroll to HR." / "Did HR's list arrive?" / "Who is held?"
- **Who / refusal:** Finance. Refusal as C6.1.
- **Needs:** A combined sheet and HR's read-only staff snapshot with an agreed field list.
- **Chidi fills:** Snapshot date and size, agreed fields only (extra columns ignored and noted), matched count, one-BU check, leave-date check, held rows by number and reason.
- **Chidi asks:** "Did you receive the snapshot from HR?" Then whether to ask HR to check the held rows.
- **Upload:** None. HR supplies the snapshot.
- **Card:** To (Ngozi Eze, HR Lead), Staff to check (count and rows), What HR is asked, Fields I use, Until HR answers. Under the button: "Records Bisi Ade and the time. Sends an internal request only. HR makes any change in its own records."
- **Decision:** Finance raises it. HR owns staff facts. Chidi never edits HR data.
- **Result:** Request with HR; receipt recorded; rows stay held. Next: Adaeze Nwosu reviews.

## C6.3 Review the match and the totals (F17, F18)
- **Ask:** "What's waiting for me on payroll?" / "Approve the match." / "Return the totals."
- **Who / refusal:** The Payroll reviewer (Adaeze Nwosu). Refusal: "You can't approve the payroll match. Adaeze Nwosu, Payroll reviewer, does."
- **Needs:** A match at review; later, totals built from the approved match.
- **Chidi fills:** Matched count, held staff **by name only because she is an admitted reader**, one-BU check; then totals by BU with staff counts and the held staff shown apart.
- **Chidi asks:** Nothing; a reason only if she returns.
- **Upload:** None.
- **Card:** Match: matched, held (each with Why?), business unit, counted in totals. Totals: four BUs, all units, held staff. Under the buttons: "Records Adaeze Nwosu and the time. Return goes back to Bisi Ade with your reason. There is no Reject." Totals add: "Publishing is Temisan Agbeyegbe's step. Only totals go out."
- **Decision:** **Human, the Payroll reviewer.** No "recommended" verdict.
- **Result:** Totals approved. Temisan Agbeyegbe publishes; the recipients confirm receipt.

## C6.4 Bring staff costs into the BU report (F18)
- **Ask:** "Bring November staff costs into the BU report." / "Add payroll to the BU totals."
- **Who / refusal:** The Finance Lead approves included components and output. Others: "You can't add staff costs to the BU report. Ada Okafor, Finance Lead, does."
- **Needs:** Approved payroll totals. Which pay components count and the small-team disclosure threshold: **PSL to confirm**.
- **Chidi fills:** BU totals and staff counts, tie to approved totals, Unknown row for held staff.
- **Chidi asks:** "The totals are approved but not published. Use them now, or wait?" (open question for backend: do BU totals wait for published payroll totals?)
- **Upload:** None.
- **Card:** Four BU rows, Not yet allocated (Unknown), Components counted (PSL to confirm), Who sees it. Under the button: "Records Ada Okafor and the time. Adds staff cost to the draft BU report. Nothing is published."
- **Decision:** The Finance Lead.
- **Result:** Staff cost in the draft BU report (aggregate only). Chidi updates the Unknown row if HR confirms the held staff.

## C6.5 Share the other staff costs (F19, F20, F21)
- **Ask:** "Share the other staff costs by headcount." / "Do the shared-service allocation." / "Where does the executive's cost go?"
- **Who / refusal:** The Finance Lead. Restricted reviewers resolve eligibility.
- **Needs:** The pool, HR's headcount snapshot, and for each key an approved rule version: denominator, exclusions, rounding and residual (F19), a standard ratio (F20), a named exception rule with approval (F21). **None of these three rules is on the boards: PSL to confirm.**
- **Chidi fills:** Headcount split of the pool on matched staff with a conservation check; shared-service pool and exception shown as Unknown.
- **Chidi asks:** Nothing it can decide. It asks PSL, with the person's press, to set each rule.
- **Upload:** None.
- **Card:** Pool, Headcount used, Held staff, Rounding (PSL to confirm), Adds up. Under the button: "Records Ada Okafor and the time. A draft only. It can't enter the BU report until PSL sets the headcount rule."
- **Decision:** Finance saves a draft; PSL sets the rules. The executive is shown as a total only.
- **Result:** Draft saved; three held steps listed; Chidi tells her when each rule is set.

## C6.91 Refusals
- Bisi asks to approve the match: "Adaeze Nwosu, Payroll reviewer, does." Box with "Let Adaeze know".
- Bisi asks what a named person earns: "That isn't available to you." Offer: totals by business unit.

---

# C7 · Chidi: Business-unit reporting (F14, F15, F22, F23, F24, F25, F26, F27)

## C7.1 Split revenue across the business units (F14)
- **Ask:** "Split November revenue by BU." / "Which revenue isn't in a BU?"
- **Who / refusal:** The Finance Lead approves classifications and exceptions. Others: "You can't classify revenue. Ada Okafor, Finance Lead, does."
- **Needs:** Reviewed management accounts and the approved revenue-to-BU map.
- **Chidi fills:** Revenue by BU with source links, total tie, conflicting and unmapped accounts with the evidence for each. It does not pick a winner.
- **Chidi asks:** One question per conflict or gap.
- **Upload:** None.
- **Card:** Four BUs, Unallocated, Total (matches accounts). Under the button: "Records Ada Okafor and the time. Every figure keeps a link to its account line."
- **Decision:** The Finance Lead decides the exceptions. The map is not changed.
- **Result:** Revenue by BU saved; unallocated queue visible.

## C7.2 Work out costs and share the shared costs (F15, F22)
- **Ask:** "Work out the November costs by BU." / "Share the shared costs." / "Is anything counted twice?"
- **Who / refusal:** Finance runs the calculation. The Finance Lead decides direct versus shared. Refusal for others as C7.1 ("calculate BU costs").
- **Needs:** Reviewed cost lines, the BU rule from the rule owner (Temisan Agbeyegbe). A basis per cost type: **PSL to confirm** (the board has one set of shares).
- **Chidi fills:** Direct costs by BU, shared pool by the rule, overlaps held out of both, rule adds to 100%.
- **Chidi asks:** Whether to send now with the open line shown, or wait.
- **Upload:** None.
- **Card:** Direct, Shared, BU rule, Held out, Unknown values. Under the button: "Records Bisi Ade and the time. The rule isn't changed. Adaeze Nwosu, BU reviewer, reviews the totals next."
- **Decision:** Finance calculates. Chidi never edits the rule (Platform 25% to 30% was the owner's change).
- **Result:** BU costs calculated; one overlap line held for the Finance Lead.

## C7.3 Review the monthly totals against the accounts (F23)
- **Ask:** "Review the November BU totals." / "Why don't they match the accounts?"
- **Who / refusal:** The BU reviewer (Adaeze Nwosu). Refusal: "You can't review the BU totals. Adaeze Nwosu, BU reviewer, does."
- **Needs:** Calculated BU totals and reviewed management accounts. Tolerance: **PSL to confirm**.
- **Chidi fills:** Metric-by-metric comparison, the difference traced to the line causing it, open items.
- **Chidi asks:** Nothing. A reason if she returns.
- **Upload:** None.
- **Card:** BU rows, Unallocated, Open gap, Tolerance (PSL to confirm). Under the buttons: "Records Adaeze Nwosu and the time. Return goes back to Ada Okafor with your reason."
- **Decision:** **Human, the BU reviewer.** Chidi never says a gap is within tolerance.
- **Result:** Approved (then Temisan Agbeyegbe publishes) or Returned with the reason in history.

## C7.4 Year to date against budget (F24, F25)
- **Ask:** "Show the year to date against budget." / "Which months are in it?"
- **Who / refusal:** The Finance Lead (budget owner). Others: "You can't set the budget method. Ada Okafor, Finance Lead, does."
- **Needs:** Reviewed monthly snapshots, restated versions, an approved budget version. Prorating method (straight line or seasonal): **PSL to confirm**.
- **Chidi fills:** Months included, restated months (original kept), YTD by BU, budget lineage.
- **Chidi asks:** "Show the straight line as a draft, or hold?"
- **Upload:** None.
- **Card:** Months, Restated months, Budget, Prorating method, Missing months. Under the button: "Records Ada Okafor and the time. A draft only. It can't go into the BU report until PSL sets the method."
- **Decision:** The Finance Lead saves a draft. PSL sets the method.
- **Result:** YTD ready; only the budget comparison held.

## C7.5 Draft the BU chart and commentary (F26)
- **Ask:** "Draft the BU chart." / "Write a few lines on November."
- **Who / refusal:** Finance; approval of presentation and release is the reviewer's and publisher's. Chidi drafts only.
- **Needs:** Reviewed figures. Profit-before-tax definition: **PSL to confirm**.
- **Chidi fills:** Chart specification (revenue and cost per BU, ₦ millions) and 3 points each citing a figure; no causes it can't prove.
- **Chidi asks:** Nothing it can decide.
- **Upload:** None.
- **Card:** Chart, Points 1 to 3, Profit before tax (not shown). Under the button: "Records Ada Okafor and the time. A draft only. Adaeze Nwosu reviews it and Temisan Agbeyegbe publishes."
- **Decision:** Finance saves the draft.
- **Result:** Draft ready for review.

## C7.6 Add a reporting category (F27)
- **Ask:** "Add Cloud services to the BU report." / "Restate last year."
- **Who / refusal:** The Finance Lead puts it forward. Who else decides: **PSL to confirm**.
- **Needs:** A written request, the BU catalogue, effective date and past periods.
- **Chidi fills:** Whether it is a BU or a service line, what it touches, past reports affected.
- **Chidi asks:** "A new BU or a service line?" and "What happens to past months?"
- **Upload:** The written request.
- **Card:** The change, Effective from, Past reports, Business units, Needs setup, Who else must agree. Under the button: "Records Ada Okafor and the time. Changes no report and no map."
- **Decision:** Held for the decision. Any restatement keeps the original and labels the revision.
- **Result:** Sent for decision; Chidi pre-drafts the new map, unused until approved.

## C7.91 Refusals
- Bisi asks to publish BU totals: "Temisan Agbeyegbe, BU publisher, does, after Adaeze Nwosu, BU reviewer, approves."
- Bisi asks who the executive is in the exception allocation: "That isn't available to you." Offer: the total.

---

# C8 · Chidi: Cash forecast (F36, F37, F38, F39, F41, F42, F43)

## C8.1 Pick the cash coming in and going out (F36, F37)
- **Ask:** "Set up the cash in and out for 13 weeks." / "Which invoices are expected when?"
- **Who / refusal:** Finance. Others: "You can't change the forecast inputs. Ada Okafor or Bisi Ade, Finance, do."
- **Needs:** Verified receivables, recurring and newly reported spending, scenario and as-of date. Receipt timing is Finance's choice.
- **Chidi fills:** Open invoices with known amounts, Unknowns kept Unknown, late-payer flags, duplicates counted once, approved versus assumed spending kept apart. Payroll as a total only.
- **Chidi asks:** "Use due dates or add each client's usual delay?"
- **Upload:** None.
- **Card:** Scenario, Money in, Unknown, Late-payer flag, Money out, New spending, Counted once. Under the button: "Records Bisi Ade and the time. Saves a new version of the inputs. No cash moves and nothing is approved."
- **Decision:** Finance chooses.
- **Result:** Input version saved. Next: opening cash.

## C8.2 Set the opening cash (F38)
- **Ask:** "Set the opening cash." / "What's due in the next two weeks?"
- **Who / refusal:** Finance. Refusal as C8.1.
- **Needs:** Bank statements with as-of dates, the accounts and currencies included.
- **Chidi fills:** Balances, coverage statement, stale or foreign-currency accounts left out, near-term bills.
- **Chidi asks:** "Naira only for now?" (**PSL to confirm** the currency scope.)
- **Upload:** One statement per account, kept as proof.
- **Card:** Opening cash, Accounts included, Not included, Next 14 days, Proof. Under the button: "Records Bisi Ade and the time. The statements are kept as proof. No cash moves."
- **Decision:** Finance verifies the scope.
- **Result:** Opening cash saved; forecast calculated for review.

## C8.3 Review the projected balances (F39)
- **Ask:** "Review the cash forecast." / "Why is January lower?"
- **Who / refusal:** The Forecast reviewer (Adaeze Nwosu). Refusal: "You can't approve the forecast. Adaeze Nwosu, Forecast reviewer, does."
- **Needs:** Approved opening cash and inputs. The full calculation chain: **PSL to confirm**.
- **Chidi fills:** Monthly in, out and closing cash with carry-forward, lowest week, Unknowns, the working formula labelled as such.
- **Chidi asks:** Nothing. A reason if she returns.
- **Upload:** None.
- **Card:** Opening cash, Money in, Money out, Closing cash (Why? shows the sum), Lowest week, Unknowns. Under the buttons: "Records Adaeze Nwosu and the time. Return goes back to Bisi Ade with your reason."
- **Decision:** **Human, the Forecast reviewer.**
- **Result:** Approved internal forecast. The group version needs a further review (C8.6).

## C8.4 Record the actuals and match them (F41)
- **Ask:** "Here is the week 1 statement." / "Match the actuals."
- **Who / refusal:** Finance. Refusal as C8.1.
- **Needs:** Bank statement as outside proof. Matching and partial-settlement rules: **PSL to confirm**.
- **Chidi fills:** In and out versus forecast, net difference, matches, unmatched queue, reasons from the statement.
- **Chidi asks:** Only about items it can't match. It does not guess.
- **Upload:** The week's bank statement.
- **Card:** Money in, Money out, Net, Matched, Unmatched, Why it differs, Proof. Under the button: "Records Bisi Ade and the time. The forecast is not changed. Actuals sit beside it."
- **Decision:** Finance records.
- **Result:** Actuals kept beside the forecast; unmatched items offered to the Finance Lead.

## C8.5 Roll unresolved items and move the horizon (F42)
- **Ask:** "Roll December's unresolved items." / "Move the horizon to January."
- **Who / refusal:** The Finance Lead reviews continuing validity and timing. Others: "You can't roll forecast items. Ada Okafor, Finance Lead, does."
- **Needs:** Unresolved items with original dates; the reviewer's revised date and reason.
- **Chidi fills:** Items, how often each has moved, missing bank data, review questions.
- **Chidi asks:** The new date and why; keep 13 weeks?
- **Upload:** None.
- **Card:** One row per item, New horizon, History. Under the button: "Records Ada Okafor and the time. Nothing is cancelled. A new version is made."
- **Decision:** The Finance Lead.
- **Result:** New forecast version; goes back to the Forecast reviewer.

## C8.6 Internal and group versions (F43)
- **Ask:** "Prepare the forecast for the CEO and the group."
- **Who / refusal:** The Finance Lead approves audience and release. Group review: Bola Adeyemi, Group reviewer.
- **Needs:** An approved forecast, recipient lists, field rules per audience. **Group recipients and field rules: PSL to confirm.**
- **Chidi fills:** Both drafts, disclosure check, which fields differ.
- **Chidi asks:** Nothing it can decide.
- **Upload:** None.
- **Card:** Report, To, Customer names, Cash changed (Never). Under the button: "Records Ada Okafor and the time. The factory sends it and checks each receipt. I don't send anything."
- **Decision:** The Finance Lead approves internal. The group version waits for Bola Adeyemi and PSL.
- **Result:** Internal sent by the factory; group held.

## C8.91 Refusals
- Bisi asks to approve the forecast: "Adaeze Nwosu, Forecast reviewer, does."
- Bisi asks which staff are in the payroll line: "That isn't available to you." Offer: the payroll total.

---

# C9 · Chidi: Questions (read-only)

Nothing on these boards records anything. Each answer says where it came from and when.

## C9.1 What's waiting on me
- **Ask:** "What's waiting on me?" / "What do I need to do today?" / "My Finance work."
- **Who / refusal:** Finance. Others see their own work.
- **Needs:** Nothing.
- **Chidi fills:** Invoices ready to prepare, drafts waiting for approval (Ada), overdue to follow up, with amounts.
- **Chidi asks:** Nothing.
- **Upload:** None.
- **Card:** Table: item, project, amount, what to do. Link to each.
- **Decision:** None.
- **Result:** The list with "Updated" time and coverage (5 projects).

## C9.2 What's overdue and since when
- **Ask:** "What's overdue?" / "Who owes us and for how long?" / "Overdue invoices."
- **Who / refusal:** Finance.
- **Needs:** Nothing.
- **Chidi fills:** Each overdue invoice, amount still owed, due date, days overdue, reminders sent; total.
- **Chidi asks:** Nothing. Offers "Draft reminders" (C2.4) and "Prepare the follow-up list" (C2.3).
- **Upload:** None.
- **Card:** Table and total.
- **Decision:** None.
- **Result:** Answer with the date it is as of.

## C9.3 What did a client pay this month
- **Ask:** "What did Harbourline pay this month?" / "April payments from Harbourline." / "Has Harbourline paid?"
- **Who / refusal:** Finance.
- **Needs:** Client and month (this month by default).
- **Chidi fills:** Recorded payments: date, amount, how, reference, who recorded it. Says what is still owed and the next stage.
- **Chidi asks:** "Which client?" only if unclear.
- **Upload:** None.
- **Card:** Table of payments, total, still owed.
- **Decision:** None.
- **Result:** Answer. Only payments Finance recorded; QuickBooks payments not yet recorded are flagged if any.

## C9.4 Which milestones are ready to invoice
- **Ask:** "What can we invoice now?" / "Milestones ready to invoice." / "Anything completed we haven't billed?"
- **Who / refusal:** Finance.
- **Needs:** Nothing.
- **Chidi fills:** Completed milestones that bill a stage and have no invoice yet; drafts waiting; the next milestones coming up.
- **Chidi asks:** Offers "Prepare it" (C1.1).
- **Upload:** None.
- **Card:** Table.
- **Decision:** None.
- **Result:** Answer, with planned end dates for what is coming.

## C9.5 Show an invoice
- **Ask:** "Show me invoice PSL-INV-2026-0001." / "Open Harbourline's first invoice." / "What happened to INV 0001?"
- **Who / refusal:** Finance; the PM sees their own project's invoices as read-only.
- **Needs:** A number or a client and stage.
- **Chidi fills:** Status, what it was for, amount, sent, due, payments, history.
- **Chidi asks:** Nothing.
- **Upload:** None.
- **Card:** Invoice summary with links "Open the invoice" and "Download PDF".
- **Decision:** None.
- **Result:** Answer.

## C9.91 Two things going wrong
1. **No such invoice.** The number is not found. Chidi says so, never invents one, and offers the nearest match.
2. **A source is down.** QuickBooks can't be reached. Chidi says what it can still show (payments Finance recorded, as of a time), what it can't, and offers to try again.
