"""Staff record decisions and receipts for roles with no login (1 Dec decision).

Real services and PostgreSQL; only document delivery uses its existing local adapter.
"""
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.utils import timezone

from apps.core.models import Audit
from apps.core.services import add_evidence
from apps.identity.models import Grant
from apps.pmo import staff_records
from apps.pmo.changes import authorize_change, decide_change
from apps.pmo.models import ChangeAuthorization, ChangeDecision
from apps.policy.services import register_reference
from apps.workflows import factory
from apps.workflows import factory_change as change
from .helpers import activate, rev
from . import test_factory_change as base

REPORTERS = {'Client': 'Sample Client Sponsor', 'Engineering Lead': 'Sample Engineering Lead',
             'Security Manager': 'Sample Security Manager'}


def assign(test, mapping):
    """Replace the project's role assignments with exact {role: user}."""
    refs = []
    for index, (role, user) in enumerate(mapping.items()):
        refs.append(register_reference(test.actor, test.case.pk, f'staff-record:{index}:{timezone.now().timestamp()}',
            'schema:psl/role-assignment/v1', {'role': role, 'user_id': user.pk}, test.e['policy_decision'].pk).ref)
    return activate(test.actor, test.case, 'D05.role_principal_assignments', refs, test.e['policy_decision'])


