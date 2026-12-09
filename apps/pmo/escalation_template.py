"""The escalation communication template every project uses (9 Dec 2026).

Design engineer decision, PSL to confirm. PSL has not supplied its own escalation layout, so this is a plain template labelled as
a demo template. Like the SOW, minutes and weekly templates it belongs to the organisation: the home workspace holds it once and each
project copies it (apps/policy/organisation_rules). The person raising an escalation never picks it; the project's current one is used.
A note that stays inside PSL needs no review (`internal_review_required` is false); a note to the client is always reviewed.
"""
from django.core.exceptions import ValidationError

from apps.core.services import add_evidence

NAME = 'Escalation communication (Demo template — PSL to replace)'
REQUIRED = ['executive_summary']
SECTIONS = ['executive_summary', 'scope', 'timeline', 'risks', 'dependencies', 'status',
            'issue_status', 'issue_impact', 'issue_resolution', 'next_steps', 'actions']
DEFINITION = {'document_type': 'status_report', 'required_fields': REQUIRED, 'internal_review_required': False,
              'audience_fields': {'client': SECTIONS, 'internal': SECTIONS}}


def current(case):
    """The project's latest escalation template, or None."""
    from apps.documents.models import Template
    rows = Template.objects.filter(case=case, name=NAME).order_by('-version', '-pk')
    return rows.first()


def _load(applier, case):
    from apps.documents.controlled import register_template
    case.refresh_from_db(fields=['revision'])
    proof = add_evidence(applier, case.pk, 'policy_decision',
                         f'{NAME}. A plain layout used until PSL supplies its own escalation layout.', 'psl-escalation-template/v1')
    case.refresh_from_db(fields=['revision'])
    return register_template(applier, case.pk, NAME, DEFINITION, proof.pk, case.revision)


def ensure(case):
    """The project's escalation template: the one it has, else the organisation's (loaded on the home workspace if needed)."""
    from apps.policy import organisation_rules

    found = current(case)
    if found is not None:
        return found
    rule_set = organisation_rules.current_set(case.tenant, case.synthetic)
    if rule_set is None:
        raise ValidationError('The escalation note needs a template and none is set up for this organisation yet. Ask the set-up account to load it.')
    if current(rule_set.home) is None:
        _load(rule_set.applier, rule_set.home)
    if case.pk != rule_set.home_id:
        organisation_rules.copy_templates(case)
    found = current(case)
    if found is None:
        raise ValidationError('The escalation template could not be copied to this project. Ask the set-up account to apply the organisation templates.')
    return found
