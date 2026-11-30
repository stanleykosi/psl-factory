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


# BU and payroll work stay out of the general lists: their own workbenches own discovery. BU work opens only to its named
# source readers and recipients, so no demo lead opens it. Payroll opens only to the HR readers its rule names.
RESTRICTED = ('finance-bu/v1', 'finance-payroll/v1')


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

    def test_restricted_business_unit_work_exists_and_stays_closed_to_the_leads(self):
        for line in ('finance-bu/v1',):
            work = FactoryWork.objects.get(definition=line)
            self.assertEqual(work.case.tenant, 'psl-demo')
            for person in ('ada', 'kemi', 'ngozi', 'amaka'):
                self.assertEqual(self.client_for(person).get(f'/api/v1/work/{work.pk}').status_code, 404, (line, person))

    def payroll_work(self):
        return FactoryWork.objects.get(definition='finance-payroll/v1')

    def test_ngozi_and_amaka_are_named_payroll_readers_and_nobody_else_gains_access(self):
        work = self.payroll_work()
        for person in ('ngozi', 'amaka'):
            response = self.client_for(person).get(f'/api/v1/work/{work.pk}')
            self.assertEqual(response.status_code, 200, (person, response.content))
            self.assertEqual(response.json()['line'], 'finance-payroll/v1')
        for person in ('kemi', 'ada', 'tunde', 'chinedu'):
            self.assertEqual(self.client_for(person).get(f'/api/v1/work/{work.pk}').status_code, 404, person)
        # Naming them for payroll opens nothing else to them.
        bu = FactoryWork.objects.get(definition='finance-bu/v1')
        for person in ('ngozi', 'amaka'):
            self.assertEqual(self.client_for(person).get(f'/api/v1/work/{bu.pk}').status_code, 404, person)

    def test_each_named_reader_recorded_the_hr_receipt_as_themselves(self):
        from apps.finance.hrfinance_models import HRHandoffRecord
        work = self.payroll_work()
        actors = set(HRHandoffRecord.objects.filter(kind='receipt', contract__need__case=work.case)
                     .values_list('actor__username', flat=True))
        self.assertTrue({'ngozi.adeyemi@psl-demo.test', 'amaka.obi@psl-demo.test'} <= actors, actors)

    def test_removing_a_name_from_the_rule_removes_that_readers_access_on_the_next_read(self):
        from datetime import timedelta
        from django.utils import timezone
        from apps.policy.payroll_drafts import draft_payroll_policy
        from apps.policy.payroll_validators import ACCESS
        from apps.policy.services import active_component, reference_values, transition
        work = self.payroll_work()
        amaka = get_user_model().objects.get(username='amaka.obi@psl-demo.test')
        rule = reference_values(active_component(ACCESS, work.case))[0]
        rule = dict(rule, reader_ids=[pk for pk in rule['reader_ids'] if pk != amaka.pk])
        proof = work.case.evidence.filter(kind='policy_decision').order_by('pk').first()
        revised = draft_payroll_policy(work.actor, work.case.pk, ACCESS, rule, proof.pk, timezone.now() - timedelta(seconds=1))
        transition(work.actor, revised.pk, 'validated')
        transition(work.actor, revised.pk, 'active')
        self.assertEqual(self.client_for('amaka').get(f'/api/v1/work/{work.pk}').status_code, 404)
        self.assertEqual(self.client_for('ngozi').get(f'/api/v1/work/{work.pk}').status_code, 200)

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
