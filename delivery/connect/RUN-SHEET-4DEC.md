# PSL Factory live demo: run sheet for 4 December

One story, from a bid arriving to a project closing, then Finance and payroll. The app is at **http://localhost:3002**. It runs on the real backend (port 8040) and the demo database `psl_demo6`. Everything is synthetic.

This sheet extends `DEMO-SCRIPT.md` (same people, same projects). Passwords are on the sign-in sheet (`.runtime/demo-people-v6.txt`; open it yourself). Switch person with **Sign out** in the account menu.

How it was checked (3 December): every "live" step below was driven on a throwaway copy of `psl_demo6` through the same API calls the screens make. It was **not** clicked through in the browser. Do one click-through rehearsal on the day. Nothing was written to `psl_demo6`.

## Before you start (morning of 4 December)

1. **Quiet laptop.** Stop builds and agents.
2. **Refresh the demo data (2 minutes, repeatable).** In the backend folder, with the demo database:
   `cd /Users/Hunchoo/psl-factory-worktrees/be-real` then run `manage.py seed_demo_lines` with the same database settings the backend uses (`PGDATABASE=psl_demo6 PGUSER=psl PGHOST=127.0.0.1 PGPORT=55433 PSL_ENV=development`, the venv python). Planning and payroll source files only count for a day, so this keeps them fresh. On the copy it ran clean and changed nothing, because the data was still fresh.
3. **Start the factory worker.** Nothing runs it today. Without it, a started line sits at "Ready to continue". Leave this running in a Terminal tab:
   `cd /Users/Hunchoo/psl-factory-worktrees/be-real; while true; do PGDATABASE=psl_demo6 PGUSER=psl PGHOST=127.0.0.1 PGPORT=55433 PSL_ENV=development /Users/Hunchoo/psl-factory/.venv/bin/python manage.py work_factory_progress --limit 10; sleep 5; done`
   Each step waits up to 45 seconds, so a line takes 20 to 90 seconds to move. Talk while it runs.
4. **Prepare the weekly report (stage 7).** Run once, before the audience arrives. The script is `prep-weekly-report-4dec.py` in this folder (the command is at the top of the file). It makes Tunde start Kora's weekly report and leaves it at "Awaiting PMO Lead review". The on-screen "Start report" cannot pick a template yet and stops at "Report template needed", so do not start it on screen. Expected last line: `-> Waiting | Await current exact PMO Lead review`.
5. **Internet on.** "Log a received bid" uploads the RFP file to the private storage online. No internet means no live bid (use the fallback in stage 2).
6. **Files.** The sample RFP is `delivery/connect/demo-files/sample-rfp-ibadan-dairies.pdf` (made for this demo).
7. **One go only.** Each action can be done once on this database. Do not rehearse on `psl_demo6`. If you want a rehearsal, ask for a new demo database (about 20 minutes).

## Sign-in plan (fewest switches)

Story order is below. If you want fewer switches, take the stages by person:
- **Kemi:** 2, 3, 4, 5, 6, 7, 9, 10, 13
- **Tunde:** 1, 8, 11
- **Ada:** 12, 14
- **Ngozi:** 15 (look)
- **Folake:** 15 (start), 16

## At a glance

| # | Stage | Who | Project | Live or existing | Clean? |
|---|---|---|---|---|---|
| 1 | Setup glance | Tunde | Lagoon | Existing, read-only | Roles and Rules only |
| 2 | Log a received bid | Kemi | new bid | **Live** | Yes, up to "RFP logged." |
| 3 | RFP response and outcome | Kemi | Lagoon | Existing | Yes |
| 4 | Engagement | Kemi | Lagoon | Existing | Yes |
| 5 | Costing and signed SOW | Kemi | Lagoon (Kora for a stop) | Existing | Yes |
| 6 | Planning and milestones | Kemi | Lagoon | Existing | Yes, show only |
| 7 | Weekly client report | Kemi (Tunde drafted) | Kora | **Live** | Yes, after prep |
| 8 | Issues, minutes, change, escalation, emergency | Tunde | Lagoon + others | **Live** (issue) + existing | Issue yes; rest show only |
| 9 | Leadership report | Kemi | PSL leadership | Existing | **Skip** (nothing to review) |
| 10 | Release, client testing, go-live | Kemi | Lagoon, Delta, Ikeja | Existing | Show only, do not press |
| 11 | Hypercare | Tunde | Surulere Pay | Existing | Show only |
| 12 | Invoice from a milestone, review, issue | Ada | Lagoon | **Live** start, then existing | Start yes; review and issue **no** |
| 13 | Handover, archive, closure | Kemi, Chinedu | Yaba, Lekki, Apapa, Mushin | Existing | Show only |
| 14 | Finance month-end lines | Ada | "PSL Finance ·" | Existing | Yes, BU totals **skip** |
| 15 | Payroll | Folake starts, Ngozi looks | PSL HR · payroll run, January | **Live** start | Start yes; review **no** |
| 16 | CEO view | Folake | all | Existing | Thin, see notes |

