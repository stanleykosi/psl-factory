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
            ("PM", "Click Start work and choose Log a received bid. Upload the RFP document.",
             "The work opens on station 1 'Read the bid'. A 'Tola is working' state shows the reading steps with ticks."),
            ("PM", "Wait for Tola to finish, then review the filled fields.",
             "Client, bid title, deadline, contacts and requirements are filled in. Each has a Why? that shows the quoted source text from the RFP."),
            ("PM", "Edit one field by clicking into it and change the value.",
             "The new value is kept. A small 'Changed · was …' tag shows the original value without moving the layout."),
            ("PM", "Click Why? on the deadline.",
             "Tola's reasoning opens with the sentence quoted from the RFP."),
            ("PM", "Go to station 2 and confirm.",
             "The bid is recorded with the PM's name and the time. Costing and commercial submission starts for the same bid and appears in My work."),
        ]),
        ("01.2", "Information missing from the RFP", "Exception", [
            ("PM", "Upload an RFP that has no submission deadline.",
             "The deadline is shown as not found / to confirm. It is never filled with a guessed date."),
            ("PM", "Try to confirm without the deadline, then add it and confirm.",
             "The system says what is missing. After the PM enters the deadline, the bid can be confirmed."),
        ]),
        ("01.3", "Unassigned bid", "Exception", [
            ("PMO Lead", "Open the Unassigned queue after a bid is logged with no PM.",
             "The bid is counted in the Unassigned queue. The PMO Lead can assign a PM, and the bid then appears in that PM's My work."),
        ]),
    ])

feature(
    "UAT-02", "Costing and commercial submission",
    "As a PM, I want Tola to draft the scope, effort estimate, costing and price from the RFP, so that I only adjust and confirm before approvals.",
    "P06, P07, P08, P09, P18, P46, P47, P48",
    [
        ("02.1", "Scope, estimates, costing and price", "Main", [
            ("PM", "Open the Costing work. Review station 1 Scope.",
             "The station row shows the 9 stations: Scope, Estimates, Costing, Price & billing split, Approvals, Bid outcome, SOW, SOW review, Client signs. Scope is already drafted by Tola."),
            ("PM", "Remove one scope item with the × and then click Put back.",
             "The item is struck through with Put back. Put back restores it."),
            ("PM", "Confirm the scope and go to Estimates.",
             "Tola's estimate lists each role with people, days and cost. A summary panel on the right updates as values change."),
            ("PM", "Change the number of people or days on one role using − / +.",
             "The line total and the summary update immediately. The line shows 'Changed · was …'."),
            ("Team leads (Engineering, Security)", "Each lead reviews and confirms their effort rows.",
             "Each team's confirmation is recorded with name and time. The PM can see which teams have confirmed."),
            ("PM", "Confirm the estimate, then review Costing (running costs and contingency).",
             "Team cost, running costs and contingency add up to total cost. Values not provided by PSL show 'PSL to confirm', never zero."),
            ("PM", "On Price & billing split, pick a price option and edit the billing steps.",
             "The price options come from the configured costing rule. The billing split must total 100% before it can be confirmed."),
        ]),
        ("02.2", "Approvals in order", "Main", [
            ("PM", "Send the costing for approval.",
             "Approvals shows each approver in order with their state (Done / Your turn / Waiting)."),
            ("PMO Lead", "Open the approval, read what changed from Tola's version and approve.",
             "The approver sees a read-only summary: price, billing split, total cost, margin, team days, and the PM's changes. Approval is recorded with name and time."),
            ("Finance / CEO", "Each remaining approver approves.",
             "Approvals moves to Done only when every required approver has approved."),
        ]),
        ("02.3", "Approver returns the costing", "Exception", [
            ("PMO Lead", "Click Return with a note, e.g. 'Reduce contingency'.",
             "The work goes back to the PM with the note shown. Earlier approvals are not counted as final for the changed version."),
            ("PM", "Make the change and resubmit.",
             "The approvers see the new version and what changed since their last view."),
        ]),
        ("02.4", "Bid outcome", "Main", [
            ("PM", "On Bid outcome, record that the bid was won.",
             "The outcome is recorded. The line moves on to the SOW station."),
            ("PM", "(Separate test bid) record that the bid was lost and enter the lessons.",
             "The bid is archived with the reason and lessons. No project is created."),
        ]),
        ("02.5", "Approver clicks back through the stations", "Main", [
            ("PMO Lead", "Click each earlier station in the station row.",
             "Each completed station opens read-only and shows what was decided and by whom."),
        ]),
    ])

