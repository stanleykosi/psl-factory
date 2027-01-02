"""Scoped Finance report editions, review pins, and traceable comparisons."""
import hashlib
from decimal import Decimal
from pathlib import PurePath

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Exists, OuterRef, Q, Subquery, Value
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404

from adapters import case_uploads
from apps.core.services import event
from apps.documents.contracts import digest
from .report_calculations import TITLES, WORKBOOK_RULES, calculate, money, period_start
from .report_models import ReportEdition, ReportAction, ReportPreparation
from . import revenue
from .report_gaps import PLAIN_RULES, UNIT_INPUTS, WAITING, behind
from . import month_finished, report_ledger

# A report that lists what is not in yet may be approved, as provisional (design engineer, 23 Dec 2026). Only the missing inputs are
# waived, and only for these two reports: receivables and the cash forecast keep the complete rule. The rule lives here.
GAP_KINDS = ('accounts', 'units')


def gap_listed(row):
    """Whether approving this version would sign it with gaps: it lists some, and the figures it must have are there (from a read
    of the books, or supplied files for the expenses and, for the accounts, the balances)."""
    if row.kind not in GAP_KINDS or not row.result.get('not_in'):
        return False
    core = ('costs', 'position') if row.kind == 'accounts' else ('costs',)
    return bool(row.result.get('ledger_sources')) or set(core) <= set(row.result.get('input_ids', ()))


def provisional(row):
    """Whether this version was approved with gaps. An approval made before this rule carries no mark and reads as it did."""
    return any(a.action == 'approved' and a.payload.get('provisional') for a in row.actions.all())


def _listed_input(row, section, key):
    needs = row.result.get(section, {}).get(key)
    return bool(needs) and gap_listed(row) and set(needs) <= {item['key'] for item in row.result['not_in']}


def approval_hold(row, missing, checks):
    """None when this version may be approved, else the plain reason it may not."""
    listed = row.result.get('not_in') or []
    failed = [c for c in checks if not c['passed']]
    if gap_listed(row):
        missing = [f for f in missing if not (f['amount'] is None and f['gap'].startswith(WAITING)
                                              and _listed_input(row, 'figure_inputs', f.get('key')))]
        problems = set(row.result.get('problems') or ())
        failed = [c for c in failed if c['difference'] is not None or c['label'] in problems
                  or not _listed_input(row, 'check_inputs', c['label'])]
    if row.kind in GAP_KINDS:
        failed = [c for c in failed if not (c['difference'] is None and c.get('across') and c.get('listed_inputs'))]
    if missing:
        absent = [f for f in missing if f['amount'] is None]
        what = '; '.join(f"{item['what']} ({item['who']} supplies it)" for item in listed) if absent and not gap_listed(row) else ''
        return ('This report can’t be approved yet because some figures are not in. '
                + (f'Still missing: {what}.' if what else
                   f'{len(missing)} figure{"s need" if len(missing) != 1 else " needs"} a record or supporting evidence.'))
    # What is simply not there is said as missing, with the step that closes it, never as figures that "do not agree".
    why = row.result.get('check_why') or {}
    absent = [c for c in failed if c['difference'] is None and (c['label'] in UNIT_INPUTS or c['label'] in why)]
    failed = [c for c in failed if c not in absent]
    if absent:
        # An older version's saved actions name amounts by internal id, once a month.
        old = 'Some amounts have no business unit or split. Make an updated version.'
        words = ' '.join(dict.fromkeys(words for c in absent for words in
                                       (why.get(c['label']) or [c['action'] if row.result.get('gap_rules') in PLAIN_RULES else old])))
        more = f' {len(failed)} check{"s also do" if len(failed) != 1 else " also does"} not agree.' if failed else ''
        return f'This report can’t be approved yet. {words}{more}'
    if failed:
        return (f'This report can’t be approved yet because {len(failed)} check{"s do" if len(failed) != 1 else " does"} '
                'not agree. Return it and correct the records.')
    return None


