"""Demo values for the finance lines, so each runs to a human decision or a verified output (psl-demo tenant only).

PSL has not supplied these business values: a completion stage amount, structured income-schedule detail, the accounting
and forecast nominees' permissions. Each one here is a synthetic DEMO value, written through the same services the rest of
the seed uses, and marked as demo data in its evidence text. Nothing here changes a rule for a real workspace.

Repeatable: each step first checks what the demo already holds and adds nothing on a second run.
"""
import json

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from apps.core.models import Case, Evidence
from apps.core.services import add_evidence
from apps.identity.models import Grant

TENANT = 'psl-demo'
SETUP = 'psl-demo-setup'
ACCESS_REASON = 'Synthetic PSL demo access'

LAGOON = 'Lagoon Health · patient app'
# Contract 10,000,000 NGN in three stages; the signed-SOW and UAT stages are already set (3,000,000 and 4,250,000).
GO_LIVE = 'Go-live'
COMPLETION_AMOUNT = '2750000.00'
CONTRACT_VALUE = '10000000.00'
GROSS = 'gross_including_tax'

# What the accounting and forecast nominees need on a project for the execution rules to accept them.
NOMINEE_ACTIONS = {
    'finance-accounts/v1': ('finance.read', 'finance.publish', 'document.publish'),
    'finance-forecast/v1': ('finance.read', 'finance.publish', 'finance.forecast.calculate', 'document.draft',
                            'document.publish'),
}
INVOICE_PROJECT = 'PSL Finance · invoice awaiting release'
RECIPIENT = 'psl-demo-client-recipient'
SCHEDULE_SOURCE = 'synthetic:psl-demo-income-schedule'


def users(*names):
    found = get_user_model().objects.filter(username__in=names)
    return {user.username: user for user in found}


def demo_cases():
    return Case.objects.filter(tenant=TENANT, synthetic=True, kind='project').order_by('title')


def setup_holds(setup, case):
    """The set-up account works on a project only once it holds the project's actions, as the rest of the seed ensures."""
    if not Grant.objects.filter(case=case, user=setup, action='policy.configure', active=True).exists():
        from ._psl_demo_lines import operate
        operate(case, setup)
    return case


def rev(case):
    case.refresh_from_db()
    return case.revision


# -- the accounting and forecast nominees --------------------------------------------------------------------------------

def nominee_grants(log, setup):
    """Give the person each rule will name (the project's own worker) the permissions the rule's check reads."""
    from apps.identity import intake
    from ._psl_demo_complete import active_value, has_sources, template_value, worker_for, PRINCIPAL_FIELDS
    from apps.workflows.factory_definitions import DEFINITIONS
    added = 0
    for definition, actions in NOMINEE_ACTIONS.items():
        template = template_value(definition)
        if template is None or not any(template.get(field) is not None for field in PRINCIPAL_FIELDS):
            continue
        for case in demo_cases():
            if active_value(DEFINITIONS[definition]['component'], case) is not None or not has_sources(definition, case):
                continue
            worker = worker_for(setup_holds(setup, case))
            for action in actions:
                if not Grant.objects.filter(case=case, user=worker, action=action, active=True).exists():
                    intake.change_access(setup, case.pk, worker.pk, action, True, ACCESS_REASON)
                    added += 1
    log(f'finance nominees: {added} grants added')


# -- Lagoon's completion invoice ------------------------------------------------------------------------------------------

