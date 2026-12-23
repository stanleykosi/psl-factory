"""Native PostgreSQL application tests; execution requires coordinator clearance."""
import copy
import json
from unittest.mock import patch
from django.test import Client, TransactionTestCase
from django.core.exceptions import ValidationError, PermissionDenied
from apps.core.evidence_access import public_evidence, public_timeline
from apps.finance import quickbooks_read as service
from apps.finance.models import LedgerCheck, LedgerDecision
from apps.identity.models import Grant
from apps.policy.ledger_validators import RULES
from adapters import quickbooks_online as adapter
from .helpers import rev
from .ledger_helpers import fixture, capture, policy


class QBOFixtureMixin:
    def setUp(self):
        self.f = fixture()
        self.f['v']['source'].update(realm='123', entity='Invoice', target_reference='42')
        self.f['v']['rules'].update(realm='123', entity='Invoice')
        policy(self.f, RULES, self.f['v']['rules'])
        self.lineage = capture(self.f)
        self.binding = dict(enabled=True, environment='sandbox', realm='123', entity='Invoice',
                            minor_version='75', credential_ref='secret:qbo', credential_revision='v1',
                            principal_ref='principal:synthetic')
        self.override = self.settings(QUICKBOOKS_READS={'optional':self.binding},
                                      READINESS_SECRET_REFS={'secret:qbo':{'env':'SYNTHETIC_QBO_TEST','revision':'v1'}})
        self.override.enable()
        self.addCleanup(self.override.disable)
        self.env = patch.dict('os.environ', {'SYNTHETIC_QBO_TEST':'synthetic-test-token'})
        self.env.start()
        self.addCleanup(self.env.stop)

    def reserve(self):
        return service.reserve(self.f['actor'], self.f['case'].pk, self.lineage.pk, 'optional')

    def execute(self, intent, during=None, status=200):
        def send(url, token):
            if during: during()
            return status, 'application/json', json.dumps({'Invoice':{'Id':'42','SyncToken':'0','TxnDate':'2026-11-07'}}).encode()
        def read(*args): return adapter.read(*args, send=send)
        with patch.object(service, 'read', side_effect=read):
            return service.execute(self.f['actor'], self.f['case'].pk, intent.pk)