def correction_target(actor, case, period, kind, expected, *, editing=False):
    """Bind a correction to the current signed version. Caller holds the case lock."""
    current = ReportEdition.objects.filter(case=case,period=period,kind=kind).order_by('-version').first()
    state = status(current) if current else None
    if expected is not None:
        if not revenue.finance_cases(actor,True).filter(pk=case.pk).exists():
            raise PermissionDenied()
        if not current or str(current.pk)!=expected or state!='approved':
            raise ValidationError('STALE_VERSION: Open the current approved report before preparing changes.')
        # Retain project-specific permissions for invoices feeding an approved report.
        read(actor,current)
    elif editing and state in ('submitted','approved'):
        raise ValidationError('Return the submitted report or choose Update records on the approved version.')
    return current


def authorize_successor(actor, case, old):
    if not old:
        return
    if status(old) == 'approved':
        correction_target(actor, case, old.period, old.kind, str(old.pk))
    elif old.actor_id != actor.pk and not revenue.finance_cases(actor, True).filter(pk=case.pk).exists():
        raise PermissionDenied()


def active(case,period):
    return {row.kind:row for row in ReportEdition.objects.filter(case=case,period=period)
            .order_by('kind','-version').distinct('kind').select_related('case').prefetch_related('actions')}


def status(row):
    decisions = [a.action for a in sorted(row.actions.all(),key=lambda a:a.pk) if a.action in ('submitted','approved','returned')]
    return decisions[-1] if decisions else 'draft'


def inbox(actor):
    """Only current, actionable editions. Never load financial rows into My work."""
    newer = ReportEdition.objects.filter(case_id=OuterRef('case_id'),kind=OuterRef('kind'),
                                         period=OuterRef('period'),version__gt=OuterRef('version'))
    last = ReportAction.objects.filter(edition_id=OuterRef('pk'),action__in=['submitted','approved','returned']
                                       ).order_by('-pk').values('action')[:1]
    editions = ReportEdition.objects.filter(case__in=revenue.finance_cases(actor)).filter(~Exists(newer)).annotate(
        state=Coalesce(Subquery(last),Value('draft'))).exclude(state='approved')
    editions = editions.filter(Q(case__in=revenue.finance_cases(actor,True)) |
                               Q(actor=actor,state__in=['draft','returned']))
    rows = list(editions.order_by('-pk').values('pk','case_id','kind','period','version','state',
                                                'case__title','case__synthetic')[:51])
    return dict(more=len(rows)>50,items=[
        dict(edition=r['pk'],case_id=str(r['case_id']),title=TITLES[r['kind']],period=r['period'],
             version=r['version'],state=r['state'],workspace=r['case__title'],sample=r['case__synthetic'])
        for r in rows[:50]])


def heading(row):
    return dict(id=row.pk,kind=row.kind,period=row.period,version=row.version,name=row.name,
                state=status(row),created=row.created_at.isoformat(),sha256=row.sha256,
                **({'provisional':True} if provisional(row) else {}))


def number(row,key):
    value = next((f['amount'] for f in row.result['figures'] if f['key']==key),None)
    return Decimal(value) if value is not None else None


def cross_checks(rows):
    from decimal import localcontext
    with localcontext() as context:
        context.prec = 256
        return _cross_checks(rows)


