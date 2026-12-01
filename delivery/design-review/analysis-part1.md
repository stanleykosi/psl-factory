# Design review part 1: SCR-01 to SCR-30

Source: fidelity checker output (side-by-side images, report.json) and a reading of the board files. 264 boards listed (439 checked boards overall, of which these screens are a part); 61 have capture_ok = false (interaction boards that stopped early, unmapped boards, or pages that landed on an error/empty state instead of the board state). Counts in the JSON repeat the screen-level differences on each state board, so use the "unique issues" below to plan fixes.

## Shared across screens (one fix each)

1. **Top bar right side (every screen).** Board: plain text "Name · Role", Start work button first. Page: Alerts bell with red count (plus a "3 need you" pill for Finance Lead), account button "Name · Role ▾", Start work at far right. Medium.
2. **Work-item pages carry extra chrome the boards do not have.** "Overview | History" switch and an ACTION NEEDED / WAITING tag at the right of the title (SCR-02, 25, 26, 27, 28, 30), and a Journey / Delivery / Milestones / Documents / Money / Registers / Actions tab row (SCR-25, 28, 30). Medium.
3. **Status tag wording and colour.** Board "AWAITING FINANCE DECISION" (red tint), page "WAITING" (amber); page uses amber where the board uses red for decide/stopped states (SCR-01, 02). Medium.
4. **Project/RFP work items are rebuilt as generic stacked section cards** instead of the board layout (SCR-25 write form, 26 requirements table, 27 costing sheet, 28 minutes, 30 issue follow-up). Missing the inline forms, right side panels and agent notes. High; this is the biggest gap in the group.
5. **Page titles are bigger.** 40px on desktop (board 32-36), 26px on phone (board 20-24). Low, but visible on every screen.
6. **Phone chrome.** Board: "← Parent" back link, mono context label and orange "Start". Page: "Back to Parent" or "Menu / PSL FACTORY" bar plus bell. Low/medium.
7. **Breadcrumb wording.** "QUEUE / ..." on the board becomes "MY WORK / ..." on the page; project-scope boards start "PROJECTS / LAGOON HEALTH". Low.
8. **Active tab in the top bar.** Board marks the section (My work, Projects, Overview) active with an orange bar; many pages (work-item routes, SCR-16, 26, 27) show no active tab. Low.
9. **Extra paging and timestamp lines.** "As of ...", "Show more", "Load more", "Rows per page" appear on the page and not on the board. Low.
10. **Filter button missing on list boards** (SCR-11, 29, 20 and others) and chips lose their outline. Medium/low.
11. **Money format.** SCR-27 shows "25000000.00 NGN" where the board shows "₦31,500,000.00". High on that screen; check other money cells use the same formatter.
12. **Wrong state captured.** SCR-03 ceo/cto, SCR-08, SCR-09 error, SCR-19, SCR-21 deactivate show a "not open to you / not found / choose a milestone" page instead of the board state. Likely wrong persona or record in the capture; check before treating as built gaps.
13. **Motion.** Nothing in this group animates station changes, drawers or step progress; see motion-audit.md items 1 (station slide), 3 (overlays), 5 (mascot pose). Relevant to SCR-04, 05, 24, 27.

## SCR-05 Assistant: how sending and working look (board vs page)

**Board (SCR-05-desktop-working, -mobile-working).** The agent's reply while it works is a single blue-outlined card that doubles as a progress checklist. Header "WORKING · STEP 3 OF 5" (mono caps). Five lines: two ticked in blue checkboxes with a mono source line under each ("AWARD LETTER · 04 DEC", "RESPONSE v3 · COSTING v2"); the current one in bold with a half-filled square and source line ("ENGINEERING 210D · SECURITY 18D"); two pending lines in grey with square numbers 4 and 5. Under the card, one plain sentence from the agent ("Working on it. I will show the packet here when it is ready. Nothing is decided until you confirm the PM and register the engagement."). On the phone the card gets a header row with the agent avatar, task title "Building the planning packet", "Tola · PMO agent · step 3 of 5", a WORKING tag, and a footer "Started 14:02". The left list row shows "Working · step 3 of 5". The composer stays usable, with an up-arrow Send button.

**Page.** The same moment is one white box with a black outline: "Working on it" in bold and "Started 26 Nov 10:00 WAT" beside it. No steps, no ticks, no step count, no source lines, no agent sentence, no avatar header or footer on the phone. The Send button becomes a three-square busy glyph and a line under the composer reads "Waiting for the current answer before the next question." The code explains why: while a message is pending the thread inserts one placeholder step (`WORKING_STEP`) and the full card is only drawn on phones when real steps exist (`Thread.tsx`, `pending.ts`). The left list row shows a small WORKING tag with no step count.

**After the reply (-thread).** Board: "3 STEPS · DONE" card with three ticked lines and mono source lines, the answer, source chips, an "Invoice draft" card (Amount, To, Due terms, Template, Start this invoice, Edit draft). Page: agent name, one answer sentence and chips; no steps card, no draft card, no action buttons. The composer lacks the context chips (@Harmattan Bank ×), the "+" attach and "@ Mention" buttons and the four suggestion chips. The page shows a big conversation title above the thread, which the board does not have.


## SCR-01 My work (queue)

Closest of the queue screens. The page has more tabs than the board (8 vs 4), a Started column with "Updated ..." lines, a rows-per-page footer and a bell; the board is calmer with a coloured station bar and an avatar line in the State cell.

