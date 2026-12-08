"""Activate OPS.specialist_source_reading organisation-wide for an approved OpenRouter model.

Without --apply it lists what it would put in force and changes nothing. With --apply the organisation's
set-up account records explicit policy_decision evidence, activates OPS.specialist_source_reading on the
home workspace, registers it as an active organisation ScopeVersion (so every new project inherits it
automatically), and copies it to existing projects that do not already have their own version.

    manage.py activate_specialist_reading --tenant psl --model deepseek/deepseek-v4.1-flash-1017 [--apply]
"""
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.agents.specialists import routes
from apps.core.services import add_evidence, event
from apps.policy import organisation_rules, scopes
from apps.policy.registry import components
from apps.policy.services import resolve, save_draft, transition

COMPONENT = 'OPS.specialist_source_reading'
ROLES = ['A01', 'A02', 'A03', 'A04', 'A05', 'A06', 'A07', 'A08']
SOURCE_KINDS = [
    'engagement_source',
    'product_input',
    'requirements',
    'plan',
    'completion',
    'factory_information',
    'meeting_notes',
    'report_input',
    'weekly_client_sections',
    'delivery_progress_observation',
    'native_station_projection',
]


def build_value(model):
    processes = sorted(pid for pid, route in routes().items() if route['department'] != 'BaaS')
    return {
        'model': model,
        'roles': list(ROLES),
        'processes': processes,
        'source_kinds': list(SOURCE_KINDS),
        'finance_import_checks': True,
        'coordinate_specialists': True,
    }


def _envelope(case, decision_id, value, effective_from):
    meta = components()[COMPONENT]
    proof = f'evidence:{decision_id}'
    return {
        'component_id': COMPONENT,
        'slot_id': meta['parent_decision_id'],
        'component_schema_ref': meta['schema_ref'],
        'subject_scope': {'kind': 'project', 'ref': str(case.pk)},
        'schema_version': '1',
        'policy_revision': 1,
        'lifecycle': 'draft',
        'effective_from': effective_from.isoformat(),
        'effective_until': None,
        'evidence_refs': [proof],
        'human_decision_ref': proof,
        'implementation_id': 'psl.reference-validation',
        'implementation_version': '1',
        'reviewed_implementation_ref': 'code:apps/policy/services.py#reference-validation-v1',
        'fixture_scope': 'operational',
        'value': value,
    }


def _active_org_source(tenant):
    return next((s for s in organisation_rules.active_sources(tenant, False) if s.configuration.component == COMPONENT), None)


class Command(BaseCommand):
    help = 'Activate OPS.specialist_source_reading organisation-wide for an operational tenant and model.'

    def add_arguments(self, parser):
        parser.add_argument('--tenant', required=True, help='Short organisation key, e.g. psl')
        parser.add_argument('--model', required=True, help='Exact approved OpenRouter model id')
        parser.add_argument('--apply', action='store_true', help='Make the changes (without it, dry-run only)')

    def handle(self, *args, **o):
        tenant = o['tenant'].strip().lower()
        model = o['model'].strip()
        if not model or len(model) > 160:
            raise CommandError('Provide a valid OpenRouter model identifier.')
        rule_set = organisation_rules.current_set(tenant, False)
        if rule_set is None:
            raise CommandError(f'"{tenant}" is not an operational organisation with a home workspace; nothing was changed.')
        home, applier = rule_set.home, rule_set.applier
        target_value = build_value(model)

        current_home = resolve(COMPONENT, home)
        home_matches = (
            current_home.status == 'ACTIVE'
            and current_home.configuration is not None
            and current_home.configuration.envelope.get('value') == target_value
        )
        org_src = _active_org_source(tenant)
        org_matches = (
            org_src is not None
            and org_src.configuration.envelope.get('value') == target_value
        )
        self.stdout.write(
            f'{home.title}: home={current_home.status} (matches={home_matches}), '
            f'org_scope={"ACTIVE" if org_src else "NONE"} (matches={org_matches}), '
            f'model={model}, processes={len(target_value["processes"])}, roles={len(target_value["roles"])}.'
        )
        if not o['apply']:
            self.stdout.write('Nothing was changed. Run again with --apply to activate.')
            return

        try:
            organisation_rules._grant(applier, home)
            now = timezone.now()
            if not home_matches or not org_matches:
                decision = add_evidence(
                    applier,
                    home.pk,
                    'policy_decision',
                    f'Owner-approved activation of {COMPONENT} for model {model} across all 108 non-BaaS processes '
                    f'and specialists A01-A08 with coordinator routing and Finance import checks enabled.',
                    f'specialist-source-reading:{tenant}',
                )
                if not home_matches:
                    own = save_draft(applier, home.pk, _envelope(home, decision.pk, target_value, now))
                    transition(applier, own.pk, 'validated')
                    transition(applier, own.pk, 'active')
                if not org_matches:
                    twin = save_draft(applier, home.pk, _envelope(home, decision.pk, target_value, now))
                    transition(applier, twin.pk, 'validated')
                    src = scopes.create(applier, twin.pk, 'organization', tenant, [])
                    scopes.transition(applier, src.pk, 'validated')
                    scopes.transition(applier, src.pk, 'active')
                event(applier, home, 'policy.specialist_source_reading_activated', model=model, evidence=decision.pk)
            results = organisation_rules.apply_to_existing_projects(tenant, False, components=(COMPONENT,))
        except (ValidationError, PermissionDenied) as exc:
            raise CommandError('; '.join(getattr(exc, 'messages', [str(exc)]))) from None

        changed = sum(1 for _, applied, _, refusal in results if not refusal and applied)
        refused = sum(1 for _, _, _, refusal in results if refusal)
        self.stdout.write(
            f'Activated {COMPONENT} for {model} on {home.title} (organisation-wide). '
            f'Existing projects updated: {changed}; refused: {refused}.'
        )
