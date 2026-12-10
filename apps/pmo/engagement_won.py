"""Carry exact submitted facts into a draft; native Planning decisions remain fresh."""
from django.core.exceptions import PermissionDenied,ValidationError
from django.db import transaction
from apps.core.models import Evidence,Audit
from apps.core.workbench import active
from apps.core.evidence_access import public_evidence
from apps.core.services import event
from apps.documents.contracts import digest
from apps.identity.services import require
from adapters.won_planning import PROTOCOL,checked,INPUTS
from . import engagement,planning
from .models import RFPDisposition,CommercialCase
from .rfp_outcomes import historical_submission,assert_public_submission_sources
from .rfp import public_terms_for
from .rfp_pricing import read as price,QUOTE


def read(actor,case):
    active(actor)
    for action in ['case.read','engagement.read','planning.read']:require(actor,case,action)
    capture=engagement.current_capture(case)
    if capture.data['route']!='A':return None
    # Check current reader authority before loading any proposal payload.
    require(actor,case,'rfp.read')
    for action in ['case.read','engagement.read','engagement.capture']:require(capture.actor,case,action)
    disposition=RFPDisposition.objects.select_related('rfp','outcome__submission__response__commercial').filter(
        pk=capture.data['rfp_disposition'],rfp__case=case,kind='route_a',outcome__result='won').first()
    if disposition is None:raise ValidationError('An actual same-project winning proposal is required.')
    submission=disposition.outcome.submission
    # A Won recorded directly on the Costing line's Bid outcome station has no submitted bid response to carry:
    # Planning inputs stay unknown (never zero) and are supplied by people.
    if submission is None:return None
    # Validate the current classification of all cited documents from metadata,
    # before historical verification loads its necessary response/plan-draft bodies.
    assert_public_submission_sources(case,submission)
    response=historical_submission(case,submission)
    expected={'response':response.pk,'submission':submission.pk,'outcome':disposition.outcome_id,'case':str(case.pk),
              'route':'A','baseline_imported':False,'sources':response.snapshot,'commercial_sources':response.commercial.sources}
    if disposition.snapshot!=expected:raise ValidationError('The winning proposal conversion and retained sources differ.')
    terms=public_terms_for(response,metadata_only=True)
    ids={'prd_id':response.commercial.sources['requirements'],'scope_id':response.commercial.sources['plan'],
         'engineering_estimate_id':response.snapshot['inputs']['Engineering']['evidence'],
         'security_estimate_id':response.snapshot['inputs']['Security']['evidence']}
    exact={*ids.values(),response.evidence_id,terms.pk}
    records={item['id']:item for item in public_evidence(Evidence.objects.filter(case=case,pk__in=exact)).values(
        'id','kind','source','version','sha256')}
    if set(records)!=exact:raise ValidationError('The supplied public proposal sources require domain review.')
    quote=price(terms,QUOTE)
    return checked({'format':PROTOCOL,'capture':capture.pk,'disposition':disposition.pk,'submission':submission.pk,
        'response':response.pk,'reference':disposition.rfp.reference,'response_number':response.number,
        'inputs':{key:records[pk] for key,pk in ids.items()},'response_source':records[response.evidence_id],
        'terms_source':records[terms.pk],'quoted_price':None if quote is None else {
            'amount':format(quote['amount'],'f'),'currency':quote['currency'],'basis':quote['basis']},
        'requirements':len(response.matrix),'addressed':sum(row['disposition']=='addressed' for row in response.matrix),
        'historical_authority_reused':False,'planning_approval_granted':False})


def projection(actor,case):
    try:
        for action in ['case.read','engagement.read','planning.read']:require(actor,case,action)
    except PermissionDenied:return None
    capture=engagement.latest(case,'capture')
    if capture is None or capture.data['route']!='A':return None
    try:return read(actor,case)
    except PermissionDenied:return {'held':True,'finding':'Winning-proposal sources need current proposal access.'}
    except ValidationError:return {'held':True,'finding':'Winning-proposal evidence needs source review before reuse.'}


