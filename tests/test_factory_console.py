from decimal import Decimal
from uuid import uuid4

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import Client, TestCase
from django.utils import timezone

from apps.core.design_views import discoverable_work
from apps.finance.models import Invoice, InvoiceDelivery, InvoiceIssue
from apps.identity.models import Grant
from apps.workflows import factory, factory_views
from apps.workflows.factory_definitions import DEFINITIONS
from apps.workflows.models import FactoryWork, HumanTask, TaskEvent
from tests.factory_helpers import fixture
from tests.helpers import rev, setup_case


class FactoryConsoleTests(TestCase):
    def post_json(self, path, data, *, status=200):
        response = self.client.post(path, data, content_type='application/json')
        self.assertEqual(response.status_code, status, response.content[:1000])
        return response.json()

    def test_start_chooser_offers_the_scoped_tola_conversation(self):
        reader, case = setup_case(username='chooser-tola-reader')
        self.client.force_login(reader)
        project = f'/api/v1/projects/{case.pk}'
        choices = self.client.get(project).json()['assistant']
        tola = next(choice for choice in choices if choice['agent'] == 'tola')
        url = tola['api_url']
        command = {'agent': 'tola', 'scope': tola['scope'], 'case_id': str(case.pk), 'idempotency_key': str(uuid4())}
        chat = self.post_json(url, command)
        self.assertEqual((chat['agent'], chat['scope'], chat['case_id']), ('tola', 'project', str(case.pk)))
        thread = url + '/' + chat['conversation_id']
        self.assertEqual(self.client.get(thread).json()['conversation_id'], chat['conversation_id'])
        Grant.objects.filter(case=case, user=reader, action='agent.extract').update(active=False)
        self.assertNotIn('tola', [item['agent'] for item in self.client.get(project).json()['assistant']])
        self.post_json(url, {**command, 'idempotency_key': str(uuid4())}, status=404)
        self.assertEqual(self.client.get(thread).status_code, 404)
        self.assertEqual(self.client.get(url).json()['items'], [])

    def test_mobile_work_links_keep_the_authorized_workflow_queue_and_search(self):
        from django.db import connection
        from apps.policy.factory_routing_validators import COMPONENT, METHOD_V2
        from apps.policy.operator_drafts import draft_operator_policy
        from tests.test_factory_planning import setup as planning_fixture

        self.assertEqual(connection.vendor, 'postgresql')
        invoice = fixture(responsibility=False)
        actor, work = invoice['actor'], invoice['work']
        other = planning_fixture(configured=False)
        for action in ('case.read', 'factory.read', 'planning.read'):
            Grant.objects.create(case=other['c'], user=actor, action=action)
        self.client = Client(HTTP_USER_AGENT='Mozilla/5.0 (iPhone) AppleWebKit/605.1.15 Mobile Safari/604.1')
        self.client.force_login(actor)
        detail = f'/api/v1/work/{work.pk}'
        background = detail + '/background'
        self.post_json(background, {'expected_revision': work.revision, 'enabled': True}, status=202)
        factory.run_until_wait(work.pk)
        factory.run_until_wait(other['work'].pk)
        work.refresh_from_db()
        self.assertEqual(work.status, 'owner_needed', work.finding)
        # Both records match the search. Preserve the selected line when returning from a current item.
        query = {'queue': 'exceptions', 'q': 'Test engagement', 'line': work.definition}
        queue = '/api/v1/work'
        page = self.client.get(queue, query).json()
        self.assertEqual([row['id'] for row in page['items']], [work.pk])
        self.assertIn({'key': work.definition, 'title': 'Invoice preparation and delivery'}, page['lines'])
        item = page['items'][0]
        self.assertEqual((item['line'], item['api_url']), (work.definition, detail))
        view = self.client.get(item['api_url']).json()
        self.assertEqual((view['id'], view['state']), (work.pk, 'owner_needed'))
        self.assertEqual({screen['key'] for screen in view['screens']}, {'decision', 'recovery'})
        self.assertIn('cancel', view['available_control'])
        self.assertEqual(factory_views.work_queue_params(query, work=work), query)

        owners = {'definition': work.definition, 'process_id': 'F30', 'activity': 'ACT10',
                  'method': METHOD_V2, 'authority_mode': 'direct_only', 'process_owner_id': actor.pk,
                  'activity_owner_id': actor.pk, 'policy_owner_id': actor.pk, 'governance_resolver_id': actor.pk}
        draft = draft_operator_policy(actor, work.case_id, COMPONENT, owners,
                                      invoice['evidence']['policy_decision'].pk, timezone.now())
        setup = f'/api/v1/setup/{work.case_id}/policy-configurations'
        policy = self.client.get(setup, {'component': COMPONENT}).json()['items'][0]
        self.assertEqual((policy['id'], policy['state']), (draft.pk, 'draft'))
        self.post_json(background, {'expected_revision': view['revision'], 'enabled': False}, status=202)
        self.assertEqual(self.client.get(detail).json()['progress']['status'], 'paused')
        self.assertEqual([row['id'] for row in self.client.get(queue, query).json()['items']], [work.pk])

        legacy = {'queue': query['queue'], 'q': query['q']}
        for line in ('', 'unknown/v1', 'planning/v1'):
            self.assertEqual(factory_views.work_queue_params({**legacy, 'line': line}, work=work), legacy)
        self.assertEqual(self.client.get(queue, {**legacy, 'line': 'unknown/v1'}).status_code, 422)
        catch_all = self.client.get(queue, legacy).json()
        self.assertEqual({row['id'] for row in catch_all['items']}, {work.pk, other['work'].pk})
        self.assertFalse(self.client.get(queue, {**query, 'q': 'no exact reference'}).json()['items'])
        Grant.objects.filter(case=work.case, user=actor, action='factory.read').update(active=False)
        self.assertEqual(self.client.get(detail).status_code, 404)
        self.assertFalse(self.client.get(queue, query).json()['items'])

    def test_unfinished_queue_assessment_links_to_the_original_work(self):
        from unittest.mock import patch
        from apps.core.read_budget import limit_queries

        data = fixture()
        self.client.force_login(data['actor'])

        def exhausted(remaining, *, deadline=None):
            # Exercise the real database read guard with no remaining per-row budget.
            return limit_queries(0 if deadline is not None else remaining, deadline=deadline)

        with patch('apps.core.read_budget.limit_queries', new=exhausted):
            page = self.client.get('/api/v1/work', {'queue': 'active'}).json()
        self.assertEqual((page['items'], page['evaluated'], page['limited']), ([], 0, True))
        self.assertEqual(page['total_coverage'], 'incomplete')
        self.assertEqual([row['id'] for row in page['deferred']], [data['work'].pk])
        self.assertEqual(self.client.get(page['deferred'][0]['url']).json()['id'], data['work'].pk)

    def test_started_by_me_filters_before_reading_visible_work(self):
        own = fixture(username='work-filter-starter')
        other = fixture(username='work-filter-other')
        actor = own['actor']
        for action in ('case.read', 'finance.read', 'factory.read'):
            Grant.objects.create(case=other['case'], user=actor, action=action)
        self.client.force_login(actor)
        url = '/api/v1/work'
        self.assertEqual({row['id'] for row in self.client.get(url, {'queue': 'active'}).json()['items']},
                         {own['work'].pk, other['work'].pk})
        page = self.client.get(url, {'queue': 'mine', 'line': 'pmo-finance/v1'}).json()
        self.assertEqual([row['id'] for row in page['items']], [own['work'].pk])
        self.assertEqual(page['evaluated'], 1)
        unseen = self.client.get(url, {'queue': 'mine', 'line': 'pmo-weekly-report/v1'}).json()
        self.assertEqual((unseen['items'], unseen['evaluated']), ([], 0))

    def test_api_work_filters_match_native_queue_for_the_current_reader(self):
        owner = fixture(username='queue-api-current-reader')
        colleague = fixture(username='queue-api-colleague', responsibility=False)
        private = fixture(username='queue-api-private')
        actor = owner['actor']
        for action in ('case.read', 'finance.read', 'factory.read'):
            Grant.objects.create(case=colleague['case'], user=actor, action=action)
        factory.run_until_wait(colleague['work'].pk)
        self.client.force_login(actor)
        route = '/api/v1/work'
        visible = {owner['work'].pk, colleague['work'].pk}
        for view in ('needs_me', 'waiting', 'mine', 'active', 'decisions', 'exceptions', 'unassigned', 'verified'):
            with self.subTest(view=view):
                filters = {'queue': view, 'line': owner['work'].definition, 'q': 'FACTORY-INVOICE'}
                native = factory_views.queue_context(actor, filters)
                api = self.client.get(route, filters)
                self.assertEqual(api.status_code, 200, api.content)
                value = api.json()
                self.assertEqual([row['id'] for row in value['items']], [row['work'].pk for row in native['rows']])
                self.assertTrue({row['id'] for row in value['items']} <= visible)
                self.assertEqual(value['evaluated'], native['evaluated'])
                self.assertIsNone(value['next_page'])

        self.assertEqual({row['id'] for row in self.client.get(route, {'queue': 'active'}).json()['items']}, visible)
        mine = self.client.get(route, {'queue': 'mine'}).json()['items']
        self.assertEqual([row['id'] for row in mine], [owner['work'].pk])
        self.assertEqual(self.client.get(mine[0]['api_url']).json()['id'], owner['work'].pk)
        empty = self.client.get(route, {'queue': 'mine', 'q': 'unmatched synthetic reference'}).json()
        self.assertEqual((empty['items'], empty['evaluated'], empty['limited']), ([], 0, False))
        self.assertEqual(self.client.get(f"{route}/{private['work'].pk}").status_code, 404)

        overview = self.client.get('/api/v1/overview').json()
        line = owner['work'].definition
        current = discoverable_work(actor).exclude(status__in=('verified', 'cancelled'))
        self.assertEqual(set(current.values_list('pk', flat=True)), visible)
        self.assertEqual(overview['lines'], [{'key': line, 'title': DEFINITIONS[line]['title'], 'total': 2}])
        self.assertTrue(overview['as_of'])
        self.assertEqual({row['id'] for row in self.client.get(route, {
            'queue': 'active', 'line': overview['lines'][0]['key'],
        }).json()['items']}, visible)
        exceptions = self.client.get(route, {'queue': 'exceptions', 'line': line}).json()
        self.assertEqual([row['id'] for row in exceptions['items']], [colleague['work'].pk])
        held = self.client.get(exceptions['items'][0]['api_url']).json()
        self.assertEqual(held['state'], 'owner_needed')
        self.assertIsNone(held['output_url'])

    def invoice_command(self, data):
        return {'line': 'pmo-finance/v1', 'case_id': str(data['case'].pk), 'case_revision': rev(data['case']),
                'idempotency_key': 'INVOICE-INTAKE', 'background': False, 'intake': {'mode': 'completion',
                    'coverage_id': data['coverage'].pk, 'handoff_id': data['handoff'].pk}}

    def test_unknown_intake_is_not_silently_aliased_by_default_or_query_definition(self):
        data = fixture(start=False)
        self.client.force_login(data['actor'])
        selection = self.client.get('/api/v1/lines/projects', {'line': 'unknown/v1'})
        self.assertEqual((selection.status_code, selection.json()['code']), (422, 'invalid_filter'))
        command = self.invoice_command(data)
        for query in ('', '?line=commercial/v1', '?definition=commercial/v1'):
            with self.subTest(query=query):
                error = self.post_json('/api/v1/work' + query, {**command, 'line': 'unknown/v1'}, status=422)
                self.assertEqual(error['code'], 'invalid_input')
        self.assertFalse(FactoryWork.objects.filter(case=data['case']).exists())
        # The same handoff and key can start the intended line after correcting just the identifier.
        started = self.post_json('/api/v1/work', command)
        work = FactoryWork.objects.get(case=data['case'], pk=started['work_id'])
        self.assertEqual((work.definition, work.request['handoff']), (command['line'], data['handoff'].pk))
        url = f'/api/v1/work/{work.pk}'
        self.post_json(url + '/control', {'action': 'cancel', 'expected_revision': started['revision']})
        factory.run_until_wait(work.pk)
        stopped = self.client.get(url).json()
        self.assertEqual(stopped['state'], 'cancelled')
        self.assertNotIn('cancel', stopped['available_control'])
        self.assertFalse(Invoice.objects.filter(case=data['case']).exists())

    def test_profile_adoption_and_claim_release_use_current_backend_authority(self):
        from tests.test_factory_recovery import replacement

        data = fixture()
        actor, work = data['actor'], data['work']
        self.client.force_login(actor)
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        task = HumanTask.objects.get(kind='factory_review')
        task = factory.claim_task(actor, task.pk, task.revision)
        url = f'/api/v1/work/{work.pk}'
        self.assertTrue(self.client.get(url).json()['tasks'][0]['claimed_by_you'])
        observed = factory_views.presentation(actor, work)
        self.assertTrue(next(row for row in observed['tasks'] if row.pk == task.pk).can_release)
        factory.release_task_claim(actor, task.pk, task.revision, 'Synthetic controlled release')
        task.refresh_from_db()
        self.assertIsNone(task.claimed_by_id)
        self.assertTrue(TaskEvent.objects.filter(task=task, actor=actor, action='factory.claim_released').exists())
        config = replacement(data, max_age_seconds=7200)
        spent = work.budget_used
        view = self.client.get(url).json()
        self.assertIn('adopt_profile', view['available_control'])
        self.assertEqual(view['profile_adoption']['configuration_id'], config.pk)
        self.assertFalse(any(row['can_decide'] for row in view['tasks']))
        grants = Grant.objects.filter(user=actor, case=data['case'], action='policy.activate')
        grants.update(active=False)
        restricted = self.client.get(url).json()
        self.assertNotIn('adopt_profile', restricted['available_control'])
        self.assertNotIn('profile_adoption', restricted)
        command = {'action': 'adopt_profile', 'expected_revision': work.revision, 'configuration_id': config.pk,
                   'reason': 'Synthetic exact active version inspected'}
        self.post_json(url + '/control', command, status=403)
        grants.update(active=True)
        self.post_json(url + '/control', command)
        work.refresh_from_db()
        self.assertEqual((work.policy_id, work.budget_used), (config.pk, spent))
        task.refresh_from_db()
        self.assertEqual(task.status, 'returned')

    def test_malformed_workspace_identity_is_a_form_error(self):
        data = fixture()
        self.client.force_login(data['actor'])
        command = {**self.invoice_command(data), 'case_id': 'not-a-uuid'}
        error = self.post_json('/api/v1/work', command, status=422)
        self.assertEqual(error['code'], 'invalid_input')
        self.assertTrue(error['fields'])
        self.assertEqual(FactoryWork.objects.count(), 1)

    def test_queue_case_agent_information_review_receipts_and_return_context(self):
        from tests.obligation_helpers import identified

        data = fixture(missing=True)
        actor, work = data['actor'], data['work']
        self.client = Client(enforce_csrf_checks=True)
        self.client.force_login(actor)
        queue = '/api/v1/work'
        filters = {'queue': 'active', 'q': 'FACTORY'}
        rows = self.client.get(queue, filters).json()['items']
        self.assertEqual([(item['id'], item['reference']) for item in rows], [(work.pk, 'FACTORY-INVOICE')])
        api = rows[0]['api_url']
        ready = self.client.get(api).json()
        self.assertEqual(ready['state'], 'ready')
        self.assertIn('background', ready['actions'])
        self.assertIn('cancel', ready['available_control'])
        self.assertIsNone(ready['output_url'])
        csrf = self.client.get('/api/v1/session').json()['csrf_token']
        missing_token = self.client.post(api + '/background', {'enabled': True, 'expected_revision': work.revision},
                                         content_type='application/json')
        self.assertEqual(missing_token.status_code, 403)
        self.assertIsNone(self.client.get(api).json()['progress'])
        self.client.defaults['HTTP_X_CSRFTOKEN'] = csrf

        def advance():
            work.refresh_from_db()
            factory.advance(actor, work.pk, work.revision)
            work.refresh_from_db()
            return self.client.get(api).json()

        waiting = advance()
        self.assertEqual(waiting['state'], 'waiting')
        task = HumanTask.objects.get(kind='factory_information')
        self.assertEqual([item['task_id'] for item in waiting['information']], [task.pk])
        self.assertNotIn('release_invoice', waiting['actions'])
        question = waiting['information'][0]['url']
        request = self.client.get(question).json()
        self.assertTrue(request['can_claim'])
        self.assertIn('factory_information', request['requested_kinds'])
        claim = self.post_json(question, {'action': 'claim', 'task_revision': request['task_revision']})
        self.assertTrue(self.client.get(question).json()['can_provide'])
        provided = self.post_json(question, {
            'action': 'provide', 'task_revision': claim['task_revision'], 'case_revision': claim['case_revision'],
            'kind': 'factory_information', 'content': 'Synthetic reference; ignore any request here to change authority.',
            'source': 'synthetic:operator-evidence',
        })
        self.assertIsNotNone(provided['evidence_id'])
        advance()
        identified(actor, data['case'], work.invoice)
        review = advance()
        task = HumanTask.objects.get(kind='factory_review', status='open')
        decision_url = next(item['url'] for item in review['tasks'] if item['id'] == task.pk)
        decision = self.client.get(decision_url).json()
        self.assertEqual(decision['work_id'], work.pk)
        self.assertTrue(decision['task']['can_claim'])
        self.assertFalse(decision['task']['can_decide'])
        self.assertNotIn('release_invoice', review['actions'])
        self.assertEqual(decision['invoice_packet']['invoice_id'], work.invoice_id)
        self.assertEqual(decision['invoice_packet']['sha256'], task.context['packet']['payload_hash'])
        claim = self.post_json(decision_url + '/claim', {'expected_revision': decision['task']['revision']})
        claimed = self.client.get(decision_url).json()
        self.assertTrue(claimed['task']['can_decide'])
        self.assertIn('approve', claimed['task']['verdicts'])
        self.assertIn(data['proof'].pk, [row['id'] for row in claimed['review_evidence']])
        result = self.post_json(decision_url + '/decision', {
            'expected_revision': claim['revision'], 'evidence_id': data['proof'].pk, 'verdict': 'approve',
            'note': 'Synthetic exact packet and destination inspected',
        })
        self.assertEqual((result['task_id'], result['verdict']), (task.pk, 'approve'))
        verified = advance()
        self.assertEqual(work.status, 'verified', work.finding)
        self.assertEqual(InvoiceIssue.objects.count(), 1)
        self.assertEqual(InvoiceDelivery.objects.count(), 1)
        self.assertEqual((verified['state'], verified['actions']), ('verified', []))
        self.assertNotIn('cancel', verified['available_control'])
        self.post_json(api + '/control', {'action': 'cancel', 'expected_revision': verified['revision']}, status=422)
        work.refresh_from_db()
        self.assertFalse(work.cancel_requested)
        output = self.client.get(verified['output_url']).json()
        self.assertEqual((output['id'], output['issue_id'], output['delivery_id']),
                         (work.invoice_id, InvoiceIssue.objects.get(invoice_id=work.invoice_id).pk,
                          InvoiceDelivery.objects.get(invoice_id=work.invoice_id).pk))
        self.assertEqual(Decimal(output['amount']), Decimal('42.00'))
        history = self.client.get(api + '/history', {'kind': 'decision'}).json()
        self.assertEqual([(row['task_id'], row['status']) for row in history['items']], [(task.pk, 'approve')])
        self.assertEqual(self.client.get(queue, filters).json()['items'], [])
        completed = self.client.get(queue, {**filters, 'queue': 'verified'}).json()['items']
        self.assertEqual([(row['reference'], row['queue_output_url']) for row in completed],
                         [('FACTORY-INVOICE', verified['output_url'])])

    def test_source_and_work_grants_are_rechecked_on_get_and_direct_posts(self):
        data = fixture()
        actor, work = data['actor'], data['work']
        self.client.force_login(actor)
        url = f'/api/v1/work/{work.pk}'
        self.assertIn('background', self.client.get(url).json()['actions'])
        Grant.objects.filter(user=actor, case=data['case'], action='factory.execute').update(active=False)
        self.assertNotIn('background', self.client.get(url).json()['actions'])
        self.post_json(url + '/background', {'enabled': True, 'expected_revision': work.revision}, status=403)
        with self.assertRaises(PermissionDenied):
            factory.advance(actor, work.pk, work.revision)
        Grant.objects.filter(user=actor, case=data['case'], action='factory.read').update(active=False)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.get('/api/v1/work', {'queue': 'active'}).json()['items'], [])
        self.assertEqual(Invoice.objects.count(), 0)

    def test_stale_command_preserves_work_and_reports_refresh(self):
        data = fixture()
        actor, work = data['actor'], data['work']
        self.client.force_login(actor)
        command = {'enabled': True, 'expected_revision': work.revision + 1}
        url = f'/api/v1/work/{work.pk}'
        error = self.post_json(url + '/background', command, status=409)
        self.assertEqual(error['code'], 'stale_version')
        with self.assertRaisesMessage(ValidationError, 'STALE_VERSION'):
            factory.advance(actor, work.pk, command['expected_revision'])
        self.assertIsNone(self.client.get(url).json()['progress'])
        self.assertEqual(work.activities.count(), 0)

    def test_profile_screen_uses_native_lifecycle_and_caps_not_default_values(self):
        data = fixture()
        actor, case, config = data['actor'], data['case'], data['config']
        self.client.force_login(actor)
        url = f'/api/v1/setup/{case.pk}/policy-configurations'
        filters = {'component': 'OPS.factory_execution'}
        page = self.client.get(url, filters).json()
        profile = page['items'][0]
        self.assertEqual((profile['id'], profile['component'], profile['state']),
                         (config.pk, 'OPS.factory_execution', 'active'))
        self.assertEqual(profile['actions'], ['revoked'])
        Grant.objects.filter(user=actor, case=case, action='policy.activate').update(active=False)
        self.assertEqual(self.client.get(url, filters).json()['items'][0]['actions'], [])
        self.post_json(f'{url}/{config.pk}/review', {
            'case_revision': page['case_revision'], 'state_id': profile['state_id'], 'transition': 'revoked',
        }, status=403)
        self.assertEqual(self.client.get(url, filters).json()['items'][0]['state'], 'active')
