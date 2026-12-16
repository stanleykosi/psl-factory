"""P56 private intake services and authenticated change readback."""
from tests import current_factory_checks as factory_api
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from apps.core.models import Audit
from apps.identity.models import Grant
from apps.agents.models import AgentRun
from apps.pmo.models import ChangeAuthorization, ChangeVersion
from apps.workflows import factory_change_intake as intake
from apps.workflows.models import ChangeIntakeConfirmation
from tests.helpers import rev, setup_case
from tests.test_change_intake import IntakeFixture, BODY, fields


def check_private_confirmation(test, panel, binding):
    """The PM can see this classification, but the ordinary register lists public sources only."""
    test.assertEqual(panel['status'], 'PM classification recorded')
    test.assertEqual(panel['binding'].version_id, binding.version_id)
    test.assertEqual(panel['binding'].version.change.current_id, binding.version_id)
    registered = factory_api.read(test, f'projects/{test.case.pk}/ordinary-changes')
    test.assertNotIn(binding.version_id, [item['version_id'] for item in registered['records']])
    test.assertNotIn(binding.version.evidence_id, [item['id'] for item in registered['evidence']])


class FactoryChangeIntakeTests(IntakeFixture, TestCase):
    def setUp(self):
        super().setUp(); self.client.force_login(self.actor)

    def test_receive_extract_pm_edit_confirm_redirects_to_existing_factory(self):
        before = rev(self.case)
        self.assertFalse(intake.pending_intakes(self.actor))
        self.assertEqual(rev(self.case), before)
        receipt = intake.receive(self.actor, self.case.pk, 'http-1', BODY, 'synthetic:request', before)
        self.assertEqual(receipt, Audit.objects.get(action=intake.RECEIVED))
        self.assertIn('Synthetic client', intake.projection(self.actor, receipt)['source'].body)
        self.assertFalse(ChangeVersion.objects.exists())
        run = self.extract(receipt)
        self.assertEqual(run, AgentRun.objects.get(process_id='P56'))
        panel = intake.projection(self.actor, receipt)
        self.assertEqual(panel['run'].result['fields']['date_raised']['value'], '2026-01-02')
        binding = self.confirm(receipt, run, values=fields(description='PM edited the view scope'))
        self.assertEqual(binding, ChangeIntakeConfirmation.objects.get(receipt=receipt))
        self.assertIsNotNone(binding.work_id)
        self.assertEqual(binding.version.description, 'PM edited the view scope')
        self.assertEqual(binding.payload['fields']['requestor'], 'Synthetic client')
        self.assertFalse(ChangeAuthorization.objects.exists())
        detail = factory_api.read(self, f'work/{binding.work_id}/change')
        self.assertEqual(detail['change_version_id'], binding.version_id)

    def test_missing_required_fields_and_stale_edit_render_without_native_write(self):
        receipt = self.receive()
        with self.assertRaisesMessage(ValidationError, 'Supply requestor'):
            self.confirm(receipt, values=fields(requestor=''))
        self.assertFalse(ChangeVersion.objects.exists())
        with self.assertRaisesMessage(ValidationError, 'STALE_VERSION'):
            self.confirm(receipt, expected=rev(self.case) - 1)
        self.assertFalse(ChangeVersion.objects.exists())

    def test_manual_pm_capture_does_not_require_agent_success(self):
        receipt = self.receive(body='Please discuss the revised scope; details are incomplete.')
        self.confirm(receipt)
        binding = ChangeIntakeConfirmation.objects.get(receipt=receipt)
        self.assertIsNone(binding.extraction_id); self.assertFalse(AgentRun.objects.exists())
        self.assertFalse(ChangeAuthorization.objects.exists())

    def test_get_head_never_extract_confirm_or_change_revision(self):
        receipt = self.receive(); before = rev(self.case); audits = Audit.objects.count()
        selected = intake.receipt_for(self.actor, self.case, receipt.pk)
        self.assertTrue(intake.projection(self.actor, selected)['can_extract'])
        self.assertIn(selected, intake.pending_intakes(self.actor))
        self.assertEqual(rev(self.case), before); self.assertEqual(Audit.objects.count(), audits)
        self.assertFalse(AgentRun.objects.exists()); self.assertFalse(ChangeIntakeConfirmation.objects.exists())

    def test_missing_domain_read_hides_private_source_even_with_generic_access(self):
        receipt = self.receive(body=BODY+'\nPRIVATE_P56_SOURCE_SENTINEL'); self.extract(receipt)
        Grant.objects.filter(case=self.case, user=self.actor, action='change.read').update(active=False)
        with self.assertRaises(PermissionDenied):
            intake.receipt_for(self.actor, self.case, receipt.pk)
        with self.assertRaises(PermissionDenied):
            intake.projection(self.actor, receipt)
        self.assertNotIn(receipt, intake.pending_intakes(self.actor))
        generic = factory_api.read(self, f'projects/{self.case.pk}')
        self.assertNotIn('PRIVATE_P56_SOURCE_SENTINEL', str(generic))
        self.assertNotIn('synthetic-p56-extraction-v1', str(generic))
        self.assertFalse(factory_api.public_runs(self.actor, self.case).filter(process_id='P56').exists())
        with self.assertRaises(PermissionDenied):
            self.confirm(receipt)
        self.assertFalse(ChangeIntakeConfirmation.objects.exists())

    def test_cross_case_receipt_is_not_readable_through_other_project(self):
        receipt = self.receive(); _, other = setup_case(username='other-project')
        for action in Grant.objects.filter(case=self.case, user=self.actor).values_list('action', flat=True):
            Grant.objects.create(case=other, user=self.actor, action=action)
        with self.assertRaisesMessage(ValidationError, 'same-project change intake receipt'):
            intake.receipt_for(self.actor, other, receipt.pk)

    def test_correct_then_cancel_preserves_both_sources(self):
        receipt = self.receive()
        successor = intake.receive(self.actor, self.case.pk, 'http-corrected', BODY + '\nCorrected original request',
                                   'synthetic:corrected', rev(self.case), receipt.pk, 'Requester clarified the wording')
        self.assertEqual(intake.projection(self.actor, receipt)['successor'], successor)
        intake.cancel(self.actor, self.case.pk, successor.pk, rev(self.case), 'Requester withdrew')
        self.assertEqual(intake.source(receipt).body, BODY)
        self.assertIn('Corrected original request', intake.source(successor).body)
        self.assertFalse(intake.projection(self.actor, successor)['can_confirm'])
        self.assertFalse(ChangeVersion.objects.exists())

    def test_primary_queue_links_pending_receipt_without_body_or_read_side_effect(self):
        receipt = self.receive(body=BODY+'\nPRIVATE_QUEUE_BODY_SENTINEL')
        self.extract(receipt); before = rev(self.case); audits = Audit.objects.count()
        pending = intake.pending_intakes(self.actor)
        self.assertIn(receipt, pending)
        metadata = [item.data for item in pending]
        self.assertNotIn('PRIVATE_QUEUE_BODY_SENTINEL', str(metadata))
        self.assertNotIn('Add a reconciliation view', str(metadata))
        self.assertEqual(rev(self.case), before); self.assertEqual(Audit.objects.count(), audits)
        Grant.objects.filter(case=self.case, user=self.actor, action='change.read').update(active=False)
        self.assertNotIn(receipt, intake.pending_intakes(self.actor))

    def test_emergency_confirmation_links_native_controls_without_ordinary_work(self):
        from apps.core.services import add_evidence
        from apps.workflows.models import FactoryWork
        receipt = self.receive()
        incident = add_evidence(self.actor, self.case.pk, 'incident', 'Synthetic outage', 'synthetic:test')
        self.confirm(receipt, values=fields(category='Emergency', incident_id=incident.pk))
        binding = ChangeIntakeConfirmation.objects.get(receipt=receipt)
        self.assertIsNone(binding.work_id); self.assertFalse(FactoryWork.objects.exists())
        confirmed = intake.projection(self.actor, receipt)['binding']
        self.assertEqual(confirmed.version.category, 'Emergency')
        self.assertEqual(confirmed.payload['fields']['incident_id'], incident.pk)
        self.assertFalse(ChangeAuthorization.objects.exists())

    def test_native_revision_links_existing_work_and_requires_explicit_source_correction(self):
        from apps.workflows.models import FactoryWork
        first = self.confirm(self.receive()); receipt = self.receive('http-native-revision')
        self.confirm(receipt, values=fields(predecessor_version_id=first.version_id,
                                            description='PM clarified a native revision'))
        binding = ChangeIntakeConfirmation.objects.get(receipt=receipt)
        self.assertIsNone(binding.work_id); self.assertEqual(FactoryWork.objects.count(), 1)
        self.assertEqual(intake.projection(self.actor, receipt)['followup_work'].pk, first.work_id)
        self.assertFalse(intake.projection(self.actor, receipt)['followup_blocker'])
        self.assertNotEqual(binding.version_id, first.version_id)
        first.work.refresh_from_db()
        from apps.workflows import factory_change
        self.assertEqual(factory_change.source(first.work, self.actor, current=False)[0], first.version)
        with self.assertRaisesMessage(ValidationError, 'explicitly select the new native revision'):
            factory_change.source(first.work, self.actor)
        self.assertFalse(ChangeAuthorization.objects.exists())

    def test_http_receive_preserves_original_whitespace_bytes(self):
        import hashlib
        body = '\n  '+BODY+'  \n\n'; origin = '  synthetic:exact-origin  '
        intake.receive(self.actor, self.case.pk, 'exact-http', body, origin, rev(self.case))
        receipt = Audit.objects.get(action=intake.RECEIVED); source = intake.source(receipt)
        self.assertEqual(source.body, body); self.assertEqual(source.source, origin)
        self.assertEqual(source.sha256, hashlib.sha256(body.encode()).hexdigest())

    def test_refresh_receive_preserves_request_updates_revision_and_does_not_submit(self):
        from apps.core.services import add_evidence
        payload = {'key': 'refresh-http', 'body': '\n '+BODY+' \n', 'origin': ' synthetic:origin ',
                   'case_revision': rev(self.case)}
        add_evidence(self.actor, self.case.pk, 'note', 'Concurrent update', 'synthetic:test')
        before = rev(self.case); audits = Audit.objects.count()
        with self.assertRaisesMessage(ValidationError, 'STALE_VERSION'):
            intake.receive(self.actor, self.case.pk, payload['key'], payload['body'], payload['origin'], payload['case_revision'])
        self.assertEqual(Audit.objects.count(), audits); self.assertEqual(rev(self.case), before)
        self.assertFalse(Audit.objects.filter(action=intake.RECEIVED).exists())
        receipt = intake.receive(self.actor, self.case.pk, payload['key'], payload['body'], payload['origin'], before)
        self.assertEqual(intake.source(receipt).body, payload['body'])
        self.assertEqual(intake.source(receipt).source, payload['origin'])
        self.assertEqual(receipt.data['key'], payload['key'])
        self.assertEqual(Audit.objects.filter(action=intake.RECEIVED).count(), 1)

    def test_refresh_confirmation_retains_pm_edits_and_selects_latest_extraction_without_confirming(self):
        receipt = self.receive()
        values = fields(description='PM_EDITED_DESCRIPTION_SENTINEL', requestor='PM corrected requestor',
                        category_basis='PM independently checked classification')
        note = 'PM_EDITED_NOTE_SENTINEL'
        original = rev(self.case)
        run = self.extract(receipt); before = rev(self.case); audits = Audit.objects.count()
        with self.assertRaisesMessage(ValidationError, 'STALE_VERSION'):
            intake.confirm(self.actor, self.case.pk, receipt.pk, None, values, note, original)
        panel = intake.projection(self.actor, receipt)
        self.assertEqual(panel['run'], run)
        self.assertTrue(panel['can_confirm'])
        self.assertEqual(Audit.objects.count(), audits); self.assertEqual(rev(self.case), before)
        self.assertFalse(ChangeVersion.objects.exists()); self.assertFalse(ChangeIntakeConfirmation.objects.exists())
        intake.confirm(self.actor, self.case.pk, receipt.pk, panel['run'].pk, values, note, before)
        binding = ChangeIntakeConfirmation.objects.get(receipt=receipt)
        self.assertEqual(binding.extraction_id, run.pk)
        self.assertEqual(binding.payload['fields'], values)
        self.assertEqual(binding.version.description, values['description'])
        self.assertEqual(binding.payload['note'], note)

    def test_refresh_correction_preserves_source_and_reason_without_replacement(self):
        from apps.core.services import add_evidence
        receipt = self.receive()
        payload = {'action': 'correct', 'case_revision': rev(self.case), 'key': 'refresh-corrected',
                   'body': '\n '+BODY+'\nCorrected source  \n', 'origin': ' synthetic:corrected ',
                   'correction_reason': 'CORRECTION_REASON_RETAINED_SENTINEL'}
        add_evidence(self.actor, self.case.pk, 'note', 'Concurrent update', 'synthetic:test')
        before = rev(self.case); audits = Audit.objects.count()
        def correct(expected):
            return intake.receive(self.actor, self.case.pk, payload['key'], payload['body'], payload['origin'],
                                  expected, receipt.pk, payload['correction_reason'])

        with self.assertRaisesMessage(ValidationError, 'STALE_VERSION'):
            correct(payload['case_revision'])
        self.assertIsNone(intake.projection(self.actor, receipt)['successor'])
        self.assertEqual(Audit.objects.count(), audits); self.assertEqual(rev(self.case), before)
        self.assertEqual(Audit.objects.filter(action=intake.RECEIVED).count(), 1)
        correct(before)
        successor = Audit.objects.get(action=intake.RECEIVED, data__predecessor=receipt.pk)
        self.assertEqual(intake.source(successor).body, payload['body'])
        self.assertEqual(intake.source(successor).source, payload['origin'])
        self.assertEqual(successor.data['reason'], payload['correction_reason'])

    def test_confirmed_fields_and_pm_note_remain_private_to_authorized_change_readers(self):
        receipt = self.receive()
        values = fields(requestor='PRIVATE_REQUESTOR_SENTINEL', description='PRIVATE_DESCRIPTION_SENTINEL')
        intake.confirm(self.actor, self.case.pk, receipt.pk, None, values, 'PRIVATE_PM_NOTE_SENTINEL', rev(self.case))
        binding = ChangeIntakeConfirmation.objects.get(receipt=receipt)
        Grant.objects.filter(case=self.case, user=self.actor, action='change.read').update(active=False)
        page = factory_api.read(self, f'projects/{self.case.pk}')
        for sentinel in ['PRIVATE_REQUESTOR_SENTINEL', 'PRIVATE_DESCRIPTION_SENTINEL', 'PRIVATE_PM_NOTE_SENTINEL']:
            self.assertNotIn(sentinel, str(page))

        with self.assertRaises(PermissionDenied):
            intake.projection(self.actor, receipt)
        factory_api.read(self, f'work/{binding.work_id}', status=404)
        Grant.objects.filter(case=self.case, user=self.actor, action='change.read').update(active=True)
        panel = intake.projection(self.actor, receipt)
        self.assertEqual(panel['binding'].payload['fields']['requestor'], 'PRIVATE_REQUESTOR_SENTINEL')
        self.assertEqual(panel['binding'].payload['note'], 'PRIVATE_PM_NOTE_SENTINEL')
        check_private_confirmation(self, panel, binding)
        factory_api.read(self, f'work/{binding.work_id}')


    def test_cancelled_or_stopping_existing_work_is_classified_but_not_offered_a_restart(self):
        from apps.workflows import factory, factory_change
        from apps.workflows.models import FactoryWork
        for operation in ['cancel_requested', 'cancelled']:
            with self.subTest(operation=operation):
                reference = 'CR-'+operation
                first = self.confirm(self.receive('first-'+operation), values=fields(reference=reference))
                if operation == 'cancel_requested':
                    factory.manage(self.actor, first.work_id, first.work.revision, 'cancel')
                else:
                    factory_change.cancel(self.actor, first.work_id, first.work.revision)
                first.work.refresh_from_db()
                self.assertTrue(first.work.cancel_requested)
                if operation == 'cancelled': self.assertEqual(first.work.status, 'cancelled')
                receipt = self.receive('revision-'+operation)
                binding = self.confirm(receipt, values=fields(reference=reference, predecessor_version_id=first.version_id))
                self.assertIsNone(binding.work_id)
                panel = intake.projection(self.actor, receipt)
                self.assertTrue(panel['followup_blocker']); self.assertEqual(panel['followup_work'].pk, first.work_id)
                self.assertFalse(panel['can_confirm'])
                self.assertFalse(panel['can_manage'])
                check_private_confirmation(self, panel, binding)
                first.work.refresh_from_db(); self.assertTrue(first.work.cancel_requested)
                self.assertEqual(FactoryWork.objects.filter(case=self.case, request__change=binding.version.change_id).count(), 1)