feature(
    "UAT-03", "SOW, review and client signature",
    "As a PM, I want Tola to draft the SOW from the approved costing and record the client's response, so that the signed baseline reaches the project and Finance.",
    "P01, P10, P12, P19, P20",
    [
        ("03.1", "Draft, review and sign the SOW", "Main", [
            ("PM", "Open the SOW station.",
             "Tola has drafted the SOW from the approved template using the approved price, billing split and timeline. Sections can be edited in place."),
            ("PM", "Send the SOW for review.",
             "SOW review opens for the PMO Lead. The SOW cannot be shared with the client until the required approvals are complete."),
            ("PMO Lead", "Open SOW review, click Download PDF and approve.",
             "The PDF matches the SOW on screen. The approval is recorded."),
            ("PM", "On Client signs, choose Signed and enter signer's name, title, date and upload the signed SOW.",
             "The signed copy is stored as outside proof. The project is created from the signed SOW and the signed baseline (price and billing stages) is handed to Finance."),
        ]),
        ("03.2", "Client asks for changes", "Exception", [
            ("PM", "On Client signs, choose Asked for changes and enter the client's notes.",
             "The SOW goes back to Tola with the client's notes. A new version is drafted and goes through review again."),
        ]),
        ("03.3", "Client declines", "Exception", [
            ("PM", "Choose Declined and give the reason.",
             "The work closes with the reason recorded. No project or Finance hand-off is created."),
        ]),
    ])

feature(
    "UAT-04", "Engagement (register the project)",
    "As a PM, I want the project registered from the signed SOW with the right client, contact and PM, so that Planning can start with the correct details.",
    "P03, P16",
    [
        ("04.1", "Register the project", "Main", [
            ("PM", "Open Engagement for the signed project.",
             "Station 1 Project details shows Tola's values from the signed SOW: name, client, primary contact, dates, value and suggested project ID."),
            ("PM", "Pick the client contact from the list, or add a new contact inline. Confirm.",
             "The contact is saved against the client. The details are recorded."),
            ("PMO Lead", "If no PM is named, open Assign the PM and choose one.",
             "The PM is assigned. If the PM was already named, the station shows 'already named: skipped'."),
            ("PM", "View station 3.",
             "The project shows as Registered with a hand-off receipt. Planning starts and appears in My work."),
        ]),
        ("04.2", "Value missing", "Exception", [
            ("PM", "Open Engagement for a project whose SOW value was not found.",
             "The value shows as not recorded / to confirm, never zero. The PM can enter it before confirming."),
        ]),
    ])

feature(
    "UAT-05", "Planning",
    "As a PM, I want Tola to draft the plan, milestones and billing stages from the costing, so that I can agree a baseline with the client quickly.",
    "P25, P26, P63",
    [
        ("05.1", "Draft and agree the plan", "Main", [
            ("PM", "Open Planning, station 1 Plan.",
             "Tola has drafted phases and milestones from the estimate. Billing stages are linked to the SOW split. A summary shows total weeks, go-live date and stages vs SOW."),
            ("PM", "Change a phase length with − / + and move a milestone date.",
             "The go-live date and summary update straight away."),
            ("PM", "On Baseline agreed, record that the client agreed, who signed, and upload the client's email or signature.",
             "The baseline is recorded. Proof is only asked for because it came from the client."),
            ("PM", "Complete Hand off to delivery.",
             "A receipt shows delivery work has been created. Milestones appear on the project."),
        ]),
        ("05.2", "Billing stages do not match the SOW", "Exception", [
            ("PM", "Change a billing stage so the stages no longer match the signed SOW.",
             "The summary flags the mismatch and the plan cannot be confirmed until it is fixed or explained."),
        ]),
    ])

