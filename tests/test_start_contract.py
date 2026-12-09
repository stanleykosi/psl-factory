"""Start work contract: choices the start accepts, coded refusals with a next step, plain labels."""
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, TestCase

from apps.core.factory_api import intake, urls
from apps.core.factory_api.http import validation_parts
from apps.core.factory_api.refusal_codes import START_REFUSAL_CODES, classify
from apps.core.factory_api.start_refusals import refusal
from apps.workflows import reference_rule
from apps.workflows.models import FactoryWork

from .helpers import rev, setup_case
from .meeting_helpers import meetings_fixture
from .test_factory_commercial import setup as commercial_setup


class ServedSchemaTests(SimpleTestCase):
    def schema(self, line):
        return intake.INPUTS_BY_LINE[line]

    def test_bounded_reference_lines_serve_the_real_pattern(self):
        for line in ('finance-schedules/v1', 'finance-ppe/v1', 'pmo-finance/v1'):
            field = self.schema(line)['properties']['reference']
            self.assertEqual((field['maxLength'], field['pattern']), (100, '^' + reference_rule.PATTERN + '$'), line)
            self.assertIn('no spaces', field['description'])
        self.assertNotIn('pattern', self.schema('pmo-escalation/v1')['properties']['reference'])

    def test_minutes_reference_is_optional_and_other_lines_still_require_it(self):
        self.assertNotIn('reference', self.schema('pmo-minutes/v1')['required'])
        self.assertNotIn('reference', self.schema('pmo-weekly-report/v1')['required'])   # 9 Dec 2026: the week names the work

    def test_leadership_schema_requires_only_what_the_start_reads(self):
        inputs = self.schema('pmo-leadership-report/v1')['properties']['intake']['properties']['inputs']
        for name in ('scope', 'selections', 'content_id'):
            self.assertIn(name, inputs['properties'])
            self.assertNotIn(name, inputs['required'])
        self.assertEqual(set(inputs['required']), {'template_id', 'kind', 'audience'})

    def test_a_lead_is_served_a_schema_without_scope_selections_or_content(self):
        served = intake.served_schema('pmo-leadership-report/v1', True, None)
        inputs = served['properties']['intake']['properties']['inputs']
        self.assertTrue({'scope', 'selections', 'content_id'}.isdisjoint(inputs['properties']))
        self.assertIn('template_id', inputs['required'])
        full = intake.served_schema('pmo-leadership-report/v1', False, None)
        self.assertIn('selections', full['properties']['intake']['properties']['inputs']['properties'])

    def test_error_body_documents_next_step_and_version_moved(self):
        self.assertIn('next', urls.ERROR['properties'])
        self.assertNotIn('next', urls.ERROR['required'])
        document = urls.contract()
        self.assertEqual(document['info']['version'], '1.85.0')
        self.assertIn('rfp_intake_missing', document['components']['schemas']['Error']['properties']['code']['description'])


class RefusalCodeTests(SimpleTestCase):
    def code(self, sentence):
        return validation_parts(ValidationError(sentence))[:2]

    def test_each_known_refusal_has_a_stable_code(self):
        expected = {
            'Log this case RFP intake first': (422, 'rfp_intake_missing'),
            'Capture initial engagement before assignment or registration': (422, 'engagement_missing'),
            'Same-case engagement/assignment/registration source evidence required': (422, 'engagement_source_missing'),
            'Selected meeting version does not match the requested meeting reference': (422, 'meeting_reference_mismatch'),
            'Exact private commercial intake and hash required': (422, 'commercial_intake_invalid'),
            'Review changed sources in the existing Emergency work': (422, 'existing_work_changed'),
            'Staff work uses only exact payroll and exception rules': (422, 'bu_inputs_invalid'),
            'Leadership reports automatically use all PSL projects and their permitted records.': (
                422, 'leadership_selection_not_allowed'),
            'The supplied schedule evidence is not valid structured data.': (422, 'schedule_evidence_invalid'),
            'Private storage is unavailable. Try again later.': (422, 'storage_unavailable'),
            reference_rule.MESSAGE: (422, 'reference_invalid'),
            'STALE_VERSION: select the exact current version of this meeting reference': (409, 'meeting_version_stale'),
        }
        for sentence, answer in expected.items():
            self.assertEqual(self.code(sentence), answer, sentence)
        self.assertEqual(self.code('IDEMPOTENCY_CONFLICT: changed forecast intent'), (409, 'idempotency_conflict'))
        self.assertEqual(self.code('Something else entirely'), (422, 'action_unavailable'))
        self.assertIsNone(classify('Something else entirely'))

    def test_every_listed_code_is_served(self):
        self.assertTrue({'existing_work', 'other_initiator', 'rfp_intake_missing', 'stale_version'} <= set(START_REFUSAL_CODES))

    def test_reference_sentence_says_what_is_allowed(self):
        self.assertIn('letters, numbers, dot, dash, colon or underscore, no spaces', reference_rule.MESSAGE)
        self.assertTrue(reference_rule.valid('INV-0.1:a_b'))
        for bad in ('has space', '-leading', '', 'x' * 101, None):
            self.assertFalse(reference_rule.valid(bad), bad)


