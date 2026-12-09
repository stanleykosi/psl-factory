"""The change notice's layout and delivery for every project, without per-project set-up (9 Dec 2026).

Design engineer decision, PSL to confirm. PSL has not supplied a change notice layout or the client recipients, so a plain
template is held once by the organisation and copied to each project (as the SOW and minutes templates are), and the project
manager who starts the change receives the notice and the go-live note in the project's own internal inbox until PSL names the
client recipients. Storage is the same internal, versioned, 30-day default the demo projects use. Nothing here replaces a
template, recipient rule or storage rule a project already has.
"""
from datetime import timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone

from apps.core.services import add_evidence

NAME = 'Change notice (Demo template — PSL to replace)'
FIELDS = ['executive_summary', 'scope', 'timeline', 'risks', 'dependencies', 'status', 'next_steps']
DEFINITION = {'document_type': 'project_artifact', 'required_fields': ['executive_summary', 'status'], 'internal_review_required': False,
              'audience_fields': {audience: FIELDS for audience in ('client', 'internal')}}
RECIPIENTS = 'D11.recipient_grant_refs'
STORAGE = 'D11.template_storage_retention_rules'
REPOSITORY = {'repository': 'internal-versioned', 'retention_days': 30}


def current(case):
    from apps.documents.models import Template
    return Template.objects.filter(case=case, name=NAME).order_by('-version', '-pk').first()


def _rule_set(case):
    from apps.policy import organisation_rules
    return organisation_rules, organisation_rules.current_set(case.tenant, case.synthetic)


def ensure_template(case):
    """The project's notice template: its own, else the organisation's (loaded on the home workspace once). None without rules."""
    from apps.documents.controlled import register_template
    from apps.documents.models import Template

    found = current(case)
    if found is not None:
        return found
    rules, rule_set = _rule_set(case)
    if rule_set is None or case.kind != 'project':
        return None
    if not Template.objects.filter(case_id=rule_set.home_id, name=NAME).exists():
        home = rule_set.home
        rules._grant(rule_set.applier, home)
        home.refresh_from_db(fields=['revision'])
        proof = add_evidence(rule_set.applier, home.pk, 'policy_decision',
                             f'{NAME}. A plain layout used until PSL supplies its own change notice layout.', 'psl-change-notice-template/v1')
        home.refresh_from_db(fields=['revision'])
        register_template(rule_set.applier, home.pk, NAME, DEFINITION, proof.pk, home.revision)
    if case.pk != rule_set.home_id:
        rules.copy_templates(case)
    return current(case)


def _activate(applier, case, component, value, evidence):
    from apps.policy.registry import components
    from apps.policy.services import save_draft, transition
    config = save_draft(applier, case.pk, {
        'slot_id': components()[component]['parent_decision_id'], 'component_id': component,
        'component_schema_ref': components()[component]['schema_ref'], 'schema_version': '1',
        'subject_scope': {'kind': 'project', 'ref': str(case.pk)}, 'policy_revision': 1, 'lifecycle': 'draft',
        'effective_from': (timezone.now() - timedelta(minutes=1)).isoformat(), 'effective_until': None,
        'evidence_refs': [f'evidence:{evidence.pk}'], 'human_decision_ref': f'evidence:{evidence.pk}',
        'implementation_id': 'psl.reference-validation', 'implementation_version': '1',
        'reviewed_implementation_ref': 'code:apps/policy/services.py#reference-validation-v1',
        'fixture_scope': 'synthetic_test' if case.synthetic else 'operational', 'value': value})
    transition(applier, config.pk, 'validated')
    transition(applier, config.pk, 'active')
    return config


def ensure_delivery(case, recipient, template):
    """Recipients and storage where the project has none, and storage that covers the notice template."""
    from apps.policy.services import reference_values, register_reference, resolve

    rules, rule_set = _rule_set(case)
    if rule_set is None:
        return False
    applier = rule_set.applier
    recipients, storage = resolve(RECIPIENTS, case), resolve(STORAGE, case)
    stored = []
    if storage.status == 'ACTIVE':
        try:
            stored = list(reference_values(storage.configuration)[0].get('template_ids', []))
        except (ValidationError, PermissionDenied, AttributeError, IndexError):
            stored = []
    if recipients.status == 'ACTIVE' and storage.status == 'ACTIVE' and template.pk in stored:
        return False
    rules._grant(applier, case)
    case.refresh_from_db(fields=['revision'])
    proof = add_evidence(applier, case.pk, 'policy_decision',
                         'Delivery of change notices, go-live notes, weekly reports and minutes (design engineer decision, 9 Dec 2026; '
                         'PSL to replace): the project manager receives them in the internal inbox, stored internally for 30 days, '
                         'until PSL names the client recipients.', f'psl-change-delivery/v1:{case.pk}')
    if recipients.status != 'ACTIVE':
        refs = [register_reference(applier, case.pk, f'change-delivery:{audience}:{proof.pk}', 'schema:psl/document-recipient/v1',
                                   {'audience': audience, 'user_id': recipient.pk}, proof.pk).ref for audience in ('client', 'internal')]
        _activate(applier, case, RECIPIENTS, refs, proof)
    if storage.status != 'ACTIVE' or template.pk not in stored:
        ref = register_reference(applier, case.pk, f'change-storage:{proof.pk}', 'schema:psl/document-storage/v1',
                                 {'template_ids': sorted({*stored, template.pk}), **REPOSITORY}, proof.pk)
        _activate(applier, case, STORAGE, {'artifact_ref': ref.ref, 'artifact_version': ref.version, 'sha256': ref.sha256,
                                           'schema_ref': ref.schema_ref}, proof)
    return True


def prepare(case, actor):
    """Everything a change notice needs on the project; returns the notice template (None when the organisation has none)."""
    template = ensure_template(case)
    if template is not None:
        ensure_delivery(case, actor, template)
        case.refresh_from_db()
    return template


def ensure_report_delivery(case, recipient, template_id):
    """The same stand-in delivery for a weekly report or minutes template, so their publication is not refused (9 Dec 2026).

    Called before the work starts, outside the project's locked step. A refusal here changes nothing: publication then
    reports the missing policy as before.
    """
    from apps.documents.models import Template
    template = Template.objects.filter(case=case, pk=template_id).first() if template_id else None
    if template is None:
        return False
    try:
        changed = ensure_delivery(case, recipient, template)
    except (ValidationError, PermissionDenied):
        return False
    case.refresh_from_db()
    return changed
