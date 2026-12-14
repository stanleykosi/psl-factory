"""Shared contract for Finance reports, Chidi and the restricted executive view."""
from django.core.exceptions import ValidationError
from django.http import HttpResponse

from apps.agents.report_answers import reply
from apps.finance import reports, revenue, generation, report_inputs, preparation
from apps.core.services import event
from apps.finance.report_calculations import TITLES
from .http import BOOLEAN, ID, TEXT, UUID, DATETIME, array, choice, endpoint, nullable, obj

STR = {'type':'string'}
AMOUNT = nullable(STR)
KIND = choice(*TITLES)
DATE = {'type':'string','format':'date'}
MONTH = {'type':'string','pattern':r'^\d{4}-(0[1-9]|1[0-2])$'}
SPACE = obj(dict(id=UUID,name=TEXT,sample=BOOLEAN))
TITLE = dict(id=ID,kind=KIND,period=MONTH,version=ID,name=TEXT,state=TEXT,created=DATETIME,sha256=TEXT)
FIGURE = obj(dict(key=TEXT,label=STR,section=STR,amount=AMOUNT,basis=TEXT,source=TEXT,
                  trace=array(STR),gap=STR,support=STR))
CHECK = obj(dict(label=TEXT,difference=AMOUNT,passed=BOOLEAN,action=TEXT))
ACTION = obj(dict(action=TEXT,note=TEXT,at=DATETIME,key=STR,actor=ID))
STEP = obj(dict(step=choice('evidence','calculation'),records=array(TEXT)))
DETAIL = obj(dict(**TITLE,case_id=UUID,current=BOOLEAN,stale=BOOLEAN,figures=array(FIGURE),checks=array(CHECK),
                  sheets=array(TEXT),activity=AMOUNT,pending={'type':'integer'},allowed=array(TEXT),pin=TEXT,history=array(ACTION),
                  preparation_steps=array(STEP)),optional=('preparation_steps',))
NOTE = {**TEXT,'maxLength':800}
ENTRY = obj(dict(id=ID,day=DATE,unit=TEXT,service=TEXT,reference=TEXT,customer=TEXT,quantity=TEXT,rate=AMOUNT,
                 amount=AMOUNT,evidence=TEXT,state=TEXT,reason=STR,can_review=BOOLEAN))
INPUT = obj(dict(day=DATE,unit=choice(*revenue.DRIVERS),service={**TEXT,'maxLength':60},
                 reference={**TEXT,'maxLength':100},customer={**TEXT,'maxLength':120},
                 evidence={**TEXT,'maxLength':400},quantity={**TEXT,'pattern':r'^[0-9]{1,16}(\.[0-9]{1,4})?$'},
                 rate=nullable({**TEXT,'pattern':r'^[0-9]{1,16}(\.[0-9]{1,6})?$'})))
DRIVER = obj(dict(unit=TEXT,services=array(TEXT)))
UNIT = obj(dict(unit=TEXT,total=AMOUNT,absent=array(TEXT)))
SALES = obj(dict(workspace=TEXT,version=ID,amount=AMOUNT,units=array(obj(dict(name=TEXT,amount=TEXT)))))
TRACKER = obj(dict(day=DATE,approved_sales=nullable(SALES),generated=AMOUNT,accepted=AMOUNT,issued=AMOUNT,verified=AMOUNT,
                   unpriced={'type':'integer'},units=array(UNIT),entries=array(ENTRY)))
XLSX = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
COUNT = {'type':'integer','minimum':0}
PREPARATION = obj(dict(state=choice('idle','queued','running','waiting','failed','draft','submitted','approved','returned'),
                       revision=COUNT,edition=nullable(ID),message=TEXT,priority=array(TEXT)))


@endpoint(response=PREPARATION,summary='Track Finance preparation without creating work')
def progress(request,case_id,period,kind):
    return preparation.check(request.user,case_id,period,kind)


@endpoint(method='POST',request=obj({}),response=PREPARATION,
          summary='Prepare a report once and resume on new evidence or open the current review')
def coordinate(request,case_id,period,kind,*,body):
    return preparation.request_run(request.user,case_id,period,kind)


PRIOR = {'type':'string','pattern':'^[0-9]+$'}
REQUIREMENT = obj(dict(source=choice(*report_inputs.SPECS),title=TEXT,help=TEXT,columns=array(TEXT),
                       prior=PRIOR,version=COUNT,count=COUNT,status=choice('missing','incomplete','received'),gaps=array(TEXT)))


@endpoint(response=obj(dict(pin=TEXT,inputs=array(REQUIREMENT),checks=array(CHECK))),
          summary='Find required input files, missing periods and unresolved checks before generation')
def readiness(request,case_id,period,kind):
    return generation.plan(request.user,case_id,period,kind)


@endpoint(method='POST',multipart=True,request=obj(dict(file={'type':'string','format':'binary'},
          source=choice(*report_inputs.SPECS),prior=PRIOR,coverage=choice('complete-for-listed-periods'))),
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


def scopes(cases):
    return [dict(id=str(c.pk),name=c.title,sample=c.synthetic) for c in cases.order_by('title','pk')[:200]]


@endpoint(response=obj(dict(more=BOOLEAN,items=array(obj(dict(edition=ID,case_id=UUID,title=TEXT,period=MONTH,
          version=ID,state=choice('draft','submitted','returned'),workspace=TEXT,sample=BOOLEAN)),limit=50))),
          summary='Find current Finance drafts, returns and pending Lead reviews for My work')
def inbox(request):
    return reports.inbox(request.user)


@endpoint(response=obj(dict(finance=array(SPACE),tracking=array(SPACE),drivers=array(DRIVER))),
          summary='Find authorised Finance workspaces and executive revenue scopes')
def options(request):
    return dict(finance=scopes(revenue.finance_cases(request.user)),tracking=scopes(revenue.tracker_cases(request.user)),
                drivers=[dict(unit=k,services=v) for k,v in revenue.DRIVERS.items()])


PENDING = obj(dict(kind=KIND,state=choice('queued','running','waiting','failed'),revision=COUNT))


@endpoint(response=obj(dict(reports=array(obj(TITLE)),recent=array(obj(TITLE)),checks=array(CHECK),activity=array(ENTRY),
                            preparations=array(PENDING,limit=4)),optional=('preparations',)),
          summary='Read report versions, active preparation states and revenue inputs for a month')
def month(request,case_id,period):
    return reports.board(request.user,case_id,period)


@endpoint(method='POST',multipart=True,request=obj(dict(file={'type':'string','format':'binary'},
          kind=KIND,prior={'type':'string','pattern':'^[0-9]+$'})),response=DETAIL,status=201,
          summary='Read the selected Excel layout and prepare a private, versioned Finance draft')
def prepare(request,case_id,period):
    row = reports.upload(request.user,case_id,request.FILES['file'],period,request.POST['kind'],request.POST['prior'])
    return reports.read(request.user,row)


@endpoint(response=DETAIL,summary='Trace reported amounts to source cells, calculations and unresolved evidence')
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
    response['Content-Disposition'] = f'attachment; filename="{row.kind}-{row.period}-v{row.version}-{view["state"]}.xlsx"'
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