feature(
    "UAT-06", "Complete a milestone and notify Finance",
    "As a PM, I want to mark a milestone complete so that Finance is told and can invoice the right billing stage.",
    "P34, P12 (hand-off), F34",
    [
        ("06.1", "Complete a billable milestone", "Main", [
            ("PM", "On the project, mark a milestone that has a billing stage as complete.",
             "The milestone shows Complete with the PM's name and time."),
            ("Finance Lead", "Open My work.",
             "A Finance hand-off for that milestone appears, showing the billing stage and amount from the signed SOW."),
        ]),
        ("06.2", "Milestone with no billing stage", "Exception", [
            ("PM", "Complete a milestone that has no billing stage.",
             "The milestone is completed. No invoice hand-off is created for Finance."),
        ]),
        ("06.3", "No permission", "Exception", [
            ("Team member", "Try to complete a milestone on a project you are not assigned to.",
             "The action is refused with a plain message and a link to who can do it."),
        ]),
    ])

feature(
    "UAT-07", "Log and manage an issue",
    "As a PM, I want to log an issue in one sentence and have Tola fill the details, so that every issue has an owner, severity and next action.",
    "P50, P54",
    [
        ("07.1", "Log, own and close an issue", "Main", [
            ("PM", "Start Log an issue and type or paste one sentence describing it.",
             "Tola fills title, severity, area and suggested owner, each with Why?."),
            ("PM", "Change the owner and confirm.",
             "The issue gets a reference (e.g. ISS-001) and is sent to the owner."),
            ("Issue owner", "Acknowledge, enter findings and a fix date.",
             "The acknowledgement, findings and fix date are recorded with timestamps."),
            ("PM", "Check the fix and close the issue.",
             "The issue shows Closed · verified, with the full history kept."),
        ]),
        ("07.2", "Issue from a client email", "Main", [
            ("PM", "Upload or paste a client email describing a problem.",
             "Tola reads the email and drafts the issue in the same way."),
        ]),
        ("07.3", "Not resolved", "Exception", [
            ("PM", "At Close, record that the issue is not resolved.",
             "The issue goes back to the owner with the PM's note. It stays open."),
        ]),
    ])

feature(
    "UAT-08", "Change request",
    "As a PM, I want to log a client's change request and collect each team's impact in one place, so that cost and timeline changes are approved before work starts.",
    "P08, P56, P57, P58, P59, P60",
    [
        ("08.1", "Change from request to close", "Main", [
            ("PM", "Start Request a change and paste or upload the client's request.",
             "Tola drafts the change: module, what changes and category (Standard / Normal / Emergency)."),
            ("Team leads (Engineering, QA, Infra, Security)", "On Impact, each lead adjusts their effort days and the cost / timeline / client toggles, then confirms their row.",
             "The summary shows total days, whether it adds cost and whether go-live moves. Each team's confirmation is recorded."),
            ("PM or PMO Lead", "On Decide, approve the change.",
             "One decision covers all roles. The decision is recorded with name and time."),
            ("PMO Lead", "If cost changes, open Authorise.",
             "It shows the re-pricing needed. Where PSL's re-pricing rule is not set it shows 'PSL to confirm how this is re-priced'."),
            ("PM / PMO Lead", "Review Tola's change notice and send it.",
             "The change notice is recorded as sent."),
            ("PM", "Record execution and go-live evidence, then close with signatures.",
             "The change shows Closed. The plan is updated if timeline changed."),
        ]),
        ("08.2", "Change returned", "Exception", [
            ("PMO Lead", "On Decide, click Return with a note.",
             "The change goes back to the PM with the note. No work starts."),
        ]),
    ])

