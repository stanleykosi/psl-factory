"""Setup: pre-sale decisions (4 Dec 2026), who assigns a received bid to a project manager and who records a bid outcome.

The roles are PSL's decisions, entered by a person with a signed decision as proof (apps/policy/presale_rules.py). The
draft is reviewed and put in force through the generic policy lifecycle (Mark reviewed, Put in force: `services.transition`),
offered here with the shared permission check so an administrator whose access comes through a staff role sees the
buttons (the generic version list reads stored grants only). Putting a version in force on the home workspace also makes
it the organisation's rule (6 Dec 2026): copied into each new project, and given to existing projects that never had one
of their own. "Use for every project" stays only as a catch-up for a version put in force before that or by someone who
could not share it. Every permission is the server's; `can` only says which buttons may be shown.
"""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import Http404

from apps.core.evidence_access import public_evidence
from apps.core.read_observation import read_observation
from apps.identity.factory_access import readable_cases
from apps.identity.services import require
from apps.policy import organisation_rules, presale_rules
from apps.core.services import lock_case
from apps.policy import impact
from apps.policy.document_validators import ROLES
from apps.policy.models import Configuration, ScopeVersion
from apps.policy.services import transition

from .http import BOOLEAN, ID, REVISION, TEXT, Problem, array, choice, endpoint, nullable, obj
from .policy_reviews import CONFIG, FROM_STATE, TRANSITIONS, config_payload, states

ROLE = choice(*ROLES)
ROLE_LIST = {**array(ROLE, limit=len(ROLES)), 'minItems': 1, 'uniqueItems': True}
SECTION = obj({'assignment_roles': array(ROLE, limit=len(ROLES)), 'outcome_roles': array(ROLE, limit=len(ROLES))})
VERSION = {'type': 'integer', 'minimum': 1}


def workspace(actor, case_id):
    case = readable_cases(actor).filter(pk=case_id, kind='project').first()
    if case is None:
        raise Http404
    try:
        require(actor, case, 'policy.read')
    except PermissionDenied:
        raise Http404 from None
    return case


def allowed(actor, case, *actions):
    try:
        for action in actions:
            require(actor, case, action)
    except PermissionDenied:
        return False
    return True


VERSIONS = 10


def versions(actor, case):
    """The newest matrix versions on this workspace and the one next lifecycle step each, as the version list shows
    them; the organisation's frozen copies are left out (they are never reviewed here)."""
    frozen = ScopeVersion.objects.filter(configuration__case=case, configuration__component=presale_rules.COMPONENT)
    rows = states(Configuration.objects.filter(case=case, component=presale_rules.COMPONENT).exclude(
        pk__in=frozen.values('configuration_id')).only('pk', 'component', 'revision')).order_by('-pk')[:VERSIONS]
    items = []
    for row in rows:
        action = FROM_STATE.get(row.current_state)
        items.append(config_payload(row, [action] if action and allowed(actor, case, TRANSITIONS[action]) else []))
    return items


READ = obj({
    'revision': REVISION, 'organisation': TEXT, 'is_home': BOOLEAN,
    'roles': array(TEXT, limit=len(ROLES)), 'suggested': SECTION,
    'in_force': nullable(obj({'id': ID, 'version': VERSION, 'assignment_roles': array(TEXT, limit=len(ROLES)),
                              'outcome_roles': array(TEXT, limit=len(ROLES))})),
    'publication': choice('not_used', 'current', 'older'),
    'can': obj({'draft': BOOLEAN, 'share': BOOLEAN}),
    'proofs': array(obj({'id': ID, 'version': ID}), limit=25),
    'versions': array(CONFIG, limit=VERSIONS),
})


@endpoint(response=READ, summary='Read who assigns received bids and who records bid outcomes, and their use for the organisation')
@read_observation
def presale_decisions(request, case_id):
    actor = request.user
    case = workspace(actor, case_id)
    _, is_home = presale_rules.home_of(case)
    current = presale_rules.in_force(case)
    roles = presale_rules.roles_of(current)
    state = presale_rules.publication(case, current)[0] if is_home else 'not_used'
    can_draft = is_home and allowed(actor, case, 'policy.configure', 'evidence.add')
    proofs = public_evidence(case.evidence.filter(kind='policy_decision')).order_by('-pk').only('id', 'version')[:25]
    return {
        'revision': case.revision, 'organisation': case.tenant, 'is_home': is_home, 'roles': list(ROLES),
        'suggested': presale_rules.SUGGESTED,
        'in_force': dict(roles, id=current.pk, version=current.revision) if current is not None else None,
        'publication': state,
        'can': {'draft': can_draft,
                'share': is_home and current is not None and state != 'current' and all(roles.values())
                         and allowed(actor, case, 'policy.configure', 'policy.activate')},
        'proofs': [{'id': row.pk, 'version': row.version} for row in proofs] if can_draft else [],
        'versions': versions(actor, case),
    }


