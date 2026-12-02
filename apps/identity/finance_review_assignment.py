"""The Finance Lead assigns a Finance review to a member of her own team (design engineer decision, 2 Dec 2026).

Only the four Finance reviews take this path: an income or inventory schedule, a fixed asset (PPE) schedule, a milestone
invoice and an accounting review. The assigning person must hold a current Finance team lead membership in the project's
organisation; the assignee must be a current, active member of that same team and must not be the person who prepared the
item (or the lead herself). The assignment gives access to that one decision only. The decision stays with the assignee
under the review's own policy, independence and decision-authority checks, which this module does not touch.

A delegated Admin keeps the existing same-project assignment path; nothing else about who can assign changes.
"""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Exists, F, OuterRef, Q

from .team_models import StaffMembership


ROLE = 'finance-lead'
SCHEDULE_KINDS = ('income', 'inventory')
PPE_KIND = 'ppe_schedule'
FACTORY_KINDS = ('invoice', 'accounting')
KINDS = ('schedule', 'ppe', *FACTORY_KINDS)


def lead_for(actor, case):
    """The actor's current Finance team lead membership in this project's organisation, or None."""
    if case.kind != 'project' or not actor.is_authenticated or not actor.is_active:
        return None
    return StaffMembership.objects.select_related('team').filter(
        user=actor, user__is_active=True, active=True, role=ROLE, mode='lead', case__kind='project',
        case__tenant=case.tenant, case__synthetic=case.synthetic).order_by('pk').first()


def team_member(actor, case, member_id):
    """Return (lead, member) for a Finance Lead assigning a Finance review to a member of her own team."""
    lead = lead_for(actor, case)
    if lead is None:
        raise PermissionDenied('Only an Admin with current delegation or the Finance Lead can assign this review.')
    member = StaffMembership.objects.select_related('user', 'team', 'case').filter(
        pk=member_id, active=True, user__is_active=True, role=ROLE, team_id=lead.team_id, case__kind='project',
        case__tenant=case.tenant, case__synthetic=case.synthetic).exclude(user_id=actor.pk).first()
    if member is None:
        raise ValidationError('Choose a current member of your own Finance team.')
    return lead, member


def refuse_preparer(member, preparers):
    if member.user_id in {pk for pk in preparers if pk is not None}:
        raise ValidationError('The person who prepared this item cannot review it. Choose another member of your team.')


def scope_q(prefix=''):
    """The assignment's membership is in the assignment's project, or it is a Finance-team review still backed by a
    current lead of that team. `prefix` reaches the assignment from another model (e.g. 'assignment__')."""
    lead = StaffMembership.objects.filter(user=OuterRef(f'{prefix}actor'), team=OuterRef(f'{prefix}membership__team'),
                                          role=ROLE, mode='lead', active=True, user__is_active=True)
    return Q(**{f'{prefix}membership__case': F(f'{prefix}case')}) | (Q(**{f'{prefix}membership__role': ROLE}) & Exists(lead))


def scope_current(row):
    """Python check for one assignment: same project, or a Finance-team review whose lead is still current."""
    if row.membership.case_id == row.case_id:
        return True
    if row.membership.role != ROLE or not (row.schedule_id or row.factory_kind in FACTORY_KINDS):
        return False
    return StaffMembership.objects.filter(user_id=row.actor_id, team_id=row.membership.team_id, role=ROLE, mode='lead',
                                          active=True, user__is_active=True).exists()


def members(actor, case):
    """The current members of the actor's Finance team she may assign to (never herself)."""
    lead = lead_for(actor, case)
    if lead is None:
        return StaffMembership.objects.none()
    return StaffMembership.objects.select_related('user').filter(
        active=True, user__is_active=True, role=ROLE, team_id=lead.team_id).exclude(user_id=actor.pk).order_by('user__first_name', 'pk')


LABELS = {'schedule': 'Finance schedule review', 'ppe': 'Fixed asset schedule review', 'invoice': 'Invoice review',
          'accounting': 'Accounting review'}
OPTION_LIMIT = 50


def _name(user):
    return user.get_full_name() or user.get_username()


def _assigned(rows):
    return sorted({_name(row.membership.user) for row in rows if row.membership.active and row.membership.user.is_active})


