from datetime import datetime, timezone as dt_timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import uuid

from django.conf import settings
from django.core.cache import cache
from django.db import connection
from django.test import SimpleTestCase, TestCase

from adapters import case_uploads, sow_pdf
from apps.core import project_list
from apps.pmo import gates, schedules, weekly_deck


EXPECTED_INDEXES = {
    'core_audit_case_id_idx',
    'core_audit_case_act_id_idx',
    'core_audit_action_pat_idx',
    'id_grant_user_act_act_idx',
    'id_staffacct_user_id_idx',
    'pol_state_cfg_id_idx',
    'pol_state_cfg_st_id_idx',
    'wf_outbox_queue_idx',
    'wf_htask_st_case_id_idx',
    'wf_htask_case_kind_st_idx',
    'wf_htask_fkey_pat_idx',
    'wf_fwork_queue_idx',
    'wf_fwork_case_def_st_idx',
    'wf_fwork_case_st_idx',
    'wf_fattempt_act_id_idx',
    'wf_fattempt_phase_ts_idx',
    'doc_pubjob_queue_idx',
    'fin_invjob_queue_idx',
}


class Phase2DatabaseIndexTests(TestCase):
    def test_all_phase2_postgres_indexes_exist_with_pattern_ops(self):
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = current_schema() AND indexname = ANY(%s)",
                [sorted(EXPECTED_INDEXES)],
            )
            found = dict(cursor.fetchall())
        self.assertEqual(set(found), EXPECTED_INDEXES)
        self.assertIn('varchar_pattern_ops', found['core_audit_action_pat_idx'])
        self.assertIn('varchar_pattern_ops', found['wf_htask_fkey_pat_idx'])

    def test_commercial_reconcile_allows_operational_non_synthetic_cases(self):
        from django.core.exceptions import ValidationError
        from apps.workflows import factory_commercial

        fake_work = SimpleNamespace(
            pk=999,
            case_id=uuid.uuid4(),
            case=SimpleNamespace(synthetic=False),
            definition='commercial/v1',
            status='waiting_effect',
            source_head_id=None,
            policy_id=None,
            revision=1,
            lease_until=None,
        )
        fake_qs = SimpleNamespace(
            select_for_update=lambda *_a, **_kw: SimpleNamespace(
                select_related=lambda *a: SimpleNamespace(get=lambda **kw: fake_work),
            ),
        )
        class _Empty(list):
            def first(self):
                return None

        fake_pub_qs = SimpleNamespace()
        fake_pub_qs.filter = lambda *_a, **_kw: fake_pub_qs
        fake_pub_qs.select_related = lambda *_a, **_kw: fake_pub_qs
        fake_pub_qs.order_by = lambda *_a: _Empty()
        with patch.object(factory_commercial.Work, 'objects', fake_qs), \
             patch('apps.workflows.factory.access'), \
             patch('apps.workflows.factory_execution.require_control'), \
             patch('apps.documents.models.PublicationJob.objects', fake_pub_qs):
            with self.assertRaisesMessage(ValidationError, 'No original uncertain publication needs reconciliation.'):
                factory_commercial.reconcile(SimpleNamespace(pk=1), 999, 1)

    def test_activate_specialist_reading_applies_org_wide_and_copies_to_new_projects(self):
        from io import StringIO
        from django.core.management import call_command
        from apps.agents import specialist_coordination
        from apps.core.models import Case
        from apps.policy import organisation_rules
        from apps.policy.services import resolve

        call_command(
            'start_organisation',
            tenant='p2spec',
            home='Phase2 Specialist Org',
            admin_username='p2spec-admin',
            admin_name='Admin One',
            admin_email='admin@p2spec.test',
            stdout=StringIO(),
        )
        home = organisation_rules.current_set('p2spec', False).home
        model = 'deepseek/deepseek-v4.1-flash-1017'
        out = StringIO()
        call_command('activate_specialist_reading', tenant='p2spec', model=model, apply=True, stdout=out)
        self.assertIn('Activated OPS.specialist_source_reading', out.getvalue())

        home_res = resolve('OPS.specialist_source_reading', home)
        self.assertEqual(home_res.status, 'ACTIVE')
        self.assertEqual(home_res.configuration.envelope['value']['model'], model)
        self.assertTrue(home_res.configuration.envelope['value']['coordinate_specialists'])

        project = Case.objects.create(tenant='p2spec', title='Live Client Project', kind='project', synthetic=False)
        applied, needing = organisation_rules.apply_to_new_project(project)
        self.assertIn('OPS.specialist_source_reading', [cfg.component for cfg in applied])
        self.assertEqual(needing, [])
        self.assertEqual(resolve('OPS.specialist_source_reading', project).status, 'ACTIVE')
        self.assertTrue(specialist_coordination.source_authorised(SimpleNamespace(case=project)))

        # Second run is idempotent.
        out2 = StringIO()
        call_command('activate_specialist_reading', tenant='p2spec', model=model, stdout=out2)
        self.assertIn('home=ACTIVE (matches=True)', out2.getvalue())
        self.assertIn('org_scope=ACTIVE (matches=True)', out2.getvalue())


