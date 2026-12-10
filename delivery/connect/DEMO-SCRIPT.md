# PSL Factory live demo: how to run it (30 Nov)

The live app is at **http://localhost:3002**. It runs against the real backend (port 8040) and the fresh demo database `psl_demo6`. Your design-mock app on port 3000 is separate. Everything in this demo is synthetic.

## Before you start
- Stop any builds so the laptop is quiet (pages load faster).
- Sign-ins for every person are in `.runtime/demo-people-v6.txt` in the psl-factory folder. Open it yourself (`open -e .runtime/demo-people-v6.txt`). To switch role, use **Sign out** in the account menu (top right), then sign in as the next person.

## The people
| Person | Role | Where to look |
|---|---|---|
| **Kemi Adebayo** | PMO Lead | Projects (all), go-live and closure reviews, leadership reports, escalations, unassigned bids |
| **Tunde Bello** | PM | Lagoon, Kora, plus emergency change, escalation, minutes, hypercare, archive projects |
| **Chinedu Okeke** | PM | Delta, plus the change request and the Support handover |
| **Ada Okafor** | Finance Lead | Invoices, management accounts, fixed assets, income schedule, cash forecast, ledger source, payments and reminders |
| **Folake Bello** | CEO | All projects; holds the closure head decision |
| **Ngozi Adeyemi / Amaka Obi** | HR Lead / HR | Lagoon only (payroll is restricted to named readers, see gaps) |

## The projects
The four journey projects from the design version are still there: **Lagoon Health**, **Delta Foods**, **Kora Logistics** and **Sabi Market**. They run from RFP to SOW, then planning, costing, release and the weekly report.

Each production line also has its own small project at a realistic stage:

| Line | Project | Who acts |
|---|---|---|
| Go-live acceptance | Ikeja Clinics · booking portal | Kemi reviews |
| Hypercare | Surulere Pay | Tunde |
| Archive (done) | Lekki Retail | Tunde |
| Support handover | Yaba Learning | Chinedu |
| Closure | Apapa Freight | Kemi reviews, Folake decides |
| Change request | Epe Agro | Chinedu (assess and decide) |
| Emergency change | Badagry Telecom | Tunde |
| Escalation | Oshodi Transit | Tunde, then the PMO Lead |
| Meeting minutes | Gbagada Foods | Tunde |
| Leadership report (Tuesday and monthly) | PSL | Kemi |
| Invoice release, management accounts, fixed assets, income schedule, cash forecast, ledger source | "PSL Finance · …" | Ada |
| Client payment and reminder | an issued invoice with a short payment | Ada (Payments) |

## A ten-minute walk-through
1. **Kemi (PMO Lead).** Open **My work** to see what needs her. Then:
   - Open **Projects**. It shows 10 at a time; use **Show more** for the rest.
   - Open **Apapa Freight**, the closure checklist and report review.
   - Open **Ikeja Clinics**, the go-live acceptance and milestone.
   - Open a **leadership report** to review it.
2. **Tunde (PM).** Do these in turn:
   - Open **Badagry Telecom**, the emergency change line.
   - Open **Oshodi Transit**, the escalation, and send it for review.
   - Open **Surulere Pay**, where hypercare lets him log an observation.
   - Open **Lagoon Health**, where the Registers tab shows the issue with owner updates.
3. **Chinedu (PM).** Open **Epe Agro**, the change request: assess, decide, authorise. Then open **Yaba Learning**, the handover to Support.
4. **Ada (Finance Lead).** Open **My work**, then each Finance item:
   - management accounts
   - fixed assets
   - income schedule
   - cash forecast
   - ledger source
   - **Payments**, where she opens the payment reminder.
5. **Setup.** Kemi or Folake can show **Setup**, which covers rules, delegation, templates and staff accounts (read-only).
6. **Sign-in page.** "Forgot your password?" now opens the live reset flow.

## Known gaps (be ready if asked)
- **Payroll and BU totals** are built, but the demo people can't open them. They are restricted to named source readers and recipients. Showing them needs a payroll rule naming HR as readers, which is a PSL decision.
- **The Assistant** needs the OpenRouter key and model name.
- **Some decide buttons are held** with a plain reason where the backend doesn't yet serve an id they need. Examples are closure Close/Return, go-live reply corrections and payroll review verdicts. Each says why on screen.
- **Costing rule and real approvers** are placeholders until PSL supplies them (D-214).
- **One go only.** Each decision can be made once on this database. To rehearse and then demo fresh, ask for a new demo database (about 20 minutes).
