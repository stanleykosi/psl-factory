from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from apps.finance import payroll as native
from apps.finance.payroll_models import PayrollInput,PayrollRun
from apps.finance.payroll_question_models import PayrollReportQuestion
from apps.identity.models import Grant
from tests.helpers import rev
from tests.payroll_helpers import fixture,pipeline,capture
from tests.test_payroll_questions import record,routing,advance,forbidden


class PayrollQuestionReadTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.f=fixture();*_,cls.first=pipeline(cls.f,prefix='question-first-report')
        second=dict(cls.f)
        second['request']=native.request(second['preparer'],second['case'].pk,'second-staff-cost-report',
            second['config']['request'],second['e']['payroll_need'].pk,rev(second['case']))
        second['inputs']=[capture(second,index) for index in [0,1]]
        *_,cls.second=pipeline(second,prefix='question-second-report')

    def test_distinct_native_reports_are_deferred_at_total_budget_and_exact_focus_rechecks_one(self):
        f=self.f;first=record(f,self.first);second=record(f,self.second)
        self.client.force_login(f['manager'])
        url = f"/api/v1/projects/{f['case'].pk}/payroll/questions"
        with patch('apps.core.factory_api.payroll_questions.QUESTION_QUERIES', 1100), \
                patch.object(PayrollInput, 'payload', property(forbidden)), \
                patch.object(PayrollRun, 'result', property(forbidden)), CaptureQueriesContext(connection) as queries:
            page = self.client.get(url)
        self.assertEqual(page.status_code, 200)
        item, = page.json()['items']
        self.assertEqual((item['id'], item['state']), (second.pk, 'owner_needed'))
        self.assertEqual(page.json()['deferred_questions'], [first.pk])
        self.assertNotContains(page, 'E001')
        self.assertLess(len(queries), 1250)
        with patch('apps.core.factory_api.payroll_questions.QUESTION_QUERIES', 1100):
            focused = self.client.get(f'{url}/{first.pk}').json()['item']
        self.assertEqual((focused['id'], focused['state']), (first.pk, 'owner_needed'))
        self.assertFalse(connection.needs_rollback)
        self.assertEqual(PayrollReportQuestion.objects.count(),2)

    def test_low_budget_never_shows_previous_hr_reply_or_claims_current_access(self):
        f=self.f;routing(f);question=record(f,self.first);advance(f,question,f['manager'],'dispatched')
        advance(f,question,f['owner'],'answered','source_review_needed')
        self.client.force_login(f['manager'])
        url = f"/api/v1/projects/{f['case'].pk}/payroll/questions"
        with patch('apps.core.factory_api.payroll_questions.QUESTION_QUERIES', 10):
            page = self.client.get(url)
        self.assertEqual(page.json()['items'], [])
        self.assertEqual(page.json()['deferred_questions'], [question.pk])
        self.assertNotContains(page, 'HR is reviewing the staff information')
        Grant.objects.filter(user=f['owner'],case=f['case'],action='hrfinance.respond').update(active=False)
        self.client.force_login(f['owner'])
        with patch('apps.core.factory_api.payroll_questions.QUESTION_QUERIES', 0):
            page = self.client.get(url)
        self.assertEqual(page.json()['items'], [])
        self.assertEqual(page.json()['deferred_questions'], [question.pk])
        self.assertNotContains(page, 'Which staff information does this report cover?')
        self.assertNotContains(page, '"publication"')
        self.assertNotContains(page, '"period"')

    def test_source_permissions_still_apply_to_exact_focus_and_malformed_keys_are_bounded(self):
        f = self.f
        question = record(f, self.first)
        url = f"/api/v1/projects/{f['case'].pk}/payroll/questions"
        outsider=get_user_model().objects.create_user('question-read-outsider')
        Grant.objects.create(user=outsider,case=f['case'],action='case.read')
        self.client.force_login(outsider)
        self.assertEqual(self.client.get(url).json()['items'], [])
        self.assertEqual(self.client.get(f'{url}/{question.pk}').status_code, 404)
        self.client.force_login(f['manager'])
        self.assertEqual(self.client.get(url, {'report': '9'*5000}).status_code, 422)
        self.assertEqual(self.client.get(f"{url}/{'9'*50}").status_code, 404)
        Grant.objects.filter(user=f['owner'],case=f['case'],action='payroll.capture').update(active=False)
        with patch.object(PayrollInput, 'payload', property(forbidden)), patch.object(PayrollRun, 'result', property(forbidden)):
            held = self.client.get(f'{url}/{question.pk}').json()['item']
        self.assertEqual(held['state'], 'held')
        self.assertIsNone(held['reply'])
