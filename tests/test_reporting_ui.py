"""Weekly reporting API precision, scoped queues and native decision authority."""
from datetime import datetime, timedelta
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.utils import timezone
from apps.identity.models import Grant
from apps.policy.services import active_component, reference_values, transition
from apps.policy.role_assignments import draft as draft_roles
from apps.workflows import factory_reporting as reporting
from apps.workflows.factory_views import presentation
from apps.workflows.models import FactoryWork
from apps.documents.models import Version, ControlledReview, Publication, PublicationReceipt
from tests import test_factory_reporting as base
from tests.helpers import rev
from tests.document_helpers import artifact


class ReportingUIRegressionTests(TestCase):
    attach_weekly_plan = base.FactoryReportingTests.attach_weekly_plan
    verified_weekly_token = base.FactoryReportingTests.verified_weekly_token
    configure=base.FactoryReportingTests.configure
    start_work=base.FactoryReportingTests.start_work
    advance=base.FactoryReportingTests.advance
    finish=base.FactoryReportingTests.finish

    def setUp(self):
        base.FactoryReportingTests.setUp(self)
        plan, body = self.attach_weekly_plan(b'Weekly reporting cadence agreed. Deliverables and dependencies are unspecified.')
        self.weekly_test_objects = {plan.key: body}
        self.lead=self.reader('report-pmo-lead','document.review_controlled')
        self.viewer=self.reader('report-grant-only-reviewer','document.review_controlled')
        assignments=reference_values(active_component('D05.role_principal_assignments',self.case))
        assignments=[dict(x,user_id=self.lead.pk) if x['role']=='PMO Lead' else x for x in assignments]
        cfg=draft_roles(self.actor,self.case.pk,assignments,self.owner.pk,timezone.now())
        transition(self.actor,cfg.pk,'validated');transition(self.actor,cfg.pk,'active')
        Grant.objects.get_or_create(user=self.preparer,case=self.case,action='factory.read')
        artifact(self.actor,self.case,'D05.decision_action_matrix','schema:psl/decision-actions/v1',
                 {'rules':[{'role':'PMO Lead','actions':['return']}]},self.owner)

    def reader(self,name,*extra):
        user=get_user_model().objects.create_user(name)
        for action in ['case.read','factory.read','report.read','meeting.read','issue.read','change.read',*extra]:
            Grant.objects.create(user=user,case=self.case,action=action)
        return user

    def review(self,verdict='approve'):
        token = self.verified_weekly_token() if verdict == 'approve' else None
        if token:
            Grant.objects.get_or_create(user=self.lead, case=self.case, action='planning.read')
        self.work.refresh_from_db();v=reporting.document(self.work)
        reporting.review(self.lead,self.work.pk,self.work.revision,rev(self.case),v.pk,verdict,'Exact separate native PMO Lead decision',source_check=token)
        return v

    def queue_ids(self,actor,queue='needs_me'):
        self.client.force_login(actor)
        response = self.client.get('/api/v1/work', {'queue': queue})
        self.assertEqual(response.status_code, 200, response.content)
        return [row['id'] for row in response.json()['items']]

    def payload(self, packet, **changes):
        selection = dict(packet['selection'], **changes)
        return {'action': 'correct', 'expected_revision': packet['expected_revision'],
                'case_revision': packet['case_revision'], 'draft_id': None, 'selection': selection,
                'parts': {name: {'text': '', 'evidence_ids': []} for name in self.narrative},
                'reason': 'Source owner reviews the returned report without changing its selected period'}

    def exact_period(self,microsecond):
        end=(timezone.now()-timedelta(minutes=5)).replace(second=47,microsecond=microsecond)
        start=end-timedelta(days=7)
        self.inputs.update(start_at=start.isoformat(),end_at=end.isoformat())
        self.start_work();self.advance();self.review('return')
        return start,end

    def test_returned_correction_preserves_exact_period_microseconds_and_one_work_identity(self):
        with timezone.override('Africa/Lagos'):
            start,end=self.exact_period(123456)
            self.client.force_login(self.actor)
            url = f'/api/v1/work/{self.work.pk}/weekly-report'
            packet = self.client.get(url).json()
            for key, original in [('start_at', start), ('end_at', end)]:
                self.assertEqual(datetime.fromisoformat(packet['selection'][key]), original)
            original_request=dict(self.work.request);identity=self.work.business_key;old_source=self.work.source_head_id
            result = self.client.post(url, self.payload(packet), content_type='application/json')
            self.assertEqual(result.status_code, 201, result.content)
            self.work.refresh_from_db();values=reporting.source(self.work,self.actor)['inputs']
            self.assertEqual(datetime.fromisoformat(values['start_at']),start)
            self.assertEqual(datetime.fromisoformat(values['end_at']),end)
            self.assertEqual(self.work.request,original_request);self.assertEqual(self.work.business_key,identity)
            self.assertNotEqual(self.work.source_head_id,old_source)
            self.assertEqual(FactoryWork.objects.filter(case=self.case,definition=reporting.DEFINITION).count(),1)
            self.assertEqual(Version.objects.count(),1);self.assertEqual(ControlledReview.objects.count(),1)
            self.assertFalse(Publication.objects.exists())

    def test_zero_and_submillisecond_boundaries_round_trip_through_private_drafts(self):
        self.client.force_login(self.actor)
        url = f'/api/v1/projects/{self.case.pk}/weekly-report-intake'
        draft_id = None
        for microsecond in [0, 1, 999, 1000, 120000, 999999]:
            end = (timezone.now() - timedelta(minutes=5)).replace(second=37, microsecond=microsecond)
            selection = dict(self.inputs, start_at=(end - timedelta(days=7)).isoformat(), end_at=end.isoformat())
            body = {'action': 'save_draft', 'parts': self.content_body['sections'], 'selection': selection,
                    'key': 'WEEKLY-PRECISION', 'reference': 'Report window', 'background': False,
                    'case_revision': rev(self.case), 'draft_id': draft_id}
            result = self.client.post(url, body, content_type='application/json')
            self.assertEqual(result.status_code, 201, result.content)
            draft_id = result.json()['draft_id']
            self.assertEqual(self.client.get(url).json()['draft']['values']['selection'], selection)

    def test_edited_visible_boundary_is_not_restored_or_accepted_as_original_period(self):
        self.exact_period(123456);self.client.force_login(self.actor)
        url = f'/api/v1/work/{self.work.pk}/weekly-report'
        packet = self.client.get(url).json()
        old=self.work.source_head_id;count=FactoryWork.objects.count()
        changed = datetime.fromisoformat(packet['selection']['start_at']) + timedelta(seconds=1)
        response = self.client.post(url, self.payload(packet, start_at=changed.isoformat()), content_type='application/json')
        self.assertEqual(response.status_code, 422, response.content)
        self.work.refresh_from_db();self.assertEqual(self.work.source_head_id,old);self.assertEqual(FactoryWork.objects.count(),count)

    def test_stale_rendered_source_revision_cannot_overwrite_new_source(self):
        self.exact_period(654321);self.client.force_login(self.actor)
        url = f'/api/v1/work/{self.work.pk}/weekly-report'
        stale = self.payload(self.client.get(url).json())
        self.assertEqual(self.client.post(url, stale, content_type='application/json').status_code, 201)
        self.work.refresh_from_db();source=self.work.source_head_id
        response = self.client.post(url, stale, content_type='application/json')
        self.assertEqual(response.status_code, 409, response.content)
        self.work.refresh_from_db();self.assertEqual(self.work.source_head_id,source)
        self.assertEqual(FactoryWork.objects.filter(case=self.case,definition=reporting.DEFINITION).count(),1)

    def test_returned_and_approved_waiting_work_surface_for_eligible_publisher(self):
        self.start_work();self.advance();self.review('return');self.work.refresh_from_db()
        self.assertEqual(self.work.status,'waiting')
        self.assertTrue(presentation(self.actor,self.work)['reporting']['can_correct'])
        self.assertIn(self.work.pk,self.queue_ids(self.actor))
        self.assertNotIn(self.work.pk,self.queue_ids(self.preparer))
        self.assertNotIn(self.work.pk,self.queue_ids(self.viewer))
        reporting.correct(self.actor,self.work.pk,self.work.revision,rev(self.case),self.inputs,'Explicit source-owned return correction')
        self.advance();self.review();self.work.refresh_from_db()
        row=presentation(self.actor,self.work);self.assertTrue(row['can_advance']);self.assertTrue(row['needs_me'])
        self.assertIn(self.work.pk,self.queue_ids(self.actor))
        self.assertNotIn(self.work.pk,self.queue_ids(self.lead))
        self.assertNotIn(self.work.pk,self.queue_ids(self.viewer))

    def test_native_pmo_lead_assignment_not_generic_review_grant_controls_queue_and_actions(self):
        self.start_work();self.advance()
        self.assertIn(self.work.pk,self.queue_ids(self.lead))
        self.assertNotIn(self.work.pk,self.queue_ids(self.viewer))
        self.assertFalse(presentation(self.viewer,self.work)['reporting']['review_verdicts'])
        self.client.force_login(self.viewer)
        url = f'/api/v1/work/{self.work.pk}'
        packet = self.client.get(url + '/weekly-report').json()
        self.assertFalse(packet['review_verdicts'])
        self.assertFalse(packet['can_correct'])
        response = self.client.post(url + '/reviews', {'kind': 'document', 'expected_revision': self.work.revision,
            'case_revision': rev(self.case), 'version_id': reporting.document(self.work).pk, 'verdict': 'return',
            'note': 'Generic grant is not role authority'}, content_type='application/json')
        self.assertEqual(response.status_code,403);self.assertFalse(ControlledReview.objects.exists())
        Grant.objects.filter(user=self.lead,case=self.case,action='document.review_controlled').update(active=False)
        self.assertNotIn(self.work.pk,self.queue_ids(self.lead))

    def test_withdrawn_correction_and_execution_grants_remove_returned_work_and_management_controls(self):
        self.start_work();self.advance();self.review('return')
        Grant.objects.filter(user=self.actor,case=self.case,action__in=['factory.manage','evidence.add','factory.execute']).update(active=False)
        row=presentation(self.actor,self.work)
        self.assertFalse(row['reporting']['can_correct']);self.assertFalse(row['can_advance'])
        self.assertNotIn(self.work.pk,self.queue_ids(self.actor))
        packet = self.client.get(f'/api/v1/work/{self.work.pk}/weekly-report').json()
        self.assertFalse(packet['can_correct'])
        self.assertFalse(packet['review_verdicts'])

    def test_verified_delivery_stays_listed_and_changed_source_is_visible_in_detail(self):
        self.start_work();self.finish()
        self.assertNotIn(self.work.pk,self.queue_ids(self.actor))
        self.assertIn(self.work.pk,self.queue_ids(self.actor,'verified'))
        base.FactoryReportingTests.change_meeting_in_the_week(self)
        self.work.refresh_from_db();row=presentation(self.actor,self.work)
        self.assertTrue(row['readiness_changed']);self.assertFalse(row['can_advance']);self.assertTrue(row['needs_me'])
        self.assertEqual(row['owner'],self.actor.get_full_name() or self.actor.username)
        self.assertFalse(row['can_manage'])
        self.assertNotIn(self.work.pk, self.queue_ids(self.actor))
        self.assertIn(self.work.pk, self.queue_ids(self.actor, 'verified'))
        packet = self.client.get(f'/api/v1/work/{self.work.pk}/weekly-report').json()
        self.assertTrue(packet['sources_changed'])
        self.assertNotIn(self.work.pk,self.queue_ids(self.viewer))
        self.assertEqual(Publication.objects.count(),1);self.assertEqual(PublicationReceipt.objects.count(),1)

    def test_queue_and_detail_get_head_leave_every_database_row_unchanged(self):
        self.start_work();self.advance();self.review('return')
        def rows():
            with connection.cursor() as cursor:
                cursor.execute("select tablename from pg_tables where schemaname='public' order by tablename")
                names=[x[0] for x in cursor.fetchall()];result={}
                for table in names:
                    cursor.execute('select count(*),md5(coalesce(string_agg(to_jsonb(t)::text,\'\' order by to_jsonb(t)::text),\'\')) from '+connection.ops.quote_name(table)+' t')
                    result[table]=cursor.fetchone()
                return result
        for actor in [self.actor,self.lead,self.preparer,self.viewer]:
            self.client.force_login(actor);before=rows()
            for method in [self.client.get,self.client.head]:
                for url in ['/api/v1/work', f'/api/v1/work/{self.work.pk}']:
                    response = method(url)
                    self.assertEqual(response.status_code, 200)
                    if method == self.client.head:
                        self.assertFalse(response.content)
            self.assertEqual(rows(),before)

    def test_changed_source_wait_surfaces_authorized_correction(self):
        self.start_work();self.advance()
        base.FactoryReportingTests.change_meeting_in_the_week(self)
        self.advance();self.assertEqual(self.work.status,'waiting')
        row=presentation(self.actor,self.work);self.assertTrue(row['reporting']['can_correct'])
        self.assertIn(self.work.pk,self.queue_ids(self.actor))
        self.assertNotIn(self.work.pk,self.queue_ids(self.lead))
        self.assertNotIn(self.work.pk,self.queue_ids(self.viewer))

    def test_native_missing_template_hold_surfaces_authorized_source_correction(self):
        self.start_work(inputs=dict(self.inputs,template_id=None))
        self.advance();self.assertEqual(self.work.status,'waiting')
        self.assertEqual(self.work.finding,reporting.TEMPLATE_REQUIRED)
        row=presentation(self.actor,self.work)
        self.assertTrue(row['reporting']['can_correct']);self.assertFalse(row['can_advance'])
        self.assertIn(self.work.pk,self.queue_ids(self.actor))
        self.assertNotIn(self.work.pk,self.queue_ids(self.lead))
        self.assertNotIn(self.work.pk,self.queue_ids(self.viewer))
        self.assertFalse(Publication.objects.exists())

    def test_healthy_pending_native_review_is_only_the_current_leads_attention(self):
        self.start_work();self.advance()
        self.assertEqual(self.work.status,'waiting')
        self.assertNotEqual(self.actor.pk,self.lead.pk)
        row=presentation(self.actor,self.work)
        self.assertTrue(row['reporting']['can_correct'])  # Optional edit authority is retained.
        self.assertFalse(row['can_advance']);self.assertFalse(row['needs_me'])
        self.assertNotIn(self.work.pk,self.queue_ids(self.actor))
        self.assertIn(self.work.pk,self.queue_ids(self.lead))
        self.assertNotIn(self.work.pk,self.queue_ids(self.preparer))
        self.assertNotIn(self.work.pk,self.queue_ids(self.viewer))
        self.client.force_login(self.actor)
        packet = self.client.get(f'/api/v1/work/{self.work.pk}/weekly-report').json()
        self.assertTrue(packet['can_correct'])
        self.assertFalse(packet['review_verdicts'])
        self.assertFalse(ControlledReview.objects.exists());self.assertFalse(Publication.objects.exists())

    def test_missing_coordinator_does_not_hide_independent_source_correction(self):
        self.configure(provider=None);self.start_work();self.advance()
        self.assertEqual(self.work.status,'configuration_needed')
        row=presentation(self.actor,self.work)
        self.assertTrue(row['reporting']['can_correct']);self.assertFalse(row['can_advance']);self.assertFalse(row['can_manage'])
        self.assertIn(self.work.pk,self.queue_ids(self.actor))
        self.assertNotIn(self.work.pk,self.queue_ids(self.viewer))
        self.assertFalse(Publication.objects.exists())

    def test_cancelled_settled_work_has_no_advance_correction_or_silent_resume(self):
        self.start_work();reporting.cancel(self.actor,self.work.pk,self.work.revision);self.work.refresh_from_db()
        self.assertEqual(self.work.status,'cancelled');row=presentation(self.actor,self.work)
        self.assertFalse(row['reporting']['can_correct']);self.assertFalse(row['can_advance']);self.assertFalse(row['can_manage'])
        self.assertNotIn(self.work.pk,self.queue_ids(self.actor))
        packet = self.client.get(f'/api/v1/work/{self.work.pk}/weekly-report').json()
        self.assertFalse(packet['can_correct'])
        self.assertFalse(packet['review_verdicts'])
        self.assertFalse(Publication.objects.exists())

    def test_cancelled_uncertain_original_offers_only_authorized_receipt_reconciliation(self):
        job,receipt=base.FactoryReportingTests.uncertain_publication(self)
        reporting.cancel(self.actor,self.work.pk,self.work.revision);self.work.refresh_from_db()
        self.assertEqual(self.work.status,'waiting_effect');row=presentation(self.actor,self.work)
        self.assertFalse(row['reporting']['can_correct']);self.assertFalse(row['can_advance']);self.assertFalse(row['can_manage'])
        self.assertTrue(row['can_reconcile']);self.assertIn(self.work.pk,self.queue_ids(self.actor))
        self.assertNotIn(self.work.pk,self.queue_ids(self.viewer))
        self.client.force_login(self.actor)
        self.assertIn('reconcile', self.client.get(f'/api/v1/work/{self.work.pk}').json()['actions'])
        job.refresh_from_db();self.assertEqual(job.status,'unknown')
        self.assertEqual(Publication.objects.count(),1);self.assertEqual(PublicationReceipt.objects.count(),1)
        self.assertEqual(PublicationReceipt.objects.get().pk,receipt.pk)
