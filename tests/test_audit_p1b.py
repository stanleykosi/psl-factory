"""Django/PostgreSQL coverage for the protected frontend contracts."""
from django.test import TestCase, override_settings

from apps.core.models import Evidence
from apps.finance.models import FinanceRun
from apps.finance.analysis_models import FinanceReview
from apps.finance.payroll_models import PayrollRun
from apps.identity.models import StaffMembership
from tests import test_finance_month_books as books
from tests.test_payroll_working_progress import configured


@override_settings(CSRF_TRUSTED_ORIGINS=[books.grants.ORIGIN])
class ProtectedReviewTests(TestCase):
    base = books.MonthBooksTests
    setUp, read, url, hub, post = base.setUp, base.read, base.url, base.hub, base.post

    def draft(self, data=None):
        self.read(data)
        prepared = self.post('schedules/prepare')
        self.assertEqual(prepared.status_code, 200, prepared.content[:400])
        mapping = books.item(self.hub(), 'schedules')['needs']['mapping']
        return {key: mapping[key] for key in ('mapping_id', 'source_version', 'review_fingerprint')}

    def test_paginated_mapping_preserves_preview_units(self):
        reviewed = self.draft()
        run = FinanceRun.objects.get(pk=reviewed['mapping_id'])
        url = f'/api/v1/projects/{run.case_id}/accounting-mappings/{run.pk}'
        response = self.client.get(url, {'after_row': 1})
        self.assertEqual(response.status_code, 200, response.content[:400])
        expected = [item.get('bu') or None for item in run.result['rows'][1:101]]
        self.assertTrue(expected)
        self.assertEqual([item['unit'] for item in response.json()['rows']], expected)

    def test_replaced_mapping_cannot_receive_the_old_review(self):
        original = self.draft()
        data = books.books(changed=True)
        data['accounts'][2]['closing'] = '501.00'
        data['accounts'][3]['closing'] = '299.00'
        fresh = self.draft(data)
        self.assertNotEqual(original['mapping_id'], fresh['mapping_id'])
        run = FinanceRun.objects.get(pk=fresh['mapping_id'])
        before = FinanceReview.objects.count()
        for submitted in (original, {**fresh, 'source_version': fresh['source_version'] + 1},
                          {**fresh, 'review_fingerprint': '0' * 64}):
            response = self.post('schedules/confirm', **submitted)
            self.assertEqual(response.status_code, 409, response.content[:400])
        self.assertEqual(FinanceReview.objects.count(), before)
        self.assertFalse(FinanceReview.objects.filter(source=run.source).exists())
        self.assertFalse(Evidence.objects.filter(source__startswith='hub-confirm:').exists())

    def test_confirmation_evidence_carries_the_reviewed_fingerprint(self):
        reviewed = self.draft()
        self.assertEqual(self.post('schedules/confirm').status_code, 422)
        response = self.post('schedules/confirm', **reviewed)
        self.assertEqual(response.status_code, 200, response.content[:400])
        self.assertIn(reviewed['review_fingerprint'], Evidence.objects.get(source__startswith='hub-confirm:').body)

    def test_membership_revocation_changes_scope_without_rotating_session(self):
        self.client.force_login(self.member)
        session = self.client.session.session_key
        def scope():
            response = self.client.get('/api/v1/me')
            self.assertEqual(response.status_code, 200, response.content[:400])
            return response.json()
        before = scope()
        self.assertEqual(before['viewer_scope'], scope()['viewer_scope'])
        self.assertEqual(StaffMembership.objects.filter(user=self.member, active=True).update(active=False), 1)
        after = scope()
        self.assertEqual(session, self.client.session.session_key)
        self.assertNotEqual(before['authorization_revision'], after['authorization_revision'])
        self.assertNotEqual(before['viewer_scope'], after['viewer_scope'])


class PayrollBindingTests(TestCase):
    def test_work_rejects_another_run_before_disclosing_matching_counts(self):
        f = configured()
        self.client.force_login(f['preparer'])
        work = f['work']
        url = f'/api/v1/work/{work.pk}/payroll-operations'
        for stage in ('combine', 'match'):
            work.refresh_from_db()
            result = self.client.post(url, {'action': 'working', 'stage': stage, 'expected_revision': work.revision,
                                           'case_revision': work.case.revision}, content_type='application/json')
            self.assertEqual(result.status_code, 200, result.content[:400])
            run = PayrollRun.objects.get(pk=result.json()['record_id'])
        denied = self.client.get(url, {'run_id': run.pk + 1})
        self.assertEqual(denied.status_code, 404)
        self.assertNotIn('working', denied.json())
        self.assertNotIn('selected', denied.json())
        matched = self.client.get(url, {'run_id': run.pk})
        self.assertEqual(matched.status_code, 200, matched.content[:400])
        self.assertEqual(matched.json()['request_id'], run.request_id)
        self.assertIn(run.pk, [r['id'] for r in matched.json()['working'] if r['kind'] == 'match'])
