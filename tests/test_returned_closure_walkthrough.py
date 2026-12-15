import json
from contextlib import redirect_stdout
from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase

from apps.core.models import Audit, Case
from apps.documents.models import Publication, PublicationJob, PublicationReceipt
from apps.finance.models import Handoff
from apps.identity import staff
from apps.identity.models import Grant, StaffAdmission
from apps.pmo import delivery
from apps.pmo.models import DeliveryDocumentBinding
from apps.workflows import factory_closure, factory_progress
from apps.workflows.models import FactoryProgress, FactoryWork, HumanTask, Outbox
from tests import railway_admitted_schedule_seed as admission_seed, railway_returned_closure_seed as seed
from tests.helpers import rev
from tests.test_staff_profiles import configured


@patch.dict('os.environ', {'RAILWAY_ENVIRONMENT_NAME': 'design-acceptance', 'RAILWAY_PROJECT_ID': seed.PREVIEW_PROJECT,
                           'PGDATABASE': 'synthetic-preview', seed.GUARD: '1'})
@patch.object(admission_seed, 'ADMISSION_TENANT', 'staff-accounts')
@patch.object(admission_seed, 'ADMISSION_PROFILE', 'sample-reader')
@patch.object(factory_progress, 'WAIT_INTERVAL', timedelta(0))
class ReturnedClosureWalkthroughTests(TestCase):
    def test_head_return_then_admitted_correction_quality_review_and_independent_finalisation(self):
        self.assertEqual(connection.vendor, 'postgresql')
        existing = configured()
        origin = existing['scopes'][0]['case']
        invitation, token = staff.invite(existing['actor'], origin.pk, seed.ADMITTED_USERNAME,
            'Sample Quality reviewer', 'sample-return-quality@example.invalid', ['case.read'], rev(origin),
            profile_key='sample-reader')
        quality = staff.accept(token, 'Synthetic!closure-return.sample.816')
        head = get_user_model().objects.create_user('psl-agent-trial')
        origin_revision = rev(origin)
        origin_audits = list(Audit.objects.filter(case=origin).order_by('pk').values_list('pk', flat=True))

        def launch():
            output = StringIO()
            with redirect_stdout(output):
                seed.run()
            prefix, payload = output.getvalue().strip().split('=', 1)
            self.assertEqual(prefix, seed.GUARD)
            return json.loads(payload)

        with patch.multiple(seed, ADMITTED_IDENTITY=(invitation.pk, quality.pk), ADMITTED_STAFF_CASE=origin.pk):
            with patch.dict('os.environ', {seed.GUARD: ''}):
                with self.assertRaisesMessage(RuntimeError, 'returned closure fixture guard'):
                    seed.run()
            self.assertFalse(Case.objects.filter(tenant=seed.TENANT).exists())
            sample = launch()
            self.assertEqual(launch(), sample | {'preserved': True})

        work = FactoryWork.objects.select_related('case').get(pk=sample['work'])
        dossier = delivery.dossier_for(work.case, sample['dossier'])
        first = factory_closure.document(work)
        self.assertEqual((first.pk, first.audience, first.created_by_id), (sample['report'], 'internal', sample['author']))
        self.assertEqual(first.reviews.get(pk=sample['setup_quality_review']).actor_id, quality.pk)
        self.assertEqual(HumanTask.objects.get(version=first).status, 'completed')
        self.assertFalse(dossier.records.filter(kind__in=('closure_decision', 'closure')).exists())
        self.assertFalse(FactoryProgress.objects.filter(work=work).exists())
        original_head = work.source_head_id
        spent = work.budget_used
        from tests import current_factory_checks as api

        def outbound_effects():
            return (
                set(PublicationReceipt.objects.filter(publication__version__document__case=work.case)
                    .values_list('pk', 'recipient_id')),
                set(Publication.objects.filter(version__document__case=work.case).values_list('pk', flat=True)),
                set(PublicationJob.objects.filter(publication__version__document__case=work.case)
                    .values_list('pk', 'status')),
                set(Outbox.objects.filter(case=work.case).values_list('pk', 'receipt')),
                set(Handoff.objects.filter(case=work.case).values_list('pk', 'operation_key')),
            )

        original_effects = outbound_effects()
        self.assertEqual({recipient for _, recipient in original_effects[0]}, {sample['author']})

        def head_decision(report, verdict, note, status=200):
            return api.review(self, work, 'closure', version_id=report.pk, verdict=verdict, note=note,
                              evidence_id=sample['decision_evidence'], status=status)

        self.client.force_login(head)
        self.assertIn('return', api.row(head, work)['closure']['verdicts'])
        self.assertFalse(api.row(head, work)['closure']['can_correct'])
        head_decision(first, 'return', sample['return_reason'])
        returned = dossier.records.get(kind='closure_decision')
        self.assertEqual((returned.actor_id, returned.data['version_id'], returned.data['verdict']),
                         (head.pk, first.pk, 'return'))
        from django.test import Client
        author = Client()
        author.force_login(first.created_by)
        self.assertNotIn('reason', api.decisions(self, work)[0])
        self.assertEqual(api.decisions(self, work, client=author)[0]['reason'], sample['return_reason'])
        self.assertNotIn('approve', api.row(head, work)['closure']['verdicts'])
        head_decision(first, 'approve', 'Attempted stale approval.', status=422)
        self.assertEqual(dossier.records.get(kind='closure_decision').pk, returned.pk)

        self.client.force_login(quality)
        self.assertTrue(api.row(quality, work)['closure']['can_correct'])
        revised = sample['inputs'] | {'report_evidence_id': sample['corrected_evidence']}
        api.correct(self, work, {'inputs': revised}, 'Carry the written sign-off into the exact report.')
        work.refresh_from_db()
        self.assertNotEqual(work.source_head_id, original_head)
        self.assertEqual(work.budget_used, spent)
        api.advance(self, work)
        background = FactoryProgress.objects.get(work=work, requested_by=quality)
        for _ in range(20):
            self.assertEqual(factory_progress.run_once(), background.pk)
            work.refresh_from_db()
            successor = factory_closure.document(work)
            if successor and HumanTask.objects.filter(version=successor, status='open').exists():
                break
        else:
            self.fail(f'The admitted background request never reached fresh Quality review: {work.finding}')
        self.assertNotEqual(successor.pk, first.pk)
        self.assertEqual((successor.created_by_id, successor.audience), (sample['author'], 'internal'))
        binding = DeliveryDocumentBinding.objects.get(dossier=dossier, version=successor, purpose='closure')
        self.assertEqual(binding.data, {key: revised[key] for key in ('report_evidence_id', 'retrospective_id')})
        self.assertEqual(binding.snapshot['hypercare_id'], sample['stability_record'])
        self.assertIn(f'evidence {sample["signed_summary_evidence"]}', successor.fields['scope']['text'])
        self.assertFalse(successor.reviews.exists())
        self.assertFalse(dossier.records.filter(kind='closure').exists())
        controls = api.row(quality, work)['closure']
        self.assertIn('approve', controls['review_verdicts'])
        self.assertNotIn('approve', controls['verdicts'])
        api.review(self, work, 'document', version_id=successor.pk, verdict='approve',
                   note='Checked the preserved sign-off and exact successor report.')
        self.assertEqual(successor.reviews.get().actor_id, quality.pk)

        self.client.force_login(head)
        self.assertIn('approve', api.row(head, work)['closure']['verdicts'])
        head_decision(successor, 'approve', 'The exact revised report now includes the written sign-off.')
        self.assertFalse(dossier.records.filter(kind='closure').exists())
        self.assertFalse(Grant.objects.filter(case=work.case, user=head,
                                              action__in=('factory.execute', 'factory.manage')).exists())
        for _ in range(20):
            self.assertEqual(factory_progress.run_once(), background.pk)
            work.refresh_from_db()
            if work.status == 'verified':
                break
        else:
            self.fail(f'The existing background request did not verify closure: {work.finding}')
        closed = dossier.records.get(kind='closure')
        self.assertEqual((closed.actor_id, closed.data['version_id']), (sample['author'], successor.pk))
        self.assertFalse(closed.snapshot['debt_waived'])
        self.assertFalse(closed.snapshot['deployment_authorized'])
        self.assertEqual(outbound_effects(), original_effects)
        self.assertIn(sample['return_reason'], [entry.get('reason') for entry in api.decisions(self, work, client=author)])
        admission = StaffAdmission.objects.get(invitation=invitation, user=quality)
        self.assertEqual(seed.prepare(quality, head, admission), sample | {'preserved': True})
        self.assertEqual(rev(origin), origin_revision)
        self.assertEqual(list(Audit.objects.filter(case=origin).order_by('pk').values_list('pk', flat=True)), origin_audits)
