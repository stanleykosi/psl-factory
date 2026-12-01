# Design review, part 2: SCR-31 to SCR-59 (main and finance canvases)

Source: fidelity checker run, side-by-side images looked at for every screen family (a representative desktop and, for several, mobile board each), plus every board's report.json. 266 boards listed; 2 finance boards unmapped (SCR-53 quarantined, SCR-54 withdrawn, desktop and mobile each = 4 boards with no capture). No interaction-only boards exist for these screens. Per-board differences in the JSON are the screen's differences applied to each board, plus the checker's board-specific missing items; boards of one screen share one page template, so state boards differ mostly in data.

Capture caveat (state boards where the page did not reach the board state): SCR-33, SCR-36, SCR-39, SCR-42, SCR-53, SCR-54. Specifically SCR-33 (record unavailable), SCR-36 (route not found), SCR-39 example/review boards (screen not built), SCR-42 record boards (modal not reached).

## Shared across screens (fix once)

1. **Work-item page shell is not the board layout (SCR-31, 40-59).** Board: project context page (breadcrumb, title, project tabs and sub-tabs, two columns). Page: generic /work/NNNN page, one full-width stack of bordered sections with Overview/History toggle, "Action needed / With / Updated" line and "Next step" banner. Biggest single cause of low scores.
2. **Right-hand decision panel missing (SCR-31, 44, 49, 51, 52, 53-59).** Board: red-orange "DECIDE · ROLE" panel with green approve and outlined return/reject. Page: a form at the bottom of a very long page, blue primary button, grey disabled buttons with helper text beside them, extra Evidence/proof drop-downs and "0 / 4000" counters.
3. **Agent card missing (Tola/Chidi) (SCR-31, 32, 40-52, 53-59).** Board: avatar card with ticked work list, finished time and "Ask Tola". Page: nothing, or a blank "Chidi" strip on some finance pages.
4. **Station tracker missing on all finance work screens (SCR-53-59).** Numbered tiles 01-08 (done dark, current orange) not on the page. Motion audit section 1: no station slide exists either.
5. **Titles and breadcrumbs change meaning.** Board "Client · subject" and "PROJECTS / CLIENT / AREA / REF" vs page "<Work type> for <client>" and "MY WORK / TYPE / WORK 4801 · REF"; page titles are 40px vs 32px on the board, breadcrumb links not underlined.
6. **Top bar.** Board: Start work + one plain role label, active nav item white with orange bar. Page: bell, "3 need you" pill, account menu, extra Overview/Setup links, and no active nav highlight on /work pages.
7. **Mobile.** Board: app bar with back link, "DECIDE" tag, short question-style title, station progress bar, decision buttons in a sticky bottom bar. Page: "← Queue", long title, tag, full-width Overview/History switch, everything inline, very long.
8. **Page is far taller than board** (e.g. SCR-55 verified 3,500px, review 3,200px; SCR-46 2,150px): raw record fields and mono key/values replace the board's summary rows.
9. **"SAMPLE DATA" tag** missing on finance screens; **overlays** (drawer SCR-39, modal SCR-42) have no entrance motion (motion-audit.md section 3).
10. **Error/placeholder states on the page where the board shows content:** SCR-33, 36, 39, 53 drafting, 56 review, 58 (all boards).

## SCR-31 - Change request (authorise, notice, execution, go-live, signatures)

18 boards. Summary: Change request is the generic work page: no stage strip, no side decision panel or Tola note, and tables reshaped.

- [high] missing - Stage strip under the title: board: Five-box strip "1 · Authorization … 5 · Signatures" with the current stage tinted red-orange Page: Stages are a vertical list "WHERE THIS CHANGE IS" with IN PROGRESS / NEXT tags; strip missing
- [high] layout - Impact assessments table: board: Columns Team / Assessment / Recorded ("Recorded by PM · 11 Nov") / state IN, N/A, MISSING; "Record an assessment" as a full-width outlined button directly under the table Page: Columns Team / Assessment / Effort / Recorded with a green RECORDED tag even for Infra "Not needed"; no "Recorded by … date"; Record button is at the page bottom with an extra "Linked commercial item" drop-down
- [high] missing - Tola note: board: Blue Tola card: "When the decision is in, I'll draft the change notice for the client. You'll check it before it's sent." Page: Absent
- [high] layout - Decision panel (right column): board: Red-orange headed panel "DECIDE · <ROLE>" holding the explanation, Note box, solid green approve button, outlined "Return with a note" (and red-outlined Reject, "Withdraw approval" where the board has them) and a footnote Page: No panel. A plain "Decide" form sits at the very bottom of a long page: blue primary button, secondary buttons greyed out until a note or evidence is chosen, with small grey helper text beside each; Evidence/proof drop-downs and counters ("0 / 4000") added
- [high] layout - Mobile decision actions: board: Decision buttons ("Approve …", "Return …") pinned to the bottom of the screen in a white sticky bar; content short and quiet Page: Buttons are inline at the very end of a long scrolling page, some disabled grey
- [medium] layout - Deciders: board: Right-hand "DECISION" (or "DECIDERS") panel: each decider with a tag NOT YET / APPROVED 12 NOV and a note "Decisions open once every assessment is in" Page: Full-width "DECIDERS" table lower on the page; tag text APPROVED without date; note missing
- [medium] extra - Top of page: board: Project tab row (Journey, Milestones 4, Documents 6, Money, Registers 6, Actions 9) on the authorise/notice boards Page: Replaced by a Reference/Category/Module/Status key-value block

## SCR-32 - Payment reminder

2 boards. Summary: Reminder is an editable draft form, not the finished email preview with Send/Edit/Not now and invoice panel.

- [high] layout - Layout: board: Left: info banner, a finished email preview (To / Subject / body) in a bordered box, attached file chip INV-0391.pdf, three buttons; right: "THIS INVOICE" facts panel and Chidi card Page: Single narrow column: one facts box in mono, then editable Subject and Message fields, "Attachment (optional)" drop-down and one blue "Save draft"
- [high] missing - Buttons: board: Orange "Send reminder", outlined "Edit", outlined "Not now" Page: Only "Save draft"; nothing sends. A "← Payments" back link added
- [medium] wording - Title and banner: board: "Payment reminder · Harmattan Bank" with banner "Chidi drafted this from the invoice and the SOW payment terms. Nothing is sent until you press Send." Page: "Payment reminder" only, no banner explaining agent drafting
- [medium] missing - Chidi card: board: Blue card: "After you send it, I'll check it was delivered. If there's no reply in 7 days I'll draft a second reminder for you." Page: Absent
- [medium] missing - Board text/controls not found on page (checker list): board: Chidi drafted this from the invoice and the SOW payment terms. Nothing is sent until you press Send.; To: finance@harmattanbank.example · Copy: Kunle Ade (PM) Subject: Reminder: invoice INV-0391 is 21 days overdue; finance@harmattanbank.example; Reminder: invoice INV-0391 is 21 days overdue; Dear Harmattan Bank Finance team, Our records show invoice INV-0391 for ₦6,800,000.00 (Milestone 1, mobile onboarding) was due on 22 Oct and hasn't been paid yet. The invoice is attached again for con Page: not found
- [low] missing - Invoice facts: board: Amount, Due, Overdue by 21 days, Reminders sent, Last payment as a right panel Page: Shown top as mono labels without "Overdue by" or "Last payment"

## SCR-33 - Project retrospective

2 boards. Summary: Capture shows "record unavailable", so the whole retrospective screen is unverified.