class NextStepTests(TestCase):
    def setUp(self):
        self.actor, self.case = setup_case(username='start-next-actor')
        self.other = get_user_model().objects.create_user('start-next-other')

    def work(self, actor, key='K-1', line='pmo-finance/v1'):
        return FactoryWork.objects.create(case=self.case, actor=actor, key=key, definition=line, request={},
                                          request_hash='1' * 64, business_key=key.ljust(64, '0'))

    def refuse(self, sentence, line='pmo-finance/v1', key='K-NEW'):
        return refusal(ValidationError(sentence), self.actor, line, self.case.pk, key)

    def test_own_existing_work_opens_that_work(self):
        work = self.work(self.actor)
        problem = self.refuse('IDEMPOTENCY_CONFLICT: planning intent or initiator differs')
        self.assertEqual((problem.status, problem.code), (409, 'existing_work'))
        self.assertEqual(problem.next, {'action': 'open_work', 'work_id': work.pk})

    def test_work_started_by_someone_else_asks_that_person(self):
        self.work(self.other)
        problem = self.refuse('IDEMPOTENCY_CONFLICT: planning intent or initiator differs')
        self.assertEqual((problem.status, problem.code), (409, 'other_initiator'))
        self.assertEqual(problem.next['action'], 'ask_person')
        self.assertEqual(problem.next['name'], 'start-next-other')

    def test_a_conflict_with_no_work_on_the_project_keeps_the_generic_code(self):
        problem = self.refuse('IDEMPOTENCY_CONFLICT: planning intent or initiator differs', line='finance-ppe/v1')
        self.assertEqual((problem.code, problem.next), ('idempotency_conflict', None))

    def test_a_missing_earlier_step_points_to_the_line_that_does_it(self):
        problem = self.refuse('Log this case RFP intake first', line='rfp-response/v1')
        self.assertEqual((problem.status, problem.code), (422, 'rfp_intake_missing'))
        self.assertEqual(problem.next['action'], 'start_line')
        self.assertEqual(problem.next['case_id'], str(self.case.pk))
        engagement = self.refuse('Capture initial engagement before assignment or registration')
        self.assertEqual(engagement.next, {'action': 'start_line', 'line': 'engagement/v1', 'case_id': str(self.case.pk)})

    def test_changed_sources_open_the_existing_work_and_stale_opens_the_project(self):
        work = self.work(self.actor)
        problem = self.refuse('Review changed sources in the existing Emergency work')
        self.assertEqual(problem.next, {'action': 'open_work', 'work_id': work.pk})
        stale = self.refuse('STALE_VERSION: refresh project before intake')
        self.assertEqual((stale.code, stale.next), ('stale_version', {'action': 'open_project', 'case_id': str(self.case.pk)}))


