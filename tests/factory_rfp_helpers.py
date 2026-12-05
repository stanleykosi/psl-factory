"""Synthetic RFP factory setup through native policy, intake and human services."""
import json
from pathlib import Path
from django.utils import timezone
from apps.policy.operator_drafts import draft_operator_policy
from apps.policy.services import transition
from apps.workflows import factory, factory_rfp
from apps.documents.controlled import review_version
from apps.pmo import rfp, commercial
from tests import test_rfp as native
from tests.helpers import rev


def configured(reference='RFP-001', *, portal=False, context=None, include_security=True):
    actor,case,evidence,template,route=native.fixture(reference=reference,portal=portal,context=context,
                                                     include_security=include_security)
    value=json.loads(Path('fixtures/factory-rfp.json').read_text())
    value.pop('classification')
    value.update(executor_id=actor.pk,template_id=template.pk,route_key=route['key'])
    profile=draft_operator_policy(actor,case.pk,'OPS.factory_rfp_execution',value,evidence['policy_decision'].pk,timezone.now())
    transition(actor,profile.pk,'validated');transition(actor,profile.pk,'active')
    payload={'response_evidence':evidence['rfp_response'].pk,'public_terms':evidence['rfp_commercial_terms'].pk,
        'sources':{kind:evidence[kind].pk for kind in ['requirements','plan','costing']},
        'matrix':[{'key':'R1','evidence_id':evidence['requirements'].pk,'response':'Cited coverage','disposition':'addressed'}],
        'lessons':evidence['rfp_lessons'].pk}
    return {'actor':actor,'case':case,'evidence':evidence,'template':template,'route':route,'profile':profile,'value':value,'payload':payload}


def admit_bid_reviewer(data):
    from apps.policy.services import active_component, register_reference
    from tests.helpers import activate, admit_department
    pm, case, proof = data['actor'], data['case'], data['evidence']['policy_decision']
    lead, _ = admit_department(pm, case, 'pmo-lead')
    refs = active_component('D05.role_principal_assignments', case).envelope['value']
    ref = register_reference(pm, case.pk, 'test:bid-lead', 'schema:psl/role-assignment/v1',
                             {'role':'PMO Lead','user_id':lead.pk}, proof.pk)
    activate(pm, case, 'D05.role_principal_assignments', [r for r in refs if r != 'expanded:PMO Lead'] + [ref.ref], proof)
    rfp.assign(pm, case.pk, pm, 'CEO', proof.pk, 'Confirm accountable PM', rev(case))
    return lead


def start(data,key='RFP-FACTORY-1',payload=None):
    return factory_rfp.start(data['actor'],data['case'].pk,key,payload if payload is not None else data['payload'],
        'Synthetic bid response',rev(data['case']))


def response_review(data,work):
    response=factory_rfp.response_for(work)
    assert response is not None, work.finding
    for role in reversed(rfp.REVIEW_ROLES):
        rfp.review(data['actor'],data['case'].pk,response.pk,role,'approve',data['evidence']['policy_decision'].pk,
            'Actual synthetic review of exact response',rev(data['case']))
    return response


def costing_review(data,response):
    for role in commercial.RFP_ROLES:
        commercial.decide_proposal(data['actor'],data['case'].pk,response.commercial_id,role,'approve',
            'Actual synthetic ordered costing review',rev(data['case']))


def reviewed_document(data,work):
    factory.run_until_wait(work.pk);work.refresh_from_db()
    response=response_review(data,work);costing_review(data,response)
    factory.run_until_wait(work.pk);work.refresh_from_db()
    document=factory_rfp.document_for(work,data['value'])
    assert document is not None,work.finding
    review_version(data['actor'],data['case'].pk,document.pk,'approve','Exact client response reviewed',rev(data['case']))
    return response,document


def final_costing_wait(reference='SAMPLE-FINAL-COSTING', *, context=None, adjustable=False):
    from apps.pmo import costing
    from tests import costing_helpers

    data = configured(reference, context=context)
    actor, case, evidence = data['actor'], data['case'], data['evidence']
    calculator = costing_helpers.fixture(context=(actor, case), sources=evidence, adjustable=adjustable)
    rfp.assign(actor, case.pk, actor, 'CEO', evidence['policy_decision'].pk,
               'Renewed sample assignment under the combined review roles.', rev(case))
    run = costing_helpers.run(calculator, key='sample-bid-calculation')
    bound = costing.bind(actor, case.pk, run.pk, rev(case))
    data['payload']['sources']['costing'] = bound.costing_id
    work = start(data, key='SAMPLE-FINAL-COSTING')
    factory.run_until_wait(work.pk)
    response = response_review(data, work)
    for role in ('PM', 'Head of PMO', 'Finance'):
        commercial.decide_proposal(actor, case.pk, response.commercial_id, role, 'approve',
                                   'Reviewed the exact synthetic proposal and calculation.', rev(case))
    work.refresh_from_db()
    return work, response, run


def configure_sample_adjustment(actor, case, run):
    from apps.policy.bid_adjustment_validators import COMPONENT

    proof = case.evidence.filter(kind='policy_decision').order_by('pk').first()
    policy = draft_operator_policy(actor, case.pk, COMPONENT, {'rule_id': run.rule_id, 'targets': [
        {'input_key': 'adjustment', 'label': 'Project adjustment', 'max_absolute_value': '7.00'},
    ]}, proof.pk, timezone.now())
    transition(actor, policy.pk, 'validated')
    transition(actor, policy.pk, 'active')
    return policy