def _cross_checks(rows):
    if 'accounts' not in rows or 'units' not in rows:
        return []
    result = []
    for label, keys, company, sign in [('Unit revenue less company sales',['X4'],'revenue',1),
                                        ('Unit delivery cost less company cost',['X5'],'direct_cost',-1),
                                        ('Unit overheads less company costs',['X7','X9','X10','X11'],'overhead',-1),
                                        ('Unit profit less company profit',['X14'],'profit',1)]:
        values = [number(rows['units'],k) for k in keys]
        other = number(rows['accounts'],company)
        if company=='overhead' and 'source_pin' in rows['units'].result:
            # The unit report includes impairment and financing in operating expenses.
            components = [other,number(rows['accounts'],'finance_cost'),number(rows['accounts'],'impairment')]
            other = sum(components) if None not in components else None
        delta = sum(values)-sign*other if None not in values and other is not None else None
        # Each missing operand must be explained by its own edition's listed inputs.
        operands = [(rows['units'], key) for key in keys] + [(rows['accounts'], company)]
        if company == 'overhead' and 'source_pin' in rows['units'].result:
            operands.extend((rows['accounts'], key) for key in ('finance_cost', 'impairment'))
        absent = [(edition,key) for edition,key in operands if number(edition,key) is None]
        result.append(dict(label=label,difference=money(delta),passed=delta == 0,across=True,
                           listed_inputs=bool(absent) and all(_listed_input(edition, 'figure_inputs', key) for edition,key in absent),
                           action='Review both workbooks. Matching profit does not resolve differences in sales or costs.'))
    return result


def _moved(row,saved,pins,evidence):
    """Whether this report's own version, activity or supporting records differ from those saved when it was sent for review.

    The pin a person acts on also names the other of the accounts and units reports, whose figures the checks compare. Making or
    remaking that one changes nothing here: the checks are worked out again each time, and still hold an approval. Saved pins name the
    version of it there was then, if any, so each one it can have been is tried."""
    if row.kind not in ('accounts','units'):
        return True
    other = 'units' if row.kind=='accounts' else 'accounts'
    own = {k:v for k,v in pins.items() if k!=other}
    then = ReportEdition.objects.filter(case_id=row.case_id,period=row.period,kind=other).values_list('pk',flat=True)
    return all(digest([row.sha256,named,evidence])!=saved for named in [own,*({**own,other:pk} for pk in then)])


