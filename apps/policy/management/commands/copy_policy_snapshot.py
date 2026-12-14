"""Apply a non-secret production policy snapshot to a LOCAL database so local runs wait where production waits.

Uses the same services as the Setup screens (reference + draft + validate + activate), so every change is versioned
and audited. Never run against production: it refuses unless PSL_ENV=development and no Railway variables are present.
--dry-run runs the whole path (including validation) inside one transaction and rolls it back.
"""
import json
import os
from pathlib import Path

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.utils import timezone

from apps.core.models import Case
from apps.identity.models import Grant
from apps.policy.models import Configuration
from apps.policy.registry import components
from apps.policy.services import PolicyHold, reference_values, resolve, save_draft, transition

DEFAULT = 'delivery/connect/parity/prod-policy-13dec.json'
TEST_DATABASES = {'psl_fresh'}


class DryRun(Exception):
    pass


def current_content(resolution):
    config = resolution.configuration
    value = config.envelope['value']
    if isinstance(value, dict) and 'artifact_ref' in value:
        return reference_values(config)[0]
    return value


def eligible_actor(case, wanted):
    from django.contrib.auth import get_user_model
    users = get_user_model().objects.filter(is_active=True)
    if wanted:
        return users.filter(username=wanted).first()
    for action in ('policy.configure', 'policy.activate'):
        users = users.filter(grant__case=case, grant__active=True, grant__action=action)
    return users.distinct().order_by('pk').first()