- [high] state/behaviour - Whole page: board: Filled-in form: What went well / What didn't / Lessons (with Cites chips MIN-0138, ISS-0233), Who took part, uploaded notes file, Save retrospective + Save draft, closure checklist, Tola card Page: Capture failed: page shows "This record is unavailable." for an "Unlisted project · sample"; none of the board content is present, so the whole screen is unverified
- [high] missing - Closure checklist and Tola card: board: Right column: info note, Tola card, CLOSURE CHECKLIST with DONE / NOW / UNKNOWN tags Page: Absent in capture
- [high] layout - Mobile decision actions: board: Decision buttons ("Approve …", "Return …") pinned to the bottom of the screen in a white sticky bar; content short and quiet Page: Buttons are inline at the very end of a long scrolling page, some disabled grey
- [medium] missing - Board text/controls not found on page (checker list): board: Sabi Market · web store · needed before closure; What went well; UAT finished on time; the client's team responded within a day on most questions.; Cites:; MIN-0138 Page: not found

## SCR-34 - Document templates (Setup)

2 boards. Summary: Closest match: same tabs, banner and table idea, but 2 rows not 8, no Used-by-line column and no Filter.

- [high] layout - Mobile decision actions: board: Decision buttons ("Approve …", "Return …") pinned to the bottom of the screen in a white sticky bar; content short and quiet Page: Buttons are inline at the very end of a long scrolling page, some disabled grey
- [medium] missing - Table: board: Three columns Document / Used by line / Status, eight rows each with orange "Test template" tag and underlined "Upload PSL's version" Page: Two documents only, no "Used by line" column; row shows Download and "Upload new version" in separate columns; status tag only on one row
- [medium] missing - Search and filter row: board: Search box plus "Filter" button and "8 TEMPLATES · 8 TEST" count Page: Search box only; no Filter button; count reads "2 TEMPLATES · 1 TEST"
- [medium] missing - Board text/controls not found on page (checker list): board: Start work; More ways to start; Admin · sample; Upload PSL's version; Upload PSL's version Page: not found
- [low] extra - Above the search: board: Nothing; board banner says "Every document currently uses a test template" Page: Added "Workspace" drop-down; banner says "Some documents…"; table footer with rows-per-page 10/20/50 added
- [low] missing - Top bar: board: Start work button and "Admin · sample" label Page: No Start work button for the admin; account menu shown

## SCR-35 - Clients and client detail

4 boards. Summary: List is close; client detail is a different design (read-only billing contact card, no editable form or red alert).

- [high] layout - Client detail form (desktop-detail): board: Left: red alert "No billing contact, so invoices for this client can't start. Add one here." and CLIENT DETAILS form (Legal name, Billing contact name, Billing email, Billing address, Tax ID) with red-outlined empty fields and blue "Save client details"; right: PROJECTS and CONTACTS panels Page: Different content model: BILLING CONTACT card (read-only name/email/role + disabled grey "Add billing contact" with explanatory text + "Show history") and PROJECT CONTACTS card; no editable client form, no alert banner, no Save button
- [high] missing - Alert and field validation: board: Red banner and red "Not set / Needed before any invoice can start" fields Page: No warning state
- [high] layout - Mobile decision actions: board: Decision buttons ("Approve …", "Return …") pinned to the bottom of the screen in a white sticky bar; content short and quiet Page: Buttons are inline at the very end of a long scrolling page, some disabled grey
- [medium] wording - Right panels: board: "PROJECTS" lists project name with "Active · PM Tunde Bello · 4 milestones"; "CONTACTS" lists recorded responses Page: Projects shows two links ("Fleet tracking", "Money for this project") without status/PM line; Contacts panel absent
- [medium] missing - Clients list (desktop/mobile): board: Search + Filter, "6 CLIENTS · 2 MISSING BILLING CONTACT" count, rows with project count, billing email, and warnings Page: List present but search/filter and the missing-billing-contact count are absent; footer "All 8 showing" and a loaded-as-of note added
- [medium] missing - Board text/controls not found on page (checker list): board: No billing contact, so invoices for this client can't start. Add one here.; CLIENT DETAILS; Legal name; Lagoon Health Ltd; Not set Page: not found

## SCR-36 - Month-end overview

2 boards. Summary: Route returns "page doesn't exist"; month-end overview not built.

- [high] state/behaviour - Whole page: board: Month-end board: coloured status tiles (DONE 2 of 7, WAITING 3, IN PROGRESS 2, CASH RECEIVED ₦4.7M + Unknown), task table with Open links, Chidi card and blue "Import the missing statement" button Page: Page shows only "This page doesn't exist. Go to My work" at /finance/month-end: the route is not built (or capture hit the wrong URL); nothing of the board is present
- [high] missing - All sections: board: Tiles, 7-row task table, agent card, primary action Page: Absent
- [high] layout - Mobile decision actions: board: Decision buttons ("Approve …", "Return …") pinned to the bottom of the screen in a white sticky bar; content short and quiet Page: Buttons are inline at the very end of a long scrolling page, some disabled grey
- [medium] missing - Board text/controls not found on page (checker list): board: Month-end · October 2026; FROM RECORDS YOU CAN SEE · UPDATED 10:42; DONE; 2 of 7; WAITING Page: not found

## SCR-37 - Payroll corrections

2 boards. Summary: Only a bare two-row list; decision panel, search and descriptions missing.

- [high] missing - Decision panel: board: Right column "DECIDE · HR LEAD" with case summary, Approve/Return/Reject segmented control, Note, green "Record decision" Page: Absent: list only; no way to decide from this page
- [high] layout - List: board: Search + Filter row, "3 CORRECTIONS · 2 WAITING", table #, Correction (title + "Requested by HR · 10 Nov"), State tag Page: Two bare rows "Correction #14 / #13" with date and WAITING FOR YOU tag; no titles/descriptions, no search, filter, count, nor third approved row
- [high] layout - Mobile decision actions: board: Decision buttons ("Approve …", "Return …") pinned to the bottom of the screen in a white sticky bar; content short and quiet Page: Buttons are inline at the very end of a long scrolling page, some disabled grey
- [medium] missing - Board text/controls not found on page (checker list): board: Setup; Restricted to HR roles. Finance only ever sees business-unit totals, never these records.; 3 CORRECTIONS · 2 WAITING; DECIDE · HR LEAD; PC-014 · Wrong business unit Page: not found
- [low] wording - Banner: board: "Restricted to HR roles. Finance only ever sees business-unit totals, never these records." Page: "Restricted to HR roles and the named Finance reader."; extra "As of 30 Nov 21:25" line

## SCR-38 - Milestones

4 boards. Summary: Close in structure; extra Invoice/Paid columns and a Delivery tab, warning note missing.

- [high] layout - Mobile decision actions: board: Decision buttons ("Approve …", "Return …") pinned to the bottom of the screen in a white sticky bar; content short and quiet Page: Buttons are inline at the very end of a long scrolling page, some disabled grey
- [medium] layout - Milestones table: board: 4 columns: Milestone, Contract amount, Completion ("Done 27 Oct"), Changes (link "CR-0031 · SMS reminders") Page: 6 columns adding Invoice and Paid, plus Proof / Mark complete buttons inside cells; amounts "NGN 3,000,000.00" instead of ₦3,000,000.00; row 4 "Hypercare" shows ₦500,000 where board says Unknown
- [medium] missing - Warning note: board: Amber note under table: "CR-0031 added work to milestone 3. The original ₦4,250,000.00 stands; the change's amount is Unknown until a SOW amendment is signed…" Page: Absent; a "Recorded completions" section, "As of" line and explainer added instead
- [medium] missing - Board text/controls not found on page (checker list): board: Done 27 Oct; Done 11 Nov; ₦4,250,000.00 + the change · change amount Unknown until a SOW amendment is signed; Not yet; CR-0031 · SMS reminders Page: not found
- [low] layout - Tab row: board: Tabs Journey, Milestones 4, Documents 6, Money, Registers 6, Actions 9 with count badges Page: Adds a "Delivery" tab and no count badges
- [low] wording - Subline: board: "PM Tunde Bello · Route A from RFP-0031" Page: "PM Tunde Bello · Route A"

