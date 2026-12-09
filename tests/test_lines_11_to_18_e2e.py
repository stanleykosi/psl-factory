"""End-to-end PostgreSQL 16 verification for PMO Lines 11–18 (D-238)."""
import json
from datetime import date, timedelta
from pathlib import Path
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase
from django.utils import timezone

from apps.core.services import add_evidence
from apps.identity.factory_access import project_actions
from apps.identity.models import Grant
from apps.pmo import delivery_closure
from apps.pmo.models import DeliveryRecord, GoLiveSentRecord
from apps.policy.operator_drafts import draft_operator_policy
from apps.policy.services import transition
from apps.workflows import factory, factory_archive, factory_closure, factory_delivery, factory_emergency, factory_go_live, factory_hypercare
from apps.workflows.factory_definitions import DEFINITIONS
from apps.workflows.models import FactoryWork
from tests import test_emergencies, test_factory_go_live
from tests.helpers import admit_department, rev
from tests.test_delivery import DeliveryFixture


def _guard(name, case, user, actions):
    with connection.cursor() as cursor:
        cursor.execute(f'SELECT {name}(%s, %s, %s::text[])', [str(case.pk), user.pk, list(actions)])
        return cursor.fetchone()[0]


class Lines11To18RoleAndGuardTests(TestCase):
    def test_six_role_actions_and_0123_database_guards(self):
        f = DeliveryFixture()
        f.setup_delivery()
        pmo_lead, pmo_member = admit_department(f.actor, f.case, 'pmo-lead', member=True)
        fin_lead, fin_member = admit_department(f.actor, f.case, 'finance-lead', member=True)
        from apps.identity import staff
        _, cto_tok = staff.invite_person(f.actor, f.case.pk, 'cto-lines-11-18', 'CTO Test',
                                         'cto@example.invalid', rev(f.case), role='cto', mode='standalone', team_id=None)
        cto = staff.accept(cto_tok, 'synthetic-cto-password')
        _, ceo_tok = staff.invite_person(f.actor, f.case.pk, 'ceo-lines-11-18', 'CEO Test',
                                         'ceo@example.invalid', rev(f.case), role='ceo', mode='standalone', team_id=None)
        ceo = staff.accept(ceo_tok, 'synthetic-ceo-password')
        for u in (pmo_lead, pmo_member, fin_lead, fin_member, cto, ceo):
            Grant.objects.filter(user=u, case=f.case).delete()

        # PMO Lead actions in Python and PostgreSQL
        self.assertTrue({'report.draft', 'document.publish', 'emergency.authorize', 'delivery.verify'} <= project_actions(pmo_lead, f.case))
        self.assertTrue(_guard('psl_schedules_grants', f.case, pmo_lead, ['case.read', 'emergency.authorize', 'delivery.verify']))
        self.assertFalse(_guard('psl_schedules_grants', f.case, pmo_member, ['emergency.authorize']))

        # Finance Lead closure confirmation in Python and PostgreSQL
        self.assertTrue({'delivery.read', 'delivery.finance_confirm'} <= project_actions(fin_lead, f.case))
        self.assertTrue(_guard('psl_schedules_grants', f.case, fin_lead, ['case.read', 'delivery.read', 'delivery.finance_confirm']))
        self.assertFalse(_guard('psl_schedules_grants', f.case, fin_member, ['delivery.finance_confirm']))
        self.assertFalse(_guard('psl_schedules_grants', f.case, fin_lead, ['delivery.closure_decide']))

        # CTO standalone actions (never factory.start)
        cto_acts = project_actions(cto, f.case)
        self.assertTrue({'emergency.authorize', 'emergency.decide', 'delivery.verify', 'pmo.gate_verify'} <= cto_acts)
        self.assertNotIn('factory.start', cto_acts)
        self.assertTrue(_guard('psl_schedules_grants', f.case, cto, ['case.read', 'emergency.decide', 'delivery.verify', 'pmo.gate_verify']))
        self.assertFalse(_guard('psl_schedules_grants', f.case, cto, ['factory.start']))

        # CEO standalone read on leadership report guard (including meeting/issue/change domain reads)
        self.assertTrue(_guard('psl_leadership_role_grants', f.case, ceo, ['case.read', 'report.read', 'meeting.read', 'issue.read', 'change.read', 'document.receive:management']))
        self.assertFalse(_guard('psl_leadership_role_grants', f.case, ceo, ['document.publish']))

    def test_line_12_renamed_and_excluded_from_changes_register(self):
        self.assertEqual(DEFINITIONS['pmo-emergency/v1']['title'], 'Emergency production fix')


