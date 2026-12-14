"""Builds the PMO UAT script workbook for the PSL PMO team.

Run: python3 docs/acceptance/uat/build_pmo_uat.py
Uses only the Python standard library. Writes docs/acceptance/uat/PSL-PMO-UAT-Scripts.xlsx
"""
from pathlib import Path


OUT = Path(__file__).with_name("PSL-PMO-UAT-Scripts.xlsx")

# ---------------------------------------------------------------- content
# Each feature: id, name, user story, PMO process IDs, scenarios.
# Each scenario: (id, title, type, [(role, action, expected), ...])

F = []


def feature(fid, name, story, ids, scenarios):
    F.append(dict(id=fid, name=name, story=story, ids=ids, scenarios=scenarios))


feature(
    "UAT-01", "Log a received bid (RFP)",
    "As a PM, I want to log every RFP we receive and have Tola read it, so that the bid is recorded with its key facts and Costing can start.",
    "P45, P46",
    [
        ("01.1", "Log a new RFP and start Costing", "Main", [
            ("PM", "Click “+ Start work” and choose “Log a received bid”. In the “Log a received RFP” drawer, upload the RFP under “RFP document” (Word or PDF, up to 5 MB). If you are asked, choose your organisation under “Log this bid under”.",
             "“Tola is reading the document…” shows. Then “Tola read this document and filled in what it states.” lists what Tola found (for example Client, Project name, RFP reference, Deadline, How to submit, Submit to, Contacts, What the client asks for). Only the items Tola found are listed."),
            ("PM", "Read the line under each value that starts “Why: the document says…”.",
             "Each line quotes the words from the RFP. It is plain text: there is no Why? button."),
            ("PM", "Check the fields below Tola’s list: Project name, RFP reference, Received (when it actually arrived), Submission deadline, How to submit and Submit to. Change anything that is wrong, then click “Log RFP”.",
             "The drawer says “RFP logged.” and shows the reference, the Received time and the file name, with an “Open the bid” link."),
            ("PM", "Click “Open the bid”. Look at station 1, “Read the bid”.",
             "“The bid as logged” shows Client, Bid title, Reference, Received, Deadline and How to submit. It is read only: nothing can be edited here. “What the client asked for” is not listed here; Costing reads it at Scope."),
            ("PM", "Click “Confirm the bid”. On station 2, “Confirm and start Costing”, choose a Costing owner. If asked, choose your role under “Acting as”. Type a reason under “Why this person?” and click “Start Costing”.",
             "“Costing has started for this bid.” The chosen PM becomes the bid’s PM and sees the Costing work in My work, with Scope as the first station. Your name and the time are recorded."),
        ]),
        ("01.2", "Information missing from the RFP", "Exception", [
            ("PM", "Log an RFP whose document does not state a submission deadline. Under “Submission deadline” choose “Not stated” (or “Unknown”) and click “Log RFP”.",
             "The RFP is logged. No date is guessed or filled in."),
            ("PM", "Open the bid and look at station 1, then station 2.",
             "Deadline reads “Not in the bid”. “Values the bid does not say” lists it. Station 2 says a missing value does not stop Costing, and “Start Costing” still works."),
        ]),
        ("01.3", "Unassigned bid", "Exception", [
            ("PMO Lead", "Open My work and choose the “Unassigned” queue.",
             "The logged bid is listed (a missing deadline shows as “Deadline not known” or “No deadline stated”)."),
            ("PMO Lead", "Click Assign on the bid. In “Assign accountable PM” choose a PM under “Accountable PM”, choose your role under “You are assigning as”, type a reason under “Reason for choosing this PM” and click “Assign PM”.",
             "The PM is assigned and the bid leaves the Unassigned queue. Costing starts for that PM and appears in their My work. Who may assign is set by PSL in Setup."),
        ]),
    ])

feature(
    "UAT-02", "Costing and commercial submission",
    "As a PM, I want Tola to draft the scope, effort estimate, costing and price from the RFP, so that I only adjust and confirm before approvals.",
    "P06, P07, P08, P09, P18, P46, P47, P48",
    [
        ("02.1", "Scope, estimates, costing and price split", "Main", [
            ("PM", "Open the Costing work from My work and look at the station row.",
             "Nine stations show in order: Scope, Estimates, Costing, Price & billing split, Approvals, Bid outcome, SOW, SOW review, Client signs."),
            ("PM", "On Scope, click “Ask Tola to propose the scope” if the list is empty. Click Why? on one row, remove one row, click “Add a line” to add one, then click “Confirm scope”.",
             "Why? opens Tola’s reason under the row. A removed row disappears from the list (there is no Put back). The counts on the right update. After “Confirm scope” the work moves to Estimates."),
            ("PM", "On Estimates, click “Ask Tola to propose the estimate”. Change People or Days each on one role.",
             "Each role shows people, days and cost. The summary (Team days, Team cost, Running costs, Team + running) updates straight away. Why? explains Tola’s numbers for the role."),
            ("PM", "Enter an amount in each Running costs box (₦; enter 0 where there is none). If there are no milestones, click “Ask Tola to plan the milestones”. Click “Confirm estimate”.",
             "A box left empty shows “PSL to confirm” and “Confirm estimate” is held until you enter an amount or 0 (this waits on PSL’s figure; it is expected). After you confirm, your name and the time are recorded. The next station opens once the milestones are in."),
            ("PM", "On Costing, wait for the station to finish. It runs by itself.",
             "“Calculating · usually takes about a minute”, then “Calculated · no action needed here”. It shows Total cost and three prices: Standard, Baseline and Floor. Nobody approves this station."),
            ("PM", "On Price & billing split, choose one price level (Standard, Baseline or Floor). Edit the billing stages: stage name, when it is billed and percent. Click “Save the billing split”.",
             "The total is shown and must add up to 100% (“✓ Adds to 100%”) before it can be saved. A stage with no percent shows “Share: PSL to confirm”, because PSL has no billing template yet; you type the share. Margin on total cost is shown beside each price level."),
        ]),
        ("02.2", "Approvals in order", "Main", [
            ("PM", "On Approvals, read “What you are approving”, then click “Approve”.",
             "You see Price, Billing split, Total cost, Margin and Length, read only. The approval list shows PM, PMO Lead, Finance and CEO in order. Your approval is recorded with your name and the time. The next approver is named."),
            ("PMO Lead", "Open the same work and read “What you are approving”. Click “Approve”.",
             "The PMO Lead’s approval is recorded with name and time. The page shows who is still waiting."),
            ("Finance Lead", "Open the work and click “Approve” (you approve as Finance).",
             "Finance’s approval is recorded."),
            ("CEO", "Open the work and click “Approve”.",
             "All four approvals show as approved and the work moves to Bid outcome."),
        ]),
        ("02.3", "Approver returns or refuses", "Exception", [
            ("PMO Lead", "On Approvals, type a reason under “Note, needed only if you return or refuse it” and click “Return with a note”.",
             "The return is recorded with your name, the time and your note. The note is needed: without it the button is held."),
            ("PMO Lead", "(Separate test bid) Type a reason and click “Refuse”.",
             "The refusal is recorded with your note. The price is not approved."),
        ]),
        ("02.4", "Bid outcome", "Main", [
            ("PM", "On Bid outcome choose “Won”. Enter “Date the client decided”, upload “The client’s award letter” (PDF), add an optional Note and click “Record outcome”.",
             "The outcome is recorded with your name and the time. The work moves to the SOW station."),
            ("PM", "(Separate test bid) Choose “Lost”, enter the date, upload “The client’s message (PDF)”, type the “Reason” (needed) and click “Record outcome”.",
             "The project closes with the reason you gave. Nothing is deleted. No SOW is started."),
        ]),
        ("02.5", "Look back at earlier stations", "Main", [
            ("PMO Lead", "Click each earlier station in the station row.",
             "Each station opens and shows what was recorded there."),
        ]),
    ])