## SCR-39 - Costing rule v5 review and worked examples

8 boards. Summary: Costing rule review screen not built; placeholder card instead.

- [high] state/behaviour - Page shown: board: PSL standard pricing v5 review: breadcrumb "SETUP / COSTING RULE", WHAT CHANGES table v4 vs v5, WORKED EXAMPLES list, and a side drawer "Worked example 2" with expected total, "v5 calculates … MATCHES", breakdown table, source file, "← Example 1 / Example 3 →" Page: Placeholder: Setup tab "Costing rule" with a card "Costing rule comes next. This part of Setup arrives in a later release." Whole screen and all its drawers/review states are missing; the page title is the generic "Roles, rules and delegation"
- [high] missing - Review/own-review variants: board: Review boards with decision panel for the costing owner Page: Not built (same placeholder)
- [high] layout - Mobile decision actions: board: Decision buttons ("Approve …", "Return …") pinned to the bottom of the screen in a white sticky bar; content short and quiet Page: Buttons are inline at the very end of a long scrolling page, some disabled grey
- [medium] missing - Board text/controls not found on page (checker list): board: Start work; More ways to start; WHAT CHANGES; Engineering day rate; ₦150,000 Page: not found
- [low] motion - Drawer opening: board: Right drawer slides over a dimmed page Page: No overlay entrance/exit exists in the app (motion-audit.md section 3)

## SCR-40 - RFP submission pack

8 boards. Summary: Generic key-value pack page; board checks, agent card, project tabs and Edit cover letter missing.

- [high] missing - Project/RFP tab row: board: Requirements 64 / Team input 4/4 / Pricing / Submission / Outcome tabs, deadline and PM chips Page: Absent; titled "RFP submission for Lagoon Health" with Overview/History
- [high] layout - Submission pack content: board: Left: "WHAT GOES TO THE CLIENT" rows (response document IN, commercial proposal IN, cover letter DRAFT, company forms TEST TEMPLATE) and a CHECKS list with green ticks; right: Tola card with ticked steps + NEXT panel with blue "Send for review" and "Edit cover letter" Page: Key-value sections BID PACK / COVER NOTE / WHAT WILL BE SENT / SENDING in mono; no ticks, no TEST TEMPLATE tag, no Edit cover letter; "Open the pack as a PDF" link and one blue "Send for review" at the bottom
- [high] layout - Page shell (every board of this screen): board: Project-context page: breadcrumb, big title, project tab row, then content in a two-column layout (main ~2/3, side panel ~1/3) Page: Generic work-item page at /work/NNNN: single full-width column of stacked bordered sections; no project tab row and no side column
- [high] missing - Agent card (right column or above the main block): board: Tola/Chidi agent card with avatar, "PMO agent · done" status, ticked checklist of what the agent did with record refs, "Finished/Drafted time" and "Ask Tola" link Page: No agent card with checklist; at most a bare avatar + name strip, or nothing
- [high] layout - Mobile decision actions: board: Decision buttons ("Approve …", "Return …") pinned to the bottom of the screen in a white sticky bar; content short and quiet Page: Buttons are inline at the very end of a long scrolling page, some disabled grey
- [medium] wording - Review/submitted states: board: Submitted and portal states show delivered state with who/when Page: Rows read "Not sent for review yet / Not started" even on submitted pages where captured; confirm data states reached
- [medium] wording - Breadcrumb above title: board: Business path, e.g. "PROJECTS / TAMARIND LOANS / DELIVERY / REL-0091" (client and area are links) Page: "MY WORK / RELEASE / WORK 4801 · REL-0091" - work-queue path with a technical work number; not underlined like board links

## SCR-41 - Engagement

4 boards. Summary: Engagement packet and PM confirm panel replaced by long stacked sections and empty drop-downs.

- [high] layout - Packet table: board: "PLANNING PACKET · BUILT BY TOLA": Part / From / Status (IN, UNKNOWN, NOT YET) with note "Unknowns stay Unknown until someone supplies them" Page: Sections WHERE IT CAME FROM, ENGAGEMENT STEPS, WHAT WAS AGREED (ON FILE / NOT ON FILE), WHAT REGISTERING CREATED, REGISTRATION AND PLANNING HANDOFF, SOURCES ON FILE; Start date and Client contact unknowns are not shown
- [high] missing - PM panel: board: "PM FOR THIS ENGAGEMENT" with PM select pre-filled, helper text, blue "Confirm PM", and amber "Open question for PSL" note Page: Replaced by three empty drop-downs (Project manager, Role, Source for this choice) at page bottom, no pre-fill, no open-question note
- [high] missing - Tola card: board: Ticked list: read award letter, pulled response and costing, matched estimates, listed unknowns, handed packet; "Ask Tola" Page: Absent
- [high] layout - Page shell (every board of this screen): board: Project-context page: breadcrumb, big title, project tab row, then content in a two-column layout (main ~2/3, side panel ~1/3) Page: Generic work-item page at /work/NNNN: single full-width column of stacked bordered sections; no project tab row and no side column
- [high] missing - Agent card (right column or above the main block): board: Tola/Chidi agent card with avatar, "PMO agent · done" status, ticked checklist of what the agent did with record refs, "Finished/Drafted time" and "Ask Tola" link Page: No agent card with checklist; at most a bare avatar + name strip, or nothing
- [high] layout - Mobile decision actions: board: Decision buttons ("Approve …", "Return …") pinned to the bottom of the screen in a white sticky bar; content short and quiet Page: Buttons are inline at the very end of a long scrolling page, some disabled grey
- [medium] wording - Breadcrumb above title: board: Business path, e.g. "PROJECTS / TAMARIND LOANS / DELIVERY / REL-0091" (client and area are links) Page: "MY WORK / RELEASE / WORK 4801 · REL-0091" - work-queue path with a technical work number; not underlined like board links

## SCR-42 - Planning and department input

10 boards. Summary: Record-input modal not reached; planning table replaced by 9 stacked sections.

- [high] state/behaviour - Record board (desktop-record): board: Over the dimmed Planning page a modal "Record department input" with Department (QA/Infrastructure toggle), What they gave, Estimate (person-days), Proof upload chip, Received date, info note "QA doesn't log in…", Record input + Cancel Page: Page shows the standard work page "Planning and delivery handoff" with no modal and no input form; capture did not reach the state (visual score 36)
- [high] layout - Planning table: board: "WHAT EACH DEPARTMENT MUST GIVE": Department / What we asked for / Status (IN · 09 DEC, WAITING · ASKED 08 DEC, OWNER NEEDED) / Estimate / Proof / "Record input" / "Who receives this" links; amber warning about changed estimate Page: DEPARTMENTS table with different columns (Status/Estimate/Received), then 8 more stacked sections (WHAT EACH DEPARTMENT SAID, CHANGED EFFORT, WHAT IS HOLDING THIS with MEDIUM/HIGH, READINESS, DELIVERY HANDOFF, WHO RECEIVES…, REVIEWED COSTING)
- [high] missing - Project tab row incl. Planning: board: Journey / Planning / Milestones 0 / Documents 1 / Money / Registers 0 / Actions 0 Page: Absent
- [high] layout - Page shell (every board of this screen): board: Project-context page: breadcrumb, big title, project tab row, then content in a two-column layout (main ~2/3, side panel ~1/3) Page: Generic work-item page at /work/NNNN: single full-width column of stacked bordered sections; no project tab row and no side column
- [high] missing - Agent card (right column or above the main block): board: Tola/Chidi agent card with avatar, "PMO agent · done" status, ticked checklist of what the agent did with record refs, "Finished/Drafted time" and "Ask Tola" link Page: No agent card with checklist; at most a bare avatar + name strip, or nothing
- [high] layout - Mobile decision actions: board: Decision buttons ("Approve …", "Return …") pinned to the bottom of the screen in a white sticky bar; content short and quiet Page: Buttons are inline at the very end of a long scrolling page, some disabled grey
- [medium] wording - Breadcrumb above title: board: Business path, e.g. "PROJECTS / TAMARIND LOANS / DELIVERY / REL-0091" (client and area are links) Page: "MY WORK / RELEASE / WORK 4801 · REL-0091" - work-queue path with a technical work number; not underlined like board links