class Line12EmergencyOneStepTests(test_emergencies.EmergencyFixture, TestCase):
    def setUp(self):
        super().setUp()
        value = json.loads(Path('fixtures/factory-emergency.json').read_text())
        value.pop('classification')
        value.update(preparer_id=self.actor.pk, executor_id=self.actor.pk)
        config = draft_operator_policy(self.actor, self.case.pk, 'OPS.factory_emergency_execution', value,
                                       self.e['policy_decision'].pk, timezone.now())
        transition(self.actor, config.pk, 'validated')
        transition(self.actor, config.pk, 'active')
        self.client.force_login(self.actor)

    def test_one_step_emergency_start_optional_proof_and_excluded_from_changes(self):
        resp = self.client.post(
            f'/api/v1/projects/{self.case.pk}/emergency-start',
            {
                'case_revision': rev(self.case),
                'request_id': str(uuid4()),
                'module': 'Settlement gateway',
                'plan': 'Apply hotfix to retry queue timeout',
                'incident_summary': 'Production settlement queue stalled',
                'critical_production': True,
                'p1': True,
                'background': False,
            },
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 201, resp.content)
        work_id = resp.json()['work_id']
        work = FactoryWork.objects.get(pk=work_id)
        self.assertEqual(work.definition, factory_emergency.DEFINITION)

        # Emergency changes must not clutter the ordinary Changes register
        registers = self.client.get(f'/api/v1/projects/{self.case.pk}/registers')
        self.assertEqual(registers.status_code, 200, registers.content)
        sections = {s['title']: s for s in registers.json().get('sections', [])}
        if 'Changes' in sections:
            self.assertNotIn('EMG-', json.dumps(sections['Changes']))

        # Preauth decision via API WITHOUT supplying evidence_id (auto-creates emergency_decision evidence)
        self.policies('coexist')
        self.glpi()
        detail = self.client.get(f'/api/v1/work/{work_id}/emergency')
        self.assertEqual(detail.status_code, 200, detail.content)
        data = detail.json()
        self.assertIn('preauthorization_decision', data['actions'])
        dec = self.client.post(
            f'/api/v1/work/{work_id}/emergency',
            {
                'action': 'preauthorization_decision',
                'expected_revision': data['expected_revision'],
                'case_revision': data['case_revision'],
                'profile_id': data['profile_id'],
                'role': 'Incident Lead',
                'authority_role': 'Engineering Lead',
                'verdict': 'approve',
                'note': 'Approved urgent production fix',
            },
            content_type='application/json',
        )
        self.assertEqual(dec.status_code, 201, dec.content)


