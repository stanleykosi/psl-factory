import json
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import Http404
from django.shortcuts import render, redirect
from apps.identity.factory_access import readable_cases
from apps.identity.services import require
from apps.policy.registry import components
from apps.policy.services import resolve, save_draft, transition, register_reference
from apps.policy.models import Configuration, RegisteredReference
from .forms import PolicyForm, ReferenceForm


def accessible_case(actor, case_id, *, source_action=None):
    try:
        cases = readable_cases(actor)
        if source_action:
            from .workbench import source_workspaces

            cases = cases | source_workspaces(actor, source_action)
        return cases.get(pk=case_id)
    except Exception as exc:
        from .models import Case
        if isinstance(exc, Case.DoesNotExist):
            raise Http404
        raise


@login_required
def policy_workbench(request, case_id):
    from apps.policy.role_forms import RoleAssignmentsForm,DelegationsForm
    from apps.policy.role_assignments import draft as draft_roles,draft_delegations,SCHEMAS as ROLE_SCHEMAS
    from apps.policy.delegation_validators import SCHEMAS as DELEGATION_SCHEMAS
    case = accessible_case(request.user, case_id, source_action='policy.read')
    require(request.user, case, 'policy.read')
    form = PolicyForm()
    reference_form = ReferenceForm()
    role_form=RoleAssignmentsForm(case,request.POST if request.method=='POST' and request.POST.get('action')=='roles_draft' else None)
    delegation_form=DelegationsForm(case,request.POST if request.method=='POST' and request.POST.get('action')=='delegations_draft' else None)
    if request.method == 'POST':
        try:
            if request.POST.get('action') == 'reference':
                reference_form = ReferenceForm(request.POST)
                if not reference_form.is_valid():
                    raise ValidationError(reference_form.errors.as_text())
                register_reference(request.user,case.pk,**reference_form.cleaned_data)
            elif request.POST.get('action')=='delegations_draft':
                if not delegation_form.is_valid():raise ValidationError(delegation_form.errors.as_text())
                data=delegation_form.cleaned_data
                draft_delegations(request.user,case.pk,data['delegations'],data['evidence'].pk,data['effective_from'])
            elif request.POST.get('action')=='roles_draft':
                if not role_form.is_valid():raise ValidationError(role_form.errors.as_text())
                data=role_form.cleaned_data
                draft_roles(request.user,case.pk,data['assignments'],data['evidence'].pk,data['effective_from'])
            elif request.POST.get('action') == 'draft':
                form = PolicyForm(request.POST)
                if not form.is_valid():
                    raise ValidationError(form.errors.as_text())
                save_draft(request.user, case.pk, form.cleaned_data['envelope'])
            else:
                config = Configuration.objects.get(case=case, pk=request.POST['configuration'])
                transition(request.user, config.pk, request.POST['action'])
            messages.success(request, 'Policy history updated')
            return redirect('policy', case_id=case.pk)
        except (ValidationError, ValueError, KeyError, Configuration.DoesNotExist) as exc:
            messages.error(request, str(exc))
    statuses = []
    for key, component in components().items():
        r = resolve(key, case)
        statuses.append({'id': key, 'status': r.status, 'reason': r.reason, 'schema': json.dumps(component['value_schema'], indent=2)})
    configs = list(Configuration.objects.filter(case=case).order_by('-pk'))
    for config in configs:
        config.current_state = config.states.order_by('-pk').first().state
    response=render(request, 'policy.html', {'case': case, 'form': form, 'role_form':role_form,'role_schemas':json.dumps(ROLE_SCHEMAS,indent=2),'delegation_form':delegation_form,'delegation_schemas':json.dumps(DELEGATION_SCHEMAS,indent=2),'components': statuses, 'configs': configs, 'reference_form': reference_form, 'references': RegisteredReference.objects.filter(case=case).order_by('-pk')})
    response['Cache-Control']='no-store';return response
