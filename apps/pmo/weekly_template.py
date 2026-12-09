"""The weekly client report template every project uses (9 Dec 2026).

Design engineer decision, PSL to confirm. PSL has not supplied its own weekly report layout, so this is a plain template labelled
as a demo template. Like the SOW template it belongs to the organisation: the home workspace holds it once and each project
copies it (apps/policy/organisation_rules). The person starting a weekly report never picks it; the project's current one is used.
"""
from django.core.exceptions import ValidationError

from apps.core.services import add_evidence

NAME = 'Weekly client report (Demo template — PSL to replace)'
SECTIONS = ['executive_summary', 'scope', 'status', 'risks', 'timeline', 'dependencies', 'next_steps']
DEFINITION = {'document_type': 'status_report', 'required_fields': SECTIONS, 'audience_fields': {'client': SECTIONS}}


def current(case):
    """The project's latest weekly client report template (the one the weekly line accepts), or None."""
    from apps.documents.models import Template
    rows = Template.objects.filter(case=case, definition__document_type='status_report').order_by('-version', '-pk')
    return next((t for t in rows if set(t.definition.get('audience_fields', {}).get('client', [])) == set(SECTIONS)
                 and set(SECTIONS) <= set(t.definition.get('required_fields', []))), None)


def _load(applier, case):
    from apps.documents.controlled import register_template
    case.refresh_from_db(fields=['revision'])
    proof = add_evidence(applier, case.pk, 'policy_decision',
                         f'{NAME}. A plain layout used until PSL supplies its own weekly report layout.', 'psl-weekly-template/v1')
    case.refresh_from_db(fields=['revision'])
    return register_template(applier, case.pk, NAME, DEFINITION, proof.pk, case.revision)


def ensure(case):
    """The project's weekly report template: the one it has, else the organisation's (loaded on the home workspace if needed)."""
    from apps.policy import organisation_rules

    found = current(case)
    if found is not None:
        return found
    rule_set = organisation_rules.current_set(case.tenant, case.synthetic)
    if rule_set is None:
        raise ValidationError('The weekly report needs a template and none is set up for this organisation yet. Ask the set-up account to load it.')
    if current(rule_set.home) is None:
        _load(rule_set.applier, rule_set.home)
    if case.pk != rule_set.home_id:
        organisation_rules.copy_templates(case)
    found = current(case)
    if found is None:
        raise ValidationError('The weekly report template could not be copied to this project. Ask the set-up account to apply the organisation templates.')
    return found
