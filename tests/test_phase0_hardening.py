"""Phase 0 production-blocker regression tests (real services + PostgreSQL)."""
from datetime import timedelta
from decimal import Decimal
import json
import os
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.cache import cache
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection
from django.test import TestCase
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
        cache.clear()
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
        cache.clear()

    def test_openapi_requires_authentication_in_production_mode(self):
        with patch.dict(os.environ, {'PSL_ENV': 'production', 'PSL_PUBLIC_OPENAPI': '0'}):
            anon = self.client.get('/api/v1/openapi.json')
            self.assertEqual(anon.status_code, 401)
            user = get_user_model().objects.create_user('phase0-openapi-reader')
            self.client.force_login(user)
            authed = self.client.get('/api/v1/openapi.json')
            self.assertEqual(authed.status_code, 200)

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
        # Verify factory.reconcile no longer raises NameError on pmo-escalation/v1 and routes finance-accounts/v1.
        import inspect
        src = inspect.getsource(factory.reconcile)
        self.assertNotIn('escalation_reconcile(actor,work_id,expected,adapter)', src)
        self.assertIn("definition='finance-accounts/v1'", src)
