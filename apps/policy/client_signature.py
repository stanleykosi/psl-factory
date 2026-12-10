"""Who signs for the client and how: whoever the PM records, by email or signed PDF (design engineer decision, 9 Dec 2026).

Demo value: PSL to confirm. The company rule is the same on every project: the client signer is the person the project's PM
records on Costing's client response, and the signature arrives by email or as a signed PDF. The contract keeps one signer slot
(`SIGNER_REF`) that stands for that recorded person; the person's name stays on the client response. Nothing is hard-coded in the
checks: the project's `D11.client_signature_contract` is a normal policy version, put in force by the organisation's set-up
account, here or with `manage.py apply_client_signature_rules --tenant <key> --apply`. A contract a project already has is never
replaced.
"""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.core.models import Case
from apps.core.services import add_evidence, event

from . import organisation_rules

COMPONENT = 'D11.client_signature_contract'
SIGNER_REF = 'client-recorded-signer'
METHODS = ['email', 'signed_pdf']
LABEL = 'Demo value: PSL to confirm'


def value(identity_id):
    return {'parties': [{'party_ref': SIGNER_REF, 'display_name': 'The client signer recorded by the PM',
                         'identity_evidence_id': identity_id, 'documents': ['sow', 'prd']}],
            'methods': METHODS, 'assurance': 'human_verified_reference_only', 'unchanged_prd_signature_reuse': 'unconfigured',
            'applicability': 'client_project', 'signature_requirement': 'required', 'scope_evidence_id': None, 'allow_synthetic': False}


def available(case):
    """An operational project of an organisation whose set-up account can put the rule in force."""
    return (not case.synthetic and case.kind == 'project'
            and organisation_rules.current_set(case.tenant, False) is not None)


def in_force(case):
    from .services import resolve
    return resolve(COMPONENT, case).status == 'ACTIVE'


@transaction.atomic
def put_in_force(case):
    """The project's client signature rule, by the organisation's set-up account; True when it was set. Never replaces one."""
    from .change_drafts import draft_standard_policy
    from .services import transition
    if case.synthetic or case.kind != 'project':
        raise ValidationError('Client signature rules apply to operational projects only.')
    if in_force(case):
        return False
    rule_set = organisation_rules.current_set(case.tenant, False)
    if rule_set is None:
        raise ValidationError(f'"{case.tenant}" has no home workspace for organisation rules.')
    applier = rule_set.applier
    organisation_rules._grant(applier, case)
    case.refresh_from_db(fields=['revision'])
    decision = add_evidence(applier, case.pk, 'policy_decision',
                            'Who signs for the client and how it is recorded (design engineer decision, 9 Dec 2026): whoever the '
                            f'project manager records on the client response, by email or signed PDF. {LABEL}.',
                            f'client-signature-rules:{case.pk}')
    identity = add_evidence(applier, case.pk, 'client_identity',
                            f'The client signer is the person the project manager records on the client response. {LABEL}.',
                            f'client-signature-identity:{case.pk}')
    draft = draft_standard_policy(applier, case.pk, COMPONENT, value(identity.pk), decision.pk, timezone.now())
    transition(applier, draft.pk, 'validated')
    transition(applier, draft.pk, 'active')
    event(applier, case, 'policy.client_signature_rules_in_force', configuration=draft.pk, evidence=decision.pk)
    return True


def put_in_force_safely(case):
    """Put the company-wide client signature rule in force when a new operational project is created; never blocks creation."""
    if case.synthetic or case.kind != 'project':
        return False
    rule_set = organisation_rules.current_set(case.tenant, False)
    if rule_set is None or case.pk == rule_set.home_id:
        return False
    try:
        with transaction.atomic():
            return put_in_force(case)
    except (ValidationError, PermissionDenied):
        return False


def plan(tenant):
    """[(project, 'set' | 'kept')]"""
    projects = Case.objects.filter(tenant=tenant, synthetic=False, kind='project').order_by('created_at', 'pk')
    rule_set = organisation_rules.current_set(tenant, False)
    return [(case, 'kept' if in_force(case) else 'set') for case in projects if rule_set is None or case.pk != rule_set.home_id]


def apply_to_existing(tenant):
    results = []
    for case, state in plan(tenant):
        if state == 'kept':
            continue
        try:
            put_in_force(case)
            results.append((case, None))
        except (ValidationError, PermissionDenied) as exc:
            results.append((case, '; '.join(getattr(exc, 'messages', [str(exc)]))))
    return results
