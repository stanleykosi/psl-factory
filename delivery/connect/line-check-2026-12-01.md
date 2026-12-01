# Line check, 1 December 2026

Which of the 26 factory lines can really be started and run in the demo data, as a demo person, through the real `/api/v1` endpoints.

- Backend: be-real, main at `ef10b194`.
- Database: `psl_verify1` only (a copy of the demo data). Work items 35 to 53 below were made by this check.
- Every write went through `/api/v1/...` as `Client.force_login`. Nothing was changed in code.
- After each start I ran these background steps in-process, 3 rounds:
  - `factory_progress.run_once`
  - `native_stations.enroll_next`
  - `specialist_coordination` / `specialist_memory` `run_once`
  - `upload_jobs` / `finance.document_review` `run_once`
  - `pmo.schedules.run_report_once`
- I did not run the assistant/LLM step. A state of "action needed: prepare/investigate" therefore means the next worker is the LLM, not that the line is broken.

## Short answer

| Result | Lines |
|---|---|
| Starts and runs to a verified output, or to a clean human wait | minutes (end to end, verified after one human confirmation), issues, hypercare (existing Surulere work), change (existing Epe work, waiting on people) |
| Starts, then waits only on the LLM step I did not run | weekly report, leadership report |
| Starts, then stops at "Execution rules need review" (no execution policy on that project) | escalation (new), change (new), release, go-live, handover, archive (new), pmo-finance, rfp-response (Sabi), hypercare (new project), schedules ("Worker authority needs review") |
| Cannot be started by any demo person (existing seeded work or source belongs to a no-login account, or no source exists) | ledger, ppe, forecast, accounts, bu, payroll, engagement, emergency, closure, received bid |
| Start refused by a backend bug | commercial (wrong id offered in the choice list) |

Folake (CEO), Ngozi (HR lead) and Amaka get no lines at all. They hold no grants. Ada gets six lines. Kemi gets 16.

## Who gets which line (`GET /api/v1/lines`)

- Tunde and Chinedu (PMs): 25 lines each, on their own PM projects only. That includes the Finance lines, which have no sources on those projects.
- Kemi: 16 lines, the PMO and delivery ones. Not offered: commercial, bu, payroll, and the six Finance lines (ledger, schedules, ppe, forecast, accounts, pmo-finance). On the PMO lines she sees all 24 projects.
- Ada: 6 lines, all on the PSL Finance projects: ledger, schedules, ppe, forecast, accounts, pmo-finance.
- Folake, Ngozi, Amaka, the placeholder engineering lead and the placeholder product owner: none.
- Received bid: no demo person. Only the setup account `psl-demo-setup` holds the tenant authority. Kemi gets 403.

## Per line

"Where it got to" is the state after the background steps.