## SCR-43 - Delivery overview

2 boards. Summary: Closest of the delivery family: lines list matches in spirit; sub-tabs, agent card and Next panel missing.

- [high] missing - Sub-tabs: board: Overview / Release / Go-live / Hypercare / Archive / Handover / Closure pill row; title chips "DELIVERY · 3 OF 6 DONE", "PM TUNDE BELLO" Page: Not present; project tab row shows no Planning tab here, no count badges
- [high] missing - Right column: board: Tola "Checked where delivery stands" card with ticks and NEXT panel with blue "Open the handover" Page: Absent
- [high] missing - Agent card (right column or above the main block): board: Tola/Chidi agent card with avatar, "PMO agent · done" status, ticked checklist of what the agent did with record refs, "Finished/Drafted time" and "Ask Tola" link Page: No agent card with checklist; at most a bare avatar + name strip, or nothing
- [high] layout - Mobile decision actions: board: Decision buttons ("Approve …", "Return …") pinned to the bottom of the screen in a white sticky bar; content short and quiet Page: Buttons are inline at the very end of a long scrolling page, some disabled grey
- [medium] layout - Delivery lines: board: Six numbered lines with underlined name, ref, status tag (RELEASE READY · 25 MAR, ACCEPTED · SIGNED 02 APR, RUNNING · DAY 10 OF THE WINDOW…) in a left card Page: Close: six lines, but tags are VERIFIED / ACTION NEEDED / READY with "Updated 25 Mar"; Closure expanded with a bullet list of what it waits on; "Checked 23 Nov 2026 · 10:00 WAT" added
- [medium] missing - Board text/controls not found on page (checker list): board: DELIVERY · 3 OF 6 DONE; PM TUNDE BELLO; Closure; Checked where delivery stands; Tola · PMO agent · done Page: not found
- [medium] missing - Mobile station progress: board: "STATION 7 OF 9 · TOTALS REVIEW" label with a segmented progress bar under the title Page: Not shown

## SCR-44 - Release decision

12 boards. Summary: Release decision is a 2,000px gate dump; decision panel and summary card missing.

- [high] layout - Decision content: board: "WHAT YOU'RE DECIDING": Delivered against plan v1 (4 OF 4 STAGES BUILT), Client UAT, Open issues, Changes since the SOW; below it the Tola "Checked release progress" card Page: Eight sections of gate checks (Initiation, Planning, Execution, Closure tables with CURRENT / STALE SCOPE / AUTHORITY CHANGED tags), Planning decision, Client testing, "What is blocking the release" - 2000+ px page
- [high] layout - Page shell (every board of this screen): board: Project-context page: breadcrumb, big title, project tab row, then content in a two-column layout (main ~2/3, side panel ~1/3) Page: Generic work-item page at /work/NNNN: single full-width column of stacked bordered sections; no project tab row and no side column
- [high] missing - Agent card (right column or above the main block): board: Tola/Chidi agent card with avatar, "PMO agent · done" status, ticked checklist of what the agent did with record refs, "Finished/Drafted time" and "Ask Tola" link Page: No agent card with checklist; at most a bare avatar + name strip, or nothing
- [high] layout - Decision panel (right column): board: Red-orange headed panel "DECIDE · <ROLE>" holding the explanation, Note box, solid green approve button, outlined "Return with a note" (and red-outlined Reject, "Withdraw approval" where the board has them) and a footnote Page: No panel. A plain "Decide" form sits at the very bottom of a long page: blue primary button, secondary buttons greyed out until a note or evidence is chosen, with small grey helper text beside each; Evidence/proof drop-downs and counters ("0 / 4000") added
- [high] layout - Mobile decision actions: board: Decision buttons ("Approve …", "Return …") pinned to the bottom of the screen in a white sticky bar; content short and quiet Page: Buttons are inline at the very end of a long scrolling page, some disabled grey
- [medium] wording - Decision form: board: Panel "DECIDE · PMO LEAD": "Approving lets Tola prepare release readiness. It doesn't deploy anything." buttons "Approve for release" (green) and "Return with a note" Page: Form headed "Decide the planning exit"; Evidence and Related issue drop-downs added; buttons blue and grey; "You can approve this yourself." footnote
- [medium] missing - Sub-tab row: board: Overview / Release (current) / … Closure Page: Absent

## SCR-45 - Go-live acceptance

10 boards. Summary: Accepted banner, unlock list and Mark milestone button missing; generic sections instead.

- [high] layout - Accepted state: board: Green banner "Go-live accepted: signed by the client and the PM on 02 Apr, verified." then WHAT THIS UNLOCKS (Hypercare RUNNING, Archive and handover STARTED, Milestone 3 NOT YET); right NEXT panel "Mark milestone 3 complete" blue button Page: Sections SENT TO THE CLIENT, RECORD THE CLIENT'S REPLY ("Only the person who sent the document records the reply."), WHAT THIS UNLOCKS in mono key/values; no banner, no Mark milestone complete button; red "ACTION NEEDED" although the board shows accepted
- [high] layout - Page shell (every board of this screen): board: Project-context page: breadcrumb, big title, project tab row, then content in a two-column layout (main ~2/3, side panel ~1/3) Page: Generic work-item page at /work/NNNN: single full-width column of stacked bordered sections; no project tab row and no side column
- [high] missing - Agent card (right column or above the main block): board: Tola/Chidi agent card with avatar, "PMO agent · done" status, ticked checklist of what the agent did with record refs, "Finished/Drafted time" and "Ask Tola" link Page: No agent card with checklist; at most a bare avatar + name strip, or nothing
- [high] layout - Mobile decision actions: board: Decision buttons ("Approve …", "Return …") pinned to the bottom of the screen in a white sticky bar; content short and quiet Page: Buttons are inline at the very end of a long scrolling page, some disabled grey
- [medium] state/behaviour - Declined / changes / signatures variants: board: Distinct banners and signature lists Page: Same generic section stack; state words mostly appear as mono values
- [medium] missing - Sub-tabs and chips: board: Go-live tab highlighted; chips "GO-LIVE ACCEPTED", "PM TUNDE BELLO" Page: Absent
- [medium] wording - Breadcrumb above title: board: Business path, e.g. "PROJECTS / TAMARIND LOANS / DELIVERY / REL-0091" (client and area are links) Page: "MY WORK / RELEASE / WORK 4801 · REL-0091" - work-queue path with a technical work number; not underlined like board links

## SCR-46 - Hypercare

12 boards. Summary: Hypercare page far longer than board: criteria, metrics, observation form, and no Open ISS panel.