- **HIGH · missing · Whole body below tabs.** Board: "WHERE YOUR WORK IS" overview, "CHIDI IS DRAFTING", "WAITING ON THE CLIENT" groups and OTHER PEOPLE panel for a user with 9 started items Page: Page shows plain empty state (no groups)
- **HIGH · layout · Tab strip.** Board: 4 tabs: Needs me, Waiting on others, Done, Unassigned Page: 8 tabs: Needs me, Waiting on others, Started by me, Active, Decisions, Exceptions, Unassigned, Verified; "Done 28" is missing (called Verified)
- **HIGH · missing · Tabs and search.** Board: Unassigned tab, search and filter row for a Lead Page: Not on the page
- **MEDIUM · layout · Filter panel.** Board: Panel with Line chips (4 + "Show all 25 lines"), Project, State, Waiting on selects, Clear, "Show 2 items", active chips under the toolbar, 2 OF 4 ITEMS Page: Page opens a FILTER panel with Line (4 chips), Project, State, Clear, "Show 3 items"; no Waiting on select, no active-filter chips row after applying (capture stopped at click)
- **MEDIUM · extra · Table footer / page bottom.** Board: Table ends after the last row Page: "All 3 showing", ROWS PER PAGE 10/20/50 control and "As of 10 Nov 10:42" line added
- **MEDIUM · wording · Table column header 4.** Board: "AGE" with "2h" Page: "STARTED" with "2h" plus an "Updated 10 Nov 09:12" line and a second person name line (e.g. "Chidi Okafor")
- **MEDIUM · style · State cell.** Board: Red/amber tag "AWAITING FINANCE DECISION" with a small agent avatar before "You · Finance Lead" Page: Shorter tag "WAITING" in amber; no avatar; tag colours differ (board uses red tint for decide, page amber)
- **LOW · style · Station bar ("Where on its line").** Board: Current station segment is red/orange; other done segments black Page: Current segment amber/brown on the waiting row; same layout otherwise
- Capture did not reach the state or no page mapped: SCR-01-empty-concepts, SCR-01-floor-concepts (2 boards).

## SCR-02 Work item (invoice and other lines)

Header, ownership strip and station track match well. The decision area on the page is cut down to a single "Open the decision" button; the board has the full inline decision (note, Approve, Return, Reject). Page adds an Overview/History switch.

- **HIGH · missing · Right column "Station 4 · Finance review" panel.** Board: Inline decision: Amount, Basis, To, Version, Note field "(required to return or reject)", Approve v2 (blue), Return, Reject Page: Only the facts and one blue "Open the decision" button; no note field, no three-way decision on this page
- **HIGH · missing · Tabs and panel.** Board: Documents 2 tab, document row lagoon-uat-signoff.pdf, "Download history (CSV)" Page: Not on the page
- **HIGH · missing · Right panel.** Board: "Issue and send INV-0412" and "Set by PSL's tax rule"; "APPROVED · READY TO SEND" tag Page: Not on the page; page says "READY TO CONTINUE"
- **HIGH · missing · Page body.** Board: "Ask for access" button and audit note "This attempt is recorded in the audit history" Page: Not on the page
- **HIGH · missing · Side panel.** Board: "Tell the PMO Lead" action Page: Not on the page
- **MEDIUM · missing · Decision options "It arrived. / It didn't arrive. / I can't tell yet.".** Board: Three outlined choice cards in the side panel Page: Page puts them as white buttons with dark bars and 700 weight in the main area (phone)
- **MEDIUM · extra · Top right of page.** Board: Nothing Page: "Overview | History" segmented switch and a work-item tab bar; an extra grey band under the content (page taller than board)
- **MEDIUM · wording · Status tag next to title.** Board: "AWAITING FINANCE DECISION" (red tint) Page: "WAITING" (amber)
- Capture did not reach the state or no page mapped: SCR-02-desktop-evidence-asked, SCR-02-desktop-evidence-supplied, SCR-02-desktop-returned, SCR-02-mobile-evidence-asked, SCR-02-mobile-evidence-supplied, SCR-02-mobile-returned (6 boards).

## SCR-03 Decision (approve / return / reject)

The page is a different, stricter decision screen: it has an evidence-radio step and disabled buttons, and lacks the status strip and the Chidi source banner. Several variant states land on a "This decision isn't open here" error instead of the board's state.

- **HIGH · state/behaviour · Whole page.** Board: CEO decision COM-0233 "Final costing · Kora Logistics" with TOTAL ₦38,400,000, MARGIN 31%, step 3 of 4 Page: Page shows "This decision isn't open here ... Open the work item" error (capture used the wrong user / no such task)
- **HIGH · missing · Basis panel.** Board: "This decision needs a Finance Lead. You can read it" with Ada Okafor named, DECISION · INV-0412, amount and basis Page: Page has a short "This decision needs a finance reviewer. You can't approve, return or reject it" and a comment box
- **HIGH · missing · Main area, above the facts card.** Board: Six-step status strip DRAFTED v2 / REVIEWED Waiting / APPROVED / SENT / RECEIPT / VERIFIED Page: Not on the page
- **HIGH · missing · Below the facts card.** Board: Blue banner "Chidi · Finance agent. Drafted this from 3 sources ... See his steps" Page: Not on the page
- **HIGH · extra · Right "Your decision" panel.** Board: Note field, Approve v2 (blue, enabled), Return, Reject (red outline), "Preview: a newer version arrives" link Page: Adds "Evidence you are relying on" radios and a 0 / 2000 counter; Approve/Return/Reject are all greyed out until evidence is chosen; no preview link
- **HIGH · missing · Page body.** Board: "WAITING FOR REVIEW" status, "INVOICE V2 · ₦4,250,000.00", panel "You prepared this invoice, so someone else decides" Page: Page shows the normal decide panel with evidence radios and Approve/Return/Reject; the "you prepared this" block is not shown
- **MEDIUM · missing · Page.** Board: Status strip DRAFTED / REVIEWED You / APPROVED 10:47 / SENT Next ..., "Next step" explanatory paragraph, STILL WAITING ON YOU list Page: Capture reached: shows "You approved · 21:36", WORK / YOU DECIDED / DECIDED rows, Next decision, Still waiting 2; status strip and "Chidi will issue it" explanation missing
- **MEDIUM · missing · Compare table.** Board: "Version 2 replaced / Version 3 current" table with changed values highlighted, Chidi note "Redrafted it from the updated client record" Page: Capture reached: shows the table and "Review version 3"; Chidi note missing; field colour treatment of changed value missing
- Capture did not reach the state or no page mapped: SCR-03-desktop-payment-exception, SCR-03-done-concepts, SCR-03-mobile-payment-exception (3 boards).

## SCR-04 Start work drawer (interaction boards, no score)

Compared by the scripted capture and the board text. The page drawer lists 10 lines with different titles and no "Describe it to Tola" help; the form step has different fields. 16 of 34 captures stopped early because the capture script could not click the named line.