class NativeQBOReadTests(QBOFixtureMixin, TransactionTestCase):
    def test_credential_failure_after_claim_is_terminal_and_not_replayed(self):
        intent = self.reserve()
        original = service.claim
        def claim(*args):
            result = original(*args)
            import os
            os.environ['SYNTHETIC_QBO_TEST'] = 'different'
            return result
        with patch.object(service, 'claim', side_effect=claim), patch.object(service, 'read') as read:
            result = service.execute(self.f['actor'],self.f['case'].pk,intent.pk)
            read.assert_not_called()
        self.assertEqual(json.loads(result.body)['observation']['status'],'credential_failure_before_dispatch')
        self.assertNotIn('different', result.body)
        with self.assertRaises(ValidationError):
            self.execute(intent)

    def test_history_query_count_is_independent_of_population(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        def measure():
            with CaptureQueriesContext(connection) as queries:
                rows = service.visible(self.f['actor'],self.f['case'])
            return len(queries), len(rows)
        self.execute(self.reserve())
        first, size = measure()
        for _ in range(4):
            self.execute(self.reserve())
        second, more = measure()
        self.assertEqual((size, more), (2,10))
        self.assertLessEqual(second, first)

    def test_atomic_company_budget_shared_by_http_and_invoice_reads(self):
        from apps.finance import quickbooks_budget as budget
        from adapters.quickbooks_limits import CompanyBudget
        from concurrent.futures import ThreadPoolExecutor
        from django.db import connections
        company = ('sandbox','123')
        def acquire(_):
            try:
                return budget.acquire(company)
            finally:
                connections.close_all()
        with patch.object(budget, 'REQUESTS_PER_MINUTE', 2), ThreadPoolExecutor(4) as pool:
            self.assertEqual(list(pool.map(acquire,range(4))).count(0),2)
        self.assertEqual(budget.acquire(('production','123')),0)
        handler = CompanyBudget(company, ValidationError)
        from types import SimpleNamespace
        handler.https_response(None, SimpleNamespace(status=429,headers={'Retry-After':'137'}))
        self.assertGreater(budget.acquire(company),130)
        with self.assertRaises(ValidationError):
            self.execute(self.reserve())

    def test_read_link_is_not_finance_verification(self):
        intent = self.reserve()
        result = self.execute(intent)
        body = json.loads(result.body)
        self.assertEqual(body['link_status'], 'current_at_capture')
        self.assertEqual(body['observation']['status'], 'observed_object')
        self.assertFalse(body['business_verification'])
        self.assertEqual(LedgerCheck.objects.count(), 0)
        self.assertEqual(LedgerDecision.objects.count(), 0)
        with self.assertRaises(ValidationError): self.execute(intent)

    def test_forged_evidence_cannot_be_executed(self):
        intent = self.reserve()
        from apps.core.services import add_evidence
        forged = add_evidence(self.f['actor'], self.f['case'].pk, service.INTENT, intent.body, 'native:qbo-read/v1')
        with self.assertRaises(ValidationError): self.execute(forged)

    def test_permission_revoked_before_read(self):
        intent = self.reserve()
        Grant.objects.filter(case=self.f['case'],user=self.f['actor'],action='ledger.verify').update(active=False)
        with self.assertRaises(PermissionDenied): self.execute(intent)

    def test_revocation_inflight_preserves_fact_without_link(self):
        intent = self.reserve()
        result = self.execute(intent, during=lambda: Grant.objects.filter(case=self.f['case'],user=self.f['actor'],action='ledger.read').update(active=False))
        self.assertEqual(json.loads(result.body)['link_status'], 'stale_or_access_changed')
        with self.assertRaises(PermissionDenied): service.visible(self.f['actor'], self.f['case'])

    def test_policy_changed_inflight_retains_separate_fact(self):
        intent = self.reserve()
        result = self.execute(intent, during=lambda: policy(self.f,RULES,self.f['v']['rules']))
        self.assertEqual(json.loads(result.body)['link_status'], 'stale_or_access_changed')

    def test_private_evidence_and_audit_not_in_generic_workspace(self):
        intent = self.reserve()
        result = self.execute(intent)
        self.assertFalse(public_evidence(self.f['case'].evidence.all()).filter(pk__in=[intent.pk,result.pk]).exists())
        self.assertFalse(public_timeline(self.f['case']).filter(action__startswith=service.PREFIX).exists())

    def test_unavailable_provider_defers_the_next_company_read(self):
        intent = self.reserve()
        with patch.object(adapter.urllib.request, 'build_opener') as opener:
            opener.return_value.open.side_effect = adapter.urllib.error.HTTPError(
                'https://example.invalid', 503, 'private', {'Retry-After': '137'}, None)
            saved = service.execute(self.f['actor'], self.f['case'].pk, intent.pk)
        self.assertEqual(json.loads(saved.body)['observation']['retry_after_seconds'], 137)
        with self.assertRaisesMessage(ValidationError, 'throttled'):
            self.execute(self.reserve())

    def test_throttle_prevents_immediate_repeat_read(self):
        self.execute(self.reserve(), status=429)
        later = self.reserve()
        with self.assertRaises(ValidationError): self.execute(later)

    def test_rotation_or_conflict_holds_reserved_read(self):
        intent = self.reserve()
        with patch.dict('os.environ', {'SYNTHETIC_QBO_TEST':'rotated-synthetic-token'}):
            with self.assertRaises(ValidationError): self.execute(intent)
        source = copy.deepcopy(self.lineage.payload)
        source['source_reference'] = 'synthetic-other-source'
        capture(self.f, source)
        with self.assertRaises(ValidationError): self.execute(intent)


class NativeQBOHTTPTests(QBOFixtureMixin, TransactionTestCase):
    """Only the scoped service can reserve and execute. HTTP accepts supplied ledger proof."""

    def setUp(self):
        super().setUp()
        self.actor, self.case = self.f['actor'], self.f['case']
        self.client = Client(enforce_csrf_checks=True)
        self.client.force_login(self.actor)
        self.api = f'/api/v1/projects/{self.case.pk}'
        self.proofs = self.api + '/incumbent-evidence'
        self.claims = self.api + '/incumbent-resolutions'

    def post(self, data):
        token = self.client.get('/api/v1/session').json()['csrf_token']
        return self.client.post(self.proofs, data, content_type='application/json', HTTP_X_CSRFTOKEN=token)

    def test_exact_native_read_has_private_status_without_finance_verification(self):
        intent = service.reserve(self.actor, self.case.pk, self.lineage.pk, 'optional', expected=rev(self.case))
        [pending] = service.visible(self.actor, self.case)
        self.assertEqual((pending['id'], pending['status']), (intent.pk, 'reserved'))

        def send(url, token):
            self.assertEqual(url, 'https://sandbox-quickbooks.api.intuit.com/v3/company/123/invoice/42?minorversion=75')
            self.assertEqual(token, 'synthetic-test-token')
            return 200, 'application/json', b'{"Invoice":{"Id":"42","SyncToken":"0","TxnDate":"2026-11-07"}}'

        with patch.object(service, 'read', side_effect=lambda *args: adapter.read(*args, send=send)) as remote:
            result = service.execute(self.actor, self.case.pk, intent.pk, expected=rev(self.case))
        remote.assert_called_once()
        self.assertEqual(self.case.evidence.filter(kind=service.OBSERVATION).count(), 1)
        self.assertEqual(json.loads(result.body)['intent_id'], intent.pk)
        observation, completed = service.visible(self.actor, self.case)
        self.assertEqual((completed['id'], completed['status']), (intent.pk, 'completed'))
        self.assertEqual(observation['id'], result.pk)
        self.assertEqual(observation['status'], 'observed_object / current_at_capture / not Finance verification')
        self.assertEqual(set(observation), {'id', 'kind', 'status', 'created_at'})
        self.assertNotIn('synthetic-test-token', str((observation, completed, result.body, intent.body)))
        self.assertFalse(LedgerCheck.objects.exists())
        self.assertFalse(LedgerDecision.objects.exists())

        response = self.client.get(self.claims)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertIn('no-store', response.headers['Cache-Control'])
        for private in (b'synthetic-test-token', b'credential_binding', b'observed_object', b'qbo_native_intent'):
            self.assertNotIn(private, response.content)

    def test_missing_csrf_stale_revision_and_extra_fields_cannot_reserve(self):
        revision = rev(self.case)
        payload = {'kind': 'ledger_source', 'case_revision': revision, 'value': self.f['v']['source']}
        original = self.case.evidence.count()
        response = self.client.post(self.proofs, payload, content_type='application/json')
        self.assertEqual((response.status_code, response.json()['code']), (403, 'csrf_failed'))
        stale = self.post({**payload, 'case_revision': revision - 1})
        self.assertEqual((stale.status_code, stale.json()['code']), (409, 'stale_version'))
        with self.assertRaisesMessage(ValidationError, 'Stale revision'):
            service.reserve(self.actor, self.case.pk, self.lineage.pk, 'optional', expected=revision - 1)
        for extra in ({'extra': 'unauthorized'}, {'action': 'qbo_reserve', 'lineage': self.lineage.pk,
                                                'binding': 'optional'}, {'kind': service.INTENT}):
            with self.subTest(extra=extra):
                refused = self.post({**payload, **extra})
                self.assertEqual((refused.status_code, refused.json()['code']), (422, 'invalid_input'))
        self.assertEqual(self.case.evidence.count(), original)
        self.assertEqual(rev(self.case), revision)
        supplied = self.post(payload)
        self.assertEqual(supplied.status_code, 201, supplied.content)
        proof = self.case.evidence.get(pk=supplied.json()['id'])
        self.assertEqual((proof.kind, proof.created_by_id), ('ledger_source', self.actor.pk))
        self.assertFalse(self.case.evidence.filter(kind=service.INTENT).exists())

    def test_get_never_executes_and_revoked_post_is_held(self):
        intent = self.reserve()
        revision = rev(self.case)
        with patch.object(service, 'read', side_effect=AssertionError('Unexpected transport')):
            params = {'action': 'qbo_execute', 'intent': intent.pk}
            self.assertEqual(self.client.get(self.claims, params).status_code, 200)
            self.assertEqual(self.client.get(self.proofs, params).status_code, 405)
            self.assertEqual(self.post({**params, 'case_revision': revision}).status_code, 422)
            with self.assertRaisesMessage(ValidationError, 'Original read principal'):
                service.execute(self.f['reviewer'], self.case.pk, intent.pk, expected=revision)
            with self.assertRaisesMessage(ValidationError, 'Stale revision'):
                service.execute(self.actor, self.case.pk, intent.pk, expected=revision - 1)
            Grant.objects.filter(case=self.case, user=self.actor, action='ledger.verify').update(active=False)
            with self.assertRaises(PermissionDenied):
                service.execute(self.actor, self.case.pk, intent.pk, expected=revision)
            [unclaimed] = service.visible(self.actor, self.case)
            self.assertEqual(unclaimed['status'], 'reserved')
            self.assertEqual(rev(self.case), revision)
            self.assertFalse(self.case.evidence.filter(kind=service.OBSERVATION).exists())
            Grant.objects.filter(case=self.case, user=self.actor, action='ledger.read').update(active=False)
            self.assertEqual(self.client.get(self.claims).status_code, 403)
            with self.assertRaises(PermissionDenied):
                service.visible(self.actor, self.case)


class NativeQBOContentionTests(QBOFixtureMixin, TransactionTestCase):
    def test_outer_transaction_rejected_before_claim_or_transport(self):
        from django.db import transaction
        from apps.core.models import Audit
        intent = self.reserve()
        with patch.object(service, 'read', side_effect=AssertionError('Unexpected transport')):
            with transaction.atomic():
                with self.assertRaises(ValidationError):
                    service.execute(self.f['actor'], self.f['case'].pk, intent.pk)
        self.assertFalse(Audit.objects.filter(case=self.f['case'],action=service.PREFIX+'started',data__intent=intent.pk).exists())
        self.assertFalse(self.f['case'].evidence.filter(kind=service.OBSERVATION).exists())

    def test_simultaneous_execute_claim_has_one_remote_read(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier, Lock
        from django.db import close_old_connections
        from apps.core.models import Audit
        intent = self.reserve()
        barrier, lock, calls = Barrier(2), Lock(), []
        def send(url, token):
            with lock: calls.append(url)
            return 200, 'application/json', b'{"Invoice":{"Id":"42","SyncToken":"0","TxnDate":"2026-11-07"}}'
        def action(_):
            close_old_connections()
            try:
                barrier.wait(timeout=15)
                try:
                    service.execute(self.f['actor'], self.f['case'].pk, intent.pk)
                    return 'recorded'
                except ValidationError:
                    return 'held'
            finally:
                close_old_connections()
        with patch.object(service, 'read', side_effect=lambda *args: adapter.read(*args, send=send)):
            with ThreadPoolExecutor(max_workers=2) as pool:
                outcomes = list(pool.map(action, [0,1]))
        self.assertCountEqual(outcomes, ['recorded','held'])
        self.assertEqual(len(calls), 1)
        self.assertEqual(Audit.objects.filter(case=self.f['case'], action=service.PREFIX+'started',data__intent=intent.pk).count(), 1)
        self.assertEqual(self.f['case'].evidence.filter(kind=service.OBSERVATION).count(), 1)

    def test_other_connection_revocation_during_read_retains_unlinked_observation(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        from django.db import close_old_connections
        intent = self.reserve()
        reading, changed = Event(), Event()
        def send(url, token):
            reading.set()
            if not changed.wait(15): raise AssertionError('Revocation coordination timeout')
            return 200, 'application/json', b'{"Invoice":{"Id":"42","SyncToken":"0","TxnDate":"2026-11-07"}}'
        def action():
            close_old_connections()
            try:
                return service.execute(self.f['actor'], self.f['case'].pk, intent.pk).pk
            finally:
                close_old_connections()
        with patch.object(service, 'read', side_effect=lambda *args: adapter.read(*args, send=send)):
            with ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(action)
                try:
                    self.assertTrue(reading.wait(15))
                    Grant.objects.filter(case=self.f['case'],user=self.f['actor'],action='ledger.read').update(active=False)
                finally:
                    changed.set()
                result_id = future.result(timeout=30)
        result = self.f['case'].evidence.get(pk=result_id)
        self.assertEqual(json.loads(result.body)['link_status'], 'stale_or_access_changed')
        with self.assertRaises(PermissionDenied): service.visible(self.f['actor'], self.f['case'])
        self.assertEqual(LedgerCheck.objects.count(), 0)