def lagoon_completion(log, setup):
    """Lagoon's go-live milestone is complete and its billing terms are in gross Naira with every stage amount set.

    A stage invoice is raised in gross Naira, so the contract's coverage is registered again on a gross basis (a new
    immutable version) and each billing rule is re-issued for it with the same figures plus the completion stage.
    """
    from apps.finance import billing
    from apps.finance.models import BillingCoverage
    from apps.pmo.models import Milestone
    from apps.pmo.services import complete_milestone
    from apps.policy.finance_drafts import draft_finance_policy
    from apps.policy.services import active_component, reference_values, transition
    from apps.workflows import services
    case = Case.objects.filter(tenant=TENANT, synthetic=True, title=LAGOON).first()
    old = BillingCoverage.objects.filter(case=case).order_by('-version', '-pk').first() if case else None
    if old is None or old.amount_basis == GROSS:
        return
    setup_holds(setup, case)
    kemi = users('kemi.adebayo@psl-demo.test')['kemi.adebayo@psl-demo.test']
    if not Milestone.objects.filter(case=case, name=GO_LIVE).exists():
        proof = add_evidence(setup, case.pk, 'completion',
                             'Go-live confirmed with the client (synthetic demo record, no real communication).',
                             'synthetic:psl-demo')
        complete_milestone(kemi, case.pk, GO_LIVE, proof.pk, rev(case))
        # Delivering the milestone to Finance is a bounded handful of jobs, never an open-ended wait.
        for _ in range(10):
            if not services.run_once(case_id=case.pk):
                break
    coverage_proof = add_evidence(setup, case.pk, 'billing_coverage',
                                  'Lagoon Health patient app contract coverage in gross Naira (synthetic demo record).',
                                  'synthetic:psl-demo')
    cover = billing.register_coverage(setup, case.pk, old.reference, old.customer, old.service, old.contract, old.currency,
                                      GROSS, old.from_period, old.to_period, old.completeness, coverage_proof.pk, rev(case))

    def current(component):
        return reference_values(active_component(component, case))

    def activate(component, content):
        owner = add_evidence(setup, case.pk, 'policy_decision',
                             'Demo billing terms: a 10,000,000 NGN contract in three gross stages. Synthetic, not PSL policy.',
                             'synthetic:psl-demo')
        config = draft_finance_policy(setup, case.pk, component, content, owner.pk, timezone.now())
        transition(setup, config.pk, 'validated')
        transition(setup, config.pk, 'active')

    activate('D12.contract_version_ref', dict(current('D12.contract_version_ref')[0], coverage_id=cover.pk))
    activate('D12.currency_amount_basis', dict(current('D12.currency_amount_basis')[0], coverage_id=cover.pk,
                                               amount_basis=GROSS, contract_value=CONTRACT_VALUE))
    activate('D12.stage_terms', [
        dict(row, coverage_id=cover.pk, amount=COMPLETION_AMOUNT if row['stage'] == 'completion' else row['amount'])
        for row in current('D12.stage_terms')])
    for stage in ('uat', 'completion'):
        component = f'D12.{stage}_billing_predicate_ref'
        activate(component, dict(current(component)[0], coverage_id=cover.pk))
    log(f'finance values: {LAGOON} gross billing terms, completion stage {COMPLETION_AMOUNT} NGN after {GO_LIVE}')


