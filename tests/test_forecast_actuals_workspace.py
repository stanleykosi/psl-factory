from decimal import Decimal
import json
import os
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import DatabaseError, transaction
from django.test import TestCase
from django.core.exceptions import PermissionDenied, ValidationError

from apps.core.evidence_access import public_timeline
from apps.core.models import Case
from apps.core.services import add_evidence
from apps.finance import forecast, forecast_actuals
from apps.finance.models import ForecastActualVerification, ForecastMatch, ForecastMatchReversal, ForecastRun, ForecastScenario
from apps.identity.models import Grant
from apps.policy.services import active_component, register_reference, transition
from tests import railway_forecast_actuals_walkthrough_seed as specimen
from tests.billing_helpers import evidence, policy
from tests.forecast_helpers import actual, fixture, payload, scenario
from tests.helpers import activate, rev


class ForecastActualsWorkspaceTests(TestCase):
    def setUp(self):
        self.reporter, self.case, self.policy = fixture()
        source = payload(self.reporter, self.case)
        sample = source['items'][0]
        source['items'] += [{**sample, 'key': 'missing-payroll', 'kind': 'outflow',
                            'source_ref': 'sample-missing-payroll', 'amount': None}]
        self.scenario = scenario(self.reporter, self.case, source, reference='SAMPLE-ACTUALS-COMPARISON')
        self.month, self.next_month = source['months']
        self.reader = get_user_model().objects.create_user(username='sample-forecast-reader')
        self.verifier = get_user_model().objects.create_user(username='sample-forecast-verifier')
        for actor, actions in ((self.reader, ('case.read', 'finance.read')),
                               (self.verifier, ('case.read', 'finance.read', 'finance.forecast.actual_verify',
                                                'finance.forecast.match', 'evidence.add'))):
            Grant.objects.bulk_create([Grant(case=self.case, user=actor, action=action) for action in actions])
        owner = evidence(self.reporter, self.case, 'policy_decision', 'Separate fictional actual verifier')
        assignment = active_component('D05.role_principal_assignments', self.case)
        reference = register_reference(self.reporter, self.case.pk, 'forecast-actuals:verifier',
            'schema:psl/role-assignment/v1', {'role': 'Finance', 'user_id': self.verifier.pk}, owner.pk)
        activate(self.reporter, self.case, 'D05.role_principal_assignments', [*assignment.envelope['value'], reference.ref], owner)
        policy(self.reporter, self.case, forecast.METHOD, {**self.policy, 'distinct_actual_reporter': True})

    def leave_unmatched(self, actor, actual, reason):
        return forecast_actuals.leave_unmatched(actor, self.case.pk, self.scenario.pk, self.month, 'receipt-1',
                                               actual.pk, reason, rev(self.case))

    def test_independent_review_match_and_reversal_keep_original_version_and_note(self):
        reported = actual(self.reporter, self.case, '15', transaction='sample-part-receipt', verified=False)
        unknown = actual(self.reporter, self.case, None, direction='outflow', transaction='sample-payroll', verified=False)
        run = forecast.prepare(self.reporter, self.case.pk, self.scenario.pk, rev(self.case))
        review = evidence(self.reporter, self.case, 'forecast_review', 'Fictional selected month review')
        forecast.review(self.reporter, self.case.pk, run.pk, 'Finance', 'approve', review.pk,
                        'Original forecast approved independently of later actuals.', rev(self.case))
        source = add_evidence(self.verifier, self.case.pk, 'forecast_actual_verification', json.dumps(reported.payload),
                              'supplied-independent-confirmation')
        match_proof = add_evidence(self.verifier, self.case.pk, 'forecast_match', 'Exact synthetic match proof', 'supplied-month-review')

        summary = forecast_actuals.monthly(self.reporter, self.case, self.scenario, self.month)
        self.assertEqual({row.transaction for row in summary['actuals']}, {'sample-part-receipt', 'sample-payroll'})
        with self.assertRaises(PermissionDenied):
            forecast.verify_actual(self.reporter, self.case.pk, reported.pk, 'Finance', source.pk, rev(self.case))
        reason = 'Awaiting an independent check of the part-payment.'
        with self.assertRaisesMessage(ValidationError, 'matching direction and scope'):
            self.leave_unmatched(self.reporter, unknown, reason)
        self.leave_unmatched(self.reporter, reported, reason)
        entry = self.case.audit.get(action=forecast_actuals.NOTE)
        self.assertEqual((entry.data['actual'], entry.data['item'], entry.data['actual_evidence_sha256']),
                         (reported.pk, 'receipt-1', reported.evidence.sha256))
        self.assertEqual(self.leave_unmatched(self.reporter, reported, reason).pk, entry.pk)
        self.assertEqual(self.case.audit.filter(action=forecast_actuals.NOTE).count(), 1)
        self.assertFalse(public_timeline(self.case).filter(pk=entry.pk).exists())
        with self.assertRaisesMessage(DatabaseError, 'PSL immutable history'), transaction.atomic():
            self.case.audit.filter(pk=entry.pk).update(data={})
        self.assertFalse(ForecastMatch.objects.filter(case=self.case).exists())

        forecast.verify_actual(self.verifier, self.case.pk, reported.pk, 'Finance', source.pk, rev(self.case))
        self.assertEqual(ForecastActualVerification.objects.get(actual=reported).actor_id, self.verifier.pk)
        matched = forecast.match(self.verifier, self.case.pk, self.scenario.pk, 'receipt-1', reported.pk, '15',
                                 'forecast-match-' + '1'*32, match_proof.pk, rev(self.case))
        self.assertEqual(ForecastMatch.objects.get(case=self.case, actual=reported).pk, matched.pk)
        summary = forecast_actuals.monthly(self.verifier, self.case, self.scenario, self.month)
        self.assertEqual([(r['actual'], r['status']) for r in summary['rows']],
                         [(Decimal('15'), 'Part matched'), (None, 'Awaiting match')])
        self.assertEqual(summary['rows'][0]['notes'][0].data['reason'], reason)
        reversal = 'Remove the proposed match; the source stays verified.'
        forecast.unmatch(self.verifier, self.case.pk, matched.pk, match_proof.pk, reversal, rev(self.case))
        self.assertTrue(ForecastMatchReversal.objects.filter(match=matched, actor=self.verifier).exists())
        history = forecast_actuals.monthly(self.verifier, self.case, self.scenario, self.month)
        self.assertEqual(history['history'][0].reversal.reason, reversal)
        self.assertEqual(history['rows'][0]['notes'][0].data['reason'], reason)
        run.refresh_from_db()
        self.assertEqual(ForecastRun.objects.filter(scenario=self.scenario).count(), 1)
        self.assertEqual(run.forecastreview_set.count(), 1)

    def test_scoped_reads_and_missing_rules_hold_only_financial_commands(self):
        recorded = actual(self.reporter, self.case, '10', transaction='sample-correct-month', verified=False)
        outside_value = {**recorded.payload, 'transaction': 'hidden-other-account', 'account': 'other-account'}
        outside_proof = evidence(self.reporter, self.case, 'forecast_actual', json.dumps(outside_value))
        outside = forecast.capture_actual(self.reporter, self.case.pk, outside_proof.pk, rev(self.case))
        with self.assertRaises(PermissionDenied):
            self.leave_unmatched(self.reader, recorded, 'No write access.')
        with self.assertRaises(PermissionDenied):
            forecast.capture_actual(self.reader, self.case.pk, outside_proof.pk, rev(self.case))
        self.assertEqual(forecast_actuals.monthly(self.reader, self.case, self.scenario, self.next_month)['actuals'], [])
        with self.assertNumQueries(6):
            summary = forecast_actuals.monthly(self.reader, self.case, self.scenario, self.month)
        self.assertEqual([a.pk for a in summary['actuals']], [recorded.pk])

        current = active_component(forecast.METHOD, self.case)
        transition(self.reporter, current.pk, 'revoked')
        with self.assertRaises(ValidationError):
            forecast.method(self.case)
        self.leave_unmatched(self.reporter, recorded, 'Matching rule is missing.')
        with self.assertRaisesMessage(ValidationError, 'matching direction and scope'):
            self.leave_unmatched(self.reporter, outside, 'Mismatched source.')
        self.assertFalse(ForecastMatch.objects.filter(case=self.case).exists())
        self.assertEqual(self.case.audit.get(action=forecast_actuals.NOTE).data['actual'], recorded.pk)


