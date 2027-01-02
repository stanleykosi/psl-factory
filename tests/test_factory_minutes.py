"""P43 factory tests use native PostgreSQL services and explicitly synthetic providers."""
from datetime import timedelta
from unittest.mock import patch
from django.test import TestCase
from django.core.exceptions import ValidationError,PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection,transaction,DatabaseError
from django.utils import timezone
from django.contrib.auth import get_user_model
from apps.agents.models import CaseUpload
from apps.core import alerts
from apps.core.models import Audit
from apps.core.services import add_evidence
from apps.identity.models import Grant
from apps.policy.operator_drafts import draft_operator_policy
from apps.policy.services import transition,register_reference
from apps.documents.controlled import request_review, review_version
from apps.documents.models import Publication,PublicationJob,PublicationReceipt
from apps.pmo.meetings import change_action,record_meeting
from apps.pmo.models import Meeting,ActionItem,MeetingVersion
from apps.workflows.models import FactoryWork,FactoryAttempt,HumanTask
from apps.workflows import factory,factory_minutes as flow
from .meeting_helpers import meetings_fixture
from .document_helpers import artifact
from .helpers import rev,activate,worker_test_environment

class FactoryMinutesTests(TestCase):
    def setUp(self):
        self.actor,self.case,self.owner,self.notes,self.template,_,self.previous,self.recipient=meetings_fixture()
        for action in ['factory.start','factory.execute','factory.read','factory.manage']:
            Grant.objects.get_or_create(case=self.case,user=self.actor,action=action)
        self.value={'definition':flow.DEFINITION,'max_steps':60,'max_tokens':50000,'tokens_per_call':100,'max_children':100,'max_depth':3,'lease_seconds':30,'max_age_seconds':86400,'required_evidence_kinds':[flow.KIND,'meeting_notes'],'information_resolver_id':None,'executor_id':self.actor.pk,'review_role':None,'provider':'synthetic_factory_v1','enabled':True,'extraction_provider':'synthetic_meeting_v1'}
        self.policy=draft_operator_policy(self.actor,self.case.pk,'OPS.factory_minutes_execution',self.value,self.owner.pk,timezone.now()-timedelta(seconds=1));transition(self.actor,self.policy.pk,'validated');transition(self.actor,self.policy.pk,'active')
        self.data={'protocol':flow.PROTOCOL,'meeting_version_id':None,'evidence_id':self.notes.pk,'template_id':self.template.pk,'audience':'internal','publish':False}
    def test_a_pm_missing_the_meetings_step_is_told_and_the_run_continues_when_given(self):
        grants=Grant.objects.filter(case=self.case,user=self.actor,action='agent.meetings');grants.update(active=False)
        self.start();self.advance();self.assertEqual(self.work.status,'blocked',self.work.finding)
        self.assertIn('agent work on meetings',self.work.finding)
        self.assertEqual(grants.update(active=True), 1)
        self.advance();self.assertNotEqual(self.work.status,'blocked',self.work.finding)
    def start(self,outward=False):
        if outward:self.data.update(audience='client',publish=True)
        self.work=flow.start(self.actor,self.case.pk,'MINUTES-1','FORMAL-1',self.data,rev(self.case));return self.work
    def advance(self):
        factory.run_until_wait(self.work.pk);self.work.refresh_from_db();self.case.refresh_from_db();return self.work
    def fields(self,known=True):
        return {'kind':'status','occurred_at':(timezone.now()-timedelta(hours=1)).isoformat(),'purpose':'Review delivery plan and dependencies','summary':'People confirmed the plan and agreed to investigate the dependency.','participant_ids':[self.actor.pk],'decisions':[{'text':'Confirm the current delivery plan.','evidence_id':self.notes.pk,'change_evidence_id':None}],'actions':[{'reference':'ACTION-1','description':'Investigate the dependency before the next review.','owner_id':self.actor.pk if known else None,'due_at':(timezone.now()+timedelta(days=1)).isoformat() if known else None,'evidence_id':self.notes.pk,'change_evidence_id':None,'reason':'Authenticated human records actual commitment'}],'existing_action_ids':[],'note':'Checked actual attribution and agreement, not an inferred model assignment.'}
    def confirm(self,known=True,fields=None):
        r=flow.extraction(self.work);a=flow.confirm(self.actor,self.work.pk,self.work.revision,rev(self.case),fields or self.fields(known),r.pk if r else None);self.work.refresh_from_db();return a
    def request_outward_review(self):
        binding = flow.document(self.work)
        return flow.request_outward_review(self.actor, self.work.pk, self.work.revision, rev(self.case), binding.version_id)
    def rows(self):
        with connection.cursor() as c:
            c.execute("SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename");names=[r[0] for r in c.fetchall()];result={}
            for n in names:c.execute('SELECT to_jsonb(t)::text FROM '+connection.ops.quote_name(n)+' t ORDER BY to_jsonb(t)::text');result[n]=c.fetchall()
            return result
    def read_api(self, path, **params):
        response = self.client.get(path, params)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def post_api(self, path, body, status=200):
        response = self.client.post(path, body, content_type='application/json')
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def test_cited_extraction_human_confirmation_internal_minutes_and_action_owner(self):
        self.start();self.advance();r=flow.extraction(self.work);self.assertIsNotNone(r,self.work.finding)
        self.assertIn('Confirm the current delivery plan.',str(r.result));self.assertIsNone(r.result['proposals']['actions'][0]['owner_id']);self.assertFalse(Meeting.objects.filter(reference='FORMAL-1').exists())
        self.client.force_login(self.actor)
        api = f'/api/v1/work/{self.work.pk}/minutes'
        proposal = self.client.get(api).json()
        self.assertEqual({entry['evidence_id'] for entry in proposal['suggestions']}, {self.notes.pk})
        saved = self.client.post(api + '/confirmation', {
            'expected_revision': proposal['expected_revision'], 'case_revision': proposal['case_revision'],
            'extraction_id': proposal['extraction_id'], 'minutes': self.fields(),
        }, content_type='application/json')
        self.assertEqual(saved.status_code, 200, saved.content)
        self.advance();self.assertEqual(self.work.status,'verified',self.work.finding)
        b=flow.document(self.work);self.assertIn('Review delivery plan and dependencies',str(b.version.payload));self.assertEqual(ActionItem.objects.get().current.status,'open');self.assertFalse(Publication.objects.exists());self.assertFalse(HumanTask.objects.filter(version=b.version).exists())
        before = self.rows()
        current = self.read_api(api)
        self.assertEqual(current['document']['version_id'], b.version_id)
        self.assertEqual(current['document']['audience'], 'internal')
        self.assertIsNone(current['delivery'])
        linked, = current['actions']
        self.assertEqual((linked['id'], linked['reference'], linked['status']),
                         (ActionItem.objects.get().pk, 'ACTION-1', 'open'))
        action = self.read_api(f"/api/v1/projects/{self.case.pk}/actions/{linked['id']}")
        self.assertEqual(action['current']['status'], 'open')
        self.assertEqual(before, self.rows())
        self.assertFalse(flow.verify(self.work,self.actor)['actions_completed']);self.assertFalse(flow.verify(self.work,self.actor)['scope_changed'])
        item=ActionItem.objects.get();change_action(self.actor,self.case.pk,item.pk,'complete',self.notes.pk,'Done by current owner',rev(self.case),1)
        with self.assertRaises(ValidationError):flow.verify(self.work,self.actor)
        with self.assertRaises(DatabaseError),transaction.atomic():FactoryWork.objects.filter(pk=self.work.pk).update(status='verified')
        self.assertTrue(flow.projection(self.actor,self.work)['readiness_changed'])
        # Later changes stay visible on the work. The historical queue keeps the original verification.
        self.assertIsNone(self.read_api(api)['document'])
        for queue in ('exceptions', 'needs_me', 'verified'):
            listing = self.read_api('/api/v1/work', queue=queue, project=str(self.case.pk), line=flow.DEFINITION)
            self.assertFalse(listing['deferred'])
            if queue == 'verified':
                row, = listing['items']
                self.assertEqual((row['id'], row['reference']), (self.work.pk, 'FORMAL-1'))
                self.assertIn('Actions changed', row['status_label'])
                self.assertIsNotNone(row['verified_at'])
            else:
                self.assertEqual(listing['items'], [])

    def test_line_stations_walk_from_the_minutes_records(self):
        """6 Dec 2026: the work page's own stations (LINE-pmo-minutes) from fresh to verified, and the next step per reader."""
        from .line_station_helpers import walk
        self.start()
        current, rows, _, other = walk(self, self.actor, self.work)
        self.assertEqual((current, rows['actions']), ('meeting', 'todo'))
        self.assertEqual(other['text'], 'Tola is reading the meeting notes. Nothing is needed from you now.')
        self.advance()
        current, rows, mine, other = walk(self, self.actor, self.work)
        self.assertEqual((current, rows['meeting']), ('actions', 'done'))
        self.assertEqual((mine['for_you'], mine['text']), (True, 'Check Tola’s decisions and actions, then confirm them.'))
        self.assertEqual((mine['target'], mine['button']), ('minutes', 'Go to the decisions and actions'))
        self.assertEqual((other['for_you'], other['target']), (False, None))
        self.assertEqual(other['text'], 'Waiting for the person who records meetings to confirm the decisions and actions.')
        self.confirm();self.advance();self.assertEqual(self.work.status,'verified',self.work.finding)
        current, rows, mine, _ = walk(self, self.actor, self.work)
        self.assertIsNone(current)
        self.assertEqual(rows, {'meeting': 'done', 'actions': 'done', 'draft': 'done', 'review': 'skipped', 'send': 'skipped'})
        self.assertEqual((mine['for_you'], mine['text']), (False, 'Done. Nothing more is needed on this line.'))
    def test_missing_owner_deadline_remain_explicit_and_do_not_invent_approval_chain(self):
        self.start();self.confirm(False);self.advance();self.assertEqual(self.work.status,'verified',self.work.finding)
        body=str(flow.document(self.work).version.payload);self.assertIn('Owner unassigned',body);self.assertIn('Deadline unknown',body);self.assertIsNone(ActionItem.objects.get().current.owner_id)

    def test_confirmed_minutes_wake_the_original_background_job(self):
        from apps.workflows import factory_progress

        self.start()
        job = factory_progress.set_progress(self.actor, self.work.pk, self.work.revision, True)

        def drain():
            for _ in range(15):
                self.assertEqual(factory_progress.run_once(), job.pk)
                job.refresh_from_db()
                if job.status != 'queued':
                    return job.status
            self.fail('Minutes did not reach the next station')

        self.assertEqual(drain(), 'waiting')
        self.assertGreater(job.available_at, timezone.now())
        self.assertIsNone(flow.document(self.work))
        self.work.refresh_from_db()
        self.confirm(False)
        job.refresh_from_db()
        self.assertLessEqual(job.available_at, timezone.now())
        self.assertEqual(job.observation, '')
        self.assertEqual(drain(), 'finished')
        self.work.refresh_from_db()
        self.assertEqual(self.work.status, 'verified', self.work.finding)
        self.assertIn('Deadline unknown', str(flow.document(self.work).version.payload))
        self.assertFalse(Publication.objects.exists())

    def test_outward_draft_requires_explicit_exact_review_request_and_wakes_existing_worker(self):
        from apps.workflows import factory_progress

        self.start(True);self.confirm();self.advance()
        draft = flow.document(self.work)
        self.assertIsNotNone(draft, self.work.finding)
        self.assertFalse(HumanTask.objects.filter(version=draft.version).exists())
        self.assertFalse(Publication.objects.exists())
        progress = factory_progress.set_progress(self.actor, self.work.pk, self.work.revision, True)

        def drain_to(expected):
            for _ in range(15):
                self.assertEqual(factory_progress.run_once(), progress.pk)
                progress.refresh_from_db()
                if progress.status != 'queued':
                    self.assertEqual(progress.status, expected)
                    return
            self.fail('Minutes did not reach the next station')

        drain_to('waiting')
        self.work.refresh_from_db()
        self.assertGreater(progress.available_at, timezone.now())
        self.assertFalse(HumanTask.objects.filter(version=draft.version).exists())
        api = f'/api/v1/work/{self.work.pk}'
        request_url = api + '/minutes/review-request'
        self.client.force_login(self.actor)
        panel = self.read_api(api + '/minutes')
        self.assertEqual(panel['document']['version_id'], draft.version_id)
        self.assertTrue(panel['document']['can_request_review'])
        self.assertFalse(panel['review']['can_review'])
        self.assertEqual(panel['review']['verdicts'], [])
        command = {'expected_revision': panel['expected_revision'], 'case_revision': panel['case_revision'],
                   'version_id': draft.version_id}
        for invalid in ({'version_id': ''}, {'version_id': draft.version_id + 1},
                        {'expected_revision': 0}, {'case_revision': 0}, {'version_id': [draft.version_id] * 2}):
            self.post_api(request_url, command | invalid, 422)
            self.assertFalse(HumanTask.objects.filter(version=draft.version).exists())

        reader = get_user_model().objects.create_user('minutes-draft-read-only')
        for action in ('case.read', 'factory.read', 'meeting.read'):
            Grant.objects.create(case=self.case, user=reader, action=action)
        self.client.force_login(reader)
        self.assertIsNone(self.read_api(api + '/minutes')['document'])
        self.post_api(request_url, command, 403)
        self.assertFalse(HumanTask.objects.filter(version=draft.version).exists())

        self.client.force_login(self.actor)
        # Only the request tolerates background bookkeeping drift. The exact draft is still mandatory.
        self.post_api(request_url, command | {'expected_revision': 1, 'case_revision': 1})
        task = HumanTask.objects.get(version=draft.version)
        self.assertEqual((task.status, task.created_by), ('open', self.actor))
        self.assertFalse(Publication.objects.exists())
        progress.refresh_from_db()
        self.assertLessEqual(progress.available_at, timezone.now())
        self.assertFalse(self.read_api(api + '/minutes')['document']['can_request_review'])
        # The documents page does not open minutes, so the review alert opens the minutes work.
        self.assertEqual([row['url'] for row in alerts.items(self.actor) if row['target_kind'] == 'eligible_document_review'],
                         [f'/work/{self.work.pk}'])
        duplicate = self.post_api(request_url, command | {'case_revision': rev(self.case)}, 422)
        self.assertIn('Review was already requested', duplicate['message'])
        self.assertEqual(HumanTask.objects.filter(version=draft.version).count(), 1)
        drain_to('waiting')
        self.work.refresh_from_db()
        approve = {'kind': 'document', 'expected_revision': self.work.revision, 'case_revision': rev(self.case),
                   'version_id': draft.version_id, 'verdict': 'approve', 'note': 'Reviewed this exact client draft.'}
        for action in ('document.read', 'document.review_controlled'):
            Grant.objects.create(case=self.case, user=reader, action=action)
        self.client.force_login(reader)
        panel = self.read_api(api + '/minutes')
        self.assertEqual(panel['document']['version_id'], draft.version_id)
        self.assertFalse(panel['review']['can_review'])
        self.assertEqual(panel['review']['verdicts'], [])
        self.post_api(api + '/reviews', approve, 403)
        self.assertFalse(draft.version.reviews.exists())

        self.client.force_login(self.actor)
        self.post_api(api + '/reviews', approve | {'case_revision': approve['case_revision'] - 1}, 409)
        self.post_api(api + '/reviews', approve | {'expected_revision': self.work.revision - 1}, 422)
        self.assertFalse(draft.version.reviews.exists())
        reviewed = self.post_api(api + '/reviews', approve)
        self.assertEqual(reviewed['review_id'], draft.version.reviews.get().pk)
        progress.refresh_from_db()
        self.assertLessEqual(progress.available_at, timezone.now())
        drain_to('finished')
        self.work.refresh_from_db()
        self.assertEqual(self.work.status, 'verified', self.work.finding)
        self.assertEqual(Publication.objects.get().version_id, draft.version_id)
        self.assertEqual(PublicationReceipt.objects.count(), 1)
    def test_duplicate_intake_and_human_capture_without_execution_policy(self):
        self.start();self.assertEqual(flow.start(self.actor,self.case.pk,'MINUTES-1','FORMAL-1',self.data,1).pk,self.work.pk)
        bad=dict(self.data,audience='client',publish=True)
        with self.assertRaises(ValidationError):flow.start(self.actor,self.case.pk,'MINUTES-1','FORMAL-1',bad,rev(self.case))
        transition(self.actor,self.policy.pk,'revoked');self.confirm();self.advance();self.assertEqual(self.work.status,'configuration_needed');self.assertTrue(Meeting.objects.filter(reference='FORMAL-1').exists())

    def test_start_upload_connects_exact_notes_and_original_source_authority(self):
        self.client.force_login(self.actor)
        api = f'/api/v1/projects/{self.case.pk}/minutes/intake'
        upload_command = {'idempotency_key': 'sample-notes-upload', 'case_revision': rev(self.case),
                          'audience': 'internal', 'template_id': self.template.pk, 'background': 'false'}
        raw = b'Confirm the current delivery plan.\nInvestigate the dependency before the next review.'

        def notes():
            return SimpleUploadedFile('sample-meeting-notes.txt', raw, 'text/plain')

        with patch('adapters.case_uploads.put') as store:
            missing = self.client.post(api, upload_command)
            self.assertEqual(missing.status_code, 422, missing.content)
            self.assertIn('notes_file', {f['name'] for f in missing.json()['fields']})
            rejected = self.client.post(api, {**upload_command, 'evidence_id': self.notes.pk, 'notes_file': notes()})
            self.assertEqual(rejected.status_code, 422, rejected.content)
            self.assertIn('evidence_id', {f['name'] for f in rejected.json()['fields']})
            self.assertFalse(CaseUpload.objects.exists())
            store.assert_not_called()
            accepted = self.client.post(api, {**upload_command, 'notes_file': notes()})
            self.assertEqual(accepted.status_code, 200, accepted.content)
            self.work = FactoryWork.objects.get(key='sample-notes-upload')
            self.assertEqual(accepted.json()['work_id'], self.work.pk)
            upload = CaseUpload.objects.get(case=self.case, actor=self.actor)
            selection, evidence, _ = flow.source(self.work, self.actor)
            self.assertEqual((selection['evidence_id'], evidence.body), (evidence.pk, raw.decode()))
            self.assertTrue(Audit.objects.filter(case=self.case, action=flow.UPLOADED_NOTES_AUDIT,
                                                data__upload=upload.pk, data__file_sha256=upload.sha256).exists())
            panel = self.read_api(f'/api/v1/work/{self.work.pk}/minutes')
            self.assertEqual((panel['notes']['source'], panel['notes']['filename']), ('upload', upload.name))
            # A second new-meeting request derives a different reference and points back to the existing work.
            repeat = self.client.post(api, {**upload_command, 'notes_file': notes()})
            self.assertEqual(repeat.status_code, 409, repeat.content)
            self.assertEqual(repeat.json()['next'], {'action': 'open_work', 'work_id': self.work.pk})
            same = flow.start_uploaded(self.actor, self.case.pk, self.work.key, self.work.request['reference'],
                                       dict(self.data, evidence_id=None), upload_command['case_revision'], notes())
            self.assertEqual(same.pk, self.work.pk)
            self.assertEqual(FactoryWork.objects.filter(case=self.case, definition=flow.DEFINITION).count(), 1)
            store.assert_called_once_with(upload.key, raw)
        self.advance()
        self.assertIsNotNone(flow.extraction(self.work), self.work.finding)
        self.assertFalse(Meeting.objects.filter(reference__startswith='MTG-').exists())
        Grant.objects.filter(case=self.case, user=self.actor, action='evidence.add').update(active=False)
        with self.assertRaises(PermissionDenied):
            flow.source(self.work, self.actor)
        self.assertEqual(self.client.get(f'/api/v1/work/{self.work.pk}/minutes').status_code, 403)

    def test_scoped_source_denial_and_hostile_attribution_do_not_create_meeting(self):
        self.start();self.advance();fields=self.fields();fields['decisions'][0]['evidence_id']=self.owner.pk
        with self.assertRaises(ValidationError):self.confirm(fields=fields)
        self.assertFalse(Meeting.objects.filter(reference='FORMAL-1').exists())
        other=get_user_model().objects.create_user('ungranted-person');fields=self.fields();fields['actions'][0]['owner_id']=other.pk
        with self.assertRaises(ValidationError):self.confirm(fields=fields)
        Grant.objects.filter(case=self.case,user=self.actor,action='meeting.read').update(active=False)
        with self.assertRaises(PermissionDenied):flow.source(self.work,self.actor)
        with self.assertRaises(PermissionDenied):self.confirm()
    def test_forbidden_source_kind_and_no_implicit_external_choice(self):
        bad=dict(self.data,evidence_id=self.owner.pk)
        with self.assertRaises(ValidationError):flow.start(self.actor,self.case.pk,'bad','bad',bad,rev(self.case))
        bad=dict(self.data,audience='client')
        with self.assertRaises(ValidationError):flow.start(self.actor,self.case.pk,'bad','bad',bad,rev(self.case))
    def test_external_exact_quality_review_all_recipients_and_receipts(self):
        from adapters.publications import InternalPublicationAdapter

        class RefusedDelivery(InternalPublicationAdapter):
            def deliver(self, *args):
                raise ValueError('Synthetic delivery refusal')

        second=get_user_model().objects.create_user('second-recipient');Grant.objects.create(case=self.case,user=second,action='document.receive:client')
        refs=[]
        for u in [self.recipient,second]:refs.append(register_reference(self.actor,self.case.pk,'client:'+str(u.pk),'schema:psl/document-recipient/v1',{'audience':'client','user_id':u.pk},self.owner.pk).ref)
        activate(self.actor,self.case,'D11.recipient_grant_refs',refs,self.owner)
        self.client.force_login(self.actor)
        started = self.client.post('/api/v1/work', {
            'line': flow.DEFINITION, 'case_id': str(self.case.pk), 'case_revision': rev(self.case),
            'idempotency_key': 'MINUTES-1', 'background': False,
            'intake': {'data': {**self.data, 'audience': 'client', 'publish': True}},
        }, content_type='application/json')
        self.assertEqual(started.status_code, 200, started.content)
        self.work = FactoryWork.objects.get(pk=started.json()['work_id'])
        self.assertEqual(self.work.request['reference'], 'MTG-001')
        api = f'/api/v1/work/{self.work.pk}'
        self.advance()
        panel = self.client.get(api + '/minutes').json()
        self.assertTrue(panel['can_confirm'])
        options = self.client.get(api + '/minutes/action-options')
        self.assertEqual(options.status_code, 200, options.content)
        self.assertEqual({row['evidence_id'] for row in panel['suggestions']}, {self.notes.pk})
        confirmed = self.client.post(api + '/minutes/confirmation', {
            **{key: panel[key] for key in ('case_revision', 'expected_revision', 'extraction_id')},
            'minutes': self.fields(),
        }, content_type='application/json')
        self.assertEqual(confirmed.status_code, 200, confirmed.content)
        self.advance();b=flow.document(self.work)
        self.assertIsNotNone(b,self.work.finding);self.assertNotEqual(self.work.status,'verified');self.assertFalse(Publication.objects.exists());self.assertFalse(HumanTask.objects.filter(version=b.version).exists())
        panel = self.client.get(api + '/minutes').json()
        self.assertTrue(panel['document']['can_request_review'])
        self.assertFalse(panel['can_confirm'])
        review_requested = self.client.post(api + '/minutes/review-request', {
            **{key: panel[key] for key in ('case_revision', 'expected_revision')}, 'version_id': b.version_id,
        }, content_type='application/json')
        self.assertEqual(review_requested.status_code, 200, review_requested.content)
        self.assertTrue(HumanTask.objects.filter(version=b.version,status='open').exists())
        self.assertIn('approve', self.read_api(api + '/minutes')['review']['verdicts'])
        self.work.refresh_from_db()
        reviewed = self.client.post(api + '/reviews', {'kind': 'document', 'version_id': b.version_id,
            'expected_revision': self.work.revision, 'case_revision': rev(self.case), 'verdict': 'approve',
            'note': 'Checked exact outward minutes and recipients'}, content_type='application/json')
        self.assertEqual(reviewed.status_code, 200, reviewed.content)
        approved = self.read_api(api + '/minutes')['review']
        self.assertFalse(approved['can_review'])
        self.assertEqual(approved['history'][-1]['id'], reviewed.json()['review_id'])
        factory.run_until_wait(self.work.pk, adapter=RefusedDelivery())
        panel = self.client.get(api + '/minutes').json()
        self.assertEqual(panel['delivery']['state'], 'held', panel)
        original_job = panel['delivery']['job_id']
        retried = self.client.post(api + '/minutes/delivery', {
            **{key: panel[key] for key in ('case_revision', 'expected_revision')},
            'job_id': original_job, 'action': 'retry', 'reason': 'Synthetic recipient channel recovered',
        }, content_type='application/json')
        self.assertEqual(retried.status_code, 200, retried.content)
        self.advance();self.assertEqual(self.work.status,'verified',self.work.finding)
        proof=flow.verify(self.work,self.actor);self.assertEqual(len(proof['receipt_ids']),2);self.assertEqual(Publication.objects.get().factory_source_id,self.work.source_head_id);self.assertEqual(ActionItem.objects.get().current.status,'open')
        recipients = flow.delivery_readback(self.work, self.actor)
        self.assertEqual({row['receipt'].pk for row in recipients}, set(proof['receipt_ids']))
        panel = self.read_api(api + '/minutes')
        delivered = panel['delivery']['recipients']
        self.assertEqual({row['name'] for row in delivered}, {self.recipient.username, second.username})
        self.assertTrue(all(row['status'] == 'Delivered' and row['recorded_at'] for row in delivered))
        self.assertEqual(panel['delivery']['job_id'], original_job)
        self.assertEqual({row['receipt_id'] for row in panel['delivery']['recipients']}, set(proof['receipt_ids']))
        refused = self.client.post(api + '/minutes/delivery', {
            **{key: panel[key] for key in ('case_revision', 'expected_revision')},
            'job_id': panel['delivery']['job_id'], 'action': 'retry', 'reason': 'Already received by both recipients',
        }, content_type='application/json')
        self.assertEqual(refused.status_code, 422, refused.content)
        self.assertEqual(Publication.objects.count(), 1)
        Grant.objects.filter(case=self.case,user=self.actor,action='document.read').update(active=False)
        self.assertEqual(flow.delivery_readback(self.work, self.actor), [])
        restricted = self.read_api(api + '/minutes')
        self.assertIsNone(restricted['delivery'])
        self.assertIsNone(restricted['document'])

    def test_source_correction_preserves_old_minutes_budget_and_action_history(self):
        self.start();self.confirm();self.advance();before=self.work.budget_used;old=flow.document(self.work);item=ActionItem.objects.get()
        change_action(self.actor,self.case.pk,item.pk,'start',self.notes.pk,'Owner begins work',rev(self.case),1)
        self.data['meeting_version_id']=old.meeting.current_id
        flow.correct(self.actor,self.work.pk,self.work.revision,rev(self.case),self.data,'Rebuild the changed native action snapshot');self.work.refresh_from_db();fields=self.fields();fields['actions']=[];fields['existing_action_ids']=[item.pk]
        self.confirm(fields=fields);self.advance();new=flow.document(self.work)
        self.assertEqual(self.work.status, 'verified', self.work.finding)
        self.assertNotEqual(new.version_id, old.version_id)
        self.assertEqual(new.version.document_id, old.version.document_id)
        self.assertGreater(self.work.budget_used, before)
        self.assertEqual(ActionItem.objects.count(), 1)
        self.assertEqual(new.meeting_id, old.meeting_id)
        self.assertEqual(MeetingVersion.objects.filter(meeting_id=old.meeting_id).count(), 2)
    def test_cancel_restart_retains_spent_allowance_and_extraction(self):
        self.start();self.advance();before=self.work.budget_used;r=flow.extraction(self.work)
        factory.manage(self.actor,self.work.pk,self.work.revision,'cancel');factory.run_once(self.work.pk);self.work.refresh_from_db();self.assertEqual(self.work.status,'cancelled')
        flow.restart(self.actor,self.work.pk,self.work.revision,rev(self.case),'Resume the same authorized meeting record');self.work.refresh_from_db();self.assertEqual(self.work.budget_used,before);self.assertEqual(flow.extraction(self.work).pk,r.pk);self.confirm();self.advance();self.assertEqual(self.work.status,'verified',self.work.finding)
    def test_database_rejects_success_without_native_current_confirmation_and_output(self):
        self.start()
        with self.assertRaises(DatabaseError),transaction.atomic():FactoryWork.objects.filter(pk=self.work.pk).update(status='verified')
    def test_missing_provider_holds_only_agent_extraction_and_human_capture_remains(self):
        value=dict(self.value,extraction_provider=None,executor_id=None)
        p=draft_operator_policy(self.actor,self.case.pk,'OPS.factory_minutes_execution',value,self.owner.pk,timezone.now()-timedelta(seconds=1));transition(self.actor,p.pk,'validated');transition(self.actor,p.pk,'active')
        self.start();self.advance();self.assertIsNone(flow.extraction(self.work));self.confirm();self.advance();self.assertEqual(self.work.status,'verified',self.work.finding)

    def test_unknown_original_receipt_lookup_never_resends_and_correction_waits(self):
        from adapters.publications import InternalPublicationAdapter,PublicationTimeoutAfterAccept
        class LostBeforeAccept(InternalPublicationAdapter):
            sends=0;lookups=0
            def lookup(self,p):self.lookups+=1;return None
            def deliver(self,j,f):self.sends+=1;raise TimeoutError('Synthetic lost outcome')
        self.start(True);self.confirm();self.advance();b=flow.document(self.work);self.request_outward_review()
        review_version(self.actor,self.case.pk,b.version_id,'approve','Exact outward quality review',rev(self.case))
        adapter=LostBeforeAccept();factory.run_until_wait(self.work.pk,adapter=adapter);self.work.refresh_from_db()
        self.assertEqual(self.work.status,'waiting_effect',self.work.finding);self.assertEqual(adapter.sends,1)
        before=self.work.budget_used;count=FactoryAttempt.objects.filter(activity__work=self.work).count()
        with self.assertRaises(ValidationError):flow.correct(self.actor,self.work.pk,self.work.revision,rev(self.case),self.data,'Must resolve the original outcome')
        flow.reconcile(self.actor,self.work.pk,self.work.revision,adapter);self.work.refresh_from_db();self.assertEqual(adapter.sends,1);self.assertEqual(self.work.budget_used,before);self.assertEqual(FactoryAttempt.objects.filter(activity__work=self.work).count(),count);self.assertEqual(self.work.status,'waiting_effect')
    def test_lost_response_after_accept_recovers_exact_receipt_without_duplicate(self):
        from adapters.publications import PublicationTimeoutAfterAccept
        self.start(True);self.confirm();self.advance();b=flow.document(self.work);self.request_outward_review()
        review_version(self.actor,self.case.pk,b.version_id,'approve','Checked exact output',rev(self.case))
        factory.run_until_wait(self.work.pk,adapter=PublicationTimeoutAfterAccept());self.work.refresh_from_db()
        self.assertEqual(self.work.status,'verified',self.work.finding);self.assertEqual(PublicationReceipt.objects.count(),1);self.assertEqual(Publication.objects.count(),1)
    def test_returned_minutes_get_new_version_new_confirmation_and_review(self):
        self.start(True);self.confirm();self.advance();old=flow.document(self.work);item=ActionItem.objects.get()
        legacy_task = request_review(self.actor, self.case.pk, old.version_id, rev(self.case))
        self.client.force_login(self.actor)
        api = f'/api/v1/work/{self.work.pk}'
        command = {'kind': 'document', 'expected_revision': self.work.revision, 'case_revision': rev(self.case),
                   'version_id': old.version_id, 'verdict': 'return', 'note': 'Correct attribution before outward distribution'}
        decision = self.read_api(api + '/minutes')
        self.assertFalse(decision['document']['can_request_review'])
        self.assertEqual(decision['review']['verdicts'], ['approve'])
        refused = self.post_api(api + '/reviews', command, 422)
        self.assertIn('D05.decision_action_matrix', refused['message'])
        self.assertFalse(old.version.reviews.exists())
        self.assertFalse(Publication.objects.exists())

        artifact(self.actor, self.case, 'D05.decision_action_matrix', 'schema:psl/decision-actions/v1',
                 {'rules': [{'role': 'PMO Lead', 'actions': ['return']}]}, self.owner)
        command['case_revision'] = rev(self.case)
        self.assertIn('return', self.read_api(api + '/minutes')['review']['verdicts'])
        returned = self.post_api(api + '/reviews', command)
        self.assertEqual(returned['review_id'], old.version.reviews.get().pk)
        self.assertEqual(old.version.reviews.get().verdict, 'return')
        legacy_task.refresh_from_db()
        self.assertEqual(legacy_task.status, 'returned')
        # A return sends the work back to the PM while preserving earlier commitments.
        self.work.refresh_from_db()
        correction = self.read_api(api + '/minutes')
        self.assertEqual(correction['review']['verdicts'], [])
        self.assertEqual(correction['predecessor_id'], old.meeting.current_id)
        self.assertEqual(correction['returned']['note'], command['note'])
        self.assertTrue(correction['can_confirm'])
        self.assertIsNone(correction['document'])
        options = self.read_api(api + '/minutes/action-options')
        self.assertEqual(options['linked_action_ids'], [item.pk])
        before=MeetingVersion.objects.filter(meeting__reference='FORMAL-1').count()
        with self.assertRaisesRegex(ValidationError,'Retain existing action ID'):self.confirm()
        self.assertEqual(MeetingVersion.objects.filter(meeting__reference='FORMAL-1').count(),before);self.assertEqual(ActionItem.objects.count(),1)
        fields=self.fields();fields['summary']='Corrected attribution after participant review.';fields['actions']=[];fields['existing_action_ids']=[item.pk]
        self.confirm(fields=fields);self.advance();new=flow.document(self.work)
        self.assertNotEqual(new.version_id,old.version_id);self.assertFalse(new.version.reviews.exists());self.assertFalse(Publication.objects.exists());self.assertEqual(ActionItem.objects.count(),1)
        self.assertFalse(HumanTask.objects.filter(version=new.version).exists())
        revised = self.read_api(api + '/minutes')
        self.assertTrue(revised['document']['can_request_review'])
        self.assertEqual(revised['document']['version_id'], new.version_id)
        self.assertEqual(revised['review']['history'][0]['id'], returned['review_id'])

    def test_http_intake_confirmation_and_closed_commands(self):
        self.client.force_login(self.actor)
        line = next(row for row in self.read_api('/api/v1/lines')['items'] if row['key'] == flow.DEFINITION)
        self.assertTrue(line['can_submit_via_api'])
        sources = self.read_api(f'/api/v1/projects/{self.case.pk}/intake-sources',
                                line=flow.DEFINITION, field='data.evidence_id')
        self.assertIn(self.notes.pk, {item['id'] for item in sources['items']})
        started = self.post_api(line['submit_url'], {
            'line': flow.DEFINITION, 'case_id': str(self.case.pk), 'case_revision': sources['case_revision'],
            'idempotency_key': 'HTTP-1', 'reference': 'HTTP-MEETING', 'background': True, 'intake': {'data': self.data},
        })
        self.work = FactoryWork.objects.get(pk=started['work_id'])
        self.assertEqual(self.work.request['reference'], 'HTTP-MEETING')
        self.assertEqual(started['background'], 'queued')
        self.assertEqual(self.work.background_progress.status, 'queued')
        url = f'/api/v1/work/{self.work.pk}/minutes'
        panel = self.read_api(url)
        self.assertTrue(panel['can_confirm'])
        fields = self.fields()
        fields.update(purpose='Human-confirmed plan', summary='Actual meeting summary', note='Human checked actual attribution')
        fields['decisions'][0]['text'] = 'Confirm the plan'
        fields['actions'][0].update(description='Investigate dependency', reason='Actual human commitment')
        command = {key: panel[key] for key in ('expected_revision', 'case_revision', 'extraction_id')}
        command['minutes'] = fields
        rejected = self.post_api(url + '/confirmation', command | {'inject_owner': self.actor.pk}, 422)
        self.assertEqual(rejected['code'], 'invalid_input')
        self.assertFalse(ActionItem.objects.exists())
        self.post_api(url + '/confirmation', command)
        self.advance()
        self.assertEqual(self.work.status, 'verified', self.work.finding)
        self.assertEqual(self.read_api(url)['meeting']['summary'], fields['summary'])
        before = self.rows()
        self.post_api(url + '/confirmation', command | {'inject_owner': self.actor.pk}, 422)
        self.post_api(url + '/confirmation', command, 409)
        self.assertEqual(ActionItem.objects.count(), 1)
        self.assertEqual(self.rows(), before)

    def test_current_owner_grant_and_stale_human_commands(self):
        self.start();old=self.work.revision;self.advance()
        with self.assertRaises(ValidationError):flow.confirm(self.actor,self.work.pk,old,rev(self.case),self.fields(),None)
        self.confirm();item=ActionItem.objects.get();other=get_user_model().objects.create_user('replacement-action-owner')
        for action in ['action.own','action.work']:Grant.objects.create(case=self.case,user=other,action=action)
        change_action(self.actor,self.case.pk,item.pk,'assign',self.notes.pk,'Explicit reassignment',rev(self.case),1,other.pk,None)
        with self.assertRaises(PermissionDenied):change_action(self.actor,self.case.pk,item.pk,'complete',self.notes.pk,'Former owner cannot finish',rev(self.case),2)
        state=change_action(other,self.case.pk,item.pk,'start',self.notes.pk,'Current owner begins',rev(self.case),2);self.assertEqual(state.status,'in_progress')

    def test_published_receipts_do_not_hide_revoked_reviewer_or_recipient_grants(self):
        self.start(True);self.confirm();self.advance();b=flow.document(self.work);self.request_outward_review()
        review_version(self.actor,self.case.pk,b.version_id,'approve','Exact current authority',rev(self.case));self.advance();self.assertEqual(self.work.status,'verified',self.work.finding)
        Grant.objects.filter(case=self.case,user=self.recipient,action='document.receive:client').update(active=False)
        with self.assertRaises(PermissionDenied):flow.verify(self.work,self.actor)
        with self.assertRaises(DatabaseError),transaction.atomic():FactoryWork.objects.filter(pk=self.work.pk).update(status='verified')
    def test_newer_native_document_supersedes_old_factory_snapshot(self):
        from apps.pmo.reporting import draft_minutes
        self.start();self.confirm();self.advance();b=flow.document(self.work)
        draft_minutes(self.actor,self.case.pk,b.meeting_id,self.template.pk,'internal',rev(self.case))
        with self.assertRaises(ValidationError):flow.verify(self.work,self.actor)
        with self.assertRaises(DatabaseError),transaction.atomic():FactoryWork.objects.filter(pk=self.work.pk).update(status='verified')

    def test_existing_meeting_reference_requires_explicit_current_version_intent(self):
        with self.assertRaisesRegex(ValidationError,'explicitly select'):
            flow.start(self.actor,self.case.pk,'EXISTING-1','STATUS-001',self.data,rev(self.case))
        self.assertEqual(MeetingVersion.objects.filter(meeting=self.previous.meeting).count(),1)
        self.data['meeting_version_id']=self.previous.pk
        with self.assertRaisesRegex(ValidationError,'does not match'):
            flow.start(self.actor,self.case.pk,'MISMATCH-1','DIFFERENT',self.data,rev(self.case))
        self.work=flow.start(self.actor,self.case.pk,'EXISTING-1','STATUS-001',self.data,rev(self.case));self.confirm();self.advance()
        self.assertEqual(self.work.status,'verified',self.work.finding);self.assertEqual(MeetingVersion.objects.filter(meeting=self.previous.meeting).count(),2)
    def test_existing_meeting_changes_before_confirmation_require_fresh_intent(self):
        self.data['meeting_version_id']=self.previous.pk
        self.work=flow.start(self.actor,self.case.pk,'EXISTING-1','STATUS-001',self.data,rev(self.case))
        v=record_meeting(self.actor,self.case.pk,'STATUS-001','status',timezone.now(),'Newer native correction','Corrected by a human',[],[],self.notes.pk,rev(self.case),self.previous.meeting_id)
        with self.assertRaisesRegex(ValidationError,'STALE_VERSION'):self.confirm()
        self.data['meeting_version_id']=v.pk
        flow.correct(self.actor,self.work.pk,self.work.revision,rev(self.case),self.data,'Select the current explicitly corrected meeting');self.work.refresh_from_db();self.confirm();self.advance();self.assertEqual(self.work.status,'verified',self.work.finding)
    def test_native_meeting_created_after_new_intake_cannot_be_silently_overwritten(self):
        self.start()
        v=record_meeting(self.actor,self.case.pk,'FORMAL-1','status',timezone.now(),'Independent native meeting','Do not overwrite without selected revision',[],[],self.notes.pk,rev(self.case))
        with self.assertRaisesRegex(ValidationError,'explicitly select'):self.confirm()
        self.assertEqual(Meeting.objects.get(reference='FORMAL-1').current_id,v.pk);self.assertFalse(ActionItem.objects.exists())
    def test_cross_project_meeting_version_selection_is_denied(self):
        from apps.core.models import Case
        other=Case.objects.create(tenant='other-test-tenant',kind='project',title='Unrelated project',synthetic=True)
        for g in Grant.objects.filter(case=self.case,user=self.actor):Grant.objects.create(case=other,user=self.actor,action=g.action)
        notes=add_evidence(self.actor,other.pk,'meeting_notes','Other project note','synthetic:other')
        v=record_meeting(self.actor,other.pk,'OTHER','status',timezone.now(),'Other','Other',[],[],notes.pk,rev(other))
        self.data['meeting_version_id']=v.pk
        with self.assertRaisesRegex(ValidationError,'from this project'):self.start()

    def test_operational_shaped_human_capture_has_no_synthetic_provider_fallback(self):
        from apps.core.models import Case
        from apps.documents.controlled import register_template
        from apps.agents.meetings import suggest_commitments
        original=self.case
        operational=Case.objects.create(tenant='local-operational-shaped-fixture',title='Local fixture without provider',kind='project',synthetic=False)
        for g in Grant.objects.filter(case=original,user=self.actor):Grant.objects.create(case=operational,user=self.actor,action=g.action)
        proof=add_evidence(self.actor,operational.pk,'policy_decision','Local test template only; no actual operational policy activation','fixture:local')
        template=register_template(self.actor,operational.pk,'Local fixture minutes',self.template.definition,proof.pk,rev(operational))
        notes=add_evidence(self.actor,operational.pk,'meeting_notes','Confirm the current delivery plan.\nInvestigate the dependency before the next review.','fixture:local-notes')
        self.case=operational;self.notes=notes;self.template=template;self.data.update(evidence_id=notes.pk,template_id=template.pk)
        self.start();self.confirm();self.advance();self.assertEqual(self.work.status,'configuration_needed')
        self.assertTrue(Meeting.objects.filter(case=operational,reference='FORMAL-1').exists())
        with self.assertRaisesRegex(ValidationError,'approved real provider'):suggest_commitments(self.actor,operational.pk,notes.pk,rev(operational))
        self.assertIsNone(flow.extraction(self.work))

    def native_ready_publication(self):
        from apps.documents.controlled import reserve_publication
        self.start(True);self.confirm();self.advance();binding=flow.document(self.work);self.request_outward_review()
        review_version(self.actor,self.case.pk,binding.version_id,'approve','Exact outward minutes review',rev(self.case))
        return reserve_publication(self.actor,self.case.pk,binding.version_id,rev(self.case),factory_work_id=self.work.pk)
    def test_native_worker_unknown_and_expired_lease_remain_receipt_only(self):
        from adapters.publications import InternalPublicationAdapter
        from apps.documents.delivery import run_publication_once
        class Counter(InternalPublicationAdapter):
            calls=0
            def deliver(self,*args):self.calls+=1;return super().deliver(*args)
        p=self.native_ready_publication();spent=self.work.budget_used
        for status in ['unknown','leased']:
            PublicationJob.objects.filter(publication=p).update(status=status,lease_until=timezone.now()-timedelta(seconds=1))
            adapter=Counter();self.assertTrue(run_publication_once(adapter,job_id=p.job.pk));self.assertEqual(adapter.calls,0)
            self.assertEqual(PublicationJob.objects.get(publication=p).status,'unknown');self.assertFalse(PublicationReceipt.objects.exists())
        self.work.refresh_from_db();self.assertEqual(self.work.budget_used,spent)
    def test_native_operator_cannot_cancel_or_retry_uncertain_minutes(self):
        from apps.documents.delivery import operate_publication
        p=self.native_ready_publication();PublicationJob.objects.filter(publication=p).update(status='unknown')
        for action in ['cancel','retry']:
            with self.assertRaisesRegex(ValidationError,'receipt-only'):operate_publication(self.actor,self.case.pk,p.job.pk,action,'Keep original unresolved minutes',rev(self.case))
        self.assertEqual(PublicationJob.objects.get(publication=p).status,'unknown')
    def test_native_lookup_failure_cannot_create_safe_to_retry_minutes(self):
        from adapters.publications import InternalPublicationAdapter
        from apps.documents.delivery import run_publication_once,operate_publication
        class FailedLookup(InternalPublicationAdapter):
            def lookup(self,p):raise ValidationError('Synthetic inconclusive receipt lookup')
            def deliver(self,*args):raise AssertionError('Never deliver after an inconclusive receipt lookup')
        p=self.native_ready_publication();PublicationJob.objects.filter(publication=p).update(status='unknown')
        run_publication_once(FailedLookup(),job_id=p.job.pk);job=PublicationJob.objects.get(publication=p);self.assertEqual(job.status,'unknown')
        with self.assertRaisesRegex(ValidationError,'receipt-only'):operate_publication(self.actor,self.case.pk,job.pk,'cancel','Inconclusive lookup is not confirmed absence',rev(self.case))
        self.assertFalse(PublicationReceipt.objects.exists())
    def test_legacy_unbound_minutes_keep_native_idempotent_recovery(self):
        from apps.pmo.reporting import draft_minutes
        from apps.documents.controlled import request_review,reserve_publication
        from apps.documents.delivery import run_publication_once
        from adapters.publications import InternalPublicationAdapter
        class Counter(InternalPublicationAdapter):
            calls=0
            def deliver(self,*args):self.calls+=1;return super().deliver(*args)
        b=draft_minutes(self.actor,self.case.pk,self.previous.meeting_id,self.template.pk,'client',rev(self.case))
        request_review(self.actor,self.case.pk,b.version_id,rev(self.case));review_version(self.actor,self.case.pk,b.version_id,'approve','Legacy native exact outward review',rev(self.case))
        p=reserve_publication(self.actor,self.case.pk,b.version_id,rev(self.case));PublicationJob.objects.filter(publication=p).update(status='unknown')
        adapter=Counter();run_publication_once(adapter,job_id=p.job.pk);self.assertEqual(adapter.calls,1);self.assertEqual(PublicationReceipt.objects.filter(publication=p).count(),1)

