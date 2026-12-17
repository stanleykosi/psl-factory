"""The registered live API and the contract generated from those same operations."""
import os
import re

from django.conf import settings
from django.http import JsonResponse
from django.urls import path, re_path
from django.views.decorators.http import require_safe

from . import bid_review, finance_readings, finance_reports, intuit, pmo_document_checks, support_contract
from . import (
    accounting, accounting_work, accounts, accounts_stations, agents, archive_files, assets, assistant_drafts, authority_recovery,
    bank_payments, bid_assignments, bid_delivery, bid_pricing, bid_requirements, bid_responses, bid_submission, business_units, bu_stations, changes,
    client_records, client_uat, clients, closure, commands, commercial, corrections, costing, costing_setup,
    delivery, documents, emergency, engagements, escalations,
    finance_operations, finance_stations, financial_corrections, forecasting, go_live_replies, handoffs, hr_handoffs, hypercare,
    intake, intake_sources, invoice_dispatch, invoice_recovery, invoice_stations, issue_communications, issues, leadership_reports, ledger, ledger_stations, meeting_records, minutes, notifications, payment_controls, payroll_identity,
    payroll_questions, payroll_sources, payroll_stations, planning, policy_reviews, presale_setup,
    project_operations, received_bids,
    reminders, reviews,
    role_work, roles, schedule_work, scoped_policy, setup, short_payments, staff_access, support_replies,
    validation_intake, visibility_settings, weekly_reports, work, work_access, work_information, work_proofs,
    work_tracking, workspaces,
)
from . import business_unit_setup, execution_settings, jira, commercial_decisions, finance_reviews, preparers, project_rates, proposal_discount, sow, staff_records
from .http import ID, TEXT, UUID, array, error, missing, nullable, obj
from .refusal_codes import START_REFUSAL_CODES


