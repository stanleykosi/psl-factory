# Live test findings, 10 Dec 2026

Each finding says where it was seen, what happened, why it matters, and the fix. Status: open, fixing (with branch), fixed (with PR), or held (needs the design engineer or PSL).

## Minutes (L08)
1. **Who was there leaves out the client.** Where: work 17, Confirm decisions & actions. What: Tola found Ojowa Odunayo (Lendora) in the transcript and gave Ojowa two actions, but the attendee list only offers PSL staff. Why it matters: the client minutes say who attended, and a client attendee can own an action but cannot be listed as present. Fix: let the PM add client attendees, and pre-fill them from Tola's reading as the boards show ("4 people: 2 from PSL, 2 from Harbourline"). Status: open, goes into the L08 build.
2. **Old minutes can't move to the new reading setting.** Where: work 10 (MTG-001). What: after Tola's transcript reading was switched on, work 10 stops with "policy_changed: explicit revalidation required". Adopting the new setting needs one person who holds both "manage (factory)" and "activate policy" on Lendora, and nobody on live does. Why it matters: every minutes work in flight when a setting changes gets stuck with no way forward. Fix: needs a decision on who may adopt a changed setting for an in-flight work. Work 17 replaces work 10 for the demo. Status: held for the design engineer.

## Weekly report (L10)
3. **Stuck with no button.** Where: work 11, Publish to the client. What: "Why it is stuck" says "Selected native report inventory changed; explicitly review the current source snapshot", but the page has no control to do that review. The More menu offers only Pause and Cancel. Why it matters: the PM is told to act but cannot, and the wording is technical. Fix: in the L10 build, show the PM what changed since the draft and a "Review the new records" button that makes Tola redraft; then the PMO Lead reviews again. Status: open, goes into the L10 build.

## Everywhere
4. **Technical "Why it is stuck" text.** Where: works 10, 11 and 17. What: messages such as "policy_changed: explicit revalidation required; budget is not reset", "BUDGET_EXHAUSTED: aggregate work allowance…" and "Human confirmation of actual decisions, attribution and commitments required". Why it matters: the product rule is plain business language. Fix: map each stop to a plain sentence with the next action; the new station pages replace this panel. Status: open, covered by each line's build.
5. **Work pages are slow to open.** Where: /work/10, /work/11, /work/17. What: about 15–20 s on "Loading…" before the page shows. Why it matters: every station page will feel broken. Fix: find the slow API call (the network list showed repeated /work and /role-dashboard calls). Status: open.
6. **A refused database step burned the whole allowance.** Where: works 10 and 11 overnight. What: the publication refusal retried every few minutes until all 40 steps were used. Fix: PR in progress on fix/step-database-errors. The 67 steps lost on works 10 and 11 were given back with `resume_report_publications` at 02:10 (audited; nothing deleted). Status: fixing.