feature(
    "UAT-03", "SOW, review and client signature",
    "As a PM, I want Tola to draft the SOW from the approved costing and record the client’s response, so that the signed baseline reaches the project and Finance.",
    "P01, P10, P12, P19, P20",
    [
        ("03.1", "Draft, review and sign the SOW", "Main", [
            ("PM", "On the SOW station click “Ask Tola to draft the overview”. Check the cover, the overview and the objectives, then click “Save the SOW overview”.",
             "“Tola’s SOW draft · check it before PMO review” shows. Only the cover, overview and objectives can be edited. The price, billing split and length come from the approved costing and cannot be changed here. After saving, the SOW goes to PMO Lead review."),
            ("PMO Lead", "On SOW review open the sections to read them. Click “Download PDF”, then click “Approve for the client”.",
             "The PDF is the SOW. Your approval is recorded with your name and time. Approving lets the client receive it to sign."),
            ("PM", "On Client signs, step 1 “Send the SOW to the client”: send the SOW yourself, then fill “Sent to”, “How” and “Date sent” (and “Where” or a proof if you like) and click “Record that it was sent”.",
             "Step 1 shows Done. If the page says “The factory sends it”, wait for Done instead. The SOW cannot be answered before it is sent."),
            ("PM", "Step 2: choose “Signed”. Enter “Signer’s name”, “Signer’s title” and “Date signed”, upload “The signed SOW” (PDF) and click “Record signature”.",
             "“The client’s response is recorded.” The page says the project moves to Engagement and Planning and Finance gets the billing split."),
        ]),
        ("03.2", "Client asks for changes", "Exception", [
            ("PM", "On Client signs choose “Asked for changes”. Enter the name and date, upload the client’s message (PDF), type what the client wants changed and click “Record the changes asked for”.",
             "The response is recorded. On the SOW station you see “The client asked for changes” with the notes (if you may read them) and “Ask Tola to redraft the overview”. After you save a new overview the SOW goes to the PMO Lead for review again."),
        ]),
        ("03.3", "Client declines", "Exception", [
            ("PM", "Choose “Declined”, type “Why the client declined” (needed), upload the client’s message (PDF) and click “Record the decline”.",
             "The project closes with the reason recorded. No Engagement or Planning work starts."),
        ]),
    ])

feature(
    "UAT-04", "Engagement (register the project)",
    "As a PM, I want the project registered from the signed SOW with the right client, contact and PM, so that Planning can start with the correct details.",
    "P03, P16",
    [
        ("04.1", "Register the project", "Main", [
            ("PM", "Click “+ Start work”, choose “Log an engagement” and pick the project with its signed SOW. Click “Start engagement”.",
             "The engagement opens on station 1, “Project details”, filled by Tola from the signed SOW. If the project has no signed SOW the form says so and points you back to Costing."),
            ("PM", "Check Project name, Client and Contract value. Enter “Planned start”. Check “Project ID” and type a “Project description”.",
             "Contract value is read from the signed SOW and cannot be changed here. Planned start is empty until you enter it. Changed fields show what they were before."),
            ("PM", "Check “Primary contact”. If none is shown, type Client name, Contact name, Title and Email. Click “Confirm project details”.",
             "A contact already on the client record is shown and read only. One you type is saved on the client page too. The email is needed. “The details are recorded.”"),
            ("PMO Lead", "On station 2, “Assign the PM”, choose the project manager (and your role if asked) and click “Assign … as PM”.",
             "The PM is recorded. If Costing already named the PM the station shows “Named by Costing” and “No action needed”, and you do nothing."),
            ("PM", "On station 3, “Registered”, click “Register the project”.",
             "“Registered · Planning has started”. The hand-off receipt shows “Project record created” and “Planning work created”, assigned to the PM. An “Open Planning” button appears."),
        ]),
        ("04.2", "Value missing", "Exception", [
            ("PM", "Open Engagement for a project whose signed SOW has no value recorded.",
             "Contract value reads “Not recorded”. It is never shown as zero and cannot be typed in here."),
        ]),
    ])

feature(
    "UAT-05", "Planning",
    "As a PM, I want Tola to draft the plan, milestones and billing stages from the costing, so that I can agree a baseline with the client quickly.",
    "P25, P26, P63",
    [
        ("05.1", "Draft and agree the plan", "Main", [
            ("PM", "Open Planning (use “Open Planning” from Engagement, or “+ Start work” then “Plan a project”). Look at station 1, “Plan”.",
             "Tola’s plan from Costing shows each milestone with Weeks, Starts, Due and Billing stage. The summary shows Build length, Milestones and “Billing stages vs SOW”. If the planned start was not set, no dates are shown."),
            ("PM", "Change a phase’s Weeks with the stepper, rename a phase or milestone, and click Why? on one row.",
             "Dates after the change move and the summary updates (it shows what the build length was). Why? shows Tola’s reason. “Changed from Tola” lists your changes. You can click “Save my changes”."),
            ("PM", "Click “Confirm plan”.",
             "The plan is confirmed with your name and the time. Later changes go through Request a change."),
            ("PM", "On station 2, “Baseline agreed”, choose under “How the client agreed” either “Agreed by email” or “Signed copy (PDF)”. Check “Who agreed”. For a signed copy also fill “SOW signed at” and “PRD signed at”. Click “Record baseline agreed”.",
             "There is nothing to upload: the signed SOW from Costing is used. “Their title” and “Date agreed” are read only. If the client’s response has none of them they show “PSL to confirm”. The baseline is recorded."),
            ("PM", "Look at station 3, “Hand off to delivery”.",
             "It happens by itself, with no button. A receipt reads “Baseline agreed · delivery has the plan”. Finance raises invoices only when a milestone is marked complete."),
        ]),
        ("05.2", "Billing stages do not match the SOW", "Exception", [
            ("PM", "On the Plan station remove a milestone that carries a billing stage (or move the stage off it).",
             "“Billing stages vs SOW” shows fewer stages placed than the SOW has and gives the reason. “Confirm plan” is held until every stage is placed."),
        ]),
    ])