class Command(BaseCommand):
    help = 'Apply a non-secret production policy snapshot to the local database through the Setup services.'

    def add_arguments(self, parser):
        parser.add_argument('--snapshot', default=DEFAULT)
        parser.add_argument('--case', action='append', default=[], help='Limit to these project ids (repeatable).')
        parser.add_argument('--actor', default='', help='Username with policy.configure and policy.activate; default picks one per case.')
        parser.add_argument('--dry-run', action='store_true', help='Validate and report, then roll everything back.')
        parser.add_argument('--add-missing', action='store_true', help='Also create line profiles a case does not have yet.')
        parser.add_argument('--include-in-flight', action='store_true',
                            help='Also change a line profile while work on that line is still open (open work then needs revalidation).')
        parser.add_argument('--governed-provider', action='store_true',
                            help='Use the production coordinator provider (needs live model access) instead of the local synthetic one.')
        parser.add_argument('--allow-test-database', action='store_true')

    def handle(self, *args, **o):
        name = connection.settings_dict['NAME']
        if os.environ.get('PSL_ENV') != 'development' or any(k.startswith('RAILWAY_') for k in os.environ):
            raise CommandError('Local databases only: PSL_ENV must be development and no Railway variables may be set.')
        if name in TEST_DATABASES and not o['allow_test_database']:
            raise CommandError(f'{name} is the test database; pass --allow-test-database to override.')
        path = Path(o['snapshot'])
        path = path if path.is_absolute() else settings.BASE_DIR / path
        snap = json.loads(path.read_text(encoding='utf-8'))
        if snap.get('format') != 1:
            raise CommandError('Unsupported snapshot format')
        cases = Case.objects.filter(kind='project').order_by('created_at')
        if o['case']:
            cases = cases.filter(pk__in=o['case'])
        self.stdout.write(f"Database {name}; snapshot {path.name}; {'DRY RUN (rolled back)' if o['dry_run'] else 'APPLYING'}; {cases.count()} project(s)")
        totals = {}
        try:
            with transaction.atomic():
                for case in cases:
                    self.one_case(case, snap, o, totals)
                if o['dry_run']:
                    raise DryRun
        except DryRun:
            pass
        self.stdout.write('Summary: ' + ', '.join(f'{k}={v}' for k, v in sorted(totals.items())))

    def one_case(self, case, snap, o, totals):
        def count(key, line=None):
            totals[key] = totals.get(key, 0) + 1
            if line:
                self.stdout.write(f'  {line}')
        actor = eligible_actor(case, o['actor'])
        evidence = case.evidence.filter(kind='policy_decision').order_by('-pk').first()
        self.stdout.write(f'{str(case.pk)[:8]} {"synthetic" if case.synthetic else "operational"}')
        if not actor or not evidence:
            count('case_skipped', 'skipped: no user with policy.configure+policy.activate or no recorded policy decision')
            return
        for component, spec in snap['components'].items():
            resolution = resolve(component, case)
            exists = resolution.status == 'ACTIVE'
            if not exists and component not in snap['add_everywhere'] and not o['add_missing']:
                continue
            desired = self.desired(case, component, spec, snap, o, current_content(resolution) if exists else None)
            if exists and desired == current_content(resolution):
                count('same')
                continue
            if exists and not o['include_in_flight'] and self.in_flight(case, desired):
                count('held_in_flight', f'{component}: open work on this line; not changed (use --include-in-flight)')
                continue
            diff = self.diff(current_content(resolution) if exists else None, desired)
            try:
                with transaction.atomic():
                    self.apply(actor, case, component, desired, evidence)
            except (ValidationError, PermissionDenied, PolicyHold, ValueError, KeyError) as exc:
                text = '; '.join(getattr(exc, 'messages', None) or [str(exc)])[:200]
                count('failed', f'{component}: FAILED {text}')
                continue
            count('changed' if exists else 'created', f"{component}: {'update' if exists else 'new'} {diff}")

    def desired(self, case, component, spec, snap, o, current):
        content = json.loads(json.dumps(spec['content']))
        if content.get('data_scope', '').startswith('$CODE_CONSTANT:'):
            from adapters.factory_planner_contracts import DATA_SCOPE
            content['data_scope'] = DATA_SCOPE
        if spec['storage'] == 'inline':
            return content
        if current is not None:
            merged = dict(current)
            for key in snap['gate_keys']:
                if key in content:
                    merged[key] = content[key]
            if o['governed_provider'] and 'provider' in content:
                merged['provider'] = content['provider']
            return merged
        for key in snap['keep_local_keys']:
            if key.endswith('_id') and key in content:
                content[key] = None  # principals are local; the schema still needs the key
            elif key not in ('provider',):
                content.pop(key, None)
        if 'provider' in content and not o['governed_provider']:
            content['provider'] = 'synthetic_factory_v1' if case.synthetic else content['provider']
        return content

    def in_flight(self, case, desired):
        from apps.workflows.factory_models import FactoryWork
        definition = desired.get('definition')
        if not definition:
            return False
        return FactoryWork.objects.filter(case=case, definition=definition).exclude(status__in=('verified', 'cancelled')).exists()

    def diff(self, old, new):
        if old is None:
            return '(created)'
        keys = [k for k in new if old.get(k) != new[k]]
        short = lambda v: v if len(json.dumps(v)) < 40 else f'<{len(v)} items>'
        return ', '.join(f'{k}: {short(old.get(k))} -> {short(new[k])}' for k in keys)[:300]

    def apply(self, actor, case, component, content, evidence):
        spec = components()[component]
        if component == 'OPS.specialist_source_reading':
            proof = f'evidence:{evidence.pk}'
            config = save_draft(actor, case.pk, {
                'component_id': component, 'slot_id': spec['parent_decision_id'], 'component_schema_ref': spec['schema_ref'],
                'subject_scope': {'kind': 'project', 'ref': str(case.pk)}, 'schema_version': '1', 'policy_revision': 1,
                'lifecycle': 'draft', 'effective_from': timezone.now().isoformat(), 'effective_until': None,
                'evidence_refs': [proof], 'human_decision_ref': proof, 'implementation_id': 'psl.reference-validation',
                'implementation_version': '1', 'reviewed_implementation_ref': 'code:apps/policy/services.py#reference-validation-v1',
                'fixture_scope': 'synthetic_test' if case.synthetic else 'operational', 'value': content})
        else:
            from apps.policy.operator_drafts import draft_operator_policy
            config = draft_operator_policy(actor, case.pk, component, content, evidence.pk, timezone.now())
        transition(actor, config.pk, 'validated')
        transition(actor, config.pk, 'active')