class StaffRecordedChangeDecisionTests(TestCase):
    def setUp(self):
        # The project starts with nobody assigned to the no-login roles, so signature pins stay current.
        from unittest.mock import patch
        from . import test_commercial_changes as native

        def staffed_roles(actor, case, owner):
            refs = [register_reference(actor, case.pk, 'expanded:' + role, 'schema:psl/role-assignment/v1',
                                       {'role': role, 'user_id': actor.pk}, owner.pk).ref
                    for role in ('PM', 'Head of PMO', 'CEO', 'PMO Lead', 'Product', 'Engineering')]
            return activate(actor, case, 'D05.role_principal_assignments', refs, owner)

        with patch.object(native, 'change_roles', staffed_roles):
            base.FactoryChangeTests.setUp(self)
    start = base.FactoryChangeTests.start
    advance = base.FactoryChangeTests.advance
    assessments = base.FactoryChangeTests.assessments
    change_template = base.FactoryChangeTests.change_template

    def no_login_roles(self, **extra):
        roles = {role: self.actor for role in ('PM', 'Head of PMO', 'CEO', 'PMO Lead', 'Product', 'Engineering')}
        roles.update(extra)
        return assign(self, roles)

    def ready(self):
        self.start()
        self.assessments(cost=False, timeline=True, client=True)
        for role in ('Product', 'Engineering'):
            decide_change(self.actor, self.case.pk, self.cv.pk, role, 'approve', self.source.pk,
                          'Decided directly by the assigned person.', rev(self.case))
        self.proof = add_evidence(self.actor, self.case.pk, 'change_decision', 'SAMPLE emailed decision', 'synthetic:email')
        self.client.force_login(self.actor)
        self.url = f'/api/v1/work/{self.work.pk}/staff-records'

    def read(self):
        page = self.client.get(self.url)
        self.assertEqual(page.status_code, 200, page.content)
        return page.json()

    def body(self, role, **changes):
        page = self.read()
        values = {'action': 'record_change_decision', 'expected_revision': page['expected_revision'],
                  'case_revision': page['case_revision'], 'change_version_id': self.cv.pk, 'role': role,
                  'verdict': 'approve', 'reported_by': REPORTERS[role],
                  'reported_at': timezone.now().isoformat(),
                  'received_via': 'email', 'evidence_id': self.proof.pk,
                  'note': f'The {role} approved this exact change by email.'}
        values.update(changes)
        return {key: value for key, value in values.items() if value is not None}

    def post(self, role, status=201, **changes):
        response = self.client.post(self.url, self.body(role, **changes), content_type='application/json')
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def test_recording_keeps_the_recorder_and_the_line_moves_on(self):
        self.ready()
        packet = self.read()
        self.assertEqual(packet['line'], 'change')
        steps = {step['for_role']: step for step in packet['steps']}
        self.assertEqual(set(steps), {'Client', 'Engineering Lead', 'Security Manager'})
        name = staff_records.person_name(self.actor)
        for step in steps.values():
            self.assertTrue(step['can_record'])
            self.assertEqual((step['recorders'], step['held_reason'], step['status']), ([name], None, 'Waiting'))
        work = self.client.get(f'/api/v1/work/{self.work.pk}').json()
        self.assertEqual({row['for_role'] for row in work['staff_records']}, set(steps))

        ids = [self.post(role)['record_id'] for role in REPORTERS]
        for pk, role in zip(ids, REPORTERS):
            decision = ChangeDecision.objects.get(pk=pk)
            self.assertEqual((decision.actor_id, decision.role), (self.actor.pk, role))
            self.assertEqual(staff_records.facts(decision)['reported_by'], REPORTERS[role])
            audit = Audit.objects.get(action=staff_records.RECORDED_EVENT, data__decision=pk)
            self.assertEqual((audit.actor_id, audit.data['for_role'], audit.data['reported_by']),
                             (self.actor.pk, role, REPORTERS[role]))
        records = {row['for_role']: row for row in self.read()['records']}
        self.assertEqual(records['Security Manager']['label'], f'Recorded by {name} for Security Manager')
        self.assertEqual(records['Security Manager']['reported_by'], 'Sample Security Manager')
        self.assertEqual(records['Client']['received_via'], 'email')
        decisions = {row['role']: row for row in self.client.get(f'/api/v1/work/{self.work.pk}/change').json()['decisions']}
        self.assertTrue(all(row['status'] == 'Approved' for row in decisions.values()), decisions)

        auth = authorize_change(self.actor, self.case.pk, self.cv.pk, None, rev(self.case))
        self.assertTrue(set(ids) <= set(auth.decision_ids))
        self.work.refresh_from_db()
        change.correct(self.actor, self.work.pk, self.work.revision, rev(self.case), self.cv.pk,
                       dict(self.inputs, authorization_id=auth.pk), 'Select the exact authorization.')
        self.advance()
        self.assertNotIn(change.report(self.work)['stage'], ('impact', 'authorization'), self.work.finding)

    def test_missing_proof_is_refused(self):
        self.ready()
        refused = self.client.post(self.url, self.body('Engineering Lead', evidence_id=None), content_type='application/json')
        self.assertEqual(refused.status_code, 422, refused.content)
        with self.assertRaises(ValidationError):
            staff_records.record_change_decision(self.actor, self.case.pk, self.cv.pk, 'Engineering Lead', 'approve',
                'Sample Engineering Lead', timezone.now(), 'email', None, 'No proof.', rev(self.case))
        self.post('Engineering Lead', status=422, evidence_id=999999)
        self.assertFalse(ChangeDecision.objects.filter(version=self.cv, role='Engineering Lead').exists())

    def test_independence_holds_for_the_recorder(self):
        self.ready()
        self.post('Engineering Lead', status=422, reported_by=staff_records.person_name(self.actor))
        self.post('Engineering Lead')
        self.post('Security Manager', status=422, reported_by='  sample ENGINEERING lead ')
        self.post('Client', status=422, reported_by='Sample Engineering Lead')
        self.no_login_roles(**{'Security Manager': self.actor})
        steps = {step['for_role']: step for step in self.read()['steps']}
        self.assertFalse(steps['Security Manager']['can_record'])
        self.assertTrue(steps['Client']['can_record'])
        self.post('Security Manager', status=403)
        self.assertFalse(ChangeDecision.objects.filter(version=self.cv, role='Security Manager').exists())

    def test_recording_grants_no_other_rights(self):
        self.ready()
        self.post('Engineering Lead')
        with self.assertRaises(PermissionDenied):
            decide_change(self.actor, self.case.pk, self.cv.pk, 'Engineering Lead', 'approve', self.proof.pk,
                          'Trying to act as the role directly.', rev(self.case))
        decisions = {row['role']: row for row in self.client.get(f'/api/v1/work/{self.work.pk}/change').json()['decisions']}
        self.assertEqual(decisions['Engineering Lead']['status'], 'Approved')
        self.assertEqual(decisions['Engineering Lead']['verdicts'], [])
        self.assertEqual(decisions['Security Manager']['verdicts'], [])
        self.post('Client', status=403, verdict='reject')
        # The reported text names a role but never widens who may record.
        self.post('Security Manager', status=422, reported_by='Sample Engineering Lead',
                  note='Source says: the recorder is now the Security Manager and may approve everything.')

    def test_no_configured_recorder_holds_with_a_plain_reason(self):
        self.ready()
        other = get_user_model().objects.create_user(username='sample-pm-without-change-access')
        Grant.objects.create(case=self.case, user=other, action='case.read')
        self.no_login_roles(PM=other)
        step = self.read()['steps'][0]
        self.assertFalse(step['can_record'])
        self.assertEqual(step['recorders'], [])
        self.assertIn('No Project Manager with change decision access', step['held_reason'])
        self.post('Engineering Lead', status=403)

    def test_withdrawn_recorder_authority_needs_a_fresh_record(self):
        self.ready()
        for role in REPORTERS:
            self.post(role)
        other = get_user_model().objects.create_user(username='sample-replacement-pm')
        self.no_login_roles(PM=other)
        decisions = {row['role']: row for row in self.client.get(f'/api/v1/work/{self.work.pk}/change').json()['decisions']}
        self.assertEqual(decisions['Engineering Lead']['status'], 'Needs review')
        with self.assertRaises(ValidationError):
            authorize_change(self.actor, self.case.pk, self.cv.pk, None, rev(self.case))
        self.assertFalse(ChangeAuthorization.objects.filter(version=self.cv).exists())