| # | Line | Who can start, on which project/source | Start result | Where it got to | Blocker and class |
|---|---|---|---|---|---|
| 1 | pmo-issues/v1 | Tunde or Kemi on Lagoon (ISS-0233) or Oshodi. Chinedu has no open issue source. | ok, work 35 | verified: "Owner follow-up recorded. Review issue resolution." | None. The issue already had its follow-up from the seed, so nothing was left for the agent. |
| 2 | finance-ledger/v1 | Ada on "PSL Finance · ledger source check" (one source, one predecessor). Offered to the PMs too, with no sources. | 409 `idempotency_conflict`: "correct the existing incumbent reference work" | Existing work 32 is waiting: "Awaiting current supplied incumbent observation". | Demo data. The seed work belongs to the no-login `preparer-ledger`. The next human step is an independent reviewer (`ledger-independent-reviewer`, no login). |
| 3 | engagement/v1 | Tunde on Kora or Lagoon, Chinedu on Delta (the only captures). | 409 "use the existing engagement work and reviewed source recovery". A route start on Lekki gives 422 "Same-case engagement/assignment/registration source evidence required". | Existing works 2, 6 and 10 are verified but say "Engagement evidence needs review". | Demo data. No project without an engagement has an `engagement_source`, so a fresh run is not possible. |
| 4 | pmo-minutes/v1 | Tunde on Gbagada (notes, meeting STATUS-001, template). Kemi also sees the Tuesday and monthly projects. | First try: 422 "Selected meeting version does not match the requested meeting reference". With reference = `STATUS-001` it is ok, work 38. | waiting: "Confirm actual meeting record". I confirmed once as Tunde (`POST /work/38/minutes/confirmation`, 200) and ran the steps again. It ended verified: "Verify current repository minutes and selected outward receipts". | Works end to end for the internal audience. Frontend: the work reference has to equal the chosen meeting's reference, and nothing says so. The upload route (`/minutes/intake`) needs `PSL_UPLOAD_*` (S3), which is not set here, so it was not tested. |
| 5 | pmo-escalation/v1 | Tunde on Oshodi (request 2, which already has work 23). | 409 "correct the existing escalation work". I made a new request on Lagoon through `/escalation-register` (classify, then request). Start ok, work 39. | Work 39: setup_needed, "OPS.factory_escalation_execution: MISSING No activated component version". | Demo data: no execution policy on Lagoon. Role mismatch: on work 23, Kemi (PMO Lead) got 403 on `decide_client_action`, while Tunde (a PM) recorded the "PMO Lead" decision with 200. That looks like a grants error in the demo or a backend role check, and it needs a decision. |
| 6 | pmo-weekly-report/v1 | Tunde on Lagoon (template 7, narrative 159). Other projects lack a template or narrative. | ok, work 40 | action_needed: "Prepare the native client-safe weekly report". | The LLM step, which I did not run. Demo data: Kora has a template but no narrative, and the rest have neither. The scheduler also made work 36 for Kemi on Apapa: "Report template needed". |
| 7 | pmo-leadership-report/v1 | Kemi (department lead). The line is offered to Tunde and Chinedu, but the project options return 422 for a PM. | Via `/work` it is ok (work 41), but only if `scope` is sent (the schema requires it) and `selections` are empty. With selections it gives 422 "Leadership reports automatically use all PSL projects and their permitted records". The dedicated `/leadership-report-intake` for monthly gives 422 "Choose the exact leadership theme template with mandatory configured human review". | action_needed: "Investigate selected report sources". The scheduled work 37 sits at "OPS.factory_leadership_execution: MISSING". | Backend contract: `request_schema` demands `scope` and lets you pick selections, but the lead path rejects both. Demo data: no reviewer is configured for monthly. The rest is the LLM step. |
| 8 | pmo-emergency/v1 | Tunde on Badagry (the only incident, profile EM-001). | 422 "Review changed sources in the existing Emergency work" | Existing work 22: ready, "Investigate exact incident, preauthorization…". | Demo data: only one incident exists and it already has its work. |
| 9 | pmo-change/v1 | Chinedu on Epe, Delta, Lagoon, Tunde on Lagoon (one Normal change each). | Epe: ok, but it returns the existing work 21. Lagoon: ok, new work 42. | Work 21 is waiting for impact assessments (recorded) and five role decisions. Work 42 is setup_needed: "OPS.factory_change_execution: MISSING". | Step 4: Chinedu recorded `decide` as Product with approve, 201. The next try as Engineering gave stale_version. Four decisions remain: Engineering, Client, Engineering Lead, Security Manager. Business rule needing different people: the Engineering Lead is a placeholder with no login. Demo data: no execution policy on Lagoon. |
| 10 | rfp-response/v1 | Kemi on Sabi Market (RFP intake logged, no response yet). | Kemi on Sabi: ok, work 43, background "held". Tunde on Lekki: 422 "Log this case RFP intake first". | Work 43 is ready: "Review execution settings before further agent work". Existing works 1, 5 and 9 are verified. | Demo data: no execution policy on Sabi. |
| 11 | received-bid (fresh intake) | No demo person. `GET /received-bids/organisations` returns an empty list for all nine. Only `psl-demo-setup` is listed. | Kemi: 403. Setup account with a valid .docx: 422 "Private storage is unavailable". | n/a | Demo data: nobody in the demo has the create-cases authority. Environment: `PSL_UPLOAD_*` is not set, so no upload can be stored. |
| 12 | planning/v1 | The PM who already started it: Tunde on Kora or Lagoon, Chinedu on Delta. | The PM gets the existing work back (works 3, 7, 11). Kemi gets 409 "planning intent or initiator differs" on all three. | Work 3: action_needed, "A required source, rule or permission needs review". Works 7 and 11: verified, "Prior handoff needs recheck". | Business rule: only the original initiator (the PM) can re-enter, and a PMO Lead cannot. Demo data: there is one packet per project and no fresh source. Work 3 gives no reason beyond "needs review". |
| 13 | commercial/v1 | Tunde on Kora or Lagoon, Chinedu on Delta. Not offered to Kemi. | With the offered `head_id` (a CommercialRevision, labelled "2 · #2"): 422 "Exact private commercial intake and hash required". With the real intake evidence id (71, 139, 102) it is ok and returns the existing works 4, 12, 8. | Work 4: owner_needed, "No eligible owner is configured for the dependent action". Works 12 and 8: verified, "Prior commercial submission needs review". | Backend bug: `intake_sources.source_choices` lists `CommercialRevision` ids, but `factory_commercial.start` looks up an Evidence id. No form built from the choices can start this line. Demo data: no commercial owner is configured on Kora. |
| 14 | delivery-release/v1 | Tunde on Lekki or Lagoon, Chinedu on Yaba or Delta, Kemi on several. | Lekki: ok, work 44. Yaba: ok, work 45. | setup_needed: "Execution rules need review". The seeded works 13 and 14 wait for "source-owned design, test and UAT evidence". | Demo data: no execution profile on Lekki or Yaba. |
| 15 | delivery-hypercare/v1 | Tunde on Surulere, Lekki or Lagoon, Chinedu on Yaba or Delta. | Surulere: ok, returns the existing work 17. Yaba: ok, new work 46. | Work 17: ready, then verified ("Inspect the qualified assessment") after the steps. Work 46: setup_needed, "Execution rules need review". | Works end to end on Surulere. Demo data on Yaba (no execution profile). |
| 16 | delivery-go-live/v1 | Tunde on Lekki or Surulere, Chinedu on Yaba, Kemi on Ikeja, Apapa and others. | Lekki: ok, work 47. Yaba: ok, work 48. Kemi on Ikeja: 409 "changed go-live intent". | Works 47 and 48: setup_needed. Existing work 16 (Ikeja): "Awaiting document review". | Demo data: no execution profile. The Ikeja work was started by a synthetic no-login account, so no person can re-enter it. |
| 17 | delivery-archive/v1 | Tunde on Lekki, Chinedu on Yaba, Kemi on Apapa, with full inventory. | Lekki: ok, returns the existing work 18. Yaba: ok, work 50. Apapa (Kemi): ok, work 51. | Work 18: verified. Works 50 and 51: "Execution setup needed… A permitted archive operator is needed when creating a new index". | Demo data: no execution limits and no archive operator on new projects. Works on Lekki only because it was seeded there. |
| 18 | delivery-handover/v1 | Chinedu on Yaba (support and escalation documents), Kemi on Apapa and Yaba. | Yaba: ok, returns the existing work 19. Lekki (no documents): ok, work 49. | Work 19: waiting, "Support/Operations must record actual receipt". Work 49: setup_needed. | Business rule needing a different person: a Support/Operations recipient, who has no login. Demo data: no execution profile on Lekki. |
| 19 | delivery-closure/v1 | Kemi on Apapa, the only project with a closure report and retrospective. | 409 "changed closure intent" on all 8 combinations of template, report and retrospective. | Existing work 20: waiting, "Awaiting document review". | Demo data: the work was started by a synthetic account (actor 20), and no second project has a closure report. A different person cannot start it. |
| 20 | pmo-finance/v1 | Ada on Lagoon (UAT sign-off handoff) or "invoice awaiting release". Tunde on Lagoon too. | A reference with spaces gives 422 "Bounded invoice reference required". With `VERIFY-INV-0`: ok, work 53. Preparation mode has no source. | Work 53: setup_needed, "Execution rules need review". Existing work 27: waiting, a Finance review task. | Frontend and contract: the reference must match `^[A-Za-z0-9][A-Za-z0-9_.:-]{0,99}$`, but the schema says free text. Step 4: task 14 is not assigned to Ada (`decision_hold_code: not_assigned`, `can_claim: false`). Business rule: a different Finance reviewer or an assignment is needed. Demo data: no execution profile on Lagoon. |
| 21 | finance-schedules/v1 | Ada on "income schedule" or "fixed asset schedule". | A reference with spaces gives 422 "Bounded work key and stable schedule reference required". With `payload: null`: 422 "The supplied schedule evidence is not valid structured data". With a full `payload` and a code-style reference: ok, work 52. | Work 52: ready, "Worker authority needs review" (background held). | Contract: the schema offers `payload: null` and a free-text reference but both fail. The form must send a full payload. Demo data: no worker authority on this project for Ada's own work. |
| 22 | finance-ppe/v1 | Ada on "fixed asset schedule" (register `asset-register-oct`). | 409 "correct the existing PPE work" | Existing work 29: ready, "Investigate exact register, human reviews and missing rules". | Demo data: the register and its work belong to `preparer-assets` (no login). |
| 23 | finance-forecast/v1 | Ada on "cash forecast" (scenario FORECAST-1). The PMs' projects have no scenario. | 409 "changed forecast intent" | Existing work 31: ready. | Demo data: the scenario was captured by `preparer-forecast` (no login). |
| 24 | finance-bu/v1 | Only the PMs (Tunde, Chinedu) are offered it. Ada, Kemi, Ngozi and Amaka are not. No project has a payroll, event or rule source for them. | Both modes: 422 "Staff work uses only exact payroll and exception rules" and "Event work uses only exact supplied-event source…". | Existing work 33 (BU totals): waiting, not visible to any login. | Demo data: the BU project is held only by `bu-*` no-login accounts. The line is offered to the wrong people (PMs rather than Finance). |
| 25 | finance-payroll/v1 | Same as BU. Ngozi and Amaka (HR) have no grants and no line. | 422 `invalid_input` (no request or input ids exist). | Existing work 34 (payroll run): not visible to any login. | Demo data: Ngozi and Amaka have zero grants, so payroll cannot be started or seen by an HR person. A business rule needs a different person. |
| 26 | finance-accounts/v1 | Ada on "management accounts, October" (one source, no adjustments). | 409 "accounting source, scope, adjustments or initiator differs" | Existing work 28: ready. | Demo data: the source belongs to `preparer-accounts` (no login). |

