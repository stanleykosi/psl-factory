"""Shared contract for Finance reports, Chidi and the restricted executive view."""
from django.core.exceptions import ValidationError
from django.http import HttpResponse

from apps.agents.report_answers import reply
from apps.finance import reports, revenue, generation, report_inputs, preparation, report_ledger, report_register, ledger_sales, month_books, month_hub, report_gaps
from apps.core.read_observation import read_observation
from apps.core.services import event
from apps.finance.report_calculations import TITLES
from .http import Problem, BOOLEAN, ID, TEXT, UUID, DATETIME, array, choice, endpoint, nullable, obj

MAPPING_REVIEW = dict(mapping_id=ID, source_version=ID, review_fingerprint={**TEXT, 'pattern': '^[0-9a-f]{64}$'})
STR = {'type':'string'}
AMOUNT = nullable(STR)
KIND = choice(*TITLES)
DATE = {'type':'string','format':'date'}
MONTH = {'type':'string','pattern':r'^\d{4}-(0[1-9]|1[0-2])$'}
SPACE = obj(dict(id=UUID,name=TEXT,sample=BOOLEAN))
TITLE = dict(id=ID,kind=KIND,period=MONTH,version=ID,name=TEXT,state=TEXT,created=DATETIME,sha256=TEXT,provisional=BOOLEAN)
FIGURE = obj(dict(key=TEXT,label=STR,section=STR,amount=AMOUNT,basis=TEXT,source=TEXT,
                  trace=array(STR),gap=STR,support=STR,note=STR),optional=('note',))
MISSING_INPUT = obj(dict(key=TEXT,what=TEXT,instead=TEXT,who=TEXT))
CHECK = obj(dict(label=TEXT,difference=AMOUNT,passed=BOOLEAN,action=TEXT))
ACTION = obj(dict(action=TEXT,note=TEXT,at=DATETIME,key=STR,actor=ID))
STEP = obj(dict(step=choice('evidence','calculation'),records=array(TEXT)))
DETAIL = obj(dict(**TITLE,case_id=UUID,current=BOOLEAN,stale=BOOLEAN,figures=array(FIGURE),checks=array(CHECK),
                  sheets=array(TEXT),activity=AMOUNT,pending={'type':'integer'},allowed=array(TEXT),pin=TEXT,history=array(ACTION),
                  preparation_steps=array(STEP),not_in=array(MISSING_INPUT),hold=STR,behind=STR,approve_as=choice('provisional'),
                  no_postings=array(obj(dict(account=TEXT,months=TEXT))),month_notes=array(TEXT)),
             optional=('preparation_steps','not_in','hold','approve_as','provisional','no_postings','month_notes','behind'))
NOTE = {**TEXT,'maxLength':800}
ENTRY = obj(dict(id=ID,day=DATE,unit=TEXT,service=TEXT,reference=TEXT,customer=TEXT,quantity=TEXT,rate=AMOUNT,
                 amount=AMOUNT,evidence=TEXT,state=TEXT,reason=STR,can_review=BOOLEAN))
INPUT = obj(dict(day=DATE,unit=choice(*revenue.DRIVERS),service={**TEXT,'maxLength':60},
                 reference={**TEXT,'maxLength':100},customer={**TEXT,'maxLength':120},
                 evidence={**TEXT,'maxLength':400},quantity={**TEXT,'pattern':r'^[0-9]{1,16}(\.[0-9]{1,4})?$'},
                 rate=nullable({**TEXT,'pattern':r'^[0-9]{1,16}(\.[0-9]{1,6})?$'})))
DRIVER = obj(dict(unit=TEXT,services=array(TEXT)))
UNIT = obj(dict(unit=TEXT,total=AMOUNT,absent=array(TEXT)))
SALES = obj(dict(workspace=TEXT,version=ID,amount=AMOUNT,units=array(obj(dict(name=TEXT,amount=TEXT))),provisional=BOOLEAN),
            optional=('provisional',))