def read(actor,row,*,rows=None):
    if row.result.get('native'):
        from .report_invoices import check_access
        check_access(actor, row.case, True, row.result.get('invoice_projects', ()))
    rows = active(row.case,row.period) if rows is None else rows
    current = rows[row.kind].pk == row.pk
    relevant = row.kind in ('accounts','units')
    events = sorted(row.actions.all(), key=lambda a:a.pk)
    submitted = next((a for a in reversed(events) if a.action=='submitted'),None)
    pins = {k:v.pk for k,v in rows.items() if relevant and k in ('accounts','units')}
    checks = list(row.result['checks'])
    if current and relevant:
        checks.extend(cross_checks(rows))
    entries = []
    if relevant and current:
        entries = list(revenue.period_entries(row.case,row.period).order_by('pk')[:1001])
        if len(entries)>1000:
            raise ValidationError('Narrow the activity source before reviewing this month.')
        pins['activity'] = [(x.pk,getattr(getattr(x,'decision',None),'pk',None)) for x in entries]
    approved = [x for x in entries if getattr(getattr(x,'decision',None),'accepted',False)]
    activity = revenue.total(revenue.amount(x) for x in approved)
    if activity is not None:
        recorded = number(row,'revenue' if row.kind=='accounts' else 'X4')
        difference = money(Decimal(activity)-recorded) if recorded is not None else None
        # Partial operational data can support sales but never replaces the accounting figure.
        # Require a scoped coverage explanation, not equality to an incomplete feed.
    evidence = {a.payload.get('key'):a.reason for a in events if a.action=='support'}
    figures = [dict(f,support=evidence.get(f['key'],'')) for f in row.result['figures']]
    if activity is not None:
        target = next(f for f in figures if f['key']==('revenue' if row.kind=='accounts' else 'X4'))
        if not row.result.get('matched_activity'):
            target['gap'] = 'Confirm coverage of checked fees against sales for the month.'
        target['trace'] = [f'Checked fees {activity} NGN. Fees less recorded sales {difference or "unknown"} NGN. '
                           'These are overlapping sources and must not be added.'] + target['trace']
    missing = [f for f in figures if f['gap'] and (not f['support'] or f['amount'] is None)]
    state = status(row)
    pin = digest([row.sha256,pins,evidence])
    from .generation import outdated
    # Uploaded drafts must pass the current period and tax checks before a new sign-off.
    legacy_upload = (not row.result.get('source_pin') and row.kind in TITLES
                     and row.result.get('workbook_rules') != WORKBOOK_RULES)
    stale = bool(submitted and submitted.payload['pin']!=pin and _moved(row,submitted.payload['pin'],pins,evidence)) or outdated(row) or (
        legacy_upload and state in ('draft','submitted'))
    frozen = next((a for a in reversed(events) if a.action in ('approved','returned') and 'checks' in a.payload),None)
    if frozen:
        checks = frozen.payload['checks']
        figures = frozen.payload['figures']
        activity = frozen.payload['activity']
        missing = [f for f in figures if f['gap'] and (not f['support'] or f['amount'] is None)]
    editor = row.actor_id == actor.pk
    # A current Finance Lead can sign off their own work. Submission and
    # approval remain distinct decisions on the exact same checked version.
    reviewer = revenue.finance_cases(actor,True).filter(pk=row.case_id).exists()
    # A later read of the books with other figures already makes a version stale (generation.outdated), which refuses approval.
    hold = approval_hold(row,missing,checks)
    checks = [{k:v for k,v in c.items() if k not in ('across','listed_inputs')} for c in checks]
    why = {}
    if current and relevant and stale and state in ('draft','returned'):   # the two reports made from the books
        latest = report_ledger.latest(row.case,row.period,'accounts')
        why = {'behind': ' '.join(behind(row, checked=bool(latest and month_finished.covers(latest)), lead=reviewer))}
    actions = []
    if current and state=='draft' and (editor or reviewer) and not stale:
        actions = ['support','submitted']
    elif current and state=='submitted' and reviewer:
        actions = ['returned']
        if not stale and not hold:
            actions.append('approved')
    elif current and state=='submitted' and editor:
        actions = ['returned']
    return dict(**heading(row),case_id=str(row.case_id),current=current,stale=stale,**why,
                figures=figures,checks=checks,sheets=row.result['sheets'],activity=activity,
                pending=len(missing),allowed=actions,pin=pin,
                not_in=row.result.get('not_in',[]),hold=hold or '',
                **{k:row.result[k] for k in ('no_postings','month_notes') if k in row.result},
                **({'approve_as':'provisional'} if gap_listed(row) and state!='approved' else {}),
                history=[dict(action=a.action,note=a.reason,at=a.created_at.isoformat(),
                              key=a.payload.get('key',''),actor=a.actor_id) for a in events])


def source(actor,case_id,edition_id):
    return get_object_or_404(ReportEdition.objects.select_related('case').prefetch_related('actions'),
                             case__in=revenue.finance_cases(actor),case_id=case_id,pk=edition_id)


def upload(actor,case_id,file,period,kind,prior):
    case = get_object_or_404(revenue.finance_cases(actor),pk=case_id)
    if not file or PurePath(file.name).suffix.lower()!='.xlsx':
        raise ValidationError('Upload the Excel workbook (.xlsx).')
    raw = file.read(case_uploads.LIMIT+1)
    if not 0 < len(raw) <= case_uploads.LIMIT:
        raise ValidationError('Choose a workbook up to 5 MB.')
    sha = hashlib.sha256(raw).hexdigest()
    result = calculate(raw,kind,period)
    key = digest(['finance-reports/v1',str(case.pk),sha])
    try:
        case_uploads.put(key,raw)
    except OSError as exc:
        raise ValidationError('Private storage is unavailable. Retry the same workbook.') from exc
    with transaction.atomic():
        case = get_object_or_404(revenue.finance_cases(actor).select_for_update(),pk=case_id)
        old = active(case,period).get(kind)
        if old and old.sha256==sha and old.result.get('workbook_rules')==WORKBOOK_RULES and status(old)!='returned':
            return old
        if str(old.pk if old else 0) != prior or (old and status(old)=='submitted'):
            raise ValidationError('STALE_VERSION: Reload the report. Return an open review before changing its source.')
        authorize_successor(actor, case, old)
        report = ReportEdition.objects.create(case=case,actor=actor,period=period,kind=kind,
            name=PurePath(file.name).name[:160],version=old.version+1 if old else 1,
            key=key,sha256=sha,size=len(raw),result=result)
        event(actor,case,'finance.report_prepared',edition=report.pk,kind=kind,period=period,sha256=sha)
        return report