- [high] layout - Criteria and next: board: Red banner "Hypercare isn't qualified yet: ISS-0315 (high…) is still open."; CRITERIA rows with NOT MET / MET tags; right NEXT panel with blue "Open ISS-0315" Page: Evaluating banner, "Pause background work / Continue background work" buttons, then CRITERIA (7 rows incl. raw "Engineering · error_rate"), CHECKS, METRIC READINGS, OPEN ISSUES, NEXT, a full "Log an observation" form (Who, Observed at with browser date picker, radios, Reference) and RELEASE AND ACCEPTANCE; Acceptance packet shows "cccccccccccc…"
- [high] layout - Page shell (every board of this screen): board: Project-context page: breadcrumb, big title, project tab row, then content in a two-column layout (main ~2/3, side panel ~1/3) Page: Generic work-item page at /work/NNNN: single full-width column of stacked bordered sections; no project tab row and no side column
- [high] missing - Agent card (right column or above the main block): board: Tola/Chidi agent card with avatar, "PMO agent · done" status, ticked checklist of what the agent did with record refs, "Finished/Drafted time" and "Ask Tola" link Page: No agent card with checklist; at most a bare avatar + name strip, or nothing
- [high] layout - Mobile decision actions: board: Decision buttons ("Approve …", "Return …") pinned to the bottom of the screen in a white sticky bar; content short and quiet Page: Buttons are inline at the very end of a long scrolling page, some disabled grey
- [medium] state/behaviour - Working/progress: board: Status tag "HYPERCARE NOT MET" Page: Tag "PROCESSING" with a boxed "Evaluating hypercare" strip and background-work toggles - different progress presentation
- [medium] wording - Breadcrumb above title: board: Business path, e.g. "PROJECTS / TAMARIND LOANS / DELIVERY / REL-0091" (client and area are links) Page: "MY WORK / RELEASE / WORK 4801 · REL-0091" - work-queue path with a technical work number; not underlined like board links
- [medium] wording - Page title: board: "Client project · subject" (e.g. "Tamarind Loans · loan origination") Page: "<Work type> for <client>" (e.g. "Release gates for Kora Logistics"); also larger (40px vs 32px on board)

## SCR-47 - Archive

6 boards. Summary: Archive shows full file accordion instead of compact index; red banner and Check button missing.

- [high] layout - Uncertain state: board: Red banner "The archive store didn't confirm 6 of 42 files…" then ARCHIVE INDEX (5 groups) and right NEXT panel "Check the 6 files" blue button Page: White box with the same sentence (no red), ARCHIVE INDEX (6 groups), ARCHIVE STORE, then an expanded "Files" accordion listing every file with "Look up" buttons; "Check what happened" outlined button above banner; page ~1,240px+
- [high] layout - Page shell (every board of this screen): board: Project-context page: breadcrumb, big title, project tab row, then content in a two-column layout (main ~2/3, side panel ~1/3) Page: Generic work-item page at /work/NNNN: single full-width column of stacked bordered sections; no project tab row and no side column
- [high] missing - Agent card (right column or above the main block): board: Tola/Chidi agent card with avatar, "PMO agent · done" status, ticked checklist of what the agent did with record refs, "Finished/Drafted time" and "Ask Tola" link Page: No agent card with checklist; at most a bare avatar + name strip, or nothing
- [high] layout - Mobile decision actions: board: Decision buttons ("Approve …", "Return …") pinned to the bottom of the screen in a white sticky bar; content short and quiet Page: Buttons are inline at the very end of a long scrolling page, some disabled grey
- [medium] wording - Tags: board: "NOT CONFIRMED · 6" red tag, "ARCHIVED" green tags Page: Plain text "Not confirmed · 6" / "Archived" without tags
- [medium] wording - Breadcrumb above title: board: Business path, e.g. "PROJECTS / TAMARIND LOANS / DELIVERY / REL-0091" (client and area are links) Page: "MY WORK / RELEASE / WORK 4801 · REL-0091" - work-queue path with a technical work number; not underlined like board links
- [medium] wording - Page title: board: "Client project · subject" (e.g. "Tamarind Loans · loan origination") Page: "<Work type> for <client>" (e.g. "Release gates for Kora Logistics"); also larger (40px vs 32px on board)

## SCR-48 - Handover to Support

8 boards. Summary: Handover record rows, agent card and open-question note missing; only a Publish button.

- [high] layout - Handover record: board: "HANDOVER TO SUPPORT" card: Support handover v1 DRAFT, Review needed? NO, Runbook ATTACHED; amber open-question note; right Tola card + NEXT panel with "Publish to Support" Page: A single box "Waiting to be published" then "Next" and blue "Publish to Support"; no handover summary rows, no open question, no Tola card
- [high] layout - Page shell (every board of this screen): board: Project-context page: breadcrumb, big title, project tab row, then content in a two-column layout (main ~2/3, side panel ~1/3) Page: Generic work-item page at /work/NNNN: single full-width column of stacked bordered sections; no project tab row and no side column
- [high] missing - Agent card (right column or above the main block): board: Tola/Chidi agent card with avatar, "PMO agent · done" status, ticked checklist of what the agent did with record refs, "Finished/Drafted time" and "Ask Tola" link Page: No agent card with checklist; at most a bare avatar + name strip, or nothing
- [high] layout - Mobile decision actions: board: Decision buttons ("Approve …", "Return …") pinned to the bottom of the screen in a white sticky bar; content short and quiet Page: Buttons are inline at the very end of a long scrolling page, some disabled grey
- [medium] missing - Tabs/chips: board: Project tabs and sub-tabs (Handover current); chips "HANDOVER · READY TO PUBLISH", "PM TUNDE BELLO" Page: Absent; tag "READY TO CONTINUE"
- [medium] wording - Breadcrumb above title: board: Business path, e.g. "PROJECTS / TAMARIND LOANS / DELIVERY / REL-0091" (client and area are links) Page: "MY WORK / RELEASE / WORK 4801 · REL-0091" - work-queue path with a technical work number; not underlined like board links
- [medium] wording - Page title: board: "Client project · subject" (e.g. "Tamarind Loans · loan origination") Page: "<Work type> for <client>" (e.g. "Release gates for Kora Logistics"); also larger (40px vs 32px on board)

## SCR-49 - Project closure

10 boards. Summary: Closure report and decision panel replaced by two long forms with disabled buttons.

- [high] layout - Closure decision: board: "CLOSURE REPORT" with six DONE/CONFIRMED rows and "Open the full closure report"; amber note "PSL confirmed (13 Nov) that PMO Lead and PMO Lead are one role…"; right "DECIDE · PMO LEAD" panel with green "Close the project" and "Return with a note" Page: Sections DECISIONS WAITING, BEFORE CLOSURE (8 long rows, one UNKNOWN), FINANCE CONFIRMATION list, then "Close or return" form with Proof drop-down, note, greyed buttons "Choose a proof.", and a second "Confirm milestone notifications" form with checkbox
- [high] layout - Page shell (every board of this screen): board: Project-context page: breadcrumb, big title, project tab row, then content in a two-column layout (main ~2/3, side panel ~1/3) Page: Generic work-item page at /work/NNNN: single full-width column of stacked bordered sections; no project tab row and no side column
- [high] missing - Agent card (right column or above the main block): board: Tola/Chidi agent card with avatar, "PMO agent · done" status, ticked checklist of what the agent did with record refs, "Finished/Drafted time" and "Ask Tola" link Page: No agent card with checklist; at most a bare avatar + name strip, or nothing
- [high] layout - Decision panel (right column): board: Red-orange headed panel "DECIDE · <ROLE>" holding the explanation, Note box, solid green approve button, outlined "Return with a note" (and red-outlined Reject, "Withdraw approval" where the board has them) and a footnote Page: No panel. A plain "Decide" form sits at the very bottom of a long page: blue primary button, secondary buttons greyed out until a note or evidence is chosen, with small grey helper text beside each; Evidence/proof drop-downs and counters ("0 / 4000") added
- [high] layout - Mobile decision actions: board: Decision buttons ("Approve …", "Return …") pinned to the bottom of the screen in a white sticky bar; content short and quiet Page: Buttons are inline at the very end of a long scrolling page, some disabled grey
- [medium] wording - Row labels: board: "Go-live accepted", "Hypercare qualified", "Archive verified" … Page: "Current project scope · Current recorded evidence is available 1 RECORD" - verbose system wording
- [medium] missing - Mobile: board: "Close the project?" with six rows and "INV-0533 stays owed." and sticky Close / Return bar Page: Not matched; see shared mobile differences

## SCR-50 - Emergency change

10 boards. Summary: Emergency form is empty and long instead of the pre-filled record; step strip missing.

