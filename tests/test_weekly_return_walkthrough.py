"""Exercise the separate maker and reviewer on the guarded weekly specimen."""
import json
from contextlib import redirect_stdout
from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase

from apps.core.models import Audit, Case
from apps.documents.models import Publication, PublicationReceipt, Version
from apps.identity import staff
from apps.identity.models import StaffAdmission
from apps.workflows import factory_progress, factory_reporting as weekly
from apps.workflows.models import FactoryProgress, FactoryWork, HumanTask
from tests import railway_admitted_schedule_seed as admission_seed
from tests import railway_weekly_return_walkthrough_seed as seed
from tests.helpers import rev
from tests.test_staff_profiles import configured


@patch.dict('os.environ', {'RAILWAY_PROJECT_ID': seed.PREVIEW_PROJECT, 'RAILWAY_ENVIRONMENT_NAME': 'design-acceptance',
                           seed.GUARD: '1', 'PGDATABASE': 'synthetic-preview'})
@patch.object(admission_seed, 'ADMISSION_TENANT', 'staff-accounts')
@patch.object(admission_seed, 'ADMISSION_PROFILE', 'sample-reader')
@patch.object(factory_progress, 'WAIT_INTERVAL', timedelta(0))
class WeeklyReturnWalkthroughTests(TestCase):
    def test_independent_return_replaces_only_one_exact_citation_then_receives_the_approved_successor(self):
        self.assertEqual(connection.vendor, 'postgresql')
        intake = configured()
        origin = intake['scopes'][0]['case']
        invitation, token = staff.invite(
            intake['actor'], origin.pk, seed.ADMITTED_USERNAME, 'Sample weekly report maker',
            'sample-weekly-maker@example.invalid', ['case.read'], rev(origin), profile_key='sample-reader',
        )
        maker = staff.accept(token, 'Synthetic!weekly.return.982')
        reviewer = get_user_model().objects.create_user('psl-agent-trial')
        admission = StaffAdmission.objects.get(invitation=invitation, user=maker)
        scope_revision = rev(origin)
        scope_audits = list(Audit.objects.filter(case=origin).order_by('pk').values_list('pk', flat=True))
        with patch.multiple(seed, ADMITTED_IDENTITY=(invitation.pk, maker.pk), ADMITTED_STAFF_CASE=origin.pk):
            with patch.dict('os.environ', {seed.GUARD: '0'}):
                with self.assertRaisesMessage(RuntimeError, 'weekly return fixture guard'):
                    seed.run()
            self.assertFalse(Case.objects.filter(tenant=seed.TENANT).exists())
            output = StringIO()
            with redirect_stdout(output):
                seed.run()
        prefix, result = output.getvalue().strip().split('=', 1)
        self.assertEqual(prefix, seed.GUARD)
        specimen = json.loads(result)
        self.assertEqual(seed.prepare(maker, reviewer, admission), specimen | {'preserved': True})

        work = FactoryWork.objects.select_related('case').get(pk=specimen['work'])
        case = work.case
        original = Version.objects.get(pk=specimen['first_report'])
        first_review = HumanTask.objects.get(pk=specimen['first_task'], version=original, status='open')
        self.assertFalse(original.reviews.exists())
        self.assertFalse(Publication.objects.filter(factory_work=work).exists())
        self.assertFalse(FactoryProgress.objects.filter(work=work).exists())
        self.assertEqual(original.created_by_id, maker.pk)
        self.assertEqual(weekly.document(work).pk, original.pk)
        self.assertEqual(len({ids['evidence_ids'][0] for ids in specimen['original_sections'].values()}), 4)

        from tests import current_factory_checks as api
        path = f'work/{work.pk}/weekly-report'

        def decide(version, verdict, note, status=200):
            return api.review(self, work, 'document', version_id=version.pk, verdict=verdict, note=note, status=status)

        self.client.force_login(maker)
        self.assertNotIn('approve', api.read(self, path)['review_verdicts'])
        decide(original, 'approve', 'A maker cannot review their own report.', status=403)
        self.client.force_login(reviewer)
        self.assertIn('return', api.read(self, path)['review_verdicts'])
        decide(original, 'return', specimen['return_reason'])
        returned = original.reviews.get()
        self.assertEqual((returned.actor_id, returned.verdict, returned.note),
                         (reviewer.pk, 'return', specimen['return_reason']))
        first_review.refresh_from_db()
        self.assertEqual(first_review.status, 'returned')
        self.assertFalse(Publication.objects.filter(factory_work=work).exists())

        self.client.force_login(maker)
        before = api.read(self, path)
        self.assertTrue(before['can_correct'])
        self.assertEqual(before['return_review_id'], returned.pk)
        # Drafting alone cannot reveal a document reviewer's private note.
        self.assertIsNone(before['return_note'])
        from django.db import transaction
        from apps.identity.models import Grant
        with transaction.atomic():
            Grant.objects.create(case=work.case, user=maker, action='document.read')
            self.assertEqual(api.read(self, path)['return_note'], specimen['return_reason'])
            transaction.set_rollback(True)
        self.assertEqual(before['selection']['template_id'], specimen['template'])
        self.assertEqual(before['editable_parts'], specimen['original_sections'])
        sections = {**before['editable_parts'], 'risks': specimen['revised_risks']}
        api.send(self, path, {'action': 'correct', **api.versions(work), 'draft_id': None,
                 'selection': {**before['selection'], 'content_id': None}, 'parts': sections,
                 'reason': specimen['correction_reason']}, status=201)
        api.advance(self, work)
        progress = FactoryProgress.objects.get(work=work, requested_by=maker)
        for _ in range(20):
            self.assertEqual(factory_progress.run_once(), progress.pk)
            work.refresh_from_db()
            successor = weekly.document(work)
            if successor and HumanTask.objects.filter(version=successor, status='open').exists():
                break
        else:
            self.fail(f'The exact successor did not reach its separate review: {work.finding}')
        self.assertNotEqual(successor.pk, original.pk)
        self.assertFalse(successor.reviews.exists())
        self.assertEqual(successor.created_by_id, maker.pk)
        data = weekly.source(work, maker)
        content = weekly.inventory(maker, case, data['inputs'])
        self.assertEqual(weekly.client_content(case, content, data['inputs']['content_id'])[1], sections)
        self.assertEqual((data['inputs']['start_at'], data['inputs']['end_at']), (specimen['start'], specimen['end']))
        self.assertFalse(Publication.objects.filter(factory_work=work).exists())

        self.client.force_login(reviewer)
        page = api.read(self, path)
        self.assertIn(specimen['revised_risks']['text'], str(page['preview']))
        self.assertIn('approve', page['review_verdicts'])
        stale = decide(original, 'approve', 'Attempt a stale report approval.', status=409)
        self.assertEqual(stale['code'], 'stale_version')
        self.assertFalse(successor.reviews.exists())
        refused = decide(successor, 'approve', 'Approval requires the current source checks.', status=422)
        self.assertIn('current source checks', refused['message'])
        self.assertFalse(successor.reviews.exists())
        api.review(self, work, 'document', version_id=successor.pk, verdict='approve',
                   source_check=page['source_checks']['token'],
                   note='The later sample record supports this corrected version.')
        self.assertEqual(successor.reviews.get().actor_id, reviewer.pk)
        for _ in range(24):
            self.assertEqual(factory_progress.run_once(), progress.pk)
            work.refresh_from_db()
            if work.status == 'verified':
                break
        else:
            self.fail(f'The separate native inbox receipt was not verified: {work.finding}')
        receipt = PublicationReceipt.objects.get(publication__factory_work=work)
        self.assertEqual((receipt.recipient_id, receipt.publication.actor_id, receipt.publication.version_id),
                         (specimen['inbox'], specimen['publisher'], successor.pk))
        self.assertEqual(weekly.verify(work)['receipt_ids'], [receipt.pk])
        self.assertEqual(original.reviews.get().pk, returned.pk)
        self.assertFalse(Publication.objects.filter(version=original).exists())
        delivery, = api.read(self, path)['recipients']
        self.assertEqual((delivery['name'], delivery['receipt_id']), ('Sample weekly inbox', receipt.pk))
        self.assertEqual(rev(origin), scope_revision)
        self.assertEqual(list(Audit.objects.filter(case=origin).order_by('pk').values_list('pk', flat=True)), scope_audits)
        self.assertEqual(seed.prepare(maker, reviewer, admission), specimen | {'preserved': True})
