"""The PMO Lead may return a draft for rework: one company-wide rule (design engineer decision, 9 Dec 2026, PSL to confirm).

A reviewer who can approve a draft must be able to send it back with a note. The decision-action matrix
(D05.decision_action_matrix) said nobody may return anything, so a returned draft was refused. This adds one rule, the PMO Lead
may "return" (not reject, withdraw or reopen), to the organisation's matrix on the home workspace, carrying every other section
of the version in force unchanged, and shares it as the organisation's rule so every project has it. A project's own matrix is
never replaced (apps/policy/organisation_rules.has_own). Same mechanism as the pre-sale decisions (presale_rules).
"""
import uuid
from datetime import timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.core.services import add_evidence, event

from . import organisation_rules, presale_rules
from .registry import components
from .services import _resolve, reference_values, register_reference, save_draft, transition

COMPONENT = presale_rules.COMPONENT
RULE = {'role': 'PMO Lead', 'actions': ['return']}


def has_rule(config):
    if config is None:
        return False
    return any(row.get('role') == RULE['role'] and 'return' in row.get('actions', [])
               for row in reference_values(config)[0].get('rules', []))


@transaction.atomic
def put_in_force(tenant):
    """The matrix version with the PMO Lead return rule on the home workspace and shared as the organisation's rule; True if changed."""
    rule_set = organisation_rules.current_set(tenant, False)
    if rule_set is None:
        raise ValidationError(f'"{tenant}" has no home workspace for organisation rules.')
    home, applier = rule_set.home, rule_set.applier
    current = presale_rules.in_force(home)
    source = presale_rules.organisation_source(home)
    if has_rule(current) and source is not None and presale_rules.publication(home, current)[0] == 'current':
        return False
    organisation_rules._grant(applier, home)
    if not has_rule(current):
        decision = add_evidence(applier, home.pk, 'policy_decision',
                                'The PMO Lead may return a draft for rework, organisation-wide (design engineer decision, '
                                '9 Dec 2026; PSL to confirm). Reject, withdraw and reopen stay unconfigured.',
                                f'return-rule:{tenant}')
        home.refresh_from_db(fields=['revision'])
        content, schema = ({}, presale_rules.MINIMUM)
        if current is not None:
            record = presale_rules._record(current)
            content, schema = dict(record.content), record.schema_ref
        rules = [dict(row) for row in content.get('rules', [])]
        rules.append(dict(RULE))
        content['rules'] = rules
        reference = register_reference(applier, home.pk, f'return-rule:{uuid.uuid4()}', schema, content, decision.pk)
        config = save_draft(applier, home.pk, {
            'slot_id': 'D05', 'component_id': COMPONENT, 'component_schema_ref': components()[COMPONENT]['schema_ref'],
            'schema_version': '1', 'policy_revision': 1, 'lifecycle': 'draft',
            'subject_scope': {'kind': 'project', 'ref': str(home.pk)},
            'effective_from': (timezone.now() - timedelta(seconds=1)).isoformat(), 'effective_until': None,
            'evidence_refs': [f'evidence:{decision.pk}'], 'human_decision_ref': f'evidence:{decision.pk}',
            'implementation_id': 'psl.reference-validation', 'implementation_version': '1',
            'reviewed_implementation_ref': 'code:apps/policy/services.py#reference-validation-v1',
            'fixture_scope': 'operational',
            'value': {'artifact_ref': reference.ref, 'artifact_version': reference.version, 'sha256': reference.sha256,
                      'schema_ref': reference.schema_ref}})
        transition(applier, config.pk, 'validated')
        transition(applier, config.pk, 'active')
        current = config
    home.refresh_from_db(fields=['revision'])
    presale_rules.share(applier, home.pk, current.pk, home.revision)
    event(applier, home, 'policy.return_rule_in_force', configuration=current.pk)
    return True


def ensure(case):
    """Give this project the company-wide return rule when it lacks it (when minutes are reviewed). Never replaces its own matrix."""
    if case.synthetic or case.kind != 'project':
        return False
    if has_rule(_resolve(COMPONENT, case).configuration if _resolve(COMPONENT, case).status == 'ACTIVE' else None):
        return False
    rule_set = organisation_rules.current_set(case.tenant, False)
    if rule_set is None or case.pk == rule_set.home_id:
        return False
    try:
        with transaction.atomic():
            put_in_force(case.tenant)
            source = presale_rules.organisation_source(rule_set.home)
            if source is None or organisation_rules._drafted(case, COMPONENT):
                return False
            organisation_rules._apply(rule_set, case, [source], 'Company-wide return rule applied when minutes were reviewed')
            return True
    except (ValidationError, PermissionDenied):
        return False