## Start-form choice labels that read like system ids

Every choice from `/projects/{id}/intake-sources` ends in `· #<id>`. These are the ones that give no business meaning:

| Line and field | Example label | Better |
|---|---|---|
| planning `packet_id` | `planning_packet · 2 · #87` | "Planning packet, version 2, <date>" |
| delivery (all six lines) `dossier_id` | `delivery-build · #7` | the project or release name and date |
| go-live, handover, closure `inputs.template_id` | `Delivery artifact · 1 · #51` | the template's real name |
| go-live `checklist`, `incident_reporting`, `rollback` | `deployment_checklist · 1 · #221` | "Deployment checklist, v1, <date>" |
| handover `support_document`, `escalation_document` | `support_document · 1 · #238` | document titles |
| archive `inventory.*` | `project_artifact · 1 · #219` | file or title |
| closure `report_evidence_id`, `retrospective_id` | `closure_report · 2 · #273`, `RETRO · 1 · #13` | report title and date |
| commercial `head_id` | `2 · #2` (and it is the wrong id, see bug above) | "Commercial revision 2" |
| minutes `data.evidence_id`, `meeting_version_id` | `meeting_notes · 1 · #314`, `STATUS-001 · 1 · #14` | notes file name; meeting name and date. The meeting code has to be copied into the reference. |
| finance-ledger `predecessor_id` | `413 · #1` | the earlier reference |
| finance-ledger `evidence_id`, schedules `evidence_id` | `ledger_source · 1 · #413`, `income_detail · 1 · #399` | file name; on the fixed-asset project the choice is still labelled `income_detail` |
| schedules `parent_id`, ppe `ledger_id` | `3 · #2`, `2 · #1` | the mapping run's name |
| accounts `source_id` | `synthetic-company · 2026-11-30 08:16:11.113878+00:00 · #1` | entity and period; the raw timestamp shows |
| forecast `scenario_id` | `FORECAST-1 · 1 · #1` | "Cash forecast, version 1" |
| pmo-finance `coverage_id`, `handoff_id` | `lagoon-patient-app · 1 · #1`, `UAT sign-off · #2` | coverage name; the handoff is fine |
| emergency `profile_id` | `EM-001 · 1 · #1` | incident title |
| rfp `payload.*` | `requirements · 1 · #205`, `costing · 1 · #209` | document names |
| escalation, change, weekly and others `template_id` | `Project artifact: closure note (test template) · 1 · #34` | the list for escalation also offers go-live, handover and closure notes |

