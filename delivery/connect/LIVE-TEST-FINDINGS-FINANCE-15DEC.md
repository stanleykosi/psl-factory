# Finance lines end-to-end test, 15 Dec 2026 (overnight)

Tested on a local copy (database psl_fin_e2e) built from main at c1a2964e0 (includes #395). Driven through the real staff API as the seeded people; only external providers are outside the test. Chidi's step was run with the app's own worker. Tags: BUG, SETUP, PSL, DESIGN.

**Read first.** Main moved on 17 Dec: commit 28348422e ("Retire the local PSL sample company") deleted the whole PSL demo seed. PR #399 (the seed fix) now conflicts and has nothing left to fix. I did not merge it. Recommend closing #399. Results below are from the main I tested; #396/#397 landed after.
The seed needed two fixes on main at the time: empty recipient list (rejected), then the bid step needs a client recipient. Both are in #399.

Two simplifications: the demo "preparer" accounts hold nearly every permission, so several independence checks pass in the demo and need a re-test with real people. Passwords were not printed.

## Invoice line (pmo-finance/v1) work 29
✅ Prepare: Chidi's draft read; approval by a person; invoice numbered and filed (PSL-INV-2026-0002); work verified. Access: CEO sees nothing (404); the PM cannot start an invoice (404 "This record is unavailable").
Stopped at Send.

**1 · Send and Paid are dead ends for any invoice not made from a signed SOW** (PSL / SETUP)
Why: after issue, Send says "Check the approved tax breakdown before sending a client copy." and the PDF refuses with the same words. Nobody can act on it. The demo invoice shows "Tax breakdown needs confirmation".
Where: apps/finance/invoice_sends.py:73 (`_issue`).
What: say who confirms the tax and where; PSL to give the rule. Demo has no signed SOW (`create_signed_billing_records` finds 0), so stage invoices cannot be tested.

**2 · Wrong message when a payment is refused** (BUG)
Why: recording a payment says "Choose the issued invoice this payment is for." The real reason is the invoice is not a signed-SOW stage invoice.
Where: apps/finance/payment_records.py:66.
What: give the real reason in plain words.

**3 · The Finance Lead cannot record a payment** (SETUP)
Why: Ada gets "Only Finance records payments." The demo has no Finance member, only the no-login preparer.
What: add a Finance member to the demo cast.

**4 · The preparer approved their own invoice** (SETUP, verify)
Why: the demo preparer holds Finance Lead approval; approval is attributed to "Invoice preparer (automated)". Re-test with real roles.

**5 · Demo invoice has placeholder content** (SETUP): client "client-example", service "api-usage", no contact, amount 42.

## FL2 Ledger (finance-ledger/v1) work 34
✅ Reference check: preparer observed the supplied QuickBooks record; Ada refused ("You do not have permission for this action."); preparer cannot review own check (review hold shown); independent reviewer rejected with a reason; recheck, new observation, approved; Chidi's step then verified the work. Trial balance: file added, Chidi's sums match, unknown amounts left out (never 0), accepted. Transactions file added; a row with a blank amount is refused ("Chidi does not treat an unknown amount as 0").
Stopped at "Send unit totals".

**6 · Unit list not set, so units cannot be sent or reviewed** (PSL / SETUP)
Why: "PSL to confirm the business units. Nothing is sent until the unit list is set." Correctly holds only this step. The demo has no unit list for the ledger's company and month.
Where: apps/finance/ledger_stations.py `unit_list`.
What: add a labelled demo unit list.

**7 · Trial balance accepted although debits and credits differ** (BUG, verify)
Why: file totals 750,000.00 debit and 750,000.01 credit were accepted with no warning. The check only compares the file's totals with Chidi's sums.
Where: apps/finance/ledger_stations.py `accept_held`.
What: also flag debit not equal to credit.

**8 · After a reject the page still says "rejected" once the recheck is open; "restart" says "Refresh settled cancelled work"** (BUG, wording)
Where: apps/core/factory_api/ledger.py. What: plain wording; show the open recheck.

**9 · Reviewer shown by sign-in name** (SETUP): "ledger-independent-reviewer-ledger@psl-demo.test" instead of a person's name (also on FL4, FL5).

## FL3 Management accounts (finance-accounts/v1) work 30
✅ Chidi's step ran and stopped at the Finance review task. PSL holds shown on the stations (accounting basis, allowed difference, budget owner, recipients). Ada cannot claim the review.

**10 · The preparer claimed and approved their own accounts review, and the work went to verified** (BUG)
Why: preparer-accounts claimed the task and approved ("work_state: ready"); next worker run set the work verified. Independence expected.
Where: apps/workflows/factory_accounting.py:393 `decide` (no preparer-versus-reviewer check); apps/core/factory_api/work.py `claim`.
What: refuse claim and decision by the person who prepared; show can_claim false.

**11 · Stations lock once the work verifies, before any station was filled in or published** (BUG)
Why: after verification every station command says "This work is stopped." while the page reads "publish_ready false: Save every station before publishing".
What: do not verify before the stations and publish are done, or keep them open.

**12 · Station held list contradicts the header** (DESIGN): "Accounting basis" held on lineup while the header shows basis "accrual".

## FL4 Fixed assets (finance-ppe/v1) work 31
✅ Chidi's step ran and stopped for the schedule review. The preparer and Ada were refused review. The reviewer returned the schedule with a note (shown on the page).
Stopped at the redo.

**13 · Redo after a return gets stuck on codes** (BUG)
Why: a correction with the same register stuck on `ledger_note_required`; with a ledger note it moved to "PPE source/output superseded; create a reviewed successor" and "Action needed", with no button or control. I may have given the wrong inputs; a person would not know which to give.
Where: apps/finance/ppe.py:268; apps/workflows/factory_ppe.py:164 `correct`.
What: say in plain words what is missing and give a control for it.

**14 · An undated asset has a depreciation charge and "ready, no findings"** (BUG, verify)
Why: register lists A1 as undated, yet the schedule shows charge 100.00 and book value 500.00 known.
What: hold the charge (unknown) until a date is given.

**15 · Review needs an evidence id, with a jargon refusal** (BUG, wording): picking the wrong evidence gives "Evidence must match this case and required kind" (apps/pmo/services.py:20).

## FL5 Schedules (finance-schedules/v1) work 32
✅ Chidi's step ran and stopped for review. Preparer refused self-review. Reviewer returned with a note; resubmitting a row worked.
Stopped at the redo.

**16 · After a return the work shows codes and cannot complete** (BUG)
Why: finding reads "duplicate_unresolved:a; child_parent_difference", then "child_parent_difference" after resolving. Not reached approval.
Where: apps/core/factory_api/schedule_work.py; apps/workflows/factory_schedules.py.
What: plain words and the next action. The second row resubmit failed with the vague "This isn't a value that can be used here." (generic oneOf message, apps/core/factory_api/http.py).

**17 · The station page is blank where the schedule page has data** (BUG)
Why: /schedules-stations returns entity and period null and no schedules; /finance-schedule returns entity "synthetic-company", period 2026-10 and two rows. Ada also sees "Schedule values require report access."
Where: apps/core/factory_api/finance_stations.py (schedules_read).

**18 · "Who to ask" lists unrelated system accounts** (SETUP/BUG): the people list shows many "Leadership report inbox/preparer (automated)" accounts.

## FL6 Payroll costs (finance-payroll/v1) work 36
Not driven end to end (ran out of night time). Read only: Ada sees "Totals only"; HR members see "Payroll inputs need review". Restricted-reader access works as designed (CEO and PMs get 404).

## FL7 Business-unit report (finance-bu/v1) work 35
✅ Result review: preparer refused self-decision; reviewer returned with a note; calculate again; reviewer approved. Report: year-to-date and chart saved; preparer refused to review own report; return without a note refused ("Tell the Finance Lead what to change."); approved; published.
Stopped at recipient receipt.

**19 · The report's recipient cannot open the work, so cannot confirm receipt** (BUG/SETUP)
Why: BU manager (the configured recipient) gets 404 on the work and on the stations; "receive" is refused. Ada (Finance Lead) and the CEO also get 404.
Where: work visibility for BU work.
What: let named recipients and the Finance Lead see it.

**20 · Currency shows "TEST"** (SETUP): result currency is TEST, not NGN.

## FL8 Cash forecast (finance-forecast/v1) work 33
✅ Chidi's step ran; the 7-week and 2-month figures calculate. Ada refused review and release. Review returned, then approved, release recorded, publication job confirmed with 1 receipt; work verified.
Passed, with two points.

**21 · Review form has nothing to attach** (BUG)
Why: the page's evidence list (history?kind=evidence) is empty and nothing creates a "forecast_review" record, so the first review is refused "Evidence must match this case and required kind". I made one by hand to continue.
Where: apps/finance/forecast.py:341; frontend useForecastEvidence.ts.
What: let the reviewer record the review without choosing evidence, or offer one.

**22 · The preparer approved their own forecast** (BUG, verify)
Why: the configured Finance approver is "Cash forecast preparer (automated)", the same person who prepared; approval and release both accepted.
Where: apps/finance/forecast.py:337 `review_authority(..., run.actor_id)`.

**23 · Published with no recipients set** (PSL): recipients list is empty yet one receipt was confirmed. Recipients are a PSL decision.

## General
- 24 · CEO and Ada see no Finance work in the queue by default (queue "needs_me" only); the 404s above are the real gap.
- Frontend station pages not loaded (no vitest run; nothing looked wrong in the API).

## Production re-test, 17 Dec (API 1.142.0, signed in as Finance Lead)

✅ Invoice line (work 15, Ogun Fresh Farms "Contract signed"): approved, issued PSL-INV-2026-0001, tax not applied, send recorded, two payments, Paid in full. Contract panel shows ₦9,034,200 left to invoice.

**P1 · The new Finance station lines can't be started on production** (DESIGN, with the backend developer)
- Why: Start work offers Finance Lead six report choices (management accounts, BU financials, receivables, cash forecast, prepare invoice, review invoices). "Generate management accounts" opens the older Finance reports page (/finance/reports, preparation revision 4), not a work item with the FL3 stations. Ledger, Fixed assets, Schedules and Payroll aren't offered at all. /api/v1/work lists only commercial and invoice lines for this user.
- Where: apps/core/factory_api/intake.py `menu_lines()` deliberately drops every `finance-*` line from the launcher when the person has report choices ("Keep native supporting tools available to existing work, off the Finance launcher"; backend developer, 14 Dec, fe46567b2). Role rules (apps/identity/factory_access.py ROLE_LINES) do allow finance-lead to start all of them.
- What: agree with the backend developer whether the Finance launcher starts the station lines (as the FL boards draw) or the report choices hand off into them. Until then the FL2–FL8 stations are only reachable by API.

**P2 · Production's Finance team is one person** (SETUP)
- Why: Setup → Your team → Finance shows only the Finance Lead. Every step that needs a second reviewer (ledger review, accounts review, forecast release) will wait forever.
- What: invite at least one Finance member for testing and real use.

## Production re-test, 18 Dec (after #405–#408)

Signed in as the Finance Lead. Production runs main 549aa0683 (API 1.144.0).

- **P3 (blocker) Finance can't start any input line without a hand-made JSON file.** Where: the monthly hub at /finance/reports, PSL · Organisation, November 2026. What: Ledger checks asks to "Add the ledger reading (JSON)", Fixed asset schedule asks for an "asset register (JSON)" and Schedules for "income detail (JSON)". Why it matters: QuickBooks is connected and Chidi has already read November (141 accounts, 53 entries, through 30 Nov), but the station lines don't use that reading. They only start from a "supplied reading" record, which a Finance person has no way to make. Prepare, Open and the reports all stay blocked.
- **P4 The monthly page opens on a project workspace.** Where: /finance/reports with no case chosen. What: it opened on "Ogun Fresh Farms · order and delivery app" instead of PSL · Organisation. The list also shows Ogun twice, and "Surelinks". Why it matters: monthly reports are company-level, so Finance lands on the wrong books.
- **P5 Reports say "Chidi is preparing this from the available records" while nothing is running.** Where: the Reports row on PSL · Organisation. Why it matters: it reads as work in progress when the reports are actually waiting on the blocked inputs.
- **P6 (small) The Overview custom range opens on December and January.** Where: Overview → Custom. What: it opens on the current and next month, and future days can be picked. Revenue can't be in the future, so it should open on the previous and current month and strike through future days.
- ✅ The Overview custom range picker works on production: two months, quick choices, no browser date inputs.

## Production re-test after #409 (18 Dec, afternoon)

- ✅ P4 fixed: the monthly page opens on PSL · Organisation. ✅ P5 fixed: the reports say what holds them ("Held by the ledger checks"). ✅ The fixed asset register accepts Excel, CSV and PDF.
- **P7 (blocker) The hub points to settings that don't exist.** Where: Ledger checks and Schedules on the November hub. What: "PSL to confirm · The ledger check rules: set them in Setup › Finance rules › Ledger sources" and "The account maps: set them in Setup › Finance rules › Management accounts". Setup › Finance rules lists only two rules (Short payments, Invoice payment terms), with no Ledger sources or account maps section. Why it matters: Chidi has read November and #409 can turn it into the records, but nobody can set the rules it needs, so both lines stay blocked.
- **P8 The JSON upload still shows** next to the "PSL to confirm" item on Ledger checks and Schedules. It should be hidden for Finance (engineers only).
- **P9 Wording.** "make the the ledger reading" has a doubled "the". "What happens next" still lists role words ("the ledger verifier", "the BU reviewer").
- **P10 Setup › Finance rules opens on a project workspace** (Ogun Fresh Farms), not PSL · Organisation.

## Production re-test after #410 (18 Dec, 14:30)

- ✅ Setup › Finance rules shows Ledger sources, Management accounts and Income schedules. The hub links each "PSL to confirm" there, Finance no longer sees a JSON upload for the ledger and schedules, there is no doubled "the", and the stations say "You" or "A second Finance person (not you)".
- ✅ "Draft from QuickBooks" for November reads all 149 accounts (not 141) and gives every one a report line: Assets 70, Liabilities 29, Operating expenses 28, Revenue 6, Staff costs 5, Other income and expenses 5, Equity 4, Direct costs 2.
- **P11 (blocker) No account counts as mapped until it has a business unit.** Where: Setup › Finance rules › Management accounts. What: the draft says "0 of 149 accounts mapped", and every row is "Unmapped · Finance to choose" because no business unit is set. Balance-sheet accounts (banks, liabilities, equity) don't belong to a business unit, but the rules require one on every row. Why it matters: Finance would have to pick a unit 149 times before the maps can be saved.
- **P12 "Postings checked" still reads "Not set · PSL to confirm"** under Ledger sources, instead of "All postings in PSL's QuickBooks", which is already decided.
- **P13 A new business value: "How long a confirmed check stays current"** (Ledger sources). The ledger rules require it, so it's PSL's to give or ours to propose.
- **P14 Small things.** The month defaults to December though the books are read for November. The page header shows the raw workspace code "psl". "Gain on Sales of Asset" and "Staff Advance" show the bank/asset type wording as QuickBooks names them (fine).
- Not saved: no Finance rule was saved on production during this test.

## Production re-test after #412 (19 Dec, Finance Lead)
- ✅ Hub: Ledger checks is no longer held for November or December ("Check the ledger" enabled). December's Schedules can start ("Draft the mapping"). November's Schedules needs that month's income detail rules (the saved rules are for December; "Use these maps for" offers November).
- ✅ Chidi's November draft (149 accounts): 103 balance-sheet rows Company-wide; BaaS revenue share, POS device financing and BaaS expense → BaaS; IT services → IT Services; other income, investment income, gains and both taxes → Company level; 25 operating costs → Shared costs pool; 5 staff costs → Staff costs pool. Left for Finance: app build, app maintenance, implementation, cost of apps developed, cost of implementation, depreciation, amortisation.
- ⚠️ Already saved on production before this re-test, by the Finance Lead account on 18 Dec 17:51 (not by us): Ledger sources v1 (a Finance treatment statement and 7 days current), Management accounts v1 for December (3 accounts), Income schedules v1 for December. To confirm who saved them and whether the treatment text is PSL's booking guide.
- P15: Staff-related costs suggested as operating expenses: 13th month, productivity bonus, ITF, NHF, NSITF, group life assurance. PSL's BU sheet has an "Other staff cost" row. Fix: widen Chidi's staff words (engineering proposal).
- P16: Depreciation and amortisation get no suggestion. PSL's BU sheet splits them with opex, so Chidi could suggest the Shared costs pool.
- Still waiting, as expected: fixed asset register upload; payroll from HR; second Finance person for reviews.

## Production: November map saved, ledger check started (19 Dec 06:05, Finance Lead)
- ✅ Account maps v2 saved for November 2026: 142 of 149 accounts. Chidi's suggestions accepted. Share capital and Share premium moved from Liabilities to Equity (QuickBooks types them Long Term Liability; PSL's April balance sheet lists both under Equity). Left unmapped for Finance: app build, app maintenance, implementation, cost of apps developed, cost of implementation, depreciation, amortisation.
- P17 (blocker): the hub hides "Check the ledger" while any input is missing something. With the fixed asset register missing, the page switches to "This month at a glance", whose tiles have no buttons. Why: Finance cannot start the ledger check (which doesn't need the register) until the register is uploaded. Where: MonthHub.tsx `focus` → `Glance`. What: keep each input's own action on its tile in the glance view. Started work 18 through the same call the hidden button makes.
- P18: Ledger station 1 treats Chidi's whole QuickBooks month reading as one transaction. It asks "Found in QuickBooks?" for reference "quickbooks-month-2026-11", says "Chidi can't see QuickBooks" (he read it), shows Amount "Not recorded", and asks for proof. Why: Finance can't answer it truthfully and it contradicts the hub. Where: /work/18 station 1. What: for a QuickBooks month, station 1 shows what Chidi read and the Finance Lead confirms it; no lookup, no proof.
- P19: Ledger page shows the QuickBooks company ID in its subtitle, a CONFIRMED badge on a step that is still waiting, and "Await exact supplied observation or independent Finance decision" as the stuck reason. Use plain words.
- Not done: nothing was chosen at station 1 ("Found in QuickBooks" is a fact only Finance can state).
- P20 (authority gap, PSL/design engineer to decide): on production nobody can confirm ledger step 1. The Finance Lead role deliberately has no "verify ledger" permission (factory_access.py: "verification and review stay with their own authority"), work 18 reports can_observe=false, and no Setup screen grants it. The FL2 boards show a Finance team member confirming and a different person reviewing, with the Finance Lead owning the line. Needed: decide who verifies ledger checks (a named Finance member, or the Finance Lead), add that person on production, and give Setup a way to grant it. Not changed overnight (authority rule).

## Production re-test after #413 (19 Dec 10:30, Finance Lead)
- ✅ P17 fixed: the December hub's glance tiles keep their own buttons ("Check the ledger", "Remind HR", "Prepare the report", "View progress") while the asset register is missing.
- ✅ P18/P19 fixed on work 18: step 1 shows "Chidi read November 2026 from QuickBooks on 17 Dec 18:00: 141 accounts, 53 entries, through 30 Nov 2026", with company, month, read time, accounts, entries, read-through and Complete. No QuickBooks lookup, no proof, no amount. Subtitle reads PSL · Organisation; badge WAITING; stuck reason in plain words.
- P21: with no "verify ledger" permission (P20) the Confirm button is simply missing, with no word on why or who can. And the side panel still ends "This check was confirmed" though nothing is confirmed. Fix: show the button disabled with who may confirm; drop the stale line until a check exists. Held until P20 is decided, since the wording names who confirms.

## Production re-test after #414 (19 Dec 12:00, Finance Lead)
- ✅ P21: "Confirm November’s books" now shows disabled with a reason, and the side panel no longer says "confirmed" before any check exists.
- P22: the Finance Lead still sees the button disabled, with "Only the Finance Lead can confirm the books." Why: the ledger readback works out can_observe from stored grants only, while the actions count the role too; #414 gave the permission through the role. Where: apps/core/factory_api/ledger.py detail(). What: use the same role-aware check (can). PR #415.

## Production re-test after #415 (19 Dec 12:20, Finance Lead)
- ✅ P22: "Confirm November’s books" is enabled for the Finance Lead (can_observe true). Not pressed yet: it records that the books were checked, so it waits for the design engineer's OK.
- P23: the side panel still says "Reviewed by · Must be someone else". With the 19 Dec decision (the Finance Lead reviews her own work), it should say she can review it herself. Sent to the Finance-Lead-reviews builder.
- Noted: "PSL to confirm · 1: Who may post in QuickBooks. Chidi never posts. Which roles can is not set yet." This is PSL's to decide and doesn't block confirming.

## November books confirmed on production (19 Dec, Finance Lead, design engineer's OK)
- ✅ Pressed "Confirm November’s books" on work 18. The laptop's network dropped during the request, and the page showed "We couldn’t confirm that this was recorded. Check the page before trying again." The readback shows it was recorded once: check 1, state found, Chidi's reading 182, period 2026-11. Not pressed again. The uncertain-result message worked as designed.
- Work 18 is now at "Review the check". Approve is off for the Finance Lead ("You confirmed it. You can’t review your own confirmation"; hold independent_reviewer_required) until #417 is live.
- Note: the check pins treatment evidence 177, the Finance treatment text saved on 18 Dec. Whether that is PSL's booking guide is still to confirm.

## Production re-test after #417 (19 Dec 14:50, Finance Lead)
- #417 is live; the "different person" hold is gone (review_hold_code null).
- P24: Approve is still off and no review options are offered. Why: none of the Finance "who reviews" rules has ever been set on production. Read-only check: F01.review_authority (ledger), SCHEDULES.review_authority, F07.review_authority (assets), BU.review_authority and F18.review_authority (payroll) all show "MISSING No activated component version". These rules name the reviewers. They can only be set through the admin's generic typed-policy flow, which needs an uploaded owner decision; Setup › Finance rules (the Finance Lead's page) has no "Who reviews" section. Where: apps/core/factory_api/visibility_settings.py draft_policy; Setup › Finance rules. What: needs a decision on how reviewers get named.
- P25: the review panel says "Independent · You didn’t confirm it" though the Finance Lead confirmed it (readback self_review false); the panel's own reason line still says "A second Finance person reviews; it can’t be the person who confirmed." Fix together with P24.