class FactoryChangeIntakeCompletionTests(TestCase):
    """Synthetic native PMO completion from P56; not whole-process acceptance."""
    def setUp(self):
        import json
        from pathlib import Path
        from django.utils import timezone
        from apps.policy.operator_drafts import draft_operator_policy
        from apps.policy.services import transition
        from tests import test_commercial_changes as native_tests
        self.actor, self.case, self.e, self.t = native_tests.fixture(existing=True)
        from .signature_helpers import reaffirm_for
        native_tests.change_roles(self.actor, self.case, self.e['policy_decision'])
        reaffirm_for(self.actor, self.case)
        self.template = native_tests.ChangeExecutionTests.change_template(self)
        value = json.loads(Path('fixtures/factory-change.json').read_text()); value.pop('classification')
        value.update(preparer_id=self.actor.pk, executor_id=self.actor.pk)
        self.profile = draft_operator_policy(self.actor, self.case.pk, 'OPS.factory_change_execution',
                                             value, self.e['policy_decision'].pk, timezone.now())
        transition(self.actor, self.profile.pk, 'validated'); transition(self.actor, self.profile.pk, 'active')
        self.assertFalse(ChangeVersion.objects.exists())
        self.receipt = intake.receive(self.actor, self.case.pk, 'completion-intake', BODY.replace('CR-P56-1', 'CR-001'),
                                      'synthetic:completion-request', rev(self.case))
        self.run = intake.extract_once(self.actor, self.case.pk, self.receipt.pk, rev(self.case))
        self.binding = intake.confirm(self.actor, self.case.pk, self.receipt.pk, self.run.pk,
                                      fields(reference='CR-001', template_id=self.template.pk),
                                      'PM confirmed the exact intake for native controlled change', rev(self.case))
        self.cv = self.binding.version; self.work = self.binding.work; self.source = self.cv.evidence
        self.inputs = {'template_id': self.template.pk, 'authorization_id': None}
        self.assertEqual(ChangeVersion.objects.count(), 1)
        self.assertEqual(self.source.source, 'psl:p56-confirmed-request/v1')

    def start(self, auth=None, version=None):
        # The complete-flow contract must continue this P56-created work, not
        # accidentally log another version or create another factory intake.
        self.assertIsNone(auth); self.assertIsNone(version)
        self.assertEqual(self.work.pk, self.binding.work_id)
        return self.work

    def assessments(self, *args, **kwargs):
        from tests.test_commercial_changes import ControlledChangeTests
        return ControlledChangeTests.assessments(self, *args, **kwargs)

    def authorized(self):
        from tests.test_commercial_changes import ChangeExecutionTests
        return ChangeExecutionTests.authorized(self)

    def ready(self, auth):
        from tests.test_commercial_changes import ChangeExecutionTests
        return ChangeExecutionTests.ready(self, auth)

    def advance(self):
        from tests.test_factory_change import FactoryChangeTests
        return FactoryChangeTests.advance(self)

    def review(self, purpose):
        from tests.test_factory_change import FactoryChangeTests
        return FactoryChangeTests.review(self, purpose)

    def test_private_confirmed_intake_completes_native_assessments_reviews_receipts_and_signed_closure(self):
        from tests.test_factory_change import FactoryChangeTests
        from apps.core.models import Evidence
        from apps.core.evidence_access import public_evidence
        from apps.pmo.models import ChangeClosure
        from apps.workflows.models import FactoryWork
        FactoryChangeTests.test_complete_native_flow_requires_human_assessment_review_execution_signatures_and_receipts(self)
        self.assertEqual(ChangeIntakeConfirmation.objects.count(), 1)
        self.assertEqual(ChangeVersion.objects.count(), 1); self.assertEqual(FactoryWork.objects.count(), 1)
        closure = ChangeClosure.objects.get()
        self.assertEqual(closure.authorization.version_id, self.binding.version_id)
        self.assertEqual(self.cv.assessments.count(), 4)
        self.assertTrue(all(pk == self.source.pk for pk in self.cv.assessments.values_list('evidence_id', flat=True)))
        self.assertFalse(public_evidence(Evidence.objects.all()).filter(pk=self.source.pk).exists())
        self.assertEqual(intake.source(self.receipt).body, BODY.replace('CR-P56-1', 'CR-001'))


    def test_delivered_then_stopped_work_revision_reports_native_followup_without_restart(self):
        from apps.workflows import factory_change
        from apps.documents.models import PublicationReceipt
        from apps.workflows.models import FactoryWork
        self.advance(); auth = self.authorized(); self.work.refresh_from_db()
        factory_change.correct(self.actor, self.work.pk, self.work.revision, rev(self.case), self.cv.pk,
                               dict(self.inputs, authorization_id=auth.pk), 'Select actual authorization')
        self.advance(); self.review('notice'); self.advance()
        delivered = PublicationReceipt.objects.get(publication__factory_work=self.work)
        factory_change.cancel(self.actor, self.work.pk, self.work.revision); self.work.refresh_from_db()
        self.assertEqual(self.work.status, 'followup_needed')
        receipt = intake.receive(self.actor, self.case.pk, 'delivered-followup', BODY.replace('CR-P56-1', 'CR-001'),
                                 'synthetic:followup', rev(self.case))
        binding = intake.confirm(self.actor, self.case.pk, receipt.pk, None,
                                 fields(reference='CR-001', predecessor_version_id=self.cv.pk),
                                 'PM classified a revision after delivery stopped', rev(self.case))
        self.assertIsNone(binding.work_id)
        panel = intake.projection(self.actor, receipt)
        self.assertTrue(panel['followup_blocker']); self.assertEqual(panel['followup_work'].pk, self.work.pk)
        self.client.force_login(self.actor)
        self.assertFalse(panel['can_confirm'])
        self.assertFalse(panel['can_manage'])
        check_private_confirmation(self, panel, binding)
        self.assertTrue(PublicationReceipt.objects.filter(pk=delivered.pk).exists())
        self.work.refresh_from_db(); self.assertEqual(self.work.status, 'followup_needed')
        self.assertTrue(self.work.cancel_requested); self.assertEqual(FactoryWork.objects.count(), 1)
