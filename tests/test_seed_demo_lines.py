"""The demo's production lines: every line has at least one synthetic work item, seen by the right demo person."""
import tempfile
from io import StringIO
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import Client, TestCase

from apps.core.models import Case
from apps.workflows.factory_definitions import DEFINITIONS
from apps.workflows.models import FactoryWork
from tests.test_seed_psl_demo import slow_clock

QUEUES = ('needs_me', 'waiting', 'mine', 'active', 'decisions', 'exceptions', 'unassigned', 'verified')
SIGN_IN = {'tunde': 'tunde.bello', 'chinedu': 'chinedu.okeke', 'kemi': 'kemi.adebayo', 'ada': 'ada.okafor',
           'folake': 'folake.bello', 'ngozi': 'ngozi.adeyemi', 'amaka': 'amaka.obi'}
# Every line the frontend shows, with one demo person who must find its work on their own list.
SEEN_BY = {
    'rfp-response/v1': 'kemi', 'engagement/v1': 'kemi', 'planning/v1': 'kemi', 'commercial/v1': 'kemi',
    'delivery-release/v1': 'kemi', 'pmo-weekly-report/v1': 'kemi',
    'delivery-go-live/v1': 'tunde', 'delivery-hypercare/v1': 'tunde', 'delivery-archive/v1': 'tunde',
    'delivery-handover/v1': 'chinedu', 'delivery-closure/v1': 'kemi',
    'pmo-change/v1': 'chinedu', 'pmo-emergency/v1': 'tunde', 'pmo-escalation/v1': 'tunde', 'pmo-issues/v1': 'chinedu',
    'pmo-minutes/v1': 'tunde', 'pmo-leadership-report/v1': 'kemi',
    'pmo-finance/v1': 'ada', 'finance-accounts/v1': 'ada', 'finance-ppe/v1': 'ada', 'finance-schedules/v1': 'ada',
    'finance-forecast/v1': 'ada', 'finance-ledger/v1': 'ada', 
}


# Payroll and BU work is open only to its named source readers and recipients, not to the leads' staff scopes, so no
# demo lead lists or opens it; the work exists and stays closed to them.
RESTRICTED = ('finance-payroll/v1', 'finance-bu/v1')


class SeedDemoLinesTests(TestCase):
    def setUp(self):
        slow_clock(self)

    @classmethod
    def setUpTestData(cls):
        with tempfile.TemporaryDirectory() as folder:
            call_command('seed_psl_demo', credentials_file=str(Path(folder) / 'people.txt'), stdout=StringIO())

    def client_for(self, key):
        client = Client()
        client.force_login(get_user_model().objects.get(username=SIGN_IN[key] + '@psl-demo.test'))
        return client

    def lines_seen(self, key):
        client, found = self.client_for(key), {}
        for queue in QUEUES:
            response = client.get('/api/v1/work', {'queue': queue, 'limit': 50})
            self.assertEqual(response.status_code, 200, (key, queue, response.content))
            body = response.json()
            # A slow read defers rows to their own link instead of listing them; the person still has them on the list.
            for item in body['items']:
                found.setdefault(item['line'], set()).add(item['id'])
            for item in body['deferred']:
                found.setdefault(FactoryWork.objects.get(pk=item['id']).definition, set()).add(item['id'])
        return found

    def test_every_line_has_a_work_item_its_demo_person_can_open(self):
        seen = {key: self.lines_seen(key) for key in set(SEEN_BY.values())}
        for line in DEFINITIONS:
            if line in RESTRICTED or line == 'process-handoff/v1':
                continue
            person = SEEN_BY[line]
            ids = seen[person].get(line, set())
            self.assertTrue(ids, f'{line} has no work item on {person}\'s lists')
            detail = self.client_for(person).get(f'/api/v1/work/{min(ids)}')
            self.assertEqual(detail.status_code, 200, (line, detail.content))

    def test_restricted_payroll_and_business_unit_work_exists_and_stays_closed_to_the_leads(self):
        for line in RESTRICTED:
            work = FactoryWork.objects.get(definition=line)
            self.assertEqual(work.case.tenant, 'psl-demo')
            for person in ('ada', 'kemi', 'ngozi', 'amaka'):
                self.assertEqual(self.client_for(person).get(f'/api/v1/work/{work.pk}').status_code, 404, (line, person))

    def test_the_demo_cast_and_synthetic_projects_stay_synthetic(self):
        cases = Case.objects.filter(tenant='psl-demo')
        self.assertTrue(all(case.synthetic and case.kind == 'project' for case in cases))
        extra = get_user_model().objects.filter(username__contains='-', is_active=True).exclude(
            username__endswith='@psl-demo.test').exclude(username__startswith='psl-demo-')
        self.assertFalse(extra.exists(), list(extra.values_list('username', flat=True)))
        for user in get_user_model().objects.filter(username__endswith='@psl-demo.test'):
            if user.username.split('@')[0] not in SIGN_IN.values():
                self.assertFalse(user.has_usable_password(), user.username)

    def test_a_second_run_adds_nothing(self):
        before = (Case.objects.count(), FactoryWork.objects.count(), get_user_model().objects.count())
        call_command('seed_demo_lines', stdout=StringIO())
        self.assertEqual((Case.objects.count(), FactoryWork.objects.count(), get_user_model().objects.count()), before)