TRACKER = obj(dict(day=DATE,approved_sales=nullable(SALES),generated=AMOUNT,accepted=AMOUNT,issued=AMOUNT,verified=AMOUNT,
                   unpriced={'type':'integer'},units=array(UNIT),entries=array(ENTRY)))
XLSX = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
COUNT = {'type':'integer','minimum':0}
PREPARATION = obj(dict(state=choice('idle','queued','running','waiting','failed','draft','submitted','approved','returned'),
                       revision=COUNT,edition=nullable(ID),message=TEXT,priority=array(TEXT),refresh_books=BOOLEAN,
                       pressed=BOOLEAN),
                  optional=('refresh_books','pressed'))


@endpoint(response=PREPARATION,summary='Track Finance preparation without creating work')
def progress(request,case_id,period,kind):
    return preparation.check(request.user,case_id,period,kind)


CORRECTS = {'type':'string','pattern':'^[1-9][0-9]{0,18}$',
            'description':'Current approved edition ID. Include only when updating a signed report as Finance Lead.'}


@endpoint(method='POST',request=obj(dict(refresh_books=BOOLEAN,corrects=CORRECTS),
          optional=('refresh_books','corrects')),response=PREPARATION,
          summary='Prepare a report, refresh its books or start a corrected draft from changed evidence')
def coordinate(request,case_id,period,kind,*,body):
    return preparation.request_run(request.user,case_id,period,kind,refresh_books=body.get('refresh_books',False),
                                   corrects=body.get('corrects'))


PRIOR = {'type':'string','pattern':'^[0-9]+$'}
REQUIREMENT = obj(dict(source=choice(*report_inputs.SPECS),title=TEXT,help=TEXT,columns=array(TEXT),
                       prior=PRIOR,version=COUNT,count=COUNT,status=choice('missing','incomplete','received'),gaps=array(TEXT)))


LEDGER_SOURCE = choice('banks','control','costs','position')
SELECTION = obj(dict(ref={**TEXT,'pattern':'^[a-f0-9]{24}$'},code={**STR,'maxLength':40},unit={**STR,'maxLength':report_inputs.POOL_TOKEN_MAX}))
JOURNAL = obj(dict(entries=COUNT,debits=TEXT,credits=TEXT))
LEDGER_ROW = obj(dict(ref=TEXT,name=TEXT,number=STR,category=TEXT,opening=AMOUNT,closing=AMOUNT,
                      opening_basis=choice('','opening_not_listed'),opening_words=STR,
                      months=array(AMOUNT,limit=12),months_words=array(STR,limit=12),source=STR,options=array(TEXT),code=STR,unit=STR,
                      reused=BOOLEAN,template=nullable(ID),comparison=choice('','matches','different'),
                      journal=nullable(JOURNAL)))
SCHEDULE = obj(dict(source=LEDGER_SOURCE,title=TEXT,guidance=TEXT,accepted=BOOLEAN))
POSTED_SALE = obj(dict(title=TEXT,code=choice(*report_inputs.SALES),notes=ID,template=nullable(ID),
                       posted=AMOUNT,earned=AMOUNT,difference=AMOUNT))
SALE_REVIEW = obj(dict(count=COUNT,carried=COUNT,pin=TEXT,message=TEXT,accepted=BOOLEAN,
                       products=array(TEXT),units=array(TEXT)))
LEDGER_DETAIL = dict(sales_review=SALE_REVIEW,through=DATE,observed=DATETIME,reading=ID,pin=TEXT,complete=BOOLEAN,has_layout=BOOLEAN,
                     summaries=array(TEXT),rows=array(LEDGER_ROW,limit=1000),income_lines=array(POSTED_SALE,limit=6),
                     amounts=array(obj(dict(month=MONTH,sales=AMOUNT,profit=AMOUNT,note=STR),optional=('note',)),limit=12),
                     schedules=array(SCHEDULE),guidance=array(obj(dict(source=TEXT,message=TEXT))))