feature(
    "UAT-09", "Meeting minutes",
    "As a PM, I want Tola to turn a meeting transcript into decisions, actions and draft minutes, so that minutes go out quickly with owners and dates.",
    "P40, P43",
    [
        ("09.1", "Transcript to sent minutes", "Main", [
            ("PM", "Start Minutes and upload the transcript or notes. Mark who attended.",
             "A 'Tola is working' state shows reading progress. Attendance marked here carries to the next station."),
            ("PM", "Review Decisions & actions.",
             "Each action has an owner (PSL staff or client attendee) and due date, with a transcript quote under Why?. The summary shows actions by owner and the client-owned count."),
            ("PM", "Edit one action, remove one with ×, then confirm.",
             "Changes are kept. The removed action is struck through with Put back."),
            ("PM", "Edit Tola's draft minutes and send for review.",
             "The draft is saved and goes to the PMO Lead."),
            ("PMO Lead", "Review and approve (or Return with a note).",
             "On approve, the PM can record the send. On return, the note shows to the PM."),
            ("PM", "Record that the minutes were sent.",
             "Minutes show Sent. Actions appear on the project's Actions list with owners and due dates."),
        ]),
        ("09.2", "Client sent the actions", "Exception", [
            ("PM", "Choose 'The client sent the actions' instead of uploading a transcript.",
             "The PM can enter or paste the client's actions and continue from Decisions & actions."),
        ]),
    ])

feature(
    "UAT-10", "Escalation",
    "As a PM, I want Tola to gather evidence for a blocker and draft the escalation, so that the PMO Lead can decide and the right people are told.",
    "P44",
    [
        ("10.1", "Escalate a blocker", "Main", [
            ("PM", "Start an escalation (or from an open issue) and state the problem.",
             "Tola gathers the evidence: late milestones, open issues, client silence, and pre-writes the reason."),
            ("PM or PMO Lead", "On Decide to escalate, choose who to escalate to and the urgency.",
             "The decision is recorded. The PM of the project is shown correctly in the header."),
            ("PM", "Edit Tola's drafted communication and send for review.",
             "The draft goes to review."),
            ("PMO Lead", "Approve, then the PM sends and confirms received.",
             "The escalation shows Sent and Received with times."),
        ]),
        ("10.2", "Decide not to escalate", "Exception", [
            ("PMO Lead", "On Decide, choose not to escalate with a reason.",
             "The work closes with the reason. Nothing is sent."),
        ]),
    ])

feature(
    "UAT-11", "Weekly client status report",
    "As a PM, I want Tola to write the weekly update from the week's records, so that I only set the RAG status and adjust the wording.",
    "P41, P53",
    [
        ("11.1", "Weekly report to client", "Main", [
            ("PM", "Start the weekly report for a project.",
             "Station 1 shows the week's records Tola collected: milestones moved, issues, changes and risks."),
            ("PM", "On The update, set RAG per area and edit the wording.",
             "The overall RAG in the summary updates as each area changes."),
            ("PMO Lead", "Review, Download PDF and approve (or Return).",
             "The PDF matches the screen. Approval is recorded; a return sends the note to the PM."),
            ("PM", "Send to the client.",
             "The report is recorded as sent with the time and recipients."),
        ]),
    ])

feature(
    "UAT-12", "Leadership / monthly executive report",
    "As the PMO Lead, I want Tola to gather status across all projects into a draft report, so that the CEO gets a reviewed monthly view.",
    "P04, P42",
    [
        ("12.1", "Monthly report", "Main", [
            ("PMO Lead", "Start the leadership report and pick the period.",
             "Tola gathers RAG per project, money in and risks across the projects the PMO Lead can see, with the date the figures were taken."),
            ("PMO Lead", "Edit the draft and send for review.",
             "The draft goes to the CEO."),
            ("CEO", "Review and approve.",
             "The report can be published to recipients and is recorded as published."),
        ]),
    ])

