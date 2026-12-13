"""Department preparation handoff (design engineer decisions, 3 Dec 2026).

Two lines may be started by someone who may not prepare them:

* pmo-finance/v1 from a completed milestone: a PM on their project or the PMO Lead starts the invoice; Finance prepares it.
  PMO never gains invoice authority.
* finance-payroll/v1: the CEO may read and start payroll where its access rule names her; HR prepares it.

When the starter does not hold the line's preparation actions on the project, the new work waits as `preparer_needed`
with an open `factory_preparation` task in the department's queue, and no agent step runs as the starter. A person who
holds the preparation actions takes it (the Finance Lead; an HR person the payroll access rule names), or the
department's team lead assigns it to a current member of their own team. From then on the work runs as that preparer
(`execution_actor`); the starter keeps reading its progress. A preparation handoff grants no review or sending
authority. A current Finance Lead can separately approve and send an invoice, including their own.

A Finance team member the Finance Lead assigns holds the invoice preparation actions on that project while they stay
in the Finance team (`assigned`; the database guard in workflows 0110 accepts the same). Engineering proposal, not
source-backed; listed for a later security review.
"""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.core.services import event
from apps.identity.services import require
from apps.identity.team_models import StaffMembership

from .models import FactoryProgress, FactoryWork, HumanTask, TaskEvent


STATUS = 'preparer_needed'
KIND = 'factory_preparation'
INVOICE = 'pmo-finance/v1'
PAYROLL = 'finance-payroll/v1'
DEPARTMENTS = {INVOICE: 'finance', PAYROLL: 'hr'}
ROLES = {'finance': 'finance-lead', 'hr': 'hr'}
TEAMS = {'finance': 'Finance', 'hr': 'HR'}
SUBJECTS = {INVOICE: 'invoice', PAYROLL: 'payroll run'}
# What preparing each line needs of whoever runs it.
PREPARE = {INVOICE: ('finance.billing.prepare', 'finance.invoice.draft'),
           PAYROLL: ('payroll.combine', 'payroll.match', 'payroll.aggregate')}
# What an assigned Finance team member holds on that project: the invoice run path and its reads, nothing else.
INVOICE_PREPARATION = frozenset({'case.read', 'factory.read', 'factory.execute', 'finance.read', 'agent.extract',
                                 'evidence.add', 'finance.billing.prepare', 'finance.invoice.draft'})


def department(work):
    return DEPARTMENTS.get(work.definition)


def holds(actor, case, actions):
    try:
        for action in actions:
            require(actor, case, action)
    except PermissionDenied:
        return False
    return True


def prepares(actor, case, line):
    from .factory import access

    if not holds(actor, case, PREPARE[line]):
        return False
    try:
        access(actor, case, 'factory.execute', line)
    except (PermissionDenied, ValidationError):
        return False
    return True


def assigned(actor, case, action):
    """A Finance team member the Finance Lead named to prepare an invoice on this project, while still in Finance."""
    if action not in INVOICE_PREPARATION or not getattr(actor, 'pk', None) or case.kind != 'project':
        return False
    return (FactoryWork.objects.filter(case=case, definition=INVOICE, preparer_id=actor.pk).exists() and
            StaffMembership.objects.filter(user_id=actor.pk, user__is_active=True, active=True, role=ROLES['finance'],
                                           case__kind='project', case__tenant=case.tenant,
                                           case__synthetic=case.synthetic).exists())


def hand_over(work):
    """Called once when new work is created: hand its preparation to the department if the starter may not prepare it."""
    team = department(work)
    if team is None or prepares(work.actor, work.case, work.definition):
        return None
    work.status = STATUS
    work.finding = f'Waiting for {TEAMS[team]} to prepare this {SUBJECTS[work.definition]}.'
    work.save(update_fields=['status', 'finding', 'updated_at'])
    task = HumanTask.objects.create(case=work.case, kind=KIND, factory_key=f'factory:{work.pk}:{KIND}',
                                    context={'work': work.pk, 'department': team, 'line': work.definition},
                                    required_role=TEAMS[team], created_by=work.actor)
    TaskEvent.objects.create(task=task, actor=work.actor, action='factory.preparation_requested',
                             data={'work': work.pk, 'department': team})
    event(work.actor, work.case, 'factory.preparation_requested', work=work.pk, department=team, task=task.pk)
    return task


def open_task(work):
    return HumanTask.objects.filter(case_id=work.case_id, kind=KIND, factory_key=f'factory:{work.pk}:{KIND}',
                                    status='open').first()


def team_lead(actor, work):
    """The actor's current lead membership of this department's team in the project's organisation, or None."""
    case = work.case
    if not getattr(actor, 'is_authenticated', False) or not actor.is_active:
        return None
    return StaffMembership.objects.select_related('team').filter(
        user=actor, user__is_active=True, active=True, role=ROLES[department(work)], mode='lead', case__kind='project',
        case__tenant=case.tenant, case__synthetic=case.synthetic).order_by('pk').first()