class Phase2CachingAndPoolingTests(SimpleTestCase):
    def test_indexed_policy_errors_match_full_validator(self):
        from jsonschema import Draft202012Validator, FormatChecker
        from apps.policy.envelope_validation import envelope_errors, _guard
        from apps.policy.registry import envelope_schema, components

        full = Draft202012Validator(envelope_schema(), format_checker=FormatChecker())

        def errors(iterator):
            return [(list(e.path), e.validator, e.message) for e in iterator]

        for component in [*components(), [], None, "unregistered"]:
            with self.subTest(component=component):
                data = {"component_id": component, "slot_id": "unknown",
                        "component_schema_ref": "wrong", "value": {"bad": True}}
                self.assertEqual(errors(envelope_errors(data)), errors(full.iter_errors(data)))
        for data in ({}, None, [], {"component_id": "OPS.specialist_source_reading"}):
            self.assertEqual(errors(envelope_errors(data)), errors(full.iter_errors(data)))
        condition = {"properties": {"component_id": {"const": "A"}}}
        self.assertIsNone(_guard({"if": condition, "then": {}, "else": False}))
        self.assertIsNone(_guard({"if": {**condition, "required": ["other"]}, "then": {}}))

    def setUp(self):
        cache.clear()
        case_uploads._s3_client.cache_clear()

    def tearDown(self):
        cache.clear()
        case_uploads._s3_client.cache_clear()

    def test_sow_pdf_render_caches_by_exact_content_and_preview_flag(self):
        doc = {'cover': {'project': 'Sample SOW'}, 'prepared_by': {'organisation': 'PSL'}, 'version': 1}
        calls = []

        def fake_render(self_deck):
            calls.append((dict(self_deck.d), self_deck.preview))
            return f"%PDF-{self_deck.d['version']}-{self_deck.preview}".encode()

        with patch.object(sow_pdf, '_glyphs', return_value=True), \
             patch.object(sow_pdf.Deck, 'render', fake_render):
            first = sow_pdf.render(doc, preview=False)
            second = sow_pdf.render(doc, preview=False)
            preview_bytes = sow_pdf.render(doc, preview=True)
            changed = sow_pdf.render({**doc, 'version': 2}, preview=False)

        self.assertEqual(first, second)
        self.assertNotEqual(first, preview_bytes)
        self.assertNotEqual(first, changed)
        self.assertEqual(len(calls), 3)

    def test_weekly_deck_render_caches_by_immutable_version_and_window(self):
        v1 = SimpleNamespace(
            pk=101,
            number=1,
            payload_sha256='a' * 64,
            payload={'sections': [
                {'heading': 'executive_summary', 'text': 'On track.'},
                {'heading': 'scope', 'text': 'Core delivery.'},
                {'heading': 'timeline', 'text': 'Week 4 of 8.'},
                {'heading': 'status', 'text': 'Green.'},
                {'heading': 'dependencies', 'text': 'None.'},
                {'heading': 'risks', 'text': 'Low.'},
                {'heading': 'next_steps', 'text': 'Ship UAT.'},
            ]},
        )
        v2 = SimpleNamespace(**{**v1.__dict__, 'pk': 102, 'number': 2, 'payload_sha256': 'b' * 64})
        report = SimpleNamespace(
            start_at=datetime(2026, 12, 1, tzinfo=dt_timezone.utc),
            end_at=datetime(2026, 12, 7, tzinfo=dt_timezone.utc),
        )
        with patch.object(weekly_deck, 'Presentation', wraps=weekly_deck.Presentation) as pres:
            first = weekly_deck.render(v1, report)
            second = weekly_deck.render(v1, report)
            third = weekly_deck.render(v2, report)

        self.assertEqual(first, second)
        self.assertTrue(first.startswith(b'PK'))
        self.assertEqual(pres.call_count, 2)
        self.assertTrue(third.startswith(b'PK'))

    def test_s3_client_is_pooled_by_config_tuple(self):
        env_a = {
            'PSL_UPLOAD_BUCKET': 'b1',
            'PSL_UPLOAD_ENDPOINT': 'https://s3-a.example.com',
            'PSL_UPLOAD_REGION': 'us-west-2',
            'PSL_UPLOAD_ACCESS_KEY_ID': 'ak1',
            'PSL_UPLOAD_SECRET_ACCESS_KEY': 'sk1',
        }
        env_b = {**env_a, 'PSL_UPLOAD_ENDPOINT': 'https://s3-b.example.com'}
        created = []

        def fake_boto_client(*args, **kwargs):
            obj = {'endpoint': kwargs.get('endpoint_url'), 'n': len(created) + 1}
            created.append(obj)
            return obj

        with patch('boto3.client', side_effect=fake_boto_client):
            with patch.dict('os.environ', env_a, clear=False):
                c1, n1 = case_uploads.bucket()
                c2, n2 = case_uploads.bucket()
            with patch.dict('os.environ', env_b, clear=False):
                c3, _ = case_uploads.bucket()

        self.assertIs(c1, c2)
        self.assertEqual(n1, 'b1')
        self.assertEqual(n2, 'b1')
        self.assertIsNot(c1, c3)
        self.assertEqual(len(created), 2)

    def test_project_list_counts_cache_invalidates_on_revision_task_policy_or_grant_change(self):
        actor = SimpleNamespace(pk=7)
        case_v1 = SimpleNamespace(pk=uuid.uuid4(), revision=3)
        case_v2 = SimpleNamespace(pk=case_v1.pk, revision=4)
        work = SimpleNamespace(pk=11, revision=2, status='ready', invoice_id=None, definition='planning/v1')

        with patch('apps.workflows.factory_views.presentation', return_value={'state': 'ok'}) as pres, \
             patch('apps.workflows.factory_views.decision_inbox_row', return_value=True), \
             patch('apps.workflows.factory_views.exception_inbox_row', return_value=False):
            r1 = project_list._counts(actor, [work], False, case=case_v1, task_marker=(1, 50), policy_marker=9, actor_grants=['factory.read'])
            r2 = project_list._counts(actor, [work], False, case=case_v1, task_marker=(1, 50), policy_marker=9, actor_grants=['factory.read'])
            self.assertEqual(r1, (1, 0))
            self.assertEqual(r2, (1, 0))
            self.assertEqual(pres.call_count, 1)

            # Revision bump invalidates immediately.
            project_list._counts(actor, [work], False, case=case_v2, task_marker=(1, 50), policy_marker=9, actor_grants=['factory.read'])
            self.assertEqual(pres.call_count, 2)
            # Task marker change invalidates immediately.
            project_list._counts(actor, [work], False, case=case_v1, task_marker=(2, 51), policy_marker=9, actor_grants=['factory.read'])
            self.assertEqual(pres.call_count, 3)
            # Policy marker change invalidates immediately.
            project_list._counts(actor, [work], False, case=case_v1, task_marker=(1, 50), policy_marker=10, actor_grants=['factory.read'])
            self.assertEqual(pres.call_count, 4)
            # Grant change invalidates immediately.
            project_list._counts(actor, [work], False, case=case_v1, task_marker=(1, 50), policy_marker=9, actor_grants=['factory.read', 'finance.read'])
            self.assertEqual(pres.call_count, 5)

    def test_ci_and_repo_hygiene_contracts(self):
        root = Path(settings.BASE_DIR)
        if (root / '.github' / 'workflows' / 'backend-checks.yml').exists():
            ci = (root / '.github' / 'workflows' / 'backend-checks.yml').read_text(encoding='utf-8')
            self.assertIn('makemigrations --check --dry-run', ci)
            self.assertIn('tests.test_phase2_hardening', ci)
        if (root / 'frontend' / 'eslint.config.mjs').exists():
            eslint = (root / 'frontend' / 'eslint.config.mjs').read_text(encoding='utf-8')
            self.assertIn('src/api/live-schema.d.ts', eslint)
        self.assertFalse((root / 'backups' / 'nonapplied').exists())
