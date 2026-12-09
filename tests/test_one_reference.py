"""One reference per project (D-235): no start asks for a typed reference; issue numbers are the server's."""
from datetime import timedelta
from threading import Thread

from django.db import connection
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from apps.core.factory_api import intake
from apps.core.services import add_evidence
from apps.identity.models import Grant
from apps.pmo import issues as native
from apps.pmo.models import Issue, RFPCase
from apps.pmo.project_reference import project_reference
from apps.workflows import factory_minutes
from apps.workflows.models import FactoryWork
from tests.helpers import rev, roles, setup_case
from tests.meeting_helpers import meetings_fixture

BASE = '/api/v1'


class StartsNeedNoReferenceTests(TestCase):
    def test_every_line_but_engagement_serves_no_reference(self):
        for shape in intake.START_INPUT['oneOf']:
            line = shape['properties']['line']['const']
            self.assertEqual('reference' in shape['properties'], line == 'engagement/v1', line)
            self.assertNotIn('reference', intake.MINUTES_UPLOAD_FIELDS['properties'])

    def test_the_reference_is_the_projects_bid_reference_else_a_short_code(self):
        actor, case = setup_case()
        self.assertEqual(project_reference(case), f'PRJ-{case.pk.hex[:8].upper()}')
        RFPCase.objects.create(case=case, tenant=case.tenant, reference='AMG RFP/2026-015')
        self.assertEqual(project_reference(case), 'AMG-RFP-2026-015')

    def test_derivation_keeps_lines_that_repeat_on_a_project_apart(self):
        actor, case = setup_case()
        RFPCase.objects.create(case=case, tenant=case.tenant, reference='AMG-RFP-2026-015')
        derive = lambda line, **inputs: intake.derived_reference(case, line, inputs)
        self.assertEqual(derive('pmo-change/v1'), 'AMG-RFP-2026-015')
        self.assertEqual(derive('finance-schedules/v1', kind='income', evidence_id=7), 'AMG-RFP-2026-015-income-7')
        self.assertNotEqual(derive('finance-schedules/v1', kind='income', evidence_id=8), derive('finance-schedules/v1', kind='income', evidence_id=7))
        self.assertEqual(derive('pmo-finance/v1', mode='preparation', preparation_id=3, invoice_id=None), 'AMG-RFP-2026-015-INV-P3')
        self.assertEqual(derive('pmo-finance/v1', mode='completion', handoff_id=9), 'AMG-RFP-2026-015-INV-H9')
        self.assertEqual(derive('pmo-weekly-report/v1', inputs={'start_at': '2026-12-01T00:00:00+01:00'}), 'AMG-RFP-2026-015-2026-12-01')
        # Every derived reference fits the bounded pattern the Finance lines enforce.
        from apps.workflows import reference_rule
        for line, inputs in (('finance-schedules/v1', {'kind': 'inventory', 'evidence_id': 12}), ('pmo-finance/v1', {'mode': 'preparation', 'preparation_id': 2, 'invoice_id': None})):
            self.assertTrue(reference_rule.valid(derive(line, **inputs)))

    def test_two_minutes_starts_with_no_meeting_get_two_meetings_and_a_retry_keeps_its_own(self):
        actor, case, _, notes, template, *_ = meetings_fixture()
        for action in ('factory.start', 'factory.read'):
            Grant.objects.get_or_create(case=case, user=actor, action=action)
        self.client.force_login(actor)

        def start(key):
            body = {'line': factory_minutes.DEFINITION, 'case_id': str(case.pk), 'case_revision': rev(case), 'idempotency_key': key, 'background': False,
                    'intake': {'data': {'protocol': factory_minutes.PROTOCOL, 'meeting_version_id': None, 'evidence_id': notes.pk,
                                        'template_id': template.pk, 'audience': 'internal', 'publish': False}}}
            response = self.client.post(f'{BASE}/work', body, content_type='application/json')
            self.assertEqual(response.status_code, 200, response.content[:400])
            return FactoryWork.objects.get(pk=response.json()['work_id'])

        first, second, again = start('MIN-A'), start('MIN-B'), start('MIN-A')
        self.assertNotEqual(first.pk, second.pk)
        self.assertEqual(again.pk, first.pk)
        self.assertNotEqual(first.request['reference'], second.request['reference'])
        self.assertTrue(first.request['reference'].startswith(project_reference(case)))

    def test_a_sent_reference_is_refused_as_an_unknown_field(self):
        actor, case, _, notes, template, *_ = meetings_fixture()
        Grant.objects.get_or_create(case=case, user=actor, action='factory.start')
        self.client.force_login(actor)
        body = {'line': factory_minutes.DEFINITION, 'case_id': str(case.pk), 'case_revision': rev(case), 'idempotency_key': 'MIN-X',
                'reference': 'TYPED', 'intake': {'data': {'protocol': factory_minutes.PROTOCOL, 'meeting_version_id': None, 'evidence_id': notes.pk,
                                                          'template_id': template.pk, 'audience': 'internal', 'publish': False}}}
        self.assertEqual(self.client.post(f'{BASE}/work', body, content_type='application/json').status_code, 422)


class IssueNumberTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.actor, cls.case = setup_case()
        cls.proof = add_evidence(cls.actor, cls.case.pk, 'completion', 'Public sample issue source', 'synthetic:numbers')
        policy = add_evidence(cls.actor, cls.case.pk, 'policy_decision', 'Sample issue owner', 'synthetic:numbers')
        roles(cls.actor, cls.case, policy)
        RFPCase.objects.create(case=cls.case, tenant=cls.case.tenant, reference='AMG-RFP-2026-015')

    def log(self, reference=None, title='Search is slow'):
        return native.log_issue(self.actor, self.case.pk, reference, title, 'Bug', self.actor.pk, 'Profile it', self.proof.pk, 'Seen', rev(self.case))

    def test_numbers_follow_in_order_and_imported_workbook_ids_are_untouched(self):
        self.log('ISS-0233', 'Imported from the workbook')
        first, second = self.log(title='One'), self.log(title='Two')
        self.assertEqual(first.issue.reference, 'ISS-001')
        self.assertEqual(second.issue.reference, 'ISS-002')
        self.assertTrue(Issue.objects.filter(case=self.case, reference='ISS-0233').exists())

    def test_two_projects_each_start_at_iss_001(self):
        other_actor, other_case = setup_case(username='other-pm')
        proof = add_evidence(other_actor, other_case.pk, 'completion', 'Other project source', 'synthetic:numbers')
        policy = add_evidence(other_actor, other_case.pk, 'policy_decision', 'Other owner', 'synthetic:numbers')
        roles(other_actor, other_case, policy)
        mine = self.log(title='Here')
        theirs = native.log_issue(other_actor, other_case.pk, None, 'There', 'Bug', other_actor.pk, 'Look', proof.pk, 'Seen', rev(other_case))
        self.assertEqual((mine.issue.reference, theirs.issue.reference), ('ISS-001', 'ISS-001'))

    def test_the_api_assigns_the_number_and_refuses_a_future_date(self):
        self.client.force_login(self.actor)
        body = {'case_revision': rev(self.case), 'title': 'Login fails', 'kind': 'Bug', 'owner_id': self.actor.pk, 'next_action': 'Look',
                'evidence_id': self.proof.pk, 'note': 'Seen', 'severity': None, 'external_links': [],
                'date_opened': (timezone.localdate() + timedelta(days=2)).isoformat()}
        refused = self.client.post(f'{BASE}/projects/{self.case.pk}/issues', body, content_type='application/json')
        self.assertEqual(refused.status_code, 422)
        self.assertEqual(refused.json()['fields'][0]['name'], 'date_opened')
        body.update(date_opened=timezone.localdate().isoformat())
        created = self.client.post(f'{BASE}/projects/{self.case.pk}/issues', body, content_type='application/json')
        self.assertEqual(created.status_code, 201, created.content[:300])
        self.assertEqual(Issue.objects.get(pk=created.json()['issue_id']).reference, 'ISS-001')
        body['case_revision'] = rev(self.case)
        self.assertEqual(self.client.post(f'{BASE}/projects/{self.case.pk}/issues', {**body, 'reference': 'MINE'}, content_type='application/json').status_code, 422)


class IssueNumbersAreConcurrencySafeTests(TransactionTestCase):
    def test_two_people_recording_at_once_get_two_numbers(self):
        actor, case = setup_case()
        proof = add_evidence(actor, case.pk, 'completion', 'Public sample issue source', 'synthetic:race')
        policy = add_evidence(actor, case.pk, 'policy_decision', 'Sample issue owner', 'synthetic:race')
        roles(actor, case, policy)
        errors = []

        def record(title):
            try:
                native.log_issue(actor, case.pk, None, title, 'Bug', actor.pk, 'Look', proof.pk, 'Seen', None)
            except Exception as error:  # a stale revision is the lock doing its job; numbers must still never repeat
                errors.append(error)
            finally:
                connection.close()

        threads = [Thread(target=record, args=(f'Issue {n}',)) for n in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        references = list(Issue.objects.filter(case=case).values_list('reference', flat=True))
        self.assertEqual(len(references), len(set(references)))
        self.assertEqual(len(references) + len(errors), 2)