PREFIX = '/api/v1/'
ROUTES = (
    ('finance/reports', finance_reports.options),
    ('finance/reports/inbox', finance_reports.inbox),
    ('finance/reports/<uuid:case_id>/month/<str:period>', finance_reports.month, finance_reports.prepare),
    ('finance/reports/<uuid:case_id>/month/<str:period>/inputs', finance_reports.receive),
    ('finance/reports/<uuid:case_id>/month/<str:period>/invoice-register', finance_reports.register, finance_reports.link_invoices),
    ('finance/reports/<uuid:case_id>/ledger-template', finance_reports.reference_layout),
    ('finance/reports/<uuid:case_id>/month/<str:period>/ledger/<str:kind>', finance_reports.confirm_books),
    ('finance/reports/<uuid:case_id>/month/<str:period>/sales-sheet/<str:kind>', finance_reports.sales_sheet),
    ('finance/reports/<uuid:case_id>/month/<str:period>/sales-review/<str:kind>', finance_reports.sales_review),
    ('finance/reports/<uuid:case_id>/month/<str:period>/generate/<str:kind>', finance_reports.readiness, finance_reports.generate),
    ('finance/reports/<uuid:case_id>/month/<str:period>/coordinate/<str:kind>', finance_reports.progress, finance_reports.coordinate),
    ('finance/reports/<uuid:case_id>/edition/<int:edition_id>', finance_reports.report, finance_reports.review),
    ('finance/reports/<uuid:case_id>/edition/<int:edition_id>/explain', finance_reports.explain),
    ('finance/reports/<uuid:case_id>/edition/<int:edition_id>/file', finance_reports.export),
    ('finance/reports/<uuid:case_id>/activity', finance_reports.capture),
    ('finance/reports/<uuid:case_id>/activity/<int:entry_id>', finance_reports.decide),
    ('finance/revenue/<uuid:case_id>/<str:day>', finance_reports.tracker),
    ('setup/accounting-connection', intuit.status),
    ('setup/accounting-connection/authorize', intuit.start),
    ('setup/accounting-connection/disconnect', intuit.disconnect),
    ('me', workspaces.me),
    ('session', accounts.session, accounts.sign_in),
    ('session/logout', accounts.sign_out),
    ('accounts/recovery/request', accounts.request_recovery),
    ('accounts/recovery/link', accounts.redeem),
    ('accounts/recovery/password', accounts.recovery_status, accounts.reset_password),
    ('accounts/invitations/preview', accounts.preview_invitation),
    ('accounts/invitations/accept', accounts.accept_invitation),
    ('me/onboarding', accounts.onboarding),
    ('me/account', accounts.account),
    ('me/account/password', accounts.password),
    ('staff', staff_access.roster),
    ('staff/<int:person_id>', staff_access.person),
    ('staff/<int:person_id>/deactivation', staff_access.departure, staff_access.deactivate),
    ('staff/<int:person_id>/restoration', staff_access.restoration, staff_access.restore),
    ('staff/delegations/<int:authority_id>', staff_access.delegation, staff_access.update_delegation),
    ('setup/my-teams', staff_access.my_teams),
    ('setup/<uuid:case_id>/invitations', staff_access.invitations, staff_access.invite),
    ('setup/<uuid:case_id>/people/<int:person_id>/profile', staff_access.profile, staff_access.apply_profile),
    ('setup/<uuid:case_id>/people/<int:person_id>/departure', staff_access.workspace_departure, staff_access.remove_workspace_access),
    ('projects/<uuid:case_id>/document-reviews/<int:version_id>', documents.preview, documents.decide),
    ('projects/<uuid:case_id>/document-versions', documents.version_list),
    ('projects/<uuid:case_id>/document-reviews/<int:version_id>/compare', documents.compare),
    ('projects/<uuid:case_id>/document-reviews/<int:version_id>/publication', documents.report_controls, documents.report_command),
    ('projects/<uuid:case_id>/department-handoffs', handoffs.project),
    ('work/<int:work_id>/coordination/<int:check_id>/retry', handoffs.retry),
    ('projects/<uuid:case_id>/templates/replacements', documents.replace_template),
    ('projects/<uuid:case_id>/templates', documents.catalogue, documents.first_template),
    ('lines', intake.lines),
    ('lines/projects', intake.projects),
    ('projects/<uuid:case_id>/intake-sources', intake_sources.options),
    ('projects/<uuid:case_id>/forecast-scenarios/<int:scenario_id>/intake', intake_sources.forecast_selection),
    ('projects/<uuid:case_id>/engagement-intake', engagements.options),
    ('projects/<uuid:case_id>/engineering', jira.detail, jira.change),
    ('projects/<uuid:case_id>/weekly-report-intake', weekly_reports.intake_options, weekly_reports.intake_command),
    ('projects/<uuid:case_id>/leadership-report-intake', leadership_reports.options, leadership_reports.submit),
    ('projects/<uuid:case_id>/minutes/intake', intake.upload_minutes),
    ('processes', intake.processes),
    ('received-bids/organisations', received_bids.organisations),
    ('received-bids', received_bids.record),
    ('received-bids/read', received_bids.read_document),
    ('received-bids/<uuid:case_id>/receipts/<int:receipt_id>', received_bids.receipt),
    ('received-bids/<uuid:case_id>/document', received_bids.document, received_bids.replace_document),
    ('received-bids/assignments', bid_assignments.pending),
    ('received-bids/<uuid:case_id>/assignment', bid_assignments.detail, bid_assignments.assign),
    ('received-bids/<uuid:case_id>/team-inputs', bid_responses.team_inputs, bid_responses.record_team_input),
    ('received-bids/<uuid:case_id>/team-requests', bid_responses.request_team_input),
    ('work', work.queue, intake.start),
    ('work/counts', work.counts),
    ('work/<int:work_id>/tracking', work_tracking.tracking),
    ('work/<int:work_id>/delivery-observations', work_tracking.delivery_observations,
     work_tracking.record_delivery_observation),
    ('work/<int:work_id>/proofs', work_proofs.proofs, work_proofs.attach),
    ('work/source-queues', work.finance_sources),
    ('work/<int:work_id>', work.detail),
    ('work/<int:work_id>/access-request', work_access.status, work_access.request_access),
    ('work/<int:work_id>/invoice-milestone-proof', invoice_recovery.milestone_proof, invoice_recovery.attach_proof),
    ('work/<int:work_id>/invoice-milestone-proof/<int:task_id>/claim', invoice_recovery.claim_proof),
    ('work/<int:work_id>/invoice-draft-stop', invoice_recovery.draft_stop, invoice_recovery.stop_draft),
    ('work/<int:work_id>/invoice-source-review', invoice_recovery.source_findings, invoice_recovery.resolve_findings),
    ('work/<int:work_id>/invoice-stations', invoice_stations.read),
    ('work/<int:work_id>/invoice-stations/approve', invoice_stations.approve),
    ('work/<int:work_id>/invoice-stations/refresh', invoice_stations.refresh),
    ('work/<int:work_id>/invoice-stations/email', invoice_stations.email),
    ('work/<int:work_id>/invoice-stations/sent', invoice_stations.record_sent),
    ('work/<int:work_id>/invoice-stations/pdf', invoice_stations.pdf),
    ('work/<int:work_id>/invoice-stations/payments', invoice_stations.record_payment),
    ('work/<int:work_id>/invoice-stations/correction', invoice_stations.correction),
    ('work/<int:work_id>/department-handoff', handoffs.detail),
    ('work/<int:work_id>/department-handoff/source-review', handoffs.review),
    ('work/<int:work_id>/department-handoff/finance-acknowledgement', handoffs.acknowledge),
    ('projects/<uuid:case_id>/hr-disclosures', hr_handoffs.options, hr_handoffs.operate),
    ('projects/<uuid:case_id>/hr-disclosures/<int:contract_id>', hr_handoffs.detail),
    ('projects/<uuid:case_id>/hr-disclosures/<int:contract_id>/exports', hr_handoffs.capture),
    ('projects/<uuid:case_id>/hr-disclosures/snapshots/<int:snapshot_id>/rows', hr_handoffs.snapshot_rows),
    ('projects/<uuid:case_id>/hr-disclosures/clarifications/<int:task_id>', hr_handoffs.scope_question),
    ('projects/<uuid:case_id>/payroll/questions', payroll_questions.options, payroll_questions.ask),
    ('projects/<uuid:case_id>/payroll/questions/<int:question_id>', payroll_questions.detail, payroll_questions.act),
    ('projects/<uuid:case_id>/payroll/reports/<int:publication_id>', payroll_sources.report, payroll_sources.receive_report),
    ('projects/<uuid:case_id>/payroll/name-checks', payroll_identity.options, payroll_identity.compare),
    ('projects/<uuid:case_id>/payroll/name-attestations', payroll_identity.attest),
    ('projects/<uuid:case_id>/payroll/name-checks/<int:comparison_id>', payroll_identity.detail, payroll_identity.route),
    ('work/<int:work_id>/history', work.history),
    ('work/<int:work_id>/information/<int:task_id>', work_information.detail, work_information.command),
    ('work/<int:work_id>/background', work.background),
    ('work/<int:work_id>/actions', work.action),
    ('work/<int:work_id>/control', work.control),
    ('work/<int:work_id>/reviews', reviews.review),
    ('work/<int:work_id>/corrections', corrections.correct),
    ('work/<int:work_id>/planning-exit', delivery.planning_exit, delivery.decide_planning_exit),
    ('work/<int:work_id>/planning-owner-requests', planning.owner_requests, planning.observe),
    ('work/<int:work_id>/planning-exit/workaround', delivery.link_workaround),
    ('work/<int:work_id>/release-register', delivery.release_register, delivery.release_action),
    ('work/<int:work_id>/closure-report', closure.replace_report),
    ('work/<int:work_id>/closure-inputs', closure.update_inputs),
    ('work/<int:work_id>/invoice-preparation', invoice_recovery.replace_preparation),
    ('work/<int:work_id>/go-live-signoff', delivery.go_live, delivery.record_go_live),
    ('work/<int:work_id>/go-live-sent', delivery.record_go_live_sent),
    ('work/<int:work_id>/go-live-signoff/proofs', delivery.go_live_proof),
    ('work/<int:work_id>/go-live-replies', go_live_replies.detail, go_live_replies.command),
    ('work/<int:work_id>/go-live-replies/proofs', go_live_replies.reply_proof),
    ('work/<int:work_id>/go-live-replies/successor', go_live_replies.prepare_successor),
    ('work/<int:work_id>/go-live-replies/decline', go_live_replies.decline_options, go_live_replies.draft_rules),
    ('work/<int:work_id>/go-live-milestone', go_live_replies.milestone),
    ('work/<int:work_id>/support-receipt', delivery.support_receipt, delivery.acknowledge_support),
    ('work/<int:work_id>/support-publication', delivery.support_publication, delivery.publish_support),
    ('work/<int:work_id>/support-replies', support_replies.options, support_replies.record_reply),
    ('work/<int:work_id>/staff-records', staff_records.detail, staff_records.record),
    ('work/<int:work_id>/commercial-decisions', commercial_decisions.detail, commercial_decisions.decide),
    ('work/<int:work_id>/proposal-discount', proposal_discount.detail, proposal_discount.decide),
    ('work/<int:work_id>/sow', sow.detail, sow.save),
    ('work/<int:work_id>/sow/draft', sow.draft),
    ('work/<int:work_id>/sow/pdf', sow.pdf),
    ('setup/<uuid:case_id>/organisation', sow.organisation, sow.change_organisation),
    ('setup/<uuid:case_id>/sending', commercial.sending),
    ('projects/<uuid:case_id>/sow-billing-stages', sow.signed_stages),
    ('work/<int:work_id>/project-rates', project_rates.detail, project_rates.decide),
    ('work/<int:work_id>/preparer', preparers.detail, preparers.name),
    ('work/<int:work_id>/aggregate-receipt', reviews.acknowledge_aggregate),
    ('work/<int:work_id>/payroll-operations', payroll_sources.work_options, payroll_sources.operate),
    ('work/<int:work_id>/payroll-stations', payroll_stations.read, payroll_stations.act),
    ('work/<int:work_id>/finance-schedule', schedule_work.detail, schedule_work.command),
    ('work/<int:work_id>/ppe-stations', finance_stations.ppe_read),
    ('work/<int:work_id>/schedules-stations', finance_stations.schedules_read),
    ('work/<int:work_id>/forecast-stations', finance_stations.forecast_read),
    ('work/<int:work_id>/station-record', finance_stations.station_record),
    ('work/<int:work_id>/schedule-reply', finance_stations.schedule_reply),
    ('projects/<uuid:case_id>/asset-registers', assets.registers, assets.capture),
    ('projects/<uuid:case_id>/asset-registers/<int:register_id>/dates', assets.record_dates),
    ('work/<int:work_id>/assets', assets.detail),
    ('work/<int:work_id>/assets/opening-proof', assets.opening_file, assets.attach_opening),
    ('work/<int:work_id>/assets/date-proofs/<int:fact_id>', assets.date_file),
    ('projects/<uuid:case_id>/finance-readings', finance_readings.upload),
    ('projects/<uuid:case_id>/finance-readings/<int:reading_id>', finance_readings.read, finance_readings.resolve),
    ('projects/<uuid:case_id>/finance-readings/<int:reading_id>/approval', finance_readings.approve),
    ('projects/<uuid:case_id>/finance-readings/<int:reading_id>/handoff', finance_readings.handoff),
    ('projects/<uuid:case_id>/accounting-intake', accounting.intake_options, accounting.submit),
    ('projects/<uuid:case_id>/accounting-intake/files', accounting.extract_file),
    ('projects/<uuid:case_id>/accounting-intake/<int:receipt_id>', accounting.resume),
    ('projects/<uuid:case_id>/accounting-adjustments/<int:adjustment_id>', accounting.adjustment, accounting.review_adjustment),
    ('projects/<uuid:case_id>/accounting-sources/<int:source_id>/mappings', accounting.map_source),
    ('projects/<uuid:case_id>/accounting-mappings/<int:mapping_id>', accounting.mapping),
    ('work/<int:work_id>/accounting', accounting_work.detail, accounting_work.command),
    ('work/<int:work_id>/accounting/corrected-extract', accounting_work.upload_correction),
    ('work/<int:work_id>/accounts-stations', accounts_stations.detail, accounts_stations.command),
    ('work/<int:work_id>/accounts-stations/files', accounts_stations.attach),
    ('work/<int:work_id>/forecast', forecasting.detail, forecasting.command),
    ('work/<int:work_id>/forecast/disclosure', forecasting.disclosure),
    ('work/<int:work_id>/forecast/actuals/<str:month>', forecasting.month, forecasting.leave_unmatched),
    ('work/<int:work_id>/forecast/observations', forecasting.observe_delivery),
    ('work/<int:work_id>/forecast/observations/<int:observation_id>', forecasting.delivery_proof),
    ('work/<int:work_id>/forecast/lifecycle', forecasting.lifecycle),
    ('work/<int:work_id>/change', changes.detail, changes.command),
    ('work/<int:work_id>/change/document-check', pmo_document_checks.ordinary),
    ('projects/<uuid:case_id>/ordinary-changes', changes.register, changes.intake),
    ('projects/<uuid:case_id>/modules', changes.modules),
    ('projects/<uuid:case_id>/change-versions/<int:version_id>', changes.version),
    ('projects/<uuid:case_id>/issues', issues.register, issues.capture),
    ('projects/<uuid:case_id>/issues/template', issues.template),
    ('projects/<uuid:case_id>/issues/workbook', issues.workbook, issues.link_workbook),
    ('projects/<uuid:case_id>/issues/workbook/check', issues.check_workbook),
    ('projects/<uuid:case_id>/issues/import', issues.import_workbook),
    ('projects/<uuid:case_id>/issues/screenshots', issues.upload_screenshot),
    ('projects/<uuid:case_id>/issues/<int:issue_id>', issues.detail, issues.command),
    ('projects/<uuid:case_id>/issues/<int:issue_id>/screenshot', issues.screenshot),
    ('projects/<uuid:case_id>/issues/<int:issue_id>/blocked-milestone', issues.milestone_options, issues.link_milestone),
    ('projects/<uuid:case_id>/issues/<int:issue_id>/assignment', issues.assign),
    ('projects/<uuid:case_id>/issues/<int:issue_id>/team-replies', issues.team_reply),
    ('projects/<uuid:case_id>/issues/<int:issue_id>/messages', issue_communications.index, issue_communications.command),
    ('work/<int:work_id>/issue-followup', issues.work_detail, issues.work_command),
    ('work/<int:work_id>/bid-answers', bid_responses.answers, bid_responses.answer_command),
    ('work/<int:work_id>/bid-clarifications', bid_requirements.clarifications, bid_requirements.capture),
    ('work/<int:work_id>/bid-outcomes', bid_responses.outcomes),
    ('work/<int:work_id>/bid-review', bid_review.detail, bid_review.change),
    ('work/<int:work_id>/bid-pricing', bid_pricing.detail, bid_pricing.adjust),
    ('work/<int:work_id>/security-estimate', bid_pricing.security, bid_pricing.security_command),
    ('work/<int:work_id>/bid-submission', bid_submission.detail, bid_submission.queue),
    ('work/<int:work_id>/bid-submission/pdf/<int:version_id>', bid_submission.pdf),
    ('receipts/<int:receipt_id>/bid-pdf', bid_submission.received_pdf),
    ('projects/<uuid:case_id>/business-unit-intake', business_units.intake_options, business_units.capture),
    ('work/<int:work_id>/business-units', business_units.detail, business_units.command),
    ('work/<int:work_id>/bu-stations', bu_stations.read, bu_stations.act),
    ('work/<int:work_id>/ledger-stations', ledger_stations.read, ledger_stations.act),
    ('projects/<uuid:case_id>/incumbent-resolutions', ledger.collisions, ledger.resolve_collision),
    ('projects/<uuid:case_id>/incumbent-evidence', ledger.evidence),
    ('work/<int:work_id>/incumbent-reference', ledger.detail, ledger.command),
    ('work/<int:work_id>/incumbent-reference/observations', ledger.observe_file),
    ('work/<int:work_id>/incumbent-reference/observations/<int:check_id>', ledger.observation_file),
    ('work/<int:work_id>/payroll-recovery', payroll_sources.recovery),
    ('work/<int:work_id>/minutes', minutes.detail),
    ('work/<int:work_id>/minutes/action-options', minutes.action_options),
    ('work/<int:work_id>/archive-files', archive_files.inventory, archive_files.reserve),
    ('work/<int:work_id>/archive-inventory', archive_files.update_inventory),
    ('work/<int:work_id>/archive-files/<int:job_id>/recovery', archive_files.recover),
    ('work/<int:work_id>/archive-files/rules', archive_files.draft_rules),
    ('work/<int:work_id>/emergency', emergency.detail, emergency.command),
    ('work/<int:work_id>/emergency/document-check', pmo_document_checks.emergency),
    ('work/<int:work_id>/emergency/report.pdf', emergency.report_pdf),
    ('work/<int:work_id>/weekly-report', weekly_reports.detail, weekly_reports.correction),
    ('work/<int:work_id>/weekly-report/prepare', weekly_reports.prepare),
    ('work/<int:work_id>/weekly-report/sent', weekly_reports.record_sent),
    ('work/<int:work_id>/weekly-report/client-answer', weekly_reports.record_answer),
    ('work/<int:work_id>/weekly-report/deck/<int:version_id>', weekly_reports.deck),
    ('work/<int:work_id>/leadership-report', leadership_reports.detail, leadership_reports.correct),
    ('work/<int:work_id>/escalation', escalations.detail, escalations.command),
    ('work/<int:work_id>/engagement', engagements.detail, engagements.command),
    ('work/<int:work_id>/stability', hypercare.detail, hypercare.observe),
    ('work/<int:work_id>/stability/criteria', hypercare.draft_criteria),
    ('work/<int:work_id>/stability/events', hypercare.events, hypercare.record_event),
    ('work/<int:work_id>/minutes/delivery', minutes.operate),
    ('work/<int:work_id>/minutes/confirmation', commands.confirm_minutes),
    ('work/<int:work_id>/minutes/review-request', commands.request_minutes_review),
    ('work/<int:work_id>/minutes/notes', commands.renew_minutes_notes),
    ('work/<int:work_id>/minutes/sent', commands.record_minutes_sent),
    ('work/<int:work_id>/minutes/client-answer', commands.record_minutes_answer),
    ('work/<int:work_id>/bid-pack', commands.bid_pack, commands.save_bid_pack),
    ('work/<int:work_id>/bid-pack/review-request', commands.request_bid_review),
    ('work/<int:work_id>/bid-pack/portal-receipt', bid_delivery.portal, bid_delivery.record_portal),
    ('work/<int:work_id>/bid-outcomes/<int:outcome_id>/followup', bid_delivery.followup, bid_delivery.followup_command),
    ('work/<int:work_id>/rfp-outcome', commands.bid_outcome),
    ('tasks/<int:task_id>', work.task),
    ('tasks/<int:task_id>/claim', work.claim),
    ('tasks/<int:task_id>/invoice-identity', work.invoice_identity),
    ('tasks/<int:task_id>/decision', work.decision),
    ('tasks/<int:task_id>/comments', corrections.invoice_comment),
    ('overview', workspaces.overview),
    ('payments', finance_operations.payments),
    ('month-end', finance_operations.company_close),
    ('projects', workspaces.projects),
    ('projects/<uuid:case_id>', workspaces.project),
    ('projects/<uuid:case_id>/money', workspaces.money),
    ('projects/<uuid:case_id>/billing-invoices/<int:invoice_id>', workspaces.billing_invoice),
    ('projects/<uuid:case_id>/billing-invoices/<int:invoice_id>/pdf', invoice_dispatch.download),
    ('projects/<uuid:case_id>/billing-invoices/<int:invoice_id>/send', invoice_dispatch.dispatch),
    ('projects/<uuid:case_id>/commercial-response', commercial.desk, commercial.command),
    ('projects/<uuid:case_id>/commercial-response/files', commercial.upload),
    ('projects/<uuid:case_id>/commercial-response/<int:evidence_id>/files/<int:upload_id>', commercial.download),
    ('projects/<uuid:case_id>/commercial-response/sent/<int:record_id>/proof', commercial.sent_proof),
    ('projects/<uuid:case_id>/financial-corrections', financial_corrections.options, financial_corrections.command),
    ('projects/<uuid:case_id>/payment-controls', payment_controls.options, payment_controls.command),
    ('projects/<uuid:case_id>/costing', costing.options, costing.command),
    ('projects/<uuid:case_id>/costing/sources/<str:kind>/<int:record_id>', costing.source),
    ('projects/<uuid:case_id>/costing/calculations/<int:run_id>', costing.calculation),
    ('projects/<uuid:case_id>/costing/proposals/<int:proposal_id>', costing.proposal, costing.decide_proposal),
    ('projects/<uuid:case_id>/payment-controls/assessments/<int:assessment_id>', payment_controls.assessment),
    ('projects/<uuid:case_id>/payment-controls/exceptions/<int:request_id>', payment_controls.exception),
    ('projects/<uuid:case_id>/emergency-intake', emergency.incidents, emergency.request_change),
    ('projects/<uuid:case_id>/emergency-start', emergency.start_one_step),
    ('projects/<uuid:case_id>/emergency-intake/<int:version_id>', emergency.classification, emergency.classify),
    ('projects/<uuid:case_id>/emergency-outcomes/<int:outcome_id>/followups', emergency.followups, emergency.followup_command),
    ('projects/<uuid:case_id>/emergency-outcomes/<int:outcome_id>/followups/<int:followup_id>', emergency.followup_options),
    ('projects/<uuid:case_id>/authority-recoveries', authority_recovery.collection, authority_recovery.command),
    ('projects/<uuid:case_id>/authority-recoveries/<int:request_id>', authority_recovery.detail),
    ('projects/<uuid:case_id>/escalation-register', escalations.register, escalations.prepare),
    ('projects/<uuid:case_id>/escalation-register/<int:request_id>', escalations.request_record),
    ('projects/<uuid:case_id>/escalation-start', escalations.start_options, escalations.start_one_step),
    ('projects/<uuid:case_id>/escalation-start/suggestion', escalations.start_suggestion),
    ('projects/<uuid:case_id>/financial-corrections/<str:kind>/<int:record_id>', financial_corrections.detail),
    ('projects/<uuid:case_id>/cash-lots/<int:lot_id>', financial_corrections.lot_details),
    ('projects/<uuid:case_id>/month-end', workspaces.close),
    ('projects/<uuid:case_id>/month-end/receivables', finance_operations.capture_close),
    ('projects/<uuid:case_id>/invoices/<int:issue_id>/reminder', reminders.detail, reminders.draft),
    ('projects/<uuid:case_id>/invoices/<int:issue_id>/short-payment', short_payments.detail, short_payments.command),
    ('projects/<uuid:case_id>/invoices/<int:issue_id>/reminder/actions', reminders.command),
    ('setup/<uuid:case_id>/payment-reminder-rules', reminders.rule_options, reminders.draft_rule),
    ('projects/<uuid:case_id>/invoices/<int:issue_id>/payments', bank_payments.options, bank_payments.report),
    ('projects/<uuid:case_id>/invoices/<int:issue_id>/payments/<int:receipt_id>', bank_payments.detail),
    ('projects/<uuid:case_id>/invoices/<int:issue_id>/payments/<int:receipt_id>/proof/<str:kind>', bank_payments.proof),
    ('projects/<uuid:case_id>/invoices/<int:issue_id>/payments/<int:receipt_id>/reported-amount', bank_payments.supply_amount),
    ('projects/<uuid:case_id>/invoices/<int:issue_id>/payments/<int:receipt_id>/verification', bank_payments.verify),
    ('projects/<uuid:case_id>/invoices/<int:issue_id>/payments/<int:receipt_id>/allocations', bank_payments.allocate),
    ('projects/<uuid:case_id>/hr', workspaces.hr),
    ('projects/<uuid:case_id>/payroll/requests', payroll_sources.requests, payroll_sources.create_request),
    ('projects/<uuid:case_id>/payroll/requests/needs', payroll_sources.need_file),
    ('projects/<uuid:case_id>/payroll/requests/<int:request_id>/inputs', payroll_sources.imports, payroll_sources.upload),
    ('projects/<uuid:case_id>/payroll/requests/<int:request_id>/template', payroll_sources.template),
    ('projects/<uuid:case_id>/payroll/requests/<int:request_id>/start-choices', payroll_sources.start_choices),
    ('projects/<uuid:case_id>/payroll/<slug:kind>/<int:record_id>/working-rows', payroll_sources.working_rows),
    ('projects/<uuid:case_id>/meetings', meeting_records.collection, meeting_records.record),
    ('projects/<uuid:case_id>/meetings/options', meeting_records.options),
    ('projects/<uuid:case_id>/meetings/<int:meeting_id>', meeting_records.detail),
    ('projects/<uuid:case_id>/meetings/<int:meeting_id>/actions', meeting_records.link_action),
    ('projects/<uuid:case_id>/actions/create', meeting_records.create_action),
    ('projects/<uuid:case_id>/actions/<int:item_id>', project_operations.action, project_operations.update_action),
    ('projects/<uuid:case_id>/change-milestone-link', project_operations.stage_options, project_operations.link_stage),
    ('projects/<uuid:case_id>/milestones/completions', project_operations.milestone_options, project_operations.record_milestone),
    ('projects/<uuid:case_id>/milestones/<int:milestone_id>', project_operations.milestone),
    ('projects/<uuid:case_id>/planning', planning.detail, planning.command),
    ('projects/<uuid:case_id>/planning/department-inputs', planning.record_input),
    ('projects/<uuid:case_id>/planning/effort-review', planning.review_effort),
    ('projects/<uuid:case_id>/planning/source-clarifications', planning.sources, planning.clarify),
    ('projects/<uuid:case_id>/validation-intake', validation_intake.options, validation_intake.capture),
    ('projects/<uuid:case_id>/validation-intake/<int:package_id>', validation_intake.detail, validation_intake.command),
    ('projects/<uuid:case_id>/validation-acceptance/<int:review_id>', validation_intake.receipt),
    ('projects/<uuid:case_id>/delivery/<int:dossier_id>/closure-checklist', closure.checklist),
    ('projects/<uuid:case_id>/delivery-overview', delivery.overview),
    ('projects/<uuid:case_id>/delivery/<int:dossier_id>/support-contract', support_contract.read, support_contract.change),
    ('projects/<uuid:case_id>/delivery/<int:dossier_id>/finance-confirmation', closure.finance_options,
     closure.finance_confirmation),
    ('projects/<uuid:case_id>/delivery/<int:dossier_id>/client-testing', client_uat.desk, client_uat.command),
    ('projects/<uuid:case_id>/delivery/<int:dossier_id>/client-testing/pack', client_uat.pack_desk, client_uat.pack_command),
    ('projects/<uuid:case_id>/delivery/<int:dossier_id>/client-testing/pack/<int:pack_id>/<str:side>', client_uat.pack_download),
    ('projects/<uuid:case_id>/delivery/<int:dossier_id>/client-testing/files', client_uat.upload),
    ('projects/<uuid:case_id>/delivery/<int:dossier_id>/client-testing/<int:response_id>/files/<int:upload_id>', client_uat.download),
    ('projects/<uuid:case_id>/<slug:tab>', workspaces.project_tab),
    ('clients', clients.directory),
    ('clients/groups/<str:group>', clients.group),
    ('clients/<uuid:case_id>', workspaces.client),
    ('clients/<uuid:case_id>/contacts', workspaces.save_contact),
    ('clients/<uuid:case_id>/contacts/history', clients.contact_history),
    ('clients/<uuid:case_id>/contacts/options', clients.contact_options),
    ('clients/<uuid:case_id>/project-people', client_records.named_people, client_records.save_person),
    ('clients/<uuid:case_id>/billing-identities', client_records.billing_identities, client_records.save_identity),
    ('clients/<uuid:case_id>/workspace-link', client_records.workspace_links, client_records.propose_link),
    ('clients/<uuid:case_id>/workspace-link/<int:evidence_id>/confirmation', client_records.confirm_link),
    ('setup/<uuid:case_id>/delegations', workspaces.delegations),
    ('setup/<uuid:case_id>/delegations/options', setup.delegation_options),
    ('setup/<uuid:case_id>/delegations/drafts', setup.draft_delegation),
    ('setup/<uuid:case_id>/rules', setup.rules),
    ('setup/<uuid:case_id>/costing-rule', costing_setup.costing_rule, costing_setup.command),
    ('setup/<uuid:case_id>/costing-workbook', costing_setup.download_workbook, costing_setup.upload_workbook),
    ('setup/<uuid:case_id>/costing-workbook/check', costing_setup.check_workbook),
    ('setup/<uuid:case_id>/pre-sale-decisions', presale_setup.presale_decisions, presale_setup.presale_command),
    ('setup/<uuid:case_id>/execution-settings', execution_settings.execution_settings_view),
    ('setup/<uuid:case_id>/business-units', business_unit_setup.business_units, business_unit_setup.save_business_units),
    ('setup/<uuid:case_id>/decision-proofs', setup.decision_proof),
    ('setup/<uuid:case_id>/decision-appointments', policy_reviews.appointments, policy_reviews.draft_appointments),
    ('setup/<uuid:case_id>/policy-configurations', policy_reviews.versions, visibility_settings.draft_envelope),
    ('setup/<uuid:case_id>/policy-configurations/references', visibility_settings.register_policy_reference),
    ('setup/<uuid:case_id>/policy-configurations/typed-drafts', visibility_settings.draft_policy),
    ('setup/<uuid:case_id>/policy-configurations/<int:configuration_id>/review', policy_reviews.review),
    ('setup/<uuid:case_id>/hr-field-visibility', visibility_settings.visibility, visibility_settings.propose),
    ('setup/<uuid:case_id>/hr-field-visibility/<int:configuration_id>', visibility_settings.field_review, visibility_settings.decide),
    ('setup/<uuid:case_id>/policy-scopes', scoped_policy.catalogue, scoped_policy.command),
    ('setup/<uuid:case_id>/policy-impact', scoped_policy.impacts, scoped_policy.capture),
    ('setup/<uuid:case_id>/policy-impact/<int:assessment_id>', scoped_policy.assessment, scoped_policy.review),
    ('setup/<uuid:case_id>/policy-impact/records/<int:configuration_id>/<str:domain>', scoped_policy.impact_records),
    ('setup/scopes', setup.scope_options),
    ('setup/primary-roles', roles.built_ins),
    ('setup/<uuid:case_id>/primary-roles', roles.catalogue, roles.create),
    ('setup/<uuid:case_id>/teams', roles.team_list, roles.team_create),
    ('setup/<uuid:case_id>/people/<int:person_id>/primary-role', roles.review, roles.apply),
    ('setup/<uuid:case_id>/people/<int:person_id>/team-scope', roles.preview_scope, roles.apply_scope),
    ('setup/<uuid:case_id>/team-decisions', role_work.assign_factory_review),
    ('setup/<uuid:case_id>/finance-reviews', finance_reviews.options, finance_reviews.assign),
    ('me/workspaces/<uuid:case_id>/primary-role', roles.own),
    ('role-dashboard', role_work.dashboard),
    ('role-work/<int:assignment_id>', role_work.detail),
    ('role-work/<int:assignment_id>/actions', role_work.action),
    ('role-work/<int:assignment_id>/decision', role_work.decide),
    ('projects/<uuid:case_id>/assistant/business-unit-reports/<int:report_id>', agents.business_unit_report),
    ('projects/<uuid:case_id>/assistant/shared-bids/<int:bid_id>/releases/<int:sharing_id>', agents.shared_bid),
    ('assistant/conversations', agents.conversations, agents.start_conversation),
    ('assistant/conversations/<uuid:conversation_id>', agents.conversation),
    ('assistant/conversations/<uuid:conversation_id>/messages', agents.message),
    ('assistant/conversations/<uuid:conversation_id>/organize', agents.organize_conversation),
    ('assistant/turns/<uuid:turn_id>', agents.chat_turn),
    ('assistant/turns/<uuid:turn_id>/download', agents.chat_download),
    ('assistant/turns/<uuid:turn_id>/invoice.pdf', agents.chat_invoice_pdf),
    ('assistant/turns/<uuid:turn_id>/transfer', agents.transfer),
    ('assistant/turns/<uuid:turn_id>/draft', assistant_drafts.read, assistant_drafts.save),
    ('assistant/turns/<uuid:turn_id>/draft-options', assistant_drafts.source_options),
    ('assistant/turns/<uuid:turn_id>/start', assistant_drafts.start),
    ('cases/<uuid:case_id>/files', agents.uploads, agents.upload),
    ('cases/<uuid:case_id>/files/<int:upload_id>/drafts', agents.queue),
    ('cases/<uuid:case_id>/file-drafts/<int:job_id>', agents.job),
    ('cases/<uuid:case_id>/file-drafts/<int:job_id>/review', agents.review),
    ('cases/<uuid:case_id>/file-drafts/<int:job_id>/recover', agents.recover),
    ('cases/<uuid:case_id>/file-drafts/<int:job_id>/handoff', agents.handoff),
    ('notifications', notifications.inbox),
    ('notifications/<str:notification_id>/read', notifications.mark_read),
    ('me/alert-preferences', notifications.preferences, notifications.save_preferences),
)
PATH_PARAMETER = re.compile(r'<(int|uuid|slug|str):([a-z_]+)>')
PARAMETER_TYPES = {'int': ID, 'uuid': UUID, 'slug': TEXT, 'str': TEXT}
NEXT_STEP = {'oneOf': [
    obj({'action': {'const': 'start_line'}, 'line': TEXT, 'case_id': UUID}),
    obj({'action': {'const': 'open_work'}, 'work_id': ID}),
    obj({'action': {'const': 'ask_person'}, 'name': nullable(TEXT), 'role': nullable(TEXT)}),
    obj({'action': {'const': 'open_project'}, 'case_id': UUID}),
], 'description': 'What the person can do about a refused request, when the next step is known.'}
ERROR = obj({'code': {**TEXT, 'description': 'Stable refusal code. Start work codes: ' + ', '.join(START_REFUSAL_CODES) + '.'},
             'message': TEXT, 'fields': array(obj({'name': TEXT, 'message': TEXT})), 'next': NEXT_STEP},
            optional=('fields', 'next'))
