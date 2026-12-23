import copy
import hashlib
import json
from pathlib import Path
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.db import DatabaseError, transaction
from django.test import SimpleTestCase, TestCase, TransactionTestCase
from django.utils import timezone

from adapters.project_archive import SyntheticObjectArchive
from apps.agents.file_draft_reviews import retain
from apps.agents.models import AgentJob, CaseUpload, FileDraftReview
from apps.identity.models import Grant
from apps.pmo import archive_transfer, delivery_closure
from apps.pmo.models import ArchiveCopyFile, ArchiveCopyJob, ArchiveCopyReceipt, SyntheticArchiveObject
from apps.policy.archive_transfer_validators import COMPONENT, VALUE
from apps.policy.operator_drafts import draft_operator_policy
from apps.policy.services import transition
from apps.workflows import factory, factory_archive
from .helpers import rev
from .test_factory_archive import setup, ready


def configured(adapter='synthetic_archive/v1'):
    f = setup()
    ready(f)
    factory.run_until_wait(f.work.pk)
    f.work.refresh_from_db()
    value = json.loads(Path('fixtures/archive-file-transfer.json').read_text())
    value.pop('classification')
    value['adapter']=adapter
    value['operator_id'] = f.actor.pk
    f.transfer_policy = draft_operator_policy(f.actor, f.case.pk, COMPONENT, value,
        f.e['policy_decision'].pk, timezone.now())
    transition(f.actor, f.transfer_policy.pk, 'validated')
    transition(f.actor, f.transfer_policy.pk, 'active')
    return f


def reserve(f, extra=()):
    f.work.refresh_from_db()
    return archive_transfer.reserve(f.actor, f.work.pk, f.work.revision, rev(f.case),
                                    list(f.inventory.values()) + list(extra))


class LostCopyResponse(SyntheticObjectArchive):
    def copy(self, file, data):
        super().copy(file, data)
        raise TimeoutError('Synthetic response lost after the exact object was stored.')


class MissingCopyResponse(SyntheticObjectArchive):
    def copy(self, file, data):
        raise TimeoutError('Synthetic timeout before a store object was confirmed.')


class ArchiveFileTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.f = configured()

    def test_selected_files_through_worker_byte_receipts_native_handover_and_factory_verification(self):
        f = self.f
        self.client.force_login(f.actor)
        api = f'/api/v1/work/{f.work.pk}/archive-files'
        option = self.client.get(api)
        self.assertEqual(option.status_code, 200, option.content)
        keys = option.json()
        self.assertTrue(keys['can_reserve'])
        queued = self.client.post(api, {**{key: keys[key] for key in ('expected_revision', 'case_revision')},
            'source_ids': keys['required_source_ids']}, content_type='application/json')
        self.assertEqual(queued.status_code, 202, queued.content)
        plan = f.work.file_archives.get(pk=queued.json()['plan_id'])
        with self.assertRaisesMessage(ValidationError, 'Confirm every reserved archive file'):
            delivery_closure.current_archive(f.d)
        factory.run_until_wait(f.work.pk)
        f.work.refresh_from_db()
        self.assertEqual(f.work.status, 'waiting', f.work.finding)
        observation=f.work.activities.filter(kind='ACT04').latest('pk').attempts.filter(phase='observed').latest('pk')
        self.assertEqual(observation.result['file_archive']['plan_id'],plan.pk)
        self.assertEqual(len(observation.result['file_archive']['unconfirmed_file_ids']),3)
        self.client.force_login(f.actor)
        self.assertEqual([file['job']['state'] for file in self.client.get(api).json()['files']], ['pending'] * 3)

        def check_progress(adapter, file, data):
            copying = self.client.get(api).json()
            [active] = [row for row in copying['files'] if row['job']['state'] == 'leased']
            self.assertEqual(active['id'], file.pk)
            self.assertIsNone(active['receipt'])
            self.assertFalse(copying['verified'])
            return copy_to_store(adapter, file, data)

        copy_to_store = SyntheticObjectArchive.copy
        with patch.object(SyntheticObjectArchive, 'copy', new=check_progress):
            for job in ArchiveCopyJob.objects.filter(file__plan=plan):
                self.assertTrue(archive_transfer.run_once(job.pk))
        result = archive_transfer.projection(f.actor, f.work)
        self.assertTrue(result['verified'], result['finding'])
        self.assertEqual(result['confirmed'], 3)
        self.assertEqual(ArchiveCopyReceipt.objects.filter(file__plan=plan).count(), 3)
        readback = self.client.get(api).json()
        self.assertTrue(readback['verified'])
        self.assertEqual({item['receipt']['id'] for item in readback['files']},
                         set(ArchiveCopyReceipt.objects.filter(file__plan=plan).values_list('pk', flat=True)))
        self.assertEqual(delivery_closure.current_archive(f.d).pk, plan.archive_id)
        factory.run_until_wait(f.work.pk)
        f.work.refresh_from_db()
        self.assertEqual(f.work.status, 'verified', f.work.finding)
        verified=factory_archive.verify(f.work)
        self.assertEqual(verified['file_archive'], plan.pk)
        self.assertTrue(verified['file_bytes_verified'])
        self.assertFalse(verified['external_bytes_verified'])
        self.assertEqual(verified['verification_scope'],'synthetic_project_file_archive_byte_readback')
        self.client.force_login(f.actor)
        completed = self.client.get(api).json()
        self.assertTrue(completed['verified'])
        self.assertTrue(all(row['receipt'] for row in completed['files']))
        with self.assertRaises(DatabaseError), transaction.atomic():
            plan.files.update(sha256='0' * 64)
        with self.assertRaises(DatabaseError), transaction.atomic():
            ArchiveCopyReceipt.objects.filter(file__plan=plan).delete()

    def test_corrected_inventory_requires_successor_index_and_copies_before_handover(self):
        from apps.pmo.delivery_documents import draft_delivery_document
        f = self.f

        def copy_and_verify(plan):
            for job in ArchiveCopyJob.objects.filter(file__plan=plan):
                self.assertTrue(archive_transfer.run_once(job.pk))
            factory.run_until_wait(f.work.pk)
            f.work.refresh_from_db()
            self.assertEqual(f.work.status, 'verified', f.work.finding)
            self.assertEqual(factory_archive.verify(f.work)['file_archive'], plan.pk)

        old = reserve(f)
        copy_and_verify(old)
        new = f.evidence('technical_document', 'Corrected technical instructions')
        f.inventory = dict(f.inventory, technical_document=new.pk)
        f.source('technical_finalization', evidence=new)
        f.work = factory_archive.correct(f.actor, f.work.pk, f.work.revision, rev(f.case),
                                         f.inventory, 'Use the corrected final document')
        factory.run_until_wait(f.work.pk)
        f.work.refresh_from_db()
        index = delivery_closure.archive_index(f.d)
        self.assertNotEqual(index.pk, old.archive_id)
        self.assertEqual(f.work.status, 'waiting', f.work.finding)
        with self.assertRaises(ValidationError):
            delivery_closure.current_archive(f.d)
        self.client.force_login(f.actor)
        api = f'/api/v1/work/{f.work.pk}/archive-files'
        choices = self.client.get(api).json()
        self.assertTrue(choices['can_reserve'], choices)
        response = self.client.post(api, {'expected_revision': choices['expected_revision'],
            'case_revision': choices['case_revision'], 'source_ids': choices['required_source_ids']},
            content_type='application/json')
        self.assertEqual(response.status_code, 202, response.content)
        successor = f.work.file_archives.get(pk=response.json()['plan_id'])
        self.assertEqual(successor.archive_id, index.pk)
        copy_and_verify(successor)
        self.assertEqual(ArchiveCopyReceipt.objects.filter(file__plan=old).count(), 3)
        data = {kind: f.evidence(kind).pk for kind in ('support_document', 'escalation_document')}
        version = draft_delivery_document(f.actor, f.case.pk, f.d.pk, 'handover', f.t.pk, data, rev(f.case))
        receipt = f.publish(version)
        handover = delivery_closure.acknowledge_handover(f.actor, f.case.pk, f.d.pk, receipt.pk, 'received',
            f.e['requirements'].pk, 'Support received corrected documents', rev(f.case))
        self.assertEqual(handover.snapshot['file_archive']['plan_id'], successor.pk)

    def test_pending_archive_prevents_cancellation_and_expiry_prevents_copy(self):
        plan = reserve(self.f)
        job = ArchiveCopyJob.objects.get(file=plan.files.order_by('pk').first())
        self.assertEqual(factory.cancellation_status(plan.work), 'waiting_effect')
        original = archive_transfer.source_bytes
        with patch.object(timezone, 'now', return_value=timezone.now()) as clock:
            def delayed(file):
                data = original(file)
                clock.return_value = ArchiveCopyJob.objects.get(pk=job.pk).lease_until
                return data
            store = SyntheticObjectArchive()
            with patch.object(archive_transfer, 'source_bytes', delayed), patch.object(store, 'copy') as copy:
                self.assertFalse(archive_transfer.run_once(job.pk, adapter=store))
                copy.assert_not_called()
        self.assertFalse(job.attempts.exists())

    def test_copy_finishing_at_expiry_waits_for_fenced_lookup(self):
        plan = reserve(self.f)
        job = ArchiveCopyJob.objects.get(file=plan.files.order_by('pk').first())

        class SlowStore(SyntheticObjectArchive):
            def copy(self, file, data):
                receipt = super().copy(file, data)
                now.return_value = ArchiveCopyJob.objects.get(pk=job.pk).lease_until
                return receipt

        with patch.object(timezone, 'now', return_value=timezone.now()) as now:
            self.assertFalse(archive_transfer.run_once(job.pk, adapter=SlowStore()))
            job.refresh_from_db()
            self.assertEqual(job.status, 'leased')
            self.assertFalse(job.attempts.exists())
            self.assertFalse(ArchiveCopyReceipt.objects.filter(file=job.file).exists())
            self.assertTrue(archive_transfer.run_once(job.pk))
        self.assertEqual(job.attempts.get().operation, 'lookup')
        self.assertTrue(ArchiveCopyReceipt.objects.filter(file=job.file).exists())

    def test_interrupted_copy_recovers_original_receipt_without_another_copy(self):
        f = self.f
        plan = reserve(f)
        job = ArchiveCopyJob.objects.get(file=plan.files.order_by('pk').first())
        archive_transfer.run_once(job.pk, adapter=LostCopyResponse())
        job.refresh_from_db()
        self.assertEqual(job.status, 'unknown')
        with self.assertRaises(ValidationError):
            archive_transfer.retry_missing(f.actor, job.pk, job.revision)
        self.client.force_login(f.actor)
        url = f'/api/v1/work/{f.work.pk}/archive-files'
        lookup_in_store = SyntheticObjectArchive.lookup

        def check_lookup_progress(adapter, file):
            files = self.client.get(url).json()['files']
            self.assertEqual([row['id'] for row in files if row['job']['state'] == 'leased'], [file.pk])
            return lookup_in_store(adapter, file)

        with patch.object(SyntheticObjectArchive, 'lookup', new=check_lookup_progress):
            self.assertTrue(archive_transfer.run_once(job.pk))
        job.refresh_from_db()
        self.assertEqual(job.status, 'confirmed')
        self.assertIsNone(job.lease_operation)
        self.assertEqual(job.attempts.filter(operation='copy').count(), 1)
        self.assertEqual(job.attempts.filter(operation='lookup').count(), 1)
        self.assertEqual(SyntheticArchiveObject.objects.filter(file=job.file).count(), 1)

    def test_only_confirmed_missing_file_can_be_retried_and_other_files_keep_their_state(self):
        f = self.f
        plan = reserve(f)
        job = ArchiveCopyJob.objects.get(file=plan.files.order_by('pk').first())
        archive_transfer.run_once(job.pk, adapter=MissingCopyResponse())
        job.refresh_from_db()
        self.client.force_login(f.actor)
        url = f'/api/v1/work/{f.work.pk}/archive-files'
        page = self.client.post(url + f'/{job.pk}/recovery', {'action': 'lookup', 'revision': job.revision}, content_type='application/json')
        self.assertEqual(page.status_code, 200, page.content)
        job.refresh_from_db()
        self.assertEqual(job.status, 'missing')
        missing = next(row for row in self.client.get(url).json()['files'] if row['job']['id'] == job.pk)
        self.assertIn('retry', missing['actions'])
        self.assertEqual(missing['job']['state'], 'missing')
        Grant.objects.get_or_create(case=f.case,user=f.operator,action='delivery.archive_files')
        other=archive_transfer.projection(f.operator,f.work)
        other_file=next(file for file in other['files'] if file.job.pk==job.pk)
        self.assertTrue(other_file.can_lookup)
        self.assertFalse(other_file.can_retry)
        with self.assertRaises(ValidationError):
            archive_transfer.retry_missing(f.operator,job.pk,job.revision)
        stale = job.revision
        api = f'/api/v1/work/{f.work.pk}/archive-files/{job.pk}/recovery'
        retried = self.client.post(api, {'revision': job.revision, 'action': 'retry'}, content_type='application/json')
        self.assertEqual(retried.status_code, 200, retried.content)
        self.assertEqual(retried.json()['state'], 'pending')
        with self.assertRaises(ValidationError):
            archive_transfer.retry_missing(f.actor, job.pk, stale)
        archive_transfer.run_once(job.pk)
        self.assertEqual(ArchiveCopyJob.objects.filter(file__plan=plan, status='confirmed').count(), 1)
        self.assertEqual(ArchiveCopyJob.objects.filter(file__plan=plan, status='pending').count(), 2)
        self.assertEqual(job.attempts.filter(operation='copy').count(), 2)

    def test_current_permission_and_policy_changes_hold_copy_but_preserve_prior_receipts(self):
        f = self.f
        plan = reserve(f)
        jobs = list(ArchiveCopyJob.objects.filter(file__plan=plan).order_by('pk'))
        archive_transfer.run_once(jobs[0].pk)
        receipt = ArchiveCopyReceipt.objects.get(file=jobs[0].file)
        Grant.objects.filter(case=f.case, user=f.actor, action='delivery.archive_files').update(active=False)
        archive_transfer.run_once(jobs[1].pk)
        jobs[1].refresh_from_db()
        self.assertEqual(jobs[1].status, 'held')
        self.assertEqual(jobs[1].attempts.latest('pk').outcome, 'held')
        self.assertFalse(SyntheticArchiveObject.objects.filter(file=jobs[1].file).exists())
        self.assertTrue(ArchiveCopyReceipt.objects.filter(pk=receipt.pk).exists())
        self.client.force_login(f.actor)
        page = self.client.get(f'/api/v1/work/{f.work.pk}/archive-files').json()
        self.assertFalse(page['can_reserve'])
        self.assertFalse(any(row['actions'] for row in page['files']))
        transition(f.actor, f.transfer_policy.pk, 'revoked')
        self.assertFalse(archive_transfer.projection(f.actor, f.work)['verified'])

    def test_file_list_reuses_the_reserved_plan_and_loads_metadata_only(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        f = self.f
        reserve(f)
        with CaptureQueriesContext(connection) as captured:
            state = archive_transfer.projection(f.actor, f.work)
        self.assertEqual(state['total'], 3)
        self.assertEqual(sum(group['total'] for group in state['groups']), 3)
        self.assertEqual({group['label'] for group in state['groups']}, {'Planning', 'Delivery and acceptance'})
        plan_reads = [query for query in captured.captured_queries if 'FROM "pmo_archivecopyplan"' in query['sql']]
        self.assertEqual(len(plan_reads), 1)
        self.assertFalse(any('pmo_syntheticarchiveobject' in query['sql'] for query in captured.captured_queries))

    def test_archive_detail_reuses_pure_provenance_reads_and_mutations_recheck_current_authority(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        f = self.f
        plan = reserve(f)
        job = plan.files.order_by('pk').first().job
        archive_transfer.run_once(job.pk, adapter=LostCopyResponse())
        self.client.force_login(f.actor)
        url = f'/api/v1/work/{f.work.pk}/archive-files'
        with CaptureQueriesContext(connection) as captured:
            page = self.client.get(url)
        self.assertEqual(page.status_code, 200)
        self.assertTrue(any('lookup' in row['actions'] for row in page.json()['files']))
        print('PSL_ARCHIVE_DETAIL_QUERIES=' + str(len(captured)), flush=True)
        self.assertLess(len(captured), 1800)
        job.refresh_from_db()
        self.assertEqual(self.client.post(url + f'/{job.pk}/recovery', {'action': 'lookup', 'revision': job.revision}, content_type='application/json').status_code, 200)
        self.assertEqual(job.attempts.filter(operation='lookup').count(), 1)
        Grant.objects.filter(case=f.case, user=f.actor, action='delivery.archive_files').update(active=False)
        denied = self.client.post(url + f'/{job.pk}/recovery', {'action': 'lookup', 'revision': job.revision}, content_type='application/json')
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(job.attempts.filter(operation='lookup').count(), 1)

    def test_actual_reviewed_upload_attachment_is_copied_with_its_source(self):
        f = self.f
        data = b'%PDF-1.4\nSynthetic private archive attachment\n%%EOF\n'
        sha = hashlib.sha256(data).hexdigest()
        upload = CaseUpload.objects.create(case=f.case, actor=f.actor, name='synthetic-archive.pdf',
                                          key=sha, sha256=sha, size=len(data))
        job = AgentJob.objects.create(upload=upload, actor=f.actor, role='A08', status='draft', result={
            'source_sha256': sha, 'summary': 'Synthetic attachment review.',
            'quotes': ['Synthetic private archive attachment'], 'gaps': [], 'model': 'synthetic-provider',
        })
        retain(f.actor, f.case, job.pk, {'note': 'Synthetic human accepts the exact attachment draft.'})
        review = FileDraftReview.objects.get(job=job)
        plan = reserve(f, [review.evidence_id])
        with patch('adapters.case_uploads.read', return_value=data) as read_store:
            for copy_job in ArchiveCopyJob.objects.filter(file__plan=plan):
                archive_transfer.run_once(copy_job.pk)
        self.assertEqual(read_store.call_count, 1)
        self.assertEqual(plan.files.count(), 5)
        archived = SyntheticArchiveObject.objects.get(file__plan=plan, file__upload=upload)
        self.assertEqual(bytes(archived.data), data)
        self.assertTrue(archive_transfer.projection(f.actor, f.work)['verified'])

    def test_store_rules_save_as_draft_and_bad_sources_do_not_reserve_effects(self):
        f = self.f
        self.client.force_login(f.actor)
        page = self.client.post(f'/api/v1/work/{f.work.pk}/archive-files/rules', {
            'case_revision': rev(f.case), 'adapter': 'synthetic_archive/v1', 'operator_id': f.actor.pk,
            'max_files': 20, 'max_bytes': 1048576, 'lease_seconds': 30, 'evidence_id': f.e['policy_decision'].pk},
            content_type='application/json')
        self.assertEqual(page.status_code, 201, page.content)
        from apps.policy.models import Configuration
        draft = Configuration.objects.filter(case=f.case, component=COMPONENT).latest('pk')
        self.assertNotEqual(draft.pk, f.transfer_policy.pk)
        self.assertEqual(draft.states.latest('pk').state, 'draft')
        with self.assertRaises(ValidationError):
            reserve(f, [99999999])
        self.assertFalse(ArchiveCopyJob.objects.exists())

    def test_missing_store_rules_hold_only_copy_and_show_plain_owner_controls(self):
        f=self.f
        transition(f.actor,f.transfer_policy.pk,'revoked')
        f.work.refresh_from_db()
        self.client.force_login(f.actor)
        url = f'/api/v1/work/{f.work.pk}/archive-files'
        options = self.client.get(url).json()
        self.assertFalse(options['can_reserve'])
        self.assertTrue(options['finding'])
        page = self.client.post(url, {'expected_revision': f.work.revision, 'case_revision': rev(f.case),
                               'source_ids': list(f.inventory.values())}, content_type='application/json')
        self.assertEqual(page.status_code, 422, page.content)
        self.assertFalse(ArchiveCopyJob.objects.exists())
        self.assertIsNotNone(delivery_closure.current_archive(f.d))


class ArchiveFileConcurrencyTests(TransactionTestCase):
    def test_competing_workers_copy_one_exact_file_once(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from django.db import close_old_connections, connections

        f = configured()
        plan = reserve(f)
        job = ArchiveCopyJob.objects.get(file=plan.files.order_by('pk').first())
        barrier = Barrier(2)

        def copy_file(_):
            close_old_connections()
            try:
                barrier.wait(timeout=20)
                return archive_transfer.run_once(job.pk)
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(copy_file, range(2)))
        self.assertEqual(results.count(True), 1)
        self.assertEqual(SyntheticArchiveObject.objects.filter(file=job.file).count(), 1)
        self.assertEqual(ArchiveCopyReceipt.objects.filter(file=job.file).count(), 1)


class ArchiveFileValidatorTests(SimpleTestCase):
    def test_transfer_limits_provider_and_operator_are_typed(self):
        from apps.documents.contracts import validate

        base = {'adapter': 'synthetic_archive/v1', 'operator_id': 1, 'max_files': 10,
                'max_bytes': 1024, 'lease_seconds': 30}
        validate(VALUE, base)
        for changes in [{'max_files': 0}, {'max_bytes': '1024'}, {'operator_id': True}, {'adapter': 'unreviewed'}]:
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                validate(VALUE, {**copy.deepcopy(base), **changes})

    def test_private_store_uses_conditional_copy_and_exact_byte_readback(self):
        from contextlib import contextmanager
        from io import BytesIO
        from types import SimpleNamespace
        from unittest.mock import Mock
        from adapters.project_archive import PrivateObjectArchive, object_key

        data = b'Synthetic immutable archive source.'
        file = SimpleNamespace(pk=7, plan_id=3, sha256=hashlib.sha256(data).hexdigest(), size=len(data),
            plan=SimpleNamespace(work=SimpleNamespace(case_id='synthetic-case')))
        client = Mock()
        client.get_object.return_value = {'Body': BytesIO(data)}

        @contextmanager
        def store():
            yield client, 'synthetic-private-store'

        with patch('adapters.case_uploads.storage_client', store):
            result = PrivateObjectArchive().copy(file, data)
        self.assertEqual(result, {'object_key': object_key(file), 'sha256': file.sha256, 'size': len(data)})
        client.put_object.assert_called_once_with(Bucket='synthetic-private-store', Key=object_key(file),
            Body=data, ContentType='application/octet-stream', IfNoneMatch='*')
