from uuid import uuid4

from django import forms
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied,ValidationError
from django.core.paginator import Paginator
from django.db.models import Count,Exists,OuterRef,Q,Subquery
from django.utils import timezone

from apps.core.evidence_access import public_evidence
from apps.identity.models import Grant
from . import staff
from . import staff_accounts as domain
from .staff_models import StaffInvitation
from .team_models import StaffMembership


def roster_projection(actor,search,status,people_page,invitations_page):
    cases=domain.manageable_cases(actor)
    people=get_user_model().objects.filter(Q(grant__case__in=cases)|Q(staffmembership__case__in=cases)).distinct()
    # 4 Dec 2026: the organisation's technical set-up account is not a person; it is never listed.
    from apps.policy.models import OrganisationRuleSet
    people=people.exclude(pk__in=OrganisationRuleSet.objects.values('applier_id'))
    if search:people=people.filter(Q(username__icontains=search)|Q(first_name__icontains=search)|
                                    Q(last_name__icontains=search)|Q(email__icontains=search))
    if status!='all':people=people.filter(is_active=status=='active')
    first_scope=Grant.objects.filter(case__in=cases,user_id=OuterRef('pk'),active=True).order_by('case__title','case_id')
    people=people.annotate(first_profile_case=Subquery(first_scope.values('case_id')[:1]))
    page=Paginator(people.only('id','username','first_name','last_name','email','is_active','is_staff',
                              'is_superuser','last_login','password').order_by('username','pk'),25).get_page(people_page)
    counts=dict(Grant.objects.filter(case__in=cases,user_id__in=[u.pk for u in page],active=True).values(
        'user_id').annotate(count=Count('case_id',distinct=True)).values_list('user_id','count'))
    from .staff_profiles import binding_labels
    from .teams import scope_label

    labels=binding_labels([(u.first_profile_case,u.pk) for u in page if u.first_profile_case])
    roles = {}
    for membership in StaffMembership.objects.filter(case__in=cases,user_id__in=[u.pk for u in page],active=True).select_related(
            'team').order_by('case__title','pk'):
        roles.setdefault(membership.user_id,[]).append(membership)
    for user in page:
        scoped = roles.get(user.pk,[])
        user.managed_workspace_count=counts.get(user.pk,0)+len(scoped)
        user.first_profile_label=(scope_label(scoped[0].role,scoped[0].mode) if scoped
                                  else labels.get((user.first_profile_case,user.pk),'No current access'))
        user.departure_available=(user.is_active and not scoped and user.pk!=actor.pk
                                  and not(user.is_staff or user.is_superuser))
        user.reactivation_available=not user.is_active and not(user.is_staff or user.is_superuser)
    later=StaffInvitation.objects.filter(case_id=OuterRef('case_id'),username=OuterRef('username'),number__gt=OuterRef('number'))
    pending=StaffInvitation.objects.filter(case__in=cases,admission__isnull=True).annotate(
        superseded=Exists(later)).filter(superseded=False)
    if search:pending=pending.filter(Q(name__icontains=search)|Q(username__icontains=search)|Q(email__icontains=search))
    invitations=Paginator(pending.select_related('case').only('id','case_id','case__title','name','username','email',
        'profile_label','role_scope','created_at','expires_at','number').order_by('-pk'),25).get_page(invitations_page)
    return {'people':page,'search':search,'status':status,
            'invitations':invitations,'observed_at':timezone.now(),'available':cases.exists()}


class DepartureForm(forms.Form):
    fingerprint=forms.CharField(widget=forms.HiddenInput,min_length=64,max_length=64)
    operation=forms.UUIDField(widget=forms.HiddenInput)
    reason=forms.CharField(label='Reason',max_length=1000,widget=forms.Textarea(attrs={'rows':3}))
    confirmed=forms.BooleanField(label='I reviewed all listed workspaces and action handovers.')

    def __init__(self,prepared,data=None):
        super().__init__(data,initial={'fingerprint':prepared['fingerprint'],'operation':uuid4()})
        self.groups=[]
        from .staff_views import DepartureForm as WorkspaceDeparture
        for scope in prepared['scopes']:
            case=scope['case'];items=scope['items']
            prefix='scope_'+case.pk.hex
            proof_name=prefix+'_evidence'
            if items:
                self.fields[proof_name]=forms.ChoiceField(label='Handover evidence',choices=[(p.pk,str(p)) for p in
                    public_evidence(case.evidence.all()).defer('body').order_by('-pk')[:50]])
                try:workspace=WorkspaceDeparture(case,items,actor=prepared['actor'])
                except (ValidationError,PermissionDenied):workspace=None
            rows=[]
            unassigned=scope['authority'].value['staff_lifecycle'].get('allow_unassigned_departure') is True
            for item in items:
                name=f'action_{item.pk}'
                choices=list(workspace.fields[f'reassign_{item.pk}'].choices) if workspace else []
                self.fields[name]=forms.ChoiceField(label=item.current.description,required=not unassigned,
                    choices=[('', 'Owner needed — no successor' if unassigned else 'Choose a current successor')]+choices)
                rows.append({'item':item,'field':self[name]})
            handover = staff.handover_links(prepared['actor'], case, prepared['person']) if scope['handover_pending'] else None
            self.groups.append({'case':case,'rows':rows,'evidence':self[proof_name] if items else None,'handover':handover})

    def command(self):
        replacements={}
        evidence={}
        for group in self.groups:
            if group['rows']:evidence[str(group['case'].pk)]=int(self.cleaned_data[group['evidence'].name])
            for row in group['rows']:
                value=self.cleaned_data[row['field'].name]
                replacements[row['item'].pk]=int(value) if value else None
        return replacements,evidence