BOOKS = obj(dict(state=choice('pending','failed','ready'),message=TEXT,**LEDGER_DETAIL),optional=tuple(LEDGER_DETAIL))


@endpoint(method='POST',request=obj(dict(pin=TEXT,prior=PRIOR,source=LEDGER_SOURCE,note=NOTE,
          confirmed=BOOLEAN,selection=array(SELECTION,limit=1000),corrects=CORRECTS),optional=('corrects',)),
          response=obj(dict(id=ID,version=ID,sha256=TEXT)),status=201,
          summary='Confirm an exact company ledger schedule without changing the books')
def confirm_books(request,case_id,period,kind,*,body):
    batch = report_ledger.accept(request.user,case_id,period,kind,body)
    return dict(id=batch.pk,version=batch.version,sha256=batch.sha256)


@endpoint(method='POST',multipart=True,request=obj(dict(file={'type':'string','format':'binary'})),
          response=obj(dict(id=ID,sha256=TEXT)),status=201,
          summary='Read account positions from the April reference workbook without importing historical figures')
def reference_layout(request,case_id):
    from django.shortcuts import get_object_or_404
    case = get_object_or_404(revenue.finance_cases(request.user,True),pk=case_id)
    row = report_ledger.import_template(request.user,case,request.FILES['file'])
    return dict(id=row.pk,sha256=row.sha256)


SALES_REPORT = dict(kind=choice('accounts','units'),period=MONTH)


@endpoint(method='POST',request=obj(dict(pin=TEXT,descriptions=BOOLEAN)),path_parameters=SALES_REPORT,
          response={'type':'string','format':'binary'},media_type=XLSX,
          summary='Download a private sales review sheet with optional freshly checked journal descriptions')
def sales_sheet(request,case_id,period,kind,*,body):
    raw = ledger_sales.download(request.user,case_id,period,kind,body)
    result = HttpResponse(raw,content_type=XLSX)
    result['Content-Disposition'] = f'attachment; filename="sales-review-{period}.xlsx"'
    result['Cache-Control'] = 'private, no-store'
    return result


@endpoint(method='POST',multipart=True,path_parameters=SALES_REPORT,
          request=obj(dict(file={'type':'string','format':'binary'},pin=TEXT,prior=PRIOR,
                           note=NOTE,coverage={'type':'string','const':'all-postings-reviewed'},corrects=CORRECTS),
                       optional=('corrects',)),
          response=obj(dict(id=ID,version=ID,sha256=TEXT)),status=201,
          summary='Confirm a complete sales split against each exact posting as Finance Lead')
def sales_review(request,case_id,period,kind):
    batch = ledger_sales.accept(request.user,case_id,period,kind,request.FILES['file'],request.POST)
    return dict(id=batch.pk,version=batch.version,sha256=batch.sha256)


REGISTER_PIN = {**TEXT,'pattern':'^[a-f0-9]{64}$'}
REGISTER_ITEM = obj(dict(id=ID,number=TEXT,numbered=BOOLEAN,pin=REGISTER_PIN,customer=STR,project=STR,currency=TEXT,
                         amount=TEXT, date=DATE, due=nullable(DATE), state=choice('ready','linked','review','overlap')))


@endpoint(response=obj(dict(items=array(REGISTER_ITEM,limit=report_register.PAGE), before=nullable(ID),
                            prior=PRIOR, payments=PRIOR, linked=COUNT, can_confirm=BOOLEAN, confirmed=BOOLEAN)),
          query={'before':ID}, summary='Review issued invoices through the receivables cutoff as Finance Lead')
def register(request,case_id,period):
    return report_register.page(request.user,case_id,period,request.GET.get('before'))


@endpoint(method='POST',request=obj(dict(prior=PRIOR,payments=PRIOR,checked=BOOLEAN,all_recorded=BOOLEAN,
          items=array(obj(dict(id=ID,pin=REGISTER_PIN)),limit=report_register.PAGE))),
          response=obj(dict(version=ID,added=COUNT,confirmed=BOOLEAN)),status=201,
          summary='Link selected issued invoices and their verified allocations to the current receivables schedule')
