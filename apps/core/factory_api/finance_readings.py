"""Private Finance original, cited reading, human corrections and approval."""
from decimal import Decimal
from django.shortcuts import get_object_or_404
from apps.finance import document_review
from apps.finance.document_models import FinanceDocument
from adapters.finance_documents import MAX_ROWS
from .http import BOOLEAN, ID, TEXT, UUID, array, choice, endpoint, nullable, obj

STRING = {'type':'string'}
ROW = obj(dict(account=STRING, amount=STRING, unit=STRING, citation=STRING))
HEADER = obj(dict(entity=TEXT, period=TEXT, currency=TEXT, unit=TEXT, unit_evidence=TEXT, control_total=STRING,
                  control_unit=TEXT, no_total=BOOLEAN, note=STRING, checked=BOOLEAN))
DETAIL = obj(dict(id=ID, filename=TEXT, sha256=TEXT, status=TEXT, attempt=nullable(UUID), message=STRING,
                  entity=STRING, period=STRING, currency=STRING, unit=STRING, unit_evidence=STRING, printed_total=STRING,
                  printed_unit=STRING, printed_source=STRING, calculated_total=STRING,
                  source_reconciliation=choice('matches','difference','unconfirmed'), issues=array(STRING), rows=array(ROW),
                  reviewed_by=nullable(ID)))


def case_for(request, case_id):
    return get_object_or_404(document_review.workspaces(request.user),pk=case_id)


def detail(doc):
    data = doc.approved if doc.status == 'approved' else doc.draft
    calculated = (format(sum(Decimal(r['full_amount']) for r in data['rows']), 'f')
                  if doc.status == 'approved' else data.get('calculated_total',''))
    return dict(id=doc.pk,filename=doc.name,sha256=doc.sha256,status=doc.status,
                attempt=str(doc.attempt) if doc.attempt else None,message=doc.message,
                entity=data.get('entity',''),period=data.get('period',''),currency=data.get('currency',''),
                unit=data.get('unit',''),unit_evidence=data.get('unit_evidence',''),
                printed_total=data.get('control_total',''),printed_unit=data.get('control_unit','file'),
                printed_source=doc.draft.get('control_citation',''),calculated_total=calculated,
                source_reconciliation=doc.draft.get('reconciliation','unconfirmed'),
                issues=doc.draft.get('issues',[]),rows=[{key:row[key] for key in ROW['properties']} for row in data.get('rows',[])],
                reviewed_by=doc.reviewer_id)


@endpoint(method='POST', multipart=True, request=obj({'file':{'type':'string','format':'binary'}}),
          response=DETAIL, status=201, summary='Give a private Finance original to Chidi for a cited reading')
def upload(request, case_id):
    return detail(document_review.submit(request.user,case_for(request,case_id),request.FILES.get('file')))


@endpoint(method='GET',response=DETAIL,summary='Read the printed total, calculated amount and figures requiring Finance review')
def read(request, case_id, reading_id):
    return detail(get_object_or_404(FinanceDocument,case=case_for(request,case_id),pk=reading_id))


@endpoint(method='POST',request=obj(dict(attempt=UUID,header=HEADER,rows=array(ROW,limit=MAX_ROWS))),
          response=DETAIL,summary='Record the Finance reviewer’s corrections and approve the current reading')
def approve(request, case_id, reading_id, *, body):
    case = case_for(request,case_id)
    get_object_or_404(FinanceDocument,case=case,pk=reading_id)
    return detail(document_review.approve(request.user,case,reading_id,body['attempt'],body['header'],body['rows']))


@endpoint(method='POST',request=obj(dict(attempt=UUID,action=choice('return','retry'),reason=TEXT),optional=('reason',)),
          response=DETAIL,summary='Return a Finance reading or retry an interrupted reading')
def resolve(request,case_id,reading_id,*,body):
    case = case_for(request,case_id)
    doc = get_object_or_404(FinanceDocument,case=case,pk=reading_id)
    if body['action']=='return':
        document_review.return_file(request.user,case,doc.pk,body['attempt'],body.get('reason',''))
    else:
        document_review.retry(request.user,case,doc.pk,body['attempt'])
    doc.refresh_from_db()
    return detail(doc)


@endpoint(method='POST', request=obj(dict(entity=TEXT, basis=TEXT, completeness=choice('complete','partial','unknown'))),
          response=obj(dict(receipt_id=ID,status=TEXT)), summary='Hand the approved Finance figures to management accounts')
def handoff(request,case_id,reading_id,*,body):
    case = case_for(request,case_id)
    doc = get_object_or_404(FinanceDocument,case=case,pk=reading_id)
    result = document_review.handoff(request.user,case,doc.pk,body['entity'],body['basis'],body['completeness'])
    doc.refresh_from_db(fields=['receipt_id'])
    return {'receipt_id':doc.receipt_id,'status':result['status']}
