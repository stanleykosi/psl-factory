"""Read the bid's exact costing sources and native approval status."""

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError

from apps.core.evidence_access import public_evidence
from apps.core.models import Evidence
from apps.core.read_observation import read_observation
from apps.identity.services import require
from apps.pmo import commercial, costing, rfp
from apps.pmo.costing_models import CostingBinding
from . import factory, factory_rfp, factory_rfp_adjustments


# 7 Dec 2026: the bid's costing approvals follow the one commercial chain (PM, PMO Lead, Finance, CEO last).
LABELS = {'PM': 'Project manager', 'PMO Lead': 'PMO Lead', 'Head of PMO': 'PMO Lead', 'Finance': 'Finance', 'CEO': 'Chief executive'}
APPROVERS = [(role, LABELS[role]) for role in commercial.RFP_ROLES]


@read_observation
def inspect(actor, work):
    case = work.case
    factory.access(actor, case, 'factory.read', factory_rfp.DEFINITION)
    require(actor, case, 'rfp.read')
    selected = factory_rfp.inputs(work)
    root = factory_rfp.subject(work)
    current_intake = root.current_intake_id == selected['intake']
    inputs = {'Requirements': selected['sources']['requirements'], 'Delivery plan': selected['sources']['plan']}
    estimates = {}
    if current_intake:
        for team in ('Engineering', 'Security'):
            contribution = (root.current_intake.contributions.filter(team=team)
                            .order_by('-pk').values('evidence_id', 'actor_id').first())
            if contribution:
                try:
                    original = get_user_model().objects.get(pk=contribution['actor_id'], is_active=True)
                    require(original, case, f'rfp.contribute:{team}')
                    estimates[team] = contribution['evidence_id']
                except (PermissionDenied, get_user_model().DoesNotExist):
                    pass
            inputs[f'{team} estimate'] = estimates.get(team)
    else:
        inputs.update({'Engineering estimate': None, 'Security estimate': None})
    cost_id = selected['sources']['costing']
    inputs['Costing source'] = cost_id
    visible = {row['pk']: row for row in public_evidence(Evidence.objects.filter(case=case, pk__in=inputs.values()))
               .values('pk', 'version', 'sha256')}
    source_pins = {
        'plan': visible.get(selected['sources']['plan']),
        'engineering': visible.get(estimates.get('Engineering')),
        'security': visible.get(estimates.get('Security')),
    }
    inputs = [(label, visible.get(source, {}).get('version')) for label, source in inputs.items()]

    amounts, note = [], 'Select a reviewed costing source before relying on any amount.'
    can_open_calculator = False
    try:
        costing.readable(actor, case)
        can_open_calculator = True
        costing.readable(actor, case, source=True)
    except PermissionDenied:
        note = 'Your access does not include the calculation amounts.'
    else:
        binding = (CostingBinding.objects.filter(costing__case=case, costing_id=cost_id, run__case=case)
                   .select_related('costing', 'run').defer('costing__body', 'run__inputs', 'run__result').first())
        if cost_id in visible and binding is None:
            note = 'A costing reference was supplied. Its calculated amounts are unavailable here.'
        if cost_id in visible and binding:
            exact = current_intake and all(source_pins.values()) and binding.run.snapshot.get('sources') == {
                name: [source['pk'], source['sha256']] for name, source in source_pins.items()
            }
            try:
                if not exact:
                    raise ValidationError('Costing inputs changed.')
                commercial_cost = binding.costing
                costing.verify_costing(commercial_cost, selected['sources']['plan'])
                recorded = costing.report(actor, case.pk, binding.run_id)
                finance = factory_rfp_adjustments.finance_role(actor, case)
                if not recorded['current_usable'] or 'result' not in recorded and not finance:
                    raise ValidationError('Costing rules or access changed.')
            except (ValidationError, PermissionDenied):
                note = 'The recorded calculation needs review against the current inputs and costing rule.'
            else:
                amounts = (recorded.get('result') or binding.run.result)['values']
                note = 'Amounts come from the reviewed calculation for these inputs.'

    approvals = []
    response = root.current_response
    revision = None
    if response and response.intake_id == selected['intake'] and all(
            response.commercial.sources.get(key) == source for key, source in selected['sources'].items()):
        revision = response.commercial
        roles = set(commercial.RFP_ROLES).union(commercial.PMO_STEP_ALIASES)
        decisions = {decision.role: decision for decision in revision.decisions.filter(
            role__in=roles).select_related('actor', 'revision__dossier__case').order_by('pk').defer('note')}
    else:
        decisions = {}
    current = False
    if revision:
        try:
            rfp.current_response(case, response.pk)
        except (ValidationError, PermissionDenied):
            pass
        else:
            current = True
    for role, label in APPROVERS:
        decision = commercial.decision_for_role(decisions, role)
        status = 'Not yet recorded'
        if decision:
            status = {'approve': 'Approved', 'return': 'Returned', 'reject': 'Rejected',
                      'withdraw': 'Withdrawn'}.get(decision.verdict, 'Recorded decision')
            if current:
                try:
                    commercial.check_decision(decision)
                except (ValidationError, PermissionDenied):
                    status = 'Earlier decision needs fresh review'
        approvals.append((label, status, decision.created_at if decision else None))
    return {'security_estimate_missing': estimates.get('Security') not in visible,
            'estimate_missing': any(estimates.get(team) not in visible for team in ('Engineering', 'Security')),
            'inputs': inputs, 'amounts': amounts, 'costing_note': note,
            'can_open_calculator': can_open_calculator, 'approvals': approvals,
            'revision': revision.number if revision else None, 'revision_id': revision.pk if revision else None,
            'current': current}
