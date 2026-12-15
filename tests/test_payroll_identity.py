import json
from copy import deepcopy
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import RequestFactory, TestCase, override_settings
from django.urls import resolve
from django.views.debug import get_default_exception_reporter_filter

from apps.core.evidence_access import public_evidence, public_timeline
from apps.core.models import Evidence
from apps.core.services import add_evidence
from apps.finance import hrfinance, payroll, payroll_identity as names
from apps.finance.payroll_models import PayrollHRFollowup, PayrollPublication
from apps.identity.models import Grant
from apps.policy.payroll_validators import ACCESS, NAME_CHECK
from tests.helpers import rev
from tests.payroll_helpers import approve, body, combined, fixture, policy


class PayrollIdentityTests(TestCase):
    def setUp(self):
        self.f = f = fixture()
        self.case = f['case']
        # The payroll export and HR snapshot have different actual holders.
        self.payroll_owner, self.hr_owner, self.reader = f['preparer'], f['owner'], f['reviewer']
        access = deepcopy(f['config']['access'])
        for provider in access['providers']:
            provider.update(owner_id=self.payroll_owner.pk, owner_role='Finance')
        policy(f, ACCESS, access)
        f['inputs'] = [payroll.capture(self.payroll_owner, self.case.pk, f['request'].pk,
            source['provider'], 'name-input-' + str(i), body(f, i), rev(self.case))
            for i, source in enumerate(f['config']['exports'])]
        self.input = f['inputs'][0]
        row = self.input.payload['rows'][0]
        self.row, self.employee = row['row_ref'], row['employee_id']
        self.parent = combined(f)
        approve(f, self.parent)
        project = f'/api/v1/projects/{self.case.pk}'
        self.path = project + '/payroll/name-checks'
        self.attestations = project + '/payroll/name-attestations'
        self.disclosures = project + '/hr-disclosures'

    def configure(self, readers):
        policy(self.f, NAME_CHECK, {'comparison': 'exact_as_supplied' if readers else None, 'reader_ids': readers})

    def match(self):
        return payroll.match(self.payroll_owner, self.case.pk, self.parent.pk, self.f['hr'].pk,
                             str(uuid4()), rev(self.case))

    def submit(self, actor, path, expected=200, **fields):
        self.client.force_login(actor)
        response = self.client.post(path, {'revision': rev(self.case), **fields}, content_type='application/json')
        self.assertEqual(response.status_code, expected, response.content)
        return response.json()

    def capture(self, actor, side, record, row, value, expected=201):
        reference = 'Fictional source holder reference'
        result = self.submit(actor, self.attestations, expected, side=side, record_id=record,
                             row_key=row, name=value, source_reference=reference)
        self.assertNotIn(value, json.dumps(result))
        self.assertNotIn(reference, json.dumps(result))
        if expected == 201:
            self.assertEqual(set(result), {'attestation_id', 'revision'})
        return result

    def test_optional_name_discrepancy_routes_existing_hr_review_without_exposing_names(self):
        self.configure([self.reader.pk, self.payroll_owner.pk])
        match = self.match()
        grants = set(Grant.objects.filter(case=self.case).values_list('user_id', 'action', 'active'))
        fields = {'run_id': match.pk, 'input_id': self.input.pk, 'row_key': self.row}
        missing = self.submit(self.reader, self.path, 201, **fields)
        self.assertEqual(missing['result'], 'awaiting_source')
        self.submit(self.reader, f"{self.path}/{missing['id']}", 422)
        self.assertFalse(PayrollHRFollowup.objects.filter(run=match).exists())
        self.capture(self.reader, 'payroll', self.input.pk, self.row, 'Caller claim', 403)
        self.capture(self.payroll_owner, 'hr', self.f['hr'].pk, self.employee, 'Caller claim', 403)
        payroll_name, hr_name = 'Fictional Ada North', 'Fictional Ada West'
        self.capture(self.payroll_owner, 'payroll', self.input.pk, self.row, payroll_name)
        self.capture(self.hr_owner, 'hr', self.f['hr'].pk, self.employee, hr_name)
        self.assertEqual(Evidence.objects.filter(case=self.case, kind=names.KIND).count(), 2)
        self.assertFalse(public_evidence(Evidence.objects.filter(case=self.case, kind=names.KIND)).exists())
        self.assertFalse(public_timeline(self.case).filter(action=names.FACT).exists())

        checked = self.submit(self.reader, self.path, 201, **fields)
        self.assertEqual(checked['result'], 'different')
        self.assertEqual(set(checked), {'result', 'id'})
        comparison = checked['id']
        path = f'{self.path}/{comparison}'
        routed = self.submit(self.reader, path)
        followup = PayrollHRFollowup.objects.get(run=match)
        self.assertEqual(routed['followup_id'], followup.pk)
        self.assertEqual(routed['request_id'], followup.record_id)
        self.assertEqual(followup.record.snapshot_id, self.f['hr'].pk)
        self.assertFalse(followup.record.payload['source_write'])
        self.assertEqual(self.client.get(path).json(), {
            'id': comparison, 'result': 'different', 'followup': followup.pk, 'review': None,
        })
        self.assertEqual(self.submit(self.payroll_owner, self.path, 201, **fields), checked)
        self.assertEqual(self.submit(self.payroll_owner, path)['followup_id'], followup.pk)
        self.assertEqual(PayrollHRFollowup.objects.filter(run=match).count(), 1)

        self.client.force_login(self.hr_owner)
        old = self.f['hr']
        hr_path = f'{self.disclosures}/{old.contract_id}'
        queue = self.client.get(self.disclosures).json()
        self.assertIn('decide_correction', queue['actions'])
        self.assertEqual([(row['id'], row['contract_id'], row['snapshot_id']) for row in queue['pending_corrections']],
                         [(followup.record_id, old.contract_id, old.pk)])
        detail = self.client.get(hr_path).json()
        self.assertEqual(detail['corrections'], [
            {'id': followup.record_id, 'snapshot_id': old.pk, 'decision': None, 'successor_id': None}])
        for private in (payroll_name, hr_name, 'Fictional source holder reference'):
            self.assertNotIn(private, json.dumps([checked, routed, queue, detail]))
        proof = add_evidence(self.hr_owner, self.case.pk, 'hr_correction_response',
                             'Fictional decision evidence for the supplied successor.', 'synthetic:payroll-name')
        successor = hrfinance.capture(self.hr_owner, self.case.pk, old.contract_id, 'name-snapshot-successor',
            json.dumps(dict(old.payload, source_version='name-snapshot-v2')), rev(self.case))
        decision = {'action': 'decide_correction', 'request_id': followup.record_id, 'verdict': 'approve',
                    'successor_id': successor.pk, 'evidence_id': proof.pk, 'operation_key': uuid4().hex}
        result = self.submit(self.hr_owner, self.disclosures, **decision)
        disposition = hrfinance.correction_disposition(followup.record).get()
        self.assertEqual(result['record_id'], disposition.pk)
        self.assertFalse(disposition.payload['source_write'])
        self.assertEqual(self.client.get(self.disclosures).json()['pending_corrections'], [])
        self.assertEqual(self.client.get(hr_path).json()['corrections'], [
            {'id': followup.record_id, 'snapshot_id': old.pk, 'decision': 'response', 'successor_id': successor.pk}])
        self.client.force_login(self.reader)
        reviewed = self.client.get(path)
        self.assertEqual(reviewed.json(), {
            'id': comparison, 'result': 'different', 'followup': followup.pk, 'review': 'response',
        })
        self.assertNotContains(reviewed, hr_name)
        self.assertNotContains(reviewed, payroll_name)
        self.assertFalse(PayrollPublication.objects.filter(request__case=self.case).exists())
        self.assertNotIn('name', json.dumps(match.result))
        self.client.force_login(self.f['manager'])
        self.assertEqual(self.client.get(path).status_code, 403)
        self.assertEqual(set(Grant.objects.filter(case=self.case).values_list('user_id', 'action', 'active')), grants)

        Grant.objects.filter(user=self.hr_owner, case=self.case, action='hrfinance.respond').update(active=False)
        self.client.force_login(self.hr_owner)
        self.assertNotIn('decide_correction', self.client.get(self.disclosures).json()['actions'])
        self.assertEqual(self.client.get(hr_path).json()['corrections'], [])
        self.submit(self.hr_owner, self.disclosures, 403, **decision)

    def test_api_compares_original_owner_attestations_and_routes_private_hr_correction(self):
        self.configure([self.reader.pk])
        match = self.match()
        self.client.force_login(self.reader)
        actions = self.client.get(self.path).json()
        self.assertTrue(actions['can_compare'])
        self.assertTrue(actions['can_route_difference'])
        self.assertEqual(actions['attestation_sides'], [])
        period = {'run_id': match.pk, 'input_id': self.input.pk, 'row_key': self.row}
        first = self.submit(self.reader, self.path, 201, **period)
        self.assertEqual(first['result'], 'awaiting_source')
        left = {'side': 'payroll', 'record_id': self.input.pk, 'row_key': self.row,
                'name': 'Synthetic left name', 'source_reference': 'SAMPLE reference'}
        self.submit(self.reader, self.attestations, 403, **left)
        original = self.submit(self.payroll_owner, self.attestations, 201, **left)
        self.assertEqual(self.submit(self.payroll_owner, self.attestations, 201, **left), original)
        waiting = self.submit(self.reader, self.path, 201, **period)
        self.assertEqual(waiting['result'], 'awaiting_source')
        self.submit(self.hr_owner, self.attestations, 201, side='hr', record_id=self.f['hr'].pk,
                    row_key=self.employee, name='Synthetic right name', source_reference='Original HR sample')
        checked = self.submit(self.reader, self.path, 201, **period)
        self.assertEqual(checked['result'], 'different')
        route = f"{self.path}/{checked['id']}"
        request = self.submit(self.reader, route)
        answer = self.client.get(route)
        self.assertEqual(answer.status_code, 200, answer.content)
        self.assertEqual(answer.json()['followup'], request['followup_id'])
        for private in (left['name'], left['source_reference'], 'Synthetic right name', 'Original HR sample'):
            self.assertNotContains(answer, private)
        self.client.force_login(self.f['manager'])
        self.assertEqual(self.client.get(route).status_code, 403)

    def test_legacy_and_unset_rule_keep_matching_by_id_without_turning_membership_into_departure(self):
        self.client.force_login(self.reader)
        options = self.client.get(self.path).json()
        self.assertFalse(options['configured'])
        self.assertFalse(options['can_compare'])
        self.assertFalse(options['can_route_difference'])
        self.assertEqual(options['attestation_sides'], [])
        legacy = self.match()
        self.assertEqual(legacy.metadata['status'], 'complete')
        with self.assertRaises(ValidationError):
            names.check(self.reader, self.case.pk, legacy.pk, self.input.pk, self.row, rev(self.case))
        approve(self.f, legacy)
        aggregate = payroll.aggregate(self.payroll_owner, self.case.pk, legacy.pk, 'name-continuity-aggregate', rev(self.case))
        approve(self.f, aggregate)
        publication = payroll.publish(self.payroll_owner, self.case.pk, aggregate.pk, 'name-continuity-report', rev(self.case))
        expected = payroll.read_publication(self.f['manager'], publication.pk)

        optional_reader = get_user_model().objects.create_user(username='name-only-reader')
        self.configure([self.reader.pk, optional_reader.pk])
        optional_reader.is_active = False
        optional_reader.save(update_fields=['is_active'])
        self.assertEqual(names.check(self.reader, self.case.pk, legacy.pk, self.input.pk, self.row,
                                     rev(self.case)).data['result'], 'awaiting_source')
        self.assertEqual(payroll.read_publication(self.f['manager'], publication.pk), expected)
        self.configure([])
        current = self.match()
        self.assertEqual(current.result, legacy.result)
        self.assertEqual(payroll.read_publication(self.f['manager'], publication.pk), expected)
        self.assertEqual(payroll.private_run(self.reader, self.case.pk, legacy.pk), legacy.result)
        self.assertNotIn('employment', json.dumps(current.result))
        self.assertNotIn('departure', json.dumps(current.result))
        self.assertFalse(Evidence.objects.filter(case=self.case, kind=names.KIND).exists())

    def test_current_reader_authority_is_required_before_private_name_proof(self):
        self.configure([self.reader.pk])
        match = self.match()
        self.capture(self.payroll_owner, 'payroll', self.input.pk, self.row, 'Fictional Identical Name')
        self.capture(self.hr_owner, 'hr', self.f['hr'].pk, self.employee, 'Fictional Identical Name')
        checked = names.check(self.reader, self.case.pk, match.pk, self.input.pk, self.row, rev(self.case))
        self.assertEqual(checked.data['result'], 'same')
        with self.assertRaisesMessage(ValidationError, 'Only a confirmed name difference'):
            names.route(self.reader, self.case.pk, checked.pk, rev(self.case))
        for actor, action in ((self.payroll_owner, 'evidence.add'), (self.hr_owner, 'hrfinance.read')):
            grant = Grant.objects.filter(case=self.case, user=actor, action=action)
            grant.update(active=False)
            try:
                with patch.object(names, 'current_fact', side_effect=AssertionError('Revoked holder cannot release names')):
                    with self.assertRaises(PermissionDenied):
                        names.readback(self.reader, self.case.pk, checked.pk)
            finally:
                grant.update(active=True)
        self.capture(self.hr_owner, 'hr', self.f['hr'].pk, self.employee, 'Fictional Successor Name')
        with self.assertRaisesMessage(ValidationError, 'Source evidence changed'):
            names.readback(self.reader, self.case.pk, checked.pk)
        Grant.objects.filter(case=self.case, user=self.reader, action='payroll.private.read').update(active=False)
        with patch.object(names, 'current_fact', side_effect=AssertionError('Denied reader cannot open names')):
            with self.assertRaises(PermissionDenied):
                names.readback(self.reader, self.case.pk, checked.pk)

    @override_settings(DEBUG=False)
    def test_name_and_source_reference_are_redacted_from_django_exception_details(self):
        self.configure([self.reader.pk])
        fields = {'side': 'payroll', 'record_id': self.input.pk, 'row_key': self.row,
                  'name': 'Sensitive fictional record holder name',
                  'source_reference': 'Sensitive fictional source reference', 'revision': rev(self.case)}
        redact = get_default_exception_reporter_filter()
        self.client.force_login(self.payroll_owner)
        rejected = self.client.post(self.attestations, fields)
        self.assertEqual(rejected.status_code, 415)
        post = redact.get_post_parameters(rejected.wsgi_request)
        for key in ('name', 'source_reference'):
            self.assertEqual(post[key], redact.cleansed_substitute)
            self.assertNotContains(rejected, fields[key], status_code=415)

        # JSON does not populate request.POST. Check every frame that handles the
        # decoded body, including the transaction wrapper around native capture.
        request = RequestFactory().post(self.attestations, fields, content_type='application/json')
        request.user = self.payroll_owner
        route = resolve(self.attestations)
        with patch.object(names, 'add_evidence', side_effect=RuntimeError('Synthetic private capture failure')):
            try:
                route.func(request, **route.kwargs)
            except RuntimeError as exc:
                self.assertEqual(str(exc), 'Synthetic private capture failure')
                frames = {}
                tb = exc.__traceback__
                while tb is not None:
                    frame = tb.tb_frame
                    module, function = frame.f_globals.get('__name__'), frame.f_code.co_name
                    if module != __name__:
                        values = dict(redact.get_traceback_frame_variables(request, frame))
                        for key in ('name', 'source_reference'):
                            self.assertNotIn(fields[key], repr(values), (module, function))
                        frames[module, function] = values
                    tb = tb.tb_next
                self.assertEqual(frames['apps.core.factory_api.http', 'view']['kwargs'], redact.cleansed_substitute)
                self.assertEqual(frames['apps.core.factory_api.payroll_identity', 'attest']['body'],
                                 redact.cleansed_substitute)
                for key in ('name', 'source_reference', 'body'):
                    self.assertEqual(frames[names.__name__, 'capture'][key], redact.cleansed_substitute)
            else:
                self.fail('The guarded test must raise after receiving private fields.')