## 7. Live browser lost its sign-in after the restart (05:45)
- **Why:** the restart cleared the browser pane's session cookie, and sign-in needs a password. I don't enter passwords.
- **Where:** localhost:3002/sign-in.
- **What:** live browser tests of L01 and L04 (merged in #311) wait until the design engineer signs in on the pane as Camala, or names another way in. The builder checked both lines at 1440 and 390 on a copy database before merging.

## 8. Planning's plan can't be edited, but the board draws it editable (06:45)
- **Why:** the L05 Plan board is "Tola's plan · change anything". It has drag-to-reorder phases, a weeks stepper, editable phase and milestone names, Add a phase, and Changed/"was" tags in the summary. #312 shows Costing's milestones read-only, because Planning has no write for the plan. The fidelity scores were desktop 54–59 and phone 72.
- **Where:** /work/<planning>, the Plan station. The Baseline station is also missing the client's title and date agreed, the proof upload and "Asked for changes". The Hand-off station is missing "Team told" and "Release work created".
- **What:** a fix group to add a plan revision write on the planning record, so the PM's changes to phases, weeks and milestones are stored with who and when; Costing stays as it is. Plus the baseline fields and the hand-off receipts. Whether changing weeks after a signed SOW needs anyone's approval is a business rule, so that is held for the design engineer and PSL.

## 9. Leadership report differs from its boards (08:40, #314)
- **Why:** some board controls need data or rules the product doesn't have.
- **Where:** /work/<leadership report>.
  - **Period station:** each project's RAG status, top risk and money in show "PSL to confirm". There's no Month/Quarter/Pick dates and no "Use these projects".
  - **Draft station:** "Save changes" with a reason replaces "Send to the CEO", because review is requested automatically.
  - **Review station:** "What changed from Tola's draft" isn't drawn, because the first draft isn't kept apart from its correction.
  - **Publish station:** there's no per-recipient Send/Skip, covering note or subject; recipients come from PSL's settings.
- **What:**
  - **Held for PSL:** project status and top risk, money in, recipient choice, and the covering note.
  - **For the design engineer:** the Draft station stays editable after drafting for anyone allowed to correct the report, which bends the "past stations read-only" rule. Keep it?
  - **Download PDF:** it opens the browser's print window ("Save as PDF"), because there's no PDF renderer for this report.

## 10. Issue and Change differ from their boards (09:10, #315)
- **Why:** some board controls need data or rules the product doesn't have.
- **Where:** issue work and change work pages.
- **What:**
  - **Issue:** 3 stations, as the boards' station row shows; the workbook board is a variant of station 1.
  - **Held for PSL:**
    - Issue: fix date, "Not mine", one-click close, severity and owner editing, priority.
    - Change: re-pricing and extra fee, the notice wording and its Download PDF (the notice text isn't served yet), Tola's draft with "Changed · was" tags, category labels, go-live dates, and a single decision across roles (the server has one decision per role).
  - **Look:** the notice, execution and closing forms reuse the existing forms, so they look different from the boards. A fix group will restyle them to the boards.
  - **Tests:** the old Change tests for errors, CSRF and the follow-through were removed. A follow-up PR is restoring them against the new pages.

## 11. Issue: setting an owner asks for a "proof" from a technical list (09:15, live, work 8)
- **Why:** an issue with no owner can only move on if the PM sets one. The form makes the PM pick a "Proof" from about 35 raw records ("Policy decision · version 14", "Prd · version 1", "Sow · version 1"). This breaks the rules that internal records need no proof upload and that the page speaks plain business language. The coordinator list also offers only Camala. On the board, the owner is the engineer, Tunde Bakare (CTO), and is set when the issue is logged.
- **Where:** /work/8 (Lendora ISS-001), Owner station, "Set an owner".
- **What:**
  - Set the owner at "The issue" station, as the board shows, with a plain person picker and no proof.
  - The picker should list the project's people.
  - The right panel says "Nothing to record on this station from you" while "Set an owner" is the PM's next step. Make the panel's main button "Set the owner".
  - "Why it is stuck. Waiting for the owner's update" is wrong when there is no owner; it should say "No owner yet".
  - The header misses the board's project, client and bid line under the title.

## 12. The live app is slow while builders run (09:15)
- **Why:** with three builders running type checks and tests, the laptop hit a load of 294, with swap 4.3 of 5.1 GB used. My work and the work pages took 20–40 s. My work polls the queue every 12–20 s, and each call keeps the 4 gunicorn workers at about 40% CPU each.
- **Where:** /my-work, /work/<id>.
- **What:**
  - Live testing has to run with at most one builder.
  - The My work poll should back off while the tab is hidden.
  - The /me and /role-dashboard reads are sent twice per page load; send them once.
- **Decided 10:05 (design engineer, PSL to confirm):** changing the plan after a signed SOW needs no approval. The PM records it, with who and when kept. Finding 8 is no longer held.

## Live test round 2 (10 Dec, from 13:20, lines 1–10 on API 1.104.0, as Camala)

### 13. Issue: setting the owner sends the issue back to station 1, stuck on a technical error (work 8)
- **Why:** after the PM sets the owner, the work should move on to the owner's acknowledgement. Instead it goes back to "The issue · Your turn" with no button to go forward, so the line is a dead end.
- **Where:** /work/8 → Owner acknowledges and reports → Set the owner (Camala Chelsea).
- **What:**
  - The owner is saved: it shows "Owner: Camala".
  - The banner then reads "Why it is stuck. STALE_VERSION: issue or reference head changed; explicitly adopt the current source", and station 1 is "Your turn" with no action button.
  - Setting the owner changes the issue's version, and the work then waits for someone to adopt the new version. The owner step should adopt it itself, or the page should offer a plain "Use the issue as it is now" button.
  - Also: "No owner yet…" is repeated three times on the owner station, the Owner label shows twice, and the right panel's hint said "Choose the follow-up coordinator."
  - The picker still offers only Camala: no engineer holds issue.own on Lendora (access question still open).

### 14. Weekly report: at Send, "Review the changed sources" silently restarts the PMO Lead review (work 11)
- **Why:** the PM is at the last station to send an approved report. The button reads like "look at what changed", but it sends the report back for approval with no warning and never shows what changed.
- **Where:** /work/11 → Send to the client → "Review the changed sources".
- **What:**
  - After the click, Review is "Waiting" and Send is "Not yet". There was no confirm and no list of the changed records.
  - Before the click, Send showed "Your turn" and also "Nothing is needed from you now". There were 0 recipients and no form to record the send.
  - The title reads "Reviewed weekly client report", not "Weekly report · Lendora". The header has no project or client.
  - The report's Scope section pastes the whole SOW scope, several hundred words, into a weekly update.

### 15. Minutes: Send for review fails once with "This changed while you were working" (work 17)
- **Why:** the PM had changed nothing, so the first click shouldn't be refused.
- **Where:** /work/17 → Draft minutes → Send for review.
- **What:**
  - The first POST to review-request returned 409 stale_version, and the page said "This changed while you were working…". The second click worked.
  - After sending, the header reads "PM Kosisochukwu Alimba", not Camala; the header shows the wrong person as PM.
  - The draft station has several problems:
    - "Why it is stuck. Send the exact client minutes draft for review." — it isn't stuck; it's the PM's turn.
    - Attendees "Not recorded" and Participants "not yet mapped", though the summary names Ojowa.
    - Timeline, Risks and Dependencies read "not established by this selected local PMO packet… explicit coverage gap", which is technical wording.
    - Owners and Deadlines repeat the Actions list.

### 16. Nothing to plan: no project is ready for Planning, so the new plan editor and billing stages can't be tried on live data
- **Why:** to test Tola's phases and billing stages, a project must come through Costing with the new billing stages and a signed SOW.
- **Where:** Start → Planning → Project: Anchoria and AMG both show "Nothing to start from yet on this project". Lendora's plan was confirmed on 9 Dec under the old code.
- **What:**
  - A new project has to run from Costing to signed SOW, which needs the team leads' estimates and the approvers.
  - The Start form asks for a "Planning packet", which is technical wording; it should say which signed SOW or engagement.

### 17. Plain-language gaps seen across lines
- **Start menu names:**
  - "Engagement identity and planning handoff";
  - "Escalation decisions and verified communication";
  - "Reviewed weekly client report";
  - "Formal minutes and action handoff";
  - "Delivery gates and release evidence".
- **Headers:** no project or client line on Weekly report, Issue, Minutes or Planning; Planning shows only "LENDORA-2026-12-09".
- **Costing:**
  - Client signs shows "Price: Unknown" on a signed SOW.
  - My work shows work 5 as "FIX · Prior commercial submission needs review" while the work is Verified and all 9 stations are done.
- **Planning receipt:** it shows the technical id "planning-packet-188".

### 18. Escalation and Minutes: the header and the decider show Kosisochukwu Alimba as PM, not Camala (work 18, work 17)
- **Why:** Camala is Lendora's PM and raised the escalation. Your 10 Dec decision was "the PM or a PMO Lead decides", but the Decide station names only Kosisochukwu Alimba, and Camala gets no Decide button.
- **Where:** /work/18 (escalation raised by Camala on ISS-001, To the client) → Decide to escalate. Also /work/17 after Send for review.
- **What:**
  - The header says "LENDORA-2026-12-09 · PM Kosisochukwu Alimba". "Who decides" is Kosisochukwu Alimba, and the panel says "Waiting for the project's PM or a PMO Lead".
  - Either the header shows the person the work is waiting on and labels them "PM", or the work's PM is set wrongly. Check "Who does what" for Lendora, and that the PM gets the decision.
  - Starting the escalation works well: Tola pre-wrote the reason from the issue record, and the Problem station was done in about 30 s.

### 19. Change: "PSL to confirm" wraps one letter per line in the price table (work 9)
- **Where:** /work/9 → Authorise → The price → Extra fee, at the 800 px pane width.
- **What:** the value column is too narrow, so "PSL to confirm" stacks one letter per line.
- **Behaviour:** the change is correctly held at Authorise until PSL's re-pricing rule exists. The button is disabled with a plain reason. Because of that hold, the Change notice, execution and close screens can't be reached on live.

### 20. Escalation: "Escalate and let Tola draft" fails with no note, though the page says a note is only for return or refuse (work 18, as Kosisochukwu)
- **Why:** the PMO Lead pressed the main button as the page invited, and got a technical error.
- **Where:** /work/18 → Decide to escalate → "Escalate and let Tola draft", with the note empty.
- **What:**
  - The POST returned 422, and the alert read "Check the request fields. Check the required fields and allowed values."
  - With a one-line note it worked: the decision was recorded and Tola started drafting.
  - Either the server should accept an empty note for "escalate", or the page should ask for the note, in plain words.
  - Header: after the decision it says "PM Camala Chelsea"; before, it said "PM Kosisochukwu Alimba". The header's "PM" changes to whoever the work waits on (same as finding 18).

### 21. Weekly report: loops between "sources changed" and review; the PMO Lead can't review it (work 11, as Kosisochukwu)
- **Why:** the report can never reach Send. Each time Camala reviews the changed sources, the sources are "changed" again. The PMO Lead sees no report and no Approve or Return.
- **Where:** /work/11 → PMO Lead review, signed in as Kosisochukwu Alimba (PMO Lead).
- **What:**
  - The page says "Sources changed since Tola drafted. The project's PM reviews them, then the report goes on." and "The report's text isn't available to you here."
  - It shows "Waiting for the PMO Lead to review the report." to the PMO Lead, with no buttons.
  - Likely cause: the snapshot compares against records that keep changing (open issues, work items), so it never settles. The PMO Lead's read also hides the text while sources are stale.

### 22. Minutes: the Send station says Ojowa was "not at the meeting" (work 17)
- **Where:** /work/17 → Send, after the PMO Lead approved.
- **What:**
  - It lists "Ojowa Odunayo · Owns an action; not at the meeting".
  - Ojowa was at the call, but work 17 was confirmed before client attendees could be marked, so attendance is empty.
  - Old data, but the wording should be "attendance not recorded", not "not at the meeting".
  - The PMO Lead review banner read "A PMO Lead approval of this exact outward projection is required", which is technical wording.
  - The approval itself worked; Send now waits for Camala.

### 23. Escalation: Tola's draft reads like a data dump, not a note to the client (work 18)
- **Why:** this is what the client receives. It should read as a short letter: what's wrong, what we need from you, by when.
- **Where:** /work/18 → Draft the message (as Camala), and the Review read.
- **What:**
  - The paragraph headings are raw keys: "executive_summary", "issue_status", "issue_impact", "issue_resolution", "next_steps".
  - There are 11 paragraphs with repeats: status, issue_status and risks all say "open, high".
  - The subject is "Issue ISS-001: escalate to Client #1".
  - "To" says "Recipients not available to you." to the PM, who has to send it.
  - The board shows a letter: greeting, the problem, what we need, by when, sign-off.
  - Sending for review worked first time; it now waits on the PMO Lead.

### 24. Minutes: finished as "Sent" with delivery to Camala, and the PM never chose to send it (work 17)
- **Why:** the PM expects to send the approved minutes to the client, or record that they did. Instead the line finished by itself. "Delivery: Confirmed · Camala Chelsea · Delivered · 10 Dec 12:47" reads as if the minutes went to the PM.
- **Where:** /work/17 after the PMO Lead approved; Send is Done.
- **What:**
  - Ojowa, the client contact, is listed but shows no delivery.
  - Find out whether the factory sent a delivery to the PM's own address (the minutes' "publisher"), and make Send show who it really went to.
  - If sending to the client isn't set up, ask the PM to record the send, as the Weekly report does.

### 25. Escalation: after approval, Send shows technical or stale text, and no one can see the recipients (work 18)
- **Where:** /work/18 → Review (approved by Kosisochukwu with no note, which worked) → Send and confirm.
- **What:**
  - Right after approving, the Send station said "Tola is reading the issue and who needs to decide.", text left over from station 1.
  - A minute later it said "Reserve the reviewed communication for configured recipients", which is technical wording.
  - "Recipients not available to you" is shown to the PMO Lead and the PM alike, so nobody can check who the client note goes to.
  - "The factory sends the approved note by itself", but after about a minute it still showed "Not sent yet".
  - Compare minutes work 17, which finished as delivered to Camala (finding 24). Check where the factory actually sends client notes in this setup.

## Re-test after the round 2 fixes (10 Dec, 15:10–15:30, API 1.105.0, as Camala)
- **Escalation (work 18):** ✅ end to end. After the Lendora change, Send showed "Sending from the factory is not set up… Send the approved note yourself, then record it here." Recorded: to Ojowa Odunayo, Lendora · Email · 10 Dec. Status is now "Sent, waiting for the reply", with an optional client-reply form.
- **Issue (work 8):** ✅ no longer stuck. It moved to "Owner acknowledges and reports" with owner Camala.
- **Weekly report (work 11):** ✅ the loop is gone. It now waits for the PMO Lead review, and the title reads "Weekly report · Lendora · loan management platform". The Scope section is still long, because this draft was made before the trim.
- **Headers:** ✅ they show "Lendora · loan management platform · Lendora · PM Camala Chelsea", with "Waiting on …" where relevant.
- **My work:** ✅ the finished Costing no longer shows as FIX.

### 26. Issue: the owner (Camala) gets "Your turn" but no form to acknowledge or report (work 8)
- **Why:** the line now waits on the owner, and the owner is Camala, but she can't act, so the line can't finish.
- **Where:** /work/8 → Owner acknowledges and reports, signed in as Camala (owner and PM).
- **What:**
  - It shows "Your turn", the banner "Why it is stuck. Waiting for the owner's update", and the panel says "Nothing to record on this station from you."
  - The owner's acknowledge and report form should show for the assigned owner. Check the owner write's permission (issue.own) and what the station offers when the owner is also the PM.

### 27. My work: finished Minutes show as "FIX · Current meeting or action changes need new minutes" (work 17)
- **Where:** /my-work → Formal minutes and action handoff · MTG-002 · All 5 stations done · VERIFIED.
- **What:**
  - This is the same pattern as the Costing "FIX" fixed in #331. After the line finishes, a later change (here, the escalation's and issue's changes to actions or records) flags it as needing rework.
  - A finished line should not show a fix verb unless someone really must redo it. If the minutes really need a new version, say so plainly with a "Start new minutes" action.
  - My work rows still use the old line names ("Formal minutes and action handoff", "Issue investigation and owner follow-up"). Only the Start menu was renamed.

## Re-test after #334 (10 Dec, 16:25, as Camala)
- **26, Issue owner form:** ✅ fixed. Work 8 now shows "Your update · change anything" with Acknowledge / Started / Progress update, "What you found" and "What will be done". The "stuck" banner is gone.
- **27, My work:** ✅ fixed. The finished minutes no longer show FIX, and the rows use the plain names ("Log an issue").

### 28. Issue owner's update still requires a "Proof" (work 8)
- **Why:** the owner's update is an internal record, and the rule is that internal records need no proof. With Acknowledge chosen and "What you found" written, Post update stays disabled with "Choose a proof." This is the same problem as finding 11 (the owner picker), now on the owner's update.
- **Where:** /work/8 → Owner acknowledges and reports → 2 · Report → Proof.
- **What:**
  - Make the proof optional for an internal owner's acknowledge or progress update. Post update should need only the update type and what was found.
  - If the server requires an evidence ref for issue updates, the record itself (who, when, what) is the evidence. Don't make the owner pick a technical record.
  - Not posted in the test, to avoid picking a made-up proof.

## Re-test after #336 (10 Dec, 17:05, as Camala)
- **28, proof:** ✅ fixed. "Proof · optional" shows, and Post update is enabled with only the type and what was found. Camala posted "Acknowledge": "Lendora's bank has not yet sent the sandbox details… Ojowa is chasing them, due 18 Dec." It saved: the history shows "Owner acknowledged 10 Dec 17:04".

### 29. Issue: acknowledging marks the whole line Done and shows "Closed" while the issue is still open (work 8)
- **Why:** the owner only acknowledged; nothing was fixed. But all three stations now show Done and the header says DONE. A PM would think the issue is closed and stop chasing it.
- **Where:** /work/8 after the owner's Acknowledge.
- **What:**
  - **Wrong state:**
    - Station 3 is labelled "CLOSED" while its summary says "Status Open · Resolved Not yet · Closed on Not yet".
    - The banner "Why it is stuck. Verify the current investigation and recorded owner response" is in technical words, on a line that says Done.
    - The history entry reads "Owner acknowledged · known" ("known" is a raw value).
    - Straight after Post update the page briefly went back to station 1, "The issue · Your turn", with "Waiting for the owner's update".
  - **Expected, per board L06:**
    - Acknowledge and progress keep the line at station 2 ("Owner acknowledges and reports"), showing the owner's latest update.
    - Only a "Fixed" or "resolved" report moves it to station 3, "Close", where the PM checks it.
    - The line is Done only when the PM records Resolved and closes it.
    - The "Is it resolved?" Resolved / Not resolved control is right for station 3, but should appear only after the owner reports it fixed.

## Bid and Engagement (L01, L04), 10 Dec 17:40, as Camala
- **L01 Log a received bid:** not offered to Camala. By rule (1 Dec, D-217), only the PMO Lead or the CEO logs a received bid. Testing needs Kosisochukwu signed in.
- **L04 Engagement:** needs a signed SOW on the project. Lendora's engagement is already done, and Anchoria and AMG have no signed SOW. So L01 → Costing → signed SOW → L04 → L05 Planning is one chain, tested in one run on a new bid.

### 30. Engagement start form shows technical choices and a dead end (Start → Log an engagement)
- **Why:** the PM is asked to choose "Route A · converted from a won bid / Route B · direct engagement, backed by evidence on the same case / Route C · needs Product intake evidence" and a "Source record". On Anchoria it says "No source records on this project to start from yet", but the Start engagement button stays enabled.
- **Where:** Start → Log an engagement → project Anchoria.
- **What:**
  - Per board L04-1, Tola fills the details from the signed SOW, and the PM only confirms. The start should need only the project.
  - If the project has no signed SOW, say plainly: "Anchoria has no signed SOW yet. An engagement starts after the client signs. Open Costing." Disable Start until then.
  - Hide the route codes. Pick the route from what exists: a won bid gives A; otherwise ask in plain words.

## L01 Log a received bid, end to end (10 Dec, 17:45, as Kosisochukwu, PMO Lead)
✅ **Works.** Start → Log a received bid → uploaded the demo RFP "Ibadan Dairies · supplier ordering app" (IBD-RFP-2026-12) → it appears under Unassigned → "Read the bid" → Confirm → "Confirm and start Costing" → chose Camala with a reason → "Costing has started. Camala Chelsea costs this bid." Both stations are Done.

### 31. Bid: the PMO Lead types what Tola should read, and small layout slips
- **Why:** board L01-1 has Tola read the RFP (client, title, deadline, contacts, requirements) with Why? and quotes. Live asks the PMO Lead to type the project name, reference, client name, deadline and how to submit, then shows those back "From what was logged". It's double work, and the PMO Lead can mistype what the document says.
- **Where:** Start → Log a received bid (the form), and /received-bids/<id> → Read the bid.
- **What:**
  - Make the start form ask only for the document and when it arrived. Tola reads the rest, and the PMO Lead confirms or changes it on "Read the bid", with Why? quoting the RFP.
  - **Small slips:**
    - The right panel shows "Client: Ibadan", cut short; it should read "Ibadan Dairies".
    - "What Costing will read · 3 checks" lists 4 rows, with Deadline twice.
    - The start form ticks "I confirm the client name and submission details match the RFP." That tick becomes unnecessary once Tola reads it.

## Costing on the new bid (work 19, Ibadan Dairies), 10 Dec 17:55, as Camala
✅ **Through to the approvals:**
- **Scope:** "Ask Tola to propose the scope" gave 1 development deliverable, 1 core module and 2 out-of-scope rows (the RFP is only three lines).
- **Estimates:** Tola gave PM/BA 5d, Senior Developer 10d, Developer 10d and QA 5d, so 30 days and ₦2.9m. Running costs were entered as 0 (demo values).
- **Milestones:** Tola planned three: Requirements (week 1), Build (weeks 2–3) and QA (week 4).
- **Costing:** calculated by itself. Total cost ₦3.19m (10% contingency); prices Standard ₦3,828,000, Baseline ₦3,668,500 and Floor ₦3,509,000.
- **Price & billing split:** Tola's new billing stages were "Contract signed · SOW signed / UAT passed / Full rollout · Go-live", each share "PSL to confirm". I entered 30/40/30 as demo values.
- **PM approval:** recorded; it now waits for the PMO Lead.

### 32. Approve asks for a note although the page says only Return and Refuse need one (Costing → Approvals)
- **Why:** this is the same as finding 20 on escalation. The PM clicks Approve and gets "Write a note first.", while the text under the buttons says "Return and Refuse need your reason in the note."
- **Where:** /work/19 → Approvals → Approve.
- **What:** let Approve go without a note, as the page says. If PSL wants a note on every approval, change the text instead. Check every approval station for the same problem.

### 33. Estimates: confirming didn't move on until milestones existed, and Tola left the running costs blank
- **Why:**
  - After "Confirm estimate" the page said "Confirmed by Camala Chelsea · 17:47", but the station stayed "Your turn", with no message saying what was missing.
  - "Ask Tola to plan the milestones" then failed with "refresh this work before asking Tola to draft." (409), which is lowercase and technical.
  - After a page reload Tola planned the milestones, and the next confirm moved on.
  - Tola also proposed no running costs, so the PM had to type 0 six times.
- **Where:** /work/19 → Estimates.
- **What:**
  - Tola proposes the milestones together with the estimate, so the station isn't left half done.
  - If milestones are missing, say so under the button: "Add the milestones, or ask Tola to plan them."
  - Refresh the page by itself instead of telling the PM to.
  - Tola proposes the running costs: 0, with a Why?, where the bid doesn't mention them.

## Ibadan Dairies, bid to delivery hand-off, live (10 Dec 18:30–18:55)

Run as each real person on live: Camala (PM), Kosisochukwu (PMO Lead), Temisan (Finance), Dele (CEO). Demo values (award letter, signed SOW, client contact Funmi Adeyemi, test email) are labelled as demo in `delivery/connect/demo-files/ibadan/`.

Passed end to end: L01 bid (work 19 start) → Costing (work 19, all 4 approvals, Won, SOW, PMO review, sent, signed) → L04 Engagement (work 20, registered, Planning started) → L05 Planning (work 21, Tola's 4 phases, billing stages on UAT and Rollout, PM changed core build to 2 weeks, baseline agreed, hand-off receipt).

- **34 · Planning: phase lengths ignore the team days.**
  - Why: Tola's Why? says "Senior Developer and Developer hold 20 of the 30 team days, so core build gets 1 week of the 4-week build". Every phase got 1 week, so the reason contradicts the number.
  - Where: work 21, Plan station, phase rows and Why?.
  - What: size each phase by its share of team days (core build here ≈ 2–3 weeks of 4), and make Why? state the share it used.
- **35 · Planning: "Nothing to upload" sits above an upload box.**
  - Why: the Plan station says "Nothing to upload", then shows "Agreed project plan · Drop a file here" and "Confirm this is the agreed plan" under Reference.
  - Where: work 21, Plan station, below the summary.
  - What: remove the old upload block from the Plan station (the board has none).
- **36 · Planning: Record baseline agreed failed first time.**
  - Why: the first click returned "Reload and check the current record." with nothing changed by anyone else. After a reload it worked. Same family as findings 15 and 33.
  - Where: work 21, Baseline agreed station.
  - What: find why the version check refuses the first submit after the plan is confirmed; fix the cause, not the symptom.
- **37 · Planning: baseline asks where in the document things were signed.**
  - Why: "SOW signed at" and "PRD signed at" ask for page references and must differ, although Costing already recorded the signed SOW and says the PRD is recorded on confirm. With "Agreed by email" there is no document page.
  - Where: work 21, Baseline agreed station.
  - What: prefill from the signed SOW on Costing; ask only when "Signed copy (PDF)" is chosen, and allow one reference.
- **38 · Planning: baseline "agreed by Camala Chelsea".**
  - Why: the receipt says "Version 1 · agreed by Camala Chelsea". The client (Funmi Adeyemi) agreed; Camala recorded it. A "Why it is stuck" banner also showed on the hand-off while it was running.
  - Where: work 21, Hand off to delivery.
  - What: "Agreed by Funmi Adeyemi (Ibadan Dairies), recorded by Camala Chelsea". No stuck banner while the factory works.
- **39 · Hand-off: delivery has no milestones.**
  - Why: the receipt says "4 milestones; PMO marks each one complete" and "3 billing stages", but the project's Milestones tab says "No milestones on this project yet", and the project header shows "Contract stages: Not available" and "Next milestone: Not available". PMO can't complete a milestone, so Finance can never invoice.
  - Where: /projects/<Ibadan>/milestones and the project header.
  - What: the hand-off must create the 4 delivery milestones from the confirmed plan with their billing stages (the #327 contract), and the project page must read them. Check whether #327's hand-off ran or the page reads the old table.
- **40 · Engagement: the client contact needs an email the form calls optional.**
  - Why: confirming the engagement refused with "Record the project name, client, primary representative and their contact email", but the client page's Add project contact marks Email "(optional)". The contact form also asks the PM to pick a "Record that shows this contact" from technical records.
  - Where: work 20, Project details; /clients/<Ibadan> Add project contact.
  - What: let the PM add the contact inline on Engagement as the board shows (name, title, email), with email required there; no record picker.
- **41 · Engagement: Contract value "Not recorded".**
  - Why: the signed SOW is ₦3,828,000, but Engagement shows Contract value "Not recorded" though its own Why? says it is read from the signed SOW.
  - Where: work 20, Project details.
  - What: read the total from the signed SOW.
- **42 · Delivery work named "Release · planning-packet-295".**
  - Why: the new delivery work on the project journey is called "Delivery gates and release evidence Release · planning-packet-295", a technical name.
  - Where: project page, journey list.
  - What: plain name, e.g. "Delivery · Ibadan Dairies · supplier ordering app".

## Re-test after round 6 (#338, #341 live, API 1.108.0), 10 Dec 20:45

Fixed on live: 39 (Ibadan Dairies' Milestones tab now lists Designs approved, Core build complete, UAT passed with "Billing stage: UAT passed · 40%", Full rollout with "Full rollout · 30%"; header shows Next milestone Designs approved), 41 (Engagement receipt shows ₦3,828,000).

- **43 · Milestone amounts show "Unknown" although the signed SOW has them.**
  - Why: the signed SOW shows UAT passed ₦1,531,200 and Full rollout ₦1,148,400 (Costing, Client signs), but the Milestones tab shows "Unknown · PSL to confirm: the amount comes from the reviewed stage terms".
  - Where: /projects/<Ibadan>/milestones.
  - What: show the amount from the signed SOW's billing split, labelled as from the signed SOW. Invoicing stays on Finance's reviewed stage terms (unchanged).
- **44 · Engagement receipt lost the client contact.**
  - Why: at 18:49 the receipt said "Client contact saved · Funmi Adeyemi, Procurement Lead". After #341 the same receipt says "No primary contact recorded".
  - Where: work 20, Registered receipt.
  - What: read the recorded contact again (likely the new contact read in #340 looks in a different place than the old one wrote).
- **45 · Delivery work still named "Release · planning-packet-295" on the project journey.**
  - Why: finding 42's fix did not reach the project page's journey list for this existing work.
  - Where: /projects/<Ibadan>, "The whole journey".
  - What: plain name "Delivery · Ibadan Dairies · supplier ordering app" there too.
- **46 · Contract stages shows 2, the SOW has 3.**
  - Why: the project header says "Contract stages 2"; the contract-signed 30% stage is left out.
  - Where: project header.
  - What: count all three billing stages; show the signing stage as already due.

## Re-test after round 7 (#342 live), 11 Dec 05:40

Fixed on live (Ibadan Dairies): 43 (UAT passed NGN 1,531,200 and Full rollout NGN 1,148,400, each "From the signed SOW"), 44 (Engagement contact Funmi Adeyemi, Procurement Lead, with email, back on the receipt read), 45 (journey shows "Delivery · Ibadan Dairies · supplier ordering app"), 46 (Contract stages 3).

- **47 · Milestones with no billing stage say "PSL to confirm".**
  - Why: Designs approved and Core build complete bill nothing (the board shows "None"), but the amount cell reads "Unknown · PSL to confirm: the amount comes from the reviewed stage terms".
  - Where: /projects/<Ibadan>/milestones.
  - What: show "No billing stage" for milestones that bill nothing.
- **48 · Live pages take 15–50 seconds and the laptop overloads.**
  - Why: during the 05:00–05:30 re-test the load average reached 113–161 with swap 4 of 5 GB. The money read took 15–50 s, and the project page twice showed "Couldn't load · unexpected_response". One worker step (`work_factory_progress`) ran for 7 minutes.
  - Where: live stack on this laptop.
  - What: find why the worker step runs so long and what fills memory; until then keep at most one builder running during live testing.

## Finishing lines 1–10 live, 11 Dec 05:55

- **49 · Issue: after acknowledging, the owner can't report progress or "fixed".**
  - Why: on Lendora's bank-feed issue (work 8) Camala is the owner and has acknowledged. Station 2 says "Waiting", but the panel says "Nothing to record on this station from you" and offers only "Set an owner" (twice) and "Message the owner". There is no way to post a progress update or report it fixed, so the line can never reach Close.
  - Where: work 8, station 2 "Owner acknowledges and reports".
  - What: once acknowledged, the owner gets the same update form again with Progress and Fixed; "Fixed" moves the issue to Close for the PM to confirm. Show "Set an owner" once.

- **50 · Weekly report: the PMO Lead still can't review (finding 21 not fully fixed).**
  - Why: signed in as Kosisochukwu (PMO Lead), work 11's review station says "The report's text isn't available to you here", with no Approve or Return. The work's own read says "Await current exact PMO Lead review". Read-only check on live: there is an open review task for version 7, the work isn't leased, and Kosisochukwu has `document.review_controlled`, but `documents.controlled.current_version(case, 7)` raises "Meeting/action/report source snapshot changed; draft and review a new revision". Round 2 (#329) stopped the panel flagging later changes, but the review gate still compares the whole project snapshot, so any later Lendora activity (minutes, escalation, issue updates on 10 Dec) blocks a report for 30 Nov–6 Dec.
  - Where: work 11, PMO Lead review; `apps/documents/controlled.py current_version` and its use in `apps/workflows/factory_reporting.py` (lead_turn).
  - What: the review gate should compare only the sources inside the report's week (the same rule #329 applied to the panel), so later activity doesn't block reviewing an earlier week. Keep refusing when a source inside the week changed.

## Production end-to-end run, Ogun Fresh Farms (11 Dec 13:30, production API 1.109.0)

- ✅ Tola read the RFP on production (real model): client, title, reference, deadline 16 Nov 17:00, contact and requirements, each with the quote it came from. RFP logged as OFF-RFP-2026-11, received 2 Nov 09:00.
- **51 · Assigning the PM is refused: "The specialist findings have not reached this department yet."**
  - Why: on production the bid's PMO Lead pressed Start Costing with PMO Member chosen; the server answered 422 with that sentence. The page had shown "Ready to start Costing · check and go" and gave no sign that a review was still running. Locally the same step worked (Ibadan, 10 Dec). Production cases are operational, so the department handoff waits for the coordinator's specialist review of the RFP; the worker shows "Background work steps checked: 1" but nothing reaches the bid.
  - Where: /received-bids/<Ogun>, station 2 "Confirm and start Costing"; `apps/workflows/native_stations.py` (department handoff check).
  - Cause (read-only check on production, 13:55): the RFP's department handoff (work 5, process P45, station 24) is 'waiting' with finding "owner_needed: Waiting for a project manager: Who does what names no project manager for this project". Execution settings make the Project manager the information resolver for 'RFP response and project handoff'. But the PM is only assigned by this very step, which needs the handoff's findings first, so the bid can never get a PM. Locally the handoff is skipped, which is why it worked there.
  - What: before a PM exists, the RFP handoff must not wait for one (resolve with the PMO Lead who assigns, or let assignment go ahead and resolve afterwards). Also show the wait on the page and disable Start Costing while it lasts.
- **52 · After a reload the bid forgets the client and how to submit.**
  - Why: straight after logging, station 1 showed Client "Ogun Fresh Farms Ltd" and "By email · tunde.bakare@ogunfresh.test". After a reload both read "Not stated in the bid", station 2 says "Client not stated" and "Bid document · Not read", though Tola read them from the RFP and the form held them.
  - Where: /received-bids/<Ogun>, stations 1 and 2.
  - Checked: the saved receipt does hold them (prospect_name Ogun Fresh Farms Ltd, submission email to tunde.bakare@ogunfresh.test), so nothing was lost; the page reads them from the wrong place after a reload.
  - What: show the logged client and submission details from the receipt on reload.
- **53 · "Passed left".** The deadline check reads "16 Nov 2026 · 17:00 WAT · Passed left". Say "Deadline passed".
- ✅ 51 fixed on production (#347 deployed 15:35, migration 0131 woke the held review). The review now goes past "waiting for a PM".
- **54 · The RFP review stops: "The work allowance cannot cover its complete source review."**
  - Why: after #347 the Ogun review (work 5) restarted and went to `blocked` at 14:36 UTC. The review's allowance is 16,000 tokens (production line setting "native station execution", version 103: max 16,000 tokens, 650 per call, 35 tasks). Reviewing the RFP with production's specialist-source setting needs at least 22 readings plus 2 coordinator calls, about 15,600 tokens or more, so it refuses before starting. The PM still can't be assigned.
  - Where: Setup → line settings (OPS.factory_native_station_execution); `apps/agents/specialist_packets.py` line 84.
  - What: raise the allowance in Setup (a versioned setting change by an Admin), or narrow which sources the RFP review reads. The bid page should also say the review is stuck and who can fix it, not just wait.
- ✅ 54 fixed on production (#348; raise_execution_allowance applied 19:50, 26 settings at 1,000,000). The fresh bid's review (work 6) runs with a 1,000,000 allowance and had used 20,650 tokens at 19:58, more than the old 16,000 limit.
- **55 · Re-logging the same RFP is refused and the second try says "Not confirmed".**
  - Why: logging the Ogun RFP again was refused with "RFP reference already logged for this tenant", although the first bid is stuck for good. With reference OFF-RFP-2026-11-B the server logged it (POST /api/v1/received-bids 200 at 19:55:46), but the dialog said "Not confirmed. Check before trying again." and showed no link. The bid was in Unassigned.
  - Where: Start work → Log a received RFP.
  - What: show the logged bid when the server says it was logged; when a reference is a duplicate, link to the existing bid.
- **56 · The RFP review's decision has no screen.**
  - Why: the fresh bid's review (work 6) finished at 19:59 with "The source findings need a decision from the information reviewer" (the PMO Lead). Both readings (A01, A04) say "insufficient" with no detail; the evidence they read says the assignment must name an active PM, which only the next step does. The work page says "Open the department handoff to check its evidence and available decisions" but shows no link or button. The bid page shows "Waiting" with no reason. The decision exists only as an API (POST /api/v1/work/<id>/department-handoff/source-review with the packet digest and a reason), and the reading reports (/work/6/source-readings/13, 14) return 404 to the PMO Lead.
  - Where: /work/<id> (process handoff), /received-bids/<case> station 1; apps/core/factory_api/handoffs.py; apps/agents/specialist_packets.py acknowledge.
  - What: a department-handoff screen with the readings and an "Accept the review" decision with a reason, linked from the work page and from the bid's station 1. Also: readings on a bid with no PM shouldn't fail just because the PM is missing.
- ✅ 51/56 resolved by removing the bid review (#349, deployed 21:25; migration 0132 stopped the two stuck reviews). On production the PMO Lead confirmed OFF-RFP-2026-11-B and assigned PMO Member; the page says "Costing has started. PMO Member costs this bid." 53 confirmed fixed ("Deadline passed"), 52 confirmed (client and how to submit shown).
- ✅ Line 1 passes end to end on production (bid OFF-RFP-2026-11-B).
- ✅ Costing on production (work 7, 21:33–21:39): Tola proposed scope (1 design, 4 development, 3 modules, 2 out of scope) and the estimate (5 roles, 100 days, ₦9.55m); Costing calculated total cost ₦10,755,000 (10% contingency) and three prices (Standard ₦12,906,000, Baseline ₦12,368,250, Floor ₦11,830,500); billing 30/40/30 = ₦3,871,800 / ₦5,162,400 / ₦3,871,800 (demo shares); PM approved without a note (32 fixed).
- **57 · Production Costing is slow and some steps look unchanged after clicking.**
  - Why: the Costing station sat on "Calculating" for about 2 minutes (seconds locally). After Approve, the page still said "Waiting for your approval" until a reload, though the approval was saved at 21:39. Right after saving the billing split, the approval summary said "Billing split · Not read yet · Unknown" until it refreshed.
  - Where: /work/<id> Costing and Approvals stations on production.
  - What: refresh the station after each action, and show "Calculating · usually a minute" with progress while the worker runs.
- **58 · Tola still leaves running costs blank and gives no milestone plan.** The six running costs were empty (demo values entered: hosting ₦150,000, SMS/WhatsApp ₦100,000, others 0). The page says "add them, or ask Tola to plan them", but there's no button to ask Tola for milestones; 3 were added by hand (Designs approved wk 1–2, UAT passed wk 3–5, Go-live wk 6).
- ✅ All four price approvals on production (PM 21:39, PMO Lead 21:43, Finance Lead 21:46, CEO 21:49), none needing a note. Bid outcome now with the PM.
- **59 · Small slips on the approvals and bid outcome.** "Waiting for the Finance to approve" (extra "the"); bid outcome's "Approved by" lists PMO Lead, Finance and CEO but not the PM; the CEO's bid outcome view showed "We couldn't load this part of the page. Try again" at the bottom. Each step's page only showed the approval after a reload (57).
- ✅ Bid outcome on production: PM recorded Won (20 Nov 2026, demo award letter); Tola drafted the SOW overview from the RFP (962 characters, reads well) and the 12 sections; PM saved it at ~21:55.
- **60 · The SOW is stuck behind the same hidden review, on another step (P09).**
  - Why: after the PM saved the SOW, the costing work (work 7) went to "blocked · The specialist findings have not reached this department yet." A department handoff for P09 ("Route SOW costing for approval", subject pmo.commercialrevision) started at 21:37 and is waiting for the information reviewer's decision (work 8, 20,650 tokens used). There's no screen for that decision, as in finding 56. The page just shows SOW "Not your turn" and SOW review "Not yet".
  - Where: production only; production's "which department sources Tola may review" setting lists P09 (and P11 template stations exist too). Local has no such setting.
  - What: same choice as the bid review: take these hidden reviews out of the PM lines, or build the review screen.
- 02:00 #350 deployed (backup first; 0133 applied): the P09 review (work 8) is cancelled, but the SOW (work 7) stayed blocked, because a refused command stores its finding as "['…']" and 0133 matched it exactly. Follow-up #351 adds 0134 to wake it, and fixes #350's tests, which had never passed locally (CI didn't catch it).
- ✅ 60 resolved (#350 + #351, deployed 03:00 with backups first): no hidden review on any of the 34 PMO steps; 0134 stopped the shared-step reviews and woke the Ogun SOW (work 7), which went on by itself to "Waiting for review of the exact client document version" (the PMO Lead's SOW review) at 03:01.
- **61 · The PMO Lead's SOW review never shows the SOW on production.**
  - Why: the review station sat on "Reading the SOW…" with price, billing and length "Unknown" / "Not entered", so the PMO Lead would approve blind. The SOW data was there (GET /work/7/sow → 200, ₦12,906,000, 30/40/30, prepared by), but the page's reads hook threw away every answer when the panel polled again, and production answers more slowly than the poll. Same cause as "Billing split · Not read yet" on approvals.
  - Where: /work/<id> SOW review (and approvals summary), production only.
  - What: keep reads that answer after a poll (#352, with a test that fails on the old code). I did not approve the SOW without seeing it.
- ✅ SOW review on production: the PMO Lead saw the full SOW (12 sections, ₦12,906,000, 30/40/30, ≈6 weeks; design engineer's screenshot) and approved it for the client at ~03:20. Client signs is with the PM. 61 is intermittent: the SOW showed once the connection was steady; #352 still closes the gap.
- ✅ Production Ogun: PM recorded the send (Tunde Bakare, email, 22 Nov) and Signed (24 Nov, signed SOW uploaded); Costing work 7 verified. Engagement (work 9) started from a plain form ("Won on 20 Nov 2026 · signed SOW", fix 30 live) and registered; Planning created.
- **62 · Engagement contract value "Not recorded" on production.**
  - Why: the signed SOW is ₦12,906,000 and Why? says the value is read from the signed SOW, but it shows Not recorded (fix 41 worked on the local Ibadan run). Client also showed Not recorded until the contact was added.
  - Where: /work/9 Engagement, Project details.
  - What: read the signed SOW total on production's path (the bid was logged with no named client record).
- **63 · Engagement Confirm refused twice with "This changed while you were working".**
  - Why: the first press saved the contact and then refused; the second also refused; after a reload the contact, start date and description fields were empty again (the contact was saved). Third press after refilling worked. Same family as 15/33/36.
  - Where: /work/9 Confirm project details.
  - What: save the contact and confirm as one action against the latest revision; show saved contact values after reload.
- ✅ Production Ogun Planning (work 10): Tola's 4 phases sized 2/2/1/1 weeks = 6, matching Costing (fix 34 live); billing on UAT passed 40% and Full rollout 30%, Contract signed 30% "already due"; ₦12,906,000 matches the SOW. Plan confirmed; baseline agreed by email (Tunde Bakare, 24 Nov); receipt reads "Agreed by Tunde Bakare (Ogun Fresh Farms Ltd), recorded by PMO Member" (fix 38 live). Hand-off done: Milestones tab lists 4, UAT passed NGN 5,162,400 and Full rollout NGN 3,871,800 "From the signed SOW", the other two "No billing stage" (fixes 39, 43, 47 live). "Record baseline agreed" again needed a reload to show it saved (57).
- ✅ Production Ogun Minutes (work 12, from the kickoff transcript): Tola found 2 decisions and 3 actions with the right owners and dates (design pack PMO Member 4 Dec; design review Tunde 8 Dec; 5 UAT retailers Tunde 11 Dec). Confirmed.
- **64 · Minutes stop at Draft minutes on a hidden source review.**
  - Why: "The source findings need a decision from the information reviewer" — the in-work specialist review (separate from the department reviews removed in #350/#351), with no screen.
  - Where: /work/12 Draft minutes, production only.
  - What: #354 skips it on PMO processes (keeps P41 weekly report and P34 invoice preparation, which moves money) and wakes the minutes.
- **65 · Attendance marked at "The meeting" is lost.** Both attendees were marked (counter showed 2) while Tola read; the next station said "0 people marked present".
- Delivery app deploy: #352 (SOW review reads) merged and the app deployed ~03:55 after backup "pre-352 app 12 Dec".
- **66 · Nobody can complete a milestone on production.**
  - Why: Milestones shows no "Mark complete" for the PM or the PMO Lead, and /milestones/completions returns "unavailable" to both. Read-only check: the PMO Lead holds a milestone.complete grant on Ogun, but a staff membership switches project grants off (only admin/CTO/CEO keep them); the PM's managed-project actions (pm_projects.PM_PROJECT_ACTIONS) do not include milestone.complete, and the PM has no such grant. So no Finance hand-off can ever start.
  - Where: /projects/<id>/milestones, production (and any staffed setup).
  - What: needs the design engineer's call on who completes a milestone — the project's PM (the page says "Completing a milestone is the PM's fact") or the PMO Lead for the PM's team — then add that action to that role's scope. Held: authority change.
- ✅ 13 Dec 13:43 production: PMO Member (the project's PM) marked "Designs approved" complete on Ogun Fresh Farms with the demo design sign-off (proof version 1). Mark complete now shows for the PM on all four milestones (#355). Finance received nothing, which is correct: this milestone has no billing stage.
- **67 · Minutes stop when the notes are over 24 hours old.** Why: the Ogun kickoff transcript was uploaded 12 Dec 02:45; the minutes were held ~34 hours by the hidden review (64), so now "Current configured notes required" blocks the draft, and the page still says "Tola is drafting the minutes. Nothing is needed from you now." Where: work 12 Draft minutes; apps/workflows/factory_minutes.py eligible(), line settings max_age_seconds default 86400. What: say plainly the notes are too old and let the PM upload them again from the step, and decide whether 24 hours is the right limit for minutes (PSL often writes minutes days after a meeting).
- ✅ 13 Dec 13:59 production: PMO Member marked "UAT passed" complete with the demo UAT sign-off (12 Dec, proof version 2).
- **68 · Finance never receives a completed milestone.** Why: each completion starts a Finance hand-off (process F34, "PMO finance-layer integration and milestone notifications": work 13 for Designs approved, work 14 for UAT passed). Both stop with "A specialist report or coordinator check could not be verified". Tola's readings ran (activities 75, 77 succeeded) but are not accepted, and no one has a screen to review them. So no invoice exists for UAT passed (NGN 5,162,400). Designs approved, which bills nothing, also opened a Finance hand-off. Where: Finance hand-off review (kept on Finance when PM reviews were removed, #350/#351); apps/agents/specialist_packets. What: design engineer decision, since it is Finance: remove the hidden review from this hand-off like the PM lines, or build a review screen for Finance; only hand a milestone to Finance when it has a billing stage.
- ✅ 13 Dec 14:40 production: #359 deployed; the stuck Finance hand-offs (works 13, 14) stopped. Finance's inbox has "Designs approved" and "UAT passed".
- **69 · Finance can't start the invoice for a completed milestone: no billing coverage.** Why: as Finance Lead, Start work → Prepare an invoice → Ogun Fresh Farms → From a completed milestone offers the "UAT passed" hand-off, but "Billing coverage" says "Nothing to start from yet on this project". Coverage is Finance's contract terms (F45, finance_contract_coverage: client register + service contract sources, drafted, validated, activated). None exists for Ogun, and no Start work line or project page offers to set it up from the signed SOW. Also: two projects named "Ogun Fresh Farms · order and delivery app" appear in the picker (the first bid's and the -B one) with no way to tell them apart. Where: start-work pmoFinance line; apps/finance/contract_coverage.py. What: design engineer decision: create billing coverage from the signed SOW's billing stages when the SOW is signed (Finance reviews), or give Finance a visible "Set up billing coverage" line; show the bid reference in project pickers.
- **70 (14 Dec, production):** the Finance Lead started Prepare an invoice (Signing, OFF-RFP-2026-11-B-SOW v1) on Ogun Fresh Farms: work 15, OFF-RFP-2026-11-B-INV-S1. It stopped at once at "Check the milestone evidence": "Finance Lead does not hold the permission 'agent work on billing' on this project". Why: main's Finance Lead role carries no per-project invoice or cash permissions (#360 was meant to add them). Where: apps/identity grants by role. What: give the project's Finance Lead the invoice line's permissions by role on her projects, as #355 did for the PM. Builder started (fix/finance-lead-invoice-permissions). Also seen: the old invoice page shows "We couldn't load this part of the page" under the hold card.

## 14 Dec, production: Ogun invoice from approval to Paid

Production was running the backend developer's branch (deployed 22:36 +01:00, after my #371 deploy), with our invoice page merged in. On it, as the Finance Lead: approved OFF-RFP-2026-11-B-INV-S1 (₦3,871,800, Contract signed) → Release invoice → issued **PSL-INV-2026-0001** → recorded as sent by email by hand to Tunde Bakare (demo) on 14 Dec → part payment ₦2,000,000 (DEMO-OFF-TRF-0001) read "Part paid, ₦1,871,800 owed" → balance ₦1,871,800 (DEMO-OFF-TRF-0002) read **Paid in full · 14 Dec**. Money: invoiced ₦3,871,800, paid ₦3,871,800, left to invoice ₦9,034,200. Screenshot: `production-e2e/ogun-PSL-INV-2026-0001-paid.jpg`.

- **71. Step text grammar.** Why: after approval the page read "PSL Factory is confirm issue of the approved invoice." Where: Prepare, approved state (backend developer's branch). What: "PSL Factory is issuing the approved invoice."
- **72. Issue is a second click, worded three ways.** Why: on the backend developer's branch approval does not issue by itself; Prepare says "Choose Issue invoice", the button says "Release invoice", and its confirm says "This sends the invoice onward and can't be undone", while nothing goes to the client. Where: Prepare after approval; header button and confirm. What: agree with him whether approval issues by itself (main's #371 does) or keeps a separate step; if separate, one name ("Issue invoice") and a confirm that says it gives the number and sends nothing to the client.
- **73. "Verified" after a part payment.** Why: recording ₦2,000,000 of ₦3,871,800 showed the toast "Done. This item is now: Verified." while ₦1,871,800 was owed. Where: Paid, Record payment. What: say "Payment recorded. ₦1,871,800 still owed." and keep "Verified" for the work item's own record, not the toast.
- **74. Send's station text drops once paid.** Why: the station bar showed "Sent 14 Dec" before payments, then "Done". Where: station bar. What: keep "Sent 14 Dec" on Send after it is done.
- **75. Stale approval request had no way forward on main.** Why: a request opened by other code held Prepare with advice pointing at a menu item the page doesn't show. Where: Prepare, held. What: fixed in #373 (Put it together again), merged to main; not deployed (production is on the backend developer's branch).
