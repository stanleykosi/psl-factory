import os
from inspect import signature
from unittest.mock import patch
from uuid import uuid4

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, SimpleTestCase, TestCase
from django.urls import resolve
from jsonschema import Draft202012Validator, FormatChecker

from apps.agents import assistant
from apps.agents.models import AgentJob, CaseUpload
from apps.agents.upload_jobs import ROLES
from apps.core.factory_api.intake import INTAKE_GRANTS, NO_REFERENCE, STARTS
from apps.core.factory_api.urls import contract, operation_id
from apps.finance.models import InvoiceIssue, InvoiceJob
from apps.identity.models import Grant
from apps.workflows import factory, factory_minutes
from apps.workflows.factory_definitions import DEFINITIONS
from apps.workflows.models import FactoryProgress, FactoryWork, HumanTask
from tests.factory_helpers import fixture
from tests.helpers import rev, setup_case
from tests.meeting_helpers import meetings_fixture
from tests.obligation_helpers import factory_identified


BASE = '/api/v1'
SPEC = contract()


class ContractTests(SimpleTestCase):
    def test_django_reverse_calls_in_tests_use_registered_routes(self):
        import ast
        from pathlib import Path
        from django.urls import get_resolver

        registered = set(get_resolver().reverse_dict) | set(get_resolver('config.cold_urls').reverse_dict)
        missing = []
        for path in sorted(Path(__file__).parent.glob('test*.py')):
            source = path.read_text(encoding='utf-8')
            if 'django.urls' not in source or 'reverse' not in source:
                continue
            tree = ast.parse(source, filename=str(path))
            names = {alias.asname or alias.name for node in ast.walk(tree)
                     if isinstance(node, ast.ImportFrom) and node.module == 'django.urls'
                     for alias in node.names if alias.name == 'reverse'}
            for node in ast.walk(tree):
                if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                        and node.func.id in names and node.args and isinstance(node.args[0], ast.Constant)):
                    route = node.args[0].value
                    if isinstance(route, str) and ':' not in route and route not in registered:
                        missing.append(f'{path.name}:{node.lineno} {route}')
        self.assertEqual(missing, [])

    def test_every_correction_contract_matches_the_native_command_signature(self):
        from apps.core.factory_api.corrections import CORRECTIONS, correction_fields

        self.assertEqual(len(CORRECTIONS), 17)
        for line, command in CORRECTIONS.items():
            with self.subTest(line=line):
                signature(command).bind(None, 1, 1, 1, reason='Synthetic reason', **dict.fromkeys(correction_fields(line)))

    def test_weekly_update_and_planning_screen_entries_have_their_own_workflows(self):
        import json
        from django.conf import settings

        screens = json.loads((settings.BASE_DIR / 'contracts/factory-api-screen-map.json').read_text())['screens']
        weekly, planning = screens['SCR-25'], screens['SCR-42']
        self.assertIn('weekly client update', weekly['journey'])
        self.assertIn('POST /work/{work_id}/reviews', weekly['json'])
        self.assertIn('/work/[id]/decide', weekly['frontend'])
        self.assertNotIn('GET /work/{work_id}/rfp-answers', weekly['json'])
        self.assertIn('Planning readiness', planning['journey'])
        self.assertIn('GET /projects/{case_id}/planning', planning['json'])
        self.assertIn('/work/[id]/respond', planning['frontend'])

    def test_document_checks_and_company_connection_are_mapped_to_existing_screens(self):
        from apps.core.management.commands.export_factory_api import expand_screen_map

        screens = {row['state_id'][:6]: row for row in expand_screen_map()['states']}
        self.assertIn('/setup/accounting-connection', screens['SCR-13']['frontend'])
        for operation in ('GET /setup/accounting-connection', 'POST /setup/accounting-connection/authorize',
                          'POST /setup/accounting-connection/disconnect'):
            self.assertIn(operation, screens['SCR-13']['json'])
        self.assertIn('GET /projects/{case_id}/commercial-response/sent/{record_id}/proof',
                      screens['SCR-16']['json'])
        for group, kind in (('SCR-31', 'change'), ('SCR-50', 'emergency')):
            self.assertIn(f'POST /work/{{work_id}}/{kind}/document-check', screens[group]['json'])
            self.assertIn(f'GET /work/{{work_id}}/{kind}', screens[group]['json'])
        self.assertIn('GET /work/{work_id}/emergency/report.pdf', screens['SCR-50']['json'])

    def test_contract_matches_mounted_routes_and_all_native_start_lines(self):
        from apps.workflows.native_station_contracts import DEFINITION as source_triggered
        self.assertEqual(set(STARTS), set(DEFINITIONS) - {source_triggered})
        self.assertEqual(set(STARTS), set(INTAKE_GRANTS))
        for line, (starter, schema) in STARTS.items():
            common = {'case_id': None, 'key': None, 'expected': None}
            if line not in NO_REFERENCE:
                common['reference'] = None
            for shape in schema.get('oneOf', (schema,)):
                signature(starter).bind(None, **common, **dict.fromkeys(shape['properties']))
        self.assertEqual(self.client.get(f'{BASE}/openapi.json').json(), SPEC)
        ids = set()
        for route, methods in SPEC['paths'].items():
            for method, operation in methods.items():
                self.assertNotIn(operation['operationId'], ids)
                ids.add(operation['operationId'])
                example = route
                for parameter in operation['parameters']:
                    if parameter['in'] == 'path':
                        value = 'example' if parameter['schema']['type'] == 'string' else '1'
                        if parameter['schema'].get('format') == 'uuid':
                            value = str(uuid4())
                        elif parameter['schema'].get('enum'):
                            value = parameter['schema']['enum'][0]
                        elif parameter['schema'].get('pattern'):
                            value = 'a' * 64
                        example = example.replace('{' + parameter['name'] + '}', value)
                    Draft202012Validator.check_schema(parameter['schema'])
                self.assertEqual(operation_id(resolve(example).func.api_handlers[method.upper()]), operation['operationId'])
                for code, response in operation['responses'].items():
                    if code.startswith('2'):
                        for media in response['content'].values():
                            Draft202012Validator.check_schema(media['schema'])
                if 'requestBody' in operation:
                    for content in operation['requestBody']['content'].values():
                        Draft202012Validator.check_schema(content['schema'])
        self.assertGreaterEqual(len(ids), 38)
        self.assertEqual(self.client.get(f'{BASE}/unknown').json()['code'], 'not_found')

    def test_main_branch_snapshot_and_coverage_index_match_live_contract(self):
        import json
        from django.conf import settings
        from apps.core.management.commands.export_factory_api import coverage
        from tests.api_state_plan import read_plan

        snapshot = settings.BASE_DIR / 'contracts/psl-factory.openapi.json'
        self.assertEqual(json.loads(snapshot.read_text(encoding='utf-8')), SPEC)
        index = coverage()
        self.assertEqual((index['inventory'], index['screen_groups']), (262, 59))
        self.assertEqual((index['screen_groups_with_native_steps'], index['states_in_groups_with_native_steps']), (0, 0))
        self.assertTrue(all(state['json'] for state in index['states']))
        inventory, assertions = read_plan()
        self.assertEqual(len(assertions), len(inventory))
        operations = {entry['operationId']: entry['responses']
                      for path in SPEC['paths'].values() for entry in path.values()}
        for row in assertions:
            for response in row['required_responses'].split():
                name, status = response.split(':')
                self.assertIn(status, operations[name], row['state_id'])
        self.assertEqual(len(index['processes']), 108)
        self.assertEqual(sum(row['execution'] == 'native_source_event' for row in index['processes']), 63)
        for row in index['processes']:
            if row['intake_api']:
                self.assertIn('post', SPEC['paths'][row['intake_api']])
            self.assertIn('get', SPEC['paths'][row['tracking_api'].split('?', 1)[0]])


class FactoryApiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.data = fixture(username='api-synthetic-finance')
        cls.actor, cls.case, cls.work = (cls.data[key] for key in ('actor', 'case', 'work'))
        cls.outsider, cls.other_case = setup_case(username='api-other-operator')

    def test_milestone_completion_queues_exact_finance_handoff(self):
        from apps.finance.models import Handoff
        from apps.workflows.services import run_once
        from tests.helpers import signed

        actor, case = setup_case(username='api-milestone-operator')
        proof = signed(actor, case)['completion']
        self.client.force_login(actor)
        url = f'{BASE}/projects/{case.pk}/milestones/completions'
        options = self.client.get(url).json()
        self.assertIn(proof.pk, [row['id'] for row in options['proofs']])
        self.assertTrue(options['can_complete'])
        body = {'revision': options['revision'], 'evidence_id': proof.pk, 'name': 'Synthetic completion'}
        saved = self.client.post(url, body, content_type='application/json')
        self.assertEqual(saved.status_code, 201, saved.content)
        self.assertTrue(run_once(case_id=case.pk))
        handoff = Handoff.objects.get(milestone_id=saved.json()['id'])
        self.assertEqual(handoff.milestone.evidence_id, proof.pk)
        milestone = f'{BASE}/projects/{case.pk}/milestones/{handoff.milestone_id}'
        readback = self.check(self.client.get(milestone), '/projects/{case_id}/milestones/{milestone_id}')
        self.assertEqual((readback['id'], readback['evidence_id'], readback['proof_version']),
                         (handoff.milestone_id, proof.pk, proof.version))
        self.assertEqual(self.client.post(url, body, content_type='application/json').status_code, 409)
        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(milestone).status_code, 404)

    def test_milestone_uses_a_checked_private_pdf_copy_and_keeps_the_finance_handoff(self):
        from hashlib import sha256

        from apps.core.models import Evidence
        from apps.finance.models import Handoff
        from apps.workflows.services import run_once
        from tests.helpers import signed
        from tests.test_bank_receipt_capture import pdf_file

        actor, case = setup_case(username='api-pdf-milestone-operator')
        signed(actor, case)
        data = pdf_file('completion.pdf').read()
        upload = CaseUpload.objects.create(case=case, actor=actor, name='completion.pdf', key='milestone-test-copy',
                                           size=len(data), sha256=sha256(data).hexdigest())
        self.client.force_login(actor)
        url = f'{BASE}/projects/{case.pk}/milestones/completions'
        body = {'revision': rev(case), 'name': 'Completion recorded by PMO', 'upload_id': upload.pk, 'checked': True}
        with patch('adapters.case_uploads.read', return_value=data):
            result = self.client.post(url, body, content_type='application/json')
        self.assertEqual(result.status_code, 201, result.content)
        evidence = Evidence.objects.get(pk=result.json()['evidence_id'], case=case)
        self.assertEqual(evidence.kind, 'completion')
        self.assertIn(upload.sha256, evidence.body)
        self.assertTrue(run_once(case_id=case.pk))
        self.assertTrue(Handoff.objects.filter(milestone_id=result.json()['id']).exists())
        self.assertEqual(self.client.get(f'{url}?name=Completion recorded by PMO').json()['hold'], 'name_in_use')

    def post(self, url, body, client=None, **headers):
        return (client or self.client).post(BASE + url, body, content_type='application/json', **headers)

    def check(self, response, path, *, method='get', status=200):
        self.assertEqual(response.status_code, status, response.content[:700])
        self.assertIn('no-store', response.headers['Cache-Control'])
        value = response.json()
        schema = SPEC['paths'][BASE + path][method]['responses'][str(status)]['content']['application/json']['schema']
        Draft202012Validator(schema, format_checker=FormatChecker()).validate(value)
        return value

    def test_session_csrf_read_only_errors_and_html_route(self):
        client = Client(enforce_csrf_checks=True)
        self.assertEqual(client.get(f'{BASE}/me').json()['code'], 'unauthenticated')
        client.force_login(self.actor)
        profile = self.check(client.get(f'{BASE}/me'), '/me')
        self.assertIn('pmo-finance/v1', profile['startable_lines'])
        origin = 'https://frontend.example.test'
        headers = {'HTTP_ORIGIN': origin, 'HTTP_X_CSRFTOKEN': profile['csrf_token']}
        self.assertEqual(self.post('/tasks/1/claim', {}, client, **headers).status_code, 403)
        with self.settings(CSRF_TRUSTED_ORIGINS=[origin]):
            frontend_client = Client(enforce_csrf_checks=True)
            frontend_client.cookies = client.cookies.copy()
            self.assertEqual(self.post('/tasks/1/claim', {}, frontend_client, HTTP_ORIGIN=origin).status_code, 403)
            self.assertEqual(self.post('/tasks/1/claim', {}, frontend_client, **headers).status_code, 422)
        url = f'/work/{self.work.pk}/background'
        payload = {'expected_revision': self.work.revision, 'enabled': True}
        response = self.post(url, payload, client)
        self.assertEqual((response.status_code, response.json()['code']), (403, 'csrf_failed'))
        self.assertFalse(FactoryProgress.objects.exists())
        self.check(self.post(url, payload, client, HTTP_X_CSRFTOKEN=profile['csrf_token']),
                   '/work/{work_id}/background', method='post', status=202)
        self.assertTrue(FactoryProgress.objects.filter(work=self.work, requested_by=self.actor).exists())
        self.assertEqual(client.get(f'{BASE}/work/{self.work.pk}').json()['reference'], self.work.request['reference'])
        self.assertEqual(self.post(url, {**payload, 'expected_revision': 1.0}, client,
                                   HTTP_X_CSRFTOKEN=profile['csrf_token']).status_code, 422)

    def test_a_list_asks_for_the_readers_access_once_and_rows_stay_the_same(self):
        from django.core.cache import cache
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        from apps.core.read_observation import observation_scope
        from apps.workflows import factory_views

        def access_reads(rows):
            cache.clear()
            with CaptureQueriesContext(connection) as queries, observation_scope():
                for _ in range(rows):
                    factory_views.listed_presentation(self.actor, self.work)
            return sum('"identity_grant"."id" AS "pk"' in q['sql'] for q in queries)

        self.assertEqual(access_reads(1), 1)
        self.assertEqual(access_reads(4), 1)
        cache.clear()
        alone = factory_views.listed_presentation(self.actor, self.work)
        cache.clear()
        with observation_scope():
            shared = factory_views.listed_presentation(self.actor, self.work)
        self.assertEqual(alone, shared)

    def test_current_scope_and_bounded_queue_do_not_expose_private_work(self):
        self.client.force_login(self.actor)
        work_url = f'{BASE}/work/{self.work.pk}'
        detail = self.check(self.client.get(work_url), '/work/{work_id}')
        self.assertEqual(detail['line'], self.work.definition)
        self.assertFalse(detail['tasks'])
        self.check(self.client.get(work_url + '/history'), '/work/{work_id}/history')
        queue = self.check(self.client.get(f'{BASE}/work?queue=mine'), '/work')
        row = next(row for row in queue['items'] if row['id'] == self.work.pk)
        self.assertIsNotNone(row['station'])
        counts = self.check(self.client.get(f'{BASE}/work/counts?verified_month=2026-11'), '/work/counts')
        self.assertEqual(counts['verified_month'], '2026-11')
        line = next(line for line in counts['lines'] if line['key'] == self.work.definition)
        self.assertGreaterEqual(sum(station['count'] for station in line['stations']), 1)
        finance = self.check(self.client.get(f'{BASE}/work/source-queues'), '/work/source-queues')
        self.assertIn('accounting-intake', [source['key'] for row in finance['items'] for source in row['sources']])
        self.check(self.client.get(f'{BASE}/projects'), '/projects')
        self.check(self.client.get(f'{BASE}/projects/{self.case.pk}'), '/projects/{case_id}')
        self.check(self.client.get(f'{BASE}/projects/{self.case.pk}/documents'), '/projects/{case_id}/{tab}')
        self.check(self.client.get(f'{BASE}/projects/{self.case.pk}/money'), '/projects/{case_id}/money')
        self.check(self.client.get(f'{BASE}/projects/{self.case.pk}/month-end'), '/projects/{case_id}/month-end')
        self.check(self.client.get(f'{BASE}/overview'), '/overview')
        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(work_url).json(), self.client.get(f'{BASE}/work/9999999').json())
        self.assertFalse(self.client.get(f'{BASE}/work?queue=mine').json()['items'])
        self.assertEqual(self.client.get(f'{BASE}/projects/{self.case.pk}/money').status_code, 404)

    def test_line_catalogue_identifies_the_typed_submit_endpoint_and_eligible_projects(self):
        self.client.force_login(self.actor)
        items = self.check(self.client.get(f'{BASE}/lines'), '/lines')['items']
        invoice = next(row for row in items if row['key'] == 'pmo-finance/v1')
        self.assertEqual(invoice['submit_url'], f'{BASE}/work')
        chooser = self.check(self.client.get(invoice['project_options_url']), '/lines/projects')
        self.assertEqual([row['case_id'] for row in chooser['items']], [str(self.case.pk)])
        self.assertEqual(chooser['items'][0]['case_revision'], rev(self.case))
        self.assertEqual(chooser['items'][0]['django_url'], f'/projects/{self.case.pk}')
        self.assertIsNone(chooser['next_page'])
        self.assertFalse(self.client.get(invoice['project_options_url'] + '&q=Unmatched').json()['items'])
        for query in ('', '?line=process-handoff/v1', '?line=pmo-finance/v1&page=0'):
            self.assertEqual(self.client.get(f'{BASE}/lines/projects' + query).json()['code'], 'invalid_filter')

    def test_the_project_chooser_shows_the_bid_reference_beside_the_name_and_searches_it(self):
        # finding 69: two projects can share a name, so the bid's reference tells them apart
        from apps.pmo.rfp_models import RFPCase
        self.client.force_login(self.actor)
        url = f'{BASE}/lines/projects?line=pmo-finance/v1'
        plain = self.client.get(url).json()['items'][0]['title']
        RFPCase.objects.create(case=self.case, tenant=self.case.tenant, reference='OFF-RFP-2026-11-B')
        self.assertEqual(self.client.get(url).json()['items'][0]['title'], f'{plain} · OFF-RFP-2026-11-B')
        self.assertEqual(len(self.client.get(url + '&q=off-rfp-2026').json()['items']), 1)
        self.assertFalse(self.client.get(url + '&q=OFF-RFP-2099').json()['items'])

    def test_native_invoice_claim_review_and_stale_revision(self):
        native = self.data
        factory.run_until_wait(self.work.pk)
        work = factory_identified(native)
        task = HumanTask.objects.filter(case=self.case, kind='factory_review', status='open').latest('pk')
        self.client.force_login(self.outsider)
        claim_url = f'/tasks/{task.pk}/claim'
        self.assertEqual(self.post(claim_url, {'expected_revision': task.revision}).status_code, 404)
        self.client.force_login(self.actor)
        packet = self.check(self.client.get(f'{BASE}/tasks/{task.pk}'), '/tasks/{task_id}')['invoice_packet']
        self.assertEqual(packet['amount'], '42.00')
        self.assertNotIn('recipient_id', packet)
        claim = self.check(self.post(claim_url, {'expected_revision': task.revision}),
                           '/tasks/{task_id}/claim', method='post')
        self.assertEqual(self.post(claim_url, {'expected_revision': task.revision}).status_code, 409)
        current = self.client.get(f'{BASE}/tasks/{task.pk}').json()
        self.assertIn(native['proof'].pk, [row['id'] for row in current['review_evidence']])
        decision = self.check(self.post(f'/tasks/{task.pk}/decision', {
            'expected_revision': claim['revision'], 'verdict': 'approve',
            'evidence_id': native['proof'].pk, 'note': 'Reviewed the exact fictional invoice packet.',
        }), '/tasks/{task_id}/decision', method='post')
        self.assertEqual(decision['verdict'], 'approve')
        history = self.client.get(f'{BASE}/work/{work.pk}/history?kind=decision').json()
        self.assertIn('approve', [row['status'] for row in history['items']])
        self.assertEqual(history['items'][0]['reason'], 'Reviewed the exact fictional invoice packet.')
        self.assertEqual(history['items'][0]['evidence_id'], native['proof'].pk)
        self.assertFalse(InvoiceJob.objects.filter(invoice=work.invoice).exists())
        self.assertFalse(InvoiceIssue.objects.filter(invoice=work.invoice).exists())

    @patch.dict(os.environ, {'OPENROUTER_MODEL': 'synthetic', 'OPENROUTER_API_KEY': 'synthetic'})
    def test_assistant_replays_current_sources_and_hides_answer_after_revocation(self):
        self.client.force_login(self.actor)
        opened = self.check(self.post('/assistant/conversations', {
            'case_id': str(self.case.pk), 'agent': 'tola', 'idempotency_key': str(uuid4()),
        }), '/assistant/conversations', method='post')
        conversation_url = '/assistant/conversations/' + opened['conversation_id']
        self.assertEqual(opened['django_url'], '/assistant/' + opened['conversation_id'])
        recent = self.client.get(BASE + '/assistant/conversations')
        self.assertEqual(recent.status_code, 200, recent.content)
        self.assertIn(opened['conversation_id'], str(recent.json()))
        source = next(item['key'] for item in self.client.get(BASE + conversation_url).json()['available_sources']
                      if item['label'] == 'Commercial requirements')
        body = {'text': 'What did the fictional requirements say?', 'source_keys': [source],
                'idempotency_key': str(uuid4())}
        for _ in range(2):
            self.check(self.post(conversation_url + '/messages', body),
                       '/assistant/conversations/{conversation_id}/messages', method='post', status=202)
        queued = self.client.get(BASE + conversation_url).json()['messages']
        self.assertEqual([row['status'] for row in queued], ['queued'])

        def answer(*args, **kwargs):
            active = self.client.get(BASE + conversation_url).json()['messages']
            self.assertEqual([row['status'] for row in active], ['running'])
            self.assertIsNone(active[0]['answer'])
            return {'answer': 'The source describes the fictional requirement.', 'citations': ['S1'], 'next_work': ''}

        with patch('adapters.openrouter.answer', side_effect=answer):
            self.assertTrue(assistant.worker_once())
        response = self.check(self.client.get(BASE + conversation_url), '/assistant/conversations/{conversation_id}')
        self.assertEqual(len(response['messages']), 1)
        self.assertTrue(response['messages'][0]['answer'])
        Grant.objects.filter(case=self.case, user=self.actor, action='commercial.read').update(active=False)
        response = self.client.get(BASE + conversation_url).json()
        self.assertEqual(response['messages'][0]['status'], 'source_changed')
        self.assertIsNone(response['messages'][0]['answer'])
        self.assertEqual(response['messages'][0]['sources'], [])
        turn_url = BASE + '/assistant/turns/' + body['idempotency_key']
        self.assertNotContains(self.client.get(turn_url), 'The source describes the fictional requirement.')

    @patch.dict(os.environ, {'OPENROUTER_MODEL': 'synthetic', 'OPENROUTER_API_KEY': 'synthetic'})
    def test_assistant_draft_version_starts_only_the_exact_reviewed_work(self):
        self.client.force_login(self.actor)
        started = self.post('/assistant/conversations', {
            'case_id': str(self.case.pk), 'agent': 'chidi', 'idempotency_key': str(uuid4()),
        }).json()
        url = '/assistant/conversations/' + started['conversation_id']
        key = str(uuid4())
        self.assertEqual(self.post(url + '/messages', {
            'text': 'Can I prepare the invoice for this exact milestone?', 'idempotency_key': key,
        }).status_code, 202)
        with patch('adapters.openrouter.answer', return_value={
            'answer': 'Use the exact fictional milestone handoff.', 'citations': ['S2'], 'next_work': 'pmo-finance/v1',
        }):
            self.assertTrue(assistant.worker_once())
        draft_url = '/assistant/turns/' + key + '/draft'
        options = self.check(self.client.get(BASE + draft_url + '-options'), '/assistant/turns/{turn_id}/draft-options')
        choices = self.client.get(options['source_options_url'] + '&field=handoff_id').json()
        self.assertIn(self.data['handoff'].pk, [row['id'] for row in choices['items']])
        payload = {
            'line': 'pmo-finance/v1', 'case_revision': rev(self.case), 'draft_version': None, 'background': False,
            'draft': {'reference': self.work.request['reference'], 'mode': 'completion', 'due_date': None,
                      'coverage': self.data['coverage'].pk, 'handoff': self.data['handoff'].pk,
                      'preparation': None, 'invoice': None},
        }
        saved = self.check(self.post(draft_url, payload), '/assistant/turns/{turn_id}/draft', method='post')
        self.assertEqual(saved['draft_version'], 1)
        draft_href = started['django_url'] + '?assistant_turn=' + key
        self.assertEqual(saved['django_url'], draft_href)
        self.assertEqual(self.client.get(BASE + url).json()['messages'][0]['draft_url'], draft_href)
        self.assertIsNone(saved['started_work_id'])
        self.assertEqual(self.check(self.client.get(BASE + draft_url), '/assistant/turns/{turn_id}/draft'), saved)
        start_url = '/assistant/turns/' + key + '/start'
        payload['draft_version'] = 1
        changed = {**payload, 'draft': {**payload['draft'], 'reference': 'UNREVIEWED-TEST'}}
        self.assertEqual(self.post(start_url, changed).status_code, 422)
        for _ in range(2):
            result = self.check(self.post(start_url, payload), '/assistant/turns/{turn_id}/start', method='post')
            self.assertEqual(result['work_id'], self.work.pk)
        self.assertEqual(FactoryWork.objects.filter(case=self.case).count(), 1)
        self.assertFalse(InvoiceIssue.objects.filter(invoice__case=self.case).exists())

    def test_api_cancel_preserves_existing_work_record(self):
        self.client.force_login(self.actor)
        path = f'/work/{self.work.pk}/control'
        response = self.check(self.post(path, {'expected_revision': self.work.revision, 'action': 'cancel'}),
                              '/work/{work_id}/control', method='post')
        self.work.refresh_from_db()
        self.assertTrue(self.work.cancel_requested)
        self.assertEqual(response['work_id'], self.work.pk)
        self.assertEqual(self.post(path, {'expected_revision': self.work.revision, 'action': 'resume'}).status_code, 422)

    @patch.dict(os.environ, {'OPENROUTER_MODEL': 'synthetic'})
    def test_private_file_review_and_exact_handoff(self):
        self.client.force_login(self.actor)
        route = f'/cases/{self.case.pk}/files'
        with patch('adapters.case_uploads.put') as store:
            response = self.client.post(BASE + route, {
                'file': [SimpleUploadedFile('one.txt', b'one'), SimpleUploadedFile('two.txt', b'two')],
                'unlisted': 'extra field',
            })
            self.assertEqual(response.status_code, 422)
            self.assertEqual({field['name'] for field in response.json()['fields']}, {'file', 'unlisted'})
            store.assert_not_called()
            file = self.check(self.client.post(BASE + route, {
                'file': SimpleUploadedFile('facts.txt', b'Fictional release facts.'),
            }), '/cases/{case_id}/files', method='post')
            self.assertEqual(store.call_args.args[1], b'Fictional release facts.')
        self.assertTrue(CaseUpload.objects.filter(pk=file['upload_id'], actor=self.actor).exists())
        queue_path = f'{route}/{file["upload_id"]}/drafts'
        for role in ROLES:
            queued = self.check(self.post(queue_path, {'role': role}), '/cases/{case_id}/files/{upload_id}/drafts',
                                method='post', status=202)
            self.assertEqual(queued['role'], role)
        self.assertEqual(AgentJob.objects.filter(upload_id=file['upload_id']).count(), 8)
        job = AgentJob.objects.get(upload_id=file['upload_id'], role='A02')
        job.status = 'draft'
        job.result = {'summary': 'Synthetic release source', 'quotes': ['Fictional release facts.'], 'gaps': [],
                      'source_sha256': file['sha256'], 'model': 'synthetic'}
        job.save()
        job_path = f'/cases/{self.case.pk}/file-drafts/{job.pk}'
        draft = self.check(self.client.get(BASE + job_path), '/cases/{case_id}/file-drafts/{job_id}')['draft']
        self.assertEqual(draft['excerpts'], ['Fictional release facts.'])
        response = self.check(self.post(job_path + '/review', {
            'draft': draft['pin'], 'summary': 'Human-reviewed fictional release evidence', 'gaps': [],
            'note': 'Compared with the test file.',
        }), '/cases/{case_id}/file-drafts/{job_id}/review', method='post')
        self.assertEqual(response['status'], 'reviewed')
        response = self.check(self.post(job_path + '/handoff', {'role': 'A02', 'confirm': True}),
                              '/cases/{case_id}/file-drafts/{job_id}/handoff', method='post')
        self.assertIsNotNone(response['workflow_record_id'])
        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(BASE + job_path).status_code, 404)


