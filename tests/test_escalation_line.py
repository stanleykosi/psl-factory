"""Line 9 (escalation), 9 Dec 2026: one-step start, Tola's draft, the PMO Lead's review, the PM's recorded send.

Real services and PostgreSQL. The person picks the issue and where it goes; the reason, request, template and reference are the
project's. A returned note goes back to Tola with the reviewer's note. Where sending is not set up the PM records the send.
"""
import uuid
from datetime import timedelta
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from apps.documents.models import Publication
from apps.pmo.models import EscalationRequest, EscalationSentRecord
from apps.workflows import factory_escalation as domain, factory_escalation_sent as sent, factory_escalation_start as start_line

from .document_helpers import artifact
from .helpers import rev
from .test_factory_escalation import FactoryEscalationTests as Base


class EscalationLineTests(TestCase):
    """The same project, policy and people as the escalation diagnostics; only the line's own steps are exercised here."""

    def setUp(self):
        Base.setUp(self)
        # The organisation's template is copied onto a real project at the start; the diagnostics project uses its own.
        patcher = patch('apps.pmo.escalation_template.ensure', return_value=self.t)
        patcher.start()
        self.addCleanup(patcher.stop)

    advance = Base.advance
    decision = Base.decision
    review = Base.review

    def raise_it(self, destination='client', key='L9-1', reason='The client has not answered for two weeks.'):
        self.w = start_line.raise_escalation(self.a, self.c.pk, key, self.state.issue_id, destination, reason, rev(self.c))
        self.r = EscalationRequest.objects.filter(profile__state__issue_id=self.w.request['issue']).latest('pk')
        return self.w

    def record(self, key):
        self.w.refresh_from_db()
        return sent.record_sent(self.a, self.w.pk, self.w.revision, rev(self.c), 'Client sponsor', 'email', 'sponsor@example.test',
                                timezone.localdate(), key)

    def test_one_step_start_lists_the_issue_and_refuses_a_second_escalation(self):
        rows = start_line.options(self.a, self.c)
        self.assertEqual([r['can_escalate'] for r in rows if r['id'] == self.state.issue_id], [True])
        self.assertIn('issue', start_line.suggestion(self.a, self.c, self.state.issue_id, 'client')['reason'].lower())
        self.raise_it()
        self.assertEqual(self.r.target, 'Client')
        self.assertEqual(self.r.note, 'The client has not answered for two weeks.')
        busy = [r for r in start_line.options(self.a, self.c) if r['id'] == self.state.issue_id][0]
        self.assertFalse(busy['can_escalate'])
        self.assertEqual(busy['work_id'], self.w.pk)

    def test_refusals_say_what_is_wrong(self):
        for destination, reason, said in (('client', '   ', 'Say why'), ('elsewhere', 'Why', 'inside PSL or to the client'),
                                          ('client', 'x' * 2001, '2000')):
            with self.assertRaisesMessage(ValidationError, said):
                start_line.raise_escalation(self.a, self.c.pk, 'L9-bad', self.state.issue_id, destination, reason, rev(self.c))
        self.raise_it(key='L9-ok')
        with self.assertRaisesMessage(ValidationError, 'already being escalated'):
            start_line.raise_escalation(self.a, self.c.pk, 'L9-dup', self.state.issue_id, 'client', 'Again', rev(self.c))
        self.assertEqual(EscalationRequest.objects.count(), 1)

    def test_success_start_draft_review_recorded_send_verified(self):
        with patch('apps.pmo.sow_sent.sending_set_up', return_value=False):
            self.raise_it()
            self.advance()
            self.decision()
            self.advance()
            version = domain.document(self.w)
            self.assertIsNotNone(version, self.w.finding)
            self.review()
            self.advance()
            self.assertNotEqual(self.w.status, 'verified')
            self.assertFalse(Publication.objects.filter(factory_work=self.w).exists())
            self.assertTrue(sent.uses_record(self.w))
            with self.assertRaises(ValidationError):
                sent.record_sent(self.a, self.w.pk, self.w.revision, rev(self.c), '', 'email', '', timezone.localdate(), uuid.uuid4())
            with self.assertRaises(ValidationError):
                sent.record_sent(self.a, self.w.pk, self.w.revision, rev(self.c), 'Client', 'email', '',
                                 timezone.localdate() + timedelta(days=2), uuid.uuid4())
            with self.assertRaises(ValidationError):
                sent.record_answer(self.a, self.w.pk, self.w.revision, rev(self.c), 'Thanks', timezone.localdate())
            row = self.record(uuid.uuid4())
            self.assertEqual(row.version_id, version.pk)
            self.advance()
            self.assertEqual(self.w.status, 'verified', self.w.finding)
            proof = domain.verify(self.w)
            self.assertEqual(proof['sent_record'], row.pk)
            self.assertFalse(proof['issue_resolution_verified'])
            self.assertFalse(proof['external_delivery_verified'] if 'external_delivery_verified' in proof else False)
            self.assertIsNotNone(sent.why_not_record(self.a, self.w, version))
            self.w.refresh_from_db()
            sent.record_answer(self.a, self.w.pk, self.w.revision, rev(self.c), 'The client will reply on Monday.', timezone.localdate())
            self.assertEqual([a['text'] for a in sent.client_answers(self.w)], ['The client will reply on Monday.'])

    def test_without_a_record_the_work_waits_and_says_what_is_missing(self):
        with patch('apps.pmo.sow_sent.sending_set_up', return_value=False):
            self.raise_it()
            self.advance()
            self.decision()
            self.advance()
            self.review()
            self.advance()
            self.assertNotEqual(self.w.status, 'verified')
            self.assertFalse(EscalationSentRecord.objects.exists())
            self.assertIn('record that the note was sent', domain.report(self.w).get('finding', '') + (self.w.finding or ''))

    def test_returned_note_goes_back_to_tola_with_the_note_and_the_new_version_needs_its_own_review_and_send(self):
        # On a real project the organisation's return rule is put on the project at the start (apps/policy/return_rule); this one is bare.
        artifact(self.a, self.c, 'D05.decision_action_matrix', 'schema:psl/decision-actions/v1',
                 {'rules': [{'role': 'PMO Lead', 'actions': ['return']}]}, self.owner)
        with patch('apps.pmo.sow_sent.sending_set_up', return_value=False):
            self.raise_it()
            self.advance()
            self.decision()
            self.advance()
            first = domain.document(self.w)
            self.review('return')
            self.advance()
            self.assertEqual(first.reviews.get().verdict, 'return')
            with self.assertRaises(ValidationError):
                domain.request_redraft(self.a, self.w.pk, self.w.revision, rev(self.c), '  ')
            domain.request_redraft(self.a, self.w.pk, self.w.revision, rev(self.c), 'Lead with the missed 4 December date.')
            self.advance()
            second = domain.document(self.w)
            self.assertNotEqual(first.pk, second.pk)
            self.review()
            self.advance()
            self.assertNotEqual(self.w.status, 'verified')
            row = self.record(uuid.uuid4())
            self.assertEqual(row.version_id, second.pk)
            self.advance()
            self.assertEqual(self.w.status, 'verified', self.w.finding)
            self.assertEqual(first.reviews.get().verdict, 'return')

    # 10 Dec 2026 (live round 2, group B): escalating needs no note, the note is a short letter, Send speaks plainly.
    def test_escalating_needs_no_note_but_return_and_refuse_do(self):
        self.raise_it()
        self.advance()
        for verdict in ('return', 'reject'):
            self.w.refresh_from_db()
            with self.assertRaisesMessage(ValidationError, 'rationale'):
                domain.decide(self.a, self.w.pk, self.w.revision, rev(self.c), self.r.pk, 'Head of PMO', verdict, '')
        self.w.refresh_from_db()
        row = domain.decide(self.a, self.w.pk, self.w.revision, rev(self.c), self.r.pk, 'Head of PMO', 'approve', '')
        self.assertEqual((row.verdict, row.note), ('approve', ''))

    def test_the_note_is_a_short_letter_with_a_plain_subject_and_no_repeats(self):
        from apps.core.factory_api.escalations import LETTER, letter_sections
        with patch('apps.pmo.sow_sent.sending_set_up', return_value=False):
            self.raise_it()
            self.advance()
            self.decision('approve')
            self.advance()
            version = domain.document(self.w)
        self.assertIsNotNone(version, self.w.finding)
        self.assertEqual(version.document.title, f'{self.c.title}: {self.state.title}')
        self.assertNotIn('escalate to', version.document.title)
        sections = letter_sections(version.payload['sections'])
        headings = [s['heading'] for s in sections]
        self.assertEqual(headings, [LETTER[k] for k in LETTER if LETTER[k] in headings])
        self.assertEqual(headings[0], 'In short')
        self.assertFalse(any('_' in h for h in headings))
        self.assertLessEqual(len(sections), 7)
        texts = [s['text'] for s in sections]
        self.assertEqual(len(texts), len(set(texts)))
        self.assertTrue(texts[0].startswith('Hello,'))
        self.assertTrue(texts[-1].rstrip().endswith(self.a.get_full_name() or self.a.username))
        self.assertFalse(any('Unknown:' in t or 'coverage gap' in t for t in texts))

    def test_send_station_next_step_is_plain(self):
        with patch('apps.pmo.sow_sent.sending_set_up', return_value=True):
            self.raise_it()
            self.advance()
            self.decision()
            self.advance()
            self.review()
            text = domain.projection(self.a, self.w)['next_action']
        self.assertNotIn('Reserve', text)
        self.assertNotIn('configured recipients', text)
        self.assertNotIn('Tola is reading', text)
