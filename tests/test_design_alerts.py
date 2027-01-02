from datetime import datetime, timezone as dt_tz

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from apps.agents.assistant_models import AssistantConversation, AssistantTurn
from apps.core.alert_models import AlertPreference, AlertRead
from apps.core.workbench import work
from apps.documents.contracts import digest
from apps.identity.models import Grant
from apps.workflows import factory_reporting as reporting
from apps.workflows.models import FactoryWork
from tests.helpers import setup_case
from tests import test_factory_reporting as reporting_tests   # the module, so its own tests are not run again here


class DesignAlertTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.actor, cls.case = setup_case(username='alert-recipient')
        cls.other, _ = setup_case(username='alert-other')
        cls.conversation = AssistantConversation.objects.create(actor=cls.actor, case=cls.case, persona='chidi')
        AssistantTurn.objects.create(conversation=cls.conversation, status='answered', question='Synthetic question', answer='Private reply')

    def test_read_state_belongs_to_current_recipient(self):
        url = '/api/v1/notifications'
        self.client.force_login(self.actor)
        response = self.client.get(url)
        self.assertContains(response, 'Assistant reply')
        self.assertNotContains(response, 'Private reply')
        turn = next(item for item in response.json()['items'] if item['target_kind'] == 'conversation')
        self.assertFalse(turn['read'])
        self.assertEqual(turn['django_url'], f'/assistant/{self.conversation.pk}')
        key = turn['id']
        mark = f'{url}/{key}/read'
        self.client.force_login(self.other)
        self.assertNotContains(self.client.get(url), 'Chidi')
        self.assertEqual(self.client.post(mark, {}, content_type='application/json').status_code, 404)
        self.client.force_login(self.actor)
        for _ in range(2):
            self.assertEqual(self.client.post(mark, {}, content_type='application/json').json(), {'id': key, 'read': True})
        self.assertEqual(AlertRead.objects.filter(actor=self.actor).count(), 1)
        refreshed = self.client.get(url).json()['items']
        self.assertTrue(next(row['read'] for row in refreshed if row['id'] == key))
        Grant.objects.filter(user=self.actor, case=self.case, action='finance.read').update(active=False)
        self.assertNotContains(self.client.get(url), 'Assistant reply')
        self.assertEqual(self.client.post(mark, {}, content_type='application/json').status_code, 404)

    def test_alerts_are_newest_first(self):
        AssistantTurn.objects.create(conversation=self.conversation, status='answered', question='Later', answer='Later reply')
        turns = AssistantTurn.objects.order_by('pk')
        for turn, day in zip(turns, (2, 3)):
            AssistantTurn.objects.filter(pk=turn.pk).update(finished_at=datetime(2026, 12, day, 9, 0, tzinfo=dt_tz.utc))
        self.client.force_login(self.actor)
        times = [row['at'] for row in self.client.get('/api/v1/notifications').json()['items'] if row['at']]
        self.assertEqual(len(times), 2)
        self.assertEqual(times, sorted(times, reverse=True))

    def test_marking_an_alert_read_costs_about_what_the_list_does(self):
        url = '/api/v1/notifications'
        self.client.force_login(self.actor)
        with CaptureQueriesContext(connection) as inbox:
            key = self.client.get(url).json()['items'][0]['id']
        with CaptureQueriesContext(connection) as mark:
            self.assertEqual(self.client.post(f'{url}/{key}/read', {}, content_type='application/json').status_code, 200)
        self.assertLessEqual(len(mark), len(inbox) + 10)   # inbox 46; marking was 66 and is 50

    def test_preferences_save_and_protect_later_edit(self):
        self.client.force_login(self.actor)
        url = '/api/v1/me/alert-preferences'
        state = self.client.get(url).json()
        self.assertFalse(state['email_ready'])
        initial = {'revision': state['revision'], 'email_requested': True, 'whatsapp_requested': False}
        saved = self.client.post(url, initial, content_type='application/json')
        self.assertEqual(saved.status_code, 200)
        self.assertGreater(saved.json()['revision'], state['revision'])
        stale = dict(initial, email_requested=False, whatsapp_requested=True)
        self.assertIn(self.client.post(url, stale, content_type='application/json').status_code, (409, 422))
        preference = AlertPreference.objects.get(actor=self.actor)
        self.assertTrue(preference.email_requested)
        self.assertFalse(preference.whatsapp_requested)


class WeeklyReportAlertTests(TestCase):
    setUp = reporting_tests.FactoryReportingTests.setUp
    configure = reporting_tests.FactoryReportingTests.configure
    start_work = reporting_tests.FactoryReportingTests.start_work
    advance = reporting_tests.FactoryReportingTests.advance

    def test_the_review_alert_opens_the_weekly_report_and_a_read_one_stays_read(self):
        self.start_work()
        self.advance()
        version = reporting.document(self.work)
        self.assertIsNotNone(version, self.work.finding)
        page = f'/projects/{self.case.pk}/documents/{version.pk}'
        row = next(item for item in work(self.actor, limit=8)['rows'] if item['kind'] == 'eligible_document_review')
        self.assertEqual(row['url'], page)
        # Read before this change: the mark was made from the My work row, with its old link and words.
        earlier = digest(['assignment', dict(row, url=f'/cases/{self.case.pk}/documents/')])
        AlertRead.objects.create(actor=self.actor, key=earlier)
        self.client.force_login(self.actor)
        alert = next(item for item in self.client.get('/api/v1/notifications').json()['items']
                     if item['target_kind'] == 'eligible_document_review')
        self.assertEqual((alert['title'], alert['django_url'], alert['api_url']),
                         ('The weekly report is ready for your review', f'/work/{self.work.pk}', f'/api/v1/work/{self.work.pk}'))
        self.assertEqual((alert['id'], alert['read']), (earlier, True))
        self.assertIsNotNone(alert['at'])
        # Stopped work cannot be approved, so its review asks nobody.
        self.work.refresh_from_db()
        for change in ({'cancel_requested': True}, {'status': 'followup_needed'}):
            before = {field: getattr(self.work, field) for field in change}
            FactoryWork.objects.filter(pk=self.work.pk).update(**change)
            kinds = [item['target_kind'] for item in self.client.get('/api/v1/notifications').json()['items']]
            self.assertNotIn('eligible_document_review', kinds, change)
            FactoryWork.objects.filter(pk=self.work.pk).update(**before)
        # Without access to the weekly report, the alert does not point at it.
        Grant.objects.filter(user=self.actor, case=self.case, action='factory.read').update(active=False)
        kinds = [item['target_kind'] for item in self.client.get('/api/v1/notifications').json()['items']]
        self.assertNotIn('eligible_document_review', kinds)