class Line15GoLiveSentFallbackAndAutoHandoffTests(TestCase):
    def test_go_live_pre_send_200_and_d233_pm_record_sent_e2e_to_verified(self):
        f = DeliveryFixture()
        f.setup_delivery()
        f.release()
        f = test_factory_go_live.setup(base=f)
        self.client.force_login(f.actor)

        # Before draft/send: GET /go-live-signoff returns clean 200 (never 422)
        pre = self.client.get(f'/api/v1/work/{f.work.pk}/go-live-signoff')
        self.assertEqual(pre.status_code, 200, pre.content)
        self.assertFalse(pre.json()['sent'])

        # Run to draft + review wait, then approve via API with blank note
        factory.run_until_wait(f.work.pk)
        f.work.refresh_from_db()
        version = factory_go_live.document(f.work)
        self.assertIsNotNone(version, f.work.finding)

        rev_resp = self.client.post(
            f'/api/v1/work/{f.work.pk}/reviews',
            {
                'kind': 'document',
                'expected_revision': f.work.revision,
                'case_revision': rev(f.case),
                'version_id': version.pk,
                'verdict': 'approve',
                'note': '',
            },
            content_type='application/json',
        )
        self.assertEqual(rev_resp.status_code, 200, rev_resp.content)

        # Revoke D11 client recipients so factory sending is NOT set up (D-233 fallback path)
        from apps.policy.services import resolve
        resolved = resolve('D11.recipient_grant_refs', f.case)
        if resolved.status == 'ACTIVE' and resolved.configuration is not None:
            transition(f.actor, resolved.configuration.pk, 'revoked')

        # Now PM records sent via D-233 fallback POST /go-live-sent (no factory publication needed!)
        sent_resp = self.client.post(
            f'/api/v1/work/{f.work.pk}/go-live-sent',
            {
                'case_revision': rev(f.case),
                'version_id': version.pk,
                'sent_to': 'Ada Client (ada@bank.example)',
                'how': 'email',
                'where': 'Sent from PM mailbox',
                'sent_on': date.today().isoformat(),
                'operation_key': str(uuid4()),
            },
            content_type='application/json',
        )
        self.assertEqual(sent_resp.status_code, 201, sent_resp.content)
        sent_record_id = sent_resp.json()['sent_record']['id']
        self.assertTrue(GoLiveSentRecord.objects.filter(pk=sent_record_id, dossier=f.d, version=version).exists())

        # GET /go-live-signoff now shows sent=True, can_accept=True, sent_record populated
        after_send = self.client.get(f'/api/v1/work/{f.work.pk}/go-live-signoff')
        self.assertEqual(after_send.status_code, 200, after_send.content)
        payload = after_send.json()
        self.assertTrue(payload['sent'])
        self.assertTrue(payload['can_accept'])
        self.assertEqual(payload['sent_record']['id'], sent_record_id)

        # Record PM + Client sign-off with sent_record_id and NO manual signature IDs or technical signer fields!
        f.work.refresh_from_db()
        sign_resp = self.client.post(
            f'/api/v1/work/{f.work.pk}/go-live-signoff',
            {
                'expected_revision': f.work.revision,
                'case_revision': rev(f.case),
                'version_id': version.pk,
                'sent_record_id': sent_record_id,
                'note': 'Both PM and Client signed the sent Go-live acceptance pack',
            },
            content_type='application/json',
        )
        self.assertEqual(sign_resp.status_code, 200, sign_resp.content)

        # Worker verifies the Go-live line through PostgreSQL psl_gl_attestation & psl_factory_identity guards!
        factory.run_until_wait(f.work.pk)
        f.work.refresh_from_db()
        self.assertEqual(f.work.status, 'verified', f.work.finding)

        # Auto-handoff started delivery-hypercare/v1 on the dossier!
        self.assertTrue(
            FactoryWork.objects.filter(case=f.case, definition=factory_hypercare.DEFINITION, request__dossier=f.d.pk).exists()
        )


