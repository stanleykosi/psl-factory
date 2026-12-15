"""Synthetic Intuit HTTP responses with the real selection, transport checks and isolated parser."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from email.message import Message
import hashlib
from io import BytesIO
import json
from threading import Barrier, Event, Lock
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from adapters import quickbooks_files as files
from adapters import quickbooks_reports as qb


class AttachmentReads(SimpleTestCase):
    def setUp(self):
        self.rows, self.documents, self.calls = [], {}, []
        response = {'QueryResponse': {'Attachable': self.rows}}
        self.query = self.enterContext(patch.object(qb, '_get', return_value=response))
        self.transport = SimpleNamespace(open=self.open)
        self.enterContext(patch.object(files, 'build_opener', return_value=self.transport))

    def add(self, data=b'Invoice 2024', *, name='Books.txt', mime='text/plain', size=None):
        key = str(len(self.rows) + 1)
        url = f'https://{files.HOST}/download/{key}?temporary=hidden'
        row = dict(Id=key, FileName=name, ContentType=mime, Size=len(data) if size is None else size,
                   TempDownloadUri=url, Note='private note')
        self.rows.append(row)
        self.documents[url] = mime, data
        return url

    def open(self, request, timeout):
        self.assertEqual(request.get_method(), 'GET')
        self.assertIsNone(request.get_header('Authorization'))
        self.assertEqual(timeout, 9)
        self.calls.append(request.full_url)
        mime, content = self.documents[request.full_url]
        if isinstance(content, Exception):
            raise content
        response = BytesIO(content)
        response.status = 200
        response.headers = Message()
        response.headers['Content-Type'] = mime
        return response

    def read(self, first=0, count=5, pin=''):
        return files.inspect_page(('sandbox', '123'), 'fixture-token', 101, first, count, pin)

    def test_overlapping_pages_share_three_slots_and_two_isolated_parsers(self):
        # Rendezvous forces real overlap without measuring machine speed. A
        # serial implementation breaks the barrier instead of hanging the suite.
        for _ in range(6):
            self.add()
        counts, live, peak, lock = Counter(), Counter(), Counter(), Lock()

        def observe(kind, slots, call):
            first = Barrier(slots, timeout=10)

            def run(*args, **kwargs):
                if kind == 'parser':
                    self.assertEqual(args[0][1:3], ['-I', '-B'])
                    self.assertEqual(kwargs['env'], {})
                    self.assertNotIn('temporary=', repr(args))
                    self.assertNotIn('fixture-token', repr(args))
                with lock:
                    counts[kind] += 1
                    join = counts[kind] <= slots
                    live[kind] += 1
                    peak[kind] = max(peak[kind], live[kind])
                try:
                    if join:
                        first.wait()
                    return call(*args, **kwargs)
                finally:
                    with lock:
                        live[kind] -= 1
            return run

        self.transport.open = observe('download', 3, self.open)
        parser = observe('parser', 2, files.subprocess.run)
        with patch.object(files.subprocess, 'run', parser), ThreadPoolExecutor(max_workers=2) as pool:
            pending = [pool.submit(self.read, start, 3) for start in (0, 3)]
            items = [item for page in pending for item in page.result()['items']]
        self.assertEqual(peak, {'download': 3, 'parser': 2})
        self.assertEqual(counts, {'download': 6, 'parser': 6})
        self.assertEqual([item['position'] for item in items], list(range(101, 107)))
        self.assertTrue(all(not item['issue'] and item['themes'] == ['invoices'] for item in items))

    def test_later_read_finishes_first_without_reordering_or_retrying_a_failure(self):
        self.add()
        slow = self.add(b'Vendor 2021', name='  April\n \u202e ledger.TXT  ')
        failed = self.add()
        self.documents[failed] = 'text/plain', TimeoutError()
        fast = self.add(b'Invoice 2025 private text')
        self.add()
        pin = files.fingerprint([qb._project('Attachable', row) for row in self.rows])
        started, finished = Barrier(3, timeout=10), Event()

        def fetch(request, timeout):
            started.wait()
            if request.full_url == slow:
                self.assertTrue(finished.wait(10))
            return self.open(request, timeout)

        process = files.subprocess.run

        def parse(*args, **kwargs):
            result = process(*args, **kwargs)
            if kwargs['input'] == self.documents[fast][1]:
                finished.set()
            return result

        self.transport.open = fetch
        with patch.object(files.subprocess, 'run', parse):
            result = self.read(1, 3, pin)
        self.assertEqual((result['fingerprint'], result['page_size']), (pin, 5))
        first, second, third = result['items']
        self.assertEqual([item['position'] for item in result['items']], [102, 103, 104])
        self.assertEqual(first['name'], 'April ledger.TXT')
        self.assertEqual(first['sha256'], hashlib.sha256(b'Vendor 2021').hexdigest())
        self.assertEqual(second['issue'], files.INVALID)
        self.assertNotIn('sha256', second)
        self.assertEqual(third['years'], ['2025'])
        self.assertCountEqual(self.calls, [slow, failed, fast])
        for secret in ['fixture-token', 'temporary=', 'private note', 'private text', files.HOST]:
            self.assertNotIn(secret, json.dumps(result))

    def test_failed_request_keeps_its_reservation_but_skipped_rows_do_not(self):
        mib = 1024 * 1024
        self.add(name='Photo.png', mime='image/png', size=16 * mib)
        self.add(size=16 * mib + 1)
        failed = self.add(size=16 * mib)
        self.documents[failed] = 'text/plain', ConnectionResetError()
        self.add(size=8 * mib + 1)
        last = self.add(b'Bank statement 2022')
        rows = self.read()['items']
        exceeded = 'This file exceeds the reading limit for this request.'
        self.assertEqual([r['issue'] for r in rows], [files.INVALID, exceeded, files.INVALID, exceeded, ''])
        self.assertEqual(rows[-1]['themes'], ['banking'])
        self.assertCountEqual(self.calls, [failed, last])

    def test_invalid_documents_and_changed_payloads_leave_other_results_intact(self):
        broken = self.add(b'Not a PDF', name='Fake.pdf', mime='application/pdf')
        short = self.add(b'ABC', size=10)
        extra = self.add(b'ABC', size=2)
        mismatch = self.add()
        self.documents[mismatch] = 'application/octet-stream', b'Invoice 2024'
        blank = self.add(b'   \n')
        rows = self.read()['items']
        for item in rows[:4]:
            self.assertEqual(item['issue'], files.INVALID)
            self.assertNotIn('sha256', item)
        self.assertEqual(rows[4]['coverage'], 'Text')
        self.assertIn('No readable text', rows[4]['issue'])
        self.assertCountEqual(self.calls, [broken, short, extra, mismatch, blank])

    def test_changed_unselected_row_invalidates_the_whole_page_before_any_download(self):
        self.add()
        self.add()
        pin = files.fingerprint([qb._project('Attachable', row) for row in self.rows])
        self.rows[1]['FileName'] = 'Changed.txt'
        with self.assertRaisesRegex(qb.Unavailable, '^file_changed$'):
            self.read(0, 1, pin)
        self.assertEqual(self.calls, [])
        self.query.assert_called_once()
        with self.assertRaises(ValueError):
            self.read(count=6)
        self.query.assert_called_once()

    def test_no_network_for_filtered_metadata_or_a_foreign_download_authority(self):
        self.add(name='Hidden.pdf', mime='text/plain')
        self.add(size=True)
        self.add(size=0)
        self.add()
        self.rows[-1]['Id'] = ''
        self.add()
        self.rows[-1]['TempDownloadUri'] = 'https://foreign.invalid/file'
        rows = self.read()['items']
        self.assertEqual([row['issue'] for row in rows], [files.INVALID] * 5)
        self.assertEqual(self.calls, [])