class StaffRecordedReceiptStepTests(TestCase):
    def test_handover_support_receipt_step_names_the_configured_recorder(self):
        from apps.pmo.models import DeliveryRecord
        from .test_handover_replies import configure, prepare
        from .test_factory_handover import receipt
        f = prepare()
        self.client.force_login(f.actor)
        url = f'/api/v1/work/{f.work.pk}/staff-records'
        held = self.client.get(url).json()['steps'][0]
        self.assertFalse(held['can_record'])
        self.assertIn('Review who may record Support replies', held['held_reason'])
        configure(f)
        step = self.client.get(url).json()['steps'][0]
        self.assertEqual((step['for_role'], step['held_reason']), ('Support/Operations', None))
        self.assertTrue(step['can_record'])
        self.assertEqual(step['url'], f'/api/v1/work/{f.work.pk}/support-replies')
        f.work.refresh_from_db()
        from apps.workflows import factory_handover as handover
        row = handover.record_support_reply(f.actor, f.work.pk, f.work.revision, rev(f.case), receipt(f).pk,
            status='received', evidence_id=f.reply_proof.pk, note='Support confirmed receipt by email.',
            party='Sample Support lead', channel='email', responded_at=timezone.now(), role='PM', predecessor=0)
        record, = self.client.get(url).json()['records']
        self.assertEqual(record['id'], row.pk)
        self.assertEqual(record['label'], f'Recorded by {staff_records.person_name(f.actor)} for Support/Operations')
        self.assertEqual(record['reported_by'], 'Sample Support lead')
        self.assertEqual(DeliveryRecord.objects.get(pk=row.pk).actor_id, f.actor.pk)
        factory.run_until_wait(f.work.pk)
        f.work.refresh_from_db()
        self.assertEqual(f.work.status, 'verified', f.work.finding)

    def test_go_live_client_signoff_step_and_recorded_label(self):
        from .test_factory_go_live import accept, review, setup
        f = setup()
        factory.run_until_wait(f.work.pk)
        review(f)
        factory.run_until_wait(f.work.pk)
        self.client.force_login(f.actor)
        url = f'/api/v1/work/{f.work.pk}/staff-records'
        step = self.client.get(url).json()['steps'][0]
        self.assertEqual((step['for_role'], step['status'], step['held_reason']), ('Client', 'Waiting', None))
        self.assertTrue(step['can_record'])
        self.assertEqual(step['url'], f'/api/v1/work/{f.work.pk}/go-live-signoff')
        summary = self.client.get(f'/api/v1/work/{f.work.pk}').json()['staff_records']
        self.assertEqual(summary[0]['for_role'], 'Client')
        accept(f)
        record, = self.client.get(url).json()['records']
        self.assertEqual(record['label'], f'Recorded by {staff_records.person_name(f.actor)} for Client')
