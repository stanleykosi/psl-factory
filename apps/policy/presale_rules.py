"""Pre-sale decisions (4 Dec 2026): who assigns a received bid to a project manager and who records a bid's outcome.

PSL's decisions (design engineer, 4 Dec 2026): the PMO Lead assigns a received bid to a PM; the PM and the PMO Lead record
the outcome. They live in the `rfp` section of the decision-action matrix (D05.decision_action_matrix). This module only
drafts a new matrix version on the organisation's home workspace from the chosen roles, carrying every other section of
the version in force unchanged; the version still goes through Mark reviewed and Put in force (the generic policy review);
putting it in force on the home also runs `share` (6 Dec 2026), which registers the version in force as the organisation's rule through the existing scoped-source lifecycle so
each new project starts with it. Nothing here appoints a person: roles still name people through Who does what.
"""
import uuid
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.core.evidence_access import public_evidence
from apps.core.services import event, lock_case
from apps.identity.services import require

from . import organisation_rules, scopes
from .document_validators import ROLES
from .models import RegisteredReference
from .registry import components
from .services import register_reference, reference_values, resolve, save_draft, transition

COMPONENT = 'D05.decision_action_matrix'
# PSL's decisions, offered as the starting choice on the screen; a person still picks and saves them with a signed proof.
SUGGESTED = {'assignment_roles': ['PMO Lead'], 'outcome_roles': ['PM', 'PMO Lead']}
FIELDS = tuple(SUGGESTED)
# The matrix schemas in order; the `rfp` section exists from v2. A new version keeps the schema of the version it extends.
SCHEMAS = [f'schema:psl/decision-actions/v{n}' for n in range(1, 9)]
MINIMUM = SCHEMAS[1]


def home_of(case):
    rule_set = organisation_rules.current_set(case.tenant, case.synthetic)
    return rule_set, rule_set is not None and rule_set.home_id == case.pk


def _record(config):
    value = config.envelope['value']
    if isinstance(value, dict):
        return RegisteredReference.objects.get(case_id=config.case_id, ref=value['artifact_ref'],
                                               version=value['artifact_version'])
    ref = value if isinstance(value, str) else value[0]
    return RegisteredReference.objects.get(case_id=config.case_id, ref=ref, version=1)


def in_force(case):
    """The matrix version in force on this workspace, or None."""
    result = resolve(COMPONENT, case)
    return result.configuration if result.status == 'ACTIVE' else None


def roles_of(config):
    if config is None:
        return None
    section = reference_values(config)[0].get('rfp', {})
    return {field: list(section.get(field, [])) for field in FIELDS}


def chosen(values, label):
    if (not isinstance(values, list) or not 1 <= len(values) <= len(ROLES) or len(set(values)) != len(values)
            or any(value not in ROLES for value in values)):
        raise ValidationError(f'Choose at least one role for “{label}”.')
    return [role for role in ROLES if role in values]


@transaction.atomic
def draft(actor, case_id, assignment_roles, outcome_roles, evidence_id, expected):
    """A draft matrix version on the home workspace: the version in force with only its `rfp` section replaced."""
    case = lock_case(actor, case_id, 'policy.configure', expected)
    require(actor, case, 'policy.read')
    _, is_home = home_of(case)
    if not is_home:
        raise ValidationError('Pre-sale decisions are set on the organisation’s home workspace.')
    section = {'assignment_roles': chosen(assignment_roles, 'Who assigns a received bid to a project manager'),
               'outcome_roles': chosen(outcome_roles, 'Who records a bid outcome')}
    if not public_evidence(case.evidence.filter(pk=evidence_id, kind='policy_decision')).exists():
        raise ValidationError('Choose a recorded signed decision in this workspace.')
    current = in_force(case)
    content, schema = {}, MINIMUM
    if current is not None:
        record = _record(current)
        content, schema = dict(record.content), record.schema_ref
        if SCHEMAS.index(schema) < SCHEMAS.index(MINIMUM):
            schema = MINIMUM
    content['rfp'] = section
    reference = register_reference(actor, case.pk, f'presale:{uuid.uuid4()}', schema, content, evidence_id)
    config = save_draft(actor, case.pk, {
        'slot_id': 'D05', 'component_id': COMPONENT, 'component_schema_ref': components()[COMPONENT]['schema_ref'],
        'schema_version': '1', 'policy_revision': 1, 'lifecycle': 'draft',
        'subject_scope': {'kind': 'project', 'ref': str(case.pk)},
        'effective_from': (timezone.now() - timedelta(seconds=1)).isoformat(), 'effective_until': None,
        'evidence_refs': [f'evidence:{evidence_id}'], 'human_decision_ref': f'evidence:{evidence_id}',
        'implementation_id': 'psl.reference-validation', 'implementation_version': '1',
        'reviewed_implementation_ref': 'code:apps/policy/services.py#reference-validation-v1',
        'fixture_scope': 'synthetic_test' if case.synthetic else 'operational',
        'value': {'artifact_ref': reference.ref, 'artifact_version': reference.version, 'sha256': reference.sha256,
                  'schema_ref': reference.schema_ref}})
    event(actor, case, 'policy.presale_decisions_drafted', configuration=config.pk, based_on=current.pk if current else None)
    return config


def organisation_source(case):
    """The organisation's active matrix rule shared from this home, or None."""
    for source in organisation_rules.active_sources(case.tenant, case.synthetic, components=[COMPONENT]):
        if source.configuration.component == COMPONENT and source.configuration.case_id == case.pk:
            return source
    return None


def publication(case, current=None):
    """not_used, current (the organisation uses the version in force here) or older (an earlier version)."""
    source = organisation_source(case)
    if source is None:
        return 'not_used', None
    current = current if current is not None else in_force(case)
    if current is not None and source.configuration.envelope['value'] == current.envelope['value']:
        return 'current', source
    return 'older', source


@transaction.atomic
def share(actor, case_id, configuration_id, expected):
    """Register the version in force on the home as the organisation's rule (new projects start with it).

    The source is a separate, identical configuration of the reviewed version in force, because a configuration that
    becomes an organisation source is frozen at Reviewed and the home keeps using its own version in force.
    """
    case = lock_case(actor, case_id, 'policy.activate', expected)
    for action in ('policy.read', 'policy.configure'):
        require(actor, case, action)
    _, is_home = home_of(case)
    if not is_home:
        raise ValidationError('Pre-sale decisions are set on the organisation’s home workspace.')
    current = in_force(case)
    if current is None or current.pk != configuration_id:
        raise ValidationError('Put the latest version in force before using it for every project.')
    if publication(case, current)[0] == 'current':
        raise ValidationError('Every new project already starts with this version.')
    if roles_of(current) is None or not all(roles_of(current)[field] for field in FIELDS):
        raise ValidationError('The version in force does not say who assigns bids and who records outcomes.')
    twin = save_draft(actor, case.pk, {key: value for key, value in current.envelope.items()
                                       if key not in ('policy_revision', 'lifecycle')})
    transition(actor, twin.pk, 'validated')
    source = scopes.create(actor, twin.pk, 'organization', case.tenant, [])
    scopes.transition(actor, source.pk, 'validated')
    scopes.transition(actor, source.pk, 'active')
    event(actor, case, 'policy.presale_decisions_shared', configuration=current.pk, source=source.pk)
    return source
