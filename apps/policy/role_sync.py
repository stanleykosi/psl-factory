"""Who does what follows staff roles (4 Dec 2026): D05 role assignments are kept filled in from staff memberships.

A person's staff role decides what they approve. Rather than teach every Python and SQL check about staff roles, the
platform keeps each project's "Who does what" (`D05.role_principal_assignments`) filled in from the organisation's
active staff memberships, so every existing check keeps reading D05 unchanged:

    pmo-lead (lead)        -> PMO Lead and Head of PMO (PSL treats them as one role)
    finance-lead (lead)    -> Finance
    hr (lead)              -> HR
    ceo (standalone)       -> CEO
    cto (standalone)       -> CTO

Everything else in D05 is kept as it is: a project's PM rows and manual exceptions (a stand-in Head of PMO, say).
A new version is drafted, validated and put in force through the ordinary policy services, by the organisation's
technical set-up account (`OrganisationRuleSet.applier`), on a recorded `policy_decision` evidence that names the staff
memberships the rows come from. The invitation that admitted each person is the human decision.

The D05 reference schema is closed, so automatic rows carry no marker. Which rows are automatic is the union of the
rows current staff memberships give and the rows the last sync recorded as automatic (audit
`policy.staff_roles_synced`), so a lead who leaves loses their rows while manual exceptions stay.

A person holding two or more roles needs an explicit eligibility window on every row (synthetic cases are exempt, but
get one too). For anyone with an automatic row the window runs from now for 365 days; an existing window is kept while
it is current and has 30 days or more to run, so a sync with nothing else to change writes nothing.

A project's PM row is added when the PMO Lead assigns a received bid to a PMO staff member (`name_pm`, 5 Dec 2026): a
manual row, so later syncs keep it, with the assignment as the recorded human decision.

Independence controls are untouched: D05 never grants an action, and a person in two steps of one approval chain is
still refused by the checks that already refuse it.
"""
import json
import logging
from datetime import timedelta

from django.core.exceptions import ObjectDoesNotExist, PermissionDenied, ValidationError
from django.db import OperationalError, transaction
from django.db.models import Q
from django.utils import timezone

from apps.core.models import Audit, Case
from apps.core.services import add_evidence, event

from .role_assignments import COMPONENT, instant

log = logging.getLogger(__name__)

# (staff role, mode) -> the D05 roles it gives.
STAFF_ROLES = {
    ('pmo-lead', 'lead'): ('PMO Lead', 'Head of PMO'),
    ('finance-lead', 'lead'): ('Finance',),
    ('hr', 'lead'): ('HR',),
    ('ceo', 'standalone'): ('CEO',),
    ('cto', 'standalone'): ('CTO',),
}
STAFF_ROLE_NAMES = {'pmo-lead': 'PMO Lead', 'finance-lead': 'Finance Lead', 'hr': 'HR Lead', 'ceo': 'CEO', 'cto': 'CTO'}
SYNCED = 'policy.staff_roles_synced'
FAILED = 'policy.staff_roles_sync_failed'
PM_NAMED = 'policy.pm_named_by_assignment'
PM = 'PM'
WINDOW = timedelta(days=365)
RENEW_BEFORE = timedelta(days=30)
SOURCE = 'staff-roles:{tenant}'


def memberships(tenant, synthetic):
    """The organisation's active staff memberships that give a D05 role (active accounts only)."""
    from apps.identity.team_models import StaffMembership

    qualifying = Q()
    for role, mode in STAFF_ROLES:
        qualifying |= Q(role=role, mode=mode)
    return (StaffMembership.objects.filter(qualifying, active=True, user__is_active=True, case__tenant=tenant,
                                           case__synthetic=synthetic)
            .select_related('user', 'invitation', 'scope_move').order_by('pk'))


def automatic(case):
    """{(D05 role, user id): membership} that the current staff memberships give this case."""
    rows = {}
    for member in memberships(case.tenant, case.synthetic):
        for role in STAFF_ROLES[(member.role, member.mode)]:
            rows.setdefault((role, member.user_id), member)
    return rows


