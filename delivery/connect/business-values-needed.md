# Business values PSL must supply (1 December 2026)

These lines stop at a business value or a named person that only PSL can give. The platform will not invent them. Each line continues on its own once the value is entered.

| # | Line | What PSL must give | Who decides | Where it goes in the platform |
|---|---|---|---|---|
| 1 | Hypercare (after go-live) | How long the stability period runs, and which measures show the system is stable (the hypercare criteria) | PMO Lead with the delivery PM | Setup → Rules → Delivery (hypercare criteria rule, `D11.hypercare_criteria_ref`) |
| 2 | Management accounts | The accounting execution rule: which steps the factory may carry out for the monthly accounts, and who signs each one | Finance Lead / CFO | Finance rules (`OPS.factory_accounting_execution`); no screen yet, so it is entered through the rules setup by an administrator |
| 3 | Business-unit (BU) totals | The BU split rules (which staff and costs belong to which unit, method, rounding) and the source the figures come from | Finance Lead | Setup → Rules → Finance (BU rules) |
| 4 | Income schedule | The structured schedule detail (amounts and dates per client contract). Today the demo holds it only as plain text | Finance Lead | Sent with the request, or as structured evidence on the project |
| 5 | Weekly client report | Which records each weekly report covers for its period (the record selection) | PMO Lead | Chosen on the report's start; the start form has no field for it yet |
| 6 | Support handover | Who may record client Support replies, and through which channels (email, WhatsApp, call) | PMO Lead with Support | Setup → Roles (role assignments, `D05.role_principal_assignments`) |
| 7 | Go-live on Lekki | A delivery Project Manager assigned to Lekki, so the client sign-off can be recorded | PMO Lead | Setup → Staff, or the project's team |
| 8 | Closure on Mushin | Who holds the closure roles (who prepares the PM report and who accepts closure) | PMO Lead | Setup → Roles (role assignments) |

## Not business values (being fixed in code now)
- The Finance Lead running the fixed-asset and income-schedule preparation (database permission check).
- The RFP refusal link and the "psl-demo" client label on received bids.
- Kemi's escalation decision missing from the demo seed.
