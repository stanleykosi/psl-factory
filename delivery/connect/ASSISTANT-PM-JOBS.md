# Tola's PM jobs: do every PM-line job from the chat

Design specification, 14 Dec 2026. No code. Covers PM lines 1 to 10 (bid, Costing, engagement, planning, issue, change, minutes, escalation, weekly report) plus completing a milestone.

Sources: `design/canvas/pm-lines/STATIONS-SPEC.md`, `apps/workflows/line_stations.py` (main), the L01 to L10 and Costing boards, `guide/11-FULL-PRODUCT.md` (role-based work), `NIGHT-LOG-10DEC.md` and `LIVE-TEST-FINDINGS-10DEC.md` (decisions), and the backend developer's draft PR #369 (`origin/codex/operations-chat`, read only). Anything marked **Proposal** is an engineering suggestion, not a source fact. Anything PSL has not decided says "PSL to confirm".

Sample people: Camala Chelsea (PM), Kosisochukwu Eze (PMO Lead), Tunde Bakare (CTO), Ojowa Odunayo (CEO). Client: Harbourline Fresh Foods Ltd, contact Adaora Nwosu.

---

## How Tola works

- **A second front door to the same stations.** Each chat job runs the exact same service step the station's button runs, as that person, with the same server-side permission check. No separate rules, no extra powers.
- **Five steps on every job.**
  1. **Understand.** Which job, which project. Use the page the person is on and the conversation. Ask only when unclear.
  2. **Gather.** Ask for what is missing. Accept uploads in the chat. Read documents and fill what Tola can. Ask only for what is left, one question at a time.
  3. **Show.** A confirm card listing exactly what will be recorded, each value's source, and a Why? on each.
  4. **Do.** Only on the person's own "Yes". The person's confirmation is the authority, never the model.
  5. **Report.** What changed, a link to the station, what is next and who is next.
- **The model understands, reads and drafts. Deterministic services record.** Tola never picks an approver, an amount or a verdict by itself. It never sends anything to a client without the person's confirmation.
- **Approvals stay the approver's own decision.** Tola prepares the packet and asks "Approve this?". The approver's yes in chat is recorded as theirs. Nobody can say yes for someone else.

### Reading each job below

Every job has the same ten lines: **Ask** (3 ways a PM might say it), **Who / refusal**, **Needs**, **Tola fills**, **Tola asks**, **Upload**, **Card** (with the line under the button), **Decision**, **Result**, **#369** (does the backend developer's chat engine already do it: Yes / Partly / No, with the file and phrase or function). Files are under `apps/agents/` on `origin/codex/operations-chat`.

Refusal pattern used throughout (see "Refusals" for the rules): **"You can't <do X> on <project>. <Name>, <role>, <does X>. Shall I let them know it's ready?"**

---

## 1. Bid and project intake

### 1.1 Log a received bid (L01 station 1, Read the bid)
- **Ask:** "Log a bid." / "We just got an RFP from Harbourline, here it is." / "Read this bid document."
- **Who / refusal:** A PMO member or lead with access to bids. Refusal: "You can't log bids in this workspace. Kosisochukwu Eze, PMO Lead, can. Shall I let them know?"
- **Needs:** The original bid file; bid reference; project name; when it was received; deadline (or "not stated" / "unknown").
- **Tola fills:** From the uploaded bid: client, bid title, reference, deadline, contacts, requirements, submission method and address, each with the quoted words (Why?). Received time defaults to now when the person says "just now".
- **Tola asks:** "Please attach the bid as Word or PDF." Then only what the document did not give, e.g. "The RFP gives no due date. When is it due? You can say 'not stated'." / "It gives 18 Dec but no time. What time is it due in Lagos?" / "What should I call the project?"
- **Upload:** The bid (Word or PDF). Kept as the original bid receipt on the new project; later replacements keep the earlier file.
- **Card:** Client, Bid title, Reference, Deadline, Contacts found (e.g. 1 of 2), Requirements kept (5 of 5), Values the bid does not say (Budget: [CLIENT TO CONFIRM]). Each with a Why? quote. Under the button: "Records Camala Chelsea and the time when you confirm. Nothing to upload."
- **Decision:** The PM confirms. No approval.
- **Result:** A new project with the bid receipt. Link "Open bid". Next: a PM is assigned for Costing (1.2); Tola offers "Assign a bid manager".
- **#369:** **Yes.** `chat_line_bid_reader.py` (`command`, `read`, `capture`: "Read this bid document", asks reference, project name, received, deadline with "not stated"/"unknown"), `chat_line_inputs.capture_bid`, `chat_line_bid_intake.py`. Contacts and requirements go into the intake note only.

### 1.2 Assign the bid's manager (before Costing)
- **Ask:** "Who should cost the Harbourline bid?" / "Assign Camala to the Harbourline bid." / "Assign a bid manager."
- **Who / refusal:** The PMO Lead (assignment scope). Refusal: "You can't assign a manager to this bid. Kosisochukwu Eze, PMO Lead, does. Shall I let them know it's ready?"
- **Needs:** A logged bid with no manager yet; an eligible PM.
- **Tola fills:** The eligible PMs with their open-project count, the role to assign.
- **Tola asks:** "Who should take responsibility for this bid and its costing?" (shown as a short list). "Why are you making this assignment?" (one line).
- **Upload:** None.
- **Card:** Bid, Deadline, Role, Project manager, Reason. Under the button: "Assigns the bid, gives the PM project access and requests Costing in their name."
- **Decision:** The PMO Lead decides. Tola never picks the PM.
- **Result:** The PM is told. Costing work appears in their My work. Link to the work.
- **#369:** **Yes.** `chat_line_projects.assign_bid` ("Assign a bid manager"); it then finds the new Costing work.

### 1.3 Confirm the bid and start Costing (L01 station 2)
- **Ask:** "Start Costing for Harbourline." / "The bid looks right, go ahead." / "Start costing."
- **Who / refusal:** The bid's PM. Refusal: "You can't start Costing on Harbourline. Camala Chelsea, the project's PM, does. Shall I let her know?"
- **Needs:** The logged bid and an assigned PM.
- **Tola fills:** The five checks (client and reference, deadline with days left, requirements kept, main contact, what the bid does not say) and the Costing owner (the assigned PM).
- **Tola asks:** Only if a check fails: "The second contact isn't in the bid. Start Costing anyway? I'll mark it [CLIENT TO CONFIRM]." Optional: "Shall I remind you the day before the bid closes?"
- **Upload:** None.
- **Card:** What Costing will read (5 checks), Costing owner, Deadline reminder On/Off, Open questions. Under the button: "Records Camala Chelsea and the time. Creates the Costing work for Harbourline Fleet Tracker. Nothing to upload."
- **Decision:** The PM confirms.
- **Result:** Costing work created, Scope is the first station. Link "Open Costing". Next: Camala confirms the scope (2.1).
- **#369:** **Partly.** `chat_line_inputs.MENU['commercial/v1']` ("Start costing") starts Costing from the current intake; assigning the manager (1.2) already requests it. No deadline-reminder choice and no change-owner choice.