def link_invoices(request,case_id,period,*,body):
    return report_register.attach(request.user,case_id,period,body)


@endpoint(response=obj(dict(pin=TEXT,inputs=array(REQUIREMENT),checks=array(CHECK),books=BOOKS,register=BOOLEAN,
                            corrects=CORRECTS), optional=('books','register','corrects')),
          summary='Find required input files, missing periods and unresolved checks before generation')
@read_observation
def readiness(request,case_id,period,kind):
    return generation.plan(request.user,case_id,period,kind)


@endpoint(method='POST',multipart=True,request=obj(dict(file={'type':'string','format':'binary'},
          source=choice(*(s for s in report_inputs.SPECS if s != 'posted')),prior=PRIOR,coverage=choice('complete-for-listed-periods'))),
          response=obj(dict(id=ID,version=ID,sha256=TEXT)),status=201,
          summary='Supply or replace one complete source extract for the reporting run')
def receive(request,case_id,period):
    batch = report_inputs.replace(request.user,case_id,period,request.POST['source'],
                                  request.FILES['file'],request.POST['prior'])
    return dict(id=batch.pk,version=batch.version,sha256=batch.sha256)


@endpoint(method='POST',request=obj(dict(pin=TEXT,prior=PRIOR)),response=DETAIL,status=201,
          summary='Generate a private Finance draft from the selected versions of raw inputs')
def generate(request,case_id,period,kind,*,body):
    return reports.read(request.user,generation.generate(request.user,case_id,period,kind,body))


@endpoint(method='POST',request=obj(dict(pin=TEXT)),response=PREPARATION,
          summary='As Finance Lead, ask for the management accounts or unit draft from the books shown, prepared in the background')
def draft_with_books(request,case_id,period,kind,*,body):
    return report_gaps.press(request.user,case_id,period,kind,body['pin'])


def scopes(cases):
    return [dict(id=str(c.pk),name=c.title,sample=c.synthetic) for c in cases.order_by('title','pk')[:200]]


@endpoint(response=obj(dict(more=BOOLEAN,items=array(obj(dict(edition=ID,case_id=UUID,title=TEXT,period=MONTH,
          version=ID,state=choice('draft','submitted','returned'),workspace=TEXT,sample=BOOLEAN)),limit=50))),
          summary='Find current Finance drafts, returns and pending Lead reviews for My work')
@read_observation
def inbox(request):
    return reports.inbox(request.user)


def finance_scopes(cases):
    """The Finance workspaces, the organisation's own first (the page opens on it, 18 Dec 2026), each under a name no other one shares."""
    from collections import Counter
    from apps.pmo.rfp_models import RFPCase
    from apps.policy.organisation_rules import current_set
    rows = list(cases.order_by('title','pk')[:200])
    homes = {getattr(current_set(tenant,synthetic),'home_id',None) for tenant,synthetic in {(c.tenant,c.synthetic) for c in rows}}
    rows.sort(key=lambda c: c.pk not in homes)
    shared = {title for title,n in Counter(c.title for c in rows).items() if n > 1}
    # two projects can share a name: the bid's reference tells them apart, else the day the workspace was opened
    bids = dict(RFPCase.objects.filter(case__in=[c for c in rows if c.title in shared]).values_list('case_id','reference')) if shared else {}
    def name(c):
        if c.title not in shared:
            return c.title
        detail = bids.get(c.pk) or f'opened {c.created_at.day} {c.created_at:%b %Y}'
        return f'{c.title} · {detail}'
    named = [dict(id=str(c.pk),name=name(c),sample=c.synthetic) for c in rows]
    counts = Counter(r['name'] for r in named)
    seen = Counter()
    for row in named:
        if counts[row['name']] > 1:
            seen[row['name']] += 1
            row['name'] = f'{row["name"]} ({seen[row["name"]]})'
    return named


