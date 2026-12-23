"""Phase 0 production-blocker regression tests (real services + PostgreSQL)."""
from datetime import timedelta
from decimal import Decimal
import io
import json
import logging
import os
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import OperationalError, connection
from django.test import SimpleTestCase, TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from adapters.delivery import SyntheticDeliverySourceAdapter
from adapters.pmo_gates import SyntheticGateAdapter
from apps.agents import upload_jobs
from apps.agents.models import CaseUpload
from apps.core.factory_api import http as api_http
from apps.core.models import Audit, Case
from apps.finance import payments
from apps.identity.models import Grant
from apps.pmo import bid_negotiation, commercial, delivery, gates
from apps.policy import organisation_rules, services as policy_services
from apps.workflows import factory, services as outbox_services
from apps.workflows.models import Outbox
from tests.helpers import rev, setup_case


class TrialProvisioningTests(SimpleTestCase):
    def test_production_trial_requires_explicit_opt_in_before_database_access(self):
        from django.core.management.base import CommandError
        from apps.agents.management.commands.provision_agent_trial import Command
        with patch.dict(os.environ, PSL_ENV='production'), patch.object(Command, 'provision') as provision:
            for value in ('', 'true', '0'):
                os.environ['PSL_ALLOW_PRODUCTION_TRIAL_PROVISIONING'] = value
                with self.assertRaisesRegex(CommandError, 'disabled in production'):
                    Command().handle()
            provision.assert_not_called()
            os.environ['PSL_ALLOW_PRODUCTION_TRIAL_PROVISIONING'] = '1'
            Command().handle()
            provision.assert_called_once_with()


class HealthAndLoggingTests(SimpleTestCase):
    @patch('config.health.connection')
    @patch('config.health._MIGRATIONS_OK_UNTIL', float('inf'))
    def test_database_unavailable_even_with_cached_migrations(self, db):
        from config import health
        db.cursor.side_effect = OperationalError('password=private-db-secret')
        response = self.client.get('/health/')
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {'status': 'unavailable', 'reason': 'database_unavailable'})
        self.assertEqual(health._MIGRATIONS_OK_UNTIL, 0)
        self.assertRegex(response['X-Request-ID'], r'^[a-f0-9]{32}$')

    @patch('config.health._MIGRATIONS_OK_UNTIL', 0)
    @patch('config.health.MigrationExecutor')
    @patch('config.health.connection')
    def test_pending_migrations_and_recovery(self, db, executor):
        executor.return_value.migration_plan.side_effect = [[('private-name', False)], []]
        response = self.client.get('/health/', HTTP_X_REQUEST_ID='invalid id')
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {'status': 'unavailable', 'reason': 'pending_migrations'})
        self.assertRegex(response['X-Request-ID'], r'^[a-f0-9]{32}$')
        recovered = self.client.get('/health/', HTTP_X_REQUEST_ID='probe.42')
        self.assertEqual((recovered.status_code, recovered.content), (200, b'ok'))
        self.assertEqual(recovered['X-Request-ID'], 'probe.42')
        self.assertEqual(executor.return_value.migration_plan.call_count, 2)

    @override_settings(DEPLOYMENT_REVISION='test-revision')
    @patch('config.health.connection')
    def test_structured_access_and_error_logs_exclude_request_and_exception_secrets(self, db):
        from config.observability import _current_request
        access = logging.getLogger('psl.access')
        output = io.StringIO()
        previous = access.level
        self.addCleanup(access.setLevel, previous)
        access.setLevel(logging.INFO)

        def fail():
            try:
                raise OperationalError('private-exception')
            except OperationalError:
                logging.getLogger('apps.test').exception('private-message %s', 'private-payload')
                raise

        db.cursor.side_effect = fail
        self.client.cookies['example'] = 'private-cookie'
        with patch.object(access.handlers[0], 'stream', output):
            response = self.client.get('/health/?code=private-code', HTTP_X_REQUEST_ID='probe-123',
                                       HTTP_AUTHORIZATION='Bearer private-token')
        self.assertEqual(response['X-Request-ID'], 'probe-123')
        self.assertNotIn('private-', output.getvalue())
        self.assertNotIn('Traceback', output.getvalue())
        records = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual({r['logger'] for r in records}, {'psl.access', 'apps.test', 'django.request'})
        for record in records:
            self.assertEqual((record['request_id'], record['revision']), ('probe-123', 'test-revision'))
        self.assertEqual(next(r for r in records if r['logger'] == 'psl.access')['status'], 503)
        self.assertIsNone(_current_request.get())