---

## 2. Costing and its approvals

### 2.1 Confirm the scope (Scope)
- **Ask:** "Draft the scope for Harbourline." / "Change customer tracking to SMS/WhatsApp link, then save the scope." / "Confirm the scope."
- **Who / refusal:** The project's PM. Refusal: "You can't change the scope on Harbourline. Camala Chelsea, the project's PM, does. Shall I let her know it's ready?"
- **Needs:** The bid and its requirements.
- **Tola fills:** Design deliverables, development deliverables, core modules and out-of-scope lines from the bid, each with its quote (Why?).
- **Tola asks:** Nothing unless a line is empty: "The bid lists no design deliverables. Say 'skip' or give one per line."
- **Upload:** None (the bid is already attached).
- **Card:** The four lists with counts, Changed · was markers. Under the button: "Records Camala Chelsea and the time when you confirm. Nothing to upload."
- **Decision:** The PM confirms.
- **Result:** Scope recorded as a new version. Link "Go to the scope". Next: Estimates (2.2). A changed scope needs fresh estimates.
- **#369:** **Yes.** `chat_line_costing.py` (`draft_scope`, `scope`; `author`, `narrative`: "Draft scope", "Record scope").

### 2.2 Confirm the estimates and milestones (Estimates)
- **Ask:** "Propose the estimate." / "Make it one developer for 60 days." / "Confirm the estimates."
- **Who / refusal:** The project's PM. Refusal as 2.1 ("change the estimates").
- **Needs:** A confirmed scope.
- **Tola fills:** Roles, people and days each from the rate card and scope, running costs, and milestones with start and end weeks; the Why? says why (e.g. "2 x 40").
- **Tola asks:** Only for gaps: "Which running costs should be zero, and which are real? I won't enter zero unless you say so." / "Add milestones, or shall I plan them?"
- **Upload:** None.
- **Card:** Team (role, people x days = days, cost), Running costs, Milestones, totals (team days, about 12 weeks). Under the button: "Records Camala Chelsea and the time when you confirm. Nothing to upload."
- **Decision:** The PM confirms.
- **Result:** Estimate saved; Costing calculates the cost from the rate card. Link "Go to the estimates". Next: the price and billing split (2.3).
- **#369:** **Yes.** `chat_line_costing.py` (`draft_estimates`, `draft_milestones`, `estimates`, `estimate_rows`; "change estimates to ...").

### 2.3 Choose the price and billing split, send for approval (Price and billing split)
- **Ask:** "Set the price at Standard." / "Bill 30, 40, 30." / "Send the price for approval."
- **Who / refusal:** The project's PM. Refusal as 2.1 ("set the price").
- **Needs:** Costing done. A split that adds to 100%.
- **Tola fills:** The three price levels (Standard, Baseline, Floor) with margin and amount, the suggested billing stages and their triggers (contract signed, pilot live, full rollout).
- **Tola asks:** "Which price level: Standard, Baseline or Floor?" / "What share does each stage get? They must add to 100%." Percentages come from PSL's template; where there is none Tola says "PSL to confirm" and asks the PM.
- **Upload:** None.
- **Card:** Price level and amount, Billing stages (name, %, amount), Total 100% check, internal cost and margin (never shown to a client). Under the button: "Records Camala Chelsea and the time. Goes to the approvers in turn."
- **Decision:** The PM proposes. Approval is 2.4. Which price levels a PM may offer alone: PSL to confirm.
- **Result:** Proposal sent for approval. Link "Go to the billing split". Next: PMO Lead, Finance, CEO in turn.
- **#369:** **Partly.** `chat_line_costing.billing_split` (price level and stages, "Record billing split"); price breakdown in `chat_line_prices.py` ("Show price breakdown"). Percentages are asked, not suggested.

### 2.4 Approve or return the price and billing split (Approvals)
- **Ask:** "What's waiting for my approval?" / "Approve the Harbourline proposal." / "Return the proposal, the margin is too low."
- **Who / refusal:** Each approver in turn (the board: PM, PMO Lead, Finance, then CEO). Refusal: "You can't approve the price on Harbourline. Kosisochukwu Eze, PMO Lead, approves it. Shall I let them know it's ready?" Out of turn: "It's with Finance now. The CEO, Ojowa Odunayo, is next."
- **Needs:** A proposal at the approver's turn.
- **Tola fills:** What is being approved (price, split, cost, margin, team days, length) and what changed from Tola's version, with a Why? on each.
- **Tola asks:** "What did you check, and why are you deciding this?" (a note is required).
- **Upload:** None.
- **Card:** Price, Billing split, Total cost, Margin, Team days, Length, the approval trail (who approved, when), and "Your approval is needed". Under the button: "Records <approver> and the time. Return goes back to the PM with your reason."
- **Decision:** **Human, the approver.** Approve, Return or Reject. Tola never decides and shows no "recommended" verdict.
- **Result:** Next approver is told, or the bid is ready to go to the client. Link "Go to the approval".
- **#369:** **Yes.** `chat_line_costing.approvals` ("Approve the proposal", "Return", "Reject"; asks the decision note; `commercial_decisions.decide`). Finance has its own view (`finance_proposal`).

### 2.5 Record the bid outcome (Bid outcome)
- **Ask:** "We won Harbourline." / "Record the bid outcome." / "Harbourline chose someone else."
- **Who / refusal:** The project's PM. Refusal as 2.1 ("record the bid outcome").
- **Needs:** An approved price that was sent. For Won: the decision date and the client's award letter. For Lost: the client's reason.
- **Tola fills:** The approved price, split and length that were sent; the approvers.
- **Tola asks:** "Did the client choose PSL (won) or someone else (lost)?" Won: "When did the client decide?" then "Please attach the award letter." Lost: "What reason did the client give?"
- **Upload:** Award letter or decision as a PDF, attached to the bid outcome.
- **Card:** Won/Lost, Date decided, Award letter, Note; "If won, the SOW opens. If lost, the project closes with the reason." Under the button: "Records Camala Chelsea and the time. The choice and the award letter stay in the history."
- **Decision:** The PM records what the client decided. No approval.
- **Result:** Won opens the SOW station; Lost closes the project (nothing is deleted). Link "Go to the outcome".
- **#369:** **Yes.** `chat_line_costing.bid` (`bid_outcome`, "Record bid outcome", "Confirm bid won/lost"; PDF proof).

### 2.6 Prepare the SOW overview (SOW)
- **Ask:** "Draft the SOW." / "Change the overview to mention the offline driver app." / "The SOW is fine, save it."
- **Who / refusal:** The project's PM. Refusal as 2.1 ("prepare the SOW").
- **Needs:** Bid recorded as won.
- **Tola fills:** The 12 SOW sections in PSL's layout from scope, estimates, price, split and plan, each with a Why?.
- **Tola asks:** "What should the cover brief say?" only when blank. "Anything in the client's note to change?" when the client asked for changes.
- **Upload:** None.
- **Card:** Brief, Overview, Objectives, other sections (open section count), Download PDF link. Under the button: "Records Camala Chelsea and the time. The PMO Lead reviews it next."
- **Decision:** The PM confirms.
- **Result:** SOW draft saved and sent to PMO review. Link "Go to the SOW".
- **#369:** **Yes.** `chat_line_costing.py` (`draft_overview`, `overview`: "Draft SOW overview", "Record SOW overview").