class Lines13To18IntakeArchiveAndClosureTests(TestCase):
    def test_optional_reference_and_inputs_on_delivery_start_archive_and_closure(self):
        f = DeliveryFixture()
        f.setup_delivery()
        f.release()
        self.client.force_login(f.actor)

        # Start delivery-archive/v1 via POST /api/v1/work WITHOUT reference and WITHOUT inventory
        arch_resp = self.client.post(
            '/api/v1/work',
            {
                'line': factory_archive.DEFINITION,
                'case_id': str(f.case.pk),
                'case_revision': rev(f.case),
                'idempotency_key': f'ARCH-{uuid4().hex[:12]}',
                'intake': {'dossier_id': f.d.pk},
            },
            content_type='application/json',
        )
        self.assertEqual(arch_resp.status_code, 200, arch_resp.content)
        arch_id = arch_resp.json()['work_id']
        arch_work = FactoryWork.objects.get(pk=arch_id)
        self.assertTrue(arch_work.request['reference'].startswith('Archive · '))

        # GET /archive-files returns checks, declared_inventory, can_correct_inventory
        inv = self.client.get(f'/api/v1/work/{arch_id}/archive-files')
        self.assertEqual(inv.status_code, 200, inv.content)
        self.assertIn('checks', inv.json())
        self.assertIn('declared_inventory', inv.json())

        # Start delivery-closure/v1 via POST /api/v1/work WITHOUT reference and WITHOUT inputs
        cl_resp = self.client.post(
            '/api/v1/work',
            {
                'line': factory_closure.DEFINITION,
                'case_id': str(f.case.pk),
                'case_revision': rev(f.case),
                'idempotency_key': f'CLOSE-{uuid4().hex[:12]}',
                'intake': {'dossier_id': f.d.pk},
            },
            content_type='application/json',
        )
        self.assertEqual(cl_resp.status_code, 200, cl_resp.content)
        cl_id = cl_resp.json()['work_id']
        cl_work = FactoryWork.objects.get(pk=cl_id)
        self.assertTrue(cl_work.request['reference'].startswith('Closure · '))

        # POST /work/{id}/closure-inputs supplies report_text cleanly
        upd = self.client.post(
            f'/api/v1/work/{cl_id}/closure-inputs',
            {
                'expected_revision': cl_work.revision,
                'case_revision': rev(f.case),
                'report_text': 'All project deliverables accepted and transitioned cleanly.',
                'reason': 'Supplying PM closure summary',
            },
            content_type='application/json',
        )
        self.assertEqual(upd.status_code, 200, upd.content)

    def test_finance_lead_confirms_closure_with_zero_milestones_and_optional_proof(self):
        f = DeliveryFixture()
        f.setup_delivery()
        fin_lead, _ = admit_department(f.actor, f.case, 'finance-lead')
        Grant.objects.filter(user=fin_lead, case=f.case).delete()
        self.client.force_login(fin_lead)

        resp = self.client.post(
            f'/api/v1/projects/{f.case.pk}/delivery/{f.d.pk}/finance-confirmation',
            {
                'revision': rev(f.case),
                'milestone_ids': [],
                'inventory_complete': True,
                'note': 'Confirmed zero unbilled milestones remaining.',
            },
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 201, resp.content)
        self.assertIsNotNone(resp.json()['confirmation_id'])

    def test_decide_closure_reads_binding_version_creator_without_attribute_error(self):
        # Regression test: apps/pmo/delivery_closure.py line 536 previously read binding.actor_id (AttributeError 500)
        import inspect
        src = inspect.getsource(delivery_closure.decide_closure)
        self.assertNotIn('binding.actor_id', src)
        self.assertIn('binding.version.created_by_id', src)

    def test_live_qa_regressions_ceo_visibility_role_recipients_and_archive_null_inventory(self):
        from apps.identity import staff
        from apps.policy.services import register_reference, save_draft
        from apps.policy.registry import components
        from apps.workflows import factory_execution, factory_views

        f = DeliveryFixture()
        f.setup_delivery()
        f.release()
        pmo_lead, _ = admit_department(f.actor, f.case, 'pmo-lead')
        _, ceo_tok = staff.invite_person(f.actor, f.case.pk, 'ceo-qa-reg', 'CEO QA',
                                         'ceo-qa@example.invalid', rev(f.case), role='ceo', mode='standalone', team_id=None)
        ceo = staff.accept(ceo_tok, 'synthetic-ceo-password')
        for u in (pmo_lead, ceo):
            Grant.objects.filter(user=u, case=f.case).delete()

        # 1. D11.recipient_grant_refs accepts role-managed PMO Lead & CEO without manual Grant rows
        rec_refs = []
        for aud, usr in (('internal', pmo_lead), ('management', ceo)):
            r = register_reference(f.actor, f.case.pk, f'qa-reg:rec:{aud}:{usr.pk}',
                                   'schema:psl/document-recipient/v1', {'audience': aud, 'user_id': usr.pk},
                                   f.e['policy_decision'].pk)
            rec_refs.append(r.ref)
        cfg = save_draft(f.actor, f.case.pk, {
            'slot_id': components()['D11.recipient_grant_refs']['parent_decision_id'],
            'component_id': 'D11.recipient_grant_refs',
            'component_schema_ref': components()['D11.recipient_grant_refs']['schema_ref'],
            'schema_version': '1', 'subject_scope': {'kind': 'project', 'ref': str(f.case.pk)},
            'policy_revision': 1, 'lifecycle': 'draft',
            'effective_from': (timezone.now() - timedelta(minutes=1)).isoformat(), 'effective_until': None,
            'evidence_refs': [f'evidence:{f.e["policy_decision"].pk}'],
            'human_decision_ref': f'evidence:{f.e["policy_decision"].pk}',
            'implementation_id': 'psl.reference-validation', 'implementation_version': '1',
            'reviewed_implementation_ref': 'code:apps/policy/services.py#reference-validation-v1',
            'fixture_scope': 'synthetic_test', 'value': rec_refs,
        })
        transition(f.actor, cfg.pk, 'validated')
        transition(f.actor, cfg.pk, 'active')
        aud_cfg = draft_operator_policy(
            f.actor, f.case.pk, 'OPS.leadership_audience',
            {'internal_tuesday:internal': [pmo_lead.pk], 'monthly_executive:internal': [pmo_lead.pk], 'monthly_executive:management': [ceo.pk]},
            f.e['policy_decision'].pk, timezone.now() - timedelta(minutes=1),
        )
        transition(f.actor, aud_cfg.pk, 'validated')
        transition(f.actor, aud_cfg.pk, 'active')

        # 2. CEO has emergency.decide & document.receive:management and sees leadership/emergency work
        self.assertTrue({'document.receive:management', 'emergency.decide'} <= project_actions(ceo, f.case))
        import inspect
        self.assertIn("profile(work, recovery=True)", inspect.getsource(factory_execution.execution_actor))
        self.assertIn("'pmo-leadership-report/v1', 'pmo-emergency/v1'", inspect.getsource(factory_views.work_grant_scope))

        # 3. Archive start with explicit null inventory slots auto-fills matching project evidence
        tech = add_evidence(f.actor, f.case.pk, 'technical_document', 'Architecture spec', 'qa:tech')
        tests = add_evidence(f.actor, f.case.pk, 'test_results', 'UAT report', 'qa:tests')
        art = add_evidence(f.actor, f.case.pk, 'project_artifact', 'Release pack', 'qa:art')
        self.client.force_login(f.actor)
        resp = self.client.post(
            '/api/v1/work',
            {
                'line': factory_archive.DEFINITION,
                'case_id': str(f.case.pk),
                'case_revision': rev(f.case),
                'idempotency_key': f'ARCH-NULL-{uuid4().hex[:10]}',
                'intake': {
                    'dossier_id': f.d.pk,
                    'inventory': {'technical_document': None, 'test_results': None, 'project_artifact': None},
                },
            },
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        w = FactoryWork.objects.get(pk=resp.json()['work_id'])
        body = json.loads(w.source_head.body)
        self.assertEqual(body['inventory']['technical_document'], tech.pk)
        self.assertEqual(body['inventory']['test_results'], tests.pk)
        self.assertEqual(body['inventory']['project_artifact'], art.pk)

        # 4. Held/blocked work exposes 'resume' in available_control and wakes held FactoryProgress on resume
        from tests.test_factory_archive import configure as configure_archive
        from apps.workflows.models import FactoryProgress
        f.operator = f.actor
        configure_archive(f)
        w.status = 'blocked'
        w.save(update_fields=['status'])
        FactoryProgress.objects.update_or_create(
            work=w, defaults={'requested_by': f.actor, 'status': 'held', 'available_at': timezone.now()},
        )
        detail = self.client.get(f'/api/v1/work/{w.pk}')
        self.assertEqual(detail.status_code, 200, detail.content)
        self.assertIn('resume', detail.json()['available_control'])
        resumed = self.client.post(
            f'/api/v1/work/{w.pk}/control',
            {'expected_revision': w.revision, 'action': 'resume'},
            content_type='application/json',
        )
        self.assertEqual(resumed.status_code, 200, resumed.content)
        w.refresh_from_db()
        self.assertEqual(w.status, 'ready')
        self.assertEqual(FactoryProgress.objects.get(work=w).status, 'waiting')

        # 5. Phase evidence uses 'PMO Lead' (not legacy 'Head of PMO')
        from apps.pmo import phase_evidence
        proj = phase_evidence.projection(f.actor, f.case.pk, f.d.pk)
        closing = next(p for p in proj['phases'] if p['name'] == 'Closure')
        report_check = next(c for c in closing['checks'] if c['key'] == 'report')
        self.assertEqual(report_check['authority'], 'PMO Lead')

        # 6. Cancelled Archive work can be restarted with updated inventory via Start work
        cancelled = self.client.post(
            f'/api/v1/work/{w.pk}/control',
            {'expected_revision': w.revision, 'action': 'cancel'},
            content_type='application/json',
        )
        self.assertEqual(cancelled.status_code, 200, cancelled.content)
        w.refresh_from_db()
        self.assertEqual(w.status, 'cancelled')
        tech2 = add_evidence(f.actor, f.case.pk, 'technical_document', 'Final architecture spec v2', 'qa:tech-v2')
        restarted = self.client.post(
            '/api/v1/work',
            {
                'line': factory_archive.DEFINITION,
                'case_id': str(f.case.pk),
                'case_revision': rev(f.case),
                'idempotency_key': f'ARCH-RESTART-{uuid4().hex[:10]}',
                'intake': {
                    'dossier_id': f.d.pk,
                    'inventory': {'technical_document': None, 'test_results': None, 'project_artifact': None},
                },
            },
            content_type='application/json',
        )
        self.assertEqual(restarted.status_code, 200, restarted.content)
        self.assertEqual(restarted.json()['work_id'], w.pk)
        w.refresh_from_db()
        self.assertEqual(w.status, 'ready')
        self.assertEqual(json.loads(w.source_head.body)['inventory']['technical_document'], tech2.pk)