class FactoryApiIntakeTests(TestCase):
    def test_minutes_reuses_native_intake_and_holds_background_without_execute_authority(self):
        actor, case, _, notes, template, *_ = meetings_fixture()
        for action in ('factory.start', 'factory.read'):
            Grant.objects.get_or_create(case=case, user=actor, action=action)
        Grant.objects.filter(case=case, user=actor, action='factory.execute').update(active=False)
        self.client.force_login(actor)
        payload = {
            'line': factory_minutes.DEFINITION, 'case_id': str(case.pk), 'case_revision': rev(case),
            'idempotency_key': 'API-MINUTES', 'background': True,
            'intake': {'data': {'protocol': factory_minutes.PROTOCOL, 'meeting_version_id': None,
                                'evidence_id': notes.pk, 'template_id': template.pk, 'audience': 'internal', 'publish': False}},
        }
        created = self.client.post(f'{BASE}/work', payload, content_type='application/json')
        self.assertEqual(created.status_code, 200, created.content[:500])
        work = FactoryWork.objects.get(pk=created.json()['work_id'])
        self.assertEqual(work.definition, factory_minutes.DEFINITION)
        self.assertFalse(FactoryProgress.objects.filter(work=work).exists())
        self.assertEqual(created.json()['background'], 'held')
        self.assertRegex(work.request['reference'], r'^MTG-\d+$')
        self.assertEqual(self.client.get(f'{BASE}/work/{work.pk}').json()['reference'], work.request['reference'])