@endpoint(response=obj(dict(finance=array(SPACE),tracking=array(SPACE),drivers=array(DRIVER),company=SPACE),optional=('company',)),
          summary='Find authorised Finance workspaces and executive revenue scopes')
def options(request):
    from apps.core.read_observation import observation_scope
    with observation_scope():
        info = dict(finance=finance_scopes(revenue.finance_cases(request.user)),tracking=scopes(revenue.tracker_cases(request.user)),
                    drivers=[dict(unit=k,services=v) for k,v in revenue.DRIVERS.items()])
        home = report_ledger.company_home(request.user)
        if home:
            info['company'] = dict(id=str(home.pk),name=home.title,sample=home.synthetic)
            if not any(r['id']==str(home.pk) for r in info['finance']):
                info['finance'].insert(0,info['company'])
        return info


PENDING = obj(dict(kind=KIND,state=choice('queued','running','waiting','failed'),revision=COUNT))
HUB_KEY = choice(*month_hub.INPUTS,*month_hub.REPORTS)
HUB_STATE = choice(*month_hub.STATES)
HUB_TONE = choice('positive','danger','warning','info','neutral')
HUB_PERSON = nullable(obj(dict(by=nullable(TEXT),prepared_by=nullable(TEXT),at=DATETIME)))
HUB_ACTION = nullable(obj(dict(kind=choice('open','start','remind','review','setup','where','report','pick','upload','prepare','confirm','redraw','draft','read'),label=TEXT,url=nullable(TEXT),
                               enabled=BOOLEAN,why=nullable(TEXT),report=nullable({'type':'integer','minimum':0}))))
HUB_NEED = nullable(obj(dict(title=TEXT,text=TEXT,items=array(obj(dict(state=choice('missing','confirm','finance','have'),title=TEXT,text=TEXT,url=TEXT),optional=('url',))),
                             where=nullable(obj(dict(label=TEXT,url=TEXT))),
                             stations=array(obj(dict(label=TEXT,role=TEXT,status=choice('current','todo')))),
                             choices=array(obj(dict(ref=TEXT,title=TEXT,at=DATETIME,by=TEXT))),
                             upload=nullable(obj(dict(label=TEXT,accept=array(TEXT)))),
                             mapping=nullable(obj(dict(**MAPPING_REVIEW,rows=array(obj(dict(account=TEXT,line=nullable(TEXT),unit=nullable(TEXT))),limit=60),total=COUNT,unmapped=COUNT,
                             absent=array(obj(dict(account=TEXT,why=TEXT)),limit=30),absent_total=COUNT)))),
                             optional=('mapping',)))
HUB_REVIEW = nullable(obj(dict(preparer=nullable(TEXT),prepared_at=DATETIME,you_prepared=BOOLEAN,reviewers=array(TEXT),
                               can_review=BOOLEAN,message=TEXT,reviewer_names=array(TEXT))))
HUB_READING = nullable(obj(dict(file=TEXT,read=COUNT,unread=array(obj(dict(row=ID,text=TEXT,reason=TEXT)),limit=100))))
HUB_ITEM = obj(dict(key=HUB_KEY,kind=choice('input','report'),title=TEXT,state=HUB_STATE,state_label=TEXT,tone=HUB_TONE,text=STR,
                    work_id=nullable(ID),station=nullable(obj(dict(index=ID,count=ID,name=TEXT))),finished=HUB_PERSON,
                    ask=nullable(obj(dict(name=nullable(TEXT),role=TEXT,also=array(TEXT),asked=nullable(obj(dict(by=nullable(TEXT),at=DATETIME)))))),
                    needs=HUB_NEED,review=HUB_REVIEW,progress=nullable(obj(dict(ready=COUNT,total=COUNT))),why=nullable(TEXT),
                    action=HUB_ACTION,holds=array(TEXT),start=nullable(obj(dict(where=TEXT))),edition=nullable(ID),
                    reading=HUB_READING,
                    register=nullable(obj(dict(accept=array(TEXT),added=nullable(TEXT),source=nullable(TEXT),
                                               choices=array(obj(dict(ref=TEXT,title=TEXT,at=DATETIME,by=TEXT,reading=HUB_READING)))))),
                    also=nullable(obj(dict(label=TEXT,url=TEXT))),
                    missing=array(MISSING_INPUT),from_books=array(TEXT),pin=nullable(TEXT)),
              optional=('missing','from_books','pin','register','also'))