- [high] layout - Emergency record form: board: "RECORD WHAT HAPPENED": Authorised by (pre-filled), What was done (filled), Recorded by, Proof file chip, blue "Record outcome"; right info note "The normal change review happens next; an emergency doesn't skip it." Page: Key-value Stage / What is happening / Critical production / P1, STEPS list, AUTHORISATION, then an empty form: What was done, Implemented at, Customers affected, Side effects, Proof drop-down
- [high] layout - Page shell (every board of this screen): board: Project-context page: breadcrumb, big title, project tab row, then content in a two-column layout (main ~2/3, side panel ~1/3) Page: Generic work-item page at /work/NNNN: single full-width column of stacked bordered sections; no project tab row and no side column
- [high] missing - Agent card (right column or above the main block): board: Tola/Chidi agent card with avatar, "PMO agent · done" status, ticked checklist of what the agent did with record refs, "Finished/Drafted time" and "Ask Tola" link Page: No agent card with checklist; at most a bare avatar + name strip, or nothing
- [high] layout - Mobile decision actions: board: Decision buttons ("Approve …", "Return …") pinned to the bottom of the screen in a white sticky bar; content short and quiet Page: Buttons are inline at the very end of a long scrolling page, some disabled grey
- [medium] missing - Step strip: board: "1 · Preauthorise · 2 · Implement · 3 · Retrospective · 4 · Report" small tab strip with current dark Page: Stages as a vertical list with DONE / IN PROGRESS / NEXT tags
- [medium] wording - Breadcrumb above title: board: Business path, e.g. "PROJECTS / TAMARIND LOANS / DELIVERY / REL-0091" (client and area are links) Page: "MY WORK / RELEASE / WORK 4801 · REL-0091" - work-queue path with a technical work number; not underlined like board links
- [medium] wording - Page title: board: "Client project · subject" (e.g. "Tamarind Loans · loan origination") Page: "<Work type> for <client>" (e.g. "Release gates for Kora Logistics"); also larger (40px vs 32px on board)

## SCR-51 - Escalation

12 boards. Summary: Escalation findings and decision panel replaced by a bottom form with three buttons.

- [high] layout - Escalation decision: board: "WHAT TOLA FOUND": 15 DAYS LATE, Delays, Already asked the client; right panel "DECIDE · PMO LEAD" with green "Escalate to the client" and "Don't escalate" Page: "ASKED FOR" with two text lines, then a "Decide · PMO Lead" form: note, blue "Escalate to the client", grey "Don't escalate" and "Return for rework" with helper text
- [high] missing - Findings: board: Facts agent found (days late, delays, times asked) Page: Not shown
- [high] layout - Page shell (every board of this screen): board: Project-context page: breadcrumb, big title, project tab row, then content in a two-column layout (main ~2/3, side panel ~1/3) Page: Generic work-item page at /work/NNNN: single full-width column of stacked bordered sections; no project tab row and no side column
- [high] missing - Agent card (right column or above the main block): board: Tola/Chidi agent card with avatar, "PMO agent · done" status, ticked checklist of what the agent did with record refs, "Finished/Drafted time" and "Ask Tola" link Page: No agent card with checklist; at most a bare avatar + name strip, or nothing
- [high] layout - Decision panel (right column): board: Red-orange headed panel "DECIDE · <ROLE>" holding the explanation, Note box, solid green approve button, outlined "Return with a note" (and red-outlined Reject, "Withdraw approval" where the board has them) and a footnote Page: No panel. A plain "Decide" form sits at the very bottom of a long page: blue primary button, secondary buttons greyed out until a note or evidence is chosen, with small grey helper text beside each; Evidence/proof drop-downs and counters ("0 / 4000") added
- [high] layout - Mobile decision actions: board: Decision buttons ("Approve …", "Return …") pinned to the bottom of the screen in a white sticky bar; content short and quiet Page: Buttons are inline at the very end of a long scrolling page, some disabled grey
- [medium] missing - Project tabs: board: Journey … Actions with Registers current Page: Absent; breadcrumb for escalations has no "REGISTERS" level

## SCR-52 - Monthly leadership report

10 boards. Summary: Report summary and reviewer panel replaced by nine key rows, report list and bottom form.

- [high] layout - Report review: board: "MONTHLY REPORT V1": four figures and "Open the full report"; right panel "DECIDE · LEADERSHIP REVIEWER" with green "Approve and send" and "Return with a note" Page: Long sections WHAT THE REPORT COVERS (9 mono rows), LEFT OUT, THE REPORT with SUPPORTED/PARTLY SUPPORTED/UNKNOWN tags, NEXT, then "Your review" form with blue "Approve and send", "Return with a note", red "Refuse" and an "Edit the report" bar
- [high] layout - Page shell (every board of this screen): board: Project-context page: breadcrumb, big title, project tab row, then content in a two-column layout (main ~2/3, side panel ~1/3) Page: Generic work-item page at /work/NNNN: single full-width column of stacked bordered sections; no project tab row and no side column
- [high] missing - Agent card (right column or above the main block): board: Tola/Chidi agent card with avatar, "PMO agent · done" status, ticked checklist of what the agent did with record refs, "Finished/Drafted time" and "Ask Tola" link Page: No agent card with checklist; at most a bare avatar + name strip, or nothing
- [high] layout - Decision panel (right column): board: Red-orange headed panel "DECIDE · <ROLE>" holding the explanation, Note box, solid green approve button, outlined "Return with a note" (and red-outlined Reject, "Withdraw approval" where the board has them) and a footnote Page: No panel. A plain "Decide" form sits at the very bottom of a long page: blue primary button, secondary buttons greyed out until a note or evidence is chosen, with small grey helper text beside each; Evidence/proof drop-downs and counters ("0 / 4000") added
- [high] layout - Mobile decision actions: board: Decision buttons ("Approve …", "Return …") pinned to the bottom of the screen in a white sticky bar; content short and quiet Page: Buttons are inline at the very end of a long scrolling page, some disabled grey
- [medium] state/behaviour - Setup / drafting / tuesday: board: Distinct drafting-in-progress and setup-needed states Page: Same generic stack; drafting progress not presented distinctly (motion-audit.md: no working/progress motion)
- [medium] wording - Breadcrumb above title: board: Business path, e.g. "PROJECTS / TAMARIND LOANS / DELIVERY / REL-0091" (client and area are links) Page: "MY WORK / RELEASE / WORK 4801 · REL-0091" - work-queue path with a technical work number; not underlined like board links

## SCR-53 - Management accounts (month-end)

22 boards. Summary: Station tracker and reviews panel missing; verified view lacks the key-figure strip.