def options(actor, case):
    """The open Finance reviews on one project the Finance Lead may assign, and the team members she may name.

    Only records the lead can read through her own current access are listed; each entry names its exact native target.
    """
    from django.core.exceptions import PermissionDenied as Denied
    from django.db.models import OuterRef as Ref, Subquery

    from apps.finance import ppe, schedules
    from apps.finance.schedule_models import ScheduleWork
    from apps.workflows.factory_views import visible
    from apps.workflows.models import HumanTask

    from .team_models import StaffAssignment

    lead = lead_for(actor, case)
    if lead is None:
        raise Denied('Only the Finance Lead can assign Finance reviews here.')
    reviews = []
    latest = ScheduleWork.objects.filter(case=case, kind=Ref('kind'), reference=Ref('reference')).order_by('-version')
    newest = ScheduleWork.objects.filter(case=case).annotate(newest=Subquery(latest.values('pk')[:1])).filter(pk=F('newest'))
    for kind, query, check in (('schedule', newest.filter(kind__in=SCHEDULE_KINDS, reviews__isnull=True), schedules.readable),
                               ('ppe', newest.filter(kind=PPE_KIND).exclude(reviews__authority__purpose='schedule'),
                                ppe.readable)):
        try:
            check(actor, case)
        except Denied:
            continue
        for work in query.select_related('actor').defer('payload', 'snapshot', 'result').order_by('-pk')[:OPTION_LIMIT]:
            reviews.append({'kind': kind, 'work_id': None, 'target_id': work.pk, 'title': f'{LABELS[kind]} · {work.reference}',
                            'prepared_by': _name(work.actor),
                            'assigned_to': _assigned(StaffAssignment.objects.filter(schedule=work).select_related('membership__user'))})
    lines = {'invoice': 'pmo-finance/v1', 'accounting': 'finance-accounts/v1'}
    works = visible(actor, case_id=case.pk).filter(definition__in=lines.values(), cancel_requested=False).exclude(
        status__in=['verified', 'cancelled', 'followup_needed']).select_related('invoice__actor').order_by('-pk')[:OPTION_LIMIT]
    for work in works:
        rows = StaffAssignment.objects.filter(work=work).select_related('membership__user')
        if work.definition == lines['invoice']:
            if work.invoice_id:
                reviews.append({'kind': 'invoice', 'work_id': work.pk, 'target_id': work.invoice_id,
                                'title': f"{LABELS['invoice']} · {work.invoice.reference}",
                                'prepared_by': _name(work.invoice.actor),
                                'assigned_to': _assigned(rows.filter(factory_kind='invoice', factory_subject=work.invoice_id))})
            continue
        for task in HumanTask.objects.filter(case=case, kind='factory_accounting_review', status='open',
                                             context__work=work.pk).order_by('pk')[:OPTION_LIMIT]:
            packet = task.context.get('packet') or {}
            reviews.append({'kind': 'accounting', 'work_id': work.pk, 'target_id': task.pk,
                            'title': f"{LABELS['accounting']} · {str(packet.get('purpose', '')).replace('_', ' ')}".rstrip(' ·'),
                            'prepared_by': None,
                            'assigned_to': _assigned(rows.filter(factory_kind='accounting', factory_subject=packet.get('target')))})
    team = [{'membership_id': row.pk, 'name': _name(row.user)} for row in members(actor, case)[:OPTION_LIMIT]]
    return {'revision': case.revision, 'team': lead.team.name, 'members': team, 'reviews': reviews[:OPTION_LIMIT * 2]}


def assign(actor, case_id, member_id, kind, target_id, work_id, expected):
    """One entry point for the four Finance review kinds; each keeps its own native assignment checks."""
    from . import role_factory_decisions, role_native_decisions

    if kind in ('schedule', 'ppe'):
        if work_id is not None:
            raise ValidationError('A schedule review is chosen by its schedule version only.')
        return role_native_decisions.assign(actor, case_id, member_id, kind, target_id, expected)
    if kind in FACTORY_KINDS:
        if work_id is None:
            raise ValidationError('Choose the work item this review belongs to.')
        return role_factory_decisions.assign(actor, case_id, member_id, work_id, kind, target_id, None, expected)
    raise ValidationError('Choose a Finance review.')