def recorded(case):
    """The rows the last sync of this case recorded as automatic."""
    last = Audit.objects.filter(case=case, action=SYNCED).order_by('-pk').values_list('data', flat=True).first()
    return {(role, user_id) for role, user_id in (last or {}).get('automatic', [])}


def _key(row):
    return (row['role'], row['user_id'])


def _canonical(values):
    return sorted(json.dumps(v, sort_keys=True) for v in values)


def _kept_window(previous, user_id, roles, now):
    """The person's stored window when it covers the same roles, is current and has 30 days or more to run."""
    group = [v for v in previous if v['user_id'] == user_id]
    if not group or not all('eligibility' in v for v in group):
        return None
    window = group[0]['eligibility']
    if sorted(window['roles']) != roles or any(v['eligibility'] != window for v in group):
        return None
    try:
        start, end = instant(window['valid_from']), instant(window['valid_until'])
    except ValidationError:
        return None
    if start <= now and end - now >= RENEW_BEFORE:
        return {'roles': roles, 'valid_from': window['valid_from'], 'valid_until': window['valid_until']}
    return None


def compose(manual, automatic_keys, previous, now=None, windowed=()):
    """Manual rows (kept as given) plus the automatic rows, with one window for anyone with an automatic row and 2+ roles.

    `previous` is the list in force, used only to keep a still-good window instead of writing a new one. `windowed`
    names other people whose rows get a window the same way (a PM just named by a bid assignment).
    """
    now = now or timezone.now()
    rows, seen = [], set()
    for row in manual:
        if _key(row) not in automatic_keys and _key(row) not in seen:
            seen.add(_key(row))
            rows.append(dict(row))
    for role, user_id in sorted(automatic_keys, key=lambda k: (k[1], k[0])):
        rows.append({'role': role, 'user_id': user_id})
    users = {user_id for _, user_id in automatic_keys} | set(windowed)
    out = []
    for row in rows:
        roles = sorted({r['role'] for r in rows if r['user_id'] == row['user_id']})
        bare = {'role': row['role'], 'user_id': row['user_id']}
        if row['user_id'] not in users:
            # Manual-only: kept as given, unless an automatic role it shared a window with has just gone.
            window = row.get('eligibility')
            if window is None or sorted(window['roles']) == roles:
                out.append(row)
            else:
                out.append(dict(bare, eligibility=dict(window, roles=roles)) if len(roles) > 1 else bare)
            continue
        if len(roles) < 2:
            out.append(bare)
            continue
        window = _kept_window(previous, row['user_id'], roles, now) or {
            'roles': roles, 'valid_from': now.replace(microsecond=0).isoformat(),
            'valid_until': (now + WINDOW).replace(microsecond=0).isoformat()}
        out.append(dict(bare, eligibility=window))
    return out


def _current(case):
    """(configuration in force or None, its values) or None when D05 is in a state a sync must not overwrite."""
    from .services import _resolution_candidate, reference_values, resolve

    result = resolve(COMPONENT, case, at=timezone.now())
    if result.status == 'ACTIVE':
        return result.configuration, reference_values(result.configuration)
    if result.status in ('REVOKED', 'EXPIRED') or (result.status == 'MISSING' and
                                                   _resolution_candidate(COMPONENT, case) is None):
        return None, []
    return None


def _membership_record(member):
    source = member.invitation or member.scope_move
    by = getattr(source, 'actor', None)
    return {'membership_id': member.pk, 'user_id': member.user_id,
            'person': member.user.get_full_name() or member.user.username,
            'staff_role': STAFF_ROLE_NAMES.get(member.role, member.role), 'mode': member.mode,
            'admitted_by': 'invitation' if member.invitation_id else 'scope move',
            'invitation_id': member.invitation_id, 'scope_move_id': member.scope_move_id,
            'decided_by': by.pk if by else None,
            'decided_at': source.created_at.isoformat() if source else None,
            'joined_at': member.created_at.isoformat()}