class ForecastActualsWalkthroughFixtureTests(TestCase):
    def test_exact_guarded_browser_sample_preserves_pending_actuals(self):
        trial = get_user_model().objects.create_user(username='psl-agent-trial')
        with patch.dict(os.environ, {specimen.GUARD: '0'}), self.assertRaises(RuntimeError):
            specimen.prepare()
        self.assertFalse(Case.objects.filter(pk=specimen.CASE).exists())
        with patch.dict(os.environ, {specimen.GUARD: '1'}):
            prepared = specimen.prepare()
            self.assertTrue(specimen.prepare()['preserved'])
        case = Case.objects.get(pk=prepared['case'], synthetic=True, tenant=specimen.TENANT)
        self.assertEqual(set(Grant.objects.filter(user=trial).values_list('case_id', flat=True)), {case.pk})
        self.assertFalse(prepared['part_note_recorded'])
        self.assertFalse(prepared['part_already_verified'])
        self.assertEqual(ForecastMatch.objects.filter(case=case).count(), 1)
        selected = ForecastScenario.objects.get(case=case, pk=prepared['scenario'])
        summary = forecast_actuals.monthly(trial, case, selected, prepared['month'])
        actuals = {row.transaction: row for row in summary['actuals']}
        self.assertEqual(actuals['SAMPLE-CURRENT-PART'].pk, prepared['part'])
        self.assertFalse(actuals['SAMPLE-CURRENT-PART'].independently_verified)
        self.assertIsNone(actuals['SAMPLE-PAYROLL-UNKNOWN'].payload['amount'])
        self.assertTrue(Grant.objects.filter(case=case, user=trial, action='finance.forecast.actual_verify', active=True).exists())
        self.assertEqual([(row['actual'], row['status']) for row in summary['rows']],
                         [(Decimal('10'), 'Matched'), (None, 'Awaiting match'), (None, 'Awaiting match')])