feature(
    "UAT-13", "Emergency production fix",
    "As a PM, I want an emergency fix to be pre-authorised and then reviewed afterwards, so that urgent work is controlled and recorded.",
    "P55, P61, P62",
    [
        ("13.1", "Emergency fix", "Main", [
            ("PM", "Start Emergency production fix and describe the incident.",
             "Tola investigates and summarises what happened."),
            ("CTO", "Pre-authorise the fix.",
             "The pre-authorisation is recorded with name and time before the outcome can be entered."),
            ("PM", "Record the fix outcome.",
             "The outcome is recorded. The emergency change is logged within the required time."),
            ("PMO Lead", "Make the retrospective decision.",
             "The decision is recorded."),
            ("PM / PMO Lead", "Review and publish Tola's report.",
             "The report is published."),
        ]),
    ])

feature(
    "UAT-14", "Release readiness",
    "As a PM, I want Tola to check design, test and UAT evidence against the plan, so that the PMO Lead can decide Go / No-Go with the gaps visible.",
    "P22, P23, P24, P29, P30, P31, P32",
    [
        ("14.1", "Ready to release", "Main", [
            ("PM", "Open Release readiness.",
             "A checklist shows design sign-off, technical design, test strategy, QA exit, UAT approvals and deployment approval, each with what is missing and who owns it."),
            ("PMO Lead", "Make the readiness decision.",
             "The decision is recorded. Go is only possible when required items are present."),
            ("PM", "Record the release.",
             "The release is recorded with the date."),
        ]),
        ("14.2", "Evidence missing", "Exception", [
            ("PMO Lead", "Try to decide Go with UAT sign-off missing.",
             "The missing item is shown with its owner. The release cannot be recorded as ready."),
        ]),
    ])

feature(
    "UAT-15", "Go-live acceptance",
    "As a PM, I want Tola to draft the go-live acceptance document, so that the client signs off business acceptance after release.",
    "P33",
    [
        ("15.1", "Go-live sign-off", "Main", [
            ("PM", "Open Go-live acceptance and review Tola's draft.",
             "The document is drafted from the project's records and can be edited."),
            ("PMO Lead", "Review and approve.", "Approval is recorded."),
            ("PM", "Send to the client, then record signatures (PM and client) and upload the client's signed copy.",
             "Go-live shows signed. The client's signature is stored as outside proof."),
        ]),
    ])

feature(
    "UAT-16", "Hypercare",
    "As a PM, I want to record stability readings and get Tola's verdict against the criteria, so that we know when hypercare can end.",
    "P35",
    [
        ("16.1", "Evaluate hypercare", "Main", [
            ("PM", "Enter Engineering error counts and Infra availability (or let Tola read them).",
             "The readings are recorded."),
            ("PM", "Review Tola's verdict and confirm.",
             "The verdict compares readings to the configured criteria. If criteria are not set by PSL it says 'PSL to confirm'."),
        ]),
    ])

feature(
    "UAT-17", "Support handover",
    "As a PM, I want Tola to prepare the handover pack so that Support receives runbooks, contacts and open issues.",
    "P37",
    [
        ("17.1", "Hand over to support", "Main", [
            ("PM", "Open the handover pack drafted by Tola and edit it.",
             "The pack lists runbooks, contacts and open issues from the project."),
            ("PMO Lead", "Review and approve.", "Approval is recorded."),
            ("PM", "Send to Support.", "Recorded as sent."),
            ("Support lead", "Acknowledge the handover.", "Acknowledgement is recorded with name and time."),
        ]),
    ])

feature(
    "UAT-18", "Project archive",
    "As a PM, I want Tola to list every project artifact so that the archive is complete and missing items are visible.",
    "P36, P52",
    [
        ("18.1", "Archive the project", "Main", [
            ("PM", "Open Inventory.",
             "Tola lists every document found, with Keep / Remove toggles. Missing items are flagged."),
            ("PM", "Confirm the archive.",
             "The storage rule is shown and the archive is recorded."),
        ]),
    ])

