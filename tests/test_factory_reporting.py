"""P41 native factory integration; only transport uncertainty is synthetic.

These checks do not establish full-process acceptance or live distribution.
"""
from tests import current_factory_checks as factory_api
import json
from unittest.mock import patch
from datetime import timedelta
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection, DatabaseError, transaction
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from adapters.publications import InternalPublicationAdapter, PublicationTimeoutAfterAccept
from apps.core.models import Evidence
from apps.core.services import add_evidence
from apps.documents.controlled import register_template, publication_requirements
from apps.documents.models import Publication, PublicationJob, PublicationReceipt, ControlledReview
from apps.identity.models import Grant
from apps.pmo.meetings import create_action, change_action, record_meeting
from apps.pmo.models import MinutesReportBinding
from apps.pmo.reporting import client_citation_ids, draft_period_report
from apps.workflows.factory_reporting_views import InputsForm
from apps.policy.operator_drafts import draft_operator_policy
from apps.policy.services import active_component, register_reference, transition
from apps.workflows import factory, factory_reporting as reporting
from apps.workflows.models import FactoryWork, FactoryAttempt, HumanTask
from tests.document_helpers import artifact
from tests.helpers import activate, rev, setup_case
from tests.meeting_helpers import meetings_fixture


class LookupOnlyPublicationAdapter(InternalPublicationAdapter):
    """Recovery must inspect the original receipt, never repeat delivery."""
    def __init__(self):
        self.looked_up = []

    def lookup(self, publication):
        self.looked_up.append(publication.pk)
        return super().lookup(publication)

    def deliver(self, job_id, fence):
        raise AssertionError('Uncertain accepted publication must be looked up first')