---

## 1. Setup glance (Tunde, existing)

- **Sign in as Tunde.** Not Kemi or Folake: their Setup is empty on this database.
- **Click:** **Setup** in the top bar. Pick **Lagoon Health · patient app**.
- **Show:** **Rules** (10 business rules, read-only) and **Roles** (6 roles). Say: "This is where PSL's rules and roles live. The agents and the screens read them. Nobody edits them from here today."
- **Do not open:** Staff (empty for every demo person), Costing rule (placeholder), Delegation.
- **Audience sees:** a plain list of rules and who holds which role.
- **If it stops:** skip to stage 2. Say "rules live in Setup" and move on.

## 2. Log a received bid (Kemi, LIVE)

- **Sign in as Kemi.**
- **Click:** top bar **Start work**, then **Log a received bid**. The panel is titled "START WORK · PRE-SALE".
- **Fill in:**
  - **Log this bid under:** hidden when there is one PSL organisation (there is).
  - **RFP reference:** `IBD-RFP-2026-014`. It cannot be changed later.
  - **RFP document:** the sample PDF above (Word or PDF, up to 5 MB).
  - **Received:** today, a time that has already passed. A future time is refused.
  - **Submission deadline:** Stated, **Deadline** 20 December 2026, 17:00.
  - **Submission method:** Email. **Submit to:** `bids@ibadandairies.test`.
  - **Client name as written in the RFP:** `Ibadan Dairies`. Tick the confirmation box under it.
  - **Note:** optional.
- **Press:** **Log RFP**. Wait for **"RFP logged."**
- **Audience sees:** the receipt (reference, received time, deadline, client name, the file). The new bid is in **Projects** as "Bid IBD-RFP-2026-014".
- **Checked:** 200 with a receipt. The receipt shows the client name, method, address and file.
- **Do not press "Assign PM".** It refuses today: "D05.role_principal_assignments: MISSING". The two existing demo bids (Bid DEMO-RFP-0113, Bid REF-839-22) have the same gap. Say: "Next, the PMO Lead picks the project manager." and move on.
- **If it stops** (no internet, or an error): open **Projects** and show **Bid DEMO-RFP-0113** as the already-logged example.

### 2b. Take a new bid forward (Kemi, then Tunde, LIVE): Bid IKL-RFP-2026-01, Ikoyi Logistics

This bid was logged and set up last night so it can move forward live. Use it, not the one you just logged.
- **Sign in as Kemi.** Open the **unassigned bids** list. Find **Bid IKL-RFP-2026-01** and press **Assign PM**.
  - Choose **Tunde Bello**, role **PMO Lead**, pick the "Rfp intake" record as proof, add a short reason, press **Assign PM**.
  - **Say:** "The PMO Lead picks the accountable project manager."
- **Sign in as Tunde.** **Start work**, **Prepare an RFP response**, project **Bid IKL-RFP-2026-01**.
  - Pick: response document "rfp response", Public commercial terms, Lessons, and Requirements / Plan / Costing.
  - Add one requirement row: key `R1`, source "requirements", a one-line response, **Addressed**.
  - Press **Start response**. In under a minute it moves to "Waiting for the prescribed response and commercial decisions".
  - **Say:** "Tola drafted the response; now named people decide."
- **Stop here.** The PMO Lead's review of the response has no screen yet. Continue the story on Lagoon (stages 3 to 6).

## 3. RFP response and outcome (Kemi, existing)

- **Click:** **Projects**, then **Lagoon Health · patient app**. The **Journey** tab lists its work.
- **Open:** "RFP response and project handoff" (**Verified**). Show the stations: intake, agent and team work, human decision, delivery, verified result.
- **Audience sees:** an RFP answered by agents, decided by named people, and verified.
- **Same on:** Delta Foods (verified), Kora Logistics (verified).
- **Not verified:** the outcome page (`/work/<id>/outcome`). Do not press it.
- **If it stops:** use Delta Foods.

## 4. Engagement (Kemi, existing)