feature(
    "UAT-06", "Complete a milestone and notify Finance",
    "As a PM, I want to mark a milestone complete so that Finance is told and can invoice the right billing stage.",
    "P34, P12 (hand-off), F34",
    [
        ("06.1", "Complete a billable milestone", "Main", [
            ("PM", "Open the project, go to the Milestones tab and click “Mark complete” beside a milestone that shows a billing stage.",
             "The “Mark a milestone complete” page opens for that milestone."),
            ("PM", "Under Evidence choose a proof on record, or upload a private PDF. Tick the confirmation (“I confirm this milestone is complete as the SOW describes it.”). For an uploaded PDF also tick “I have checked this file is the proof for this milestone.” Click “Mark complete”.",
             "The milestone shows Complete with your name and time. The page says Finance is handed the milestone and starts any invoice itself, and that completing a milestone is not invoicing it. The button is held until you choose proof and tick the confirmation."),
            ("Finance Lead", "Click “+ Start work” and choose “Prepare an invoice”. Pick the project, choose “A completed milestone” under “Start from” and look at “Milestone handoff”. Do not start the invoice unless your test plan says so.",
             "The milestone the PM completed can be chosen under “Milestone handoff”. If it is not there the page says to ask the project lead to mark the milestone complete and send it to Finance. No invoice exists until Finance starts one."),
        ]),
        ("06.2", "Milestone with no billing stage", "Exception", [
            ("PM", "Mark complete a milestone that shows “No billing stage”.",
             "The milestone is completed. There is no amount and no invoice hand-off for Finance."),
        ]),
        ("06.3", "No permission", "Exception", [
            ("Team member", "On a project you are not assigned to, look for “Mark complete” on a milestone.",
             "You are not offered it. If you reach the form, the page says “This project or milestone isn’t available to you.” or “You can’t mark this milestone complete.” No link to another person is given."),
        ]),
    ])

feature(
    "UAT-07", "Log and manage an issue",
    "As a PM, I want to log an issue with its owner, severity and next action, so that every issue is followed up until it is closed.",
    "P50, P54",
    [
        ("07.1", "Log, own and close an issue", "Main", [
            ("PM", "Click “+ Start work”, choose “Log an issue” and pick the project. In the “Log an issue” drawer fill Title, Kind, Date opened, Responsible owner, Next action, Evidence, Note and Severity (Critical, High, Medium or Low). Module / Stream, Detailed description, Jira ticket and Screenshot are optional.",
             "You type everything yourself: Tola fills nothing in. If the project has no evidence the drawer says “No evidence is recorded for this project, so an issue can’t be recorded yet.”"),
            ("PM", "Click “Log issue”.",
             "The drawer shows the issue reference, for example “ISS-001 logged”, and its follow-up state. Each new issue takes the next number."),
            ("Issue owner", "Open the issue’s work. On “Acknowledge and report” choose Update type “Acknowledge”, then post it with “Post update”. Later choose “Started” or “Progress update”, fill “What you found” and “What will be done”, and click “Post update”.",
             "Each update is recorded with your name and the time, and the Status changes. There is no fix date field."),
            ("Issue owner", "Post an update of type “Fixed”.",
             "The issue shows Resolved and the PM is asked to check it."),
            ("PM and QA", "On “Check it is resolved” click “Log the closure on the project’s Issues page”. QA and the PM each add their closure entry there.",
             "The issue closes only when both entries are in. It then shows Closed and the full history is kept."),
        ]),
        ("07.2", "Not resolved", "Exception", [
            ("PM", "Open “Check it is resolved” before the owner has recorded a fix.",
             "“Is it resolved?” shows “Not resolved”. This is display only: there is no button to set it. The page says it goes back to the owner until a resolution is recorded."),
        ]),
    ])

feature(
    "UAT-08", "Change request",
    "As a PM, I want to log a client’s change request and collect each team’s impact in one place, so that cost and timeline changes are approved before work starts.",
    "P08, P56, P57, P58, P59, P60",
    [
        ("08.1", "Change from request to close", "Main", [
            ("PM", "Click “+ Start work”, choose “Request a change” and pick the project. Under “What is changing?” choose “Add a module” or “Change a module”. Fill Module name (or Module to change), “What it should do”, “Why it is needed” and “Who asked for it”, then click “Start change”.",
             "The change is numbered (for example CR-001) and opens on “The change”, read only. Category shows Standard or Normal."),
            ("PM", "On Impact, for each team (Engineering, QA, Infrastructure, Security) enter the effort days, answer Adds cost, Moves timeline and Client affected, add the assessment note and proof, and click that team’s “Record … assessment” button.",
             "The summary shows Total effort, Adds cost, Moves the go-live, Client has to act and “Team rows recorded”. When all four teams are in, the change moves to Decide by itself."),
            ("Deciders", "On Decide each decider chooses a proof, types a note and clicks “Approve”, “Return” or “Reject” on their own row.",
             "One decision per role row is recorded with name and time. The page shows “n of m approved”. The Price line reads “PSL to confirm” when a team said the change adds cost."),
            ("Change authoriser", "On Authorise click “Authorise the change” and confirm.",
             "If a team said the change adds cost, the station is held (“held for a price rule”), Extra fee reads “PSL to confirm” and the change cannot be authorised: this waits on PSL’s re-pricing rule. If no cost is added the change is authorised with your name and the time."),
            ("PMO Lead", "On Change notice read Tola’s notice and click “Approve” (or “Return” with a note).",
             "The decision is recorded. The notice’s words are reviewed from the document, not shown on this page, and its Download PDF line reads “PSL to confirm”. After approval the notice shows its delivery state."),
            ("PM", "On Execution and evidence choose “Which step” (Plan updated, Implemented, Testing validated or Documentation updated), type “What was done”, choose the proof and click “Record evidence”. Repeat for each step.",
             "Each step is recorded with its own proof."),
            ("PM", "On Close with signatures choose how it is signed (“Signed by both” or “Owner applicability, no client signature”), choose the receipt and proof, add a closing note and click “Close the change”.",
             "“The change is closed”. The client does not sign in: the signed copy is recorded as proof. Only a change closed with signatures changes the project’s module list."),
        ]),
        ("08.2", "Change returned", "Exception", [
            ("PMO Lead", "On Decide (if you are a decider) type a note and click “Return” on your row.",
             "Your return is recorded with the note, your name and the time. The count of approved decisions does not include it."),
        ]),
    ])

feature(
    "UAT-09", "Meeting minutes",
    "As a PM, I want Tola to turn meeting notes into decisions, actions and draft minutes, so that minutes go out quickly with owners and dates.",
    "P40, P43",
    [
        ("09.1", "Notes to sent minutes", "Main", [
            ("PM", "Click “+ Start work”, choose “Minutes from a meeting” and pick the project. In “Minutes after a meeting” choose “Who the minutes are for” (Internal or Client), upload the “Notes file” and click “Start minutes”.",
             "The work opens on “The meeting”. “Tola is reading it” shows Reading the notes, Finding decisions and actions, and Matching owners and due dates."),
            ("PM", "Under “Who was there” mark everyone who attended.",
             "The counts update (Marked present, From PSL, From the client). Attendance carries to the next station."),
            ("PM", "On “Decisions and actions” check Kind of meeting, When it was held, What the meeting was about and Summary. Check each decision and each action with its owner and due date. Edit one, remove one, then click “Confirm decisions and actions”.",
             "Tola’s items say where in the notes they came from. A removed action shows “Removed”. The summary shows Decisions kept, Actions kept, Owned by PSL, Owned by the client and Needs an owner. After confirming, the actions are in the project’s Actions list with owners and due dates."),
            ("PM", "On “Draft minutes” read Tola’s draft and click “Send for review” (client minutes).",
             "The draft is read only. For client minutes it goes to the PMO Lead for review. Internal minutes are filed with the project and nothing is sent."),
            ("PMO Lead", "On “PMO Lead review” read the minutes as the client will read them. Click “Approve”, or type a reason and click “Return”.",
             "An approval is recorded with name and time. A return shows your reason to the PM."),
            ("PM", "On Send, send the approved minutes yourself. Enter who it was sent to, how, where and the date, and click “Record that it was sent”.",
             "The minutes show as sent, with who they went to. If the client replies you can add it with “Record the answer”."),
        ]),
        ("09.2", "Notes more than a day old", "Exception", [
            ("PM", "Open a minutes work whose notes were added more than a day ago. If you have no such case, mark this step N/A.",
             "The draft step says “These notes are more than a day old, so Tola can’t draft from them. Upload them again to continue.” It offers “Meeting notes” and an “Upload the notes again” button. After you upload, Tola drafts again."),
        ]),
    ])

