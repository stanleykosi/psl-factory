# PM line stations — design brief (9 Dec 2026)

The design engineer's ask: every line a PM works on should feel like **Costing**: one station at a time, Tola has already done the work, the person adjusts and confirms, and approvers can click back through every station. It should not be a long scroll of cards and forms filled in one by one. Each line can have its own look, but the Costing idea runs through all of them.

Canvas: "PSL Factory · PM line stations", https://claude.ai/artifact/HSxGkxPJVPMKBvpHQSWZR9
Local source: design/canvas/pm-lines/project/

## The Costing pattern (reference boards in design/canvas/project/)
Read these first, especially their HTML structure, colours, type and spacing: STATION-f-desktop (Estimates), STATION-f-scope-desktop, STATION-f-costing-desktop, STATION-f-price-desktop, STATION-f-approve-desktop, STATION-f-bidoutcome-desktop, STATION-f-sow-desktop, STATION-f-sowreview-desktop and STATION-f-clientsigns-desktop. Also read the phone versions.

Every station board has:
1. The app top bar (PSL FACTORY · My work · Projects · Overview · Assistant · Setup · user · Start work), the breadcrumb, the line title and the sub-line (project · client · reference · PM), a SAMPLE DATA tag, and a state chip (YOUR TURN / TOLA IS WORKING / WAITING FOR … / DONE).
2. **The station row**: numbered stations across the top, each marked Done / Your turn / Not yet / Waiting. Every station is clickable, so anyone (an approver above all) can step back through what was done.
3. **The main area is Tola's work, ready to change.** Values are already filled in, and changes are made in place: steppers (− +), toggles, chips, inline editable text, a × to remove a suggestion (edit by clicking into the text; keep by leaving it, as in Costing: no Keep / Edit / Remove buttons — design engineer, 9 Dec), and "Changed · was …" markers. A **Why?** on any line opens Tola's reasoning, with the source quoted.
4. **A summary that updates as you change things** (the Costing "ESTIMATE · UPDATES AS YOU CHANGE" panel). Each line has its own version, e.g. actions by owner, RAG status, readiness count or days to go-live.
5. **One clear button**, e.g. "Confirm estimate", with a line under it saying what gets recorded ("Records Camala Chelsea and the time when you confirm. Nothing to upload."). There is also a "Back to all of Tola's numbers" or equivalent reset.
6. **Reference** tabs or a side panel with the source documents and records that station relies on (the bid document, the SOW, earlier stations, approvals so far).
7. **Approval stations** (the STATION-f-approve and sowreview pattern): the approver sees what was decided and what changed from Tola's version, then Approve or Return with a note. On return, Tola rewrites and the note shows.
8. **Waiting / Tola working** state (as in LINE-pmo-minutes-stations): a step list with ticks, e.g. "Reading the transcript · 6 pages · Done".
9. Proof is uploaded only where something came from outside (a client signature, a client's email). Internal records need no upload.

Rules: plain business language with no technical IDs on screen (references like CR-001 are fine); real people's roles; no invented PSL business rules or amounts. Unknown values show "PSL to confirm" or "[CLIENT TO CONFIRM]". Use the same type, colours and components as the Costing boards. Desktop boards are 1440 wide with `"expand":"fill"`; height to fit the content.

## Sample data (continue the Costing story)
- Project: **Harbourline Fleet Tracker** for Harbourline Fresh Foods Ltd. Bid HFF-RFP-2026-014, won. SOW ₦28,600,000, signed.
- People: PM **Camala Chelsea**, PMO Lead **Kosisochukwu Eze**, CTO **Tunde Bakare**, CEO **Ojowa Odunayo**. Client contact: **Adaora Nwosu**, Operations Director.
- Team from Costing: PM/BA, Senior Developer, 2 Developers, UI/UX, QA Tester, Infrastructure Engineer, Security Engineer. Indicative length about 12 weeks. Driver app + dispatch dashboard. Pilot in April 2027, rollout in May 2027.
- Use dates in Dec 2026 to Apr 2027.

## The lines and stations to draw (desktop; phone after the design engineer comments)
Station names may be improved for plain English. Some lines merge automatic steps into the person station that follows, as Costing does: Tola's investigation becomes the "Tola is working" state of the next station, not a station of its own.

**L01 Log a received bid**: 1 Read the bid (Tola reads the RFP: client, title, deadline, contacts, requirements, with Why? and quoted sources) · 2 Confirm and start Costing.

**L04 Engagement**: 1 Project details (Tola fills the name, client, primary contact, dates, value and suggested project ID from the signed SOW; the PM edits and confirms; the contact is picked or added inline) · 2 Assign the PM (PMO Lead; shown as "already named: skipped" when the PM is set) · 3 Registered → Planning starts (done state with hand-off receipt).

**L05 Planning**: 1 Plan (Tola drafts phases and milestones from Costing's estimate. Edit like Estimates: steppers on weeks, drag order, milestone dates, billing stages linked to the SOW split. Running summary: weeks, go-live date, stages vs SOW) · 2 Baseline agreed (the PM records the client's agreement and who signed; proof upload only for the client's signature/email) · 3 Hand off to delivery (receipt: Release work created).

**L06 Log an issue**: 1 The issue (the PM types or pastes a sentence, or Tola reads an email. Tola fills the title, severity, area and suggested owner, with Why?) · 2 Owner acknowledges and reports (owner's view: acknowledge, report findings and fix date) · 3 Close (the PM checks it is resolved; verified).

**L07 Request a change**: 1 The change (Tola drafts the change from the client's request: module, what changes, category) · 2 Impact (Tola suggests each team's assessment in one grid: Engineering, QA, Infra and Security, each with effort days as steppers and cost / timeline / client Yes/No toggles. Each team confirms its row. Running summary: total days, adds cost?, moves the go-live?) · 3 Decide (PM or any PMO Lead: approve/return; one decision covers every role) · 4 Authorise (shows the re-pricing needed when cost changes: "PSL to confirm how this is re-priced") · 5 Change notice (Tola drafts, PMO Lead reviews, send) · 6 Execution and go-live evidence · 7 Close with signatures.

**L08 Minutes**: 1 The meeting (upload the transcript or notes, or "The client sent the actions"; Tola is working state) · 2 Decisions & actions (Tola's suggestions with Keep / Edit / Remove. Owners can be PSL staff or client attendees, with due dates as chips and a quote from the transcript under Why?. Running summary: actions by owner, client-owned count) · 3 Draft minutes (Tola's draft, editable) · 4 PMO Lead review · 5 Send (the PM records the send; delivered).

**L09 Escalation**: 1 The problem (the PM states it; Tola investigates and gathers the evidence: late milestones, open issues, client silence) · 2 Decide to escalate (PMO Lead: escalate to whom, urgency) · 3 Draft the communication (Tola drafts; editable) · 4 Review · 5 Send and confirm received.

**L10 Weekly report**: 1 The week (Tola collects the week's records: milestones moved, issues, changes, risks) · 2 The update (Tola writes; the PM adjusts RAG toggles per area and edits the wording; running summary of overall RAG) · 3 PMO Lead review · 4 Send to the client.

**L11 Leadership report** (PMO Lead / CEO): 1 The period (Tola gathers across projects: RAG per project, money in, risks) · 2 Draft (editable) · 3 Review (CEO) · 4 Publish to recipients.

**L12 Emergency production fix**: 1 What happened (Tola investigates the incident) · 2 Preauthorise (CTO) · 3 Outcome (the PM records the fix outcome) · 4 Retrospective decision · 5 Report (Tola drafts, review, publish).

**L13 Release readiness**: 1 Progress (Tola checks design, test and UAT evidence against the plan: a checklist with what's missing and who owns it) · 2 Readiness decision (PMO Lead) · 3 Record the release.

**L14 Go-live acceptance**: 1 Go-live document (Tola drafts) · 2 Review · 3 Send to the client · 4 Signatures (PM and client).

**L15 Hypercare**: 1 Observations (Engineering errors, Infra availability, entered as numbers with steppers or Tola reads them) · 2 Evaluate (Tola's verdict against the criteria; the PM confirms).

**L16 Support handover**: 1 Handover pack (Tola drafts: runbooks, contacts, open issues) · 2 Review · 3 Send · 4 Support acknowledges.

**L17 Project archive**: 1 Inventory (Tola lists every artifact found, with Keep / Remove toggles and missing items flagged) · 2 Archive (storage rule shown; confirm).

**L18 Project closure**: 1 Closure report (Tola drafts: delivered vs SOW, money billed and received, lessons) · 2 Finance confirms · 3 Closure decision (PMO Lead) · 4 Closed.

## File naming and canvas
`project/L<nn>-<line>-<n>-<station>-desktop.dc.html`, e.g. `project/L08-minutes-2-actions-desktop.dc.html`. Write the files only; the lead adds them to canvas.json and publishes. Use the Tola avatar `<img src="/_blob/1edc867478209be5350f9ab937b5d1f3">` (this canvas's own copy; never the main canvas's id). Keep `<script src="./support.js"></script>` exactly. Every board needs the `<script type="text/x-dc" data-dc-script>` block with `$preview` {width:1440, height:<h>}. Use plain static markup like the Costing boards; interactivity is optional.

Links between a line's stations: each station chip in the station row links to that station's board (`href="L08-minutes-1-meeting-desktop.dc.html"`), so Play clicks through.

## Row rules from Costing (design engineer, 9 Dec — follow on every board)
- Row order: content, then Why?, then the × as the very last column on the right. Nothing after the ×.
- No source chips in rows (no "RFP p.1", "SOW §4" and the like). Costing dropped them in code; the source lives in Why?.
- No RFP addendum handling anywhere.
- Edit by clicking into the field; keep by leaving it; × removes. No Keep / Edit / Remove buttons.
- A removed row shows struck through with "Put back" in the last column.
- The summary panel on the right is only as tall as its content and sticky while scrolling.
- A change marker never moves the layout: one small "Changed · was …" tag floats on the field's top-right edge.
- Toggles, steppers and tags are only as wide as their contents: never stretch them to fill a column.
- Every report or client document has "Download PDF" (from its template) at the top of the right panel on its review station, like Costing's SOW.