- **HIGH · layout · Step 1 list "Choose a line".** Board: 6 lines, each with a plain "when" caption (From a completed milestone, After a meeting, ...), "Not sure which line? Describe it to Tola" link, and a footnote about roles Page: 10 lines with the line description as caption (Friday report for a client...); no Tola help link; lines the user cannot start yet are shown with "Not available here yet. Open in the full form"
- **HIGH · layout · Step 2 form (Minutes example).** Board: Project, Meeting, Audience (Internal/Client), Proof file Page: Project, Template, Meeting (optional), Audience, "Notes file" with "Uploads are closed / Choose a project first", Reference; no Proof row
- **MEDIUM · missing · Step 2 form, below fields (Invoice example).** Board: "WHAT HAPPENS NEXT: 7 stations ..." panel with "See the full invoice journey" link Page: Not captured on the page for the lines that were reached
- **LOW · wording · Step 1 heading.** Board: "LINES YOU CAN START · 6" and "Step 1 of 2" Page: "LINES YOU CAN START · 10" and "Step 1 of 2"
- Capture did not reach the state or no page mapped: SCR-04-desktop-accounts, SCR-04-desktop-bu, SCR-04-desktop-escalation, SCR-04-desktop-forecast, SCR-04-desktop-incident, SCR-04-desktop-ledger, SCR-04-desktop-payroll, SCR-04-desktop-ppe ... (22 boards).

## SCR-05 Assistant (conversation)

Page frame and panels are close, but the agent's working state is much simpler than the board (see below). The input bar is missing the Attach and @ Mention buttons and the suggestion chips; the left list shows 11 conversations instead of 5 under a TODAY heading.