feature(
    "UAT-10", "Escalation",
    "As a PM, I want Tola to gather evidence for a blocker and draft the escalation, so that the PMO Lead can review it and the right people are told.",
    "P44",
    [
        ("10.1", "Escalate a blocker", "Main", [
            ("PM", "Click “+ Start work”, choose “Escalate an issue” and pick the project. In “Escalate and communicate” choose the issue under “From issue”, choose “Escalate to” (Internal or To the client), check “Why this is being escalated” and click “Raise escalation”.",
             "Tola writes the reason from the issue’s records. The work opens on “The problem” showing the issue, Days open, Severity and Going to. “Plan, mail and changes” reads “PSL to confirm” because it is not read into the escalation yet."),
            ("PM or PMO Lead", "On “Decide to escalate” read the page, then click “Escalate and let Tola draft”.",
             "Who it goes to comes from PSL’s recipient settings and is not chosen here. Urgency, Reply needed by and Copy to read “PSL to confirm” (they show “Not recorded”). The decision is recorded and Tola drafts the note."),
            ("PM", "On “Draft the message” read Tola’s draft (To, Cc, Subject and paragraphs) and click “Send for review”.",
             "The draft cannot be edited here; Cc and Tone read “PSL to confirm”. It goes to the PMO Lead. Nothing goes to the client yet."),
            ("PMO Lead", "On Review read the note as the client will see it, then click “Approve”. “Download PDF” opens your browser’s print window.",
             "The approval is recorded with your name and time."),
            ("PM", "On “Send and confirm” send the approved note yourself. Enter who it was sent to, how, where and the date, and click “Record the send”.",
             "The send is recorded. “Received” reads “Not tracked”, because the app cannot see a receipt for a send you recorded. The page says this records that the message was received, not that the issue is resolved."),
        ]),
        ("10.2", "Decide not to escalate", "Exception", [
            ("PMO Lead", "On “Decide to escalate” type a reason and click “Don’t escalate”.",
             "The work ends with your reason. The issue stays with its owner and nothing is sent."),
        ]),
        ("10.3", "Review returns the draft", "Exception", [
            ("PMO Lead", "On Review type a reason and click “Return”.",
             "The draft goes back to the PM with “Returned for rework” and your reason."),
            ("PM", "In the box “Tell Tola” write what should change and click “Ask Tola to write it again”.",
             "Tola writes a new version of the note. You can then send it for review again."),
        ]),
    ])

feature(
    "UAT-11", "Weekly client status report",
    "As a PM, I want Tola to write the weekly update from the week’s records, so that I only adjust the wording and send it for review.",
    "P41, P53",
    [
        ("11.1", "Weekly report to client", "Main", [
            ("PM", "Click “+ Start work”, choose “Weekly client report” and pick the project. Click “Start report”.",
             "Nothing is typed. Tola collects the last whole Monday-to-Sunday week’s meetings, actions, milestones, issues and changes. The “The week” station lists the records it collected."),
            ("PM", "On “The update” read Tola’s update. Change the words in a section (Summary, Scope, Status, Timeline, Risks, Dependencies, Next steps), type the “Reason for the change” and click “Send for review”.",
             "There is no colour (RAG) per area. The summary’s “Overall colour” reads “PSL to confirm”. Sending for review gives your wording back to Tola, who assembles the report again. Nothing goes to the client. “Send for review” is held until you change a section."),
            ("PMO Lead", "On “PMO Lead review” read “What changed from Tola’s update” and the report. Click “Download PDF”, then click “Approve” (or type a reason and click “Return” or “Refuse”).",
             "Download PDF opens your browser’s print window (choose Save as PDF). An approval is recorded. A return goes back to the PM with your reason and Tola rewrites."),
            ("PM", "On “Send to the client” send the approved report yourself. Enter who it was sent to, how, where and when, and click “Record that it was sent”.",
             "The report shows “Sent to the client” with who it was sent to. The PM records the send; the app does not send it."),
        ]),
    ])

feature(
    "UAT-12", "Leadership / monthly executive report",
    "As the PMO Lead, I want Tola to gather the period’s records into a draft report, so that the leadership gets a reviewed monthly view.",
    "P04, P42",
    [
        ("12.1", "Monthly report", "Main", [
            ("PMO Lead", "Click “+ Start work” and choose “Internal Tuesday and monthly leadership report”. Choose Report (“Internal Tuesday” or “Monthly executive”), Audience, Period, tick the sources under Include, choose the Template and click “Start report”.",
             "The work opens on “The period”. Tola gathers the records by herself and shows Projects included, Records gathered and the time they were gathered."),
            ("PMO Lead", "Read “The period”: the projects, each project’s status and top risk, and “Money in”.",
             "Each project’s status and top risk, “Status of projects” and “Money in” read “PSL to confirm”: the factory does not record them yet, and Finance receipts are not read into this report. This is expected."),
            ("PMO Lead", "On “Draft” edit a section, type the “Reason for the change” and click “Save changes”.",
             "Saving sends your wording back to Tola, who writes the report again from it. Nothing is published from here."),
            ("Leadership reviewer", "On “Review” (monthly reports only) read the report and click “Approve” (or type a reason and click “Return” or “Refuse”).",
             "The reviewer is the leadership reviewer PSL has configured, named on the page. An approval is recorded with name and time. An Internal Tuesday report shows “No review is needed”."),
            ("PMO Lead", "Look at “Publish” after approval.",
             "There is no button: the approved report is sent to its recipients automatically. “Who receives it” lists them and shows a receipt as each one confirms."),
        ]),
    ])