class StartThroughTheApiTests(TestCase):
    def post(self, body):
        return self.client.post('/api/v1/work', body, content_type='application/json')

    def test_minutes_start_derives_the_reference_from_the_chosen_meeting_and_labels_are_plain(self):
        actor, case, _, notes, template, _, meeting, _ = meetings_fixture()
        self.client.force_login(actor)
        url = f'/api/v1/projects/{case.pk}/intake-sources'
        labels = {}
        for field in ('data.meeting_version_id', 'data.evidence_id', 'data.template_id'):
            items = self.client.get(url, {'line': 'pmo-minutes/v1', 'field': field}).json()['items']
            labels[field] = [item['label'] for item in items]
        self.assertTrue(all('#' not in label for values in labels.values() for label in values), labels)
        self.assertRegex(labels['data.meeting_version_id'][0], r'^Review delivery and actions \(STATUS-001\), v1, \d+ \w{3} \d{4}$')
        self.assertRegex(labels['data.evidence_id'][0], r'^Meeting notes, v1, \d+ \w{3} \d{4}$')
        self.assertRegex(labels['data.template_id'][0], r'^Formal minutes, v\d+$')
        data = {'protocol': 'factory-minutes-intake/v1', 'meeting_version_id': meeting.pk, 'evidence_id': notes.pk,
                'template_id': template.pk, 'audience': 'internal', 'publish': False}
        base = {'line': 'pmo-minutes/v1', 'case_id': str(case.pk), 'case_revision': rev(case), 'background': False,
                'idempotency_key': 'MIN-1', 'intake': {'data': data}}
        started = self.post(base)
        self.assertEqual(started.status_code, 200, started.content)
        self.assertEqual(FactoryWork.objects.get(pk=started.json()['work_id']).request['reference'], 'STATUS-001')
        fresh = self.post({**base, 'idempotency_key': 'MIN-2', 'intake': {'data': {**data, 'meeting_version_id': 999999999}}, 'case_revision': rev(case)})
        self.assertEqual((fresh.status_code, fresh.json()['code']), (422, 'reference_invalid'))

    def test_commercial_choice_offers_the_intake_record_the_start_accepts(self):
        found = commercial_setup()
        actor, case, head = found['actor'], found['case'], found['head']
        self.client.force_login(actor)
        answer = self.client.get(f'/api/v1/projects/{case.pk}/intake-sources', {'line': 'commercial/v1', 'field': 'head_id'}).json()
        self.assertEqual([item['id'] for item in answer['items']], [head.pk])
        self.assertRegex(answer['items'][0]['label'], r'^Commercial intake, v1, \d+ \w{3} \d{4}$')
        started = self.post({'line': 'commercial/v1', 'case_id': str(case.pk), 'case_revision': rev(case),
                             'idempotency_key': 'COMM-API', 'background': False, 'reference': 'Commercial via the form',
                             'intake': {'head_id': answer['items'][0]['id']}})
        self.assertEqual(started.status_code, 200, started.content)
        self.assertEqual(started.json()['work_id'], found['work'].pk)

    def test_a_refused_start_returns_code_message_and_next_step(self):
        actor, case = setup_case(username='start-refused')
        self.client.force_login(actor)
        body = {'line': 'rfp-response/v1', 'case_id': str(case.pk), 'case_revision': rev(case), 'background': False,
                'idempotency_key': 'RFP-1', 'reference': 'Response',
                'intake': {'payload': {'response_evidence': None, 'public_terms': None, 'lessons': None,
                                       'sources': {'requirements': None, 'plan': None, 'costing': None}, 'matrix': []}}}
        answer = self.post(body)
        self.assertEqual(answer.status_code, 422, answer.content)
        found = answer.json()
        self.assertEqual(found['code'], 'rfp_intake_missing')
        self.assertEqual(found['message'], 'Log this case RFP intake first')
        self.assertEqual(found['next']['action'], 'start_line')

    def test_a_reference_with_spaces_is_refused_before_the_start_with_the_served_pattern(self):
        actor, case = setup_case(username='start-reference')
        self.client.force_login(actor)
        answer = self.post({'line': 'finance-ppe/v1', 'case_id': str(case.pk), 'case_revision': rev(case), 'background': False,
                            'idempotency_key': 'PPE-1', 'reference': 'has spaces',
                            'intake': {'register_id': 1, 'prior_id': None, 'ledger_id': None}})
        self.assertEqual(answer.status_code, 422)