def members(actor, work):
    """The members of the lead's own team the lead may name: never the lead or the starter. HR members must also be
    named by the project's payroll access rule (they prepare through it)."""
    lead = team_lead(actor, work)
    if lead is None:
        return []
    rows = StaffMembership.objects.select_related('user').filter(
        active=True, user__is_active=True, role=lead.role, team_id=lead.team_id).exclude(
        user_id__in=(actor.pk, work.actor_id)).order_by('user__first_name', 'pk')
    if department(work) == 'hr':
        return [row for row in rows if prepares(row.user, work.case, work.definition)]
    return list(rows)


def offer(actor, work):
    """What this reader may do with a waiting handoff."""
    waiting = work.status == STATUS and not work.cancel_requested
    can_take = waiting and actor.pk != work.actor_id and prepares(actor, work.case, work.definition)
    can_assign = waiting and team_lead(actor, work) is not None and bool(members(actor, work))
    return {'can_take': can_take, 'can_assign': can_assign}


@transaction.atomic
def name(actor, work_id, expected, membership_id=None):
    """Take a waiting preparation (no membership) or, as the team lead, assign it to a member of the lead's own team."""
    from .factory import access

    work = FactoryWork.objects.select_for_update(of=('self',)).select_related('case', 'actor').filter(pk=work_id).first()
    if work is None or department(work) is None:
        raise ValidationError('Choose work that is waiting for its department to prepare it.')
    access(actor, work.case, 'factory.read', work.definition)
    if type(expected) is not int or work.revision != expected:
        raise ValidationError('STALE_VERSION: the work changed. Open the current item and try again.')
    task = open_task(work)
    if work.status != STATUS or work.cancel_requested or task is None:
        raise ValidationError('This work is no longer waiting for someone to prepare it.')
    team = department(work)
    if membership_id is None:
        if actor.pk == work.actor_id or not prepares(actor, work.case, work.definition):
            raise PermissionDenied(f'Only {TEAMS[team]} can prepare this {SUBJECTS[work.definition]}.')
        preparer, membership = actor, None
    else:
        if team_lead(actor, work) is None:
            raise PermissionDenied(f'Only the {TEAMS[team]} Lead can assign this preparation.')
        membership = next((row for row in members(actor, work) if row.pk == membership_id), None)
        if membership is None:
            raise ValidationError(f'Choose a current member of your own {TEAMS[team]} team'
                                  + (' whom the payroll access rule names.' if team == 'hr' else '.'))
        preparer = membership.user
    work.preparer = preparer
    work.status = 'ready'
    work.finding = ''
    work.revision += 1
    work.save(update_fields=['preparer', 'status', 'finding', 'revision', 'updated_at'])
    data = {'work': work.pk, 'preparer': preparer.pk, 'named_by': actor.pk,
            'membership': membership.pk if membership else None}
    TaskEvent.objects.create(task=task, actor=actor, action='factory.preparer_named', data=data)
    task.claimed_by = preparer
    task.status = 'completed'
    task.revision += 1
    task.save(update_fields=['claimed_by', 'status', 'revision'])
    event(actor, work.case, 'factory.preparer_named', **data)
    # The background request now belongs to the preparer, who runs the work.
    now = timezone.now()
    FactoryProgress.objects.update_or_create(work=work, defaults={
        'requested_by': preparer, 'status': 'queued', 'available_at': now, 'token': None, 'observation': ''})
    return work


def summary(actor, work):
    """The handoff as the work page shows it, or None for work that never needed one."""
    if department(work) is None:
        return None
    task = HumanTask.objects.filter(case_id=work.case_id, kind=KIND, factory_key=f'factory:{work.pk}:{KIND}').first()
    if task is None:
        return None
    team = TEAMS[department(work)]
    preparer = work.preparer.get_full_name() or work.preparer.get_username() if work.preparer_id else None
    return {'team': team, 'waiting': work.status == STATUS, 'preparer': preparer, **offer(actor, work),
            'url': f'/api/v1/work/{work.pk}/preparer'}


def decorate(actor, work, row):
    """Queue and work rows: a waiting handoff is the department's to pick up; afterwards the preparer owns the work."""
    if department(work) is None or row.get('payroll', {}).get('restricted') or row.get('payroll', {}).get('recipient_only'):
        return row
    team = TEAMS[department(work)]
    if work.status == STATUS:
        choices = offer(actor, work)
        row.update(state=f'With {team} to prepare', owner=team, blocker='', can_advance=False,
                   needs_me=choices['can_take'] or choices['can_assign'],
                   next_action=(f'Prepare this {SUBJECTS[work.definition]}, or assign it to your team'
                                if choices['can_assign'] else f'Prepare this {SUBJECTS[work.definition]}'
                                if choices['can_take'] else f'{team} prepares it next; you can follow its progress here'))
    elif work.preparer_id and work.definition == PAYROLL and work.status not in ('verified', 'cancelled'):
        from .factory_execution import can_control

        row['owner'] = work.preparer.get_full_name() or work.preparer.get_username()
        # The starter reads progress; running it is the preparer's (or a manager's).
        if row.get('can_advance') and not can_control(actor, work):
            row.update(can_advance=False, needs_me=bool(row.get('payroll', {}).get('can_review')))
    return row