feature(
    "UAT-13", "Emergency production fix",
    "As a PM, I want an emergency fix to be preauthorised and then reviewed afterwards, so that urgent work is controlled and recorded.",
    "P55, P61, P62",
    [
        ("13.1", "Emergency fix", "Main", [
            ("PM", "Click “+ Start work” and choose “Emergency production fix”. Pick the project. Fill “Affected service or module” and “What happened and the fix plan”, answer “Is this a critical production incident?” and “Confirmed Priority 1 (P1) incident?”, then click “Start emergency fix”.",
             "The work opens on “What happened · Tola investigated” showing what was logged, what needs to change, Critical production and P1."),
            ("Incident Lead and Engineering Lead (and CTO for a P1)", "On Preauthorise choose “Deciding as”, type a note, choose a proof, and click “Preauthorise” (or “Return” or “Refuse”).",
             "Each decision is recorded with name and time. The Incident Lead and the Engineering Lead are asked; the CTO is also asked when the incident is a P1. The line “The limits on what an emergency may change” reads “PSL to confirm”."),
            ("Emergency authoriser", "Click “Authorise the change”, then “Yes, authorise”.",
             "Authorisation is a separate step. It is recorded with your name and time. Nothing can be recorded as done before it."),
            ("Emergency recorder, then reviewer", "On Outcome type “What was done”, “Fixed at” (it cannot be in the future), Customers affected and Side effects, choose the proof and click “Record the outcome”. Then a reviewer clicks “Confirm outcome”.",
             "A blank Customers affected or Side effects is kept as unknown, not zero or none. The page says confirming is not the retrospective."),
            ("Product or Engineering Lead", "On “Retrospective decision” click “Accept the emergency” (or type a note and click “Return”).",
             "Accepting moves the emergency to its report. Returning sends it for follow-up work, and “Add follow-up change” is offered."),
            ("PMO Lead", "On Report read Tola’s retrospective report. Click “Download PDF”, then “Approve report” (or “Return report” or “Refuse report” with a note).",
             "The report review is recorded. When the report is received the emergency shows closed."),
        ]),
    ])

feature(
    "UAT-14", "Release readiness",
    "As a PM, I want Tola to check design, test and UAT evidence against the plan, so that the PMO Lead can decide whether the release is ready with the gaps visible.",
    "P22, P23, P24, P29, P30, P31, P32",
    [
        ("14.1", "Ready to release", "Main", [
            ("PM", "Click “+ Start work” and choose “Release readiness”. Pick the project and its Delivery record and click “Start release check”.",
             "The work opens on “Progress”. Tola checks by herself. The checks are grouped under Planning and Execution (for example technical design, test strategy, QA exit and UAT approvals). Each is marked Ready or Missing with what Tola found and who owns it. “Checks ready” shows n of m."),
            ("PMO Lead", "On “Readiness decision” read the open checks and click “Ready to release”. Evidence is optional for you.",
             "The decision is recorded with your name and the time. If checks are still missing the page says “PSL to confirm whether a release may go with checks missing.”"),
            ("Release recorder", "On “Record the release” click “Prepare release readiness” if it is offered. Then enter “Release name”, “Released on”, Environment and Note, choose the “Readiness record”, upload the “Release record file” (PDF), tick “I have checked this file is the release record” and click “Record the release”.",
             "The release is recorded with its date. It says “Go-live acceptance starts next.” Nothing is sent from here. “What was released” and “Who is told” read “PSL to confirm”."),
        ]),
        ("14.2", "Evidence missing or returned", "Exception", [
            ("PMO Lead", "On “Readiness decision” with a check Missing, type a note, optionally choose a “Related issue”, and click “Return”.",
             "The return is recorded with your note and shows as Returned. A note is needed. The Missing check stays Missing with its owner shown."),
        ]),
    ])

feature(
    "UAT-15", "Go-live acceptance",
    "As a PM, I want Tola to draft the go-live acceptance document, so that the client signs off business acceptance after release.",
    "P33",
    [
        ("15.1", "Go-live sign-off", "Main", [
            ("PM", "Click “+ Start work” and choose “Go-live acceptance”. Pick the project and its Delivery record (the template, checklist, incident reporting and rollback plan are optional) and click “Start go-live”.",
             "The work opens on “Go-live document”. Tola drafts it. What was delivered, Acceptance criteria, Known open items, Go-live date and window and Support after go-live read “PSL to confirm”. You cannot edit the sections directly here."),
            ("Document reviewer", "On Review click “Approve document” (or type a note and click “Return with a note”).",
             "The review is recorded. Approving allows the document to be sent to the client."),
            ("PM", "On “Send to the client” send the document yourself. Enter “Sent to”, “How it was sent”, “Where it was sent” and “Date sent”, and click “Record sent to client”.",
             "“Sent to client” shows Yes with who and when. Signatures cannot be recorded before this."),
            ("PM", "On Signatures, for the PM and then the client: upload the signed copy (PDF), tick “I checked this is the signed copy of this go-live document for this signer”, click “Add signed copy”, enter the signing date and time, then click “Record signatures”.",
             "Both signatures are recorded with their proof. “Nothing is recorded as accepted until both signatures are in.” The acceptance number then shows. The client’s signed copy is stored as outside proof."),
        ]),
    ])

feature(
    "UAT-16", "Hypercare",
    "As a PM, I want to record stability readings and get Tola’s verdict against the criteria, so that we know when hypercare can end.",
    "P35",
    [
        ("16.1", "Set the hypercare criteria", "Main", [
            ("Admin", "If the page says “Hypercare criteria are not set.”, set them in Setup: window length, owners, each metric’s rule and threshold, a policy decision and “Effective from”, then click “Save the draft”. A reviewer clicks “Mark as validated” and then “Make these the hypercare criteria”.",
             "“Draft saved. It takes effect only after review.” Until the criteria are active, the Evaluate station shows Targets as “PSL to confirm” and Tola cannot give a verdict. This waits on PSL’s values and is expected."),
        ]),
        ("16.2", "Record readings and evaluate", "Main", [
            ("PM", "Click “+ Start work” and choose “Release observations and hypercare”. Pick the project and its Delivery record and click “Start hypercare”.",
             "The work opens on “Observations” with Status, “Readings entered” and “Checks ready”."),
            ("PM", "Click “Log an observation”. Choose Who (Engineering or Infrastructure), “Observed at”, whether stability is confirmed, enter each metric’s reading (or tick “Not known”), add a Reference and click “Record observation”.",
             "The reading is recorded and “Readings entered” goes up. Repeat for the other owner."),
            ("PM", "Open the Evaluate station.",
             "Tola evaluates the readings against the criteria. You see her verdict (Evaluating, Qualified or Not met) and each criterion as Met, Not met or Not known. If it is Not met the page says to fix the findings and Tola evaluates again."),
        ]),
    ])

feature(
    "UAT-17", "Support handover",
    "As a PM, I want Tola to prepare the handover pack so that Support receives runbooks, contacts and open issues.",
    "P37",
    [
        ("17.1", "Hand over to support", "Main", [
            ("PM", "Click “+ Start work” and choose “Support and Operations handover”. In “Hand over to Support” pick the project and its Delivery record (template, support document and escalation document are optional) and click “Start handover”.",
             "The work opens on “Handover pack”, prepared by Tola and read only. Pack sections and Supporting records show counts. Runbooks, Who to call, Where things live and Support contacts read “PSL to confirm”."),
            ("Document reviewer", "Review the pack and approve it, or return it with a note, as the review station directs.",
             "The pack is reviewed before it goes to Support. Once approved it moves to Send."),
            ("PM", "On “Send to support” click “Publish to Support”.",
             "The recipients are recorded. The page says the handover completes once every named receiver acknowledges receipt."),
            ("PM and Support", "On “Support acknowledges” record Support’s reply: choose “Which Support recipient?”, enter “Who replied”, Role, “How they replied” and “When they replied”, choose “Received” or “Gaps found” (list gaps one per line), add a note and proof, and click “Record reply”. Support’s own acknowledgement uses “Acknowledge”.",
             "“Acknowledged” shows n of m and “Gaps listed” shows the gaps. “Support owns it” shows Yes once every receiver has acknowledged."),
        ]),
    ])

