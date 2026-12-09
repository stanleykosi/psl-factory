# Line reviews — the "why" behind each line's changes

Each line gets a section written with [LINE-REVIEW-PLAYBOOK.md](LINE-REVIEW-PLAYBOOK.md) steps 1–3, **before** code changes. It records where the line starts, what it used to ask for and what it asks for now, what was merged, and what is held for PSL.

## 1. Log a received bid
- **Starts:** the PMO Lead logs a bid that arrived. This is the only place a reference is typed (the bid reference); every later line inherits it.

## 2. RFP response and project handoff — removed from Start work (9 Dec, D-242)
- **Decision (design engineer, PSL to confirm):** remove it. Costing already does the price, the approvals, the submission and the client's decision, so this line repeated them, and its inputs could not be filled by any screen.
- **Bids now go:** Log a received bid → Costing → Engagement.
- **What changed:** it is no longer offered in Start work to any role (one shared role-line map, D-217), the assistant no longer proposes it, and starting it by the API or the Django form is refused with "RFP response now happens on the Costing line."
- **Kept:** the process ID `rfp-response/v1`, its definition and models, existing works and the read and history pages.

## 3. Costing and commercial submission
- **Fixes made while testing (#270–#283):**
  - Each station shows one turn label.
  - SOW review sections open like the SOW, with no download needed.
  - Client signs follows the board.
  - "Asked for changes" sends the SOW back to Tola for a new version (D-230).
  - Sending the SOW is optional; the PM records that it was sent and records the client's answer (D-233).
  - The evidence age check doesn't stop an approved line (#282, #283).

## 4. Engagement identity and planning handoff
- **Starts:** after the SOW is signed, on the won project.
- **What changed:**
  - A Costing-line win counts as the won bid.
  - The win and the award letter are pre-selected.
  - No typed Reference: the reference comes from the bid (#285).
- **Duplication found:** the PMO Lead had to "confirm the PM" again even though the PM was already assigned to the project.
  - **Decision (design engineer, PSL to confirm):** one company-wide rule. The PMO Lead assigns the PM, and the PM does everything else, including the project ID. A project that already has a PM skips the confirmation.
- **Asked one at a time:** start date, then client contact, then brief. These become one form with everything shown up front.
- **Factory stop found on a copy of live:** the final verify was refused by a database check. Fix in progress (round 2).

## 5. Planning and delivery handoff
- **Starts:** automatically. Engagement verifies and creates the Planning work on the same project; the PM does not press Start work. Start work only serves projects that had no hand-off. Checked on a copy of live: the hand-off work exists as soon as the PM registers the project.
- **What it asked for, and what the project already knew:**
  - The planning packet (PRD, scope, the two team estimates, and the statement that they agree) was captured empty for a Costing win, so the PM faced "PRD source is missing", "Scope source is missing" and so on, although Costing had pinned all four together in the approved proposal.
  - **Decision (design engineer, PSL to confirm):** Tola drafts the packet from the current costing proposal (requirements, plan, engineering and security estimates), records the proposal as the agreement between them, and turns the department-input checklist on. Nothing is approved and no unknown becomes a value; the PM can still change it.
  - Not repeated any more: the project reference, the PM, the client contact, the planned start (all Engagement's).
- **Stalls found on a copy of live (AMG, as the PM):**
  - The work waited for "engagement_source" evidence. A Costing win records its engagement as a bid outcome, so the check never passed; the evidence age limit would also have stopped it a day later. Fixed: the engagement's own source record counts, and the age limit does not apply to a project's start record (the exact record is still pinned by its hash).
  - A long reason crashed the work (the stop message is limited to 300 characters). Fixed.
  - Stop messages read "owner_needed: ..." and "No eligible owner is configured for the dependent action." Now they say what PSL has not set and who sets it.
- **Baseline gap (found overnight):** nothing in the new app made the project's agreed baseline (plan + costing + client-signed SOW), so Request a change, milestones and delivery had none.
  - **Decision (design engineer, PSL to confirm):** Planning finishes with it. Tola proposes the baseline from Costing's own records and shows what each part rests on. Costing's PM, PMO Lead, Finance and CEO approvals already cover the exact proposal, so nobody approves it a second time. The PM confirms the two places in the client's signed document where the SOW and the PRD were signed; the existing adoption (`adopt_signed`) then makes it the baseline. The PRD is the requirements Costing priced, recorded as the PRD at that moment.
  - It is available as soon as Costing has the client's signed response; it does not wait for the department steps. Planning only verifies (for operational projects) once the baseline is agreed.
- **Duplicates found (design engineer, 9 Dec, "yes to both", PSL to confirm):** Planning asked the Product Owner and the Engineering Lead for the scope and estimate decisions that Costing's departmental approvals already cover. Removed for a plan drafted from Costing. Role rule as D-236: the PMO Lead assigns the PM, the PM does everything else.
  - Now: Tola drafts the plan and packet from Costing; the PM confirms it ("Confirm Tola's plan"; a correction makes a new packet that needs a new confirmation); the PM agrees the baseline; Planning verifies; the delivery hand-off follows. The checks that remain are Costing's approvals still valid for the exact proposal, the sources still matching it, and the PM's confirmation of the exact packet.
  - The planning criteria (`D11.planning_alignment`) do not block this path; they still govern a packet that did not come from Costing. The process IDs and history stay readable.
- **Client signer (design engineer, 9 Dec, Demo value: PSL to confirm):** whoever the PM records on Costing's client response, by email or signed PDF. One company rule, put in force by `manage.py apply_client_signature_rules` (and when the baseline is agreed on a project that lacks it). The baseline step shows the name Tola took from the Costing response in one field; the PM can change it, and the response is then recorded again with that signer and the same proof files. No one is sent back to Costing.
- **Held for PSL (nothing invented):** the two Demo values to confirm (signer by the PM's record; email or signed PDF) and the planning criteria for a packet that does not come from Costing.

## 6. Log an issue
- **Duplication found:**
  - "Record an issue" on the project tab and "Chase an open issue" in Start work were two steps for one job.
  - The issue picker had no source.
- **Decision:**
  - One Start work line, "Log an issue", records the issue and starts the follow-up straight away.
  - Issue numbers are automatic (ISS-001).
  - Date fields use the date component.
  - The project Issues tab links the project's workbook (link or upload). Any issue added or changed there syncs and starts the follow-up.
  - Kind is a choice (Bug, Enhancement, Feedback, Other… with a short text). Engineer assigned is a multi-choice picker of the project's people who can own issues, the same set the follow-up uses as owner; imported workbook rows keep their text as it is.
  - Module becomes a picker from the project's modules once Request a change (#288) lands its /projects/<id>/modules endpoint. Until then it is optional text.

## 7. Request a change
- **Duplication found:** the "Log a change" drawer on the project plus a Start work line with an unrecognisable name. The Module field was free text.
- **Decision:**
  - One Start work line, "Request a change". Choose the project, then "Add a module" or "Change a module" (picked from the project's real scope modules).
  - Pressing it records the change and starts the line.
  - The project's module list updates only when the change is closed with signatures, and history is kept.
  - The Changes tab is a list only.
  - **PSL to confirm:** how a change with a price or timeline impact is re-priced.
- **Dry run on a copy of live (AMG, 9 Dec, round 3), as the real staff users, with the real background worker:**
  - Start before the plan is agreed is refused: "This project's plan isn't agreed yet. Finish Planning first, then request changes." with a link to start Planning. The baseline will come from the Planning line (line 5); until it exists the copy was given an unsigned stand-in baseline (plan, costing, SOW).
  - Assess impact (PM): passed.
  - Decide: one decision by the project's PM or any PMO Lead (design engineer, 9 Dec, company-wide, PSL to confirm); no Product, Engineering or CTO deciders and no per-project set-up. Run twice on the copy with no stand-ins for deciders: chealsea logged and decided as PM (shown "Logged by Camala Chelsea · PM"), and kosisochukwu-alimba logged and decided as PMO Lead ("Logged by Kosisochukwu Alimba · PMO Lead"). Assessment and Authorise stay with the PM.
  - Authorise (PM) and Change notice: the notice layout, recipients and storage need no per-project set-up any more. A plain organisation template ("Demo template — PSL to replace") is copied to the project and chosen automatically; the PM who starts receives the notice and the go-live note in the internal inbox, stored internally for 30 days. The PMO Lead reviews the notice; the worker then carried on by itself, with no Continue.
  - Execution evidence (PM), Go-live note (PMO Lead reviews), Close with signatures (PM) and Verify closure ran to verified; the module list showed "Added by CR-001".
  - Sending to the client by a PM record, as for the SOW and minutes, is **not built** for this line: the signed closure, its signature binding and the applicability record all require a delivery receipt, so removing the receipt is a change to the signed-closure model. Held until PSL names client recipients.

## 11. Internal Tuesday and monthly leadership report
- **Starts:** weekly on Tuesday (internal PMO update, no separate review) or monthly (executive leadership report, requires review), started by the PMO Lead or Finance Lead.
- **What it used to ask for vs what we already know:**
  - Asked the lead to pick a random project even though a department lead report automatically covers **all PSL projects**; should pre-select the organisation home workspace.
  - Required a typed **Reference**; should be derived automatically from report type and date/period.
  - Showed 6 **Include** domain checkboxes that the server overwrote with all 6 domains for `all_psl_projects`.
  - Sent `end_at = tomorrow 00:00` (rejected by `end > now` when selecting today) and hardcoded `background: false`.
  - Monthly review allowed empty note in UI while backend rejected empty note (422); `all_psl_projects` hid drafted sections (`"The draft isn't ready yet."`) and hid refresh/rework controls.
- **Duplication / role & factory stalls found:**
  - Dual start endpoints (`POST /api/v1/work` vs `POST /leadership-report-intake`); Finance Lead was omitted from `ROLE_LINES`, CEO saw the line then got 403, and `LEAD_ACTIONS['pmo-lead']` lacked `report.draft`, `document.draft`, `document.request_review`, `document.publish`.
  - PostgreSQL guard `psl_leadership_principals` rejected D-218 org execution settings (`preparer_id`/`executor_id = null` resolved from D05) and raw `identity_grant` checks blocked role-managed reviewers and CEO recipients.
  - 24h `max_age_seconds` stalled approved monthly reports waiting > 24h for review.
- **PSL to confirm:** exact internal/management recipient list (`OPS.leadership_audience` + `D11.recipient_grant_refs`) and whether monthly executive review requires CEO/separate reviewer beyond PMO Lead.

## 12. Emergency production fix (was "Emergency preauthorization and retrospective evidence")
- **Starts:** when an urgent production incident requires an immediate fix ahead of normal change control, started by PM, PMO Lead, or CTO.
- **Overlap with Line 7 (Request a change):**
  - Keep as a distinct line (clearer name: **"Emergency production fix"**) because P61/P62 have distinct preauthorisation, 24h implementation logging, working-days retrospective SLA, and DB triggers, preserving all 122 process IDs.
  - Clean the seam: exclude `category='Emergency'` from the `Changes` register query (`project_journey.py`) so emergencies don't appear in both `Changes` and `Emergencies`; make follow-up changes hand off directly to Line 7 (`pmo-change/v1`).
- **What it used to ask for / two-step friction:**
  - Start work demanded a pre-existing `EmergencyProfile`, which ZERO Next.js screens could create (required 4 separate prior records + `DeliveryCandidate` + typed `Reference` + premature `authorization_id`/`outcome_id`).
  - **Decision:** one Start work form records the emergency (project, affected module/service, incident summary & plan, critical production, P1), auto-assigns `EMG-001`, and starts `pmo-emergency/v1` with `background: true`.
- **Factory & UI stalls found:**
  - Preauthorisation decision form was completely missing from `EmergencyActions.tsx`.
  - `authorize` and `capture_outcome` never updated `work.source_head` or called `wake_waiting`, trapping the line before Stations 3–5.
  - `CTO` had no `CTO_ACTIONS` in `factory_access.py`; `needs_me` was never set; every human action blocked when no pre-existing typed `Evidence` existed; 24h staleness blocked multi-day retrospectives; `adapters/emergencies.py` queried raw `Grant`.
- **PSL to confirm:** `D01.emergency_glpi_relationship` mode (recommended `replace` while GLPI is not connected), retrospective working-days SLA, and how `Security Lead`/`Engineering Lead`/`Product` map onto PSL's 6 login roles.

## 13. Delivery gates and release evidence
- **Starts:** after `planning/v1` verifies the scope baseline (should auto-start on handoff, or start in one click with auto-derived reference and pre-selected single dossier).
- **What it used to ask for / duplication:**
  - Required typed `Reference` and manual `dossier_id` picker with dead-end empty message.
  - Recording actual release (`release_outcome`) was duplicated across Line 13 and Line 14; `ReleaseActions.tsx` used browser `datetime-local` and had no UI to capture/verify planning sources, kickoff, upstream gates, or GLPI request/approvals.
- **Factory & live stalls found:**
  - `planning_owners(case)` queried raw `Grant` table instead of D05 `PMO Lead` + `can()`, stalling `ACT10` forever on live projects.
  - `release_register` used `active_case_grants` and hid `verify_source`/`verify_gate` on non-synthetic projects even though operational owner-attested adapters exist (`D-230`).
  - 24h `max_age_seconds` stalled on historical `requirements`; `ACT08` crashed if PMO Lead started the line.

## 14. Release observations and hypercare (runs after Go-live acceptance)
- **Starts:** **after** actual release (`release_outcome`) **and** Go-live acceptance (`delivery-go-live/v1`), because both `hypercare_inputs()` and DB trigger `psl_gl_verified_factory` require an accepted Go-live record first. Should auto-start when Go-live verifies.
- **What it used to ask for / duplication:**
  - Required typed `Reference` on both start form and observation form, manual `dossier_id`, and browser `datetime-local`.
  - Duplicated actual-release and Go-live acceptance recording from Lines 13 and 15 (with read-only placeholder panels in React).
- **Factory & live stalls found:**
  - **Fatal:** non-synthetic observations could NEVER be verified through any API endpoint (`verify_sample=True` rejected, `release-register` excluded hypercare kinds), making Line 14 impossible to finish on live data.
  - **Fatal:** `CriteriaForm` had zero `policy_decision` proofs whenever criteria were not yet configured (`if owners` was empty!).
  - 24h `requirements` staleness stalled live projects; `ACT08` crashed if started by PMO Lead.
- **PSL to confirm:** standard hypercare stability criteria (`D11.hypercare_criteria_ref`: minimum hours, confirmation owners, metric thresholds).

## 15. Go-live acceptance (runs after actual release, before Hypercare)
- **Starts:** after actual release (`release_outcome`) is recorded on Line 13 (auto-start when release is recorded, or start with derived reference and pre-selected dossier/template).
- **What it used to ask for / duplication:**
  - Required typed `Reference`, manual `dossier_id`, and 3 un-uploadable evidence pickers (`deployment_checklist`, `incident_reporting`, `rollback_plan`) with no `correct()` UI if omitted.
  - Signoff form forced 12 opaque manual metadata fields (`source_system`, `decision_id`, etc.) + 2 browser `datetime-local` inputs; client reply capture was stubbed out; `GET /go-live-signoff` returned 422 before send, showing an error banner on pre-send stations.
- **Client-facing step (D-233) & live stalls found:**
  - **Fatal:** unlike SOW (`D-233`), Go-live had NO PM-record-sent fallback; both Python and PostgreSQL triggers (`0048_go_live_attestation_binding`, `0047_factory_go_live`) hard-required a `PublicationReceipt` (client portal account + `D11.recipient_grant_refs` + `D11.template_storage_retention_rules`).
  - 24h staleness blocked any checklist/requirements > 24h old.

## 16. Support and Operations handover
- **Starts:** after Go-live acceptance (and archive for Support receipt confirmation, or earlier to record the contract's Support route). Should auto-start when Go-live verifies or when contract Support terms are saved.
- **What it used to ask for / duplication:**
  - Start work required typed `Reference`, manual `dossier_id`, and 3 legacy fields (`template_id`, `support_document`, `escalation_document`) that are completely ignored on all `contract_handover=True` projects.
  - Duplicated between the Delivery tab (`ProjectHandover`) and Start work (`delivery-handover/v1`); `SupportContract.tsx` used browser `<TextField type="date">`.
- **Factory & live stalls found:**
  - `staff_records.py` surfaced bogus `OPS.handover_reply_capture` hold on `contract_handover=True` work items; `line_stations.py` pointed to the legacy `support-receipt` panel instead of `support-contract`.
  - Go-live and Archive verification did not wake waiting `delivery-handover/v1` work.
- **PSL to confirm:** whether confirming Support receipt truly requires Project Archive to complete first (currently enforced by `support_handover.py` & `0115_contract_handover`).

## 17. Project artifact archive
- **Starts:** after Go-live acceptance and Engineering technical finalisation (auto-start when Go-live verifies, or start with derived reference, pre-selected dossier, and auto-filled inventory).
- **What it used to ask for / duplication:**
  - Required typed `Reference`, manual `dossier_id`, and 3 inventory pickers labelled "(optional)" that permanently stalled the line if left empty (with no REST API to update them later).
- **Factory & live stalls found:**
  - **Fatal:** `technical_finalization` could not be verified on operational projects (`release_register` hid `verify_source`), making Line 17 impossible to finish in Next.js.
  - 24h staleness blocked `requirements` and deliverables > 24h old; `D11.template_storage_retention_rules` v2 missing exposed raw policy code; work page hid native archive checks behind the optional `archive-files` panel.
- **PSL to confirm:** archive `retention_days` policy value and optional external object-store file transfer limits (`OPS.archive_file_transfer`).

## 18. Project closure
- **Starts:** when closing prerequisites are complete (or tracked alongside Archive/Handover/Hypercare), with derived reference, pre-selected open dossier (excluding already-closed dossiers!), and optional inline report/retrospective attachment.
- **What it used to ask for / duplication:**
  - Required typed `Reference`, allowed picking already-closed dossiers, required pre-existing `closure_report` / `retrospective` / `template` with no REST API to supply them before a return, required proof pickers on Finance confirmation and PMO Lead closure decision, and forced PMO Lead to approve twice (controlled-document review + closure decision).
- **Factory & live stalls found (8 blockers):**
  - **500 `AttributeError` crash:** `delivery_closure.py:536` accessed nonexistent `binding.actor_id` whenever any role-managed PMO Lead approved closure!
  - **Finance Lead blocked:** `LEAD_ACTIONS['finance-lead']` lacked `delivery.read` & `delivery.finance_confirm`, and `work_grant_scope` hid `delivery-closure/v1` from Finance Lead; UI also disabled Finance confirmation when a project had 0 milestones!
  - **Checklist & return rework broken:** `closure-checklist` dropped `retrospective_id`/`report_evidence_id`, `history?kind=decision` omitted `closure_decision` records (so `ReplaceForm` never rendered on return), and `closureModel.ts` still said `"Head of PMO"` instead of `"PMO Lead"`.
  - `ACT09` ran as starter instead of PM; 24h staleness ran even after closure finalised; `decide`/`review`/`finance_confirmation`/`documents.decide` never called `wake_waiting()`.
- **PSL to confirm:** whether Finance members (not just Finance Lead) may confirm milestone notifications, and confirmation that PMO Lead's closure decision is a single approval (no separate controlled-document review).

## 8. Formal minutes and action handoff
- **Starts:** a meeting was held on a project (client or internal). The PM records it from Start work, "Minutes after a meeting". No other "record a meeting" entry exists for ordinary meetings (the meetings route is used only by the closure retrospective), so there is nothing to merge. The project Actions tab already lists the actions that come from confirmed minutes.
- **What the start form asks, and what we already know (found 9 Dec on a copy of live, AMG):**
  - Reference: typed. The meeting's reference should be automatic (MTG-001, like ISS-001). Decision: derive it; ask only when updating an earlier meeting.
  - Template: a picker that is empty on AMG (no minutes template exists on live). Decision: PSL's minutes layout is an organisation template, copied to every project like the SOW template, and chosen automatically (one choice, so no picker).
  - Meeting picker: only needed to update earlier minutes; relabel as optional.
  - Notes file and audience: genuinely needed.
- **Tola:** live policy has no extraction provider, so Tola suggests nothing and the PM would type every decision and action. A real model (OpenRouter, as Weekly report and the SOW writer use) exists; reading notes with exact quotes is feasible. Tola's suggestions stay proposals the PM confirms. PSL to confirm that a model may read meeting notes.
- **Gap found:** the confirm station (decisions, actions, owners, due dates) has no screen in the app. The API exists and the station is a read-only panel. The PM cannot reach verified in the app until this form exists. The API also asks the PM to type a reference and a reason for every action; those should be derived (ACT-nnn) and optional.
- **Actions hand-off:** confirmed actions are created in the project action list (the board's verified output). They do not become issues; Log an issue is a separate job. No duplication, no dependency on line 6.
- **Client-facing:** live has no recipient grants or storage rule and no minutes publisher, so a client-audience run cannot send. Follow D-233: the PM records that the minutes were sent (who, how, where, when) and optionally the client's answer. Sending rules are not invented.
- **Rework:** a reviewer returning the draft goes back to Tola for a new version with history (D-230 pattern); to be proved in the dry run.
- **Held for PSL:** whether a model may read meeting notes; who sends client minutes when sending is set up.

## 10. Reviewed weekly client report
- **Starts:** weekly, per active project. The PM starts it from Start work, "Weekly client report". There is no second entry: no project "Reports" tab, no drawer and no older prep script start this line (checked 9 Dec); the line-6/7/8 records it reads from are facts, not a duplicate. Starting is now one choice (the project), nothing typed. A scheduler does not exist in the product, so the new command `manage.py start_weekly_reports` (run weekly from cron; `--dry-run` lists what it would do) starts one report per active project for the last whole week, as the project's PM, and never starts the same week twice. Whether PSL wants it switched on is a business call; Start work still works by hand.
- **What the start form asked, and what we already know (found 9 Dec on a copy of live, AMG):**
  - Reference: typed. Now automatic ("Weekly report, 30 Nov to 6 Dec 2026").
  - Week start and end: typed, with the rule "at most eight days, already ended". Now the last whole Monday to Sunday in Lagos time, filled by the server; a different week can still be sent through the API.
  - Template: a picker that was empty on AMG (live has no weekly template). Now an organisation template ("Weekly client report (Demo template — PSL to replace)"), copied to each project like the SOW and minutes templates and chosen automatically. The picker shows only if a project has more than one.
  - Client wording: optional and already so; Tola writes it from the project's records (milestones, issues from line 6, actions from line 8 minutes, changes from line 7). It is held back to a collapsed "Ask Tola to write it again, or add client-facing detail".
- **Tola:** live already has OpenRouter set for weekly reports (checked by variable name only, no secrets read). The dry run used the repo's mock completion, so the written text is a fixture; a real-provider run is a separate test. The station is shown as an agent step ("Write the update", Tola).
- **Gaps found and fixed:**
  - The PMO Lead's return did nothing for Tola: the report stopped in "returned". Now a return, with the reviewer's note, asks Tola to write it again; both versions and the history stay.
  - The PMO Lead could be refused approval on a stored-grant check even though the role allows it (the database guard reads stored grants). The grant is now stored from the role when they review.
  - The six-section source check, an optional model check, blocked approval when no model check was set up. Where it is not set up the approval says so ("not run") and is audited; it is not shown as passed.
- **Client-facing:** live has no recipient grants or storage rule, so the factory cannot send. Follow D-233: the PM records who it was sent to, how, where and when, then optionally the client's answer. Verified rests on that record plus the exact approved version; it says plainly that delivery was not checked by the factory. Where sending is set up, behaviour is unchanged (publication and receipts).
- **Shared pattern:** the SOW, minutes, go-live and weekly send records have different keys (what they are bound to), so a shared table was not practical; weekly has its own small append-only record with the same fields and checks.
- **Rework:** the PMO Lead returns with a note; Tola writes a new version using the note; the PMO Lead approves the new version; the old one stays in the history.
- **Held for PSL:** the weekly cadence and whether the scheduler runs; the client template wording; who sends when sending is set up; whether a model check of the six sections is required before approval.

<!-- Lines 2, 5, 9 (design engineer) and 11–18 (backend engineer): add a section when you start the line. -->
