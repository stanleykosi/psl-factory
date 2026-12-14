from django.test import TestCase
from django.utils import timezone

from apps.core.models import Evidence
from apps.documents.models import ControlledReview, Publication, PublicationJob, Version
from apps.identity.models import Grant
from apps.workflows import factory_reporting as reporting
from apps.workflows.factory_progress import run_once as run_progress, set_progress
from apps.workflows.models import (
    FactoryActivity, FactoryProgress, FactoryWork, HumanTask, WeeklyReportDraftVersion,
)
from tests import test_factory_reporting as native
from tests.document_helpers import artifact
from tests.helpers import rev


class WeeklyReportDraftTests(TestCase):
    configure = native.FactoryReportingTests.configure
    start_work = native.FactoryReportingTests.start_work
    advance = native.FactoryReportingTests.advance
    review = native.FactoryReportingTests.review

    def setUp(self):
        native.FactoryReportingTests.setUp(self)
        self.client.force_login(self.actor)

    def counts(self):
        return tuple(model.objects.count() for model in (
            Evidence, FactoryWork, FactoryActivity, FactoryProgress, Version,
            HumanTask, ControlledReview, Publication, PublicationJob,
        ))

    def partial(self, text):
        return {key: {'text': text if key == 'status' else '', 'evidence_ids': [self.notes.pk] if key == 'status' else []}
                for key in self.narrative}

    def submit(self, url, body, expected=201):
        response = self.client.post(url, body, content_type='application/json')
        self.assertEqual(response.status_code, expected, response.content)
        return response.json()

    def test_private_intake_keeps_partial_fields_without_starting_and_fences_submission(self):
        url = f'/api/v1/projects/{self.case.pk}/weekly-report-intake'
        revision = rev(self.case)
        selection = dict(self.inputs, content_id=None)
        base = dict(case_revision=revision, key='DRAFT-WEEKLY-PRIVATE', selection=selection,
                    reference='Private sample weekly report', background=True)
        original = self.counts()
        first = dict(base, action='save_draft', draft_id=None, parts=self.partial('Early private report wording'),
                     selection=dict(selection, start_at='', end_at='', template_id=None))
        self.submit(url, first)
        saved = WeeklyReportDraftVersion.objects.get(author=self.actor, case=self.case)
        self.assertEqual(self.counts(), original)
        self.assertEqual(rev(self.case), revision)
        reopened = self.client.get(url).json()['draft']
        self.assertEqual(reopened['id'], saved.pk)
        self.assertEqual(reopened['values']['parts'], first['parts'])
        self.assertEqual(reopened['values']['selection'], first['selection'])

        Grant.objects.create(user=self.preparer, case=self.case, action='factory.start')
        self.client.force_login(self.preparer)
        self.assertIsNone(self.client.get(url).json()['draft'])
        self.submit(url, dict(first, draft_id=saved.pk), 422)
        self.assertEqual(WeeklyReportDraftVersion.objects.count(), 1)
        self.client.force_login(self.actor)

        start_grant = Grant.objects.filter(user=self.actor, case=self.case, action='factory.start')
        start_grant.update(active=False)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.submit(url, dict(first, draft_id=saved.pk), 404)
        self.assertEqual(WeeklyReportDraftVersion.objects.count(), 1)
        start_grant.update(active=True)

        second = dict(first, parts=self.partial('Second private report wording'), draft_id=saved.pk)
        self.submit(url, second)
        current = WeeklyReportDraftVersion.objects.latest('pk')
        self.assertNotEqual(current.pk, saved.pk)
        self.submit(url, dict(second, parts=self.partial('Stale correction')), 422)
        self.assertEqual(WeeklyReportDraftVersion.objects.count(), 2)
        incomplete = dict(base, action='start', draft_id=current.pk, parts=self.content_body['sections'])
        self.submit(url, dict(incomplete, selection=dict(selection, template_id=None)), 422)
        self.assertEqual(self.counts(), original)

        valid = incomplete
        self.submit(url, valid)
        work = FactoryWork.objects.get(case=self.case, key=base['key'])
        self.assertTrue(FactoryProgress.objects.filter(work=work).exists())
        self.assertEqual(WeeklyReportDraftVersion.objects.latest('pk').submitted_work_id, work.pk)
        submitted = self.counts()
        self.submit(url, dict(valid, case_revision=rev(self.case)), 422)
        self.assertEqual(self.counts(), submitted)
        self.assertEqual(WeeklyReportDraftVersion.objects.count(), 3)

    def test_returned_report_retains_its_exact_decision_and_private_correction_until_submit(self):
        artifact(self.actor, self.case, 'D05.decision_action_matrix', 'schema:psl/decision-actions/v1',
                 {'rules': [{'role': 'PMO Lead', 'actions': ['return']}]}, self.owner)
        self.start_work()
        progress = set_progress(self.actor, self.work.pk, self.work.revision, True)
        self.advance()
        earlier = self.review('return')
        self.advance()
        self.assertEqual(run_progress(), progress.pk)
        progress.refresh_from_db()
        self.assertEqual(progress.status, 'waiting')
        available = progress.available_at
        self.work.refresh_from_db()
        decision = earlier.reviews.get(verdict='return')
        source = self.work.source_head_id
        revision = self.work.revision
        case_revision = rev(self.case)
        url = f'/api/v1/work/{self.work.pk}/weekly-report'
        baseline = self.counts()
        before = self.client.get(url).json()
        self.assertTrue(before['can_correct'])
        self.assertEqual(before['return_review_id'], decision.pk)
        self.assertEqual(before['editable_parts']['status']['evidence_ids'], [self.notes.pk])
        text = 'Private returned correction wording'
        partial = {'action': 'save_draft', 'expected_revision': revision, 'case_revision': case_revision,
                   'draft_id': None, 'parts': self.partial(text), 'selection': dict(self.inputs, content_id=None),
                   'reason': 'Reviewing additional sample source'}
        self.submit(url, partial)
        draft = WeeklyReportDraftVersion.objects.get(work=self.work, author=self.actor)
        self.assertEqual((draft.source_head_id, draft.return_review_id), (source, decision.pk))
        self.work.refresh_from_db()
        self.assertEqual((self.work.source_head_id, self.work.revision), (source, revision))
        self.assertEqual(self.counts(), baseline)
        self.assertEqual(rev(self.case), case_revision)
        progress.refresh_from_db()
        self.assertEqual(progress.available_at, available)
        reopened = self.client.get(url).json()
        self.assertEqual(reopened['draft']['values']['parts'], partial['parts'])
        self.assertEqual(reopened['draft']['values']['reason'], partial['reason'])
        self.assertEqual(reopened['return_review_id'], decision.pk)

        other = self.preparer
        for action in ('factory.read', 'factory.manage'):
            Grant.objects.create(user=other, case=self.case, action=action)
        self.client.force_login(other)
        self.assertNotContains(self.client.get(url), text)
        self.submit(url, dict(partial, draft_id=draft.pk), 422)
        self.assertEqual(WeeklyReportDraftVersion.objects.count(), 1)
        self.client.force_login(self.actor)
        invalid = dict(partial, action='correct', draft_id=draft.pk)
        self.submit(url, invalid, 422)
        self.assertEqual(self.counts(), baseline)

        valid = dict(invalid, parts={**self.content_body['sections'], 'status': partial['parts']['status']})
        self.submit(url, valid)
        self.work.refresh_from_db()
        self.assertNotEqual(self.work.source_head_id, source)
        self.assertEqual(WeeklyReportDraftVersion.objects.latest('pk').submitted_work_id, self.work.pk)
        progress.refresh_from_db()
        self.assertEqual(progress.status, 'waiting')
        self.assertLessEqual(progress.available_at, timezone.now())
        self.assertEqual(FactoryProgress.objects.filter(work=self.work).count(), 1)
        submitted = self.counts()
        old_action = dict(valid, expected_revision=self.work.revision, case_revision=rev(self.case))
        self.submit(url, old_action, 422)
        self.assertEqual(self.counts(), submitted)
        self.advance()
        successor = reporting.document(self.work)
        self.assertNotEqual(successor.pk, earlier.pk)
        self.assertEqual(successor.fields['status']['text'], text)
        self.assertTrue(HumanTask.objects.filter(version=successor, status='open').exists())
        self.assertTrue(ControlledReview.objects.filter(pk=decision.pk, version=earlier, verdict='return').exists())
        self.assertFalse(Publication.objects.filter(factory_work=self.work).exists())