from django.test import TransactionTestCase
from django.db import close_old_connections
from concurrent.futures import ThreadPoolExecutor
import subprocess,sys

class FactoryMinutesDurabilityTests(TransactionTestCase):
    setUp=FactoryMinutesTests.setUp
    start=FactoryMinutesTests.start
    fields=FactoryMinutesTests.fields
    confirm=FactoryMinutesTests.confirm
    def worker(self):
        environment=worker_test_environment(connection)
        command='from apps.workflows.factory import run_until_wait; run_until_wait('+str(self.work.pk)+')'
        result=subprocess.run([sys.executable,'manage.py','shell','-c',command],env=environment,capture_output=True,text=True,timeout=120)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.work.refresh_from_db();self.case.refresh_from_db()
    def test_two_fresh_worker_processes_retain_extraction_and_shared_history(self):
        self.start();self.worker();extraction=flow.extraction(self.work);spent=self.work.budget_used
        attempts=list(FactoryAttempt.objects.filter(activity__work=self.work).values_list('pk',flat=True))
        self.assertIsNotNone(extraction,self.work.finding);self.confirm();self.worker()
        self.assertEqual(self.work.status,'verified',self.work.finding);self.assertEqual(flow.extraction(self.work).pk,extraction.pk)
        self.assertGreater(self.work.budget_used,spent);self.assertEqual(FactoryAttempt.objects.filter(pk__in=attempts).count(),len(attempts));self.assertEqual(ActionItem.objects.count(),1)
    def test_two_connections_reconcile_one_intake_and_one_private_source(self):
        actor_id=self.actor.pk;case_id=self.case.pk;expected=rev(self.case);data=dict(self.data)
        def submit():
            close_old_connections()
            try:return flow.start(get_user_model().objects.get(pk=actor_id),case_id,'CONCURRENT-1','CONCURRENT-MEETING',data,expected).pk
            finally:close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as pool:ids=list(pool.map(lambda _:submit(),range(2)))
        self.assertEqual(ids[0],ids[1]);self.assertEqual(FactoryWork.objects.count(),1)
        from apps.core.models import Evidence
        self.assertEqual(Evidence.objects.filter(case=self.case,kind=flow.KIND).count(),1)