def lagoon_invoice_rules(log, setup):
    """Where Lagoon's completion invoice goes once drafted: the register recipient, the duplicate rule, the Finance review
    route and who is accountable for it (Ada owns the process; the set-up account resolves governance questions, as it
    holds the configuration permission a staff lead does not)."""
    from apps.identity import intake
    from apps.policy.factory_routing_validators import COMPONENT as RESPONSIBILITY, OWNERS
    from apps.policy.finance_drafts import draft_finance_policy
    from apps.policy.operator_drafts import draft_operator_policy
    from apps.policy.services import active_component, reference_values, resolve, transition
    case = Case.objects.filter(tenant=TENANT, synthetic=True, title=LAGOON).first()
    template = Case.objects.filter(tenant=TENANT, synthetic=True, title=INVOICE_PROJECT).first()
    recipient = get_user_model().objects.filter(username=RECIPIENT).first()
    ada = get_user_model().objects.filter(username='ada.okafor@psl-demo.test').first()
    if case is None or template is None or recipient is None or ada is None:
        return
    setup_holds(setup, case)
    matrix = reference_values(active_component('D05.decision_action_matrix', case))[0]
    steps = [('D08.adapter_contract_ref', lambda: dict(
                 reference_values(active_component('D08.adapter_contract_ref', template))[0], recipient_id=recipient.pk)),
             ('D08.duplicate_correction_rules',
              lambda: reference_values(active_component('D08.duplicate_correction_rules', template))[0]),
             ('D05.decision_action_matrix', lambda: dict(
                 matrix, finance=reference_values(active_component('D05.decision_action_matrix', template))[0]['finance'])),
             (RESPONSIBILITY, lambda: {**reference_values(active_component(RESPONSIBILITY, template))[0], **{
                 name: ada.pk for name in OWNERS}, 'governance_resolver_id': setup.pk})]
    owner = None
    for component, value in steps:
        if resolve(component, case).status == 'ACTIVE' and (component != 'D05.decision_action_matrix' or 'finance' in matrix):
            continue
        if component == 'D08.adapter_contract_ref' and not Grant.objects.filter(
                case=case, user=recipient, action='finance.invoice.receive', active=True).exists():
            intake.change_access(setup, case.pk, recipient.pk, 'finance.invoice.receive', True, ACCESS_REASON)
        owner = owner or add_evidence(
            setup, case.pk, 'policy_decision', 'Demo invoice route: drafted in gross Naira, reviewed by Finance, recorded in '
            'the invoice register. Synthetic, not PSL policy.', 'synthetic:psl-demo')
        draft = draft_operator_policy if component == RESPONSIBILITY else draft_finance_policy
        config = draft(setup, case.pk, component, value(), owner.pk, timezone.now())
        transition(setup, config.pk, 'validated')
        transition(setup, config.pk, 'active')
        log(f'finance values: {LAGOON} {component}')


# -- structured income-schedule evidence ----------------------------------------------------------------------------------

def income_schedule_evidence(log, setup):
    """Income detail the schedules line reads as it is: two rows that add up to the project's mapped revenue line."""
    from apps.finance.models import FinanceRun
    from apps.finance.rules import decimal, number
    from apps.policy.schedule_validators import INCOME
    from apps.policy.services import active_component, reference_values
    added = 0
    for case in demo_cases().filter(title__startswith='PSL Finance'):
        base = Evidence.objects.filter(case=case, kind='income_detail').order_by('pk').first()
        parent = FinanceRun.objects.filter(case=case, kind='mapping').order_by('-pk').first()
        if base is None or parent is None or Evidence.objects.filter(case=case, source=SCHEDULE_SOURCE).exists():
            continue
        setup_holds(setup, case)
        rule = reference_values(active_component(INCOME, case))[0]
        lines = [row for row in parent.result['rows'] if row['report_line'] == rule['report_line']]
        whole = sum((decimal(row['amount']) for row in lines), decimal('0'))
        first = (whole * decimal('0.6')).quantize(decimal('0.01'))
        row = {'relationship': 'disaggregation', 'unit': rule['target_unit'], 'evidence_id': base.pk,
               'source_accounts': sorted({line['account'] for line in lines}), 'duplicate_state': 'already_represented',
               'duplicate_resolution_evidence_id': None, 'adjustment_lines': []}
        detail = {key: rule[key] for key in ('entity', 'period', 'currency', 'report_line', 'source_unit', 'target_unit')}
        detail['rows'] = [dict(row, key='consulting-income', amount=number(first)),
                          dict(row, key='support-income', amount=number(whole - first))]
        add_evidence(setup, case.pk, 'income_detail', json.dumps(detail), SCHEDULE_SOURCE)
        added += 1
    log(f'finance values: {added} income schedule details (synthetic demo data)')


def finance_values(log):
    setup = get_user_model().objects.filter(username=SETUP).first()
    if setup is None:
        return
    # Each step is all or nothing, so a step that stops part-way leaves nothing half made for the next run.
    for step in (nominee_grants, lagoon_completion, lagoon_invoice_rules, income_schedule_evidence):
        with transaction.atomic():
            step(log, setup)