HUB_BOOKS = nullable(obj(dict(state=choice('none','failed','ready'),provider=TEXT,company=TEXT,message=STR,checked_at=DATETIME,through=DATE,
                              accounts=nullable(COUNT),entries=nullable(COUNT),complete=BOOLEAN,can_read=BOOLEAN),
                         optional=('checked_at','through','accounts','entries','complete','can_read')))
HUB = obj(dict(books=HUB_BOOKS,changes=array(obj(dict(who=TEXT,what=TEXT,at=DATETIME)),limit=month_hub.CHANGES),headline=nullable(obj(dict(tone=HUB_TONE,label=TEXT))),inputs=array(HUB_ITEM,limit=4),
               reports=array(HUB_ITEM,limit=4),ready=obj(dict(inputs=COUNT,reports=COUNT)),setting=TEXT))


@endpoint(response=obj(dict(reports=array(obj(TITLE,optional=('provisional',))),recent=array(obj(TITLE,optional=('provisional',))),checks=array(CHECK),activity=array(ENTRY),
                            preparations=array(PENDING,limit=4),hub=HUB),optional=('preparations',)),
          summary='Read report versions, active preparation states, the Finance line inputs and revenue inputs for a month')
def month(request,case_id,period):
    from apps.core.read_observation import observation_scope
    with observation_scope():
        return reports.board(request.user,case_id,period)


HUB_PATH = dict(period=MONTH,key=HUB_KEY)


@endpoint(method='POST',request=obj(dict(source=TEXT),optional=('source',)),path_parameters=HUB_PATH,
          response=obj(dict(work_id=ID,url=TEXT,created=BOOLEAN)),
          summary='Open the Finance line work for a month, or start it from that month’s own source record (the one chosen, or the only match)')
def hub_start(request,case_id,period,key,*,body):
    work,created = month_hub.start(request.user,case_id,period,key,body.get('source'))
    return dict(work_id=work.pk,url=f'/work/{work.pk}',created=created)


@endpoint(method='POST',multipart=True,path_parameters=HUB_PATH,request=obj(dict(file={'type':'string','format':'binary'})),
          response=obj(dict(source=TEXT,unread=COUNT)),status=201,
          summary='Add the missing source record for a month (ledger reading, fixed asset register or income detail) through the line’s own services')
def hub_source(request,case_id,period,key):
    source = month_hub.upload(request.user,case_id,period,key,request.FILES['file'])
    return dict(source=source,unread=month_hub.unread(request.user,case_id,source))


@endpoint(method='POST',request=obj({}),path_parameters=HUB_PATH,response=obj(dict(prepared=array(TEXT))),
          summary='Chidi makes a monthly input’s starting records from the month’s stored QuickBooks read (nothing is read again or written to QuickBooks)')
def hub_prepare(request,case_id,period,key,*,body):
    return dict(prepared=month_hub.prepare(request.user,case_id,period,key))


@endpoint(method='POST',request=obj({}),path_parameters=HUB_PATH,response=obj(dict(drawn=BOOLEAN)),status=201,
          summary='Draw the month’s account mapping again where a finance rule now gives other rows, keeping the old draft. Nothing is confirmed')
def hub_redraw(request,case_id,period,key,*,body):
    return dict(drawn=month_hub.redraw(request.user,case_id,period,key))


@endpoint(method='POST',request=obj(MAPPING_REVIEW),path_parameters=HUB_PATH,response=obj(dict(mapping_id=ID)),
          summary='Finance confirms the account mapping Chidi drafted for the month, through the mapping service’s own source review')