def explain(case, auto, kept, removed, dropped):
    """The policy decision text: which staff memberships the automatic rows come from."""
    used = {}
    for key, member in sorted(auto.items(), key=lambda item: (item[1].pk, item[0][0])):
        used.setdefault(member.pk, dict(_membership_record(member), roles=[]))['roles'].append(key[0])
    lines = ['Who does what follows staff roles. The automatic rows below come from these staff memberships; '
             'each person was admitted by the invitation (or recorded workspace move) named, which is the human decision.']
    for row in used.values():
        lines.append(f"- {row['person']} ({row['staff_role']}, membership {row['membership_id']}): "
                     f"{' and '.join(row['roles'])}; {row['admitted_by']} by account {row['decided_by']} on "
                     f"{row['decided_at']}.")
    if kept:
        lines.append(f'Kept unchanged (project PM and exception rows): {len(kept)}.')
    if removed:
        lines.append('No longer given by a staff role, removed: '
                     + ', '.join(f'{role} (account {user_id})' for role, user_id in sorted(removed)) + '.')
    if dropped:
        lines.append('Rows naming a deactivated account, removed: '
                     + ', '.join(f'{role} (account {user_id})' for role, user_id in sorted(dropped)) + '.')
    detail = {'memberships': list(used.values()), 'automatic': sorted([list(k) for k in auto]),
              'kept': sorted([list(_key(v)) for v in kept]), 'removed': sorted([list(k) for k in removed]),
              'dropped_inactive': sorted([list(k) for k in dropped])}
    return '\n'.join(lines) + '\n\n' + json.dumps(detail, sort_keys=True)


def _rows(case, values, added=None):
    """(automatic rows, kept manual rows, inactive rows dropped, automatic rows removed, the list to put in force).

    `added` is one manual row to add (a PM named by a bid assignment); its person gets a window when they hold 2+ roles.
    """
    from django.contrib.auth import get_user_model

    auto = automatic(case)
    known = recorded(case) | set(auto)
    manual = [v for v in values if _key(v) not in known]
    active = set(get_user_model().objects.filter(pk__in={v['user_id'] for v in manual}, is_active=True)
                 .values_list('pk', flat=True))
    dropped = {_key(v) for v in manual if v['user_id'] not in active}
    manual = [v for v in manual if v['user_id'] in active]
    if added is not None:
        manual.append(added)
    desired = compose(manual, set(auto), values, windowed=() if added is None else (added['user_id'],))
    removed = {_key(v) for v in values if _key(v) in known and _key(v) not in auto}
    return auto, manual, dropped, removed, desired


@transaction.atomic
def sync(case, *, failures=None):
    """Bring this project's D05 in line with the organisation's staff roles. Returns the new configuration or None."""
    from .organisation_rules import _grant, current_set
    from .role_assignments import draft
    from .services import transition

    rule_set = current_set(case.tenant, case.synthetic)
    if rule_set is None or case.kind != 'project' or not rule_set.applier.is_active:
        if failures is not None:
            failures.add(case.pk)
        return None
    case = Case.objects.select_for_update().get(pk=case.pk)
    state = _current(case)
    if state is None:
        if failures is not None:
            failures.add(case.pk)
        event(rule_set.applier, case, FAILED, reason='Who does what is in a state a sync does not overwrite.')
        return None
    config, values = state
    auto, manual, dropped, removed, desired = _rows(case, values)
    automatic_list = sorted([list(k) for k in auto])
    if _canonical(desired) == _canonical(values):
        if recorded(case) != set(auto):
            event(rule_set.applier, case, SYNCED, configuration=config.pk if config else None, automatic=automatic_list,
                  memberships=sorted({m.pk for m in auto.values()}), changed=False)
        return None
    applier = rule_set.applier
    _grant(applier, case)
    if not desired:
        transition(applier, config.pk, 'revoked')
        event(applier, case, SYNCED, configuration=config.pk, automatic=[], memberships=[], changed=True,
              revoked=True)
        return None
    evidence = add_evidence(applier, case.pk, 'policy_decision', explain(case, auto, manual, removed, dropped),
                            SOURCE.format(tenant=case.tenant))
    new = draft(applier, case.pk, desired, evidence.pk, timezone.now())
    transition(applier, new.pk, 'validated')
    transition(applier, new.pk, 'active')
    event(applier, case, SYNCED, configuration=new.pk, automatic=automatic_list, evidence=evidence.pk,
          memberships=sorted({m.pk for m in auto.values()}), changed=True)
    return new


