"""The minutes template every project uses (9 Dec 2026).

Design engineer decision, PSL to confirm. PSL has not supplied its own minutes layout, so this is a plain template labelled
as a demo template. Like the SOW template it belongs to the organisation: the home workspace holds it once and each project
copies it (apps/policy/organisation_rules). The person starting minutes never picks it; the project's current one is used.
"""
from django.core.exceptions import ValidationError

from apps.core.services import add_evidence

NAME = 'Meeting minutes (Demo template — PSL to replace)'
SECTIONS = ['executive_summary', 'decisions', 'actions', 'owners', 'deadlines']
EXTRA = ['participants', 'scope', 'timeline', 'risks', 'dependencies', 'status']
DEFINITION = {'document_type': 'minutes', 'required_fields': SECTIONS,
              'audience_fields': {audience: [*SECTIONS, *EXTRA] for audience in ('client', 'internal')}}


def current(case):
    from apps.documents.models import Template
    return Template.objects.filter(case=case, definition__document_type='minutes').order_by('-version', '-pk').first()


def _load(applier, case):
    from apps.documents.controlled import register_template
    case.refresh_from_db(fields=['revision'])
    proof = add_evidence(applier, case.pk, 'policy_decision',
                         f'{NAME}. A plain layout used until PSL supplies its own minutes layout.', 'psl-minutes-template/v1')
    case.refresh_from_db(fields=['revision'])
    return register_template(applier, case.pk, NAME, DEFINITION, proof.pk, case.revision)


def ensure(case):
    """The project's minutes template: the one it has, else the organisation's (loaded on the home workspace if needed)."""
    from apps.documents.models import Template
    from apps.policy import organisation_rules

    found = current(case)
    if found is not None:
        return found
    rule_set = organisation_rules.current_set(case.tenant, case.synthetic)
    if rule_set is None:
        raise ValidationError('Minutes need a template and none is set up for this organisation yet. Ask the set-up account to load it.')
    if not Template.objects.filter(case_id=rule_set.home_id, definition__document_type='minutes').exists():
        _load(rule_set.applier, rule_set.home)
    if case.pk != rule_set.home_id:
        organisation_rules.copy_templates(case)
    found = current(case)
    if found is None:
        raise ValidationError('The minutes template could not be copied to this project. Ask the set-up account to apply the organisation templates.')
    return found


def next_reference(case):
    """MTG-001, MTG-002 ... the project's next meeting reference."""
    from apps.pmo.models import Meeting
    taken = set(Meeting.objects.filter(case=case, reference__startswith='MTG-').values_list('reference', flat=True))
    from apps.workflows.models import FactoryWork
    taken |= {w.request.get('reference') for w in FactoryWork.objects.filter(case=case, definition='pmo-minutes/v1')}
    number = len(taken) + 1
    while f'MTG-{number:03d}' in taken:
        number += 1
    return f'MTG-{number:03d}'