def costing_sources(actor,case):
    """9 Dec 2026 (Line 5): Tola's draft of the Planning sources for a project won on the Costing line.

    The current costing proposal already pins one PRD (requirements), scope (plan) and the two owning-team estimates together, and
    each was confirmed by the PM at a Costing station. They are carried here as supplied references, with their agreement recorded
    as the exact costing proposal that pinned them. Nothing is approved and nothing unknown becomes a value: a source the proposal
    does not hold stays unknown, and the PM confirms or changes the draft in Planning. Returns None when there is no proposal.
    """
    from adapters.planning_packet import SOURCE_KINDS
    active(actor)
    for action in ['case.read','engagement.read','planning.read']:require(actor,case,action)
    capture=engagement.current_capture(case)
    if capture.data['route']!='A' or capture.data.get('rfp_disposition') is None:return None
    dossier=CommercialCase.objects.filter(case=case).select_related('current').first()
    revision=dossier.current if dossier else None
    if revision is None:return None
    keys={'prd_id':'requirements','scope_id':'plan','engineering_estimate_id':'engineering_estimate','security_estimate_id':'security_estimate'}
    ids={field:revision.sources.get(key) for field,key in keys.items()}
    if any(type(pk) is not int for pk in ids.values()):return None
    pinned={}
    for field,pk in ids.items():
        row=planning.proof(case,pk,SOURCE_KINDS[field],metadata_only=True)
        pinned[field]={'id':row.pk,'kind':row.kind,'version':row.version,'sha256':row.sha256}
    interpretation=planning.proof(case,revision.sources['costing'],('costing',),metadata_only=True)
    # Each estimate and the scope were pinned with the PRD in one costing proposal: that proposal is the declared agreement.
    rows=[{'key':field,'source_field':field,'source_id':pinned[field]['id'],
           'document_version':'Costing proposal '+str(revision.number),'target_prd_id':pinned['prd_id']['id'],
           'target_scope_id':pinned['scope_id']['id'],'evidence_id':interpretation.pk,'state':'current',
           'detail':'Pinned together with the PRD and scope in costing proposal '+str(revision.number)+'; not inferred from dates.',
           'resolution_id':None} for field in ['scope_id','engineering_estimate_id','security_estimate_id']]
    return {'format':'psl.costing-planning-sources/v1','capture':capture.pk,'disposition':capture.data['rfp_disposition'],
            'proposal':revision.number,'inputs':pinned,'interpretation':interpretation.pk,'correlations':rows,
            'historical_authority_reused':False,'planning_approval_granted':False}


@transaction.atomic
def adopt(actor,case_id,predecessor=None):
    case=planning.locked(actor,case_id,'coordinate')
    original=planning.latest(case,'packet')
    if (original.pk if original else None)!=predecessor:raise ValidationError('Planning inputs changed; review the current version first.')
    selected=read(actor,case)
    costing=None
    if selected is None:
        selected=costing=costing_sources(actor,case)
    if selected is None:raise ValidationError('Only a recorded winning proposal supplies these inputs.')
    if original:
        _,value=planning.packet(case,original.pk)
        payload=dict(value['payload'])
    else:
        from apps.workflows.factory_engagement import empty_planning_payload
        payload=empty_planning_payload()
    # These are supplied document references, not an accepted PRD or scope baseline.
    # Preserve human contacts/questions and require explicit reconciliation for conflicts.
    for field in INPUTS:
        supplied=selected['inputs'][field]['id']
        if payload[field] is not None and payload[field]!=supplied:
            raise ValidationError('Existing Planning sources differ from the winning proposal. Review the difference; no input was replaced.')
        payload[field]=supplied
    if costing:
        if not payload.get('source_correlations'):payload['source_correlations']=costing['correlations']
        payload['costing_backed']=True
    if original and payload==value['payload']:packet=original
    else:packet=planning.capture(actor,case.pk,payload,predecessor)
    if costing:
        from .planning_revision import draft
        draft(actor,case,packet)    # Tola splits the phases (a configured model's; else the rule's split is read when needed)
    marker={'packet':packet.pk,'capture':selected['capture'],'disposition':selected['disposition'],
            'manifest_sha256':digest(selected),'historical_authority_reused':False,'planning_approval_granted':False}
    if not Audit.objects.filter(case=case,actor=actor,action='planning.won_sources_adopted',data=marker).exists():
        event(actor,case,'planning.won_sources_adopted',**marker)
    return packet