DRAFT = obj({'action': {'const': 'draft'}, 'revision': REVISION, 'assignment_roles': ROLE_LIST,
             'outcome_roles': ROLE_LIST, 'evidence_id': ID})
SHARE = obj({'action': {'const': 'share'}, 'revision': REVISION, 'configuration_id': ID})
REVIEW = obj({'action': {'const': 'review'}, 'revision': REVISION, 'configuration_id': ID, 'state_id': ID,
              'transition': choice(*TRANSITIONS)})


@transaction.atomic
def review(actor, case, body):
    """Mark reviewed, put in force or withdraw the exact matrix version, as the generic policy review does."""
    action = body['transition']
    case = lock_case(actor, case.pk, TRANSITIONS[action], body['revision'])
    found = Configuration.objects.filter(case=case, pk=body['configuration_id'], component=presale_rules.COMPONENT)
    if not found.exists() or ScopeVersion.objects.filter(configuration_id=body['configuration_id']).exists():
        raise Problem(404, 'not_found', 'Choose a version of the pre-sale decisions on this workspace.')
    config = impact.configuration(actor, case.pk, body['configuration_id'])
    if config.states.order_by('-pk').values_list('pk', flat=True).first() != body['state_id']:
        raise Problem(409, 'stale_version', 'Reload the current version before recording the decision.')
    return transition(actor, config.pk, action)


def put_in_force_for_everyone(actor, case, config_id):
    """6 Dec 2026: a version put in force on the home is the organisation's: new projects start with it and existing
    projects get it now. Done only for a person who may also prepare the organisation's rule; otherwise the version stays
    in force on the home and the catch-up step stays available. Returns (projects given, projects refused)."""
    case.refresh_from_db(fields=['revision'])
    if not presale_rules.home_of(case)[1] or not allowed(actor, case, 'policy.configure', 'policy.activate'):
        return 0, 0
    current = presale_rules.in_force(case)
    if current is None or current.pk != config_id or presale_rules.publication(case, current)[0] == 'current':
        return 0, 0
    if not all(presale_rules.roles_of(current).values()):
        return 0, 0
    return share(actor, case, config_id)


def share(actor, case, config_id):
    source = presale_rules.share(actor, case.pk, config_id, case.revision)
    return apply_existing(actor, case, source.pk)


def apply_existing(actor, case, source_id):
    results = organisation_rules.apply_to_existing_projects(
        case.tenant, case.synthetic, [presale_rules.COMPONENT], requested_by=actor,
        refresh=[presale_rules.COMPONENT], expected_source=source_id)
    given = sum(1 for *_, problem in results if problem is None)
    return given, len(results) - given


@endpoint(method='POST', request={'oneOf': [DRAFT, SHARE, REVIEW]},
          response=obj({'id': ID, 'revision': REVISION, 'projects_given': {'type': 'integer', 'minimum': 0},
                        'projects_refused': {'type': 'integer', 'minimum': 0}, 'rollout_error': nullable(TEXT)}),
          status=201, summary='Draft, review or put in force the pre-sale decisions, or use the version in force for every project')
def presale_command(request, case_id, *, body):
    actor = request.user
    case = workspace(actor, case_id)
    given = refused = 0
    rollout_error = None
    if body['action'] == 'draft':
        row = presale_rules.draft(actor, case.pk, body['assignment_roles'], body['outcome_roles'], body['evidence_id'],
                                  body['revision'])
    elif body['action'] == 'review':
        row = review(actor, case, body)
    else:
        row = presale_rules.share(actor, case.pk, body['configuration_id'], body['revision'])
    # The local decision has committed. Keep its receipt even when distribution fails.
    try:
        if body['action'] == 'review' and body['transition'] == 'active':
            given, refused = put_in_force_for_everyone(actor, case, body['configuration_id'])
        elif body['action'] == 'share':
            given, refused = apply_existing(actor, case, row.pk)
    except (ValidationError, PermissionDenied) as exc:
        rollout_error = '; '.join(getattr(exc, 'messages', [str(exc)])) or 'Rollout refused.'
    case.refresh_from_db(fields=['revision'])
    return {'id': row.pk, 'revision': case.revision, 'projects_given': given, 'projects_refused': refused,
            'rollout_error': rollout_error}