def name_pm(actor, case, person, decision):
    """Name `person` PM in this project's D05 because the PMO Lead `actor` assigned them a received bid (5 Dec 2026).

    Part of the assignment's own transaction. The automatic and manual rows stay as they are; the new PM row is a manual
    row, so later syncs keep it. Drafted and put in force by the set-up account, as a sync is, on a recorded decision
    that names the assignment as the human decision. Returns the new configuration, or None when D05 already names them.
    """
    from .organisation_rules import _grant, current_set
    from .role_assignments import draft
    from .services import transition

    rule_set = current_set(case.tenant, case.synthetic)
    if rule_set is None or case.kind != 'project' or not rule_set.applier.is_active:
        raise ValidationError('Who does what cannot be updated here: the organisation set-up account is not available.')
    state = _current(case)
    if state is None:
        raise ValidationError('Who does what for this project needs review in Setup before a PM can be named.')
    config, values = state
    added = {'role': PM, 'user_id': person.pk}
    if _key(added) in {_key(v) for v in values}:
        return None
    auto, manual, dropped, removed, desired = _rows(case, values, added)
    applier = rule_set.applier
    _grant(applier, case)
    name = person.get_full_name() or person.username
    by = actor.get_full_name() or actor.username
    detail = {'assignment': decision, 'pm': person.pk, 'assigned_by': actor.pk,
              'automatic': sorted([list(k) for k in auto]), 'kept': sorted([list(_key(v)) for v in manual]),
              'removed': sorted([list(k) for k in removed]), 'dropped_inactive': sorted([list(k) for k in dropped])}
    text = (f'{by} (account {actor.pk}), as PMO Lead, assigned this received bid to {name} (account {person.pk}), '
            f'a member of the PMO staff, as its project manager. That assignment is the human decision; this '
            f'version of Who does what names {name} PM and keeps every other row.\n\n'
            + json.dumps(detail, sort_keys=True))
    evidence = add_evidence(applier, case.pk, 'policy_decision', text, SOURCE.format(tenant=case.tenant))
    new = draft(applier, case.pk, desired, evidence.pk, timezone.now())
    transition(applier, new.pk, 'validated')
    transition(applier, new.pk, 'active')
    event(applier, case, SYNCED, configuration=new.pk, automatic=sorted([list(k) for k in auto]), evidence=evidence.pk,
          memberships=sorted({m.pk for m in auto.values()}), changed=True, pm_named=person.pk)
    event(actor, case, PM_NAMED, configuration=new.pk, evidence=evidence.pk, pm=person.pk, **decision)
    return new


SYNC_ERRORS = (ValidationError, PermissionDenied, ObjectDoesNotExist, OperationalError)


def _warning(case, category, status, *, deferred=False):
    log.warning('Staff role synchronisation needs attention', extra={
        'event_type': 'staff_role_sync_deferred' if deferred else 'staff_role_sync_failed',
        'operation_ref': str(case.pk), 'failure_category': category, 'retry_status': status,
    })