- **On Lagoon:** open "Engagement identity and planning handoff" (**Verified**, reference PSL-DEMO-LAGOON).
- **Audience sees:** the project is registered, with **Tunde Bello** as manager (shown at the top of the Journey tab).
- **If asked about the line "needs current-source review":** it only means a source changed after sign-off. No action.
- **If it stops:** use Delta (manager Chinedu Okeke).

## 5. Costing and signed SOW (Kemi, existing)

- **On Lagoon:** open "Costing and commercial submission" (**Verified**). Then the **Money** tab.
- **Audience sees:** three stages with amounts in NGN: Signed agreement 3,000,000; User acceptance testing 4,250,000; Completion 2,750,000. The signed agreement shows its source ("recorded signature 7"). Say: "Planning and costing come before the signed SOW."
- **Show a stop (optional):** **Kora Logistics** costing is **Waiting** for costing decisions. Say: "The costing rule is a placeholder until PSL gives it." Do not press its decisions.
- **If it stops:** stay on the Money tab.

## 6. Planning and milestones (Kemi, existing)

- **On Lagoon:** open "Planning and delivery handoff" (**Verified**), then the **Milestones** tab.
- **Audience sees:** three recorded milestones: Kick-off, UAT sign-off, Go-live (all recorded by Kemi).
- **Do not press** any milestone completion. It was not verified.
- **Kora's planning** (Ready to continue, Tunde) is a "work in progress" example.
- **If it stops:** stay on the Milestones tab.

## 7. Weekly client report (LIVE: Tunde drafted, Kemi approves)

- **Before:** prep step 4 done. Optional: show it as **Tunde** first. **My work** lists "Reviewed weekly client report" for Kora as Waiting. Say: "Tola, the agent, drafted it from the project records."
- **Sign in as Kemi.** Open **My work**. Find **Reviewed weekly client report** (Kora Logistics), "Awaiting PMO Lead review". Open it.
- **Show:** the report in seven parts (summary, scope, status, risks, timeline, dependencies, next steps) and the agent's notes: "Check these unsupported claims before approval". Say: "Where the records do not say, the report says Unknown."
- **Press:** **Approve and send**. The page shows it waiting for delivery.
- **Wait** for the worker (20 to 90 seconds). Refresh the page.
- **Audience sees:** the stations move to delivery and receipt, then **Verified**.
- **Checked:** draft, review, delivery and verification all ran to **Verified** in about 25 seconds with the worker loop.
- **Do not use:** Lagoon's own weekly report (work 15, stuck: "source inventory changed") or Apapa's (stops at "Report template needed").
- **If it stops** (stays "Waiting" after two minutes): check the worker Terminal tab is running. Still stuck: show Delta Foods' report instead (needs prep run on Delta; the script has the project name on one line to change).

## 8. Issues, minutes, change, escalation, emergency (Tunde, one LIVE)

- **Sign in as Tunde.**
- **Live: record an issue.** Open **Lagoon Health · patient app**, tab **Registers**, button **Record an issue**.
  - **Reference:** `ISS-0240`. **Title:** `Slow booking confirmation on the patient app`. **Kind:** `Defect`.
  - **Owner:** Tunde Bello. **Next action:** `Engineering to check the booking queue.`
  - **Evidence:** pick the one named "incident · version 1" (no. 155). **Severity:** High. **Note:** optional.
  - **Press:** **Record issue**.
  - **Audience sees:** the new issue in the register beside **ISS-0233** (Login fails on older Android phones, owner Tunde, Open).
  - **Checked:** 201 and the issue appears.
- **Existing, show only (do not press):**
  - **Minutes:** Gbagada Foods. Tunde can confirm two suggested items (a decision and a commitment). Confirming needs owners and dates, which was not verified.
  - **Change:** Epe Agro (Chinedu). The impact assessments from Engineering, QA and Infra are recorded. It waits for the prescribed decisions. No authorisation choice is offered yet.
  - **Escalation:** Oshodi Transit. At the decision stage. "Send for review" is not offered yet.
  - **Emergency:** Badagry Telecom. Three named approvals are needed (Incident Lead, Engineering Lead, CTO). Tunde can give the first only. The other two are not demo people. **Do not press**; the line would stop partway.
- **If it stops:** do the issue read-only: show ISS-0233's owner updates.

## 9. Leadership report (Kemi; LIVE is new as of last night, so try it, fallback below)