@transaction.atomic
def act(actor,case_id,edition_id,body):
    case = get_object_or_404(revenue.finance_cases(actor).select_for_update(),pk=case_id)
    row = source(actor,case_id,edition_id)
    view = read(actor,row)
    action = body['action']
    if view['pin']!=body['pin'] or not view['current']:
        raise ValidationError('STALE_VERSION: The figures changed. Read the current report.')
    if view['stale'] and action in ('submitted','approved','support'):
        raise ValidationError('STALE_VERSION: The source records changed. Reopen the current report and check the figures.')
    if action not in view['allowed']:
        # A reviewer who may return this version may also approve it, once it has what approval needs.
        if action=='approved' and view['state']=='submitted' and view['hold'] and view['current'] and (
                revenue.finance_cases(actor,True).filter(pk=case.pk).exists()):
            raise ValidationError(view['hold'])
        raise PermissionDenied()
    note = body['note'].strip()
    if not note:
        raise ValidationError('Enter the reason or supporting record.')
    payload = {'pin':view['pin']}
    if action=='support':
        key = body.get('key')
        if not any(f['key']==key and f['gap'] and f['amount'] is not None for f in view['figures']):
            raise ValidationError('Select a reported amount. Correct missing amounts in a new workbook.')
        payload['key'] = key
    if action in ('submitted','approved','returned'):
        payload.update(checks=view['checks'],activity=view['activity'],figures=view['figures'])
        if view['not_in']:
            payload['not_in'] = view['not_in']   # the list the person saw
        if action=='approved' and gap_listed(row):
            payload['provisional'] = True
    if action=='approved':
        from .report_export import publish
        from .report_models import ReportInput
        payload['prepared_by_approver'] = row.actor_id == actor.pk
        payload['inputs_by_approver'] = ReportInput.objects.filter(
            pk__in=row.result.get('input_ids',{}).values(),actor=actor).exists()
        payload['publication'] = publish(row,dict(view,provisional=gap_listed(row)))
    ReportAction.objects.create(edition=row,actor=actor,reason=note,action=action,payload=payload)
    event(actor,case,'finance.report_'+action,edition=row.pk,pin=view['pin'])
    if action=='approved':
        event(actor,case,'finance.report_published',edition=row.pk,pin=view['pin'],
              sha256=payload['publication']['sha256'],audience='private_finance',
              **({'provisional':True} if payload.get('provisional') else {}))
    from .preparation import reviewed
    reviewed(case,row,action)
    return read(actor,source(actor,case_id,edition_id))


def board(actor,case_id,period):
    period_start(period)
    case = get_object_or_404(revenue.finance_cases(actor),pk=case_id)
    rows = active(case,period)
    lead = revenue.finance_cases(actor,True).filter(pk=case_id).exists()
    prior = ReportEdition.objects.filter(case=case).order_by('-pk').defer('result').prefetch_related('actions')[:40]
    # Show the live wait even before an edition exists. Never send another
    # member's prompts, sources, private findings or provider diagnostics.
    jobs = list(ReportPreparation.objects.filter(case=case,period=period,
        state__in=('queued','running','waiting','failed')).order_by('kind').values('kind','state','revision'))
    from . import month_hub
    return dict(reports=[heading(row) for row in rows.values()], recent=[heading(row) for row in prior],
                preparations=jobs, hub=month_hub.board(actor,case,period,rows,jobs),
                checks=[{k:v for k,v in c.items() if k not in ('across','listed_inputs')} for c in cross_checks(rows)], activity=[revenue.fields(r,actor,lead) for r in revenue.period_entries(case,period)[:101]])