def _failure(case, exc):
    """Run after rolling back the sync savepoint. Never persist database messages."""
    from .organisation_rules import current_set

    category = ('database' if isinstance(exc, OperationalError) else
                'permission' if isinstance(exc, PermissionDenied) else
                'missing_record' if isinstance(exc, ObjectDoesNotExist) else 'validation')
    status = 'pending' if category == 'database' else 'manual_review'
    _warning(case, category, status)
    try:
        with transaction.atomic():
            rule_set = current_set(case.tenant, case.synthetic)
            if rule_set is not None:
                event(rule_set.applier, case, FAILED, failure_category=category, retry_status=status,
                      reason='Review the project and retry with sync_staff_roles.')
    except OperationalError:
        _warning(case, category, 'record_failed')


def sync_safely(case, *, failures=None):
    """A failed sync cannot restore the membership or grant a departed lead authority."""
    try:
        with transaction.atomic():
            return sync(case, failures=failures)
    except SYNC_ERRORS as exc:
        if failures is not None:
            failures.add(case.pk)
        _failure(case, exc)
        return None


def sync_tenant(tenant, synthetic, *, first_case_id=None, failures=None):
    """Sync every project case of the organisation (and classification). Returns {case id: configuration id or None}."""
    from .organisation_rules import current_set

    if current_set(tenant, synthetic) is None:
        return {}
    # Keep first_case_id for existing callers. Every trigger must take project locks in the same order.
    cases = Case.objects.filter(tenant=tenant, synthetic=synthetic, kind='project').order_by('pk')
    results = {}
    for case in cases:
        config = sync_safely(case, failures=failures)
        results[case.pk] = config.pk if config else None
    return results


def _retry_tenant(origin, pending_id):
    from .organisation_rules import current_set

    try:
        failures = set()
        sync_tenant(origin.tenant, origin.synthetic, failures=failures)
        rule_set = current_set(origin.tenant, origin.synthetic)
        if rule_set and not failures:
            event(rule_set.applier, origin, 'policy.staff_roles_retry_processed', request=pending_id)
    except SYNC_ERRORS as exc:
        _failure(origin, exc)


def membership_saved(sender, instance, **kwargs):
    """Never wait for another project while holding an originating membership lock.

    Retain immediate propagation when the entire scope is available. A conflicting
    writer rolls back only the NOWAIT lock batch. Its durable request survives
    a crash before the on-commit retry and sync_staff_roles can replay it.
    """
    from .organisation_rules import current_set

    if kwargs.get('raw'):
        return
    case = Case.objects.only('tenant', 'synthetic').get(pk=instance.case_id)
    rule_set = current_set(case.tenant, case.synthetic)
    if rule_set is None:
        return
    with transaction.atomic():
        try:
            with transaction.atomic():
                projects = list(Case.objects.select_for_update(nowait=True).filter(
                    tenant=case.tenant, synthetic=case.synthetic, kind='project').order_by('pk'))
        except OperationalError as exc:
            category = 'contention' if getattr(exc.__cause__, 'sqlstate', None) == '55P03' else 'database'
            _warning(case, category, 'pending', deferred=True)
            pending = event(rule_set.applier, case, 'policy.staff_roles_sync_pending',
                            failure_category=category, retry_status='pending')
            transaction.on_commit(lambda: _retry_tenant(case, pending.pk))
        else:
            for project in projects:
                sync_safely(project)


def staff_rows(case, values):
    """The in-force rows that come from a current staff role, labelled with it (for the Who does what screen)."""
    auto = automatic(case)
    out = []
    for value in values:
        member = auto.get(_key(value))
        if member is not None:
            out.append({'user_id': value['user_id'], 'name': member.user.get_full_name() or member.user.username,
                        'role': value['role'], 'staff_role': STAFF_ROLE_NAMES.get(member.role, member.role)})
    return out


def with_staff_rows(case, exceptions, now=None):
    """An edited exceptions list from Who does what, with the automatic rows added back (and their windows)."""
    from .services import resolve, reference_values

    result = resolve(COMPONENT, case, at=timezone.now())
    previous = reference_values(result.configuration) if result.status == 'ACTIVE' else []
    return compose(exceptions, set(automatic(case)), previous, now)