- **HIGH · missing · "Can't" answer block.** Board: Zainab can't share an individual salary: ACCESS · payroll (restricted), "Show staff-cost totals", "Ask HR Lead for access" buttons Page: Page shows "Tola · PMO agent: I couldn't complete this" with no action buttons (different conversation)
- **HIGH · missing · Whole thread.** Board: Invoice draft card, then "Started INV-0415. It's now at Finance review" confirmation with next action Page: Page shows a "Started planning" conversation with a plain "The planning work is started" line; no draft/started receipt card
- **HIGH · layout · Agent answer with steps.** Board: After a reply: "3 STEPS · DONE" card with three ticked lines each with a mono source line (MILESTONE · HB-M2, SIGNED SOW v2 · stage 2, CLIENT · Harmattan Bank), then the answer paragraph, source chips and an "Invoice draft · Harmattan Bank · Milestone 2" card (Amount, To, Due terms, Template, Start this invoice, Edit draft, Next: Finance review) Page: Page shows only the agent name, the answer sentence, two chips (Weekly report, Ojo Foods) and "Answered 26 Nov 10:00 WAT": no steps card, no draft card, no action buttons
- **HIGH · layout · Agent turn while working (desktop).** Board: A bordered blue "Working" card: header "WORKING · STEP 3 OF 5", then a 5-line checklist: two ticked (Read the award letter, Pulled the approved response and costing, each with a mono source line like "AWARD LETTER · 04 DEC"), the current one in bold with a half-filled square (Matching team estimates to the scope), and two grey numbered pending items (4 List what is still unknown, 5 Hand the packet to you); below it one sentence "Working on it. I will show the packet here when it is ready. Nothing is decided until you confirm the PM and register the engagement." Page: One white box with a black border: bold "Working on it" and "Started 26 Nov 10:00 WAT" on one line. No steps, no step counter, no ticks, no source lines, no agent sentence. The send button shows a three-square busy glyph and a line below the composer: "Waiting for the current answer before the next question."
- **HIGH · missing · Composer bar.** Board: Row: "+" attach, "@ Mention a project or record", mic, black Send arrow; 4 suggestion chips below (Create an invoice, Draft a SOW, Ask about a project, Ask about pay) Page: "Choose sources" button, a paperclip, mic and a Send button; no @ mention and no suggestion chips; helper line "Waiting for the current answer before the next question."
- **HIGH · layout · Left conversation list.** Board: "+ New request", TODAY label, 5 two-line items ("Drafted · ready to start", "Working · step 3 of 5") Page: "+ New conversation", 11 items each with avatar, 3 meta lines and a coloured ANSWERED/WORKING/CAN'T ANSWER tag; no TODAY group; list runs past the screen; "As of ... 11 conversations loaded" line added
- **MEDIUM · missing · Composer.** Board: Context chips inside the input (@Harmattan Bank ×, #Milestone 2 ×) above the placeholder Page: No chips shown; "Choose sources" button instead
- **MEDIUM · missing · Hand-off note.** Board: "Invoices are prepared by Chidi, the Finance agent, so Tola passed this to him." Page: Not on the page

## SCR-06 Factory floor (overview)

The page rebuilds the floor as grouped lines with 5 empty boxes and "Not available yet" tags, where the board shows a compact 8-row board with real station tracks and a count tag per line. KPI numbers differ and the Month-end/Cash/Payroll rows are missing.

- **HIGH · layout · Line rows.** Board: 8 flat rows (Pre-sale, Planning, Release, Closing, Invoices, Month-end, Cash and BU, Payroll), each with an agent avatar, name + subtitle, a station track with dark/orange squares and a status tag (1 WAITING, ON TRACK, 2 PROBLEMS) Page: Grouped sections (Pre-sale, Invoices, Other lines) with line names as headings, 5 empty squares for every line, "NOT AVAILABLE YET" tag and an "Open work" link; only 5 lines shown, Payroll, Month-end, Cash, Planning, Release, Closing are not on the page
- **HIGH · state/behaviour · Station tracks.** Board: Squares filled by where work is: dark = holds work, orange = needs a person Page: All squares empty (no fill); the live data is not drawn on the track
- **HIGH · layout · All exceptions table.** Board: 4 columns (What happened, Work, What's being done, Who acts) with 3 rows Page: Table is missing on the page; only a heading, "See all exceptions" link and two paragraphs of help text
- **LOW · wording · KPI strip.** Board: IN PROGRESS / NEED A PERSON / STOPPED / VERIFIED THIS MONTH, each a plain number Page: Same labels; 4th card adds "Nov 2026" sub-line; extra "Counted from all 44 items you can see" line under the strip
- **LOW · wording · Header caption.** Board: "FACTORY FLOOR · LIVE" Page: "FACTORY FLOOR · UPDATED 23 Nov 10:30 WAT"
- **LOW · motion · 3D / flat floor switch.** Board: Flat and 3D floor toggle only Page: Same toggle; 3D floor has no station-slide motion (see motion-audit.md item 1)
- **LOW · wording · Phone top bar.** Board: "← Parent" back link and orange "Start" button (some boards a mono context label) Page: Page shows "Back to X" or a Menu + PSL FACTORY bar, plus an Alerts bell; "Start" present
- **LOW · style · Phone page title size.** Board: 20-24px Page: 22-26px
- Capture did not reach the state or no page mapped: SCR-06-overview-concepts (1 boards).

## SCR-07 Project: delivery journey

Close in structure. Gaps are the invoices-verified tile strip, the route-A summary line and the Tola panel text; extra Delivery/Journey tabs and a "Figures may be partial" note on the page.

- **HIGH · missing · Side panel.** Board: Tola · PMO agent card with "Prepare for release" action Page: Not on the page (no agent card)
- **MEDIUM · missing · Summary strip.** Board: "PM Tunde Bello · Route A from RFP-0031 ·" line and an INVOICES VERIFIED tile (1) with PAID / Finance tracks Page: Not on the page
- **LOW · extra · Tabs row.** Board: Single project tab strip Page: Extra Delivery | Journey segmented control and "THE WHOLE JOURNEY, OLDEST FIRST" caption, "Figures may be partial." note
- **LOW · wording · Phone top bar.** Board: "← Parent" back link and orange "Start" button (some boards a mono context label) Page: Page shows "Back to X" or a Menu + PSL FACTORY bar, plus an Alerts bell; "Start" present
- **LOW · style · Phone page title size.** Board: 20-24px Page: 22-26px

## SCR-08 Document: SOW review (PMO Lead)

The captured page is a "Not open to you" error, not the SOW review. Everything on the board is absent in the capture (project tabs, review panel, returned note). Treat as a capture/permission mismatch first, then re-check.

- **HIGH · state/behaviour · Whole page.** Board: SOW-0198 v2 "Awaiting PMO Lead review" with project tabs (Journey, Milestones, Documents, Money, Registers, Actions), "Amounts match costing" check and a Return/Approve panel Page: Page shows "NOT OPEN TO YOU. It belongs to a project you don't have access to" with a "Back to projects" link; the board state was not reached (signed in as a PM without access)
- **HIGH · missing · Project tab strip.** Board: 6 project tabs with counts Page: Absent
- **HIGH · missing · Returned variant.** Board: "RETURNED TO PM" box with the PMO Lead's quote and "v2 is kept as returned" Page: Absent (same error page)
- **LOW · wording · Phone top bar.** Board: "← Parent" back link and orange "Start" button (some boards a mono context label) Page: Page shows "Back to X" or a Menu + PSL FACTORY bar, plus an Alerts bell; "Start" present
- **LOW · style · Phone page title size.** Board: 20-24px Page: 22-26px

## SCR-09 Payroll import (Finance canvas)

Page is much taller than the board (1520px vs 940px) and is a different layout: there is no table of imported files; the error board state shows "payroll record wasn't found" instead of the import error.

- **HIGH · layout · Main area.** Board: Restricted-payroll header, a files table with FILE / ROWS / CHECKED / PROBLEMS columns (142/142, 139/139) and an explanation panel Page: Stacked cards (Payroll provider export, HR staff list) with "What's wrong / What happens" blocks and capital headings; no table
- **HIGH · state/behaviour · Error state.** Board: "Import payroll inputs: We couldn't read this file", What we expected / What we found, Upload again, Download template Page: "This payroll record wasn't found. Back to the project": wrong error shown (capture likely hit a missing record)
- **MEDIUM · missing · Top bar nav.** Board: Overview, Setup and "Ngozi Eze · HR Lead" Page: Overview/Setup not shown; bell and "Amaka Obi · HR"
- **LOW · wording · Phone top bar.** Board: "← Parent" back link and orange "Start" button (some boards a mono context label) Page: Page shows "Back to X" or a Menu + PSL FACTORY bar, plus an Alerts bell; "Start" present
- **LOW · style · Phone page title size.** Board: 20-24px Page: 22-26px

## SCR-10 Queue list (full)

All board elements present. Differences are page-only extras (Show more, "As of", "list may be incomplete") that push the page 150px taller than the board.

- **LOW · extra · Below table.** Board: Table ends Page: "8 shown so far", "Show more" button, "As of 23 Nov 12:00" and "This list may be incomplete. Some work could not be read" notice
- **LOW · style · Top bar and search.** Board: Active tab Overview white with orange bar; search text black Page: Overview grey, no bar; search text #1F2427
- **LOW · wording · Phone top bar.** Board: "← Parent" back link and orange "Start" button (some boards a mono context label) Page: Page shows "Back to X" or a Menu + PSL FACTORY bar, plus an Alerts bell; "Start" present
- **LOW · style · Phone page title size.** Board: 20-24px Page: 22-26px

## SCR-11 Project registers

Mostly matching. The board has a Filter button and a state tab outline style; the page differs in header caption and some cell text; mobile loses the severity bars.

- **MEDIUM · missing · Search row.** Board: Search plus "Filter" button Page: Search only; Filter button missing
- **LOW · style · Register tabs (Issues / Changes / Emergencies / RFPs).** Board: Outlined chips with counts Page: No outline
- **LOW · wording · Caption above title.** Board: "REGISTERS · LAGOON HEALTH" Page: Breadcrumb "PROJECTS / LAGOON HEALTH" plus Delivery | Registers switch
- **LOW · style · Column header and tag text.** Board: Mixed case Page: Capitals on the page (tags)
- **LOW · wording · Phone top bar.** Board: "← Parent" back link and orange "Start" button (some boards a mono context label) Page: Page shows "Back to X" or a Menu + PSL FACTORY bar, plus an Alerts bell; "Start" present
- **LOW · style · Phone page title size.** Board: 20-24px Page: 22-26px

## SCR-12 Project money

Page replaces the board's stage-by-stage money table with an explanatory layout; figures like Verified 03 Nov and "Finance tracks" are missing.

- **HIGH · missing · Money table.** Board: "REPORT · LAGOON HEALTH · PROJECT MONEY", stage rows (Stage 1 · kick-off ₦3,000,000 Verified 03 Nov; Stage 2 · UAT ₦4,250,000 Awaiting Finance decision; Stage 3 ...), "Every figure links to the record it came from" Page: Page has "Each figure shows where it comes from" text and fewer rows; verified dates, "Finance tracks" and the awaiting-decision tag are missing
- **LOW · style · Title size.** Board: 34px Page: 36px
- **LOW · wording · Phone top bar.** Board: "← Parent" back link and orange "Start" button (some boards a mono context label) Page: Page shows "Back to X" or a Menu + PSL FACTORY bar, plus an Alerts bell; "Start" present
- **LOW · style · Phone page title size.** Board: 20-24px Page: 22-26px

## SCR-13 Setup: roles, rules, delegation (Admin)

Same Setup page family, but the page is built as a flat table of rules with 7 tabs; the board has Roles first with a held-work table and an "Assign Finance Lead" side panel. Admin top bar differs (no Start work).

- **HIGH · missing · Roles tab (board default).** Board: Roles table (Finance Lead Nobody yet HOLDING 1 ITEM, Design Lead, PMO Lead ... SET) and right panel "Assign Finance Lead · Lagoon Health" with Person, Starts, warning, "Assign and resume held work" Page: Page opens on Rules with a flat 10-row rules table; Roles tab is first in the strip but no assign panel is shown
- **MEDIUM · layout · Tab strip.** Board: 4 tabs: Roles · 2 missing, Rules · 13 open, Delegation, Alerts Page: 7 tabs: Roles, Rules 2, Costing rule, Delegation, Payroll visibility, Staff accounts, Templates; no Alerts tab, counts differ
- **MEDIUM · state/behaviour · Delegation validation.** Board: Inline errors under required fields after Save Page: Capture did not reach Save; not verified
- **LOW · missing · Top bar.** Board: Start work + More ways to start and "Ada Okafor · Finance Lead" Page: Admin sees no Start work button; bell and "Ada Okafor · Admin ▾"
- **LOW · extra · Page body.** Board: Nothing Page: "PSL Nigeria" subheading and a yellow "2 rules aren't set yet" warning bar
- **LOW · wording · Phone top bar.** Board: "← Parent" back link and orange "Start" button (some boards a mono context label) Page: Page shows "Back to X" or a Menu + PSL FACTORY bar, plus an Alerts bell; "Start" present
- **LOW · style · Phone page title size.** Board: 20-24px Page: 22-26px
- Capture did not reach the state or no page mapped: SCR-13-desktop-validation, SCR-13-mobile-validation (2 boards).

## SCR-14 Done / verified list

The page is a plain list view; it misses the My work header, the tab strip and the "Verified / This month" filter chips.

- **HIGH · missing · Header and tabs.** Board: "My work" title, caption "46 RECORDS YOU CAN SEE · UPDATED 10:42", tabs Needs me 3 / Waiting on others 2 / Done 28 (selected) Page: Not on the page
- **HIGH · missing · Active filter chips.** Board: "Verified" and "This month" chips with remove buttons and "Clear all"; "6 OF 28" count Page: Not on the page; "Show more", "As of 23 Nov 12:00" instead
- **MEDIUM · style · Name text colour in top bar.** Board: #C8CDD0 grey Page: #1F2427 (dark on dark)
- **LOW · wording · Phone top bar.** Board: "← Parent" back link and orange "Start" button (some boards a mono context label) Page: Page shows "Back to X" or a Menu + PSL FACTORY bar, plus an Alerts bell; "Start" present
- **LOW · style · Phone page title size.** Board: 20-24px Page: 22-26px

## SCR-15 Alerts and settings

Alerts list lacks the search/filter row and the "4 ALERTS" count; the settings page misses the table of when and how people are alerted; the account page is 6113px long vs 700px.

- **HIGH · layout · Account menu board.** Board: Short dropdown opened from the name: Finance Lead email, Alert settings, My roles, Delegate while away Page: Page renders the whole Setup area (6113px tall) behind the menu; menu content not found
- **MEDIUM · missing · Alerts list header.** Board: Search and Filter controls, "4 ALERTS" count Page: Not on the page; page adds a "Today, 30 Nov: 3 need you" sentence and NEEDS YOU group headings
- **MEDIUM · missing · Settings table.** Board: Table WHEN / WHATSAPP / EMAIL / TIMING with rows like "A decision is waiting for me: Straight away" Page: Not found by the checker (settings rows present as switches); Save button is grey until a change, board shows blue
- **LOW · style · Back link.** Board: White "← Home" on dark Page: Blue underlined link
- **LOW · wording · Phone top bar.** Board: "← Parent" back link and orange "Start" button (some boards a mono context label) Page: Page shows "Back to X" or a Menu + PSL FACTORY bar, plus an Alerts bell; "Start" present
- **LOW · style · Phone page title size.** Board: 20-24px Page: 22-26px
- Capture did not reach the state or no page mapped: SCR-15-desktop-email, SCR-15-desktop-whatsapp, SCR-15-mobile-email, SCR-15-mobile-whatsapp (4 boards).

## SCR-16 RFP outcome, client response, SOW signature, team input

The record forms on the page are plain single forms; the board places them inside the RFP workspace (tabs for Requirements / Team input / Pricing / Submission / Outcome). Outcome boards show a different layout. 10 interaction states did not get clicked.

- **HIGH · missing · Outcome.** Board: "Won · handed off to engagement" with engagement receipt and "Building the planning packet · step 3 of 5 · WORKING" progress card on phone Page: Only a short "Won" panel; no progress card
- **HIGH · layout · Outcome tab.** Board: RECORD THE OUTCOME form: result choices, "What Tamarind Loans told us", date, award amount, award letter file Page: Page: Outcome form with team list (Engineering given, QA given, Security missing ...) and different labels; "SUBMITTED 26 NOV" tag missing
- **HIGH · layout · RFP workspace frame.** Board: Title "Tamarind Loans · loan origination RFP", deadline and PM tags, 5-tab strip (Requirements 64, Team input 2/4, Pricing, Submission, Outcome) above the form Page: Standalone page "Record department input" with breadcrumb "QUEUE / PLAN A PROJECT / PLN-0031 · STATION 2 OF 3"; no tab strip, no deadline/PM tags
- **HIGH · layout · Team input form.** Board: 4 team buttons (Engineering, QA, Security, Product) with a red line "Security and Product haven't given input yet", Estimate (person-days) field and a proof file Page: 2 team buttons (QA, Infrastructure), Who gave it dropdown, checkbox "I confirm this input came from the team named above", disabled grey Record input; no estimate field
- **MEDIUM · state/behaviour · Outcome/validation/success state.** Board: Outcome choice, validation messages or success receipt as drawn Page: Capture could not click the control; page still at the form; not verified
- **MEDIUM · missing · Uploaded file row.** Board: "SOW-0207-v1-signed.pdf · Uploaded 1.1 MB" and filled date "20 Dec 2026, 14:10" Page: Empty date picker and drop zone
- **LOW · wording · Top bar active item.** Board: Projects is active (orange bar) Page: No item active
- **LOW · wording · Phone top bar.** Board: "← Parent" back link and orange "Start" button (some boards a mono context label) Page: Page shows "Back to X" or a Menu + PSL FACTORY bar, plus an Alerts bell; "Start" present
- Capture did not reach the state or no page mapped: SCR-16-desktop-rfp-outcome-lost, SCR-16-desktop-rfp-outcome-pending, SCR-16-desktop-rfp-outcome-unknown, SCR-16-desktop-success, SCR-16-desktop-validation, SCR-16-mobile-rfp-outcome-lost, SCR-16-mobile-rfp-outcome-pending, SCR-16-mobile-rfp-outcome-unknown ... (10 boards).

## SCR-17 Sign in, set up, reset

Closest to the board of the group. Page lacks the "You'll go straight to INV-0412" context line and the "3 tries left" error text; the setup board's masked values are not on the page.

- **MEDIUM · missing · Error text.** Board: Board: "3 tries left before sign-in pauses for 15 minutes." Page: Page: only "That email and password don't match."
- **MEDIUM · missing · Above the form.** Board: "You'll go straight to INV-0412, waiting for your review." line Page: Not on the page
- **MEDIUM · missing · Error state text.** Board: "That email and password don't match. 3 tries left before sign-in pauses for 15 minutes." Page: Only "That email and password don't match."
- **MEDIUM · missing · Set-up account board.** Board: Pre-filled work email, masked password, "+234 802 *** 1190" phone and "We'll send a code to check it" Page: Empty fields; extra "This invitation works until 26 Nov 2026" line
- **MEDIUM · style · Phone header.** Board: Dark bar with PSL FACTORY Page: Light header, wordmark without dark bar
- **LOW · wording · Label.** Board: "Work email" (and phone variants) Page: "Work email or sign-in name"; extra "Keep me signed in" checkbox on desktop uses outlined box
- **LOW · wording · Phone top bar.** Board: "← Parent" back link and orange "Start" button (some boards a mono context label) Page: Page shows "Back to X" or a Menu + PSL FACTORY bar, plus an Alerts bell; "Start" present
- **LOW · style · Phone page title size.** Board: 20-24px Page: 22-26px

## SCR-18 Payroll matching (Finance canvas, HR-only)

The table of matched staff and the Zainab agent note are missing; the permission variant shows "Payroll is restricted" without the BU cost totals the board gives Finance.

- **HIGH · missing · Main table.** Board: HR RECORD / PAYROLL / BUSINESS UNIT table with Musa Ibrahim, Funmi Ade ... and a "136 matched · 2 unmatched · 2 conflicts" line Page: Not on the page
- **HIGH · missing · Permission variant.** Board: "October staff costs by business unit" table (Delivery 48 ₦31,200,000 ...), Finance sees only business totals Page: Only "Payroll is restricted. You aren't admitted" with a back link
- **MEDIUM · missing · Side agent note (Zainab · HR agent).** Board: "I matched 136 of 140" Page: Not on the page
- **LOW · wording · Phone top bar.** Board: "← Parent" back link and orange "Start" button (some boards a mono context label) Page: Page shows "Back to X" or a Menu + PSL FACTORY bar, plus an Alerts bell; "Start" present
- **LOW · style · Phone page title size.** Board: 20-24px Page: 22-26px

## SCR-19 Mark milestone complete

The page asks the user to pick a milestone from a tab instead of showing the form; the whole form on the board is missing.

- **HIGH · state/behaviour · Whole page.** Board: Form for "Milestone 2 · UAT sign-off" with dates, source "From the signed SOW v2, stage 2", "I confirm it is complete" checkbox and Mark complete Page: Page shows "Choose a milestone from the Milestones tab" with a Back to Milestones link (capture landed on the empty state)
- **LOW · wording · Phone top bar.** Board: "← Parent" back link and orange "Start" button (some boards a mono context label) Page: Page shows "Back to X" or a Menu + PSL FACTORY bar, plus an Alerts bell; "Start" present
- **LOW · style · Phone page title size.** Board: 20-24px Page: 22-26px

## SCR-20 Payments and follow-up (Finance canvas)

Layout is stacked differently: the board has one row per invoice and a Chidi side panel; the page has taller rows with "gross" suffixes, action links per row and no Chidi panel. Record-receipt interaction not reached.

- **HIGH · missing · Right panel.** Board: Chidi · Finance agent card: "Harmattan Bank is 21 days overdue ... Open the reminder draft" Page: Not on the page
- **HIGH · missing · Primary action.** Board: Blue "Record a payment received" button next to the title Page: Not on the page (per-row "Record a payment" text links instead)
- **MEDIUM · state/behaviour · Record receipt.** Board: Record a payment dialog Page: Capture could not press Record receipt on the Finance payments page; not verified
- **MEDIUM · missing · Filter chips.** Board: "Filter 1" count, "State Issued ×" chip and "Clear all" Page: Plain Filter button
- **MEDIUM · extra · Row actions.** Board: No actions in the table Page: Open the reminder / Record a payment / Review the payment links, some struck through with "Not available to you for this invoice" (row height ~130px)
- **LOW · wording · Money labels.** Board: ₦ amounts without suffix; "BANK DATA TO 10 Nov" Page: "gross" after every amount; "DATA DATE 12 Nov"; stats card with sub-line "1 invoice has no known balance"
- **LOW · style · Unknown values.** Board: Bold "Unknown" in brown Page: Yellow "Unknown" chips
- **LOW · wording · Phone top bar.** Board: "← Parent" back link and orange "Start" button (some boards a mono context label) Page: Page shows "Back to X" or a Menu + PSL FACTORY bar, plus an Alerts bell; "Start" present
- Capture did not reach the state or no page mapped: SCR-20-desktop-record, SCR-20-mobile-record (2 boards).

## SCR-21 Staff accounts (Admin)

The Invite and Deactivate flows are not on the page; deactivate shows "This section isn't open to your role".

- **HIGH · missing · Staff list header.** Board: "Invite someone" button and helper text, Filter, ROLES column Page: Not on the page (page is 6113px tall with the setup tabs)
- **HIGH · state/behaviour · Deactivate board.** Board: "Deactivate Kunle Ade" with the 3 open items that move first Page: Page shows "This section isn't open to your role. Go to My work"
- **HIGH · state/behaviour · Invite dialog.** Board: Invite someone dialog Page: Capture could not press Invite; the Invite flow is missing or not found on /setup/staff
- **LOW · wording · Phone top bar.** Board: "← Parent" back link and orange "Start" button (some boards a mono context label) Page: Page shows "Back to X" or a Menu + PSL FACTORY bar, plus an Alerts bell; "Start" present
- **LOW · style · Phone page title size.** Board: 20-24px Page: 22-26px
- Capture did not reach the state or no page mapped: SCR-21-desktop-invite, SCR-21-mobile-invite (2 boards).

## SCR-22 Projects list

Very close. Missing the Next milestone column and a "5 PROJECTS" count; page is longer with "20 shown, more available".

- **MEDIUM · missing · Table.** Board: NEXT MILESTONE column (UAT sign-off · due 14 Nov ...) and "5 PROJECTS" count Page: Not on the page
- **LOW · style · Filter chips.** Board: Outlined "Closed 1" / "All I can see 5" Page: No outline
- **LOW · wording · Phone top bar.** Board: "← Parent" back link and orange "Start" button (some boards a mono context label) Page: Page shows "Back to X" or a Menu + PSL FACTORY bar, plus an Alerts bell; "Start" present
- **LOW · style · Phone page title size.** Board: 20-24px Page: 22-26px

## SCR-23 Log a received RFP drawer (interaction)

Capture stopped at the line chooser; the RFP form on the board (client, reference, document, submission method, deadline) was not reached on the page. Not compared.

- **HIGH · state/behaviour · Whole drawer.** Board: Form "Log a received RFP" with 9 fields Page: Capture shows only "Choose a line" with 10 lines; the received-RFP line was not selected

## SCR-24 Assign accountable PM (dialog)

The dialog from the board is missing entirely: the page shows a list of RFPs with Assign PM buttons.

- **HIGH · missing · Dialog.** Board: Modal "Assign accountable PM" with TL-RFP-2026-014, Accountable PM select, "You are assigning as", proof file, note, "What happens next", Cancel / Assign PM Page: Not opened; page is a list of 11 RFP rows each with an "Assign PM" button, Load more
- **MEDIUM · layout · Background.** Board: Dimmed table of one RFP Page: Full-height list with Unassigned 6 tab selected
- **LOW · wording · Phone top bar.** Board: "← Parent" back link and orange "Start" button (some boards a mono context label) Page: Page shows "Back to X" or a Menu + PSL FACTORY bar, plus an Alerts bell; "Start" present
- **LOW · style · Phone page title size.** Board: 20-24px Page: 22-26px

## SCR-25 Weekly client report

The Write state is rebuilt as read-only blocks plus a Decide panel instead of the board's four editable boxes with cite chips and the weekly records checklist. A project tab strip appears on every state.

- **HIGH · missing · Write form.** Board: Four editable parts (Status, Risks, Timeline, Next steps) with "Cites:" chips and "+ cite a record"; blue info box; "Send to Tola to assemble" (orange) and Save draft Page: Read-only Status/Risks lines; a warning copy of the info text; no cite chips; Send to Tola is in a right "Decide" panel in green
- **HIGH · missing · Right panel "This week's records · 5-11 Nov".** Board: Checklist of Meetings, Milestones completed, Actions, Issues open, Changes with checkboxes, then Tola note Page: Records shown as 5 separate boxes below the form; no checkboxes; Tola note appears as a banner at the top
- **MEDIUM · extra · Project tab strip.** Board: None Page: Journey | Delivery | Milestones | Documents | Money | Registers | Actions row plus "History" link and ACTION NEEDED tag
- **MEDIUM · missing · Part errors.** Board: Inline errors under Risks and Next steps ("TBD isn't accepted", "Cite at least one record"), banner "Two parts can't be sent yet", "The report can't start before the week has ended" Page: Capture shows banner "The report can't start before the week has ended" and "Risks · TBD" as plain text; per-part inline errors and cite counters not shown; project tab strip extra
- **MEDIUM · style · Send to Tola button.** Board: Orange (#C8401C) Page: Green (#22764A)
- **LOW · wording · Phone top bar.** Board: "← Parent" back link and orange "Start" button (some boards a mono context label) Page: Page shows "Back to X" or a Menu + PSL FACTORY bar, plus an Alerts bell; "Start" present
- **LOW · style · Phone page title size.** Board: 20-24px Page: 22-26px

## SCR-26 RFP response workspace

The page is a long single-column list of requirement cards with per-row buttons; the board is a compact table with search, progress panel, Tola note and a "Before review" checklist. Page height is 1900px vs 1100px.

- **HIGH · layout · Main structure.** Board: 5-tab strip, Search requirements + Filter, 6-column table (# / Requirement / Our response / Status), side column (Progress bar, Tola note, Before review with team input checklist and Send for review) Page: Single column: a 5-row summary table, then R1-R8 cards each with status tags, "Start from an earlier answer" select, Ask Tola, Accept, Edit, Write your own; Send for review at the bottom; no side column, no search, no tab strip
- **HIGH · missing · Header.** Board: Title "Tamarind Loans · loan origination RFP", DEADLINE 28 NOV · 16 DAYS and PM chips Page: Title "RFP response for Lagoon Health", breadcrumb "MY WORK / RFP RESPONSE / WORK 4401"; Overview/History switch and ACTION NEEDED tag
- **HIGH · missing · Team input checklist.** Board: Engineering ✓ 10 Nov estimate-eng.xlsx, QA ✓, Security Record, Product Record Page: Not on the page
- **MEDIUM · missing · Progress panel.** Board: "38 of 64 requirements answered · 4 need clarification · 2 out of scope" with segmented bar Page: Counts as a 4-row table (Requirements 8, With an answer 3 ...)
- **MEDIUM · state/behaviour · Edit/Reject/Ask Tola state.** Board: Edit drawer / reject reason / Tola suggestion popover Page: Capture could not open it (controls not found on the page)
- **LOW · wording · Phone top bar.** Board: "← Parent" back link and orange "Start" button (some boards a mono context label) Page: Page shows "Back to X" or a Menu + PSL FACTORY bar, plus an Alerts bell; "Start" present
- **LOW · style · Phone page title size.** Board: 20-24px Page: 22-26px
- Capture did not reach the state or no page mapped: SCR-26-desktop-edit, SCR-26-desktop-reject, SCR-26-mobile-edit, SCR-26-mobile-reject, SCR-26-team-input-concepts (5 boards).

## SCR-27 Costing sheet

Worst-scoring screen (adjust state 31.6). Board shows a costing table with a modal "Add an adjustment" and Tola suggestion; the page is a 2250px stack of generic tables and forms.

- **HIGH · layout · Whole page.** Board: Costing sheet · v2 with CALCULATION table (Item/Basis/Amount rows, subtotal, adjustment row, Total ₦40,951,000), "+ Add adjustment" link and a replacement note Page: Stack of sections: ABOUT THESE FIGURES, WHAT THE COSTING IS BUILT FROM, CALCULATED FIGURES (raw "25000000.00 NGN"), COSTING RULE USED, APPROVALS, WHAT MAY BE ADJUSTED, then Note/Approve/Return/Refuse and a "Propose a price change" form
- **HIGH · missing · Adjustment modal.** Board: "Add an adjustment" modal: Applies to segmented (Engineering/Security/Project mgmt/Whole price), Amount, Reason, proof, Tola suggestion, rule info, "Add and recalculate" Page: Inline form "Propose a price change" with a Choose a line select; no Tola suggestion; Ask Tola capture did not reach
- **HIGH · wording · Money formatting.** Board: "₦31,500,000.00" with basis "210 person-days × ₦150,000 (rule v4)" Page: "25000000.00 NGN" (no thousands separators, no basis)
- **HIGH · missing · Header and tabs.** Board: RFP title and 5-tab strip with Pricing selected Page: "RFP response and project handoff" and breadcrumb "COSTING: KORA LOGISTICS · FLEET TRACKER"
- **MEDIUM · state/behaviour · Edit/Reject/Ask Tola state.** Board: Edit drawer / reject reason / Tola suggestion popover Page: Capture could not open it (controls not found on the page)
- **LOW · wording · Phone top bar.** Board: "← Parent" back link and orange "Start" button (some boards a mono context label) Page: Page shows "Back to X" or a Menu + PSL FACTORY bar, plus an Alerts bell; "Start" present
- **LOW · style · Phone page title size.** Board: 20-24px Page: 22-26px
- Capture did not reach the state or no page mapped: SCR-27-desktop-ask, SCR-27-mobile-ask (2 boards).

## SCR-28 Meeting minutes

All parts exist but are arranged differently: the board has a main column (decisions, actions table, audience switch) and a right column (meeting, Tola note, warning); the page puts Tola first and the decide actions in a right column. Row controls are different.

- **HIGH · layout · Column order.** Board: Left: Decisions card, Actions table, "Who gets the minutes" Internal/Client switch, Confirm and create actions (blue) + Save for later. Right: Meeting card, Tola note, amber warning Page: Top: Tola banner and amber warning full width. Left: Meeting, Actions. Right: Decisions panel (blue header), DECIDE panel (orange) with green Confirm button, Save for later, Add an action
- **MEDIUM · missing · Audience switch.** Board: Internal | Client two-way switch with helper text Page: Not found on the page (a sentence "Client minutes are reviewed by the PMO Lead" only)
- **MEDIUM · style · Action rows.** Board: Owner as an outlined select (red border for "Choose an owner"), Edit link text, Remove link Page: Each row has a checkbox and large Edit and Remove buttons; owner as plain text; due as chip
- **MEDIUM · style · Primary button colour.** Board: Blue "Confirm and create actions" Page: Green
- **LOW · extra · Right column items.** Board: Meeting block with dashed file box Page: Meeting is a card in the main column; file is a plain line
- **LOW · wording · Phone top bar.** Board: "← Parent" back link and orange "Start" button (some boards a mono context label) Page: Page shows "Back to X" or a Menu + PSL FACTORY bar, plus an Alerts bell; "Start" present
- **LOW · style · Phone page title size.** Board: 20-24px Page: 22-26px

## SCR-29 Actions list

Very close. The Filter button is missing and tags are in capitals on the page.

- **MEDIUM · missing · Search row.** Board: Filter button next to search Page: Missing
- **LOW · style · Tags.** Board: Mixed case Page: Capitals
- **LOW · wording · Phone top bar.** Board: "← Parent" back link and orange "Start" button (some boards a mono context label) Page: Page shows "Back to X" or a Menu + PSL FACTORY bar, plus an Alerts bell; "Start" present
- **LOW · style · Phone page title size.** Board: 20-24px Page: 22-26px

## SCR-30 Issue (owner follow-up)

Same sections but the board gives the owner follow-up form inline; the page has a "Next" panel with a Post update button and no form. Project tab strip added.

- **HIGH · missing · Right column "Owner follow-up".** Board: Update type segmented (Acknowledge/Started/Progress update), Update textarea, Post update, explainer Page: "NEXT" panel with only a Post update button; no type switch, no textarea
- **MEDIUM · extra · Project tab strip.** Board: None Page: Journey | Delivery | Milestones | Documents | Money | Registers | Actions row
- **LOW · extra · Below history.** Board: Nothing Page: "CHASING" card (Asked the owner, Reminder sent, Escalate by)
- **LOW · style · History rows.** Board: Time | bold title + text on two lines Page: Time right-aligned, bold title and text inline
- **LOW · wording · Phone top bar.** Board: "← Parent" back link and orange "Start" button (some boards a mono context label) Page: Page shows "Back to X" or a Menu + PSL FACTORY bar, plus an Alerts bell; "Start" present
- **LOW · style · Phone page title size.** Board: 20-24px Page: 22-26px