- [high] missing - Station tracker under the title (finance): board: Row of 5-8 numbered station tiles ("01 Chidi investigates … 07 Verified"), done tiles dark, current tile orange, later tiles outlined; verified screens add a dark key-figures strip Page: Not on the page at all. Motion: the audit finds no station slide even where a tracker exists (motion-audit.md section 1)
- [high] layout - Reviews board: board: "REVIEWS · ONE PER PART" table (What's reviewed / Reviewer / State: APPROVED, NEEDS YOU, NOT YET, AFTER CALCULATION) and right "DECIDE · FINANCE REVIEWER" panel with Approve mapping / Return / Reject Page: Table with two rows only (Source, Mapping rule) in Part / Status / Reviewed columns; below, "Take this review" and "Recheck reviewers" buttons; no decision panel
- [high] layout - Verified board: board: Key-figure strip (SOURCE Approved, REVIEWS 6 of 6, CALCULATED 13 Nov, PUBLISHED, RECEIPTS 3 of 3, VERIFIED) plus NOT DONE BY THIS LINE rows with NEVER tags and blue "Open month-end" button Page: Key/value list "VERIFIED" (Calculated, Published, Verified, Receipts 3, Reviews) and one row "Not posted"; "Trial balances for this project" link; no Open month-end button
- [high] state/behaviour - Error shown on page: board: Drafting state shows the drafted mapping Page: Drafting page shows "We couldn't load the mapped rows." - error state not on board
- [high] missing - Agent card (right column or above the main block): board: Tola/Chidi agent card with avatar, "PMO agent · done" status, ticked checklist of what the agent did with record refs, "Finished/Drafted time" and "Ask Tola" link Page: No agent card with checklist; at most a bare avatar + name strip, or nothing
- [high] layout - Decision panel (right column): board: Red-orange headed panel "DECIDE · <ROLE>" holding the explanation, Note box, solid green approve button, outlined "Return with a note" (and red-outlined Reject, "Withdraw approval" where the board has them) and a footnote Page: No panel. A plain "Decide" form sits at the very bottom of a long page: blue primary button, secondary buttons greyed out until a note or evidence is chosen, with small grey helper text beside each; Evidence/proof drop-downs and counters ("0 / 4000") added
- [high] layout - Mobile decision actions: board: Decision buttons ("Approve …", "Return …") pinned to the bottom of the screen in a white sticky bar; content short and quiet Page: Buttons are inline at the very end of a long scrolling page, some disabled grey

## SCR-54 - Income detail schedule

14 boards. Summary: Station tracker missing; schedule review is long and decision form is at page bottom.

- [high] missing - Station tracker under the title (finance): board: Row of 5-8 numbered station tiles ("01 Chidi investigates … 07 Verified"), done tiles dark, current tile orange, later tiles outlined; verified screens add a dark key-figures strip Page: Not on the page at all. Motion: the audit finds no station slide even where a tracker exists (motion-audit.md section 1)
- [high] layout - Review: board: "PREPARED SCHEDULE" four rows (Report line, Detail rows, Duplicates resolved, Prepared by) + right panel "DECIDE · SCHEDULES REVIEWER" Approve schedule / Return / Reject + footnote Page: Five sections (WHAT WAS FOUND, THE SCHEDULE, INCOME ROWS, THE RESULT …), then "Your decision": Evidence drop-down, Note, three disabled buttons each with "Choose the evidence…" text, then "Rows to resolve" with row toggles and a second Reason form
- [high] missing - Agent card (right column or above the main block): board: Tola/Chidi agent card with avatar, "PMO agent · done" status, ticked checklist of what the agent did with record refs, "Finished/Drafted time" and "Ask Tola" link Page: No agent card with checklist; at most a bare avatar + name strip, or nothing
- [high] layout - Decision panel (right column): board: Red-orange headed panel "DECIDE · <ROLE>" holding the explanation, Note box, solid green approve button, outlined "Return with a note" (and red-outlined Reject, "Withdraw approval" where the board has them) and a footnote Page: No panel. A plain "Decide" form sits at the very bottom of a long page: blue primary button, secondary buttons greyed out until a note or evidence is chosen, with small grey helper text beside each; Evidence/proof drop-downs and counters ("0 / 4000") added
- [high] layout - Mobile decision actions: board: Decision buttons ("Approve …", "Return …") pinned to the bottom of the screen in a white sticky bar; content short and quiet Page: Buttons are inline at the very end of a long scrolling page, some disabled grey
- [medium] state/behaviour - Withdrawn board: board: Withdrawn state Page: Not captured (board unmapped); cannot compare
- [medium] wording - Title: board: "Income detail · October"; "FINANCE / SCHEDULES / SCH-0021" Page: "Income schedule for Kora Logistics"; "MY WORK / INCOME SCHEDULE / WORK 4203 · INCOME SCHEDULE: KORA LOGISTICS · SEPTEMBER 2026" (period differs)

## SCR-55 - Fixed asset schedule

14 boards. Summary: Station tracker, class table and Unknown warning missing; 11-section register dump.

- [high] missing - Station tracker under the title (finance): board: Row of 5-8 numbered station tiles ("01 Chidi investigates … 07 Verified"), done tiles dark, current tile orange, later tiles outlined; verified screens add a dark key-figures strip Page: Not on the page at all. Motion: the audit finds no station slide even where a tracker exists (motion-audit.md section 1)
- [high] layout - Schedule review: board: "SCHEDULE · OCTOBER" table of five asset classes (opening, additions, disposals, depreciation, closing in ₦M) with amber warning "Furniture's opening balance is Unknown… Shown as Unknown, not 0."; right panel with Approve schedule / Return / Reject / Withdraw approval Page: Eleven stacked sections (WHERE IT STANDS, REGISTER, ASSETS, CHANGES, CLOSING CONTROLS, DATES ON FILE, OPENING PROOF, DEPRECIATION SCHEDULE, NOTES, TOTALS, SCOPE, WHO MAY REVIEW WHAT) up to 3,200px; no class summary table, no Unknown warning; review form at the bottom with four greyed buttons and "Choose the evidence first."
- [high] missing - Agent card (right column or above the main block): board: Tola/Chidi agent card with avatar, "PMO agent · done" status, ticked checklist of what the agent did with record refs, "Finished/Drafted time" and "Ask Tola" link Page: No agent card with checklist; at most a bare avatar + name strip, or nothing
- [high] layout - Decision panel (right column): board: Red-orange headed panel "DECIDE · <ROLE>" holding the explanation, Note box, solid green approve button, outlined "Return with a note" (and red-outlined Reject, "Withdraw approval" where the board has them) and a footnote Page: No panel. A plain "Decide" form sits at the very bottom of a long page: blue primary button, secondary buttons greyed out until a note or evidence is chosen, with small grey helper text beside each; Evidence/proof drop-downs and counters ("0 / 4000") added
- [high] layout - Mobile decision actions: board: Decision buttons ("Approve …", "Return …") pinned to the bottom of the screen in a white sticky bar; content short and quiet Page: Buttons are inline at the very end of a long scrolling page, some disabled grey
- [medium] state/behaviour - Investigating: board: Agent investigating state Page: Page is ~8,255px tall (investigating) with raw register detail; no clear progress presentation
- [medium] wording - Breadcrumb above title: board: Business path, e.g. "PROJECTS / TAMARIND LOANS / DELIVERY / REL-0091" (client and area are links) Page: "MY WORK / RELEASE / WORK 4801 · REL-0091" - work-queue path with a technical work number; not underlined like board links

## SCR-56 - Cash forecast

14 boards. Summary: Station tracker missing; group version summary and right decision panel missing; evidence error shown.

- [high] missing - Station tracker under the title (finance): board: Row of 5-8 numbered station tiles ("01 Chidi investigates … 07 Verified"), done tiles dark, current tile orange, later tiles outlined; verified screens add a dark key-figures strip Page: Not on the page at all. Motion: the audit finds no station slide even where a tracker exists (motion-audit.md section 1)
- [high] layout - Group review: board: "GROUP VERSION" rows (Rows 3 OF 5, Recipients GROUP CFO, Template GROUP REPORT · TEST) and amber note "Who reviews group forecasts isn't set yet. Sample reviewer shown."; right panel with green "Approve group version" / Return / Reject Page: Key-value block, WHERE IT STANDS, FORECAST MONTHS table; form at the bottom "Group version review · Reviewing as Finance" with greyed buttons and "Write a note first."; no policy-gap note
- [high] state/behaviour - Evidence error: board: Review shows evidence Page: "We couldn't load the evidence on file." appears on the review page
- [high] missing - Agent card (right column or above the main block): board: Tola/Chidi agent card with avatar, "PMO agent · done" status, ticked checklist of what the agent did with record refs, "Finished/Drafted time" and "Ask Tola" link Page: No agent card with checklist; at most a bare avatar + name strip, or nothing
- [high] layout - Decision panel (right column): board: Red-orange headed panel "DECIDE · <ROLE>" holding the explanation, Note box, solid green approve button, outlined "Return with a note" (and red-outlined Reject, "Withdraw approval" where the board has them) and a footnote Page: No panel. A plain "Decide" form sits at the very bottom of a long page: blue primary button, secondary buttons greyed out until a note or evidence is chosen, with small grey helper text beside each; Evidence/proof drop-downs and counters ("0 / 4000") added
- [high] layout - Mobile decision actions: board: Decision buttons ("Approve …", "Return …") pinned to the bottom of the screen in a white sticky bar; content short and quiet Page: Buttons are inline at the very end of a long scrolling page, some disabled grey
- [medium] missing - Agent strip: board: Chidi card with detail Page: Only a blank "Chidi" avatar strip with blue outline above the content

## SCR-57 - BU staff-cost totals

14 boards. Summary: Station tracker and decision panel missing; totals show cost only.

- [high] missing - Station tracker under the title (finance): board: Row of 5-8 numbered station tiles ("01 Chidi investigates … 07 Verified"), done tiles dark, current tile orange, later tiles outlined; verified screens add a dark key-figures strip Page: Not on the page at all. Motion: the audit finds no station slide even where a tracker exists (motion-audit.md section 1)
- [high] layout - Totals review: board: "TOTALS · AGGREGATES ONLY": four business units with staff counts and cost; right panel "DECIDE · BU REVIEWER": note, green "Approve totals", Return, Withdraw approval Page: Table of three units with cost only (no staff count); "Result review" header box; decision area is a radio evidence list and two rows of disabled grey buttons (Staff totals / Historical review): no note box in the panel
- [high] missing - Agent card (right column or above the main block): board: Tola/Chidi agent card with avatar, "PMO agent · done" status, ticked checklist of what the agent did with record refs, "Finished/Drafted time" and "Ask Tola" link Page: No agent card with checklist; at most a bare avatar + name strip, or nothing
- [high] layout - Decision panel (right column): board: Red-orange headed panel "DECIDE · <ROLE>" holding the explanation, Note box, solid green approve button, outlined "Return with a note" (and red-outlined Reject, "Withdraw approval" where the board has them) and a footnote Page: No panel. A plain "Decide" form sits at the very bottom of a long page: blue primary button, secondary buttons greyed out until a note or evidence is chosen, with small grey helper text beside each; Evidence/proof drop-downs and counters ("0 / 4000") added
- [high] layout - Mobile decision actions: board: Decision buttons ("Approve …", "Return …") pinned to the bottom of the screen in a white sticky bar; content short and quiet Page: Buttons are inline at the very end of a long scrolling page, some disabled grey
- [medium] wording - Breadcrumb above title: board: Business path, e.g. "PROJECTS / TAMARIND LOANS / DELIVERY / REL-0091" (client and area are links) Page: "MY WORK / RELEASE / WORK 4801 · REL-0091" - work-queue path with a technical work number; not underlined like board links
- [medium] wording - Page title: board: "Client project · subject" (e.g. "Tamarind Loans · loan origination") Page: "<Work type> for <client>" (e.g. "Release gates for Kora Logistics"); also larger (40px vs 32px on board)

## SCR-58 - Ledger source

12 boards. Summary: Station tracker and evidence summary missing; "record unavailable" banner on every board.

- [high] missing - Station tracker under the title (finance): board: Row of 5-8 numbered station tiles ("01 Chidi investigates … 07 Verified"), done tiles dark, current tile orange, later tiles outlined; verified screens add a dark key-figures strip Page: Not on the page at all. Motion: the audit finds no station slide even where a tracker exists (motion-audit.md section 1)
- [high] layout - Ledger source: board: "EVIDENCE": Captured by, Observed by (FOUND), Lineage; right panel "DECIDE · LEDGER REVIEWER" with green "Approve reference", red-outlined "Reject", footnote "Ledger review is approve or reject only…" Page: THE SOURCE (nine mono rows), WHAT WAS OBSERVED, then "Review this reference" with radio evidence list, Reason, greyed Approve/Reject with helper text
- [high] state/behaviour - Error banner (every board of this screen): board: No error Page: Amber "This record is unavailable. Try again" banner under the form on every board
- [high] missing - Agent card (right column or above the main block): board: Tola/Chidi agent card with avatar, "PMO agent · done" status, ticked checklist of what the agent did with record refs, "Finished/Drafted time" and "Ask Tola" link Page: No agent card with checklist; at most a bare avatar + name strip, or nothing
- [high] layout - Decision panel (right column): board: Red-orange headed panel "DECIDE · <ROLE>" holding the explanation, Note box, solid green approve button, outlined "Return with a note" (and red-outlined Reject, "Withdraw approval" where the board has them) and a footnote Page: No panel. A plain "Decide" form sits at the very bottom of a long page: blue primary button, secondary buttons greyed out until a note or evidence is chosen, with small grey helper text beside each; Evidence/proof drop-downs and counters ("0 / 4000") added
- [high] layout - Mobile decision actions: board: Decision buttons ("Approve …", "Return …") pinned to the bottom of the screen in a white sticky bar; content short and quiet Page: Buttons are inline at the very end of a long scrolling page, some disabled grey
- [medium] wording - Breadcrumb above title: board: Business path, e.g. "PROJECTS / TAMARIND LOANS / DELIVERY / REL-0091" (client and area are links) Page: "MY WORK / RELEASE / WORK 4801 · REL-0091" - work-queue path with a technical work number; not underlined like board links

## SCR-59 - Payroll run (match and totals)

18 boards. Summary: Payroll run page replaces the compact totals review; restricted markings missing.

- [high] missing - Station tracker under the title (finance): board: Row of 5-8 numbered station tiles ("01 Chidi investigates … 07 Verified"), done tiles dark, current tile orange, later tiles outlined; verified screens add a dark key-figures strip Page: Not on the page at all. Motion: the audit finds no station slide even where a tracker exists (motion-audit.md section 1)
- [high] layout - Payroll totals / match: board: "Totals review": Business unit / Staff counts (Delivery 58 … Not matched 3); decision bar with Approve totals / Return; restricted payroll label Page: Payroll run page: PAYROLL RUN, INPUTS (SeamlessHR/Pension cards with PASSED), COMBINED, MATCH, HR STAFF SNAPSHOT receipt, "See the match rows", note, greyed Approve/Return, "Run aggregate", "Ask HR to correct"; business-unit counts missing
- [high] missing - Agent card (right column or above the main block): board: Tola/Chidi agent card with avatar, "PMO agent · done" status, ticked checklist of what the agent did with record refs, "Finished/Drafted time" and "Ask Tola" link Page: No agent card with checklist; at most a bare avatar + name strip, or nothing
- [high] layout - Decision panel (right column): board: Red-orange headed panel "DECIDE · <ROLE>" holding the explanation, Note box, solid green approve button, outlined "Return with a note" (and red-outlined Reject, "Withdraw approval" where the board has them) and a footnote Page: No panel. A plain "Decide" form sits at the very bottom of a long page: blue primary button, secondary buttons greyed out until a note or evidence is chosen, with small grey helper text beside each; Evidence/proof drop-downs and counters ("0 / 4000") added
- [high] layout - Mobile decision actions: board: Decision buttons ("Approve …", "Return …") pinned to the bottom of the screen in a white sticky bar; content short and quiet Page: Buttons are inline at the very end of a long scrolling page, some disabled grey
- [medium] wording - Restricted marking: board: "PAYROLL · RESTRICTED / PAY-0010" and "HR ROLES ONLY" Page: Not shown on the page; "Not recorded" placeholders in COMBINED (Matched, Unmatched) where board has real values
- [medium] wording - Breadcrumb above title: board: Business path, e.g. "PROJECTS / TAMARIND LOANS / DELIVERY / REL-0091" (client and area are links) Page: "MY WORK / RELEASE / WORK 4801 · REL-0091" - work-queue path with a technical work number; not underlined like board links