feature(
    "UAT-18", "Project archive",
    "As a PM, I want Tola to list every project artifact so that the archive is complete and missing items are visible.",
    "P36, P52",
    [
        ("18.1", "Archive the project", "Main", [
            ("PM", "Click “+ Start work” and choose “Project artifact archive”. In “Archive the project” pick the project and its Delivery record, add any artifacts you want to name (each is optional) and click “Start archive”.",
             "The work opens on “Inventory”: Tola lists the project’s sources, each marked Required or Optional, with a checkbox for each."),
            ("PM", "Tick the sources to archive and click “Start archive”.",
             "The archive starts. The files appear with their state, and “Sources listed”, “Selected to archive” and “Files recorded” show counts. Missing items stay recorded in the archive index so nobody thinks they were stored."),
            ("PM", "On the Archive station read the storage rule.",
             "“Where it is kept” shows PSL’s archive store if one is set, otherwise “PSL to confirm”. “How long it is kept” (retention) reads “PSL to confirm”. This waits on PSL’s rule and is expected. Files that need checking are listed."),
            ("PM", "Wait until the archive is verified.",
             "Status shows Verified. The project folder stays read only and closure can proceed. Money records stay with Finance."),
        ]),
    ])

feature(
    "UAT-19", "Project closure",
    "As the PMO Lead, I want a closure report with Finance’s milestone confirmation, so that the project is closed with a clear record.",
    "P38, P39",
    [
        ("19.1", "Close the project", "Main", [
            ("PM", "Click “+ Start work” and choose “Project closure”. In “Close the project” pick the project and its Delivery record and click “Start closure”.",
             "The work opens on “Closure report”, prepared by Tola. It is read only (it can be replaced only after a return)."),
            ("Finance Lead", "On “Finance check” read the milestone notifications. Tick “These are all the milestone notifications”, add a note (and a Finance proof if you like) and click “Confirm milestone notifications”.",
             "Finance check shows Confirmed with your name and time. The closure decision then opens for the PMO Lead."),
            ("PMO Lead", "On “Closure decision” read everything the decision rests on. Type a note and click “Close the project”.",
             "The project shows Closed with a closure record number. The PMO Lead and the time are recorded."),
        ]),
        ("19.2", "Return the closure report", "Exception", [
            ("PMO Lead", "On “Closure decision” type a note and click “Return with a note”.",
             "The report goes back with your note and the next step becomes “Replace the report”."),
        ]),
        ("19.3", "Money still owed", "Exception", [
            ("Finance Lead", "Open the closure of a project with an unpaid invoice and read “Open receivables”.",
             "It shows how many are open (for example “1 open”). People without Finance access see “Finance view only”. Closing the project does not settle or erase them: they stay with Finance."),
        ]),
    ])

feature(
    "UAT-20", "Roles, access and dashboards",
    "As PSL, we want each person to see and act only on their own work, so that approvals stay with the right people.",
    "P02, P05",
    [
        ("20.1", "What each role sees", "Main", [
            ("PM", "Sign in and open My work and Projects.",
             "My work shows your queues (Needs me, Waiting on others, Started by me, Active and so on). Projects shows only the projects you are assigned to."),
            ("PMO Lead", "Sign in and open My work, the “Unassigned” queue and Projects.",
             "You can open all the project workspaces in your organisation. “Decisions” lists items waiting for your decision and “Unassigned” lists bids waiting for a PM."),
            ("CEO", "Sign in and open Overview.",
             "The CEO can open all project workspaces. Overview shows the lines with the date the figures were taken, and “Leadership and Finance · every revenue source”."),
        ]),
        ("20.2", "Approval by the wrong person", "Exception", [
            ("PM", "Open a costing work at Approvals when it is the PMO Lead’s turn (or a SOW at SOW review).",
             "No Approve button is offered to you. The page says who it is waiting for, for example “Waiting for the PMO Lead to approve the price and billing split.”"),
        ]),
    ])

ROLES = [
    ("PM (Project Manager)", "Runs the lines for their projects. Records estimates, the billing split, the SOW overview and the client’s response, records sends, and approves first in the costing chain."),
    ("PMO Lead (Head of PMO)", "Assigns PMs to unassigned bids. Approves second in the costing chain. Reviews the SOW, minutes, weekly report, change notice, escalation note and emergency report, and decides readiness and closure."),
    ("Finance Lead", "Approves third in the costing chain (as Finance). Starts invoices from milestone hand-offs. Confirms milestone notifications at closure."),
    ("CEO", "Approves last in the costing chain. Can open all project workspaces and sees the Overview."),
    ("CTO", "Preauthorises an emergency fix when the incident is a P1. Can open all project workspaces."),
    ("Emergency authoriser / recorder", "Whoever PSL has given those permissions: one authorises the preauthorised fix, another records the outcome and a reviewer confirms it."),
    ("Incident Lead / Engineering Lead", "Preauthorise an emergency fix. The Engineering Lead (with Product) also decides the emergency retrospective."),
    ("Product Lead / Engineering Lead", "Record the retrospective decision on an emergency (Accept the emergency, or Return)."),
    ("QA", "Adds QA’s closure entry for an issue, together with the PM."),
    ("Issue owner", "Acknowledges an issue and reports progress until it is fixed."),
    ("Leadership reviewer / Document reviewer", "The people PSL has configured to review the monthly leadership report, and the go-live and handover documents."),
    ("Support", "Acknowledges the handover pack."),
    ("Admin", "Sets up the hypercare criteria in Setup, and sets who may assign PMs."),
    ("Engineering, QA, Infrastructure, Security", "Teams whose impact on a change the PM records. Engineering and Infrastructure also give the hypercare readings."),
]

NOT_SEPARATE = [
    ("P11", "Governed templates and repository", "Covered inside UAT-03 (SOW), UAT-09 (minutes) and UAT-11 (weekly report)."),
    ("P17, P21", "Requirements and PRD alignment", "Not a separate screen in this release; captured in Scope (UAT-02)."),
    ("P27, P28", "Kick-off and delivery tracking", "Covered by Planning hand-off (UAT-05), Issues (UAT-07) and Changes (UAT-08)."),
    ("P51", "Security risk register", "Referenced from Security; PMO does not keep its own copy."),
    ("P13, P14, P15", "SOP, pricing walkthrough, process validation", "This UAT is itself the validation with process users (P15)."),
]

# ---------------------------------------------------------------- writer
# A small .xlsx writer using only the standard library (no openpyxl needed).
import zipfile
from xml.sax.saxutils import escape

BODY, HDR, INPUT, BOLD, TITLE, H2, BOLDB, INPUT_NB, INPUT_DATE, PLAIN = range(1, 11)