## What to fix, in priority order

1. **Execution policy for every project a person may start on (demo data).** About a dozen of the new starts stopped at "Execution rules need review" or "Worker authority needs review". The `OPS.factory_*_execution` policy exists only on each line's own seed project. If the demo is meant to run each line on a fresh project, activate the policies on the demo projects. If it is not, the demo should only use the seed projects and the script should say which.
2. **Re-enterable seed work (demo data).** For about a dozen lines the seeded work belongs to a no-login account (preparers, synthetic builders). Every demo person gets 409 on a second start: ledger, ppe, forecast, accounts, bu, payroll, closure, go-live (Ikeja), engagement, emergency, escalation, planning for Kemi. Either seed these works under Kemi, Ada, Tunde or Chinedu, or seed a second set of sources a person can start on.
3. **Commercial `head_id` bug (backend).** The choice list gives CommercialRevision ids and the start wants the Evidence id of the commercial intake. No form can start this line today.
4. **Nobody has grants for payroll, BU and received bid (demo data).** Ngozi, Amaka and Folake get no lines. Payroll and BU are offered to PMs, not to HR or Finance. Nobody but the setup account may log a received bid, and there is no upload bucket here. This contradicts the 13 Nov decision that the CEO and CTO may start all lines.
5. **Role mismatch on escalation (backend or grants).** Tunde (a PM) can record the "PMO Lead" client decision while Kemi (the PMO Lead) gets 403. Planning also lets only the original PM re-enter, not the PMO Lead.
6. **Contract and schema gaps (backend, then frontend).**
   - Leadership `request_schema` requires `scope` and allows selections, but the lead path rejects both.
   - The `reference` field is documented as free text but must match `[A-Za-z0-9][A-Za-z0-9_.:-]{0,99}` for schedules, ppe and pmo-finance.
   - The schedules `payload` may be sent as null but then fails.
   - The minutes reference has to equal the chosen meeting's code.
   - Error text such as "Bounded work key and stable schedule reference required" does not tell the user what to change.
7. **Choice labels.** Replace the `kind · version · #id` pattern with titles and dates (see the table above).
8. **Human steps without a login.** Engineering Lead, Product Owner, Client, Security Manager and Support/Operations have no login, so the change, handover and go-live lines stop at their human steps. Tunde/Chinedu approving as "Product" works but is probably not what the rules intend.
9. **LLM step not covered here.** Weekly report, leadership report, emergency, escalation and the finance lines stop at "ready, investigate" until the assistant worker runs. They still need a check with it on.

## Records this check added to `psl_verify1`

Works 35 to 53 (issues, minutes, escalation, weekly, leadership, change, rfp, release, hypercare, go-live, handover, archive, schedules, pmo-finance). Also one escalation classification and one request on Lagoon (ids 3 and 3), one minutes confirmation (work 38), one Product decision on work 21, and one "PMO Lead" decision on work 23. Scripts are in `/private/tmp/claude-501/-Users-Hunchoo-psl-factory/901fd746-f5ef-43b5-af21-3debcffe0aed/scratchpad/verify/`.