def hub_confirm(request,case_id,period,key,*,body):
    try:
        result = month_hub.confirm(request.user, case_id, period, key, body)
    except month_books.MappingChanged:
        raise Problem(409, 'mapping_changed', 'The account mapping changed. Review the latest mapping before confirming.') from None
    return dict(mapping_id=result.pk)


@endpoint(method='POST',request=obj({}),path_parameters=HUB_PATH,response=obj(dict(sent=array(TEXT))),
          summary='Send an in-app reminder to the people who can act on a monthly input (HR for payroll, a reviewer for a review)')
def hub_remind(request,case_id,period,key,*,body):
    return dict(sent=month_hub.remind(request.user,case_id,period,key))


@endpoint(method='POST',multipart=True,request=obj(dict(file={'type':'string','format':'binary'},
          kind=KIND,prior={'type':'string','pattern':'^[0-9]+$'})),response=DETAIL,status=201,
          summary='Read the selected Excel layout and prepare a private, versioned Finance draft')
def prepare(request,case_id,period):
    row = reports.upload(request.user,case_id,request.FILES['file'],period,request.POST['kind'],request.POST['prior'])
    return reports.read(request.user,row)


@endpoint(response=DETAIL,summary='Trace reported amounts to source cells, calculations and unresolved evidence')
@read_observation
def report(request,case_id,edition_id):
    row = reports.source(request.user,case_id,edition_id)
    result = reports.read(request.user,row)
    steps = preparation.checked_steps(row)
    if steps:
        result['preparation_steps'] = steps
    return result


@endpoint(method='POST',request=obj(dict(action=choice('support','submitted','approved','returned'),
          note=NOTE,pin=TEXT,key=TEXT),optional=('key',)),response=DETAIL,
          summary='Attach a reference, submit, return or approve this Finance edition as Finance Lead')
def review(request,case_id,edition_id,*,body):
    return reports.act(request.user,case_id,edition_id,body)


@endpoint(method='POST',request=obj(dict(question=NOTE,key=TEXT),optional=('key',)),
          response=obj(dict(answer=TEXT)),summary='Ask Chidi for a cited explanation of one report or figure')
def explain(request,case_id,edition_id,*,body):
    view = reports.read(request.user,reports.source(request.user,case_id,edition_id))
    answer = reply(view,body['question'],body.get('key',''))
    event(request.user,reports.source(request.user,case_id,edition_id).case,'finance.report_explained',
          edition=edition_id,pin=view['pin'],figure=body.get('key',''))
    return {'answer':answer}


@endpoint(response={'type':'string','format':'binary'},media_type=XLSX,summary='Download a private Finance snapshot in the supplied workbook layout')
def export(request,case_id,edition_id):
    from apps.finance.report_export import snapshot
    row = reports.source(request.user,case_id,edition_id)
    view = reports.read(request.user,row)
    try:
        data = snapshot(row,view)
    except OSError as exc:
        raise ValidationError('Private file storage is unavailable. Retry this version.') from exc
    response = HttpResponse(data,content_type=XLSX)
    event(request.user,row.case,'finance.report_exported',edition=row.pk,pin=view['pin'],state=view['state'])
    response['Content-Disposition'] = f'attachment; filename="{row.kind}-{row.period}-v{row.version}-{view["state"]}{"-provisional" if view.get("provisional") else ""}.xlsx"'
    return response


@endpoint(method='POST',request=INPUT,response=ENTRY,status=201,summary='Log chargeable activity with its pricing evidence')
def capture(request,case_id,*,body):
    return revenue.capture(request.user,case_id,body)


@endpoint(method='POST',request=obj(dict(accept=BOOLEAN,reason=NOTE)),response=ENTRY,
          summary='Accept or return a service calculation as Finance Lead')
def decide(request,case_id,entry_id,*,body):
    return revenue.decide(request.user,case_id,entry_id,body)


@endpoint(response=TRACKER,summary='Read dated activity, invoice issues and cash confirmations as CEO or Admin')
def tracker(request,case_id,day):
    return revenue.tracker(request.user,case_id,day)