## Reviewer rules set on production (19 Dec, Design Engineer · Admin, design engineer's choice)
- Owner decision: delivery/connect/decisions/finance-lead-reviews-2026-12-19.pdf, uploaded as file 28 and recorded as owner decision 189 (ref PSL-FIN-REVIEW-2026-12-19). The network dropped mid-request; a read-only check showed it was recorded once.
- Set, checked and switched on, one version each, each naming the Finance Lead (user 11), with the different-person setting on (the Finance Lead is exempt, per #417):
  - 447 F01.review_authority (ledger checks)
  - 448 SCHEDULES.review_authority (income, inventory)
  - 449 F07.review_authority (register, basis, schedule)
  - 450 BU.review_authority (all six purposes)
  - 451 F18.review_authority (payroll costs, Finance side, all five purposes)
- Network drops during BU and payroll left 450 at "validated" and 451 at "draft". Each was read back and continued from its recorded state; no duplicates.
- Still unset (not reviewer rules): F01.conflict_rules, F07.source_rules, F44.source_rules, F21.allocation_rules. They hold their own lines (asset sources, business-unit sources and allocation) until PSL's values are in.

## Production re-test after the reviewer rules (19 Dec 16:45, Finance Lead)
- ✅ P24: work 18 "Review the check" is "Your turn" for the Finance Lead; the server offers approve and reject, marked as her self-review.
- ✅ P25: the panel says "Independent · You confirmed it. As Finance Lead you can also approve it." (fixed by #417).
- P26: Approve stays off until the reviewer chooses "Reviewed against". The list shows all 25 owner decisions on the workspace as "Policy decision · version 1 … 25", with no titles or dates, so she can't tell which one applies. Why: the review asks for the evidence the decision rests on and lists every policy_decision document. Where: the ledger review panel (frontend LedgerStations review evidence picker; readback choices in apps/core/factory_api/ledger.py `choices`). What: preselect the owner decision behind the active ledger reviewer rule (here 189 / version 25, "PSL-FIN-REVIEW-2026-12-19"), show each document's reference and date, and keep the rest behind "Choose another".
- The slow, flaky laptop connection repeatedly broke page sections ("We couldn’t load this part of the page"). The server answered 200 throughout; the failures were all local network errors.

## Approve refused on production (19 Dec ~16:45, Finance Lead, work 18)
- P27: pressing Approve (version 25 chosen) returned 403 "You do not have permission for this action". Read-only server check: check 1 was started and confirmed by the Finance Lead (user 11), and no decision was recorded. A later retry was cut off by the network; a second server check showed still no decision.
- Why: the ledger workflow repeats the different-person rule itself (apps/workflows/factory_ledger.py: the approve command, the line's final verification and the agent's issue list), and #417 only taught the domain rule (apps/finance/ledger.py authority) about the Finance Lead. The page asks the domain rule, so it offered Approve; the command then refused it.
- Why CI missed it: GitHub's backend checks run a fixed list of test files (.github/workflows/backend-checks.yml SUITES); tests.test_finance_month_books, which holds the Finance Lead ledger test from #415/#417, is not on it.
- Fix (in progress, branch fix/ledger-finance-lead-approve): the three workflow checks use finance_lead_self_review like the domain rule; the waiting text says "Waiting for Finance to review the check."; add tests.test_finance_month_books to the CI list.
- Not changed: apps/finance/recognition.py (revenue recognition) still has its own different-person rule without the Finance Lead exception. Flagged as a follow-up.

### 20 Dec 00:00 · November's ledger check approved on production (after #420)
- **Done:** the Finance Lead approved November's ledger check on work 18, choosing owner decision 189 (version 25). Recorded once: decision 1, approve, by the Finance Lead, marked self-review. Nothing posted to QuickBooks (`posting_performed: false`). Work 18 is finished and verified.
- **Hub (Monthly Finance reports, November 2026):** Ledger checks now READY, "Reviewed 20 Dec". Management accounts 1 of 3 inputs ready (waiting on fixed asset schedule and schedules). Cash forecast 1 of 1 inputs ready, "Ready to start".
- **P28 (new) · Why:** after approving, the work page still says the line is waiting and still offers the decision. **Where:** work 18 (Ledger). The header badge says WAITING and station 02 "Review the check" says Waiting, while the server says the line is finished and verified. The right panel still shows Approve and Send back with the red "Choose the evidence you reviewed against", and the evidence list stays open under an APPROVED panel. The status line reads "Supplied incumbent verification needs revalidation" and the next step "Read-only observation cannot execute a domain command…" (technical text). **What:** once the check has a decision, show stations 01–02 Done and the badge Finished, replace the buttons with "Approved by Finance Lead · 20 Dec 00:00", hide the evidence list, and say in plain words what's next (trial balance on the hub).
- P26 (unlabelled "Policy decision · version N" list) is still open.

### 20 Dec 21:45 · P28 fixed on production (#430, API 1.149.0)
- Work 18 as the Finance Lead: steps 01 Check a transaction and 02 Review the check show Done, 03 Trial balance shows "Your turn" (badge YOUR TURN), status "Verified", next step "Check Chidi's read of the trial balance, then accept it."
- Review the check opened: APPROVED, "Finance Lead approved it · 20 Dec 00:00", receipt "Decision · Approved", "This check is finished. The trial balance is next. Nothing is posted." No Approve, Send back or decision list; the read offers no review options.
- P26 (decision list by reference and date, rule's decision picked) is live but only shows while a check waits for review; it will be seen on the next ledger check. Covered by the page tests.

### 20 Dec 22:40 · Trial balance from Chidi's QuickBooks read, live on production (#433, API 1.150.0)
- Work 18 as the Finance Lead: step 03 Trial balance shows "Chidi's read of the trial balance" (DRAFT), read from QuickBooks on 17 Dec 18:00: 141 accounts, accrual basis, QuickBooks' totals equal Chidi's sum (difference none), nothing left out, no repeated rows. "Accept this extract" is enabled; "Upload an export instead" is offered. Not accepted yet: waiting for the design engineer's go-ahead.
- Small polish noted (P29): Period shows "2026-11" instead of "November 2026", and "Read from QuickBooks" labels two rows (the read and its time).

## 21 Dec · Business units from the account maps (#437) on production

- #437 merged as efed4a4d1. Main CI passed and production serves API 1.151.0.
- **P30 · Step 4 still asks for an upload on work 18.**
  - Why: the account maps on production are set for December 2026 (version 4, saved 19 Dec 10:50 during testing). The maps name one month at a time, and work 18 is November, so the step can't use them and falls back to upload.
  - Where: Setup › Finance rules › Management accounts. "Use these maps for November 2026" is offered there.
  - What: either switch the maps back to November in Setup (one action, a Finance rules change on production, so waiting for the design engineer), or change the code so each month uses the maps saved for that month.
- **P30 fixed (21 Dec):** the design engineer approved switching the account maps back to November. They are now version 5, for November 2026, set 21 Dec. Work 18 step 4 then filled from the maps.
- **P31 · Step 4 used year-to-date amounts. Fixed in #438 (ad3dc2a20, API 1.151.1).**
  - Why: the trial balance is year to date, but the step says "this month's costs", and PSL's BU sheet has a column for each month.
  - What: each cost is now its November figure from the read's month-by-month profit and loss.
  - On production: 27 cost accounts with November activity. 3 are in a unit, 24 are shared, none are unplaced and none are at company level.
- **P32 · An empty loading box sits under the station strip on work 18.** Grey placeholder bars stay after the page loads. It's polish and not fixed yet.
- **P33 · Step 4 shows only totals when the maps place everything.** There is no list of which account went to which unit or to shared, so Finance can't check the placements before sending. Not fixed; it needs a design decision.
- **Sent and approved (21 Dec 16:59):** Finance Lead sent November's unit proposals (0 changes from Chidi) and approved the totals. Units plus shared equal the ledger; nothing without a unit. All 5 ledger steps Done.
- **P34** Why: a finished line still shows "Why it is stuck. Current configured supplied evidence required" (a raw diagnostic) above the station. Where: work 18 header after step 5 approval. What: hide the stuck banner when the line is done; never show raw hold codes.
- **P35** Why: the fixed asset "What happens next" says "A second Finance person (not you)" for both reviews, but PSL's Finance Lead does every review (decision 20 Dec). Where: Monthly reports hub, Fixed asset schedule panel. What: say "You, or another Finance person" like the ledger review does.
- **P36** Why: the hub's "What just changed" stops at 20 Dec and doesn't show today's unit totals approval. Where: Monthly reports hub. What: list the units send and approval.
- **P37** Why: Finance can't confirm the Schedules account mapping. After "Draft the mapping", Schedules shows "Confirm the account mapping", but the link goes to the hub's single needs panel, which always shows the fixed asset register. Where: Monthly reports hub, Schedules card. What: show the clicked input's panel and give the confirm a working button. Added to the P32–P36 fix.
- **21 Dec 18:30 after #443 (API 1.152.0):** P34 to P37 checked live. Today's unit actions now show under "What just changed". The Schedules panel now shows its own Confirm button, and confirming the mapping worked.
- **P38** Why: "Confirm the account mapping" says "Check it, then confirm it" but shows nothing to check. Where: hub, Schedules panel. What: show or link the drafted mapping.
- **P39** Why: "Prepare the schedules" opens work 51, "Income detail and schedule inventory", with 5 steps (the hub promised 6, starting at Inventory). The page shows only raw holds: mapping unknowns, "Current Finance rule review missing: D06.account_bu_maps" and "Configure explicit report source-total requirement and tolerance". There is no station UI or button. Where: work 51. What: draw the line to the FL5 boards, put the holds in plain words linked to their fix, and find why the account maps review reads missing.
- **PSL to confirm:** the source-total check for reports (whether a source total is required, the allowed difference, and the allowed business-unit difference). Not set; we don't invent it.
- **21 Dec 20:00 after #445 (API 1.153.0):** work 51 now shows the Schedules steps (Investigate done, Prepare waiting), with plain holds linked to their fix. Setup has "Report checks on the source total", left unset for PSL.
- **P40** Why: "Why it is stuck." joins full sentences with "; " and repeats the held list. Where: work 51 header. What: one short line, or hide it.
- **P41** Why: the 19 rows each say only "Treated as disaggregation.", and the header shows a raw QuickBooks id. Where: work 51. What: show each row's name and amount in plain words, and say "From QuickBooks".
- **P42 (blocking)** Why: the account maps review hold links to Setup, which has no review button, and the hub no longer offers the confirm once work 51 exists. Where: work 51 hold, hub, Setup. What: a working "Confirm the account maps" action where the hold is.
- **P43** Why: the "accounts not placed or amounts not known" hold doesn't say which accounts or what to do. Where: work 51. What: list them and link to the maps editor.
- **22 Dec after #449 (API 1.154.0):** work 51 now says "Held for 3 reasons, listed below." It lists 8 held accounts with links, and rows show name and amount with "From QuickBooks".
- **P46 (blocking, needs admin):** no "Confirm the account maps" button for the Finance Lead. The page says only the Finance Lead or a named reviewer can confirm, so D05 has no Finance reviewer rule for the account maps (purpose mapping) naming the Finance Lead. Same fix as 19 Dec (rules 447–451): an admin signed in as Design Engineer · Admin switches on a reviewer rule for the account maps naming the Finance Lead, through the typed-rule API.
- **P44** Why: rows show raw amounts ("-945157.00 NGN"). Where: work 51 rows. What: format as naira with thousands separators, like the rest of the app.
- **P45 (question for the design engineer):** 8 profit-and-loss accounts with no figure in QuickBooks' November profit and loss read "The amount is not known". Should an account QuickBooks shows with no postings that month count as no activity (₦0, labelled "No postings in QuickBooks this month"), or stay unknown? It touches the "unknown is not zero" rule, so it's not decided.
- **P46 cause and fix (22 Dec, Design Engineer · Admin signed in):** the reviewer list (D05.decision_action_matrix v6) had Finance entries only for invoice, invoice correction and source, none for the account maps (purpose mapping). The Finance Lead already holds the Finance role, so no code change was needed. Registered reference 1100 (finance-maps-review:2026-12-22, the v6 content plus a mapping entry: Finance may approve, return or reject, own work allowed), on owner decision 189 (PSL-FIN-REVIEW-2026-12-19). Drafted, checked and switched on as version 8 (configuration 484); v6 is superseded. Undo: revoke 484 in policy configurations. The leftover validated v7 (432, same as v6, from 18 Dec) is untouched.
- **22 Dec, Finance Lead on work 51:** pressed "Confirm the account maps for November 2026"; toast "Account maps confirmed." The maps hold is gone (P46 closed). Step 2 now shows "Your turn". P44 is live: rows show "−₦945,157" style amounts.
- Left: 2 holds. The 8 accounts with no amount are waiting on the P45 decision, and the source-total check is PSL's to set. Step 2 has no button while these hold.

## 23 Dec, 14:19, production API 1.154.0, as Finance Lead (read only)

- **P47 (blocking, backend developer):** QuickBooks is off on every Finance page. Why: #455 makes production refuse QuickBooks unless PSL_QBO_TOKEN_KEY is set, and it is not set. Where: `apps/finance/intuit_connection.py` ready(). What it breaks: the monthly page has no books, account names show as bare numbers on work 51, no new read can be made, and P45 cannot redraw November's mapping. The stored reads and the connection record are still there. Fix: set the key on the API and the worker, then run `reencrypt_qbo_tokens`. No setup note for the new key was found outside the code.
- **P48:** Setup › Accounting connection still says "Connected" while QuickBooks is refused. It should say what is wrong and who fixes it.
- **P49 (blocking for the cash forecast):** Finance has nowhere to add a forecast. The card's button opens the project page, which has no forecast on it. The only way in is a technical JSON text file through Chidi. The FL8 boards draw Chidi preparing the money in, money out and opening cash for Finance to change.
- **P50:** the Cash forecast button text, "Add it in the Finance workspace", spills out of its card on desktop.
- Checked and working: monthly page loads, work 18 all 5 steps Done, work 51 opens.
- P45: all 8 held accounts on work 51 are income or cost accounts with no figure in any month, so the ₦0 rule covers all of them once QuickBooks is back.

- **P47 fixed 23 Dec 14:31:** key set on the API and worker, saved login re-encrypted, books and account names back. A fresh QuickBooks read is not tested yet.

## 23 Dec, local end-to-end test with made-up November figures (main 9c3dc591c, in progress)

- ✅ Ledger finishes start to end, once its reviewer rule exists. Totals agree by hand. PM and HR refused. Pressing twice records once.
- **P51 (blocker) Schedules is held for every month after January.** Where: apps/finance/month_books.py, trial_balance_csv (closing balances, year to date) against income_body (the month's sales). What: compare like with like. Confirmed by reading the code; production's November will hit it after the zero button.
- **P52 (blocker) Saving the "must match" check reopens the account maps confirmation, and Confirm then always says the mapping changed.** Where: month_books.mapping reuses the older draft without checking it is current. Do not set the check on production until this is fixed.
- **P53 (blocker) Fixed assets cannot finish from an uploaded Excel register.** Opening depreciation, useful life and closing totals are left unknown, no screen can fill them, and the result is then compared with all assets, not only fixed assets. Where: apps/finance/register_file.py, apps/finance/ppe.py.
- **P54 (blocker on a new setup) Reviewer rules for the ledger, schedules and accounting reviews have no screen or set-up command,** and the page wrongly says to invite a second person. Production has some of these set by the Admin on 19 Dec; the rest need checking.
- **P55 Approve without a reason is refused for the asset register,** though the screen asks for one only when sending back.
- **P56 Management accounts and the Business-unit report never offer Start while an older request is "waiting"** (production, read only). Fixed by the "go ahead and list what is missing" build.

### Finished 23 Dec 16:45 (local, made-up November figures)

| Line | Finished? | What stops a real user |
|---|---|---|
| Ledger | Yes | Its reviewer rule has no screen (P54) |
| Fixed assets | Only with workarounds | P53 |
| Schedules | Only with workarounds | P51, P54 |
| Payroll costs | No | P57 |
| Management accounts (monthly report) | Yes | Needs sales answers and files for pay, cash and budget; being built |
| Business-unit report (monthly report) | Yes | Needs a split, sales and pay; being built |
| Receivables | Yes | Bills and settlements come as files |
| Accounts and Business-unit station pages | No | P58 |

- ✅ By hand: trial balance, depreciation, unit profit, year-to-date profit, balance sheet and receivables all agree with the reports.
- ✅ Missing figures never show as ₦0 and no total comes from an incomplete set. A new input makes a new version and keeps the old one.
- **P57 (blocker) Payroll cannot be started by anyone.** HR's Start work list is empty and no role holds the payroll actions. Where: apps/identity/factory_access.py. Not urgent: HR's payroll is expected next year.
- **P58 The station pages for Management accounts cannot be finished:** the Finance Lead lacks the adjust, budget and publish actions, and the work waits for a setting nobody can enter.
- **P59 One unsplit shared cost blanks every unit figure, and the split set in Setup is ignored.** Where: apps/finance/report_statements.py. In the reports build.
- **P60 Approving a report with gaps says "You do not have permission"** when the reason is missing figures. In the reports build.
- **P61 The Finance Lead cannot correct or replace a held schedule or asset register** (no manage action).
- **P62 (found in review of #466, not live) A cash forecast month with nothing recorded shows ₦0.** Why: one payment in January makes February and March read ₦0 out, so their closing balances look too high. Where: apps/finance/forecast.py, calculate. What: a month with no record is unknown until Finance adds a row, or adds ₦0 to say none is expected. #466 is held until this is fixed.
- **P63 (laptop only) Two file-reading tests always fail on a Mac.** Why: the file reader sets a memory limit (RLIMIT_AS) that macOS refuses, so the reader stops with "Document could not be read within the processing limits". Where: apps/agents/document_parser.py, _limits. GitHub and production run Linux and are not affected. It also means the Excel and PDF register upload can't be tested in a local app on this laptop.
- **P64 (URGENT, production down for everyone since the 15:00 deploy on 23 Dec) No page can load an account.** Why: #461 stopped trusting Railway's proxy unless PSL_TRUSTED_PROXIES is set on the API. It isn't, so Django sees every request as insecure and redirects it to the same address forever; the browser then blocks it. Where: config/settings.py and apps/core/ingress.py; docs/runbooks/railway.md names the setting. What: set PSL_TRUSTED_PROXIES on psl-production-api. Evidence: every connection to the API came from 100.64.0.x (20 addresses seen in 20 seconds); with 100.64.0.0/10 a secure request answers 200 with the right visitor address, and an outside address is still refused (tested in memory, nothing saved). Railway's public docs do not state the range. Waiting for the design engineer's yes, because it is a production security setting.
- **P64 fixed 23 Dec 21:50.** Production loads accounts again. Checked: secure visits answer 200, plain http redirects once, a forged header changes nothing. The Finance Lead's session was still signed in.
- **P65 Browsers that opened the site during the outage stay stuck.** Why: they saved the permanent redirect. Where: frontend/src/api/client.ts. What: every API request skips saved answers (PR #472). After it is live, a refresh is enough. Until then: clear the site's data, or use a private window.
- ✅ P45 on production: work 51 lists the eight accounts with no postings and offers one button. Not pressed: best done after the Schedules fix (#469) is live, because the year-to-date comparison (P51) would hold the schedule again.
- **P51, P52, P54, P61 merged 23 Dec (#469).** Not yet checked on production. Next on work 51: Setup › Finance rules › Who reviews Finance work (Admin, only if a row says no one is named), then the ₦0 button (Finance Lead).
- **P66 Management accounts and the Business-unit report may show the year so far as the month's income and costs.** Why: a mapping from QuickBooks carries trial balance amounts, which for income and costs are year to date. Where: analysis.py, mapping.py, accounts_stations.py (found by reading, not yet proved). What: the reports build proves it with a test and fixes the month column, or reports the options.
- **P55 merged 23 Dec (#471).** Approving a register needs no reason; the register's own file is attached as the evidence. Not yet checked on production or on screen.
- **P53 paused for a decision.** An Excel register still cannot finish, and finishing it needs many PSL values per asset. PSL's own April workbook does not use a register: its fixed assets page is worked out from QuickBooks balances by type of asset (start of the year, additions, depreciation, end of the month). November's stored read already holds the start-of-year and month-end balance of all 29 fixed asset accounts. Proposed: Chidi fills the schedule from QuickBooks; the register becomes optional.
- **P66 answered from PSL's workbook:** their income statement shows year to date and the single month side by side. Sent to the reports build.
- P51 on production (read-only look): of November's six income accounts, four have month figures and two had nothing posted; none are unknown.
- **#469 is live on production (API 1.157.0).** Work 51 looked at as the Finance Lead:
  - **P67 The ₦0 row is unreadable.** Text overlaps and the button runs under the side panel; the greyed button gives no reason; the banner is jargon. Where: SchedulesStations.tsx. What: PR fix/schedule-row-layout.
  - **P68 No one is named to review the account mapping.** Where: Setup › Finance rules › Who reviews Finance work, first row. What: the Admin presses "Name the Finance Lead for all missing". The ₦0 press may be refused until then.
  - **P69 Every line stops when its starting record is over 24 hours old.** Why: max_age_seconds is 86400 on every line's execution setting, an engineering default (D-218), not a PSL rule. Read on production: all lines, 24.0 h; work 51's record is 29 h old, the Ogun minutes' (work 12) 283 h. This is finding 67 for every line. What: raise it to 31 days, as decided for the ledger check on 18 Dec, with a recorded command like raise_execution_allowance (#348). Needs the design engineer's OK.
- **P67 checked on production 23 Dec 23:24:** the ₦0 list reads clearly, nothing overlaps, and the greyed button says what it waits for. **P70 (small):** the 19 income rows show as minus amounts with "A breakdown row."; income should read as money earned, in plain words. Where: the income station's Rows list.
- **Reports (#473) reviewed 23 Dec 23:50.** Approval holds when figures disagree and lets only listed gaps through. Added a note to a unit's cost line when part of that cost belongs to no unit (it could read ₦0.00 with no word). **Older failure, not from #473:** tests.test_report_publication_guard ...gives_their_steps_back fails on main too (0 != 3) and CI does not run it; the test expects a database error to escape the worker.
- **P71 Management accounts, performance:** the line adds monthly periods that hold year-so-far figures, so it may count months twice (read in the code by the builder, not run). Check before testing that line.
- **#473 is live on production (API 1.160.0, 24 Dec 00:03).** November's page opened as the Finance Lead: Management accounts and the Business-unit report both say "Can go ahead" with what comes from the books and what is missing. Nothing pressed.
  - **P72 November's balance sheet would be empty, for two reasons.** Why: (a) 10 balance sheet accounts have no report line; 4 of them hold money. (b) 14 accounts are not in QuickBooks' opening trial balance, and position needs both balances ("Supply both balances for each mapped account"). The openings QuickBooks does list add up to 0.00 exactly without those 14, so together they were nil. Where: Connected books for (a); ledger_schedules.materialise for (b). What: the Finance Lead chooses the 10 lines; (b) count as ₦0 with a label, like P45, if the design engineer agrees. Read-only check, nothing saved.
  - **Shared-cost split:** already in Setup for Nov and Dec 2026 and it matches the percentages in PSL's own BU financials file, so it is no longer a question for PSL.

  - **P73 A finished ledger check expires, and takes every report with it (production, 24 Dec 18:33).** Why: Setup's ledger rule says a confirmed check stays current for 7 days (saved by the Finance Lead account on 18 Dec; our suggestion was 31), counted from Chidi's QuickBooks read of 17 Dec 18:00, and the same limit is applied after the Finance Lead has approved. Where: `finance/ledger.current` (used by `report` and `factory_ledger.verify`), `month_books._fresh`, then `month_hub.ledger_checked` since #475 to #477. What: work 18 shows "Needs attention", Management accounts, Business-unit report and Cash forecast went back to "Needs the ledger checks". Raising the setting alone does not bring it back: a check is tied to the exact version of the rule, so a new version also voids it. Even at 31 days a closed month would reopen by itself. Proposed: once approved, a month's check stays finished unless QuickBooks changes; the age limit applies only up to approval. Needs the design engineer's yes (it changes a Finance control). The November forecast test waits for this.
- **P74 (24 Dec, tests only):** tests.test_chat_processes ConversationalGuideTests.test_process_list_selection_and_no_insert_from_trigger_guide fails now and then on GitHub ("queued" instead of "answered" for the reply "1"). Same code passed on the PR and failed on main. Cause not proven; the chat finds the previous message by its time, so a clock step could do it. It blocks a deploy when it happens.
- **P75 (24 Dec, production, work 52):** the cash forecast says "Customer money owed: 0 items". Chidi only uses invoices sent from PSL Factory. November's stored books hold money owed to PSL and bills and taxes PSL owes, and the page never mentions them. Fix: show those balances as "in the books, not placed yet", each with a way to add it with an expected month. Never place or total them for Finance.
- **P76 (24 Dec, production, work 52):** Chidi finished in about a minute, but the page kept saying "Chidi is working" until it was reloaded. Fix: follow running work on every Finance station page.
- **P77 (24 Dec, production):** a cash forecast cannot be calculated or approved. (a) `D10.forecast_inclusion_rule_id` has no version in force and needs hand-made technical evidence to set. (b) No one is named to review a forecast: the Finance reviewers list does not cover it. (c) In the code: a forecast from the 1st of the month counts as "historical" on any later day, and its approval depends on today's date, so it would expire overnight.
- **P78 (24 Dec, production, Fixed asset schedule for November, as Finance Lead; nothing confirmed or approved).** The card says "Ready to start" and no longer asks for a register, and the page opens at step 1. **Why:** Chidi left 29 of 39 accounts "Not placed yet" although most names are clear (apps, receivables, investments, one misspelled office equipment account), and 11 of the 39 are ₦0 at the month end. **Where:** `apps/finance/asset_books.py` `suggest` and `accounts`. **What:** PR on `fix/asset-account-suggestions`. Also seen: the balance sheet check cannot run until every account is placed; depreciation in the income statement and the change in the accumulated balances do not match (shown on the page, does not block approval; Finance to explain).
