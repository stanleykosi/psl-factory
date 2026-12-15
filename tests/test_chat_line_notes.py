"""A PM can replace stale notes, without revising the meeting until it is checked again."""
from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from apps.agents import chat_lines
from apps.identity.models import Grant
from apps.workflows import factory_minutes
from tests import test_factory_minutes
from tests.test_chat_lines import ask, conversation
from tests.upload_helpers import stored_upload


class Notes(TestCase):
    setUp = test_factory_minutes.FactoryMinutesTests.setUp
    start = test_factory_minutes.FactoryMinutesTests.start
    advance = test_factory_minutes.FactoryMinutesTests.advance
    fields = test_factory_minutes.FactoryMinutesTests.fields
    confirm = test_factory_minutes.FactoryMinutesTests.confirm

    def expired(self):
        self.start()
        self.advance()
        self.confirm()
        self.enterContext(patch('django.utils.timezone.now', return_value=timezone.now() + timedelta(days=2)))
        self.advance()
        return conversation(self.actor, self.case, 'tola')

    def test_current_cannot_be_replaced_then_confirmed_meeting_retained_as_predecessor(self):
        self.start()
        room = conversation(self.actor, self.case, 'tola')
        current = ask(room, 'Replace meeting notes')
        self.assertEqual(current.status, 'On hold', current.answer)
        self.advance()
        self.confirm()
        self.work.refresh_from_db()
        previous = factory_minutes.confirmation(self.work).data['meeting_version']
        with patch('django.utils.timezone.now', return_value=timezone.now() + timedelta(days=2)):
            self.advance()
            notes = ask(room, 'Show meeting notes')
            self.assertIn('Replace meeting notes', notes.suggestions, notes.answer)
            prompt = ask(room, 'Replace meeting notes', notes)
            self.assertEqual(prompt.upload_case_id, str(self.case.pk), prompt.answer)
            upload = stored_upload(self, self.case, self.actor, 'minutes.txt', b'Sample source. Check the delivery dates.')
            self.assertTrue(chat_lines.needs_worker(room, 'Attached', {**prompt.state, 'attachments': [upload.pk]}))
            checked = ask(room, 'Attached', prompt, files=[upload.pk])
            self.assertIn('Check the delivery dates', checked.answer)
            self.assertIn('Confirm notes renewal', checked.answer)
            self.assertTrue(chat_lines.current(room, checked.state))
            self.assertTrue(chat_lines.needs_worker(room, 'Confirm notes renewal', checked.state))
            with patch('adapters.case_uploads.put'):
                saved = ask(room, 'Confirm notes renewal', checked)
            self.assertEqual(saved.work_id, self.work.pk, saved.answer)
            self.work.refresh_from_db()
            data, note, _ = factory_minutes.source(self.work, self.actor, False)
            self.assertEqual(data['meeting_version_id'], previous)
            self.assertNotEqual(note.pk, self.notes.pk)
            self.assertFalse(chat_lines.current(room, checked.state))
            self.assertFalse(factory_minutes.confirmation(self.work))
            self.assertIn('Check meeting details', ask(room, 'Show meeting notes', saved).suggestions)

    def test_revoked_manage_grant_stops_renewal(self):
        room = self.expired()
        proposal = ask(room, 'Replace meeting notes')
        self.assertEqual(proposal.upload_case_id, str(self.case.pk), proposal.answer)
        Grant.objects.filter(case=self.case, user=self.actor, action='factory.manage').update(active=False)
        self.assertFalse(chat_lines.current(room, proposal.state))
        result = ask(room, 'Replace meeting notes')
        self.assertFalse(result.upload_case_id)
        self.assertEqual(factory_minutes.source(self.work, self.actor, False)[1].pk, self.notes.pk)
