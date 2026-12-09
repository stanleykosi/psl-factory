"""Request a change (8 Dec 2026): one Start work step records the change and starts its work; the module list follows closure.

Real application services and PostgreSQL; only the outward document delivery is the existing synthetic mock. The whole
line is driven through the API as a person would: start, assess impact, decide, authorise, change notice, execution
evidence, go-live note, close with signatures, verify closure.
"""
import json
from pathlib import Path

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from apps.core.services import add_evidence
from apps.documents.models import PublicationReceipt
from apps.pmo import project_modules
from apps.pmo.commercial_stations import record_scope
from apps.pmo.models import ChangeAuthorization, ChangeRequest, ChangeVersion
from apps.workflows import factory, factory_change as change
from apps.workflows.models import FactoryWork
from tests import test_commercial_changes as native_tests
from tests.change_signature_helpers import declaration_for
from tests.helpers import rev
from tests import test_factory_change as factory_change_tests
from tests.test_commercial_changes import artifact

SCOPE = {'design_deliverables': [{'title': 'Brand guide', 'description': 'Colours, type and logo rules.'}],
         'development_deliverables': [{'title': 'Client portal', 'description': 'Where clients see their projects.'}],
         'modules': [{'title': 'Sign in', 'description': 'Staff and clients sign in.'},
                     {'title': 'Reports', 'description': 'Weekly status reports.'}],
         'out_of_scope': ['Mobile apps'], 'source_ids': []}