STYLES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<numFmts count="1"><numFmt numFmtId="164" formatCode="dd mmm yyyy"/></numFmts>
<fonts count="5">
<font><sz val="10"/><name val="Arial"/></font>
<font><b/><sz val="10"/><name val="Arial"/></font>
<font><b/><sz val="10"/><color rgb="FFFFFFFF"/><name val="Arial"/></font>
<font><b/><sz val="16"/><color rgb="FF1F3A5F"/><name val="Arial"/></font>
<font><b/><sz val="12"/><color rgb="FF1F3A5F"/><name val="Arial"/></font>
</fonts>
<fills count="4">
<fill><patternFill patternType="none"/></fill>
<fill><patternFill patternType="gray125"/></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FF1F3A5F"/></patternFill></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FFFFF2CC"/></patternFill></fill>
</fills>
<borders count="2">
<border><left/><right/><top/><bottom/><diagonal/></border>
<border><left style="thin"><color rgb="FFBFBFBF"/></left><right style="thin"><color rgb="FFBFBFBF"/></right><top style="thin"><color rgb="FFBFBFBF"/></top><bottom style="thin"><color rgb="FFBFBFBF"/></bottom><diagonal/></border>
</borders>
<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="11">
<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>
<xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1"><alignment wrapText="1" vertical="top"/></xf>
<xf numFmtId="0" fontId="2" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment wrapText="1" vertical="center"/></xf>
<xf numFmtId="0" fontId="0" fillId="3" borderId="1" xfId="0" applyFill="1" applyBorder="1" applyAlignment="1"><alignment wrapText="1" vertical="top"/></xf>
<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1" applyAlignment="1"><alignment wrapText="1" vertical="top"/></xf>
<xf numFmtId="0" fontId="3" fillId="0" borderId="0" xfId="0" applyFont="1"/>
<xf numFmtId="0" fontId="4" fillId="0" borderId="0" xfId="0" applyFont="1"/>
<xf numFmtId="0" fontId="1" fillId="0" borderId="1" xfId="0" applyFont="1" applyBorder="1"/>
<xf numFmtId="0" fontId="0" fillId="3" borderId="0" xfId="0" applyFill="1" applyAlignment="1"><alignment wrapText="1" vertical="top"/></xf>
<xf numFmtId="164" fontId="0" fillId="3" borderId="1" xfId="0" applyNumberFormat="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment wrapText="1" vertical="top"/></xf>
<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1"><alignment wrapText="1" vertical="top"/></xf>
</cellXfs>
</styleSheet>"""


def col(c):
    s = ""
    while c:
        c, m = divmod(c - 1, 26)
        s = chr(65 + m) + s
    return s


class Sheet:
    def __init__(self, name):
        self.name, self.cells, self.widths = name, {}, {}
        self.freeze = self.filter = None
        self.validations, self.merges, self.heights = [], [], {}
        self.grid = True

    def set(self, r, c, v=None, s=BODY):
        self.cells[(r, c)] = (v, s)

    def header(self, r, labels, widths=None):
        for c, label in enumerate(labels, 1):
            self.set(r, c, label, HDR)
        for c, w in enumerate(widths or [], 1):
            self.widths[c] = w

    def xml(self):
        out = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
               '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
               'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">']
        out.append(f'<sheetViews><sheetView workbookViewId="0" showGridLines="{int(self.grid)}">')
        if self.freeze:
            fr, fc = self.freeze
            attrs = ""
            if fc > 1:
                attrs += f' xSplit="{fc - 1}"'
            if fr > 1:
                attrs += f' ySplit="{fr - 1}"'
            pane = "bottomRight" if fr > 1 and fc > 1 else ("bottomLeft" if fr > 1 else "topRight")
            out.append(f'<pane{attrs} topLeftCell="{col(fc)}{fr}" activePane="{pane}" state="frozen"/>')
        out.append('</sheetView></sheetViews><sheetFormatPr defaultRowHeight="13"/>')
        if self.widths:
            out.append("<cols>" + "".join(
                f'<col min="{c}" max="{c}" width="{w}" customWidth="1"/>' for c, w in sorted(self.widths.items())) + "</cols>")
        out.append("<sheetData>")
        rows = sorted({r for r, _ in self.cells})
        for r in rows:
            ht = f' ht="{self.heights[r]}" customHeight="1"' if r in self.heights else ""
            out.append(f'<row r="{r}"{ht}>')
            for c in sorted(cc for rr, cc in self.cells if rr == r):
                v, s = self.cells[(r, c)]
                ref = f"{col(c)}{r}"
                if v is None:
                    out.append(f'<c r="{ref}" s="{s}"/>')
                elif isinstance(v, (int, float)):
                    out.append(f'<c r="{ref}" s="{s}"><v>{v}</v></c>')
                elif isinstance(v, str) and v.startswith("="):
                    out.append(f'<c r="{ref}" s="{s}"><f>{escape(v[1:])}</f></c>')
                else:
                    out.append(f'<c r="{ref}" s="{s}" t="inlineStr"><is><t xml:space="preserve">{escape(v)}</t></is></c>')
            out.append("</row>")
        out.append("</sheetData>")
        if self.filter:
            out.append(f'<autoFilter ref="{self.filter}"/>')
        if self.merges:
            out.append(f'<mergeCells count="{len(self.merges)}">' +
                       "".join(f'<mergeCell ref="{m}"/>' for m in self.merges) + "</mergeCells>")
        if self.validations:
            out.append(f'<dataValidations count="{len(self.validations)}">')
            for ref, items in self.validations:
                out.append(f'<dataValidation type="list" allowBlank="1" showErrorMessage="1" sqref="{ref}">'
                           f'<formula1>"{escape(",".join(items))}"</formula1></dataValidation>')
            out.append("</dataValidations>")
        out.append("</worksheet>")
        return "".join(out)


def save(sheets, path):
    ct = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
          '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
          '<Default Extension="xml" ContentType="application/xml"/>'
          '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
          '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>']
    wb_rels = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
               '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">']
    wb = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
          '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
          'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>']
    defined = []
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for i, sh in enumerate(sheets, 1):
            z.writestr(f"xl/worksheets/sheet{i}.xml", sh.xml())
            ct.append(f'<Override PartName="/xl/worksheets/sheet{i}.xml" '
                      'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>')
            wb_rels.append(f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i}.xml"/>')
            wb.append(f'<sheet name="{escape(sh.name)}" sheetId="{i}" r:id="rId{i}"/>')
            if sh.filter:
                a, b = sh.filter.split(":")
                ra = f"$" + "".join(ch for ch in a if ch.isalpha()) + "$" + "".join(ch for ch in a if ch.isdigit())
                rb = f"$" + "".join(ch for ch in b if ch.isalpha()) + "$" + "".join(ch for ch in b if ch.isdigit())
                defined.append(f'<definedName name="_xlnm._FilterDatabase" localSheetId="{i - 1}" hidden="1">'
                               f"'{escape(sh.name)}'!{ra}:{rb}</definedName>")
        n = len(sheets)
        wb_rels.append(f'<Relationship Id="rId{n + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>')
        wb.append("</sheets>")
        if defined:
            wb.append("<definedNames>" + "".join(defined) + "</definedNames>")
        wb.append('<calcPr calcId="191029" fullCalcOnLoad="1"/></workbook>')
        ct.append("</Types>")
        z.writestr("[Content_Types].xml", "".join(ct))
        z.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr("xl/workbook.xml", "".join(wb))
        z.writestr("xl/_rels/workbook.xml.rels", "".join(wb_rels))
        z.writestr("xl/styles.xml", STYLES)


# ---------------------------------------------------------------- Read me
rm = Sheet("Read me")
rm.grid = False
rm.widths = {1: 26, 2: 95}
rm.set(1, 1, "PSL Factory · PMO Automation Tool · UAT scripts", TITLE)
rm.set(2, 1, "Version 1.1 · 14 December 2026 · Draft for the PMO team (steps checked against the current app)", 0)
r = 4
rows = [
    ("Purpose", "These scripts let the PMO team check that each PMO feature works as agreed. Each feature has a user story, test scenarios (the normal path and the main exceptions) and, for every step, what you do and what the system should do."),
    ("Who is Tola", "Tola is the assistant inside PSL Factory. Tola reads documents and drafts the work; a person always reviews, changes and confirms it. Approvals are only ever made by the named people."),
    ("How to use", "1. Sign in with the test account for the role named in the step.\n2. Follow 'What the tester does'.\n3. Compare what you see with 'What the system should do'.\n4. Fill in the yellow columns: Actual result, Pass / Fail, Tester, Date, Comments.\n5. If a step fails, write what you saw and add a screenshot reference in Comments."),
    ("Columns to fill in", "Only the yellow cells on the 'UAT scripts' and 'Sign-off' sheets. Everything else is fixed. The Sign-off counts update on their own."),
    ("Pass / Fail values", "Pass · Fail · Blocked (could not run the step) · N/A (does not apply)."),
    ("Test data", "Use sample projects only, not live client data. Suggested story: Harbourline Fleet Tracker for Harbourline Fresh Foods Ltd (sample), bid HFF-RFP-2026-014."),
    ("Button and menu names", "Names in quotes (for example “Log RFP”) are exactly what the screen shows. Menu names are the ones in the “+ Start work” list. Where a step says “yourself”, the app does not send the message: you send it, then record it."),
    ("Values PSL has not set", "Where PSL has not yet confirmed a business value (a rate, a rule or a threshold), the system shows 'PSL to confirm' instead of a number. This is expected and is not a defect. The steps that expect it say so (“PSL to confirm”). Mark such a step Pass if the screen shows it."),
    ("Test environment", "Use the test link and the login details Product Studio has already sent to the PMO team. Sign in with the account for the role named in each step."),
]
for k, v in rows:
    rm.set(r, 1, k, BOLD)
    rm.set(r, 2, v, PLAIN)
    r += 1
r += 1
rm.set(r, 1, "Roles used in the scripts", H2)
r += 1
for k, v in ROLES:
    rm.set(r, 1, k, BOLD)
    rm.set(r, 2, v, PLAIN)
    r += 1
r += 1
rm.set(r, 1, "Example of a filled-in step", H2)
r += 1
for k, v in [
    ("Step", "UAT-07 · 07.1 · step 2 · PM: Click “Log issue”."),
    ("Actual result", "The drawer showed ISS-004 logged."),
    ("Pass / Fail", "Pass"),
    ("Tester · Date", "A. Tester · 16 Dec 2026"),
    ("Comments", "The owner list took about 3 seconds to load."),
]:
    rm.set(r, 1, k, BOLD)
    rm.set(r, 2, v, INPUT_NB)
    r += 1

# ---------------------------------------------------------------- Coverage
cv = Sheet("Features & coverage")
cv.header(1, ["Script", "Feature", "User story", "PMO process IDs", "Scenarios", "Steps"], [10, 32, 70, 26, 11, 9])
cv.freeze = (2, 1)
r = 2
for f in F:
    for c, v in enumerate([f["id"], f["name"], f["story"], f["ids"], len(f["scenarios"]),
                           sum(len(s[3]) for s in f["scenarios"])], 1):
        cv.set(r, c, v)
    r += 1
r += 1
cv.set(r, 1, "PMO processes not tested as a separate script", H2)
r += 1
cv.header(r, ["IDs", "Process", "Where it is covered"])
r += 1
for row in NOT_SEPARATE:
    for c, v in enumerate(row, 1):
        cv.set(r, c, v)
    r += 1

# ---------------------------------------------------------------- Scripts
sc = Sheet("UAT scripts")
sc.header(1, ["Script", "Feature", "Scenario", "Scenario name", "Type", "Step", "Role",
              "What the tester does", "What the system should do",
              "Actual result", "Pass / Fail", "Tester", "Date", "Comments"],
          [9, 22, 9, 26, 10, 6, 16, 45, 55, 30, 11, 14, 12, 30])
sc.heights[1] = 30
sc.freeze = (2, 8)
r = first = 2
for f in F:
    for sid, title, typ, steps in f["scenarios"]:
        for n, (role, action, expected) in enumerate(steps, 1):
            for c, v in enumerate([f["id"], f["name"], sid, title, typ, n, role, action, expected], 1):
                sc.set(r, c, v)
            for c in range(10, 15):
                sc.set(r, c, None, INPUT_DATE if c == 13 else INPUT)
            r += 1
last_step = r - 1
sc.filter = f"A1:N{last_step}"
sc.validations.append((f"K{first}:K{last_step}", ["Pass", "Fail", "Blocked", "N/A"]))

# ---------------------------------------------------------------- Sign-off
so = Sheet("Sign-off")
so.header(1, ["Script", "Feature", "Steps", "Pass", "Fail", "Blocked", "Not run",
              "PMO result", "Signed by", "Date", "Notes"],
          [9, 32, 8, 8, 8, 9, 9, 16, 20, 12, 35])
so.freeze = (2, 3)
rs = f"'UAT scripts'!$A${first}:$A${last_step}"
rk = f"'UAT scripts'!$K${first}:$K${last_step}"
r = 2
for f in F:
    so.set(r, 1, f["id"])
    so.set(r, 2, f["name"])
    so.set(r, 3, f"=COUNTIF({rs},A{r})")
    so.set(r, 4, f'=COUNTIFS({rs},A{r},{rk},"Pass")')
    so.set(r, 5, f'=COUNTIFS({rs},A{r},{rk},"Fail")')
    so.set(r, 6, f'=COUNTIFS({rs},A{r},{rk},"Blocked")')
    so.set(r, 7, f'=C{r}-D{r}-E{r}-F{r}-COUNTIFS({rs},A{r},{rk},"N/A")')
    for c in range(8, 12):
        so.set(r, c, None, INPUT_DATE if c == 10 else INPUT)
    r += 1
lastf = r - 1
so.set(r, 2, "Total", BOLDB)
for c in range(3, 8):
    so.set(r, c, f"=SUM({col(c)}2:{col(c)}{lastf})", BOLDB)
so.validations.append((f"H2:H{lastf}", ["Accepted", "Not accepted"]))
r += 2
so.set(r, 1, "Overall PMO UAT sign-off", H2)
for label in ["Name", "Role", "Signature", "Date"]:
    r += 1
    so.set(r, 1, label, BOLD)
    for c in range(2, 5):
        so.set(r, c, None, INPUT_NB)
    so.merges.append(f"B{r}:D{r}")

save([rm, cv, sc, so], OUT)
print(OUT.name, "features:", len(F), "steps:", last_step - first + 1)
