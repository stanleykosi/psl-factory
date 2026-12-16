"""Three scoped principals complete the connected native closure sample."""

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase

from apps.identity.models import Grant
from apps.pmo.models import DeliveryDossier
from apps.workflows import factory, factory_closure
from apps.workflows.models import FactoryProgress, FactoryWork
from tests import railway_closure_walkthrough_seed as seed
from tests.helpers import rev


class ClosureWalkthroughSeedTests(TestCase):
    def test_exact_document_returns_to_source_and_reaches_distinct_review_and_closure(self):
        self.assertEqual(connection.vendor, 'postgresql')
        users = get_user_model().objects
        reviewer = users.create_user('sample-closure-quality-walkthrough')
        head = users.create_user('sample-closure-head-walkthrough')
        sample = seed.prepare(reviewer, head)
        self.assertEqual(seed.prepare(reviewer, head), sample | {'preserved': True})
        work = FactoryWork.objects.get(pk=sample['work'])
        dossier = DeliveryDossier.objects.get(pk=sample['dossier'])
        first = factory_closure.document(work)
        self.assertEqual(first.pk, sample['report'])
        self.assertEqual(first.created_by_id, sample['author'])
        self.assertEqual(len({first.created_by_id, reviewer.pk, head.pk}), 3)
        self.assertFalse(first.reviews.exists())
        self.assertFalse(dossier.records.filter(kind__in=('closure_decision', 'closure')).exists())
        from tests import current_factory_checks as api
        self.assertEqual(sample['decision_path'], f'/work/{work.pk}/decide')

        def quality(version):
            api.review(self, work, 'document', version_id=version.pk, verdict='approve',
                       note='Quality reviewer checked the exact fictional closure report.')

        def head_decision(version, verdict, note, status=200):
            return api.review(self, work, 'closure', version_id=version.pk, verdict=verdict, note=note,
                              evidence_id=sample['decision_evidence'], status=status)

        self.client.force_login(head)
        self.assertNotIn('approve', api.row(head, work)['closure']['verdicts'])
        head_decision(first, 'approve', 'Head must wait for document quality review.', status=422)
        self.assertFalse(dossier.records.filter(kind='closure_decision').exists())

        self.client.force_login(reviewer)
        self.assertIn('approve', api.row(reviewer, work)['closure']['review_verdicts'])
        quality(first)
        self.assertEqual(first.reviews.get().actor_id, reviewer.pk)
        head_decision(first, 'approve', 'Quality reviewer lacks this decision grant.', status=403)

        self.client.force_login(head)
        return_note = 'Return the exact fictional report for the revised handover lesson.'
        self.assertIn('return', api.row(head, work)['closure']['verdicts'])
        head_decision(first, 'return', return_note)
        returned = dossier.records.get(kind='closure_decision')
        self.assertEqual((returned.actor_id, returned.data['version_id']), (head.pk, first.pk))
        summary = api.decisions(self, work)[0]
        self.assertEqual(summary['status'], 'return')
        self.assertNotIn('reason', summary)
        self.assertNotIn('actor', summary)
        from django.test import Client
        author = Client()
        author.force_login(first.created_by)
        entry = api.decisions(self, work, client=author)[0]
        self.assertEqual((entry['status'], entry['actor'], entry['reason']), ('return', head.username, return_note))
        self.assertNotIn('approve', api.row(head, work)['closure']['verdicts'])
        self.assertFalse(dossier.records.filter(kind='closure').exists())

        self.client.force_login(reviewer)
        self.assertTrue(api.row(reviewer, work)['closure']['can_correct'])
        corrected = sample['inputs'] | {'report_evidence_id': sample['corrected_evidence']}
        api.correct(self, work, {'inputs': corrected}, 'Select the exact corrected synthetic report evidence.')
        api.advance(self, work)
        self.assertEqual(FactoryProgress.objects.get(work=work).requested_by_id, reviewer.pk)
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        successor = factory_closure.document(work)
        self.assertNotEqual(successor.pk, first.pk)
        self.assertEqual(successor.created_by_id, sample['author'])
        self.assertFalse(successor.reviews.exists())
        self.assertEqual(dossier.records.get(kind='closure_decision').pk, returned.pk)
        quality(successor)

        self.client.force_login(head)
        self.assertIn('approve', api.row(head, work)['closure']['verdicts'])
        head_decision(successor, 'approve', 'Approve the corrected exact fictional report.')
        self.assertFalse(dossier.records.filter(kind='closure').exists())
        self.assertFalse(Grant.objects.filter(user=head, case=work.case, action__in=('factory.manage', 'factory.execute')).exists())
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual(work.status, 'verified', work.finding)
        closed = dossier.records.get(kind='closure')
        self.assertEqual((closed.actor_id, closed.data['version_id']), (sample['author'], successor.pk))
        self.assertFalse(closed.snapshot['debt_waived'])
        self.assertFalse(closed.snapshot['deployment_authorized'])
        self.assertIn(return_note, [entry.get('reason') for entry in api.decisions(self, work, client=author)])
        self.assertEqual(seed.prepare(reviewer, head), sample | {'preserved': True})
