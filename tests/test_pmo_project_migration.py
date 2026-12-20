"""PMO Lead multi-turn project migration in Tola chat: classify, confirm, provision, and verify Admin visibility."""
from datetime import timedelta
import json
import os
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone

from adapters import openrouter
from apps.agents import assistant, chat_project_migration, upload_views
from apps.core.evidence_access import public_evidence, public_timeline
from apps.core.models import Audit, Case, Evidence
from apps.identity import intake as identity, staff
from apps.pmo import project_migration
from . import test_chat_operations as ops


def _call(name, **args):
    return {'role': 'assistant', 'content': None, 'tool_calls': [
        {'id': name, 'type': 'function', 'function': {'name': name, 'arguments': json.dumps(args)}}]}


def _answer(text):
    return {'role': 'assistant', 'content': text}


@patch.dict(os.environ, {'PSL_OPENROUTER_COORDINATION': '0', 'OPENROUTER_MODEL': 'mock/flash',
                         'OPENROUTER_API_KEY': 'fixture', 'PSL_PMO_REASONING': '1'})
class PMOProjectMigrationTests(TestCase):
    sample = ops.OperationTests.sample
    setUpTestData = classmethod(sample.setUpTestData.__func__)

    def setUp(self):
        ops.OperationTests.setUp(self)
        User = get_user_model()
        self.pmo_lead = User.objects.create_user(username='pmo.lead.mig', email='pmo.lead.mig@psl.com', password='x')
        invite = staff.invite_person(self.admin, self.case.pk, 'pmo.lead.mig@psl.com', 'pmo-lead', mode='lead')
        staff.accept(self.pmo_lead, invite.token)
        # Grant technical TenantAuthority to create project workspaces (matching production PMO Lead).
        self.admin.is_superuser = True
        self.admin.save(update_fields=['is_superuser'])
        identity.provision(
            self.admin,
            self.pmo_lead,
            self.case.tenant,
            {
                'format': 'psl.tenant-access/v3',
                'create_cases': True,
                'manage_access': False,
                'kinds': ['project'],
                'allowed_actions': ['case.read', 'evidence.add', 'document.read', 'rfp.read', 'rfp.intake'],
                'initial_actions': ['case.read', 'evidence.add', 'document.read', 'rfp.read', 'rfp.intake'],
                'classification': 'synthetic' if self.case.synthetic else 'operational',
            },
            timezone.now() + timedelta(days=30),
            True,
            'PMO Lead project migration test authority',
        )
        self.tola_room = assistant.AssistantConversation.objects.create(
            actor=self.pmo_lead, case=self.case, persona='tola', scope='department', title='PMO',
        )

    def _run_turn(self, actor, conversation, text, *, files=None):
        turn = assistant.reserve(actor, conversation.pk, uuid4(), text, file_upload_ids=files or [])
        if turn.status == 'queued':
            claimed = assistant.claim_turn(turn.pk)
            self.assertIsNotNone(claimed)
            assistant.answer_claim(claimed, 'mock/flash')
            turn.refresh_from_db()
        return turn

    def test_pmo_lead_multi_turn_migration_classifies_provisions_and_is_visible_to_admin(self):
        sow_upload = upload_views.upload_file(
            self.pmo_lead, self.tola_room.case,
            SimpleUploadedFile('acme-sow.txt', b'Scope of Work for Acme Core Banking Upgrade. Total value NGN 45M.', content_type='text/plain'),
        )
        plan_upload = upload_views.upload_file(
            self.pmo_lead, self.tola_room.case,
            SimpleUploadedFile('acme-plan.csv', b'milestone,target_date,status\nDiscovery,2026-11-15,completed\nUAT,2027-01-20,in_progress\n', content_type='text/csv'),
        )
        cases_before = Case.objects.count()

        # Turn 1: PMO Lead uploads SOW + Plan; Tola checks migration_guide and asks for missing Costing.
        turn1_calls = [
            _call('migration_guide'),
            _answer('I classified acme-sow.txt as SOW and acme-plan.csv as Project Plan. Please attach the Costing sheet if you have it.'),
        ]
        with patch.object(openrouter, 'chat_step', side_effect=turn1_calls):
            t1 = self._run_turn(self.pmo_lead, self.tola_room, 'Migrate Acme Core Banking from these files', files=[sow_upload.pk, plan_upload.pk])
        self.assertEqual(t1.status, 'answered')
        self.assertEqual(Case.objects.count(), cases_before)

        # Turn 2: PMO Lead attaches Costing sheet; Tola proposes full migration across all 3 accumulated uploads.
        cost_upload = upload_views.upload_file(
            self.pmo_lead, self.tola_room.case,
            SimpleUploadedFile('acme-costing.csv', b'item,amount_ngn\nEngineering,30000000\nQA,15000000\n', content_type='text/csv'),
        )
        turn2_calls = [
            _call('migration_guide'),
            _call(
                'propose_project_migration',
                project_name='Acme Core Banking Upgrade',
                client_name='Acme Bank',
                current_phase='delivery',
                files=[
                    {'upload_id': sow_upload.pk, 'slot': 'sow', 'note': 'Master SOW'},
                    {'upload_id': plan_upload.pk, 'slot': 'plan', 'note': 'Delivery schedule'},
                    {'upload_id': cost_upload.pk, 'slot': 'costing', 'note': 'Approved budget'},
                ],
                milestones=[
                    {'name': 'Discovery', 'status': 'completed_pending_proof', 'target_date': '2026-11-15'},
                    {'name': 'UAT', 'status': 'in_progress', 'target_date': '2027-01-20'},
                ],
                missing_items=['Signed SOW copy (signature)', 'Discovery completion sign-off'],
                summary='Migrated active delivery project with SOW, Plan and Costing.',
            ),
        ]
        with patch.object(openrouter, 'chat_step', side_effect=turn2_calls):
            t2 = self._run_turn(self.pmo_lead, self.tola_room, 'Here is the costing sheet, prepare the migration', files=[cost_upload.pk])
        self.assertEqual(t2.status, 'answered')
        self.assertEqual((t2.operation.get('result') or {}).get('status'), 'Check before I proceed')
        self.assertIn('Confirm project migration', (t2.operation.get('result') or {}).get('suggestions') or [])
        # Still zero new projects created before explicit confirmation.
        self.assertEqual(Case.objects.count(), cases_before)

        # Turn 3: PMO Lead confirms -> project created, all 3 files classified into native Evidence slots, Admin sees it.
        t3 = self._run_turn(self.pmo_lead, self.tola_room, 'Confirm project migration')
        self.assertEqual(t3.status, 'answered')
        self.assertEqual((t3.operation.get('result') or {}).get('status'), 'Project migrated')
        self.assertEqual(Case.objects.count(), cases_before + 1)

        migrated = Case.objects.get(title='Acme Core Banking Upgrade', kind='project')
        kinds = set(public_evidence(migrated.evidence.all()).values_list('kind', flat=True))
        self.assertTrue({'sow', 'plan', 'costing', 'project_migration_manifest'} <= kinds)
        # Audit event on migrated project and visible in public_timeline for Admin.
        proj_audit = Audit.objects.filter(case=migrated, action='pmo.project_migrated').first()
        self.assertIsNotNone(proj_audit)
        self.assertEqual(proj_audit.data['filed_count'], 3)
        self.assertTrue(public_timeline(migrated).filter(pk=proj_audit.pk).exists())

    def test_cancel_creates_nothing(self):
        doc = upload_views.upload_file(
            self.pmo_lead, self.tola_room.case,
            SimpleUploadedFile('draft-sow.txt', b'Draft SOW content', content_type='text/plain'),
        )
        cases_before = Case.objects.count()
        with patch.object(openrouter, 'chat_step', side_effect=[
            _call('propose_project_migration', project_name='Cancel Me Project', current_phase='planning',
                  files=[{'upload_id': doc.pk, 'slot': 'sow'}]),
        ]):
            t1 = self._run_turn(self.pmo_lead, self.tola_room, 'Migrate Cancel Me Project', files=[doc.pk])
        self.assertEqual((t1.operation.get('result') or {}).get('status'), 'Check before I proceed')
        t2 = self._run_turn(self.pmo_lead, self.tola_room, 'Cancel')
        self.assertEqual((t2.operation.get('result') or {}).get('status'), 'Cancelled')
        self.assertEqual(Case.objects.count(), cases_before)

    def test_pmo_member_and_finance_lead_cannot_migrate_projects(self):
        User = get_user_model()
        member = User.objects.create_user(username='pmo.member.mig', email='pmo.member.mig@psl.com', password='x')
        invite = staff.invite_person(self.admin, self.case.pk, 'pmo.member.mig@psl.com', 'pmo-lead', mode='member')
        staff.accept(member, invite.token)
        member_room = assistant.AssistantConversation.objects.create(
            actor=member, case=self.case, persona='tola', scope='department', title='PMO',
        )
        self.assertFalse(chat_project_migration.can_migrate(member_room))
        offered_tools = []
        with patch.object(openrouter, 'chat_step', side_effect=lambda m, msgs, tools, **kw: (offered_tools.extend(t['function']['name'] for t in tools), _answer('Only PMO Lead can migrate projects.'))[1]):
            self._run_turn(member, member_room, 'Can I migrate a project?')
        self.assertNotIn('migration_guide', offered_tools)
        self.assertNotIn('propose_project_migration', offered_tools)
        with self.assertRaises(PermissionDenied):
            project_migration.migrate_project(
                member, tenant=self.case.tenant, synthetic=self.case.synthetic,
                operation_key=uuid4(), project_name='Blocked', current_phase='planning',
                uploads_with_slots=[{'upload_id': 1, 'slot': 'sow'}],
            )
        # Finance Lead also cannot migrate PMO projects.
        with self.assertRaises(PermissionDenied):
            project_migration.migrate_project(
                self.lead, tenant=self.case.tenant, synthetic=self.case.synthetic,
                operation_key=uuid4(), project_name='Blocked Finance', current_phase='planning',
                uploads_with_slots=[{'upload_id': 1, 'slot': 'sow'}],
            )