class Phase0SecurityAndValidationTests(TestCase):
    def test_global_password_validator_rejects_short_passwords(self):
        user = get_user_model().objects.create_user('phase0-pw-check')
        with self.assertRaises(ValidationError):
            validate_password('x', user)
        validate_password('ProductionStrong#2026!', user)

    def test_factory_api_date_time_format_rejects_naive_and_invalid_strings(self):
        from jsonschema import Draft202012Validator, ValidationError as SchemaError
        validator = Draft202012Validator(api_http.obj({'at': api_http.DATETIME}), format_checker=api_http.FORMATS)
        with self.assertRaises(SchemaError):
            validator.validate({'at': '2026-12-07T12:00:00'})
        with self.assertRaises(SchemaError):
            validator.validate({'at': 'not-a-datetime'})
        validator.validate({'at': '2026-12-07T12:00:00Z'})
        validator.validate({'at': '2026-12-07T12:00:00+01:00'})

    def test_policy_envelope_rejects_naive_effective_timestamps(self):
        _, case = setup_case(username='phase0-policy-naive')
        with self.assertRaises(ValidationError):
            policy_services.validate_envelope(case, {
                'component': 'D01.example',
                'version': 'v1',
                'effective_from': '2026-12-07T00:00:00',
                'effective_until': None,
                'owner_role': 'PMO Lead',
                'human_decision_ref': 'ev:1',
                'evidence_refs': ['ev:1'],
                'value': {},
            })

    def test_sign_in_rate_limit_blocks_repeated_failures_and_clears_on_success(self):
        user = get_user_model().objects.create_user('phase0-rate-user', password='ValidLongPassword#2026!')
        for attempt in range(10):
            resp = self.client.post(
                '/api/v1/session',
                json.dumps({'username': user.username, 'password': 'WrongPassword#2026!'}),
                content_type='application/json',
            )
            self.assertEqual(resp.status_code, 422, f'attempt {attempt}: {resp.content}')
        blocked = self.client.post(
            '/api/v1/session',
            json.dumps({'username': user.username, 'password': 'WrongPassword#2026!'}),
            content_type='application/json',
        )
        self.assertEqual(blocked.status_code, 429)
        self.assertEqual(blocked.json()['code'], 'rate_limited')
        self.assertIn(int(blocked['Retry-After']), range(1, 301))

    def test_openapi_requires_authentication_in_production_mode(self):
        with override_settings(PSL_ENV='production', PSL_PUBLIC_OPENAPI=False):
            anon = self.client.get('/api/v1/openapi.json')
            self.assertEqual(anon.status_code, 401)
            user = get_user_model().objects.create_user('phase0-openapi-reader')
            self.client.force_login(user)
            authed = self.client.get('/api/v1/openapi.json')
            self.assertEqual(authed.status_code, 200)

    @patch('config.health._MIGRATIONS_OK_UNTIL', 0)
    def test_health_endpoint_checks_real_migrations(self):
        resp = self.client.get('/health/')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.content, b'ok')


class Phase0DatabaseGuardsAndPmoLeadTests(TestCase):
    def _funcdef(self, name):
        with connection.cursor() as cur:
            cur.execute("SELECT pg_get_functiondef(oid) FROM pg_proc WHERE proname = %s", [name])
            row = cur.fetchone()
        self.assertIsNotNone(row, f'Function {name} missing')
        return row[0]

    def test_psl_schedules_grants_has_preparer_assigned_branch_and_bu_actions(self):
        body = self._funcdef('psl_schedules_grants')
        self.assertIn("w.preparer_id=uid", body.replace(' ', ''))
        self.assertIn("'policy.read'", body)
        self.assertIn("'bu.calculate'", body)
        self.assertIn("'bu.capture'", body)

    def test_psl_factory_identity_accepts_pmo_lead_on_bids(self):
        body = self._funcdef('psl_factory_identity')
        self.assertIn('PMO Lead', body)
        self.assertIn('Head of PMO', body)

    def test_psl_reporting_document_uses_safe_json_helper(self):
        body = self._funcdef('psl_reporting_document')
        self.assertIn('psl_escalation_json(content.body)', body)
        self.assertNotIn('content.body::jsonb', body)

    def test_commercial_head_of_pmo_included_in_independent_roles(self):
        self.assertIn('PMO Lead', commercial.INDEPENDENT_ROLES)
        self.assertIn('Head of PMO', commercial.INDEPENDENT_ROLES)
        self.assertEqual(commercial.RFP_ROLES, ['PM', 'PMO Lead', 'Finance', 'CEO'])

    def test_bid_negotiation_rejects_unknown_mode_and_full_zero_discount(self):
        with self.assertRaises(ValidationError):
            bid_negotiation.price_after(Decimal('1000.00'), 'invalid_mode', '10')
        with self.assertRaises(ValidationError):
            bid_negotiation.price_after(Decimal('1000.00'), 'percentage', '100')
        with self.assertRaises(ValidationError):
            bid_negotiation.price_after(Decimal('1000.00'), 'amount', '1000.00')
        self.assertEqual(
            bid_negotiation.price_after(Decimal('1000.00'), 'percentage', '10'),
            '900.00',
        )

    def test_applier_grant_reactivates_inactive_grant_without_integrity_error(self):
        import inspect
        src = inspect.getsource(organisation_rules._grant)
        self.assertIn("Grant.objects.update_or_create(", src)
        self.assertNotIn("Grant.objects.create(", src)