class RequestAChangeTests(TestCase):
    assessments = native_tests.ControlledChangeTests.assessments
    ready = native_tests.ChangeExecutionTests.ready
    change_template = native_tests.ChangeExecutionTests.change_template
    setUp = factory_change_tests.FactoryChangeTests.setUp
    advance = factory_change_tests.FactoryChangeTests.advance

    def prepare(self):
        import uuid
        record_scope(self.actor, self.case.pk, SCOPE, uuid.uuid4(), rev(self.case))
        self.client.force_login(self.actor)

    def start_api(self, intake, key='REQ-1'):
        return self.client.post('/api/v1/work', {'line': 'pmo-change/v1', 'case_id': str(self.case.pk), 'case_revision': rev(self.case),
            'idempotency_key': key, 'background': False, 'intake': intake}, content_type='application/json')

    def ask_add(self, **over):
        return {'mode': 'add', 'module_type': 'core', 'name': 'Invoices page', 'description': 'Clients see their invoices.',
                'reason': 'The client asked for it on a call.', 'requested_by': 'Client', **over}

    # The line, station by station, through the API. `outcome` is the Product decider's verdict.
    def run_line(self, work_id, outcome='approve'):
        work = FactoryWork.objects.get(pk=work_id)
        self.work = work
        url = f'/api/v1/work/{work_id}/change'
        trail = []

        def read():
            page = self.client.get(url)
            self.assertEqual(page.status_code, 200, page.content)
            return page.json()

        def send(action, **fields):
            page = read()
            values = {'expected_revision': page['expected_revision'], 'case_revision': page['case_revision'], 'action': action,
                      'change_version_id': page['change_version_id'], **fields}
            response = self.client.post(url, values, content_type='application/json')
            self.assertEqual(response.status_code, 201, response.content)
            return response.json()['record_id']

        self.advance()
        trail.append(('Assess impact', read()['stage']))
        for team in ('Engineering', 'QA', 'Infra', 'Security'):
            send('assess', contributor=team, cost_impact=False, timeline_impact=False, client_facing=False, evidence=self.source.pk,
                 note='Recorded owner impact.', proof_upload=None, effort_person_days=None, **native_tests.impact_fixture(team))
        for role in ('Product', 'Engineering'):
            send('decide', role=role, verdict=outcome if role == 'Product' else 'approve', evidence=self.source.pk, note='Reviewed the exact impact.')
        trail.append(('Decide', [d['status'] for d in read()['decisions']]))
        if outcome != 'approve':
            return trail, None
        auth_id = send('authorize', commercial=None)
        trail.append(('Authorise', auth_id))
        page = read()
        version_id = page['change_version_id']
        template = change.source(FactoryWork.objects.get(pk=work_id), self.actor)[1]['inputs']['template_id']
        fixed = self.client.post(f'/api/v1/work/{work_id}/corrections', {'expected_revision': page['expected_revision'],
            'case_revision': page['case_revision'], 'line': change.DEFINITION, 'reason': 'Select the exact recorded authorization.',
            'source': {'version_id': version_id, 'inputs': {'template_id': template, 'authorization_id': auth_id}}}, content_type='application/json')
        self.assertEqual(fixed.status_code, 200, fixed.content)
        self.advance()
        notice, = read()['documents']
        send('document_review', version_id=notice['id'], verdict='approve', note='Exact notice reviewed.')
        self.advance()
        trail.append(('Change notice', read()['stage']))
        for kind, source_kind in [('plan_updated', 'plan'), ('implemented', 'change_implementation'),
                                  ('testing_validated', 'change_validation'), ('documentation_updated', 'document')]:
            proof = add_evidence(self.actor, self.case.pk, source_kind, 'Proof ' + kind, 'synthetic:request-a-change')
            send('execution', kind=kind, evidence=proof.pk, note='Recorded exact execution proof.',
                 scope_items=['CR-001/item-1'] if kind == 'implemented' else None, dossier_id=None, candidate_id=None)
        self.advance()
        trail.append(('Execution evidence', read()['stage']))
        go_live = next(item for item in read()['documents'] if item['purpose'] == 'go_live')
        send('document_review', version_id=go_live['id'], verdict='approve', note='Exact go-live note reviewed.')
        self.advance()
        trail.append(('Go-live note', read()['stage']))
        pm = add_evidence(self.actor, self.case.pk, 'signature', 'PM signature', 'synthetic:PM')
        client = add_evidence(self.actor, self.case.pk, 'signature', 'Client signature', 'synthetic:client')
        receipt = PublicationReceipt.objects.get(publication__version_id=go_live['id'])
        declaration = declaration_for(self.actor, ChangeAuthorization.objects.get(pk=auth_id), receipt, pm, client)
        signatures = {k: {f: v for f, v in value.items() if f not in ('evidence', 'purpose')} for k, value in declaration['signatures'].items()}
        closure = send('close', receipt_id=receipt.pk, pm_signature_id=pm.pk, client_signature_id=client.pk, pm_signature=signatures['PM'],
                       client_signature=signatures['Client'], mode='signed', operation_key=None, note='Signatures reviewed against their sources.')
        # Until the factory verifies the closure the module list must not move.
        trail.append(('Close with signatures', closure))
        self.before_verified = project_modules.current_modules(self.case)
        self.advance()
        work.refresh_from_db()
        trail.append(('Verify closure', (read()['stage'], work.status)))
        return trail, closure

    def names(self):
        return [(row['name'], row['marker'] if 'marker' in row else project_modules.marker(row)) for row in project_modules.current_modules(self.case)]

    def test_add_a_module_runs_every_station_and_only_then_appends_to_the_module_list(self):
        self.prepare()
        base = self.names()
        self.assertEqual([n for n, _ in base], ['Brand guide', 'Client portal', 'Sign in', 'Reports'])
        before_versions = ChangeVersion.objects.count()
        response = self.start_api(self.ask_add())
        self.assertEqual(response.status_code, 200, response.content)
        work_id = response.json()['work_id']
        # One call recorded the change AND started its work.
        self.assertEqual(ChangeVersion.objects.count(), before_versions + 1)
        version = ChangeVersion.objects.order_by('-pk').first()
        self.assertEqual((version.change.reference, version.change_kind, version.module_type, version.requested_by, version.category),
                         ('CR-002', 'add', 'core', 'Client', 'Normal'))
        self.assertEqual(FactoryWork.objects.get(pk=work_id).request['change'], version.change_id)
        self.assertEqual(self.names(), base)
        trail, closure = self.run_line(work_id)
        self.assertEqual([station for station, _ in trail], ['Assess impact', 'Decide', 'Authorise', 'Change notice', 'Execution evidence',
                                                           'Go-live note', 'Close with signatures', 'Verify closure'])
        self.assertEqual(trail[-1][1], ('complete', 'verified'))
        self.assertEqual([n for n, _ in [(r['name'], 0) for r in self.before_verified]], [n for n, _ in base])
        after = self.names()
        self.assertEqual(after[:-1], base)
        self.assertEqual(after[-1], ('Invoices page', 'Added by CR-002'))
        self.assertEqual(project_modules.current_modules(self.case)[-1]['type'], 'core')
        # The approved scope itself is untouched.
        self.assertEqual([r['name'] for r in project_modules.base_modules(self.case)], [n for n, _ in base])
        api = self.client.get(f'/api/v1/projects/{self.case.pk}/modules').json()
        self.assertEqual(api['modules'][-1]['marker'], 'Added by CR-002')
        tab = self.client.get(f'/api/v1/projects/{self.case.pk}/registers').json()
        changes = next(s for s in tab['sections'] if s['key'] == 'changes')
        row = next(i for i in changes['items'] if i['title'] == 'CR-002')
        self.assertEqual((row['detail'], row['owner'], row['state'], row['work_id']), ('Add a module: Invoices page · asked by Client', 'Logged by '+(self.actor.get_full_name() or self.actor.username)+' · PM', 'Closed and verified', work_id))

    def test_change_a_module_replaces_it_in_place_with_history_and_a_refused_change_leaves_the_list(self):
        self.prepare()
        base = self.names()
        picks = self.client.get(f'/api/v1/projects/{self.case.pk}/intake-sources', {'line': 'pmo-change/v1', 'field': 'module_id'}).json()
        labels = [item['label'] for item in picks['items']]
        self.assertEqual(labels[2], 'Sign in (Core functional module)')
        sign_in = picks['items'][2]['id']
        # Refusing needs PSL's decision action matrix to say who may refuse; the test configures Product as the existing tests do.
        artifact(self.actor, self.case, 'D05.decision_action_matrix', 'schema:psl/decision-actions/v1',
                 {'rules': [{'role': 'Product', 'actions': ['reject']}]}, self.e['policy_decision'])
        # Refused: nothing changes.
        refused = self.start_api({'mode': 'change', 'module_id': sign_in, 'name': 'Single sign-on', 'reason': 'Security asked.',
                                  'requested_by': 'Internal'}, key='REQ-R')
        self.assertEqual(refused.status_code, 200, refused.content)
        trail, closure = self.run_line(refused.json()['work_id'], outcome='reject')
        self.assertIsNone(closure)
        self.assertIn('Rejected', trail[1][1])
        self.assertEqual(self.names(), base)
        # Approved: replaced in place, old words kept in history, description kept when only the name changes.
        ok = self.start_api({'mode': 'change', 'module_id': sign_in, 'name': 'Single sign-on', 'reason': 'Security asked.',
                             'requested_by': 'Internal'}, key='REQ-C')
        self.assertEqual(ok.status_code, 200, ok.content)
        trail, closure = self.run_line(ok.json()['work_id'])
        self.assertEqual(trail[-1][1], ('complete', 'verified'))
        rows = project_modules.current_modules(self.case)
        self.assertEqual([r['name'] for r in rows], ['Brand guide', 'Client portal', 'Single sign-on', 'Reports'])
        self.assertEqual((project_modules.marker(rows[2]), rows[2]['description']), ('Changed by CR-003', 'Staff and clients sign in.'))
        self.assertEqual([h['name'] for h in rows[2]['history']], ['Sign in'])
        # An added module can be changed later; the list keeps counting from its own order.
        later = self.client.get(f'/api/v1/projects/{self.case.pk}/intake-sources', {'line': 'pmo-change/v1', 'field': 'module_id'}).json()
        self.assertIn('Single sign-on (Core functional module) · Changed by CR-003', [i['label'] for i in later['items']])

    def test_start_checks_the_form_and_keeps_the_same_start_idempotent(self):
        self.prepare()
        first = self.start_api(self.ask_add(), key='SAME')
        again = self.start_api(self.ask_add(), key='SAME')
        self.assertEqual((first.status_code, again.status_code), (200, 200))
        self.assertEqual(first.json()['work_id'], again.json()['work_id'])
        self.assertEqual(ChangeRequest.objects.filter(reference__startswith='CR-').count(), 2)
        for bad in (self.ask_add(name=' '), self.ask_add(description='x' * 401), {'mode': 'change', 'module_id': 99, 'name': 'Y', 'reason': 'r', 'requested_by': 'Client'},
                    {'mode': 'change', 'module_id': 1, 'reason': 'r', 'requested_by': 'Client'},
                    {'mode': 'change', 'module_id': 1, 'name': 'Brand guide', 'reason': 'r', 'requested_by': 'Client'}):
            response = self.start_api(bad, key='BAD')
            self.assertIn(response.status_code, (400, 422), response.content)
        self.assertEqual(ChangeRequest.objects.filter(reference__startswith='CR-').count(), 2)
        self.assertEqual(FactoryWork.objects.filter(definition='pmo-change/v1').count(), 1)

    def test_a_member_without_the_role_cannot_request_a_change(self):
        self.prepare()
        outsider = get_user_model().objects.create_user('no-role-member', password='x')
        self.client.force_login(outsider)
        before = (ChangeVersion.objects.count(), FactoryWork.objects.count())
        response = self.start_api(self.ask_add(), key='NOPE')
        self.assertIn(response.status_code, (403, 404), response.content)
        self.assertEqual((ChangeVersion.objects.count(), FactoryWork.objects.count()), before)

    def test_price_or_timeline_impact_is_shown_at_authorise_without_inventing_a_pricing_rule(self):
        self.prepare()
        work_id = self.start_api(self.ask_add()).json()['work_id']
        self.work = FactoryWork.objects.get(pk=work_id)
        self.advance()
        url = f'/api/v1/work/{work_id}/change'
        self.assertIsNone(self.client.get(url).json()['repricing_note'])
        page = self.client.get(url).json()
        for team in ('Engineering', 'QA', 'Infra', 'Security'):
            self.client.post(url, {'expected_revision': self.client.get(url).json()['expected_revision'], 'case_revision': rev(self.case),
                'action': 'assess', 'change_version_id': page['change_version_id'], 'contributor': team, 'cost_impact': team == 'QA',
                'timeline_impact': False, 'client_facing': False, 'evidence': self.source.pk, 'note': 'Impact.', 'proof_upload': None,
                'effort_person_days': None, **native_tests.impact_fixture(team)}, content_type='application/json')
        self.assertIn('PSL to confirm how this is re-priced', self.client.get(url).json()['repricing_note'])

    def test_a_project_without_an_agreed_plan_and_cost_baseline_is_refused_in_plain_words_and_nothing_is_recorded(self):
        # Found on a copy of live data: a project won on the Costing line has no baseline row, so the change could never be assessed.
        from unittest import mock
        self.prepare()
        before = (ChangeRequest.objects.count(), FactoryWork.objects.count())
        with mock.patch('apps.documents.controlled.baseline_manifest', return_value={}):
            response = self.start_api(self.ask_add(), key='NO-BASELINE')
        self.assertEqual(response.status_code, 422, response.content)
        body = response.json()
        self.assertEqual((body['code'], body['message']), ('plan_not_agreed',
                         'This project’s plan isn’t agreed yet. Finish Planning first, then request changes.'))
        self.assertEqual(body['next'], {'action': 'start_line', 'line': 'planning/v1', 'case_id': str(self.case.pk)})
        self.assertEqual((ChangeRequest.objects.count(), FactoryWork.objects.count()), before)

    def test_one_decision_by_the_pm_or_a_pmo_lead_stands_for_every_role_the_change_needs(self):
        # Company-wide rule (9 Dec 2026): where the project names nobody for Product or Engineering, the PM or a PMO Lead decides once.
        from unittest import mock
        from apps.pmo import change_deciders
        from apps.pmo.models import ChangeDecision
        self.prepare()
        work_id = self.start_api(self.ask_add(), key='ONE-DECISION').json()['work_id']
        self.work = FactoryWork.objects.get(pk=work_id)
        self.advance()
        url = f'/api/v1/work/{work_id}/change'
        page = self.client.get(url).json()
        self.assertTrue(page['logged_by'].startswith('Logged by '))
        for team in ('Engineering', 'QA', 'Infra', 'Security'):
            page = self.client.get(url).json()
            self.client.post(url, {'expected_revision': page['expected_revision'], 'case_revision': page['case_revision'], 'action': 'assess',
                'change_version_id': page['change_version_id'], 'contributor': team, 'cost_impact': False, 'timeline_impact': False,
                'client_facing': False, 'evidence': self.source.pk, 'note': 'Impact.', 'proof_upload': None, 'effort_person_days': None,
                **native_tests.impact_fixture(team)}, content_type='application/json')
        page = self.client.get(url).json()
        with mock.patch.object(change_deciders, 'explicit', return_value=False):
            response = self.client.post(url, {'expected_revision': page['expected_revision'], 'case_revision': page['case_revision'],
                'action': 'decide', 'change_version_id': page['change_version_id'], 'role': 'Product', 'verdict': 'approve',
                'evidence': self.source.pk, 'note': 'Reviewed.'}, content_type='application/json')
        self.assertEqual(response.status_code, 201, response.content)
        version = ChangeVersion.objects.order_by('-pk').first()
        rows = ChangeDecision.objects.filter(version=version).order_by('pk')
        self.assertEqual([(d.role, d.verdict) for d in rows], [('Product', 'approve'), ('Engineering', 'approve')])
        self.assertTrue(all(d.actor_id == self.actor.pk for d in rows))
        page = self.client.get(url).json()
        self.assertEqual([d['status'] for d in page['decisions']], ['Approved', 'Approved'])

    def test_a_pmo_lead_who_is_not_the_pm_is_offered_the_decide_buttons_with_few_queries(self):
        # 9 Dec 2026 (PSL): the project's PM or ANY PMO Lead decides. The read lists the verdicts for a PMO Lead who holds no stored grant,
        # and the decider lookups are batched (the page needed 1,321 queries before).
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        from tests.helpers import admit_department
        self.prepare()
        work_id = self.start_api(self.ask_add(), key='PMO-LEAD').json()['work_id']
        self.work = FactoryWork.objects.get(pk=work_id)
        self.advance()
        url = f'/api/v1/work/{work_id}/change'
        for team in ('Engineering', 'QA', 'Infra', 'Security'):
            page = self.client.get(url).json()
            self.client.post(url, {'expected_revision': page['expected_revision'], 'case_revision': page['case_revision'], 'action': 'assess',
                'change_version_id': page['change_version_id'], 'contributor': team, 'cost_impact': False, 'timeline_impact': False,
                'client_facing': False, 'evidence': self.source.pk, 'note': 'Impact.', 'proof_upload': None, 'effort_person_days': None,
                **native_tests.impact_fixture(team)}, content_type='application/json')
        lead, _ = admit_department(self.actor, self.case, 'pmo-lead')
        self.assertFalse(lead.grant_set.exists())
        self.client.force_login(lead)
        with CaptureQueriesContext(connection) as queries:
            page = self.client.get(url)
        self.assertEqual(page.status_code, 200, page.content)
        self.assertTrue(all('approve' in row['verdicts'] for row in page.json()['decisions']), page.json()['decisions'])
        self.assertLess(len(queries), 900)
        self.assertFalse(page.json()['can_authorize'])

    def test_logged_by_shows_the_role_held_on_this_project(self):
        # The project's PM reads "PM" even when she is also a PMO Lead; "PMO Lead" shows only when a PMO Lead who is not the PM logs it.
        from types import SimpleNamespace
        from unittest import mock
        from apps.pmo import change_deciders, change_register
        self.prepare()
        work_id = self.start_api(self.ask_add(), key='LOGGED-BY').json()['work_id']
        version = ChangeVersion.objects.filter(change__case=self.case).order_by('-pk').first()
        name = self.actor.get_full_name() or self.actor.username
        held = mock.MagicMock()
        held.objects.filter.return_value.order_by.return_value.first.return_value = SimpleNamespace(role='pmo-lead')
        with mock.patch('apps.identity.models.StaffMembership', held):
            with mock.patch.object(change_deciders, 'is_project_pm', return_value=True):
                self.assertEqual(change_register.logged_by(version), f'Logged by {name} · PM')
            with mock.patch.object(change_deciders, 'is_project_pm', return_value=False):
                self.assertEqual(change_register.logged_by(version), f'Logged by {name} · PMO Lead')
