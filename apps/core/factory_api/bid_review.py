"""Native decisions before a submission pack exists."""
from apps.core.evidence_access import public_evidence
from apps.core.read_observation import read_observation
from apps.identity.services import require
from apps.pmo import bid_negotiation as prices
from apps.workflows import factory_rfp as factory
from apps.workflows.factory_rfp_views import decision_options
from apps.workflows import factory_rfp_submission_pack as pack_service
from .commands import require_line
from .http import ID, TEXT, array, choice, endpoint, nullable, obj
from .reviews import VERSIONS, VERDICT
from .work import WORK_RESULT, result

STEP = choice('set_quote','request', 'counter', 'accept', 'apply', 'return')
ARG = {**VERSIONS, 'previous': nullable(ID), 'reason': {**TEXT, 'maxLength': 2000}}
PRICE = {'mode': choice('percentage', 'amount'), 'value': {**TEXT, 'maxLength': 64}}
DECISION = obj({'kind': choice('response', 'commercial','document'), 'target': ID, 'role': TEXT,
                'title': TEXT, 'verdicts': array(VERDICT)})


@endpoint(response=obj({**VERSIONS, 'number': nullable(ID), 'response': {'type':'string'},
    'requirements': array(obj({'key': TEXT, 'response': TEXT, 'disposition': TEXT})),
    'decisions': array(DECISION), 'proof_id': nullable(ID), 'proofs': array(obj({'id': ID, 'kind': TEXT})),
    'pack_response_id': nullable(ID), 'pack_id': nullable(ID),
    'pack_values':nullable(obj({'cover_note':{'type':'string'},'file_extension':{'type':'string'},'file_count':nullable(ID),
        'file_size_rule':{'type':'string'},'file_size_bytes':nullable(ID)})),
    'document_preview':array(obj({'heading':TEXT,'text':{'type':'string'}})),
    'original': nullable(TEXT), 'terms': {'type':'string'}, 'price_actions': array(STEP),
    'last': nullable(obj({'id': ID, 'step': TEXT, 'after': TEXT, 'reason': TEXT}))}),
    summary='Read the current bid wording, native reviews and price discussion')
@read_observation
def detail(request, work_id):
    actor = request.user
    work = require_line(actor, work_id, factory.DEFINITION)
    require(actor, work.case, 'rfp.read')
    row = factory.response_for(work)
    document = factory.review_document(work)
    decisions, _ = decision_options(actor, work, row, document, None)
    pack = pack_service.panel(actor, work, row, document=document)
    saved_pack = pack.get('submission_pack')
    last = prices.latest(work)
    quoted = prices.quote(work)
    actions = prices.permissions(actor, work, last) if row and quoted and quoted['currency'] == 'NGN' and prices.available(work) else []
    if not quoted and prices.available(work) and 'request' in prices.permissions(actor, work, last):
        actions = ['set_quote']
    proofs = public_evidence(work.case.evidence.all()).order_by('-pk').values('id','kind')[:50]
    return {'expected_revision': work.revision, 'case_revision': work.case.revision,
            'number': row.number if row else None, 'response': row.evidence.body if row else '',
            'requirements': [{k: item[k] for k in ('key','response','disposition')} for item in (row.matrix if row else [])],
            'decisions': decisions, 'proof_id': row.evidence_id if row else None,
            'pack_response_id': row.pk if pack.get('submission_pack_form') is not None else None,
            'pack_id': getattr(saved_pack,'pk',None),
            'pack_values':{k:getattr(saved_pack,k) for k in pack_service.packs.FIELDS} if saved_pack else None,
            'document_preview':[{'heading':s['heading'],'text':s['text']} for s in document.payload['sections']]
                if document and any(d['kind']=='document' for d in decisions) else [],
            'proofs': list(proofs) if 'request' in actions else [],
            'original': format(quoted['amount'],'f') if quoted and quoted['currency']=='NGN' else None,
            'terms': quoted['terms'] if quoted else '', 'price_actions': actions,
            'last': {'id': last.pk, **{k:last.data[k] for k in ('step','after','reason')}} if last else None}


@endpoint(method='POST', request={'oneOf': [
    obj({**ARG, 'action': {'const':'set_quote'}, 'value':PRICE['value'], 'basis':{**TEXT,'pattern':'^[a-z][a-z0-9_]{0,79}$'}, 'terms':{**TEXT,'maxLength':4000}}),
    obj({**ARG, 'action': {'const':'request'}, **PRICE, 'proof_id': ID}),
    obj({**ARG, 'action': {'const':'counter'}, **PRICE}),
    obj({**ARG, 'action': choice('accept','return')}),
    obj({**ARG, 'action': {'const':'apply'}, 'terms': {**TEXT,'maxLength':4000}})]},
    response=WORK_RESULT, summary='Request, counter, return or apply a discount on the client bid')
def change(request, work_id, *, body):
    work = require_line(request.user, work_id, factory.DEFINITION)
    return result(prices.change(request.user, work.pk, body))