- **Fixed last night:** leadership reports now leave out payroll and BU totals projects, and Kemi can record the monthly review on the leader's behalf. On a copy, Kemi's Tuesday and monthly reports on **Kora Logistics** reached **Verified** (covering 33 projects, none of them payroll or BU).
- **Sign in as Kemi.** **Start work**, **Leadership report**, project **Kora Logistics · fleet tracker**, Tuesday report from current information. Wait for the worker, then review and approve.
- **Not clicked on screen yet:** this was checked through the API on a copy, not in the browser. Do one quiet try before the audience arrives only if you have a spare copy; otherwise do it live and use the fallback if it stops.
- **Fallback:** say one sentence ("Kemi gets a Tuesday and a monthly report across every project, never payroll or BU") and move on. Do not open the Badagry item (REF-77-44).

## 10. Release, client testing, go-live (Kemi, existing, do not press)

- **Release:** Lagoon "Delivery gates and release evidence" (Ready to continue, Tunde). Open it and show the release register, planning exit and client-testing sections. The same on Delta (Chinedu).
- **Go-live:** Ikeja Clinics, "Go-live acceptance" is in Kemi's **My work** as "Awaiting document review". Open it, show the go-live sections. **Do not press a verdict.** The go-live pages were not verified, and some decide buttons are held with a plain reason on screen.
- **Audience sees:** the gates, who must sign, and what is waiting.
- **If it stops:** go on to stage 11.

## 11. Hypercare (Tunde, existing)

- **Click:** Surulere Pay, "Release observations and hypercare" (Ready to continue).
- **Audience sees:** the stability criteria (errors 0 or fewer; availability 99% or more), owners Engineering and Infrastructure, and three ready checks (release, acceptance, stability).
- **Logging an observation** is in `DEMO-SCRIPT.md` but was not re-run. Do it only if the button shows.
- **If it stops:** read-only is enough.

## 12. Invoice from a completed milestone, then Finance review (Ada)

- **Sign in as Ada.** Start work. Say: "The completed Go-live milestone is worth 2,750,000 NGN."
- **Live start:** **Start work**, **Prepare an invoice** (the line "Invoice preparation and delivery").
  - **Project:** Lagoon Health · patient app. **Start from:** A completed milestone.
  - **Billing coverage:** "lagoon-patient-app, v2". **Milestone handoff:** "Go-live". **Reference:** any, such as `LAGOON-GOLIVE-INV`.
  - **Press:** **Start invoice**. Wait for the worker (15 to 60 seconds).
  - **Audience sees:** the line moves, then stops waiting for a second Finance person to review.
  - **Say:** "The rule is that Ada cannot approve her own invoice. A second Finance person must review it. The system stops there instead of guessing."
  - **If Kemi or Tunde starts it instead:** it shows **"With Finance to prepare"**. PMO starts the invoice; Finance prepares it.
