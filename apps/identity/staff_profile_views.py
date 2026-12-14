from django.core.paginator import Paginator
from django.db.models import Q

from . import intake,staff_accounts,staff_profiles
from .models import Grant
from .staff_models import StaffPrimaryRoleChange
from .team_models import StaffMembership


def person_projection(actor, person_id, number):
    from .teams import memberships, scope_label

    user=staff_accounts.account(actor,person_id)
    cases=staff_accounts.manageable_cases(actor).filter(
        Q(pk__in=Grant.objects.filter(user=user).values('case_id')) |
        Q(pk__in=StaffMembership.objects.filter(user=user).values('case_id'))).order_by('title','pk')
    page=Paginator(cases,20).get_page(number)
    labels=staff_profiles.labels([c.pk for c in page],user.pk)
    cfgs={c.tenant:c for c in intake.options(actor,'manage_access')}
    current_reads = set(Grant.objects.filter(user=user, case__in=page.object_list, active=True, action='case.read')
                        .values_list('case_id', flat=True))
    primary = dict(StaffPrimaryRoleChange.objects.filter(user=user, case__in=page.object_list)
                   .order_by('case_id', '-pk').distinct('case_id').values_list('case_id', 'role_name'))
    scoped = {row.case_id:row for row in memberships(user).filter(case__in=page.object_list).select_related('team')}
    delegated = {cfg.tenant: cfg.value for cfg in intake.options(user, 'manage_access')} if user.is_active else {}
    protected = user.is_staff or user.is_superuser or staff_accounts._technical_authority(user)
    for case in page:
        case.account_access_label=labels[case.pk]
        case.can_edit_profile=(user.is_active and user.pk!=actor.pk and not(user.is_staff or user.is_superuser)
                               and cfgs[case.tenant].value.get('staff_lifecycle',{}).get('allow_profile_edit') is True)
        target_delegation = delegated.get(case.tenant, {})
        is_admin = (case.kind == 'project' and case.pk in current_reads
                    and target_delegation.get('staff_lifecycle', {}).get('allow_profile_edit') is True
                    and case.kind in target_delegation.get('kinds', [])
                    and case.synthetic == (target_delegation.get('classification') == 'synthetic'))
        case.primary_role = ('Admin' if is_admin else primary.get(case.pk)) if user.is_active and case.pk in current_reads else None
        case.can_assign_primary_role = (case.can_edit_profile and not protected and case.pk in current_reads and case.kind == 'project')
        if case.pk in scoped:
            member = scoped[case.pk]
            case.primary_role = scope_label(member.role, member.mode)
            case.account_access_label = member.team.name if member.team else 'Standalone role scope'
            case.can_edit_profile = False
            case.can_assign_primary_role = False
    return {'person':user,'workspaces':page}