class Phase0OperationalGatesAndOutboxTests(TestCase):
    def test_operational_gate_verification_allows_owner_attested_and_rejects_synthetic_adapter(self):
        actor, case = setup_case(username='phase0-op-gate')
        from apps.core.services import add_evidence
        req = add_evidence(actor, case.pk, 'requirements', 'Operational requirements', 'ops:req')
        qa = add_evidence(actor, case.pk, 'qa_report', 'QA passed with zero critical defects', 'ops:qa')
        cand = gates.register_candidate(actor, case.pk, 'REL-OP-1', req.pk, rev(case))
        rec = gates.record_gate(actor, case.pk, cand.pk, 'qa_exit', 'QA-OP-1', qa.pk, rev(case))
        Case.objects.filter(pk=case.pk).update(synthetic=False)
        with self.assertRaisesMessage(ValidationError, 'cannot use a synthetic adapter'):
            gates.verify_gate(actor, case.pk, rec.pk, rev(case), adapter=SyntheticGateAdapter())
        ver = gates.verify_gate(actor, case.pk, rec.pk, rev(case))
        self.assertEqual(ver.adapter, 'owner-attested-gate-v1')
        self.assertEqual(ver.result['decision'], 'accepted')
        audit = Audit.objects.filter(case=case, action='pmo.gate_verified').order_by('-pk').first()
        self.assertIsNotNone(audit)
        self.assertFalse(audit.data['external_adapter_verified'])

    def test_operational_upload_authorize_requires_active_specialist_policy(self):
        actor, case = setup_case(username='phase0-op-upload')
        Case.objects.filter(pk=case.pk).update(synthetic=False)
        case.refresh_from_db()
        upload = CaseUpload.objects.create(
            case=case, actor=actor, name='ops.txt', key='phase0-op-key',
            sha256='a' * 64, size=10,
        )
        with patch.dict(os.environ, {'OPENROUTER_MODEL': 'deepseek/test-model'}):
            with self.assertRaises(PermissionDenied):
                upload_jobs.authorize(actor, upload, 'A02')

    def test_outbox_poison_job_does_not_starve_subsequent_jobs(self):
        from apps.pmo.services import complete_milestone
        from tests.helpers import signed
        actor, case = setup_case(username='phase0-outbox-poison')
        e = signed(actor, case)
        m1 = complete_milestone(actor, case.pk, 'M1-poison', e['completion'].pk, rev(case))
        m2 = complete_milestone(actor, case.pk, 'M2-healthy', e['completion'].pk, rev(case))
        j1 = Outbox.objects.get(milestone=m1)
        j2 = Outbox.objects.get(milestone=m2)

        class SelectiveAdapter:
            def lookup(self, key, payload):
                if key == j1.operation_key:
                    raise TimeoutError('remote down')
                return None

            def deliver(self, job):
                return f'rcpt:{job.operation_key}'

        seen = set()
        self.assertTrue(outbox_services.run_once(SelectiveAdapter(), case_id=case.pk, seen_jobs=seen))
        self.assertTrue(outbox_services.run_once(SelectiveAdapter(), case_id=case.pk, seen_jobs=seen))
        j1.refresh_from_db()
        j2.refresh_from_db()
        self.assertEqual(j1.status, 'unknown')
        self.assertEqual(j2.status, 'confirmed')
        self.assertEqual(j2.receipt, f'rcpt:{j2.operation_key}')

    def test_d13_payment_assessment_survives_midnight_rollover(self):
        from datetime import date
        from types import SimpleNamespace
        fake_manifest = {'source': {'as_of': '2026-12-06'}}
        fake_result = {'status': 'BELOW_EXPECTATION'}
        from apps.finance.billing import digest
        rec = SimpleNamespace(
            case=object(), dossier_id=1, coverage=object(),
            manifest=fake_manifest,
            sha256=digest({'manifest': fake_manifest, 'result': fake_result}),
        )
        seen_as_of = []

        def fake_inputs(case, d, cov, *, as_of=None):
            seen_as_of.append(as_of)
            return {'source': {'as_of': (as_of or date(2026, 12, 7)).isoformat()}}, fake_result

        with patch('apps.finance.payments.dossier_for', return_value=object()), \
             patch('apps.finance.payments.inputs', side_effect=fake_inputs):
            self.assertIs(payments.assessment_current(rec), rec)
        self.assertEqual(seen_as_of, [date(2026, 12, 6)])

    def test_factory_reconcile_dispatches_escalation_and_accounting(self):
        # Verify factory.reconcile no longer raises NameError on pmo-escalation/v1 and routes via PUBLICATION_MODULES.
        import inspect
        from apps.workflows.factory_publications import PUBLICATION_MODULES
        src = inspect.getsource(factory.reconcile)
        self.assertNotIn('escalation_reconcile(actor,work_id,expected,adapter)', src)
        self.assertIn('PUBLICATION_MODULES', src)
        self.assertEqual(PUBLICATION_MODULES.get('pmo-escalation/v1'), '.factory_escalation')
        self.assertEqual(PUBLICATION_MODULES.get('finance-accounts/v1'), '.factory_accounting')