class FactoryReportingTests(TestCase):
    def setUp(self):
        (self.actor, self.case, self.owner, self.notes, self.minutes,
         self.old_template, self.meeting, self.recipient) = meetings_fixture()
        fields = ['executive_summary', 'scope', 'status', 'risks', 'timeline', 'dependencies', 'next_steps']
        self.template = register_template(
            self.actor, self.case.pk, 'Client weekly report',
            {'document_type': 'status_report', 'required_fields': fields,
             'audience_fields': {'client': fields}}, self.owner.pk, rev(self.case))
        artifact(self.actor, self.case, 'D11.template_storage_retention_rules',
                 'schema:psl/document-storage/v1',
                 {'template_ids': [self.template.pk, self.old_template.pk],
                  'repository': 'internal-versioned', 'retention_days': 30}, self.owner)
        self.preparer = get_user_model().objects.create_user('weekly-report-preparer')
        for action in ['case.read', 'report.read', 'factory.execute', 'report.draft',
                       'document.draft', 'document.request_review', 'evidence.add',
                       'meeting.read', 'issue.read', 'change.read', 'delivery.read', 'rfp.read']:
            Grant.objects.create(case=self.case, user=self.preparer, action=action)
        for action in ['report.read', 'factory.read', 'factory.execute', 'factory.start',
                       'factory.manage', 'document.publish', 'document.operate', 'meeting.read',
                       'issue.read', 'change.read', 'delivery.read', 'rfp.read']:
            Grant.objects.get_or_create(case=self.case, user=self.actor, action=action)
        self.configure()
        self.item = create_action(
            self.actor, self.case.pk, 'INTERNAL-ACTION-SECRET',
            'PRIVATE DIAGNOSIS: vendor credentials leaked in raw notes',
            self.actor.pk, timezone.now() + timedelta(days=1), self.notes.pk,
            'Internal commitment', rev(self.case), self.meeting.meeting_id)
        self.narrative = {
            'status': 'Integration testing completed for the current release',
            'risks': 'Client acceptance remains pending',
            'timeline': 'The current release milestone remains under review',
            'next_steps': 'Project owner will confirm the outstanding acceptance evidence',
        }
        self.content_body = {
            'protocol': 'pmo-weekly-client-content/v1',
            'sections': {topic: {'text': text, 'evidence_ids': [self.notes.pk]}
                         for topic, text in self.narrative.items()},
        }
        self.content = add_evidence(
            self.actor, self.case.pk, 'agent_private_report_content',
            json.dumps(self.content_body), 'synthetic:human-authored-client-report')
        now = timezone.now()
        self.inputs = {'start_at': (now - timedelta(days=7)).isoformat(),
                       'end_at': now.isoformat(),
                       'template_id': self.template.pk, 'content_id': self.content.pk}

    @patch.dict('os.environ', {'OPENROUTER_MODEL':'test-weekly-model'})
    def test_missing_agreed_plan_blocks_release_of_an_otherwise_drafted_report(self):
        self.check_weekly_report_download(coordinate=False)

    @patch.dict('os.environ', {'OPENROUTER_MODEL':'test-weekly-model', 'PSL_OPENROUTER_COORDINATION':'1'})
    def test_verified_comparison_precedes_lead_approval_and_recipient_download(self):
        self.check_weekly_report_download(coordinate=True)

    @patch.dict('os.environ', {'OPENROUTER_MODEL':'test-weekly-model', 'PSL_OPENROUTER_COORDINATION':'1'})
    def test_incomplete_comparison_cannot_approve_or_send(self):
        self.check_weekly_report_download(coordinate=True, invalid_comparison=True)

    @patch.dict('os.environ', {'OPENROUTER_MODEL':'test-weekly-model', 'PSL_OPENROUTER_COORDINATION':'1'})
    def test_plan_conflict_prevents_approval(self):
        self.check_weekly_report_download(coordinate=True, plan_conflict=True)

    @patch.dict('os.environ', {'OPENROUTER_MODEL':'test-weekly-model', 'PSL_OPENROUTER_COORDINATION':'1'})
    def test_replaced_plan_invalidates_a_completed_six_section_check(self):
        self.check_weekly_report_download(coordinate=True, replace_plan=True)

    def attach_weekly_plan(self, body=b'Agreed scope: pilot only. Dependency: client test data. No production launch.'):
        import hashlib
        from apps.agents.models import CaseUpload
        from apps.pmo import engagement, planning, planning_agreement
        from apps.policy.engagement_validators import ASSIGN
        from tests.helpers import project_evidence
        from tests.test_engagement_intake import activate
        a, c = self.actor, self.case
        e = project_evidence(a, c)
        source = add_evidence(a, c.pk, 'engagement_source', 'Fictional weekly reporting project.', 'synthetic:report')
        engagement.capture(a, c.pk, 'B', source.pk, 'weekly-test', 'weekly-test')
        payload = json.loads(Path('fixtures/planning-packet.json').read_text())['capture']
        payload.update(prd_id=e['requirements'].pk, scope_id=e['plan'].pk,
                       engineering_estimate_id=e['engineering_estimate'].pk, security_estimate_id=e['security_estimate'].pk)
        payload['source_correlations'] = []
        packet = planning.capture(a, c.pk, payload)
        activate(a,c,ASSIGN,{'assignment_roles':['PMO Lead'],'allow_synthetic':True},e['policy_decision'])
        engagement.assign(a,c.pk,a.pk,'PMO Lead',engagement.current_capture(c).evidence_id,'weekly-assignment')
        upload = CaseUpload.objects.create(case=c, actor=a, name='agreed-plan.txt', key='agreed-plan',
                                           size=len(body), sha256=hashlib.sha256(body).hexdigest())
        with patch('adapters.case_uploads.read',return_value=body):
            planning_agreement.attach(a,c,packet.pk,upload.pk)
        return upload, body

    def check_weekly_report_download(self, *, coordinate, invalid_comparison=False, plan_conflict=False, replace_plan=False):
        from io import BytesIO
        from pptx import Presentation
        from apps.pmo.activity_feeds import ProjectActivityFeed, record
        from apps.workflows.factory_progress import set_progress
        from apps.agents import specialist_memory
        if coordinate:
            plan, plan_body = self.attach_weekly_plan()
        self.start_work(inputs=dict(self.inputs, content_id=None))
        Grant.objects.get_or_create(case=self.case, user=self.actor, action='agent.extract')
        set_progress(self.actor, self.work.pk, self.work.revision, True)
        self.work.refresh_from_db()
        feed = ProjectActivityFeed.objects.create(case=self.case, kind='jira', source_key='sample/101')
        Grant.objects.get_or_create(case=self.case,user=self.actor,action='delivery.progress.read')
        observed = timezone.now() - timedelta(minutes=2)
        record(feed.pk, observed, [{'reference':'TEST-9','description':'Private support root cause',
            'status':'Released','category':'done'}])
        self.client.force_login(self.actor)
        path = f'/api/v1/work/{self.work.pk}/weekly-report'
        reply = self.client.post(path+'/prepare', {'expected_revision':self.work.revision, 'case_revision':rev(self.case),
            'template_id':self.template.pk, 'objective':'Pilot only.' if coordinate else '',
            'dependencies':('No dependencies.' if plan_conflict else 'Client test data.') if coordinate else ''},content_type='application/json')
        self.assertEqual(reply.status_code,200,reply.content)
        from apps.agents import weekly_writer
        def write(model, instructions, content, **settings):
            self.assertNotIn('max_tokens', settings)
            self.assertNotIn('Private support root cause', content)
            self.assertTrue(settings['with_receipt'])
            sections = json.loads(content)['project_facts']
            sections['status'] = 'Tola reviewed the recorded progress. ' + sections['status']
            return sections, 'gen-weekly-fixture', model
        with patch('adapters.openrouter.completion', side_effect=write) as model:
            self.assertTrue(weekly_writer.worker_once(self.work.pk))
            model.assert_called_once()
        self.assertEqual(self.work.weekly_writing.get().status, 'ready', self.work.weekly_writing.get().message)
        self.advance()
        version = reporting.document(self.work)
        self.assertIsNotNone(version,self.work.finding)
        self.assertIn('including 1 marked complete',version.fields['status']['text'])
        self.assertNotIn('Private support root cause',str(version.payload))
        url = f'{path}/deck/{version.pk}'
        self.assertNotEqual(self.client.get(url).status_code,200)
        # The independent lead can inspect the copy before the optional model checks finish.
        detail = self.client.get(path).json()
        self.assertIn('approve', detail['review_verdicts'])
        tracking = f'/api/v1/work/{self.work.pk}/tracking'
        before = self.client.get(tracking).json()
        self.assertTrue(before['facts']['drafted'])
        self.assertFalse(before['facts']['approved'])
        self.assertEqual(before['station']['key'], 'decision')
        self.assertIsNone(detail['source_checks']['token'])
        from apps.agents import specialist_coordination
        from contextlib import ExitStack
        external = ExitStack()
        self.addCleanup(external.close)
        objects = {plan.key: plan_body} if coordinate else {}
        external.enter_context(patch('adapters.case_uploads.put', side_effect=objects.__setitem__))
        external.enter_context(patch('adapters.case_uploads.read', side_effect=lambda reading: objects[reading.key]))
        def check_source(model, instructions, payload, **kwargs):
            source = json.loads(payload)
            if 'specialists' in source:
                self.assertTrue(kwargs['with_receipt'])
                self.assertEqual(len(source['specialists']), 3)
                from apps.pmo.weekly_client_sources import TOPICS
                self.assertEqual(set(source['sections']),set(TOPICS))
                self.assertIn('client test data',source['agreed_plan']['1'])
                self.assertIsNone(source['sections']['scope']['project_record'])
                self.assertIsNone(source['sections']['dependencies']['project_record'])
                self.assertIn('including 1 marked complete',source['sections']['status']['project_record'])
                verdicts = ['ok'] * 4 + ['ok:1', 'ok:1']
                if plan_conflict:
                    verdicts[5] = 'conflict:1'
                return {'checks':[['U1'], [], []], 'sections':dict(zip(TOPICS, verdicts[:5] if invalid_comparison else verdicts))}, 'gen-test-final-comparison', model
            if 'roles' in source:
                return {'order': list(source['roles'])}
            if coordinate and 'reports' not in source:
                return {'summary':'The records do not establish project health.', 'quotes':['1'],
                        'gaps':['Overall delivery health is unknown.'], 'assessment':'insufficient', 'facts':[]}
            raise TimeoutError
        with patch.dict('os.environ', {'OPENROUTER_API_KEY':'test-only'}), patch('adapters.openrouter.completion', side_effect=check_source):
            if coordinate:
                self.assertTrue(specialist_coordination.run_once())
            while specialist_memory.run_once():
                pass
            if coordinate:
                self.advance()
                self.assertTrue(specialist_coordination.run_once())
        detail = self.client.get(path).json()
        if coordinate:
            comparison, = detail['final_checks']
            self.assertEqual(comparison['state'], 'failed' if invalid_comparison or plan_conflict else 'complete')
            if not invalid_comparison:
                self.assertEqual(comparison['generation'], 'gen-test-final-comparison')
                self.assertTrue(comparison['checked_at'])
                flags = detail['source_checks']['details']
                flagged = next(item for item in flags if 'does not support this reading' in item)
                self.assertIn('Flagged record · Weekly draft #', flagged)
                self.assertIn('Status (line 1) · Tola reviewed the recorded progress.', flagged)
                self.assertIn('The records do not establish project health.', flagged)
                self.assertIn('Why it matters · The client uses this update to judge how much work is complete.', flagged)
                self.assertTrue(any('Overall delivery health is unknown.' in item for item in flags))
        params = {'expected_revision':detail['expected_revision'], 'case_revision':detail['case_revision'],
                  'kind':'document', 'version_id':version.pk, 'verdict':'approve',
                  'note':'Checked the progress against the project records and approved this version.'}
        review_url = f'/api/v1/work/{self.work.pk}/reviews'
        from apps.documents.controlled import review_version
        with self.assertRaisesMessage(ValidationError, 'six section checks'):
            review_version(self.actor, self.case.pk, version.pk, 'approve', 'Direct document approval attempt.', rev(self.case))
        self.assertGreaterEqual(self.client.post(review_url, dict(params, source_check='0'*64), content_type='application/json').status_code, 400)
        self.assertFalse(version.reviews.filter(verdict='approve').exists())
        token = detail['source_checks']['token']
        if invalid_comparison or plan_conflict or not coordinate:
            self.assertIsNone(token)
            if plan_conflict:
                self.assertTrue(any('Dependencies' in line and 'contradicts' in line for line in detail['source_checks']['details']))
            if not coordinate:
                self.assertIn('agreed plan', ' '.join(detail['source_checks']['details']))
            self.assertGreaterEqual(self.client.post(review_url, params, content_type='application/json').status_code,400)
            self.assertEqual(self.client.get(url).status_code, 404)
            return
        self.assertTrue(token)
        if replace_plan:
            import hashlib
            from apps.agents.models import CaseUpload
            from apps.pmo import planning, planning_agreement
            newer = b'Agreed pilot now needs both client data and security sign-off.'
            replacement = CaseUpload.objects.create(case=self.case, actor=self.actor, name='new-plan.txt',
                key='new-plan', size=len(newer), sha256=hashlib.sha256(newer).hexdigest())
            objects[replacement.key] = newer
            planning_agreement.attach(self.actor,self.case,planning.latest(self.case,'packet').pk,replacement.pk)
            params['case_revision'] = rev(self.case)
            response = self.client.post(review_url, dict(params, source_check=token), content_type='application/json')
            self.assertGreaterEqual(response.status_code, 400)
            self.assertFalse(version.reviews.filter(verdict='approve').exists())
            return
        from tests.native_station_helpers import assert_waiting, start_station, finish_station
        Grant.objects.get_or_create(user=version.created_by, case=self.case, action='document.read')
        self.coordinator_loop = True
        with ExitStack() as contexts, patch.object(self, 'enterContext', contexts.enter_context):
            native = start_station(self, 'P04', MinutesReportBinding.objects.get(version=version))
            assert_waiting(self, native)
            objects.update(self._station_artifacts)
        response = self.client.post(review_url, dict(params, source_check=token), content_type='application/json')
        self.assertEqual(response.status_code, 200, response.content)
        after = self.client.get(tracking).json()['facts']
        self.assertTrue(after['reviewed'] and after['approved'])
        decision = self.client.get(f'/api/v1/work/{self.work.pk}/history?kind=decision').json()['items'][0]
        self.assertEqual(decision['status'], 'approve')
        if coordinate:
            from datetime import datetime
            self.assertLess(datetime.fromisoformat(comparison['checked_at']), datetime.fromisoformat(decision['at']))
        self.assertFalse(after['sent'] or after['receipt'])
        self.advance()
        self.assertEqual(self.work.status,'verified',self.work.finding)
        stations = {station['key']: station['owner'] for station in self.client.get(tracking).json()['stations']}
        self.assertEqual(stations['execution'], 'Tola')
        self.assertTrue(stations['decision'] and stations['delivery'])
        self.client.force_login(self.recipient)
        reply = self.client.get(url)
        self.assertEqual(reply.status_code,200)
        deck = Presentation(BytesIO(reply.content))
        self.assertEqual(len(deck.slides),11)
        text = ' '.join(shape.text for slide in deck.slides for shape in slide.shapes if shape.has_text_frame)
        self.assertIn('marked complete',text)
        self.assertNotIn('TEST-9',text)
        self.assertNotIn('INTERNAL-ACTION-SECRET',text)
        self.assertNotIn('Why it matters ·', text)
        self.assertNotIn('The records do not establish project health.', text)
        finish_station(self, native, PublicationReceipt.objects.get(publication__version=version))

    @patch.dict('os.environ', {'OPENROUTER_MODEL':'test-weekly-model'})
    def test_writer_deduplicates_requests_and_provider_failure_keeps_report_unpublished(self):
        from apps.agents import weekly_writer
        self.start_work(inputs=dict(self.inputs, content_id=None))
        self.client.force_login(self.actor)
        path = f'/api/v1/work/{self.work.pk}/weekly-report/prepare'
        body = {'expected_revision':self.work.revision, 'case_revision':rev(self.case), 'template_id':self.template.pk,
                'objective':'', 'dependencies':''}
        for _ in range(2):
            self.assertEqual(self.client.post(path,body,content_type='application/json').status_code,200)
        self.assertEqual(self.work.weekly_writing.count(),1)
        with patch('adapters.openrouter.completion', side_effect=TimeoutError):
            self.assertTrue(weekly_writer.worker_once(self.work.pk))
        self.assertEqual(self.work.weekly_writing.get().status,'failed')
        self.assertIsNone(reporting.document(self.work))
        self.assertFalse(self.work.weekly_writing.filter(evidence__isnull=False).exists())

    def configure(self, **overrides):
        value = json.loads(Path('fixtures/factory-reporting.json').read_text())
        value.pop('classification')
        value.update(preparer_id=self.preparer.pk, executor_id=self.actor.pk)
        value.update(overrides)
        self.config = draft_operator_policy(
            self.actor, self.case.pk, 'OPS.factory_reporting_execution', value,
            self.owner.pk, timezone.now())
        transition(self.actor, self.config.pk, 'validated')
        transition(self.actor, self.config.pk, 'active')

    def start_work(self, key='WEEKLY-1', inputs=None):
        self.work = reporting.start(self.actor, self.case.pk, key,
                                    inputs or self.inputs, 'Weekly client report', rev(self.case))
        return self.work

    def advance(self):
        factory.run_until_wait(self.work.pk)
        self.work.refresh_from_db()

    def verified_weekly_token(self):
        """Run the real queued checks for the legacy foreground-draft and recovery scenarios."""
        from apps.agents import specialist_memory, specialist_coordination, weekly_draft_checks
        from apps.workflows.factory_progress import set_progress
        if not hasattr(self, 'weekly_test_objects'):
            plan, body = self.attach_weekly_plan(b'Weekly reporting cadence agreed. Deliverables and dependencies are unspecified.')
            self.weekly_test_objects = {plan.key: body}
        def provider(model, instructions, payload, **options):
            data = json.loads(payload)
            if 'roles' in data:
                return {'order':list(data['roles'])}
            if 'specialists' in data:
                return {'checks':[[] for _ in data['specialists']],
                        'sections':{k:('silent' if k in ('scope','dependencies') else 'ok') for k in data['sections']}}, 'gen-six-test', model
            return {'summary':'Checked the provided client wording.', 'quotes':['1'], 'gaps':[], 'assessment':'supported','facts':[]}
        with patch.dict('os.environ', {'OPENROUTER_MODEL':'test-weekly', 'OPENROUTER_API_KEY':'fixture',
                                       'PSL_OPENROUTER_COORDINATION':'1'}), patch('adapters.openrouter.completion',side_effect=provider), \
             patch('adapters.case_uploads.read',side_effect=lambda obj:self.weekly_test_objects[obj.key]), \
             patch('adapters.case_uploads.put',side_effect=self.weekly_test_objects.__setitem__):
            self.work.refresh_from_db()
            set_progress(self.actor, self.work.pk, self.work.revision, True)
            self.advance()
            while specialist_coordination.run_once():
                pass
            while specialist_memory.run_once():
                pass
            self.advance()
            while specialist_coordination.run_once():
                pass
            checks = weekly_draft_checks.for_review(self.work, reporting.document(self.work))
            self.assertTrue(checks['token'], checks['details'])
            return checks['token']

    def review(self, verdict='approve'):
        token = self.verified_weekly_token() if verdict == 'approve' else None
        self.work.refresh_from_db()
        version = reporting.document(self.work)
        self.assertIsNotNone(version, self.work.finding)
        reporting.review(self.actor, self.work.pk, self.work.revision,
                         rev(self.case), version.pk, verdict,
                         'PMO Lead reviewed exact client content and source coverage', source_check=token)
        return version

    def correct(self, inputs=None):
        self.work.refresh_from_db()
        result = reporting.correct(self.actor, self.work.pk, self.work.revision,
                                   rev(self.case), inputs or self.inputs,
                                   'Human requests current source-bound report revision')
        self.work.refresh_from_db()
        return result

    def finish(self):
        self.advance()
        self.review()
        self.advance()
        self.assertEqual(self.work.status, 'verified', self.work.finding)
        proof = reporting.verify(self.work)
        self.assertTrue(proof['verified'])
        self.assertEqual(len(proof['receipt_ids']), 1)
        return proof

    def uncertain_publication(self):
        self.start_work()
        self.advance()
        self.review()
        for _ in range(20):
            factory.run_once(self.work.pk, adapter=PublicationTimeoutAfterAccept())
            self.work.refresh_from_db()
            if PublicationJob.objects.filter(publication__factory_work=self.work, status='unknown').exists():
                break
        job = PublicationJob.objects.get(publication__factory_work=self.work)
        self.assertEqual(job.status, 'unknown', self.work.finding)
        return job, PublicationReceipt.objects.get(publication=job.publication)

    def test_api_weekly_save_start_return_correct_and_confirm_original_receipt(self):
        artifact(self.actor, self.case, 'D05.decision_action_matrix', 'schema:psl/decision-actions/v1',
                 {'rules': [{'role': 'PMO Lead', 'actions': ['return']}]}, self.owner)
        self.client.force_login(self.actor)
        intake = f'/api/v1/projects/{self.case.pk}/weekly-report-intake'
        selection = dict(self.inputs, content_id=None)
        window = {key: selection[key] for key in ('start_at', 'end_at')}
        options = self.client.get(intake, window).json()
        self.assertIn(self.template.pk, [row['id'] for row in options['templates']])
        self.assertIn(self.notes.pk, [row['id'] for row in options['evidence']])

        def post(url, **payload):
            response = self.client.post(url, payload, content_type='application/json')
            self.assertLess(response.status_code, 300, response.content)
            return response.json()

        parts = self.content_body['sections']
        initial = {'case_revision': options['case_revision'], 'draft_id': None, 'selection': selection,
                   'parts': parts, 'key': 'WEEKLY-API', 'reference': 'Weekly API test report', 'background': False}
        reversed_window = {**selection, 'start_at': selection['end_at'], 'end_at': selection['start_at']}
        invalid = self.client.post(intake, {'action': 'start', **initial, 'selection': reversed_window},
                                   content_type='application/json')
        self.assertEqual(invalid.status_code, 422, invalid.content)
        self.assertFalse(FactoryWork.objects.filter(case=self.case, key='WEEKLY-API').exists())
        draft = post(intake, action='save_draft', **initial)['draft_id']
        self.assertEqual(self.client.get(intake).json()['draft']['id'], draft)
        started = post(intake, action='start', **dict(initial, draft_id=draft))
        self.work = FactoryWork.objects.get(pk=started['work_id'])
        detail = f'/api/v1/work/{self.work.pk}/weekly-report'
        self.advance()
        old_version = reporting.document(self.work)
        reviews = f'/api/v1/work/{self.work.pk}/reviews'
        returned = post(reviews, kind='document', version_id=old_version.pk, verdict='return',
                        note='Return exact report for a clearer risk statement',
                        expected_revision=self.work.revision, case_revision=rev(self.case))
        self.assertIsNotNone(returned['review_id'])
        self.work.refresh_from_db()
        packet = self.client.get(detail).json()
        self.assertEqual(packet['document_version_id'], old_version.pk)
        self.assertEqual(packet['editable_parts'], parts)
        corrected_parts = {**parts, 'risks': {**parts['risks'], 'text': 'The client will review acceptance evidence separately'}}
        fields = {'expected_revision': self.work.revision, 'case_revision': rev(self.case), 'draft_id': None,
                  'selection': selection, 'parts': corrected_parts, 'reason': 'Review requested a clearer risk statement'}
        replacement = post(detail, action='save_draft', **fields)['draft_id']
        self.assertEqual(self.client.get(detail).json()['draft']['id'], replacement)
        post(detail, action='correct', **dict(fields, draft_id=replacement))
        self.advance()
        reviewed = reporting.document(self.work)
        token = self.verified_weekly_token()
        approved = post(reviews, kind='document', version_id=reviewed.pk, verdict='approve', source_check=token,
                        note='Independent review of the corrected exact report',
                        expected_revision=self.work.revision, case_revision=rev(self.case))
        self.assertIsNotNone(approved['review_id'])
        self.advance()
        proof = reporting.verify(self.work)
        delivered = self.client.get(detail).json()
        self.assertNotEqual(delivered['document_version_id'], old_version.pk)
        self.assertEqual([row['receipt_id'] for row in delivered['recipients']], proof['receipt_ids'])

    def test_live_weekly_assembly_shows_only_the_current_claim_before_review(self):
        from apps.agents.factory_catalogue import SyntheticFactoryCoordinator

        self.assertEqual(connection.vendor, 'postgresql')
        self.start_work()
        self.assertTrue(factory.run_once(self.work.pk))
        self.client.force_login(self.actor)
        detail = f'work/{self.work.pk}'
        label = 'Assembling the weekly report'
        test = self

        class ObserveAssembly(SyntheticFactoryCoordinator):
            def choose(self, context):
                test.assertEqual(context['eligible'], ['ACT09'])
                activity = factory_api.read(test, detail)['current_activity']
                test.assertEqual(activity['label'], label)
                test.assertTrue(activity['watching'])
                test.assertIsNone(reporting.document(test.work))
                api = test.client.get(f'/api/v1/work/{test.work.pk}')
                test.assertEqual(api.json()['state'], 'processing')
                test.assertIsNone(api.json()['output_url'])
                return super().choose(context)

        self.assertNotIn('current_activity', factory_api.read(self, detail))
        self.assertTrue(factory.run_once(self.work.pk, provider=ObserveAssembly()))
        self.assertNotIn('current_activity', factory_api.read(self, detail))
        version = reporting.document(self.work)
        self.assertIsNotNone(version)
        self.assertTrue(HumanTask.objects.filter(version=version, status='open').exists())
        self.assertFalse(Publication.objects.filter(factory_work=self.work).exists())
        review = self.client.get(f'/api/v1/work/{self.work.pk}/weekly-report').json()
        self.assertEqual(review['document_version_id'], version.pk)

    def test_full_chain_has_useful_investigation_exact_human_review_and_receipt(self):
        self.start_work()
        self.advance()
        version = reporting.document(self.work)
        self.assertIsNotNone(version, self.work.finding)
        self.assertEqual(version.audience, 'client')
        self.assertFalse(Publication.objects.filter(factory_work=self.work).exists())
        self.assertTrue(HumanTask.objects.filter(version=version, status='open').exists())
        investigation = self.work.activities.filter(kind='ACT04', status='succeeded')
        self.assertTrue(investigation.exists())
        observed = FactoryAttempt.objects.filter(
            activity__in=investigation, phase='observed').order_by('-pk').first()
        self.assertIsNotNone(observed)
        self.assertTrue(observed.result['investigation'])
        binding = MinutesReportBinding.objects.get(version=version)
        self.assertTrue(binding.manifest)
        self.assertEqual(binding.manifest['source_mode'], 'weekly_client_facts/v1')
        self.assertEqual(set(binding.manifest), {'source_mode', 'meetings', 'actions', 'milestones', 'issues', 'changes', 'client_content'})
        self.assertEqual(binding.report.kind, 'weekly_client')
        self.assertEqual(binding.report.start_at.isoformat(), self.inputs['start_at'])
        self.client.force_login(self.actor)
        detail = f'work/{self.work.pk}/weekly-report'
        self.assertIn('approve', factory_api.read(self, detail)['review_verdicts'])
        factory_api.review(self, self.work, 'document', version_id=version.pk, verdict='approve',
                           note='Exact synthetic weekly report verified', status=422)
        self.assertFalse(version.reviews.filter(verdict='approve').exists())
        self.review()
        self.advance()
        self.assertEqual(self.work.status, 'verified', self.work.finding)
        proof = reporting.verify(self.work)
        receipt = PublicationReceipt.objects.get(publication__factory_work=self.work)
        self.assertEqual(proof['receipt_ids'], [receipt.pk])
        self.assertEqual(receipt.payload, version.payload)
        self.assertEqual(receipt.payload_sha256, version.payload_sha256)
        self.assertEqual(receipt.publication.factory_source_id, self.work.source_head_id)
        delivered = factory_api.read(self, detail)['recipients']
        self.assertEqual([item['receipt_id'] for item in delivered], [receipt.pk])
        self.assertEqual(connection.vendor, 'postgresql')

    def test_client_payload_is_four_topic_aggregate_without_internal_source_text(self):
        self.start_work()
        self.finish()
        version = reporting.document(self.work)
        body = json.dumps(version.payload)
        receipt = PublicationReceipt.objects.get(publication__factory_work=self.work)
        for text in self.narrative.values():
            self.assertIn(text, body)
            self.assertIn(text, json.dumps(receipt.payload))
        for key in ['executive_summary', 'scope', 'status', 'risks', 'timeline', 'dependencies', 'next_steps']:
            self.assertIn(key, body)
        for private in ['PRIVATE DIAGNOSIS', 'INTERNAL-ACTION-SECRET',
                        'Confirm the current delivery plan.', 'Investigate the dependency',
                        'Owner reference #', 'fix evidence #', 'root cause #']:
            self.assertNotIn(private, body)
        self.assertIn('coverage', body.lower())
        self.assertTrue(any(word in body.lower() for word in ['partial', 'not complete', 'not a complete']))
        self.assertTrue(MinutesReportBinding.objects.get(version=version).manifest)

    def test_missing_template_holds_drafting_but_preserves_investigation_and_intake(self):
        self.start_work(inputs=dict(self.inputs, template_id=None))
        self.advance()
        self.assertIsNone(reporting.document(self.work))
        self.assertEqual((self.work.status, self.work.finding), ('waiting', reporting.TEMPLATE_REQUIRED))
        self.assertTrue(self.work.activities.filter(kind='ACT04', status='succeeded').exists())
        self.assertFalse(self.work.activities.filter(kind='ACT09').exists())
        self.assertFalse(self.work.activities.filter(kind='ACT03', attempts__phase='failed').exists())
        self.assertFalse(HumanTask.objects.exists())
        self.assertFalse(Publication.objects.exists())

        self.client.force_login(self.actor)
        detail = f'work/{self.work.pk}/weekly-report'
        held = factory_api.read(self, detail)
        row = factory_api.row(self.actor, self.work)
        self.assertEqual(row['state'], 'Report template needed')
        self.assertEqual(row['reporting']['template_required'], reporting.TEMPLATE_REQUIRED)
        self.assertTrue(held['can_correct'])
        self.assertFalse(held['review_verdicts'])
        self.assertFalse(row['can_advance'])
        self.assertTrue(row['correction_required'])
        self.assertTrue(row['needs_me'])
        self.assertIn(self.work.pk, [item['id'] for item in factory_api.queue(self, 'exceptions')])

        limited = Grant.objects.filter(case=self.case, user=self.actor, action='factory.manage')
        limited.update(active=False)
        read_only = factory_api.read(self, detail)
        row = factory_api.row(self.actor, self.work)
        self.assertEqual(row['reporting']['template_required'], reporting.TEMPLATE_REQUIRED)
        self.assertFalse(read_only['can_correct'])
        self.assertFalse(row['needs_me'])
        limited.update(active=True)

        original = self.work.source_head_id
        spent = self.work.budget_used
        factory_api.send(self, detail, {
            **factory_api.versions(self.work), 'action': 'correct', 'draft_id': None, 'selection': self.inputs,
            'parts': {key: {'text': '', 'evidence_ids': []} for key in self.narrative},
            'reason': 'Select the existing controlled template for this report.',
        }, status=201)
        self.work.refresh_from_db()
        self.assertNotEqual(self.work.source_head_id, original)
        self.assertEqual(self.work.budget_used, spent)
        self.assertFalse(factory_api.row(self.actor, self.work)['reporting']['template_required'])
        self.finish()

    def test_missing_preparer_holds_only_dependent_action(self):
        self.configure(preparer_id=None)
        self.start_work()
        self.advance()
        self.assertIsNone(reporting.document(self.work))
        self.assertTrue(self.work.activities.filter(kind='ACT04', status='succeeded').exists())
        self.assertFalse(Publication.objects.exists())
        spent = self.work.budget_used
        self.configure()
        factory.adopt_profile(self.actor, self.work.pk, self.work.revision,
                              self.config.pk, 'Human adopts configured report preparer')
        self.work.refresh_from_db()
        self.assertEqual(self.work.budget_used, spent)
        self.finish()

    def test_incomplete_legacy_template_cannot_be_used_for_new_factory_client_path(self):
        with self.assertRaises(ValidationError):
            self.start_work(inputs=dict(self.inputs, template_id=self.old_template.pk))
        self.assertFalse(FactoryWork.objects.filter(definition=reporting.DEFINITION).exists())
        self.assertFalse(Publication.objects.exists())

    def test_missing_client_content_is_investigated_but_cannot_be_drafted(self):
        self.start_work(inputs=dict(self.inputs, content_id=None))
        self.advance()
        self.assertTrue(self.work.activities.filter(kind='ACT04', status='succeeded').exists())
        self.assertIsNone(reporting.document(self.work))
        self.assertFalse(Publication.objects.exists())
        self.correct()
        self.finish()

    def test_missing_topic_is_rejected_or_held_without_drafting(self):
        del self.content_body['sections']['risks']
        invalid = add_evidence(self.actor, self.case.pk, 'agent_private_report_content',
                               json.dumps(self.content_body), 'synthetic:missing-risk-topic')
        try:
            self.start_work(inputs=dict(self.inputs, content_id=invalid.pk))
        except ValidationError:
            self.assertFalse(FactoryWork.objects.filter(definition=reporting.DEFINITION).exists())
        else:
            self.advance()
            self.assertIsNone(reporting.document(self.work))
        self.assertFalse(Publication.objects.exists())

    def test_blank_topic_is_rejected_or_held_without_drafting(self):
        self.content_body['sections']['timeline']['text'] = '   '
        invalid = add_evidence(self.actor, self.case.pk, 'agent_private_report_content',
                               json.dumps(self.content_body), 'synthetic:blank-timeline')
        try:
            self.start_work(inputs=dict(self.inputs, content_id=invalid.pk))
        except ValidationError:
            self.assertFalse(FactoryWork.objects.filter(definition=reporting.DEFINITION).exists())
        else:
            self.advance()
            self.assertIsNone(reporting.document(self.work))
        self.assertFalse(Publication.objects.exists())

    def test_uncited_topic_is_rejected_or_held_without_drafting(self):
        self.content_body['sections']['status']['evidence_ids'] = []
        invalid = add_evidence(self.actor, self.case.pk, 'agent_private_report_content',
                               json.dumps(self.content_body), 'synthetic:uncited-progress')
        try:
            self.start_work(inputs=dict(self.inputs, content_id=invalid.pk))
        except ValidationError:
            self.assertFalse(FactoryWork.objects.filter(definition=reporting.DEFINITION).exists())
        else:
            self.advance()
            self.assertIsNone(reporting.document(self.work))
        self.assertFalse(Publication.objects.exists())

    def test_foreign_citation_is_rejected_or_held_without_drafting(self):
        actor, case = setup_case(username='foreign-report-owner')
        foreign = add_evidence(actor, case.pk, 'meeting_notes',
                               'Other project evidence', 'synthetic:foreign-project')
        self.content_body['sections']['next_steps']['evidence_ids'] = [foreign.pk]
        invalid = add_evidence(self.actor, self.case.pk, 'agent_private_report_content',
                               json.dumps(self.content_body), 'synthetic:foreign-citation')
        try:
            self.start_work(inputs=dict(self.inputs, content_id=invalid.pk))
        except ValidationError:
            self.assertFalse(FactoryWork.objects.filter(definition=reporting.DEFINITION).exists())
        else:
            self.advance()
            self.assertIsNone(reporting.document(self.work))
        self.assertFalse(Publication.objects.exists())

    def test_returned_report_requires_explicit_rework_and_new_exact_version_review(self):
        artifact(self.actor, self.case, 'D05.decision_action_matrix',
                 'schema:psl/decision-actions/v1',
                 {'rules': [{'role': 'PMO Lead', 'actions': ['return']}]}, self.owner)
        self.start_work()
        self.advance()
        old = self.review('return')
        self.advance()
        self.assertFalse(Publication.objects.exists())
        self.client.force_login(self.actor)
        returned = factory_api.read(self, f'work/{self.work.pk}/weekly-report')
        self.assertIsNotNone(returned['return_review_id'])
        self.assertEqual(returned['document_version_id'], old.pk)
        self.assertTrue(returned['editable_parts']['status']['text'])
        self.assertEqual(returned['editable_parts']['status']['evidence_ids'], [self.notes.pk])
        spent = self.work.budget_used
        self.correct()
        self.assertEqual(self.work.budget_used, spent)
        self.advance()
        new = reporting.document(self.work)
        self.assertNotEqual(new.pk, old.pk)
        with self.assertRaises(ValidationError):
            reporting.review(self.actor, self.work.pk, self.work.revision,
                             rev(self.case), old.pk, 'approve', 'Stale outward report')
        self.review()
        self.advance()
        self.assertEqual(self.work.status, 'verified', self.work.finding)

    def test_changed_native_action_requires_source_rework_without_resetting_allowance(self):
        self.start_work()
        self.advance()
        old = self.review()
        change_action(self.actor, self.case.pk, self.item.pk, 'complete', self.notes.pk,
                      'Actual evidence-backed completion', rev(self.case), 1)
        self.advance()
        self.assertFalse(PublicationReceipt.objects.exists())
        spent = self.work.budget_used
        self.correct()
        self.assertEqual(self.work.budget_used, spent)
        self.finish()
        self.assertNotEqual(reporting.document(self.work).pk, old.pk)

    def change_meeting_in_the_week(self):
        """A new version of a meeting held in the report's week (the meetings and milestones in the week are the report's sources)."""
        record_meeting(self.actor, self.case.pk, 'STATUS-001', 'status', self.meeting.occurred_at, 'Review delivery and actions',
                       'Delivery progress was corrected after the report was drafted.', [self.actor.pk],
                       [{'text': 'Confirm the current delivery plan.', 'evidence_id': self.notes.pk}], self.notes.pk, rev(self.case),
                       meeting_id=self.meeting.meeting_id)

    def test_changed_sources_are_flagged_and_reviewed_with_the_existing_correction(self):
        """L10 stations (10 Dec 2026): the read says the sources changed, and the existing correction write, with the words unchanged, takes the new snapshot."""
        self.start_work()
        self.advance()
        self.client.force_login(self.actor)
        detail = f'/api/v1/work/{self.work.pk}/weekly-report'
        before = self.client.get(detail).json()
        self.assertFalse(before['sources_changed'])
        self.assertEqual(set(before['week']), {'meetings', 'actions', 'milestones', 'issues', 'changes'})
        self.assertTrue(before['collected_at'])
        self.change_meeting_in_the_week()
        stuck = self.client.get(detail).json()
        self.assertTrue(stuck['sources_changed'])
        self.assertIsNotNone(stuck['editable_parts'])
        fields = {'action': 'correct', 'expected_revision': stuck['expected_revision'], 'case_revision': stuck['case_revision'],
                  'draft_id': None, 'selection': dict(stuck['selection'], content_id=None), 'parts': stuck['editable_parts'],
                  'reason': 'Reviewed the sources that changed'}
        response = self.client.post(detail, fields, content_type='application/json')
        self.assertLess(response.status_code, 300, response.content)
        self.assertFalse(self.client.get(detail).json()['sources_changed'])

    def test_later_project_activity_does_not_block_the_lead_review_but_a_changed_source_does(self):
        """Finding 50 (11 Dec 2026): the review gate uses the same week rule as the report page."""
        from apps.documents.controlled import current_version
        self.start_work()
        self.advance()
        version = reporting.document(self.work)
        create_action(self.actor, self.case.pk, 'LATER-ACTION', 'Raised after the report was drafted',
                      self.actor.pk, timezone.now() + timedelta(days=3), self.notes.pk,
                      'Later commitment', rev(self.case), self.meeting.meeting_id)
        self.assertEqual(current_version(self.case, version.pk).pk, version.pk)
        self.assertTrue(reporting.projection(self.actor, self.work)['lead_turn'])
        self.review()
        self.advance()
        self.assertEqual(self.work.status, 'verified', self.work.finding)

    def test_a_source_changed_inside_the_week_still_blocks_the_lead_review(self):
        from apps.documents.controlled import current_version
        self.start_work()
        self.advance()
        version = reporting.document(self.work)
        self.change_meeting_in_the_week()
        with self.assertRaises(ValidationError):
            current_version(self.case, version.pk)
        self.assertFalse(reporting.projection(self.actor, self.work)['lead_turn'])

    def test_a_correction_to_what_tola_wrote_is_listed_for_the_reviewer(self):
        from apps.core.services import event
        from apps.core.factory_api.weekly_reports import changes_from_tola
        self.start_work()

        def head(text):
            content = add_evidence(self.actor, self.case.pk, 'agent_private_report_content',
                                   json.dumps({'sections': {'status': text, 'risks': 'Same', 'timeline': 'Same', 'next_steps': 'Same'}}), 'synthetic:test')
            return add_evidence(self.actor, self.case.pk, 'agent_private_report_content', json.dumps({'inputs': {'content_id': content.pk}}), 'synthetic:test')
        self.assertIsNone(changes_from_tola(self.work))
        event(self.actor, self.case, 'factory.reporting_corrected', work=self.work.pk, previous=None, current=head('Tola wrote this').pk, reason=reporting.TOLA_PREPARED)
        self.assertIsNone(changes_from_tola(self.work))
        event(self.actor, self.case, 'factory.reporting_corrected', work=self.work.pk, previous=None, current=head('The PM wrote this').pk, reason='Client is late')
        changes = changes_from_tola(self.work)
        self.assertEqual(changes['reason'], 'Client is late')
        self.assertEqual(changes['items'], [{'section': 'status', 'was': 'Tola wrote this', 'now': 'The PM wrote this'}])

    def test_current_preparer_grant_is_required_after_draft(self):
        self.start_work()
        self.advance()
        self.review()
        Grant.objects.filter(case=self.case, user=self.preparer, action='report.draft').update(active=False)
        self.advance()
        self.assertFalse(PublicationReceipt.objects.exists())
        self.assertNotEqual(self.work.status, 'verified')

    def test_changed_recipients_invalidate_prior_verification_without_fabricated_receipt(self):
        self.start_work()
        self.finish()
        current = active_component('D11.recipient_grant_refs', self.case)
        recipient = get_user_model().objects.create_user('additional-weekly-recipient')
        Grant.objects.create(case=self.case, user=recipient, action='document.receive:client')
        ref = register_reference(self.actor, self.case.pk, 'weekly:new-recipient',
                                 'schema:psl/document-recipient/v1',
                                 {'audience': 'client', 'user_id': recipient.pk}, self.owner.pk)
        activate(self.actor, self.case, 'D11.recipient_grant_refs',
                 current.envelope['value'] + [ref.ref], self.owner)
        with self.assertRaises(ValidationError):
            reporting.verify(self.work)
        self.assertEqual(PublicationReceipt.objects.count(), 1)

    def test_duplicate_and_stale_intake_do_not_replace_source_or_reset_work(self):
        self.start_work()
        head = self.work.source_head_id
        again = reporting.start(self.actor, self.case.pk, 'WEEKLY-1', self.inputs,
                                'Weekly client report', rev(self.case))
        self.assertEqual(again.pk, self.work.pk)
        self.assertEqual(FactoryWork.objects.filter(definition=reporting.DEFINITION).count(), 1)
        with self.assertRaises(ValidationError):
            reporting.start(self.actor, self.case.pk, 'WEEKLY-1',
                            dict(self.inputs, end_at=(timezone.now()+timedelta(days=1)).isoformat()),
                            'Changed period', rev(self.case))
        with self.assertRaises(ValidationError):
            reporting.correct(self.actor, self.work.pk, self.work.revision + 1,
                              rev(self.case), self.inputs, 'Stale screen')
        self.work.refresh_from_db()
        self.assertEqual(self.work.source_head_id, head)
        self.assertEqual(Evidence.objects.filter(case=self.case, kind=reporting.KIND).count(), 1)

    def test_naive_and_nonpositive_reporting_windows_are_rejected(self):
        for inputs in [dict(self.inputs, start_at='2026-10-01T09:00:00'),
                       dict(self.inputs, end_at=self.inputs['start_at'])]:
            with self.subTest(inputs=inputs), self.assertRaises(ValidationError):
                self.start_work(inputs=inputs)
        self.assertFalse(FactoryWork.objects.filter(definition=reporting.DEFINITION).exists())

    def test_revoked_source_reader_cannot_read_private_intake(self):
        self.start_work()
        Grant.objects.filter(case=self.case, user=self.actor, action='report.read').update(active=False)
        with self.assertRaises(PermissionDenied):
            reporting.source(self.work)

    def test_unrelated_work_receipt_cannot_satisfy_verification(self):
        self.start_work()
        self.finish()
        first = self.work
        next_inputs = dict(self.inputs,
                           start_at=(timezone.now()-timedelta(days=14)).isoformat(),
                           end_at=(timezone.now()-timedelta(days=7)).isoformat())
        self.start_work(key='WEEKLY-2', inputs=next_inputs)
        self.advance()
        self.review()
        with self.assertRaises(ValidationError):
            reporting.verify(self.work)
        first_job = PublicationJob.objects.get(publication__factory_work=first)
        with self.assertRaises(ValidationError):
            reporting.operate(self.actor, self.work.pk, self.work.revision,
                              rev(self.case), first_job.pk, 'retry', 'Wrong work delivery')
        self.assertEqual(PublicationReceipt.objects.count(), 1)

    def test_uncertain_accepted_effect_is_lookup_first_after_publisher_permission_withdrawal(self):
        job, receipt = self.uncertain_publication()
        Grant.objects.filter(case=self.case, user=self.actor, action='document.publish').update(active=False)
        adapter = LookupOnlyPublicationAdapter()
        spent = self.work.budget_used
        reporting.reconcile(self.actor, self.work.pk, self.work.revision, adapter=adapter)
        self.work.refresh_from_db()
        job.refresh_from_db()
        self.assertEqual(job.status, 'confirmed')
        self.assertEqual(adapter.looked_up, [job.publication_id])
        self.assertEqual(self.work.budget_used, spent)
        self.assertEqual(PublicationReceipt.objects.get(publication=job.publication).pk, receipt.pk)
        self.assertEqual(Publication.objects.filter(factory_work=self.work).count(), 1)
        with self.assertRaises((PermissionDenied, ValidationError)):
            reporting.verify(self.work)

    def test_reconciliation_cannot_treat_a_competing_publication_lease_as_ready(self):
        from apps.documents.delivery import claim_publication
        job, _ = self.uncertain_publication()
        original = (self.work.status, self.work.revision)
        self.assertIsNotNone(claim_publication(job_id=job.pk))
        with self.assertRaisesMessage(ValidationError, 'CONFLICT'):
            factory.finish_reconciliation(self.actor, self.work, job)
        self.work.refresh_from_db()
        self.assertEqual((self.work.status, self.work.revision), original)

    def test_cancelled_uncertain_work_reconciles_original_receipt_and_cannot_restart(self):
        job, receipt = self.uncertain_publication()
        with self.assertRaises(ValidationError):
            self.correct()
        reporting.cancel(self.actor, self.work.pk, self.work.revision)
        self.work.refresh_from_db()
        spent = self.work.budget_used
        reporting.reconcile(self.actor, self.work.pk, self.work.revision,
                            adapter=LookupOnlyPublicationAdapter())
        self.work.refresh_from_db()
        self.assertEqual(self.work.status, 'followup_needed')
        self.assertEqual(self.work.budget_used, spent)
        self.assertEqual(PublicationReceipt.objects.get(publication=job.publication).pk, receipt.pk)
        with self.assertRaises(ValidationError):
            reporting.restart(self.actor, self.work.pk, self.work.revision,
                              rev(self.case), 'Cannot undo already delivered client report')

    def test_restart_stopped_preparation_retains_history_and_spent_allowance(self):
        self.start_work()
        self.advance()
        old_head = self.work.source_head_id
        old_activities = list(self.work.activities.values_list('pk', flat=True))
        reporting.cancel(self.actor, self.work.pk, self.work.revision)
        self.work.refresh_from_db()
        self.assertEqual(self.work.status, 'cancelled')
        spent = self.work.budget_used
        reporting.restart(self.actor, self.work.pk, self.work.revision,
                          rev(self.case), 'Fresh human instruction to prepare current weekly report')
        self.work.refresh_from_db()
        self.assertEqual(self.work.budget_used, spent)
        self.assertNotEqual(self.work.source_head_id, old_head)
        self.assertTrue(set(old_activities).issubset(set(self.work.activities.values_list('pk', flat=True))))
        self.assertFalse(self.work.cancel_requested)
        self.finish()


    def test_historical_source_and_ui_deny_withdrawn_native_read_permission(self):
        self.start_work()
        self.advance()
        Grant.objects.filter(case=self.case, user=self.actor, action='meeting.read').update(active=False)
        with self.assertRaises(PermissionDenied):
            reporting.source(self.work, self.actor, current=False)
        with self.assertRaises(PermissionDenied):
            reporting.projection(self.actor, self.work)
        self.client.force_login(self.actor)
        response = self.client.get(f'/api/v1/work/{self.work.pk}/weekly-report')
        self.assertIn(response.status_code, (403, 404))
        self.assertNotIn('Selected private source inventory', str(response.json()))
        self.assertNotIn(self.narrative['status'], str(response.json()))

    def test_citation_choices_exclude_ungranted_native_sources(self):
        form = InputsForm(self.case, actor=self.actor)
        self.assertIn(self.notes.pk, form.fields['status_citations'].queryset.values_list('pk', flat=True))
        Grant.objects.filter(case=self.case, user=self.actor, action='meeting.read').update(active=False)
        form = InputsForm(self.case, actor=self.actor)
        self.assertNotIn(self.notes.pk, form.fields['risks_citations'].queryset.values_list('pk', flat=True))
        self.assertNotIn(self.owner.pk, form.fields['next_steps_citations'].queryset.values_list('pk', flat=True))

    def test_weekly_intake_checks_each_theme_and_preserves_its_exact_private_citations(self):
        def support(reference, days_ago):
            proof = add_evidence(self.actor, self.case.pk, 'meeting_notes',
                                 'Synthetic report support ' + reference, 'synthetic:' + reference)
            record_meeting(self.actor, self.case.pk, reference, 'status',
                           timezone.now() - timedelta(days=days_ago), 'Review sample delivery',
                           'Recorded sample milestone evidence', [], [], proof.pk, rev(self.case))
            return proof.pk

        recent = support('CURRENT-WEEK', 2)
        old = support('EARLIER-WEEK', 9)
        snapshot = reporting.inventory(self.actor, self.case, self.inputs)
        with self.assertNumQueries(1):
            self.assertEqual(client_citation_ids(self.case, snapshot), {self.notes.pk, recent})
        self.client.force_login(self.actor)
        url = f'projects/{self.case.pk}/weekly-report-intake'
        options = factory_api.read(self, url, query={key: self.inputs[key] for key in ('start_at', 'end_at')})
        parts = {
            'status': {'text': self.narrative['status'], 'evidence_ids': [self.notes.pk]},
            'risks': {'text': 'TBD', 'evidence_ids': [recent]},
            'timeline': {'text': self.narrative['timeline'], 'evidence_ids': [recent]},
            'next_steps': {'text': self.narrative['next_steps'], 'evidence_ids': []},
        }
        data = {
            'action': 'start', 'case_revision': options['case_revision'], 'draft_id': None,
            'selection': dict(self.inputs, content_id=None), 'parts': parts,
            'key': 'WEEKLY-THEME-SOURCES', 'reference': 'Weekly client report with distinct sources', 'background': False,
        }
        evidence_count = Evidence.objects.count()
        invalid = factory_api.send(self, url, data, status=422)
        self.assertIn('Write this part or explain what information is missing.', str(invalid))
        parts['risks']['text'] = self.narrative['risks']
        invalid = factory_api.send(self, url, data, status=422)
        self.assertIn('Choose at least one record for this part.', str(invalid))
        parts['next_steps']['evidence_ids'] = [self.notes.pk, recent]
        parts['risks']['evidence_ids'] = [old]
        invalid = factory_api.send(self, url, data, status=422)
        self.assertIn('Choose records from the selected reporting period and project inventory.', str(invalid))
        self.assertEqual(Evidence.objects.count(), evidence_count)
        self.assertFalse(FactoryWork.objects.filter(case=self.case, key=data['key']).exists())

        parts['risks']['evidence_ids'] = [recent]
        factory_api.send(self, url, data, status=201)
        self.work = FactoryWork.objects.get(case=self.case, key=data['key'])
        work_inputs = reporting.source(self.work, self.actor)['inputs']
        narrative = Evidence.objects.get(pk=work_inputs['content_id'])
        sections = json.loads(narrative.body)['sections']
        self.assertEqual({key: section['evidence_ids'] for key, section in sections.items()}, {
            'status': [self.notes.pk], 'risks': [recent], 'timeline': [recent],
            'next_steps': [self.notes.pk, recent],
        })
        self.advance()
        result = reporting.document(self.work)
        self.assertIsNotNone(result, self.work.finding)
        self.assertFalse(Publication.objects.filter(factory_work=self.work).exists())
        self.assertNotIn(recent, [entry['id'] for entry in result.source_manifest])

        legacy = dict(self.inputs, **self.narrative, content_id='', citation_ids=[self.notes.pk, recent])
        form = InputsForm(self.case, legacy, actor=self.actor, initial=work_inputs, saved_sections=sections)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.inputs(self.actor, self.case)['content_id'], narrative.pk)
        modern = dict(legacy, status_citations=[self.notes.pk])
        self.assertFalse(InputsForm(self.case, modern, actor=self.actor).is_valid())

    def test_native_safe_draft_requires_native_source_read_grants(self):
        Grant.objects.filter(case=self.case, user=self.preparer, action='meeting.read').update(active=False)
        self.assertTrue(Grant.objects.filter(case=self.case, user=self.preparer,
                                            action='report.draft', active=True).exists())
        with self.assertRaises(PermissionDenied):
            draft_period_report(self.preparer, self.case.pk, 'weekly_client',
                                self.inputs['start_at'], self.inputs['end_at'],
                                self.template.pk, 'client', rev(self.case),
                                client_safe=True, client_content_id=self.content.pk)
        self.assertFalse(MinutesReportBinding.objects.exists())

    def test_native_safe_draft_requires_report_read_grant(self):
        Grant.objects.filter(case=self.case, user=self.preparer, action='report.read').update(active=False)
        with self.assertRaises(PermissionDenied):
            draft_period_report(self.preparer, self.case.pk, 'weekly_client',
                                self.inputs['start_at'], self.inputs['end_at'],
                                self.template.pk, 'client', rev(self.case),
                                client_safe=True, client_content_id=self.content.pk)
        self.assertFalse(MinutesReportBinding.objects.exists())

    def test_native_safe_reuse_is_explicitly_forbidden_even_for_existing_safe_report(self):
        self.start_work()
        self.advance()
        original = reporting.document(self.work)
        self.assertIsNotNone(original)
        with self.assertRaises(ValidationError):
            draft_period_report(self.preparer, self.case.pk, 'weekly_client',
                                self.inputs['start_at'], self.inputs['end_at'],
                                self.template.pk, 'client', rev(self.case),
                                reuse_existing=True, client_safe=True,
                                client_content_id=self.content.pk)
        self.assertEqual(MinutesReportBinding.objects.count(), 1)
        self.assertEqual(reporting.document(self.work).pk, original.pk)

    def test_direct_publication_insert_rejects_revoked_pmo_lead_assignment(self):
        self.start_work()
        self.advance()
        version = self.review()
        review = version.reviews.latest('pk')
        policies, recipients, retention = publication_requirements(self.case, version)
        roles = active_component('D05.role_principal_assignments', self.case)
        transition(self.actor, roles.pk, 'revoked')
        self.assertTrue(Grant.objects.filter(case=self.case, user=self.actor,
                                            action='document.review_controlled', active=True).exists())
        with self.assertRaises(DatabaseError), transaction.atomic():
            Publication.objects.create(
                version=version, review=review, actor=self.actor,
                policies=policies, recipient_ids=recipients, retention_days=retention,
                operation_key='forged:revoked-weekly-review', factory_work=self.work,
                factory_policy=self.work.policy, factory_source=self.work.source_head)
        self.assertFalse(Publication.objects.filter(factory_work=self.work).exists())

    def test_direct_verified_update_rejects_revoked_pmo_lead_assignment(self):
        self.start_work()
        self.finish()
        roles = active_component('D05.role_principal_assignments', self.case)
        transition(self.actor, roles.pk, 'revoked')
        self.assertTrue(Grant.objects.filter(case=self.case, user=self.actor,
                                            action='document.review_controlled', active=True).exists())
        with self.assertRaises((ValidationError, PermissionDenied)):
            reporting.verify(self.work)
        with self.assertRaises(DatabaseError), transaction.atomic():
            FactoryWork.objects.filter(pk=self.work.pk).update(status='verified')

    def test_direct_forged_review_cannot_authorize_factory_publication(self):
        self.start_work()
        self.advance()
        version = self.review()
        legitimate = version.reviews.latest('pk')
        policies, recipients, retention = publication_requirements(self.case, version)
        outsider = get_user_model().objects.create_user('unassigned-weekly-reviewer')
        for action in ['case.read', 'report.read', 'document.review_controlled']:
            Grant.objects.create(case=self.case, user=outsider, action=action)
        with self.assertRaises(DatabaseError), transaction.atomic():
            forged = ControlledReview.objects.create(
                version=version, actor=outsider, verdict='approve',
                note='Forged approval with copied legitimate authority metadata',
                authority=legitimate.authority, delegated=False,
                payload_sha256=version.payload_sha256)
            Publication.objects.create(
                version=version, review=forged, actor=self.actor,
                policies=policies, recipient_ids=recipients, retention_days=retention,
                operation_key='forged:unassigned-weekly-reviewer', factory_work=self.work,
                factory_policy=self.work.policy, factory_source=self.work.source_head)
        self.assertFalse(Publication.objects.filter(factory_work=self.work).exists())
        self.assertEqual(version.reviews.count(), 1)

    def test_every_recipient_gets_exact_payload_and_receipts_cannot_be_rewritten(self):
        second = get_user_model().objects.create_user('second-weekly-recipient')
        Grant.objects.create(case=self.case, user=second, action='document.receive:client')
        reference = register_reference(
            self.actor, self.case.pk, 'weekly:second-recipient',
            'schema:psl/document-recipient/v1',
            {'audience': 'client', 'user_id': second.pk}, self.owner.pk)
        current = active_component('D11.recipient_grant_refs', self.case)
        activate(self.actor, self.case, 'D11.recipient_grant_refs',
                 current.envelope['value'] + [reference.ref], self.owner)
        self.start_work()
        self.advance()
        version = self.review()
        with self.assertRaises(DatabaseError), transaction.atomic():
            FactoryWork.objects.filter(pk=self.work.pk).update(status='verified')
        self.advance()
        self.assertEqual(self.work.status, 'verified', self.work.finding)
        receipts = list(PublicationReceipt.objects.filter(publication__factory_work=self.work))
        self.assertEqual({r.recipient_id for r in receipts}, {self.recipient.pk, second.pk})
        self.assertEqual(set(reporting.verify(self.work)['receipt_ids']), {r.pk for r in receipts})
        for receipt in receipts:
            self.assertEqual(receipt.payload, version.payload)
            self.assertEqual(receipt.payload_sha256, version.payload_sha256)
        with self.assertRaises(DatabaseError), transaction.atomic():
            PublicationReceipt.objects.filter(pk=receipts[0].pk).update(payload={'sections': []})

    def test_returned_review_history_cannot_be_forged_into_publication(self):
        artifact(self.actor, self.case, 'D05.decision_action_matrix',
                 'schema:psl/decision-actions/v1',
                 {'rules': [{'role': 'PMO Lead', 'actions': ['return']}]}, self.owner)
        self.start_work()
        self.advance()
        returned = self.review('return')
        decision = returned.reviews.latest('pk')
        policies, recipients, retention = publication_requirements(self.case, returned)
        with self.assertRaises(DatabaseError), transaction.atomic():
            Publication.objects.create(
                version=returned, review=decision, actor=self.actor,
                policies=policies, recipient_ids=recipients, retention_days=retention,
                operation_key='forged:returned-weekly-report', factory_work=self.work,
                factory_policy=self.work.policy, factory_source=self.work.source_head)
        with self.assertRaises(DatabaseError), transaction.atomic():
            FactoryWork.objects.filter(pk=self.work.pk).update(status='verified')
        self.correct()
        self.finish()
        decision.refresh_from_db()
        self.assertEqual(decision.verdict, 'return')
        self.assertFalse(Publication.objects.filter(version=returned).exists())
        self.assertNotEqual(reporting.document(self.work).pk, returned.pk)

    def test_direct_publication_rejects_current_pmo_lead_reassignment(self):
        from apps.policy.role_assignments import draft
        from apps.policy.services import reference_values
        self.start_work()
        self.advance()
        version = self.review()
        decision = version.reviews.latest('pk')
        policies, recipients, retention = publication_requirements(self.case, version)
        prior = active_component('D05.role_principal_assignments', self.case)
        new_lead = get_user_model().objects.create_user('replacement-weekly-pmo-lead')
        Grant.objects.create(case=self.case, user=new_lead, action='document.review_controlled')
        assignments = [dict(item, user_id=new_lead.pk) if item['role'] == 'PMO Lead' else item
                       for item in reference_values(prior)]
        successor = draft(self.actor, self.case.pk, assignments, self.owner.pk, timezone.now())
        transition(self.actor, successor.pk, 'validated')
        transition(self.actor, successor.pk, 'active')
        self.assertTrue(Grant.objects.filter(case=self.case, user=self.actor,
                                            action='document.review_controlled', active=True).exists())
        with self.assertRaises(DatabaseError), transaction.atomic():
            Publication.objects.create(
                version=version, review=decision, actor=self.actor,
                policies=policies, recipient_ids=recipients, retention_days=retention,
                operation_key='forged:reassigned-weekly-review', factory_work=self.work,
                factory_policy=self.work.policy, factory_source=self.work.source_head)
        self.assertFalse(Publication.objects.filter(factory_work=self.work).exists())

    def test_native_binding_revalidates_exact_declared_client_fact_subset(self):
        from apps.pmo.reporting import binding_manifest
        self.start_work()
        self.advance()
        version = reporting.document(self.work)
        binding = MinutesReportBinding.objects.get(version=version)
        self.assertEqual(binding.manifest, binding_manifest(binding))
        self.assertEqual(set(binding.manifest), {'source_mode', 'meetings', 'actions', 'milestones', 'issues', 'changes', 'client_content'})
        self.change_meeting_in_the_week()
        self.assertNotEqual(binding.manifest, binding_manifest(binding))
        with self.assertRaises(ValidationError):
            reporting.bound_document(self.work)
        with connection.cursor() as cursor:
            cursor.execute('SELECT psl_reporting_document(%s,%s,%s)',
                           [self.work.pk, self.work.source_head_id, version.pk])
            self.assertEqual(cursor.fetchone(), (False,))

    def test_intake_and_review_ui_preserve_read_only_observations(self):
        self.client.force_login(self.actor)
        url = f'projects/{self.case.pk}/weekly-report-intake'
        options = factory_api.read(self, url, query={key: self.inputs[key] for key in ('start_at', 'end_at')})
        self.assertIsNotNone(options['inventory'])
        factory_api.send(self, url, {
            'action': 'start', 'case_revision': options['case_revision'], 'draft_id': None, 'selection': self.inputs,
            'parts': {key: {'text': '', 'evidence_ids': []} for key in self.narrative},
            'key': 'WEEKLY-UI', 'reference': 'Client weekly reporting UI', 'background': False,
        }, status=201)
        self.work = FactoryWork.objects.get(case=self.case, key='WEEKLY-UI')
        self.advance()
        version = reporting.document(self.work)
        detail = f'work/{self.work.pk}/weekly-report'
        before = (rev(self.case), self.work.revision, Evidence.objects.count(),
                  FactoryAttempt.objects.count(), HumanTask.objects.count(), Publication.objects.count())
        panel = factory_api.read(self, detail)
        self.assertEqual(panel['document_version_id'], version.pk)
        self.assertIsNotNone(panel['week'])
        self.assertIn(self.narrative['status'], str(panel['preview']))
        self.assertFalse(any(item['receipt_id'] for item in panel['recipients']))
        self.work.refresh_from_db()
        self.assertEqual(before, (rev(self.case), self.work.revision, Evidence.objects.count(),
                                  FactoryAttempt.objects.count(), HumanTask.objects.count(), Publication.objects.count()))
        factory_api.review(self, self.work, 'document', version_id=version.pk, verdict='approve',
                           note='PMO Lead meaning and safety review in native work UI', status=422)
        self.assertFalse(version.reviews.filter(verdict='approve').exists())
        self.review()
        self.advance()
        self.assertEqual(self.work.status, 'verified', self.work.finding)
        delivered = factory_api.read(self, detail)['recipients']
        self.assertEqual([item['receipt_id'] for item in delivered], reporting.verify(self.work)['receipt_ids'])

    def test_reporting_policy_cannot_replace_prescribed_native_review_role(self):
        original = self.config.pk
        with self.assertRaises(ValidationError):
            self.configure(review_role='PM')
        self.assertEqual(active_component('OPS.factory_reporting_execution', self.case).pk, original)

    def test_p52_scope_and_dependencies_are_explicit_generated_coverage_not_raw_facts(self):
        from apps.pmo.reporting import CLIENT_SCOPE_COVERAGE, CLIENT_DEPENDENCY_COVERAGE
        self.start_work()
        self.finish()
        version = reporting.document(self.work)
        self.assertEqual(len(version.payload['sections']), 7)
        self.assertEqual(version.fields['scope']['text'], CLIENT_SCOPE_COVERAGE)
        self.assertEqual(version.fields['dependencies']['text'], CLIENT_DEPENDENCY_COVERAGE)
        receipt = PublicationReceipt.objects.get(publication__factory_work=self.work)
        self.assertEqual(receipt.payload, version.payload)
        with connection.cursor() as cursor:
            cursor.execute('SELECT psl_reporting_document(%s,%s,%s)',
                           [self.work.pk, self.work.source_head_id, version.pk])
            self.assertEqual(cursor.fetchone(), (True,))
        self.assertTrue(all(field['evidence_ids'] == [version.source_manifest[0]['id']] for field in version.fields.values()))

    def test_exact_generated_projection_is_the_only_outward_source_reference(self):
        from apps.documents.controlled import create_version
        from apps.core.evidence_access import public_evidence
        self.start_work()
        self.finish()
        version = reporting.document(self.work)
        self.assertEqual(len(version.source_manifest), 1)
        projection = Evidence.objects.get(pk=version.source_manifest[0]['id'])
        self.assertEqual(projection.kind, 'ops_client_report_projection')
        self.assertFalse(public_evidence(Evidence.objects.filter(pk=projection.pk)).exists())
        self.assertNotEqual(projection.pk, self.content.pk)
        self.assertNotEqual(projection.pk, self.notes.pk)
        self.assertTrue(all(field['evidence_ids'] == [projection.pk] for field in version.fields.values()))
        binding = MinutesReportBinding.objects.get(version=version)
        self.assertEqual(binding.manifest['client_content'], {'id': self.content.pk, 'sha256': self.content.sha256})
        with self.assertRaises(ValidationError):
            create_version(self.preparer, self.case.pk, self.template.pk, 'No public private-source bypass',
                           'client', version.fields, rev(self.case))

    def test_authorized_p56_native_source_remains_private_but_can_support_client_projection(self):
        from apps.workflows import factory_change_intake as intake
        from apps.core.evidence_access import public_evidence
        from tests.test_change_intake import BODY, fields
        receipt = intake.receive(self.actor, self.case.pk, 'P41-P56-source',
                                 BODY + '\nPRIVATE_P56_DIAGNOSIS', 'synthetic:report-change', rev(self.case))
        confirmed = intake.confirm(self.actor, self.case.pk, receipt.pk, None,
                                   fields(description='PRIVATE_P56_DIAGNOSIS in the captured source'),
                                   'PM confirmed the exact request fields', rev(self.case))
        evidence = confirmed.version.evidence
        self.assertFalse(public_evidence(Evidence.objects.filter(pk=evidence.pk)).exists())
        cited_options = dict(InputsForm(self.case, actor=self.actor).fields['status_citations'].choices)
        self.assertEqual(cited_options[evidence.pk], f'Confirmed change record #{evidence.pk}')
        for section in self.content_body['sections'].values():
            section['evidence_ids'] = [evidence.pk]
        content = add_evidence(self.actor, self.case.pk, 'agent_private_report_content',
                               json.dumps(self.content_body), 'synthetic:P56-backed-client-content')
        self.start_work(inputs=dict(self.inputs, content_id=content.pk))
        self.finish()
        version = reporting.document(self.work)
        self.assertNotIn('PRIVATE_P56_DIAGNOSIS', json.dumps(version.payload))
        self.assertNotIn(evidence.pk, [x['id'] for x in version.source_manifest])
        self.assertNotIn(evidence.pk, [pk for field in version.fields.values() for pk in field['evidence_ids']])
        self.assertFalse(public_evidence(Evidence.objects.filter(pk=evidence.pk)).exists())

    def test_restricted_other_domain_citation_never_uses_private_projection_bypass(self):
        private = add_evidence(self.actor, self.case.pk, 'forecast_sensitive_source',
                               'PRIVATE_OTHER_DOMAIN_RAW', 'synthetic:ungranted-source')
        create_action(self.actor, self.case.pk, 'RESTRICTED-SOURCE-ACTION',
                      'Source body is not granted by meeting access', self.actor.pk,
                      timezone.now() + timedelta(days=1), private.pk, 'Recorded source reference', rev(self.case))
        form = InputsForm(self.case, actor=self.actor)
        self.assertNotIn(private.pk, dict(form.fields['status_citations'].choices))
        for section in self.content_body['sections'].values():
            section['evidence_ids'] = [private.pk]
        content = add_evidence(self.actor, self.case.pk, 'agent_private_report_content',
                               json.dumps(self.content_body), 'synthetic:invalid-private-citation')
        self.start_work(inputs=dict(self.inputs, content_id=content.pk))
        self.advance()
        self.assertIsNone(reporting.document(self.work))
        self.assertFalse(Evidence.objects.filter(kind='ops_client_report_projection').exists())
        self.assertFalse(Publication.objects.filter(factory_work=self.work).exists())

    def test_equivalent_timezone_period_reuses_same_work_identity(self):
        from datetime import datetime, timezone as datetime_timezone
        self.start_work()
        original = self.work.pk
        offset = datetime_timezone(timedelta(hours=3))
        alternate = dict(self.inputs,
                         start_at=datetime.fromisoformat(self.inputs['start_at']).astimezone(offset).isoformat(),
                         end_at=datetime.fromisoformat(self.inputs['end_at']).astimezone(offset).isoformat())
        duplicate = reporting.start(self.actor, self.case.pk, 'SAME-INSTANT-NEW-KEY', alternate,
                                    'Weekly client report', rev(self.case))
        self.assertEqual(duplicate.pk, original)
        self.assertEqual(FactoryWork.objects.filter(definition=reporting.DEFINITION).count(), 1)

    def test_direct_verification_rejects_withdrawn_source_owner_authority(self):
        self.start_work()
        self.finish()
        Grant.objects.filter(case=self.case, user=self.actor, action='factory.start').update(active=False)
        with self.assertRaises(PermissionDenied):
            reporting.verify(self.work)
        with self.assertRaises(DatabaseError), transaction.atomic():
            FactoryWork.objects.filter(pk=self.work.pk).update(status='verified')

    def test_changed_baseline_invalidates_native_and_sql_report_binding(self):
        from apps.pmo.models import Baseline
        self.start_work()
        self.advance()
        version = self.review()
        selected = {kind: add_evidence(self.actor, self.case.pk, kind,
                                      'Synthetic updated ' + kind, 'synthetic:baseline-change')
                    for kind in ['plan', 'costing', 'sow']}
        Baseline.objects.create(case=self.case, **selected)
        with self.assertRaises(ValidationError):
            reporting.bound_document(self.work)
        with connection.cursor() as cursor:
            cursor.execute('SELECT psl_reporting_document(%s,%s,%s)',
                           [self.work.pk, self.work.source_head_id, version.pk])
            self.assertEqual(cursor.fetchone(), (False,))

    def test_cited_human_source_is_private_and_generic_drafting_cannot_export_it(self):
        from apps.core.evidence_access import public_evidence, restricted
        from apps.documents.controlled import create_version
        self.assertTrue(restricted(self.content))
        self.assertFalse(public_evidence(Evidence.objects.filter(pk=self.content.pk)).exists())
        fields = {key: {'text': 'This public route cannot disclose private source lineage',
                        'evidence_ids': [self.content.pk]}
                  for key in ['executive_summary', 'scope', 'status', 'risks', 'timeline', 'dependencies', 'next_steps']}
        with self.assertRaises(ValidationError):
            create_version(self.preparer, self.case.pk, self.template.pk, 'Private narrative bypass',
                           'client', fields, rev(self.case))
        self.start_work()
        self.finish()
        self.assertFalse(public_evidence(Evidence.objects.filter(pk=self.content.pk)).exists())
        self.assertTrue(all(self.content.pk not in section['evidence_ids']
                            for section in reporting.document(self.work).fields.values()))

    def test_explicit_safe_revision_preserves_existing_native_report_title_and_history(self):
        from datetime import datetime, timezone as datetime_timezone
        offset = datetime_timezone(timedelta(hours=3))
        old = draft_period_report(self.preparer, self.case.pk, 'weekly_client',
                                  datetime.fromisoformat(self.inputs['start_at']).astimezone(offset),
                                  datetime.fromisoformat(self.inputs['end_at']).astimezone(offset),
                                  self.old_template.pk, 'client', rev(self.case))
        self.start_work()
        self.finish()
        current = reporting.document(self.work)
        self.assertEqual(current.document_id, old.version.document_id)
        self.assertEqual(current.document.title, old.version.document.title)
        self.assertNotEqual(current.pk, old.version_id)
        self.assertEqual(MinutesReportBinding.objects.filter(report=old.report).count(), 2)
        self.assertEqual(old.manifest.get('source_mode'), None)
        self.assertEqual(MinutesReportBinding.objects.get(version=current).manifest['source_mode'], 'weekly_client_facts/v1')


    def reserve_native_report(self, unbound=False):
        from apps.documents.controlled import reserve_publication
        self.start_work()
        self.advance()
        version = self.review()
        publication = reserve_publication(self.actor, self.case.pk, version.pk, rev(self.case),
                                          factory_work_id=None if unbound else self.work.pk)
        return PublicationJob.objects.get(publication=publication)

    def unknown_native_report(self, unbound=False):
        from apps.documents.delivery import run_publication_once
        class TimeoutBeforeAccept(InternalPublicationAdapter):
            def deliver(self, job_id, fence):
                raise TimeoutError('Synthetic uncertain transport before receipt observation')
        job = self.reserve_native_report(unbound)
        run_publication_once(adapter=TimeoutBeforeAccept(), job_id=job.pk)
        job.refresh_from_db()
        self.assertEqual(job.status, 'unknown')
        self.assertFalse(PublicationReceipt.objects.filter(publication=job.publication).exists())
        return job

    def lookup_without_resend(self, job, failed=False):
        from apps.documents.delivery import run_publication_once
        class LookupProbe(InternalPublicationAdapter):
            looked_up = False
            def lookup(probe, publication):
                probe.looked_up = True
                if failed:
                    raise ValidationError('Synthetic incomplete receipt lookup observation')
                return None
            def deliver(probe, job_id, fence):
                raise AssertionError('Generic worker must never repeat an uncertain P41 effect')
        adapter = LookupProbe()
        run_publication_once(adapter=adapter, job_id=job.pk)
        self.assertTrue(adapter.looked_up)
        job.refresh_from_db()
        self.assertEqual(job.status, 'unknown')
        self.assertFalse(PublicationReceipt.objects.filter(publication=job.publication).exists())

    def test_generic_worker_and_operator_cannot_bypass_uncertain_bound_report(self):
        from apps.documents.delivery import operate_publication
        job = self.unknown_native_report()
        Grant.objects.filter(case=self.case, user=self.actor, action='document.publish').update(active=False)
        self.lookup_without_resend(job)
        for action in ['cancel', 'retry']:
            with self.assertRaises(ValidationError):
                operate_publication(self.actor, self.case.pk, job.pk, action,
                                    'Cannot downgrade original uncertainty', rev(self.case))
        job.refresh_from_db()
        self.assertEqual(job.status, 'unknown')

    def test_generic_worker_protects_exact_native_client_binding_without_factory_scope(self):
        from apps.documents.delivery import operate_publication
        job = self.unknown_native_report(unbound=True)
        self.assertIsNone(job.publication.factory_work_id)
        self.lookup_without_resend(job)
        with self.assertRaises(ValidationError):
            operate_publication(self.actor, self.case.pk, job.pk, 'cancel',
                                'Native binding still has unresolved original effect', rev(self.case))
        job.refresh_from_db()
        self.assertEqual(job.status, 'unknown')

    def test_partial_inbox_is_never_confirmed_absent_or_retried(self):
        from apps.core.models import Audit
        from apps.documents.delivery import claim_publication
        second = get_user_model().objects.create_user('partial-weekly-recipient')
        Grant.objects.create(case=self.case, user=second, action='document.receive:client')
        reference = register_reference(self.actor, self.case.pk, 'weekly:partial-recipient',
            'schema:psl/document-recipient/v1', {'audience': 'client', 'user_id': second.pk}, self.owner.pk)
        current = active_component('D11.recipient_grant_refs', self.case)
        activate(self.actor, self.case, 'D11.recipient_grant_refs', current.envelope['value'] + [reference.ref], self.owner)
        job = self.reserve_native_report()
        claim_publication(job_id=job.pk)
        p = job.publication
        PublicationReceipt.objects.create(publication=p, recipient=second, payload=p.version.payload,
            payload_sha256=p.version.payload_sha256, operation_key=f'{p.operation_key}:user:{second.pk}')
        PublicationJob.objects.filter(pk=job.pk).update(lease_until=timezone.now() - timedelta(seconds=1))
        self.work.refresh_from_db()
        work = reporting.reconcile(self.actor, self.work.pk, self.work.revision)
        job.refresh_from_db()
        self.assertEqual((work.status, job.status), ('waiting_effect', 'unknown'))
        self.assertEqual(PublicationReceipt.objects.filter(publication=p).count(), 1)
        self.assertFalse(Audit.objects.filter(case=self.case, action='document.inbox_absence_reconciled').exists())

    def test_background_acknowledges_committed_original_after_interruption(self):
        from apps.documents.delivery import run_publication_once
        from apps.workflows import factory_progress
        from apps.workflows.models import FactoryProgress
        job, receipt = self.uncertain_publication()
        self.work.status = 'waiting_effect'
        self.work.save(update_fields=['status'])
        observer, _ = FactoryProgress.objects.update_or_create(work=self.work, defaults={
            'status': 'held', 'requested_by': self.actor, 'available_at': timezone.now(), 'token': None})
        self.assertTrue(run_publication_once(job_id=job.pk, lookup_only=True))
        self.assertEqual(factory_progress.run_once(work_id=self.work.pk), observer.pk)
        self.work.refresh_from_db()
        self.assertEqual(self.work.status, 'ready')
        self.assertEqual(PublicationReceipt.objects.get(publication=job.publication).pk, receipt.pk)

    def test_confirmed_local_absence_invalidates_fence_and_requires_an_operator(self):
        from apps.core.models import Audit
        from apps.documents.delivery import claim_publication, deliver_internal, run_publication_once
        job = self.reserve_native_report()
        _, token = claim_publication(job_id=job.pk)
        PublicationJob.objects.filter(pk=job.pk).update(lease_until=timezone.now() - timedelta(seconds=1))
        self.work.refresh_from_db()
        work = factory.reconcile(self.actor, self.work.pk, self.work.revision)
        job.refresh_from_db()
        self.assertEqual((work.status, job.status), ('blocked', 'held'))
        self.assertGreater(job.fence, token)
        self.assertTrue(Audit.objects.filter(case=self.case, action='document.inbox_absence_reconciled',
                                             data__job=job.pk, data__next_fence=job.fence).exists())
        with self.assertRaises(ValidationError):
            deliver_internal(job.pk, token)
        self.assertFalse(run_publication_once(job_id=job.pk))
        reporting.operate(self.actor, work.pk, work.revision, rev(self.case), job.pk, 'retry', 'Retry this exact inbox')
        self.assertTrue(run_publication_once(job_id=job.pk))
        self.assertEqual(PublicationReceipt.objects.filter(publication=job.publication).count(), 1)

    def test_native_confirmation_crash_acknowledges_the_same_receipt_once(self):
        from apps.documents.delivery import run_publication_once
        job, receipt = self.uncertain_publication()
        self.work.status = 'waiting_effect'
        self.work.save(update_fields=['status'])
        self.assertTrue(run_publication_once(job_id=job.pk, lookup_only=True))
        spent = self.work.budget_used
        work = factory.reconcile(self.actor, self.work.pk, self.work.revision)
        self.assertEqual((work.status, work.budget_used), ('ready', spent))
        with self.assertRaises(ValidationError):
            factory.reconcile(self.actor, work.pk, self.work.revision)
        self.assertEqual(PublicationReceipt.objects.get(publication=job.publication).pk, receipt.pk)

    def test_internal_delivery_rollback_when_validation_crosses_deadline(self):
        from apps.documents import delivery
        job = self.reserve_native_report()
        _, token = delivery.claim_publication(job_id=job.pk)
        job.refresh_from_db()
        original = delivery.publication_requirements
        with patch.object(timezone, 'now', return_value=timezone.now()) as clock:
            def delayed(*args):
                result = original(*args)
                clock.return_value = job.lease_until
                return result
            with patch.object(delivery, 'publication_requirements', delayed), self.assertRaisesMessage(ValidationError, 'Expired'):
                delivery.deliver_internal(job.pk, token)
        self.assertFalse(PublicationReceipt.objects.filter(publication=job.publication).exists())

    def test_corrected_report_can_use_manual_send_despite_historical_publication(self):
        from apps.workflows import factory_reporting_sent
        job = self.reserve_native_report()
        self.work.refresh_from_db()
        reporting.operate(self.actor, self.work.pk, self.work.revision, rev(self.case), job.pk, 'cancel',
                          'Correct the weekly report before sending')
        self.correct()
        self.advance()
        version = self.review()
        self.assertNotEqual(version.pk, job.publication.version_id)
        transition(self.actor, active_component('D11.recipient_grant_refs', self.case).pk, 'revoked')
        self.assertTrue(factory_reporting_sent.uses_record(self.work))

    def test_generic_expired_lease_is_uncertain_not_operator_cancellable_or_resendable(self):
        from apps.documents.delivery import claim_publication, operate_publication
        job = self.reserve_native_report()
        lease = claim_publication(job_id=job.pk)
        self.assertEqual(lease[0], job.pk)
        PublicationJob.objects.filter(pk=job.pk).update(lease_until=timezone.now()-timedelta(seconds=1))
        with self.assertRaises(ValidationError):
            operate_publication(self.actor, self.case.pk, job.pk, 'cancel',
                                'Expired original lease is not confirmed absent', rev(self.case))
        self.lookup_without_resend(job)

    def test_failed_generic_receipt_lookup_preserves_original_unknown_state(self):
        from apps.documents.delivery import operate_publication
        job = self.unknown_native_report()
        self.lookup_without_resend(job, failed=True)
        with self.assertRaises(ValidationError):
            operate_publication(self.actor, self.case.pk, job.pk, 'cancel',
                                'Failed lookup does not make an uncertain effect cancellable', rev(self.case))
        job.refresh_from_db()
        self.assertEqual(job.status, 'unknown')

    def test_generic_unattempted_pending_publication_remains_cancellable(self):
        from apps.documents.delivery import operate_publication
        job = self.reserve_native_report()
        self.assertEqual(job.status, 'pending')
        self.assertEqual(job.attempts, 0)
        operate_publication(self.actor, self.case.pk, job.pk, 'cancel',
                            'Owner cancels before any delivery attempt', rev(self.case))
        job.refresh_from_db()
        self.assertEqual(job.status, 'cancelled')
        self.assertFalse(PublicationReceipt.objects.filter(publication=job.publication).exists())