- **The invoice document (PSL's own layout):** open the project, **Money** tab, click **View invoice …** under the invoice. It shows the Product Studio invoice: tranche table, subtotal, VAT @ 7.5%, boxed balance due, payment and company footer. Press **Download PDF** to save it.
  - **This is the "system creates an invoice" moment.** After Ada presses **Start invoice**, the system drafts invoice **LAGOON-GOLIVE-INV** for **₦2,750,000.00** within a minute or two (checked on a copy). Then open **Lagoon Health · patient app**, **Money** tab, **Completion** row, **View invoice LAGOON-GOLIVE-INV**.
  - **What it shows:** Bill to **Lagoon Health Limited, 12 Adeola Odeku Street, Victoria Island, Lagos** (demo address); total project amount **₦10,000,000.00**; tranche **27.5%**; subtotal and VAT @ 7.5% worked out from the amount; balance due **₦2,750,000.00**; due 12 Dec 2026.
  - **Shows "—" on purpose:** **Date issued** (a draft is not issued yet; issuing needs the second Finance reviewer) and **Service period** (a milestone invoice has none). **Say:** "It is a draft until Finance reviews and issues it."
  - **One go only:** each milestone can be invoiced once. Do not start it before the audience is watching.
- **Review and issue: NO clean path.** The review needs a second Finance person to be invited, join, and be assigned through the API. There is no screen for those steps (see `finance-reviewer-howto.md`). Even after the review, issuing waits for "Explicit obligation identity binding". **Skip the review decision and the issue.**
- **Show instead:** the existing **PSL Finance · invoice awaiting release**. It is **Awaiting Finance decision**, with the Finance reviews listed (one returned, one open) and nobody who can decide. Then **Finance, Payments** (address `/finance/payments`): an invoice already issued, "DEMO-SHORT-PAYMENT", part paid, with its reminder page.
- **If it stops:** skip the live start. Show the existing item and Payments only.

## 13. Handover, archive, closure (Chinedu and Kemi, existing)

- **Handover:** Yaba Learning, "Support and Operations handover" (Chinedu). The handover document is readable and a Support receipt is waiting to be acknowledged. Do not acknowledge.
- **Archive:** Lekki Retail, "Project artifact archive" (**Verified**). Show the evidence index.
- **Closure:** Apapa Freight, "Project closure". Kemi has it under **My work** as "Awaiting document review". Show the closure report and checklist. **Do not press Close or Return.** Those are held (Folake decides the close; the screen says why).
- **Also:** Mushin Bank has a handover and a closure both **Waiting** for the recipient's receipt. Use it as the "waiting on a person" example.
- **If it stops:** show Lekki Retail only.

## 14. Finance month-end lines (Ada, existing)

- **Click:** **My work** and **Overview** for the six Finance lines, then the address `/finance/month-end` (month 2026-12) for the month-end stations by workspace.
- **Open each:** cash forecast, fixed asset schedule, income schedule, management accounts (October), ledger source check. Each is "Ready to continue", with no decision waiting for Ada.
- **Say:** "Agents prepare; Finance reviews; money never moves on a guess."
- **Skip:** **BU totals**. The BU project opens, but there is no payroll input to calculate from, so the line was not exercised.
- **Do not press** any Finance decision. Several lines are held on a second Finance reviewer (stage 12).
- **If it stops:** stay on Payments from stage 12.

## 15. Payroll (Folake starts, Ngozi looks)

- **Sign in as Folake.** She is the demo's payroll starter.
- **Live start:** **Start work**, the payroll line ("Restricted payroll and BU staff-cost receipt").
  - **Project:** PSL HR · payroll run, January. **Request:** "staff-costs", period 2026-09, providers PAY-A and PAY-B (both files are accepted).
  - **HR snapshot:** the one offered. **Reference:** any, such as `payroll-sep-demo`.
  - **Press:** start. Wait for the worker.
  - **Audience sees:** the line stops at **Payroll inputs need review** ("Current exact payroll review required").
- **Sign in as Ngozi (HR Lead).** She sees the same item and its HR receipt. Amaka sees it too.
- **Say:** "Pay data is private. Only named people see it. Kemi and Ada cannot open it."
- **Review: NO clean path.** The reviewer is an automated stand-in, not a demo person. **Do not look for a Review button.**
- **Do not open** the older "Payroll run for the demo staff" item. It says "Source changed or expired".
- **If it stops** (the start is refused): show the payroll project list as Ngozi and say the run starts from here.

## 16. CEO view (Folake)

- **Honest picture:** Folake sees **all 39 projects** in **Projects**. Her **Overview**, **My work** and decisions are **empty**. No closure decision shows on screen. This is the thinnest stage.
- **What to show:** **Projects** (all of them). Open **Start work** and scroll the line list: she is offered **every line** (received bids, PMO, delivery, Finance, payroll). Say: "The CEO can start any line and sees every project."
- **Close the story here:** the payroll start (stage 15), then say: "Everything you saw is one flow. Requests become work, agents do the work, people decide, and only checked results count as done."
- **If it stops:** end on Kemi's **Projects** list instead.

---

## Quick fixes during the demo

| Problem | Do this |
|---|---|
| A started line stays "Ready to continue" | The worker Terminal tab is not running. Start it (Before you start, step 3). |
| A screen says "This record is unavailable" | You are signed in as the wrong person. Check the table above. |
| A button is greyed with a plain reason | It is held on purpose. Read the reason out loud and move on. |
| Page loads slowly | Stop other builds. Refresh once. |

## Skip list (no clean path)

- 9 Leadership report: nothing to review.
- 12 the Finance review and issue: needs a second Finance person and has no screen.
- 14 BU totals: no input to calculate from.
- 15 the payroll review: the reviewer is automated.
- 2 "Assign PM": a missing role setup refuses it.
- 10 and 13 the go-live and closure decisions, 8 the emergency, change and escalation decisions: not verified or incomplete. Show only.

## What was not checked

- **No browser click-through.** Labels come from the app source. Do one rehearsal pass on the day, before the audience.
- **The online file storage** was replaced in the check. A live upload needs the internet and the backend's saved settings.
- **Hypercare observation, minutes confirmation, milestone completion, go-live and closure reviews** were not run.