### 2.7 Review the SOW (SOW review)
- **Ask:** "Review the SOW for Harbourline." / "Approve the SOW." / "Return the SOW, the out-of-scope section is vague."
- **Who / refusal:** The PMO Lead. Refusal: "You can't review the SOW on Harbourline. Kosisochukwu Eze, PMO Lead, does. Shall I let them know it's ready?"
- **Needs:** A drafted SOW at review.
- **Tola fills:** The SOW sections and what changed from Tola's draft; Download PDF.
- **Tola asks:** "What did you check, and why are you deciding this?"
- **Upload:** None.
- **Card:** The 12 sections (open any), changes from Tola, "Your review is needed". Under the button: "Records Kosisochukwu Eze and the time. Return goes back to Camala with your reason."
- **Decision:** **Human, the PMO Lead.** Approve, Return or Reject.
- **Result:** Approved: the PM can send it to the client (2.8). Returned: back to the PM. Link "Go to the SOW review".
- **#369:** **Yes.** `chat_line_costing.approvals` (`review_document`, "Approve SOW" path).

### 2.8 Record that the SOW was sent to the client
- **Ask:** "I sent the SOW to Adaora." / "Record SOW sent." / "Was the SOW sent?"
- **Who / refusal:** The project's PM. Refusal as 2.1 ("record the SOW send").
- **Needs:** An approved SOW version. Not on the stations (it sits inside Client signs) but needed before 2.9.
- **Tola fills:** The exact SOW version.
- **Tola asks:** "Who received it?" / "How did you send it (email, WhatsApp, in person)?" / "Which address?" / "On what date?" / "Attach your copy of the send confirmation, or say skip."
- **Upload:** Optional send proof (PDF, Word, Excel, CSV or text).
- **Card:** SOW version, Recipient, Sent by, Address, Date, Proof. Under the button: "You're confirming you already sent this exact version. Tola sends nothing."
- **Decision:** The PM states a fact. No approval.
- **Result:** Send recorded; Client signs opens. Link "Go to the client's response".
- **#369:** **Yes.** `chat_line_sow.py` (`sow_sent`, "Record SOW sent", "Confirm SOW sent"; "does not send another copy").

### 2.9 Record the client's answer to the SOW (Client signs)
- **Ask:** "Adaora signed the SOW." / "Harbourline want changes to the SOW." / "Record the SOW response."
- **Who / refusal:** The project's PM. Refusal as 2.1 ("record the client's answer").
- **Needs:** A recorded send. For Signed: the signed copy. For Asked for changes: what they asked. For Declined: the reason.
- **Tola fills:** The SOW version that was sent; price, billing and timeline that the client received.
- **Tola asks:** "Who gave you this answer?" / "What's their title?" / "Signed, asked for changes, or declined?" / "How did it reach you?" / "When?" / "What did they say?" / "Please attach the signed copy or their reply."
- **Upload:** The client's signed SOW or their reply. Attached as proof; stays private to the project.
- **Card:** Signer's name and title, Answer, Received by, Time, Note, Proof; "Signed starts the project. Changes goes back to Tola. Declined closes the project." Under the button: "Records Camala Chelsea and the time. The signed SOW stays in the project's documents."
- **Decision:** The PM records what the client did. No approval.
- **Result:** Signed: project moves to Engagement and Planning and Finance gets the billing split. Link "Go to the client's response".
- **#369:** **Yes.** `chat_line_sow.py` (`sow_reply`, "Record SOW response", "Confirm witnessed response").

---

## 3. Engagement

### 3.1 Confirm the project details (Engagement station 1)
- **Ask:** "Confirm the Harbourline project details." / "Planned start is 11 January." / "Save project details."
- **Who / refusal:** The project's PM. Refusal as 2.1 ("confirm the project details").
- **Needs:** A signed SOW (or a direct engagement or product paper).
- **Tola fills:** From the signed SOW: name, client, contract value, planned start, pilot go-live, full rollout, primary contact. Project ID: "PSL to confirm format".
- **Tola asks:** "Which contact is the main one: Adaora Nwosu or Chinedu Eze, or someone new?" / "What project reference is on the source?" / "What start date is on the plan?"
- **Upload:** None (the signed SOW is the proof).
- **Card:** The 8 fields with Changed · was markers and Why? quotes. Under the button: "Records Camala Chelsea and the time when you confirm. Nothing to upload: the signed SOW is the proof."
- **Decision:** The PM confirms.
- **Result:** Details saved. Link to the engagement. Next: PMO Lead checks who runs the project (3.2).
- **#369:** **Yes.** `chat_line_transitions.engagement` (`details`: "Save project details", "Confirm project details").

### 3.2 Assign or keep the PM (Engagement station 2)
- **Ask:** "Keep Camala as PM." / "Make Kosisochukwu the PM for Harbourline." / "Assign the project manager."
- **Who / refusal:** The PMO Lead (engagement assigner). Refusal: "You can't change who runs Harbourline. Kosisochukwu Eze, PMO Lead, does. Shall I let them know?"
- **Needs:** Confirmed project details. If Costing already named the PM, this station shows "already named".
- **Tola fills:** The PM named in Costing, with their role and days.
- **Tola asks:** "Costing already names Camala. Keep her? If not, who, and why?"
- **Upload:** None.
- **Card:** Assignment role, Project manager, Reason (only if changed). Under the button: "Records Kosisochukwu Eze and the time. Nothing to upload."
- **Decision:** **Human, the PMO Lead.**
- **Result:** Both people are told. Next: register the project (3.3).
- **#369:** **Yes.** `chat_line_transitions.engagement` (`assign`: "Assign project manager"). The "already named, skipped" shortcut is not shown.

### 3.3 Register the project (Engagement station 3, Registered)
- **Ask:** "Register the project." / "Register Harbourline." / "Start Planning."
- **Who / refusal:** The engagement registrar (PMO Lead; PSL to confirm who else). Refusal: "You can't register Harbourline. Kosisochukwu Eze, PMO Lead, does. Shall I let them know?"
- **Needs:** Confirmed details and a named PM.
- **Tola fills:** Project reference, planned start, brief.
- **Tola asks:** "Registering as role: which role are you registering as?" only when you hold more than one.
- **Upload:** None.
- **Card:** Project reference, Planned start, Brief. Under the button: "Registers the project and starts Planning for Camala."
- **Decision:** Human, the registrar.
- **Result:** Registered; Planning starts for the PM (hand-off receipt). Link "Go to the engagement".
- **#369:** **Yes.** `chat_line_transitions.engagement` (`register`: "Register project", "Confirm registration").

---

## 4. Planning

