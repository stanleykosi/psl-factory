"""P43 queue reads share native facts for one read only, never command authority."""
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext

from apps.core.read_observation import observation_scope
from apps.core.services import add_evidence
from apps.documents.models import Template
from apps.finance.models import (
    FinanceStatementPPEProjection, ForecastEvidenceReference, ForecastItemSupport, ForecastScenario,
)
from apps.identity.models import Grant
from apps.identity.services import subject_actions
from apps.pmo.meetings import change_action
from apps.pmo.models import ActionItem
from apps.workflows import factory_minutes as minutes, factory_views

from . import test_factory_minutes
from .helpers import rev


class MinutesQueueReads(TestCase):
    setUp = test_factory_minutes.FactoryMinutesTests.setUp
    start = test_factory_minutes.FactoryMinutesTests.start
    advance = test_factory_minutes.FactoryMinutesTests.advance
    fields = test_factory_minutes.FactoryMinutesTests.fields
    confirm = test_factory_minutes.FactoryMinutesTests.confirm

    def revoke(self, action):
        self.assertTrue(Grant.objects.filter(case=self.case, user=self.actor, action=action).update(active=False))

    def test_blocked_queue_checks_each_notes_boundary_once_and_does_no_work(self):
        self.revoke('agent.meetings')
        self.start()
        self.advance()
        self.assertEqual(self.work.status, 'blocked', self.work.finding)
        expected = minutes.report(self.work, self.actor)
        with CaptureQueriesContext(connection) as queries:
            row = factory_views.presentation(self.actor, self.work, queue=True)
        self.assertEqual(row['minutes']['native'], expected)
        self.assertEqual(expected['stage'], 'confirmation')
        self.assertIsNone(row['minutes']['confirmation'])
        sql = [q['sql'] for q in queries]
        self.assertFalse(any(q.lstrip().startswith(('INSERT', 'UPDATE', 'DELETE')) for q in sql))
        for model in (FinanceStatementPPEProjection, ForecastItemSupport, ForecastScenario,
                      ForecastEvidenceReference, Template):
            table = connection.ops.quote_name(model._meta.db_table)
            self.assertEqual(sum(f'FROM {table} ' in q for q in sql), 1, table)
        self.assertEqual(sum('factory.minutes_intake' in q for q in sql), 1)
        self.assertEqual(sum('factory.minutes_confirmed' in q for q in sql), 1)

    def test_current_subject_and_exact_inputs_remain_required_within_one_read(self):
        self.start()
        stranger = get_user_model().objects.create_user('other-minutes-reader')
        different = add_evidence(self.actor, self.case.pk, 'meeting_notes', 'Updated notes', 'synthetic:updated')
        with observation_scope():
            data, note, template = minutes.source(self.work, self.actor)
            note.body = 'Changed by one caller'
            template.definition['audience_fields'].clear()
            with self.assertNumQueries(0):
                _, again, selected = minutes.source(self.work, self.actor)
            self.assertEqual(again.body, self.notes.body)
            self.assertIn('internal', selected.definition['audience_fields'])
            alternate, _ = minutes.selection(self.actor, self.work.case, dict(data, evidence_id=different.pk))
            self.assertEqual(alternate.pk, different.pk)
            with self.assertRaises(ValidationError):
                minutes.selection(self.actor, self.work.case, dict(data, template_id=self.template.pk + 100000))
            with self.assertRaises(ValidationError):
                minutes.selection(self.actor, self.work.case, dict(data, meeting_version_id=self.previous.pk + 100000))
            with subject_actions(stranger, self.work.case, ['case.read', 'meeting.read']):
                self.assertEqual(minutes.source(self.work, stranger)[1].pk, self.notes.pk)
            with self.assertRaises(PermissionDenied):
                minutes.source(self.work, stranger)
            with self.assertRaisesMessage(ValidationError, 'Read-only observation'):
                self.confirm()
        self.assertIsNone(minutes.confirmation(self.work))
        self.confirm()
        self.assertIsNotNone(minutes.confirmation(self.work))

    def test_prior_read_and_inspection_mode_do_not_authorize_current_source_or_confirmation(self):
        self.start()
        minutes.projection(self.actor, self.work)
        self.revoke('factory.start')
        with observation_scope():
            self.assertEqual(minutes.source(self.work, self.actor, current=False)[1].pk, self.notes.pk)
            with self.assertRaises(PermissionDenied):
                minutes.source(self.work, self.actor)
            panel = minutes.projection(self.actor, self.work)
            self.assertEqual(panel['next_options'], [])
            self.assertTrue(panel['native']['finding'])
        with self.assertRaises(PermissionDenied):
            self.confirm()
        self.revoke('meeting.read')
        with self.assertRaises(PermissionDenied):
            minutes.projection(self.actor, self.work)

    def test_uploader_access_is_separate_from_reused_file_proof(self):
        notes = SimpleUploadedFile('meeting.txt', self.notes.body.encode(), 'text/plain')
        with patch('adapters.case_uploads.put') as storage:
            self.work = minutes.start_uploaded(self.actor, self.case.pk, 'file-notes', 'MEETING-FILE',
                                               dict(self.data, evidence_id=None), rev(self.case), notes)
        storage.assert_called_once()
        minutes.projection(self.actor, self.work)
        self.revoke('evidence.add')
        with observation_scope():
            with subject_actions(self.actor, self.work.case, ['evidence.add']):
                self.assertEqual(minutes.source(self.work, self.actor)[1].body, self.notes.body)
            with self.assertRaises(PermissionDenied):
                minutes.source(self.work, self.actor, current=False)
        with self.assertRaises(PermissionDenied):
            minutes.projection(self.actor, self.work)

    @override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
                                           'LOCATION': 'minutes-revision'}})
    def test_changed_action_and_new_head_cannot_inherit_verified_minutes(self):
        self.start()
        self.confirm()
        self.advance()
        self.assertEqual(self.work.status, 'verified', self.work.finding)
        previous = minutes.projection(self.actor, self.work)
        self.assertEqual(previous['native']['stage'], 'complete')
        work = type(self.work).objects.select_related('case')
        before = factory_views.listed_presentation(self.actor, work.get(pk=self.work.pk))
        self.assertFalse(before['minutes']['readiness_changed'])
        item = ActionItem.objects.get(case=self.case)
        change_action(self.actor, self.case.pk, item.pk, 'start', self.notes.pk, 'Owner began work', rev(self.case), 1)
        self.assertTrue(minutes.projection(self.actor, self.work)['readiness_changed'])
        after = factory_views.listed_presentation(self.actor, work.get(pk=self.work.pk))
        self.assertTrue(after['minutes']['readiness_changed'])
        self.assertFalse(after['needs_me'])
        new = minutes.correct(self.actor, self.work.pk, self.work.revision, rev(self.case),
                              dict(self.data, meeting_version_id=previous['document'].meeting.current_id),
                              'Reflect the changed meeting actions.')
        self.assertNotEqual(new.source_head_id, self.work.source_head_id)
        with observation_scope():
            self.assertEqual(minutes.confirmation(self.work).pk, previous['confirmation'].pk)
            self.assertEqual(minutes.document(self.work).pk, previous['document'].pk)
            fresh = minutes.projection(self.actor, new)
            self.assertIsNone(fresh['confirmation'])
            self.assertIsNone(fresh['document'])
            self.assertEqual(fresh['native']['stage'], 'confirmation')
