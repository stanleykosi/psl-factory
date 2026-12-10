# Note for the backend developer: a full demo seed for tomorrow's CEO demo

Hi Stanley. We're showing the connected frontend to the CEO tomorrow, from a laptop, against a local database seeded with your `seed_*` commands. The seeding is mostly done, but a few things stop the core journey from having real records. Could you help with these tonight?

1. **The weekly report stops at "Execution rules need review".** A `pmo-weekly-report/v1` started through `POST /api/v1/work` on a synthetic project needs an active `OPS.factory_reporting_execution` profile. It also needs a D11 storage/retention rule that lists the report template, and a human-authored `agent_private_report_content` item. Could a seed set these up for synthetic cases, for example with `synthetic_factory_v1` from `fixtures/factory-reporting.json`? Then a report can reach "Awaiting PMO Lead review", and the decision desk and My work have a real item. We didn't want to activate policy rows ourselves.
2. **Several seeds no longer run on the current code:**
   - `seed_documents_demo`, `seed_rfp_demo` and `seed_escalations_demo`: their client templates are missing the six required sections (executive_summary, scope, timeline, risks, dependencies, status).
   - `seed_delivery_demo`, `seed_commercial_demo` and `seed_emergency_demo`: "Capture a current separate SOW and PRD signature packet".
   - `complete_demo`: finds more than one case once other seeds have run, and also needs the signature packet.
   - `seed_finance_analysis_demo` and `seed_finance_performance_demo`: "Source unit unknown".
   - `seed_finance_corrections_demo`: "Explicit obligation identity binding required".
   - `seed_finance_forecast_demo`: "D05.decision_action_matrix has no active version".
   - `seed_standard_demo`: "Human role is not assigned".
3. **If possible, one command that builds a complete synthetic demo in order.** It would produce:
   - a project with a signed baseline, a completed milestone and an issued invoice, so Money and Milestones have rows;
   - one weekly report waiting for review;
   - one invoice decision on the decision desk.

Everything stays synthetic and local. No real policy, approvers or money.

## Also: nobody can mark a milestone complete on live (LB-2)
`POST /projects/{id}/milestones/completions` checks an explicit `milestone.complete` grant. No staff role carries that grant, the PMO Lead included. A per-case Grant counts only for users with no StaffMembership. So on live, no staff member gets `can_complete`, and the frontend's "Mark complete" stays hidden. Could the PMO Lead role (or whichever role PSL intends) map to `milestone.complete`? Details are under LB-2 in `delivery/connect/backend-questions.md` on the records branch.