### 4.1 Confirm the plan (Plan)
- **Ask:** "Show me the Harbourline plan." / "Make the core build 6 weeks." / "Confirm the plan."
- **Who / refusal:** The project's PM. Refusal: "You can't change the plan on Harbourline. Camala Chelsea, the project's PM, does. Shall I let her know it's ready?"
- **Needs:** Registered project with a Planning packet.
- **Tola fills:** Phases, weeks, start and end dates, milestones and billing stages from Costing's estimate and the SOW split; checks the stages still add to the SOW total.
- **Tola asks:** "Which phase, and how many weeks?" For a billing stage that no longer fits: "The pilot stage now falls after the pilot milestone. Move it to another phase?"
- **Upload:** None.
- **Card:** Phases (weeks, starts, milestone, due, billing stage), Build length, Pilot go-live, Full rollout, Billing stages vs SOW (3 of 3), Changed · was markers. Under the button: "Records Camala Chelsea and the time when you confirm. Nothing to upload."
- **Decision:** The PM confirms. Later edits after a signed baseline: PSL to confirm whether anyone must approve.
- **Result:** Delivery milestones are created from the plan. Link "Go to the plan". Next: baseline (4.2).
- **#369:** **Yes.** `chat_line_plan.py` (`revise`, `update`), `chat_line_transitions.planning_step` ("Edit project plan", "Move a billing stage", "Confirm project plan").

### 4.2 Record that the client agreed the baseline (Baseline agreed)
- **Ask:** "Adaora agreed the plan by email." / "Record the baseline." / "The client wants changes to the plan."
- **Who / refusal:** The project's PM. Refusal as 4.1 ("record the baseline").
- **Needs:** A confirmed plan. The client's email or signed copy as outside proof.
- **Tola fills:** The plan version and milestone dates; who signed the SOW.
- **Tola asks:** "Did the client agree by email, sign a copy, or ask for changes?" / "Who agreed, and their title?" / "On what date?" / "Please attach the email or signed copy."
- **Upload:** The client's email or signed baseline (PDF and other types in the chat limit). Attached to the baseline.
- **Card:** Plan version, Pilot go-live, Full rollout, Agreed by, Proof. Under the button: "Records Camala Chelsea, the time, who agreed, and the uploaded email."
- **Decision:** The PM records what the client did.
- **Result:** Baseline recorded. "Asked for changes" sends the plan back to the PM with the client's notes. Next: hand off (4.3).
- **#369:** **Partly.** `chat_line_transitions.planning_step` (`agree_baseline`, "Agree project baseline") records method, signature location in the SOW and requirements, and signer. It does not offer "agreed by email" or "asked for changes".

### 4.3 Hand the plan to delivery (Hand off)
- **Ask:** "Hand planning to delivery." / "Is Planning ready to hand off?" / "Prepare planning readiness."
- **Who / refusal:** The project's PM. Refusal as 4.1 ("hand the plan to delivery").
- **Needs:** Plan confirmed and baseline recorded.
- **Tola fills:** Readiness checks and the delivery record to link.
- **Tola asks:** "Which delivery record should I link?" only if more than one.
- **Upload:** None.
- **Card:** Readiness result, Delivery record. Under the button: "Links this exact readiness check to the delivery record. Release work is created."
- **Decision:** The PM confirms.
- **Result:** Release work created (receipt). Link "Go to delivery". Next: the PM completes milestones as they finish (10.1).
- **#369:** **Yes.** `chat_line_transitions.planning_step` (`prepare_readiness`, `handoff`: "Hand planning to delivery").

---

## 5. Issues

### 5.1 Log an issue (The issue)
- **Ask:** "Log an issue: we still have no Business Central test access." / "Here's an email from the client, log it." / "Raise a problem on Harbourline."
- **Who / refusal:** A project PM or team member on the project. Refusal: "You can't log issues on Harbourline. Camala Chelsea, the project's PM, can. Shall I let her know?"
- **Needs:** A project, a title, an eligible owner and supporting evidence.
- **Tola fills:** From the sentence or the email: title, severity, area, suggested owner, fix date, what it affects (the milestone it touches), each with a Why?.
- **Tola asks:** "What is going wrong?" / "Who owns it: Tunde Bakare, the Senior Developer or the Infrastructure Engineer?" / "What should the owner do next?" Only for what Tola could not read.
- **Upload:** The client's email or any evidence (PDF, Word, Excel, CSV, text). Kept as the source.
- **Card:** Title, Severity (Low/Medium/High), Area, Owner, Fix needed by, What it affects. Under the button: "Records Camala Chelsea and the time. Asks Tunde Bakare to acknowledge. Nothing to upload; the email is the source."
- **Decision:** The PM logs. No approval.
- **Result:** Issue recorded with its reference; the owner is asked to acknowledge. Link "Go to the issue".
- **#369:** **Partly.** `chat_line_inputs.issue` ("Log an issue"; asks title, kind, owner, next action, evidence, note, severity one by one). It does not read a pasted email into those fields or suggest the milestone it touches.

### 5.2 The owner acknowledges and reports (Owner station)
- **Ask:** "I acknowledge the Business Central issue." / "Update: vendor will set it up by 14 Jan." / "The access works now, mark it resolved."
- **Who / refusal:** The issue's owner (e.g. Tunde Bakare, CTO). Refusal to someone else: "You can't report on this issue. Tunde Bakare, CTO, owns it. Shall I remind him?"
- **Needs:** Owner acknowledgement first; then progress with a fix date; proof for the fix.
- **Tola fills:** The issue and its history.
- **Tola asks:** "Acknowledge it?" / "What's the progress, and when will it be fixed?" / "Attach proof of the fix."
- **Upload:** Proof of the fix (PDF).
- **Card:** Acknowledged, Progress, Fix date, Proof. Under the button: "Records <owner> and the time."
- **Decision:** The owner states the facts.
- **Result:** The PM is asked to close (5.3).
- **#369:** **Yes.** `chat_line_actions.ISSUE_ACTIONS` (`acknowledge`, `progress`, `resolve`) with `chat_line_reviews.issue_action`; owner chasing in `chat_line_chasing.py`.