class IngressAndLoggingTests(SimpleTestCase):
    @override_settings(PSL_TRUSTED_PROXIES=(), SECURE_PROXY_SSL_HEADER=('HTTP_X_FORWARDED_PROTO', 'https'))
    def test_forwarding_requires_trusted_peer_and_single_scheme(self):
        from ipaddress import ip_network
        from django.test import RequestFactory
        from apps.core.ingress import TrustedIngressMiddleware, client_ip

        def forwarded(proto):
            request = RequestFactory().get('/', REMOTE_ADDR='10.1.2.3', HTTP_X_FORWARDED_PROTO=proto,
                                           HTTP_X_FORWARDED_FOR='192.0.2.5, 203.0.113.7, 10.1.2.4')
            return TrustedIngressMiddleware(lambda r: (client_ip(r), r.is_secure()))(request)

        self.assertEqual(forwarded('https'), ('10.1.2.3', False))
        with override_settings(PSL_TRUSTED_PROXIES=(ip_network('10.1.2.0/24'),)):
            self.assertEqual(forwarded('https'), ('203.0.113.7', True))
            self.assertEqual(forwarded('https, http'), ('203.0.113.7', False))

    def test_explicit_role_failure_fields_only(self):
        from config.observability import RequestFilter, SafeFormatter
        record = logging.makeLogRecord(dict(name='apps.policy', msg='private-message', args=('private-value',),
            event_type='staff_role_sync_failed', failure_category='database', retry_status='pending',
            operation_ref='00000000-0000-0000-0000-000000000001', body='private-body', headers='private-token'))
        RequestFilter().filter(record)
        result = SafeFormatter().format(record)
        self.assertNotIn('private', result)
        for name in ('event_type', 'operation_ref', 'failure_category', 'retry_status'):
            self.assertEqual(json.loads(result)[name], getattr(record, name))
        record.operation_ref = 'https://example.invalid/private'
        self.assertNotIn('operation_ref', json.loads(SafeFormatter().format(record)))


class SharedThrottleTests(TransactionTestCase):
    def test_independent_workers_share_quota_and_expiration(self):
        import subprocess
        import sys
        from uuid import uuid4
        from apps.core.factory_api.accounts import _consume

        key = uuid4().hex
        env = dict(os.environ, PGDATABASE=connection.settings_dict['NAME'], DJANGO_SETTINGS_MODULE='config.settings',
                   PSL_BUILD_IDENTITY='a' * 64)
        worker = '''
import django, sys
django.setup()
from apps.core.factory_api.accounts import _consume
from apps.core.factory_api.http import Problem
admitted = 0
for i in range(6):
    try:
        _consume('worker', sys.argv[1], 7)
        admitted += 1
    except Problem as exc:
        assert exc.status == 429 and 0 < exc.retry_after <= 300
print(admitted)
'''
        workers = [subprocess.Popen([sys.executable, '-c', worker, key], env=env, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, text=True) for _ in range(2)]
        admitted = []
        for child in workers:
            output, errors = child.communicate(timeout=90)
            self.assertEqual(child.returncode, 0, errors)
            admitted.append(int(output))
        self.assertEqual(sum(admitted), 7)
        with self.assertRaises(api_http.Problem):
            _consume('worker', key, 7)
        from apps.core.factory_api.accounts import _rate_key
        with connection.cursor() as cursor:
            cursor.execute('UPDATE core_auth_throttle SET expires_at = now() WHERE bucket = %s', [_rate_key('worker', key)])
        self.assertEqual(_consume('worker', key, 7)[2], 1)

    def test_success_does_not_erase_a_later_concurrent_failure(self):
        from apps.core.factory_api.accounts import _consume, _release
        from uuid import uuid4
        account = uuid4().hex
        slot = _consume('signin_acct', account, 2)
        _consume('signin_acct', account, 2)
        _release(slot, reset=True)
        _consume('signin_acct', account, 2)
        with self.assertRaises(api_http.Problem):
            _consume('signin_acct', account, 2)