ERROR_RESPONSES = {
    '400': 'The request could not be read.',
    '401': 'Sign in with a current Django session.',
    '403': 'Permission or CSRF verification failed.',
    '404': 'The record is unavailable or outside the current user’s access.',
    '405': 'The HTTP method is unavailable on this route.',
    '409': 'A version, state or idempotency conflict requires current readback.',
    '413': 'The request exceeds the application size limit.',
    '415': 'The request uses the wrong content type.',
    '422': 'A field, workflow prerequisite or required configuration needs attention.',
    '429': 'The request reached its current rate or submission limit.',
    '500': 'An unexpected application error occurred.',
    '503': 'A dependency or bounded read is unavailable. Check current state before retrying.',
}
READ_ERRORS = ('400', '401', '403', '404', '405', '409', '422', '500', '503')
WRITE_ERRORS = (*READ_ERRORS, '413', '415', '429')


def dispatch(handlers):
    methods = {view.operation['method']: view for view in handlers}
    if 'GET' in methods:
        methods['HEAD'] = methods['GET']

    def view(request, **values):
        if any(type(value) is int and not 1 <= value <= ID['maximum'] for value in values.values()):
            return missing()
        handler = methods.get(request.method)
        if handler is None:
            response = error(405, 'method_not_allowed', 'The requested method is unavailable.')
            response['Allow'] = ', '.join(sorted(methods))
            return response
        return handler(request, **values)

    view.api_handlers = methods
    return view