### 5.3 Close the issue (Close)
- **Ask:** "Close the Business Central issue." / "It's resolved." / "Not resolved yet, send it back."
- **Who / refusal:** The project's PM (and QA's closure log where PSL uses it). Refusal as 5.1 ("close issues").
- **Needs:** The owner's report.
- **Tola fills:** The owner's report checked against the client's email; days open; milestone dates unchanged.
- **Tola asks:** "Is it resolved?" / "Any note for the record?"
- **Upload:** None (the client's email is already attached).
- **Card:** Timeline (logged, acknowledged, fix reported), Verified, Open for, Fixed on. Under the button: "Records Camala Chelsea and the time. The issue is closed and kept in the project history."
- **Decision:** The PM decides it is resolved. Not resolved goes back to the owner.
- **Result:** Closed, kept in history. Link "Go to the issue".
- **#369:** **Yes.** `chat_line_actions.ISSUE_ACTIONS` (`close_log`, `reopen`), `chat_line_issue_register.py`.

---

## 6. Change requests

### 6.1 Log a change request (The change)
- **Ask:** "Adaora wants Yoruba and Pidgin in the driver app." / "Request a change." / "Log a change from this email."
- **Who / refusal:** The project's PM. Refusal as 4.1 ("log a change").
- **Needs:** Module (new or existing), what changes, why, who asked.
- **Tola fills:** From the client's email: title, module, category (new feature / changed behaviour / remove), what changes, requested by; whether it is added work not in the SOW (with the SOW line quoted).
- **Tola asks:** "Is this a new module or a change to one?" / "Why is it needed?" Only what Tola could not read.
- **Upload:** The client's email (kept as the source).
- **Card:** Change title, Module, Category, What changes, Requested by, "Added work, not in the SOW: Yes". Under the button: "Records Camala Chelsea and the time when you confirm. The email is the source. Nothing to upload."
- **Decision:** The PM confirms.
- **Result:** CR-001 registered; the teams are asked to assess it. Link "Go to the change". The signed scope stays in force.
- **#369:** **Partly.** `chat_line_inputs.request_change` ("Request a change"; asks mode, module, description, reason, requester). It does not read the client's email or draft the fields.

### 6.2 Confirm a team's impact (Impact)
- **Ask:** "Engineering says 6 days for CR-001." / "Confirm the QA row." / "Show the impact on the Yoruba change."
- **Who / refusal:** Each team confirms its own row (board). The code says the PM records each team's impact: PSL to confirm which. Refusal: "You can't confirm Infrastructure's row. The Infrastructure Engineer does. Shall I ask them?"
- **Needs:** The drafted change.
- **Tola fills:** Effort days per team (Engineering, QA, Infrastructure, Security), and Yes/No for adds cost, moves timeline and client affected, with Why?.
- **Tola asks:** "Engineering: how many days?" / "Does it add cost?" / "Does it move the go-live?" for any value Tola could not suggest.
- **Upload:** None.
- **Card:** The four-team grid, total days, adds cost, moves go-live (e.g. pilot 12 Apr to 15 Apr), client has to act, rows confirmed (2 of 4). Under the button: "Records each team lead and the time as they confirm."
- **Decision:** Each team's own figures.
- **Result:** When all four are confirmed it goes to Decide (6.3).
- **#369:** **Yes.** `chat_line_changes.assess` (effort days, cost, timeline, client flags).

### 6.3 Decide the change (Decide)
- **Ask:** "Approve CR-001." / "Send the change back, the dashboard line is missing." / "What changes are waiting for me?"
- **Who / refusal:** The project's PM or any PMO Lead; one decision covers every team. Refusal: "You can't decide this change. Kosisochukwu Eze, PMO Lead, or Camala Chelsea, the project's PM, can. Shall I let them know?"
- **Needs:** All four team rows confirmed.
- **Tola fills:** What is being decided against Tola's version, with what changed, and the price: "PSL to confirm".
- **Tola asks:** "Approve or return? If you return it, what is your reason?"
- **Upload:** None. (The code mentions proof for decisions: PSL to confirm.)
- **Card:** The change, each team row (Same as Tola / Changed), Go-live, Price. Under the button: "Records Kosisochukwu Eze and the time. Return goes back to Camala with your reason."
- **Decision:** **Human, the PM or a PMO Lead.**
- **Result:** Approve moves to Authorise (6.4); Return goes back to the PM.
- **#369:** **Yes.** `chat_line_changes.decide` ("Approve change", "Return change").

### 6.4 Authorise the change (Authorise)
- **Ask:** "Authorise CR-001." / "Why can't CR-001 be authorised?" / "Ask PSL to set the re-pricing rule."
- **Who / refusal:** The change authoriser (PMO Lead; PSL to confirm). Refusal: "You can't authorise this change. Kosisochukwu Eze, PMO Lead, does. Shall I let them know?"
- **Needs:** A decided change. When cost changes, a PSL re-pricing rule; until it exists the step is held.
- **Tola fills:** The decision, effort, go-live and the price line ("PSL to confirm how this is re-priced").
- **Tola asks:** "Authorise it now?" Held: "This is held until PSL sets how changes are re-priced. Shall I tell PSL?"
- **Upload:** None.
- **Card:** Approved on, Effort, Go-live, Extra fee (PSL to confirm), SOW total unchanged. Under the button: "Held. Records Kosisochukwu Eze and the time once the rule exists and you authorise."
- **Decision:** **Human, the authoriser.** Tola never invents the fee.
- **Result:** Authorised: the change notice follows (6.5).
- **#369:** **Yes.** `chat_line_changes.select_authorisation`, `commercial_input` ("Authorise change").

### 6.5 Review the change notice (Change notice)
- **Ask:** "Show me the change notice." / "Approve the notice for CR-001." / "Return it, the date is wrong."
- **Who / refusal:** The PMO Lead. Refusal as 2.7 ("review the change notice").
- **Needs:** An authorised change and Tola's drafted notice.
- **Tola fills:** The notice text from the change, impact and decision.
- **Tola asks:** "What did you check, and why are you deciding this?"
- **Upload:** None.
- **Card:** The notice sections, what changed from Tola, Download PDF. Under the button: "Records Kosisochukwu Eze and the time."
- **Decision:** **Human, the PMO Lead.**
- **Result:** Approved: execution (6.6).
- **#369:** **Partly.** The generic review path in `chat_line_reviews.document_action` handles minutes, weekly, leadership and escalation documents; I did not find the change notice named in it.

### 6.6 Record execution and close the change (Execution; Close with signatures)
- **Ask:** "CR-001 is live." / "Record the change as done, here's the QA sign-off." / "Close CR-001, both signed."
- **Who / refusal:** The PM with Engineering and QA (execution); the PM records both signatures to close. Refusal: "You can't record this. Camala Chelsea, the project's PM, does. Shall I let her know?"
- **Needs:** An approved notice. Proof of execution. The PM's and the client's signatures.
- **Tola fills:** The change and its implemented scope.
- **Tola asks:** "When was it implemented?" / "Please attach the proof." / "Who signed for the client, and when?" Signatures are supplied by people; a chat "Yes" cannot replace them.
- **Upload:** Execution evidence and the signed close-out (PDF).
- **Card:** Implemented at, Evidence, PM signature, Client signature. Under the button: "Records Camala Chelsea and the time."
- **Decision:** The PM records what happened.
- **Result:** The change is closed. Link "Go to the change".
- **#369:** **Yes.** `chat_line_changes.execution` and `close`; `chat_line_attestations.py` ("a chat confirmation cannot replace either signature").

---

## 7. Meeting minutes

### 7.1 Start minutes from a transcript or notes (The meeting)
- **Ask:** "We just had a client meeting, here's the transcript." / "Draft the minutes of the steering call." / "The client sent the actions, here they are."
- **Who / refusal:** The person who records meetings on the project (the PM). Refusal: "You can't record meetings on Harbourline. Camala Chelsea, the project's PM, does. Shall I let her know?"
- **Needs:** The transcript or notes, and whether the minutes are for the client or internal.
- **Tola fills:** Reads the transcript: who was there (PSL and client), decisions, actions, owners, due dates, with quotes. Shows progress ("Reading the transcript, 6 pages: Done").
- **Tola asks:** "Please attach the transcript or paste the notes." / "Are these minutes for the client or internal?"
- **Upload:** Transcript or notes (text, Word, Excel or a readable PDF). Attached to the minutes work as the source.
- **Card:** Source file, length, attendees found (PSL / client), audience. Under the button: "Nothing is recorded until you confirm the next station."
- **Decision:** The PM starts it.
- **Result:** Tola reads in the background; Camala is told when the suggestions are ready (7.2). Link "Open work".
- **#369:** **Yes.** `chat_line_inputs.meeting` ("Draft meeting minutes"; asks audience, notes file or pasted text, "Confirm minutes").

### 7.2 Confirm decisions and actions (Decisions and actions, then Draft)
- **Ask:** "What did Tola find in the steering call?" / "Make Emeka Obi the owner of the tracker list." / "Confirm the actions, drop the tablets."
- **Who / refusal:** The person who records meetings (the PM). Refusal as 7.1.
- **Needs:** Tola's reading finished.
- **Tola fills:** Meeting date, purpose, summary, decisions, actions with owner (PSL staff or client attendee) and due date, each with the quote it comes from.
- **Tola asks:** One at a time: "Who owns 'Name who is responsible for dispatch access'?" / "When is it due, or say skip?" / "Who from the client was there?"
- **Upload:** None.
- **Card:** Decisions (3), Actions with owner and due, removed rows struck through, Owned by PSL / by Harbourline. Under the button: "Records Camala Chelsea and the time and creates the listed actions."
- **Decision:** The PM confirms what the meeting agreed.
- **Result:** Minutes recorded; Tola drafts them (editable) and asks for PMO Lead review (7.3). Actions appear in the project's actions.
- **#369:** **Yes.** `chat_line_transitions.confirm_minutes` ("Confirm meeting"; per-action owner, client owner, deadline). Quotes are not shown on the chat card.

### 7.3 Review the minutes (PMO Lead review)
- **Ask:** "Show me the minutes." / "Approve the Harbourline steering minutes." / "Return them, action 4 has no owner."
- **Who / refusal:** The PMO Lead. Refusal as 2.7 ("review the minutes").
- **Needs:** A drafted version.
- **Tola fills:** The draft text and what changed.
- **Tola asks:** "What did you check, and why are you deciding this?"
- **Upload:** None.
- **Card:** The draft sections. Under the button: "Records Kosisochukwu Eze and the time. Return goes back to Camala with your reason."
- **Decision:** **Human, the PMO Lead.**
- **Result:** Approved: the PM sends them (7.4).
- **#369:** **Yes.** `chat_line_reviews.document_action` ("Show the minutes", Approve, Return, "Request a review").

### 7.4 Record that the minutes were sent
- **Ask:** "I've sent the minutes." / "Record client delivery." / "Adaora replied to the minutes."
- **Who / refusal:** The project's PM. Refusal as 7.1 ("record the minutes send").
- **Needs:** Approved minutes.
- **Tola fills:** The recipients Tola would have picked (everyone who attended and each client action owner) and the covering note from the board.
- **Tola asks:** "Who received it?" / "How did you send it?" / "On which day?" Later: "What did the client say?"
- **Upload:** None. A client's reply email is optional proof.
- **Card:** Sent to, Channel, Address, Date. Under the button: "Records Camala Chelsea, the time and who it went to. This step sends no message."
- **Decision:** The PM states a fact.
- **Result:** Delivered; the actions start their clocks. Link "Go to the minutes".
- **#369:** **Yes.** `chat_line_reviews.client_record` (`record_sent`, `answer_client`: "Record client delivery"). Tola does not choose recipients.

---

## 8. Escalation

### 8.1 Raise an escalation (The problem)
- **Ask:** "Harbourline have gone quiet on the sign-off, escalate." / "Raise an escalation." / "Escalate the Business Central issue."
- **Who / refusal:** The project's PM. Refusal as 5.1 ("raise escalations").
- **Needs:** The problem in the PM's own words. Today the engine needs an existing logged issue to escalate.
- **Tola fills:** The evidence from the project records: late milestones, open issues, client silence, change requests waiting, minutes; each with where it came from and a Why?.
- **Tola asks:** "What is the problem, and what is at risk if it waits?" / "Which issue is this about, or shall I log it first?" / "Internal or client?"
- **Upload:** None.
- **Card:** The problem, Evidence kept (5, one removable), Days late, Days since a reply, Pilot at risk. Under the button: "Records Camala Chelsea and the time when you send it. Tola's evidence goes with it. Nothing to upload."
- **Decision:** The PM raises. The decision is 8.2.
- **Result:** Sent to the PMO Lead to decide. This step sends no client message.
- **#369:** **Partly.** `chat_line_inputs.special` ("Raise an escalation"; asks issue, internal or client, reason). The evidence gathering from plan, mail and changes is not in chat.

### 8.2 Decide whether to escalate (Decide to escalate)
- **Ask:** "Escalate this to Ojowa." / "Don't escalate, keep watching." / "What escalations are waiting for me?"
- **Who / refusal:** A PMO Lead, or the project's PM (design engineer, 10 Dec: the PM may decide an escalation they raised; others keep the requester exclusion). Refusal: "You can't decide this escalation. Kosisochukwu Eze, PMO Lead, does. Shall I let them know?"
- **Needs:** A raised problem.
- **Tola fills:** Suggested recipient (e.g. Ojowa Odunayo, CEO), urgency (Routine / Soon / Urgent), reply-by working days, copies, with Why?. Harbourline sponsor: [CLIENT TO CONFIRM].
- **Tola asks:** "Escalate to whom?" / "How urgent?" / "How many working days to ask for a reply?" Tola suggests, the person picks.
- **Upload:** None.
- **Card:** To, Urgency, Reply needed by, Copied, Evidence included, Decision. Under the button: "Records Kosisochukwu Eze and the time. Or choose not to escalate: Camala is told and the problem stays on watch."
- **Decision:** **Human, the PMO Lead (or the project's PM).**
- **Result:** Tola drafts the message (editable); then review (8.3).
- **#369:** **No.** I found no chat step for the decision or the draft edit (`escalations.command` is called only for review requests and for recording a send or reply).

### 8.3 Review the escalation message (Review)
- **Ask:** "Show me the escalation message." / "Approve it." / "Return it, it's too sharp."
- **Who / refusal:** The PMO Lead per the code; the Harbourline board reads "Approved by CTO" (open question). Refusal: "You can't approve this message. Kosisochukwu Eze, PMO Lead, does. Shall I let them know?"
- **Needs:** Tola's draft; the PM has sent it for review.
- **Tola fills:** The draft message.
- **Tola asks:** "What did you check, and why are you deciding this?"
- **Upload:** None.
- **Card:** The message, to, copies. Under the button: "Records <reviewer> and the time."
- **Decision:** **Human, the reviewer.**
- **Result:** Approved: the PM sends it (8.4).
- **#369:** **Partly.** `chat_line_reviews.document_action` (escalation is in `DOCUMENTS`; "Request a review" and verdicts).

### 8.4 Record that the escalation was sent and answered (Send and confirm)
- **Ask:** "I sent the escalation to Ojowa." / "Record that Adaora replied." / "Did it arrive?"
- **Who / refusal:** The project's PM. Refusal as 7.4.
- **Needs:** An approved message.
- **Tola fills:** The approved text and addresses from contacts.
- **Tola asks:** "Who received it?" / "How was it sent?" / "On which day?" Later: "What did the client say?" / "Please attach their reply."
- **Upload:** The client's reply (outside proof, only when it comes).
- **Card:** Sent by, Date, Received by each person, Follow up on. Under the button: "Records Camala Chelsea, the time and who received it."
- **Decision:** The PM states a fact. The problem closes only when the PM confirms the sign-off arrived.
- **Result:** Waiting for a reply, with a follow-up date.
- **#369:** **Yes.** `chat_line_reviews.client_record` (escalation `record_sent` and `record_answer`).

---

## 9. Weekly report

### 9.1 Start the weekly report (The week)
- **Ask:** "Start this week's report for Harbourline." / "Weekly report." / "Start a weekly client report."
- **Who / refusal:** The project's PM. Refusal as 5.1 ("start the weekly report").
- **Needs:** A project and the week (default: this week).
- **Tola fills:** The week's meetings, actions, milestones, issues, changes and risks.
- **Tola asks:** "Which project?" and, only if different from the default, "Which week?"
- **Upload:** None.
- **Card:** Project, Reporting week. Under the button: "Gathers this project's records for the weekly update. The client report still needs review."
- **Decision:** The PM starts it.
- **Result:** Tola writes the update (9.2). Link "Open work".
- **#369:** **Yes.** `chat_line_inputs.weekly` ("Start a weekly client report").

### 9.2 Adjust the update (The update)
- **Ask:** "Show me the weekly update." / "Set client engagement to Red." / "Change the budget line to say no extra cost."
- **Who / refusal:** The project's PM. Refusal as 5.1 ("edit the weekly report").
- **Needs:** Tola's draft.
- **Tola fills:** Status (Green/Amber/Red) and wording for Schedule, Scope, Client engagement, Quality, Budget, plus next-week items, each with a Why? and source.
- **Tola asks:** "Do you see Client engagement as Amber or Red?" for anything the person wants to change; "Anything to add or remove from next week?"
- **Upload:** None.
- **Card:** The five areas with status and text, overall status, next week items. Changed · was markers. Under the button: "Records Camala Chelsea and the time. Sends it to the PMO Lead for review."
- **Decision:** The PM confirms and sends for review.
- **Result:** Sent to review (9.3).
- **#369:** **Partly.** `chat_line_reports.py` (`revise`, `correct`, cited narrative edits) and `chat_line_reviews.prepare_weekly` ("Prepare the weekly draft"). I did not find a status (RAG) change phrase.

### 9.3 Review the weekly report (PMO Lead review)
- **Ask:** "Show me Harbourline's weekly update." / "Approve the weekly report." / "Return it, budget status is wrong."
- **Who / refusal:** The PMO Lead. Refusal as 2.7 ("review the weekly report").
- **Needs:** A complete draft with its source checks.
- **Tola fills:** The report and source checks; warns when sources changed.
- **Tola asks:** "What did you check, and why are you deciding this?"
- **Upload:** None.
- **Card:** The report text, source checks. Under the button: "Records Kosisochukwu Eze and the time."
- **Decision:** **Human, the PMO Lead.**
- **Result:** Approved: the PM sends it (9.4).
- **#369:** **Yes.** `chat_line_reviews.document_action` (approval needs the full report and source checks).

### 9.4 Record that the weekly report was sent
- **Ask:** "I sent the weekly update to Adaora." / "Record client delivery." / "Adaora replied."
- **Who / refusal:** The project's PM. Refusal as 7.4.
- **Needs:** An approved report. After #308 the PM is accepted as sender when none is named.
- **Tola fills:** Recipients per the board: the project's contacts, with the covering note.
- **Tola asks:** "Who received it?" / "How?" / "On which day?"
- **Upload:** None.
- **Card:** Sent to, Channel, Date, Status. Under the button: "Records Camala Chelsea, the time and who it went to. This step sends no message."
- **Decision:** The PM states a fact.
- **Result:** The week is closed with its receipt.
- **#369:** **Yes.** `chat_line_reviews.client_record` (`record_sent` for the weekly report).

---

## 10. Completing a milestone, and controlling work

### 10.1 Complete a milestone
- **Ask:** "Mark Designs approved as complete." / "Confirm this milestone is complete." / "The pilot is live, record it."
- **Who / refusal:** The project's PM (design engineer, 12 Dec; Finance then prepares and decides the invoice). Refusal: "You can't mark milestones complete on Harbourline. Camala Chelsea, the project's PM, does. Shall I let her know?"
- **Needs:** A signed baseline and the milestone's supporting record or an authorised PDF.
- **Tola fills:** The milestone from the plan (name, planned date, billing stage) and the supporting records.
- **Tola asks:** "Which milestone was completed?" / "Which project record supports it, or attach the PDF?"
- **Upload:** Supporting PDF if no record exists. Attached to the milestone.
- **Card:** Milestone, Planned date, Billing stage, Evidence. Under the button: "Records completion and queues the handoff to Finance. Invoicing stays separate."
- **Decision:** The PM confirms with the evidence in hand. No approval.
- **Result:** Milestone complete; Finance is handed the invoice line (Finance's own step). Link "Show my work".
- **#369:** **Yes.** `chat_line_projects.complete_milestone` ("Complete a milestone", "Confirm completion").

### 10.2 Pause, resume or stop a piece of work
- **Ask:** "Pause the Harbourline weekly report." / "Resume it." / "Cancel this."
- **Who / refusal:** The person who owns the work. Refusal as 1.1 for anyone else.
- **Needs:** A piece of work.
- **Tola fills:** The work and its state.
- **Tola asks:** "Pause it? Anything already done stays recorded."
- **Upload:** None.
- **Card:** Work, Action. Under the button: "Pauses background steps. Nothing already recorded is undone."
- **Decision:** The person confirms.
- **Result:** Work state shown.
- **#369:** **Yes.** `chat_line_actions.CONTROLS` (pause, continue, cancel, resume, reconcile).

---

## Questions Tola answers

These read only records the person may see. Each ends with a link. No confirm card.

| Question | Example asks | Answer | #369 |
| --- | --- | --- | --- |
| What's waiting on me | "What's waiting on me?" / "My approvals." | Items grouped by project: your turn, blocked, waiting on others | **Yes.** `chat_briefing.py` ("what do I have to do", "my pending approvals", "waiting on others") |
| What am I waiting on | "What are we waiting for?" | Items with someone else's name and the date they started waiting | **Yes.** `chat_briefing.py` ("waiting on others") |
| Where is it | "Where is the Harbourline report?" / "Check progress." | The current station, who is next, link | **Yes.** `chat_line_actions.track`, "Check progress" |
| What's late on a project | "What's late on Harbourline?" | Late milestones, overdue actions, open issues, unanswered client items, dates | **Partly.** Briefing shows overdue invoices and blocked work; action details by `chat_line_projects.item`. No project-wide late list. |
| What did the client agree last meeting | "What did Adaora agree on Tuesday?" | Decisions and actions from the last confirmed minutes, with owners and dates | **No.** Actions can be shown (`chat_line_projects` "Show project actions"); no phrase reads the last minutes' decisions. |
| Which bids close soon | "Which bids are due this week?" | Bids with deadline, assigned PM, status | **Partly.** `chat_briefing._bids` |
| Show the bid or its file | "Show the received bid document." | Reference, deadline, download link | **Yes.** `chat_line_bid_intake.document` |

---

## General rules

### How Tola picks the project
1. The page the person is on (the station or project in view).
2. A project named in the message.
3. The project in the last turn of this conversation.
4. Otherwise the person's own projects for that job (only those where the job is allowed).
If more than one fits: "Which project: Harbourline Fleet Tracker, Lagos Clinics booking, or Ojo Foods ordering app?" (a short list, tap or type). If none fits: "I can't find a project where you can do this. Tell me the project's name, or choose Start work." Tola never guesses between two. #369 does this in `chat_line_inputs.project` and `chat_line_tools.match_choice`.

### Refusals and "not available to you"
- **Allowed by role, not by assignment:** "You can't <do X> on <project>. <Name>, <role>, does. Shall I let them know it's ready?" Offer: tell them, not do it for them. "Let them know" sends an internal reminder only (PSL to confirm the channel).
- **Not your turn yet:** "It's with <role> now. <role> <name> is next."
- **Record not visible to you:** "That isn't available to you." Tola does not say whether it exists, its title or its people, and does not hint at the project's name. Same words when a project does not exist.
- **Names in a refusal** come from the project's current appointments and only when that person is visible to the asker. If not, name the role: "the PMO Lead".
- **Proposal:** #369 raises a generic refusal (a permission error) and does not name anyone. Add a shared helper that looks up the current holder of the role from the project's appointments, using the same visibility the Projects page uses.
- **A person holding two roles** (for example PM and PMO Lead) may decide only where the station's independence rules allow. Tola reads the rule from the station, never from its own memory.

### When a step fails or the record changed meanwhile
- **The record changed after Tola showed the card:** nothing is recorded. "Someone changed this while we were talking. Here is the new version. Do you still want to confirm?" and show the card again (#369 binds each confirmation to the exact version it showed, `chat_line_tools.Flow.confirm` and the "source change" notice).
- **The service refuses (missing value, closed work, clash):** say the plain reason and what would fix it, e.g. "I can't confirm the signed baseline. Check the agreement first."
- **An effect with an uncertain result** (a send, an upload): do not retry. "I can't tell if that went through. I'll check the receipt first." (`chat_line_actions` reconcile).
- **Model or reader down:** "I can't read the document right now. You can type the details and I'll still record them." Nothing is invented.
- **A confirmation that expires or is cancelled:** "Cancelled. Nothing was recorded."
- **Unknown is never zero.** A value the source does not state shows "PSL to confirm" or "[CLIENT TO CONFIRM]" and is not filled.

### Uploads
- **In the chat today (#369):** PDF, Word, Excel, CSV or text; each up to 5 MB (`chat_operations._file_scope`). Bid: Word or PDF. Meeting notes: PDF, Word, Excel or text. Proofs: PDF. Larger files, images and voice notes: PSL to confirm.
- **Where they go:** each job names the record the file is attached to. Files are private to the person until the confirm. After confirmation they are attached to the station (bid, outcome, baseline, minutes, issue, change, milestone).
- Tola checks the file is the one the person chose when it confirms ("The file changed since you selected it" in #369).
- Never ask the person to paste a password, key or token in chat.

### Confirm cards
- Each card lists exactly what will be recorded, each value's source (the document, the plan, an earlier station, the person's own words) and a Why? that quotes the source.
- The person can correct any value by typing ("make that 6 weeks") and the card is rebuilt. The person confirms with Yes (or Confirm).
- **Proposal:** show a real card with a Yes button, as the stations do. #369 today asks the person to type "Confirm ..." or "yes" (`chat_line_actions` stage `confirm`).
- The line under the button repeats what the station's button says.

### Other things #369 already does that the boards do not show
Record a bid team's estimate or block (`chat_line_bid_intake`: "Record bid team input"), replace a bid document, bid price discussions (`chat_line_bid_review.py`, `chat_line_bid_prices.py`), project actions (start, assign, complete, reassign), issue tracker import (`chat_line_workbook.py`), release gates, support handover, closure and archive (lines 11 onward; not covered here).

---

## Open questions (only the design engineer or PSL can answer)

**Already settled by earlier decisions (coordinator's note, 14 Dec):**
- **Q1, sending to a client:** the PM records sends made outside the system ("Yes, PM records sends", 10 Dec), so Tola records the send and sends nothing itself on the PM lines. Invoices are Finance's: email from the system or by hand (14 Dec).
- **Q2, impact rows and no-login people:** people without a login (Engineering Lead, Security, Support, the client) have a staff-recorded path: the PM records on their behalf with proof, shown as "Recorded by X for Y" (1 Dec).
- **Q5, the channel for "let them know":** alerts go in the app, by WhatsApp and by email (7 Nov); how often a PM may nudge the same person is still open.
- **Q8, sample names:** use the PM line stations sample people above (STATIONS-SPEC), as these boards continue that story.


1. **Sending to a client.** The stations record a send the PM already made ("Records Camala Chelsea, the time and who it went to"). Should Tola ever send the email or WhatsApp itself from the chat, after the PM's Yes, or only record sends the PM made outside? (Today #369 sends nothing.)
2. **Impact rows.** Does each team confirm its own row in chat (the board), or does the PM record each team's impact (the code)? And who is the "client" or "team" person when they have no login?
3. **Escalation reviewer.** The code says PMO Lead; the L09 board reads "Approved by CTO". Which is it, and may Tola name the CTO (Tunde Bakare) when a PM is refused?
4. **Names in refusals.** May Tola tell any staff member "Kosisochukwu Eze, PMO Lead, approves it", or only people who can see that appointment?
5. **"Let them know."** What channel for the nudge (an in-app task, WhatsApp, email) and how often can a PM nudge the same person?
6. **Upload limits.** Is 5 MB, and PDF, Word, Excel, CSV and text, right for transcripts, bids and signed documents? Are images, WhatsApp exports and voice notes allowed?
7. **Price rules.** Which price levels may a PM offer alone, what share each billing stage gets (no PSL template exists yet), and how a priced change request is re-priced.
8. **Sample names.** The Costing boards show a PMO Lead and CEO with different names from STATIONS-SPEC. Which are the real sample people for the demo?
9. **Questions across projects.** May the PM ask "what's late" and "what did the client agree" across all their projects, and may Tola read meeting decisions from older minutes?
10. **Baseline and plan edits.** Does changing weeks after the client agreed the baseline need anyone's approval? Does the baseline offer "agreed by email" as the board shows (the code asks for signed locations)?
