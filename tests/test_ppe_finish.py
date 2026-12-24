"""The asset line can be reviewed from the screen: no reason to approve, the register file is its own evidence, one version per file.

Real services and PostgreSQL. Only the model's reading of the file is supplied; every name and amount is made up.
"""
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, TransactionTestCase

from apps.finance import ppe, register_file
from apps.finance.models import ScheduleWork

from .helpers import rev
from .ppe_helpers import capture, fixture


class AssetFinishTests(TestCase):
    def setUp(self):
        self.f = fixture()

    def upload(self, content=b'sample register', name='sample-register.csv', item='Sample laptop'):
        rows = [{'row': 1, 'item': item, 'category': 'Equipment', 'cost': '900', 'bought': '2026-09-02', 'disposed': None,
                 'quote': f'{item},Equipment,900,2026-09-02'}]
        with patch('apps.agents.register_reader.read', return_value=(rows, [], rows[0]['quote'])):
            return register_file.capture(self.f['actor'], self.f['case'], '2026-10', SimpleUploadedFile(name, content), 100000)

    def decide(self, work, verdict, note='', evidence_id=None, purpose='register'):
        return ppe.review(self.f['reviewer'], self.f['case'].pk, work.pk, purpose, verdict, evidence_id, note, rev(self.f['case']))

    def test_approving_needs_no_reason_and_sending_back_does(self):
        work = capture(self.f, reference='asset-register-second')
        proof = self.f['e']['finance_review'].pk
        with self.assertRaisesMessage(ValidationError, 'evidenced explanation'):
            self.decide(work, 'return', '', proof)
        self.assertEqual(self.decide(work, 'approve', '  ', proof).note, 'Approved')

    def test_a_file_register_is_reviewed_with_the_file_attached_for_the_reviewer(self):
        work = self.upload()
        self.assertEqual(register_file.attached_words(work), 'sample-register.csv, as Chidi read it, with the details saved in register version 1')
        decided = self.decide(work, 'approve')
        self.assertEqual((decided.evidence.kind, decided.evidence.source), ('finance_review', register_file.DECISION_SOURCE))
        self.assertIn('sample-register.csv', decided.evidence.body)

    def test_a_register_not_read_from_a_file_still_needs_its_evidence_chosen(self):
        work = capture(self.f, reference='asset-register-second')
        self.assertIsNone(register_file.attached_words(work))
        with self.assertRaisesMessage(ValidationError, 'Choose a Finance review record'):
            self.decide(work, 'approve')

    def test_replay_and_old_attachments_follow_the_exact_file_evidence(self):
        from apps.core.services import add_evidence
        original = self.upload()
        other = capture(self.f, body=original.payload, reference=original.reference, undated=True)
        self.assertNotEqual(original.pk, other.pk)
        self.assertEqual(self.upload().pk, original.pk)
        for i in range(21):
            add_evidence(self.f['actor'], self.f['case'].pk, register_file.READING, '{}', f'hub-register:2026-09:{i}')
        self.assertEqual(register_file.reading_for(original)['file'], 'sample-register.csv')
        self.assertIsNone(register_file.reading_for(other))

    def test_the_same_file_twice_makes_no_second_version(self):
        first = self.upload()
        versions = ScheduleWork.objects.filter(case=self.f['case'], reference=first.reference)
        self.assertEqual(self.upload().pk, first.pk)
        self.assertEqual(versions.count(), 1)
        changed = self.upload(b'sample register, corrected', item='Sample screen')
        self.assertEqual((changed.version, versions.count()), (2, 2))
        # going back to the first file is a change too
        self.assertEqual(self.upload().version, 3)


class ConcurrentRegisterTests(TransactionTestCase):
    def test_two_readers_capture_only_one_version(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from django.db import connections
        f = fixture()
        both_read = Barrier(2, timeout=30)

        def read(name, data):
            both_read.wait()
            return [dict(row=1, item='Laptop', category='Equipment', cost='900', bought='2026-09-02',
                         disposed=None, quote='Laptop,Equipment,900,2026-09-02')], [], 'Laptop'

        def upload(_):
            try:
                file = SimpleUploadedFile('assets.csv', b'same register')
                return register_file.capture(f['actor'], f['case'], '2026-10', file, 100000).pk
            finally:
                connections.close_all()

        with patch('apps.agents.register_reader.read', side_effect=read), ThreadPoolExecutor(2) as pool:
            first, second = pool.map(upload, range(2))
        self.assertEqual(first, second)
        self.assertEqual(ScheduleWork.objects.get(case=f['case'], reference='asset-register-2026-10').pk, first)