def json_content(schema):
    return {'application/json': {'schema': schema}}


def operation_id(handler):
    return f'{handler.__module__.split(".")[-1]}_{handler.__name__}'


def contract():
    paths = {}
    for route, *handlers in ROUTES:
        path_name = PREFIX + PATH_PARAMETER.sub(r'{\2}', route)
        operations = {}
        for handler in handlers:
            info = handler.operation
            method = info['method']
            path_params = [
                {'name': key, 'in': 'path', 'required': True,
                 'schema': info['path_parameters'].get(key, PARAMETER_TYPES[kind])}
                for kind, key in PATH_PARAMETER.findall(route)
            ]
            errors = WRITE_ERRORS if method == 'POST' else READ_ERRORS
            if not info['authenticated']:
                errors = tuple(code for code in errors if code != '401')
            operation = {'summary': info['summary'], 'operationId': operation_id(handler),
                         'parameters': path_params + [
                             {'name': name, 'in': 'query', 'required': name in info['required_query'], 'schema': schema}
                             for name, schema in info['query'].items()
                         ], 'responses': {
                             str(info['status']): {'description': 'Success',
                                                   'content': {info['media_type']: {'schema': info['response']}}},
                             **{code: {'$ref': f'#/components/responses/Http{code}'} for code in sorted(errors)},
                             'default': {'description': 'Request or domain error',
                                         'content': json_content({'$ref': '#/components/schemas/Error'})},
                         }}
            if not info['authenticated']:
                operation['security'] = []
            if method == 'POST':
                operation['parameters'].append({'name': 'X-CSRFToken', 'in': 'header', 'required': True, 'schema': TEXT})
                media_type = 'multipart/form-data' if info['multipart'] else 'application/json'
                operation['requestBody'] = {'required': True, 'content': {media_type: {'schema': info['request']}}}
            operations[method.lower()] = operation
        paths[path_name] = operations
    paths[PREFIX + 'integrations/quickbooks/callback'] = {'get': {
        'operationId': 'intuit_callback', 'summary': 'Return to Admin Setup after Intuit consent in the same session',
        'parameters': [{'name': name, 'in': 'query', 'required': name == 'state', 'schema': TEXT}
                       for name in ('state', 'realmId', 'code', 'error')],
        'responses': {'302': {'description': 'Return to Setup with a non-sensitive outcome',
                              'headers': {'Location': {'schema': TEXT}}}},
    }}
    return {
        'openapi': '3.1.0', 'info': {'title': 'PSL Operations Factory live API', 'version': '1.142.0',
            'description': 'Use the current same-origin Django session. Read the CSRF token from GET /api/v1/session or '
                           'GET /api/v1/me. Use the typed API routes for the Next.js app.'},
        'security': [{'Session': []}], 'paths': paths,
        'components': {
            'schemas': {'Error': ERROR},
            'responses': {f'Http{code}': {'description': description,
                          'content': json_content({'$ref': '#/components/schemas/Error'})}
                          for code, description in ERROR_RESPONSES.items()},
            'securitySchemes': {
                'Session': {'type': 'apiKey', 'in': 'cookie', 'name': settings.SESSION_COOKIE_NAME,
                            'description': 'Sign in via POST /api/v1/session on the same origin.'},
            },
        },
    }


@require_safe
def schema(request):
    if os.getenv('PSL_ENV') == 'production' and os.getenv('PSL_PUBLIC_OPENAPI') != '1':
        if not request.user.is_authenticated or not request.user.is_active:
            return error(401, 'unauthenticated', 'Sign in to read the API schema.')
    return JsonResponse(contract())


def unknown(request):
    return missing()


urlpatterns = [
    path('integrations/quickbooks/callback', dispatch([intuit.callback]), name='intuit_callback'),
    path('openapi.json', schema, name='factory_api_schema'),
    *(path(route, dispatch(handlers)) for route, *handlers in ROUTES),
    re_path(r'^.*$', unknown),
]