class FactoryReportingConcurrencyTests(TransactionTestCase):
    setUp = FactoryReportingTests.setUp
    configure = FactoryReportingTests.configure

    start_work = FactoryReportingTests.start_work
    advance = FactoryReportingTests.advance
    attach_weekly_plan = FactoryReportingTests.attach_weekly_plan
    verified_weekly_token = FactoryReportingTests.verified_weekly_token
    review = FactoryReportingTests.review
    uncertain_publication = FactoryReportingTests.uncertain_publication

    def test_verification_committed_before_reconciliation_final_write_is_preserved(self):
        from concurrent.futures import ThreadPoolExecutor
        job, receipt = self.uncertain_publication()
        expected = self.work.revision
        verified = False

        def advance():
            try:
                factory.run_until_wait(self.work.pk)
                return FactoryWork.objects.get(pk=self.work.pk).status
            finally:
                connection.close()

        def before_lock(execute, sql, params, many, context):
            nonlocal verified
            if (not verified and 'FROM "workflows_factorywork"' in sql and 'FOR UPDATE' in sql
                    and PublicationJob.objects.filter(pk=job.pk, status='confirmed').exists()):
                verified = True
                with ThreadPoolExecutor(max_workers=1) as pool:
                    self.assertEqual(pool.submit(advance).result(timeout=45), 'verified')
            return execute(sql, params, many, context)

        with connection.execute_wrapper(before_lock), self.assertRaisesMessage(ValidationError, 'STALE_VERSION'):
            reporting.reconcile(self.actor, self.work.pk, expected)
        self.work.refresh_from_db()
        self.assertTrue(verified)
        self.assertEqual(self.work.status, 'verified')
        self.assertEqual(PublicationReceipt.objects.get(publication=job.publication).pk, receipt.pk)

    def test_two_connections_keep_one_exact_period_work_and_intake(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from django.db import close_old_connections
        gate = Barrier(2)
        def receive():
            close_old_connections()
            try:
                gate.wait(timeout=10)
                return reporting.start(self.actor, self.case.pk, 'PARALLEL-WEEKLY', self.inputs,
                                       'Same explicit weekly report', None).pk
            finally:
                connection.close()
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(receive) for _ in range(2)]
            identities = [future.result(timeout=30) for future in futures]
        self.assertEqual(identities[0], identities[1])
        self.assertEqual(FactoryWork.objects.filter(definition=reporting.DEFINITION).count(), 1)
        self.assertEqual(Evidence.objects.filter(case=self.case, kind=reporting.KIND).count(), 1)
        self.assertFalse(Publication.objects.exists())