feature(
    "UAT-19", "Project closure",
    "As the PMO Lead, I want a closure report with delivery and money confirmed by Finance, so that the project is closed with a clear record.",
    "P38, P39",
    [
        ("19.1", "Close the project", "Main", [
            ("PM", "Open the closure report drafted by Tola.",
             "It shows delivered vs SOW, money billed and received, and lessons."),
            ("Finance Lead", "Confirm the money figures.",
             "Finance's confirmation is recorded. Unknown amounts are shown as unknown, not zero."),
            ("PMO Lead", "Make the closure decision.",
             "The project shows Closed."),
        ]),
        ("19.2", "Money still owed", "Exception", [
            ("Finance Lead", "Open closure on a project with an unpaid invoice.",
             "The amount still owed is shown. Closure does not erase the debt."),
        ]),
    ])

feature(
    "UAT-20", "Roles, access and dashboards",
    "As PSL, we want each person to see and act only on their own work, so that approvals stay with the right people.",
    "P02, P05",
    [
        ("20.1", "What each role sees", "Main", [
            ("PM", "Sign in and open My work and Projects.",
             "Only the PM's assigned projects and work are shown."),
            ("PMO Lead", "Sign in and open My work and Overview.",
             "The PMO Lead sees the projects of their team, items waiting for their decision and unassigned bids."),
            ("CEO", "Sign in and open Overview.",
             "The CEO sees all lines across the company, with the time the figures were taken."),
        ]),
        ("20.2", "Approval by the wrong person", "Exception", [
            ("PM", "Try to approve a step that needs the PMO Lead or CEO.",
             "No approve button is offered, or the action is refused with a plain message naming who can do it."),
        ]),
    ])

ROLES = [
    ("PM (Project Manager)", "Runs the lines for their projects; confirms Tola's work."),
    ("PMO Lead (Head of PMO)", "Assigns PMs, reviews and approves documents and decisions."),
    ("Finance Lead", "Approves costing where required; receives milestone hand-offs; confirms closure figures."),
    ("CTO", "Pre-authorises emergency fixes."),
    ("CEO", "Final costing approval; reviews leadership report; sees all lines."),
    ("Team leads", "Engineering, QA, Infra and Security confirm their effort and impact rows."),
]

NOT_SEPARATE = [
    ("P11", "Governed templates and repository", "Covered inside UAT-03 (SOW template) and UAT-11 / UAT-14 documents."),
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
rm.set(2, 1, "Version 1.0 · 14 December 2026 · Draft for the PMO team", 0)
r = 4
rows = [
    ("Purpose", "These scripts let the PMO team check that each PMO feature works as agreed. Each feature has a user story, test scenarios (the normal path and the main exceptions) and, for every step, what you do and what the system should do."),
    ("Who is Tola", "Tola is the assistant inside PSL Factory. Tola reads documents and drafts the work; a person always reviews, changes and confirms it. Approvals are only ever made by the named people."),
    ("How to use", "1. Sign in with the test account for the role named in the step.\n2. Follow 'What the tester does'.\n3. Compare what you see with 'What the system should do'.\n4. Fill in the yellow columns: Actual result, Pass / Fail, Tester, Date, Comments.\n5. If a step fails, write what you saw and add a screenshot reference in Comments."),
    ("Columns to fill in", "Only the yellow cells on the 'UAT scripts' and 'Sign-off' sheets. Everything else is fixed. The Sign-off counts update on their own."),
    ("Pass / Fail values", "Pass · Fail · Blocked (could not run the step) · N/A (does not apply)."),
    ("Test data", "Use sample projects only, not live client data. Suggested story: Harbourline Fleet Tracker for Harbourline Fresh Foods Ltd (sample), bid HFF-RFP-2026-014."),
    ("Values PSL has not set", "Where PSL has not yet confirmed a business value (a rate, a rule or a threshold), the system shows 'PSL to confirm' instead of a number. This is expected and is not a defect."),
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
    ("Step", "UAT-07 · 07.1 · step 2 · PM: Change the owner and confirm."),
    ("Actual result", "Issue ISS-004 created and sent to the Infrastructure lead."),
    ("Pass / Fail", "Pass"),
    ("Tester · Date", "A. Tester · 16 Dec 2026"),
    ("Comments", "Owner list took about 3 seconds to load."),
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
