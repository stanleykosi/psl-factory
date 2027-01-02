"""Durable Finance intake. The case lock serialises uploads, drafting and decisions."""
from datetime import timedelta
import logging

from django.core.exceptions import ValidationError, PermissionDenied
from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone

from apps.agents import finance_preparation as agents
from apps.core.models import Case
from apps.core.services import event
from apps.identity.factory_access import finance_lead_membership
from . import generation, month_finished, reports, report_gaps, report_inputs, report_ledger, revenue
from .report_models import ReportPreparation, ReportEdition, ReportInput, ReportLedgerReading
from .report_calculations import period_start, period_after, TITLES

logger = logging.getLogger(__name__)


def scope(actor, case_id, period, kind, *, lock=False):
    if kind not in agents.PROCESSES or not 2000 <= period_start(period).year <= 2099:
        raise ValidationError('Choose a report and a valid reporting month.')
    allowed = revenue.finance_cases(actor)
    return get_object_or_404(allowed.select_for_update() if lock else allowed,pk=case_id)


def describe(job,actor):
    if not job:
        return dict(state='idle',edition=None,message='Choose Prepare report to check the records.',priority=[],revision=0)
    state = job.state
    visible = state in ('draft','submitted','approved')
    messages = {
        'queued':'I will check the records and prepare this report in the background.',
        'running':'I am checking coverage, calculations and differences. You can leave this page.',
        'waiting':'I will continue automatically when these records arrive.',
        'submitted':'Ready for the Finance Lead to review this version.',
        'approved':'Finance approved this version. The reviewed workbook is available.',
        'returned':'Review the return note and correct the records to prepare another version.',
        'draft':'The draft is ready for your review.',
        'failed':'Preparation stopped. Check access and the latest inputs, then retry.',
    }
    if state == 'failed' and job.findings.get('unconfirmed'):
        messages['failed'] = ('The previous check expired without a confirmed response. '
                              'Check its history before requesting another paid check.')
    elif state == 'failed' and job.findings.get('missing_credentials'):
        messages['failed'] = ('The AI connection is unavailable. Your records are saved. '
                              'Ask an administrator to restore access, then retry preparation.')
    elif state == 'failed' and job.findings.get('provider_status') in (401,403):
        messages['failed'] = ('The AI provider refused access. Your source records are saved. '
                              'Ask an administrator to restore access, then retry preparation.')
    elif state == 'failed' and job.findings.get('failed_role'):
        messages['failed'] = ('I could not verify the AI response against the source list. '
                              'Your records and checks are saved. Review them before retrying preparation.')
    # a press that made no draft says so in its own words, whichever state the saved version is in
    press = failed_press(job)
    return dict(state=state,edition=job.edition_id if visible else None,
                message=press_answer(job,press,actor) if press else messages[state],revision=job.revision,
                **({'pressed': True} if press else {}),
                **({'refresh_books': True} if state in ('queued','running') and job.findings.get('refresh_books') else {}),
                priority=[x['source'] for x in job.findings.get('gaps',[])])


def failed_press(job):
    """A press that made no draft, while the reading it ended on is still the latest. It is pressed again on the report's card: an
    ordinary preparation is not the press, and one that cannot read QuickBooks would store that failure over the kept reading."""
    said = job.findings.get('press') if job else None
    if not said:
        return None
    latest = report_ledger.latest(job.case,job.period,job.kind)
    return said if said['reading']==(latest.pk if latest else None) else None


def press_answer(job,said,actor):
    """Why the press made no draft and who can press again. Once the changed figures are checked, nobody is sent to check them again."""
    from .month_hub import ledger_checked
    words, latest = said['reason'], report_ledger.latest(job.case,job.period,job.kind)
    if said.get('changed') and latest and month_finished.covers(latest):
        words = 'The new figures are checked, but no draft has been made from them yet.'
    elif said.get('behind') and latest and ledger_checked(actor,job.case,job.period,latest):
        words = 'The ledger checks are finished, but no draft has been made yet.'
    lead = finance_lead_membership(actor,job.case) is not None
    return words+(' To try again, use' if lead else ' The Finance Lead can try again from')+' the report’s card on the monthly Finance page.'


def check(actor,case_id,period,kind):
    case = scope(actor,case_id,period,kind)
    job = ReportPreparation.objects.filter(case=case,period=period,kind=kind).first()
    if job and job.edition_id:
        reports.source(actor,case_id,job.edition_id)
    return describe(job,actor)


def log(job,action,**fields):
    event(job.actor,job.case,'finance.preparation_'+action,request=job.pk,revision=job.revision,
          report=job.kind,period=job.period,**fields)


def checked_steps(edition):
    """Only show the order actually recorded for this edition and its exact input versions."""
    from apps.core.models import Audit
    pin = edition.result.get('source_pin')
    sources = edition.result.get('input_ids')
    if not pin or not sources:
        return None
    scope = Audit.objects.filter(case_id=edition.case_id, actor_id=edition.actor_id,
        data__report=edition.kind, data__period=edition.period)
    draft = scope.filter(action='finance.preparation_draft', data__edition=edition.pk,
                         data__pin=pin).order_by('pk').first()
    if not draft:
        return None
    checked = scope.filter(action='finance.preparation_checked',pk__lt=draft.pk,
        data__request=draft.data['request'],data__revision=draft.data['revision'],
        data__sources=sources).order_by('-pk').first()
    if not checked:
        return None
    route = checked.data.get('route',{})
    if route.get('source') != 'openrouter' or route.get('process') != agents.PROCESSES[edition.kind]:
        return None
    order, priority = route.get('order',[]), route.get('priority',{})
    receipts = route.get('receipts',[])
    tools = checked.data.get('tools',[])
    if (sorted(order) != ['A03','A05'] or set(priority) != set(order)
            or [r.get('role') for r in receipts] != ['O01', *order]
            or len({r.get('generation') for r in receipts if r.get('generation') and r.get('model')}) != 3
            or [r.get('role') for r in tools if r.get('pin')==pin and r.get('result')] != order
            or sorted(priority['A03']+priority['A05']) != sorted(sources)):
        return None
    return [dict(step='evidence' if role=='A03' else 'calculation',
                 records=[report_inputs.SPECS[key][0] for key in priority[role]]) for role in order]


def queue(job,reason, *, request=None):
    job.state = 'queued'
    job.revision += 1
    # A source replacement can supersede a running request. Keep the approved
    # predecessor binding, but never grant that capability to a later edition.
    # A press still to be done is carried too, or the person who pressed would never be answered.
    if request is None:
        request = unfinished_press(job) or correction_context(job)
    job.findings = request
    job.available = timezone.now()
    job.save()
    log(job,'queued',trigger=reason)


def unfinished_press(job):
    if 'draft' not in job.findings:
        return {}
    return {k: job.findings[k] for k in ('draft','reading','refresh_books') if k in job.findings}


def presses(case,period,kinds=report_gaps.KINDS):
    """The presses of "Prepare the draft" still to be done."""
    return ReportPreparation.objects.filter(case=case,period=period,kind__in=kinds,
        state__in=['queued','running'],findings__has_key='draft')


@transaction.atomic
def request_draft(actor,case_id,period,kind,pin,read):
    """Queue one press. A second press, or a second person's, joins the first and changes nothing."""
    case = scope(actor,case_id,period,kind,lock=True)
    report_ledger.grant(actor,case,lock=True)
    job = ReportPreparation.objects.select_for_update().filter(case=case,period=period,kind=kind).first()
    busy = bool(job and job.state in ('queued','running'))
    if busy and 'draft' in job.findings:
        return describe(job,actor)
    if busy and job.findings.get('corrects'):
        raise ValidationError('STALE_VERSION: Another check is in progress. Reopen the current report.')
    other = presses(case,period).exclude(kind=kind).first()
    if other:
        raise ValidationError(report_gaps.other_running(other.kind))
    current = ReportEdition.objects.filter(case=case,period=period,kind=kind).order_by('-version').first()
    if current and reports.status(current)=='submitted':
        raise ValidationError('Return the version under review before making another.')
    request = {'draft':pin,'reading':read.pk}
    if busy and job.findings.get('refresh_books'):
        request['refresh_books'] = True
    if not job:
        job = ReportPreparation(case=case,period=period,kind=kind,revision=0)
    job.actor = actor
    job.edition = current
    queue(job,'pressed',request=request)
    return describe(job,actor)


class NotDrafted(Exception):
    """Why a press made no draft, in the words the person reads."""
    def __init__(self,words,*,changed=False,behind=False):
        super().__init__(words)
        self.words, self.changed, self.behind = words, changed, behind


@transaction.atomic
def finish_draft(claimed,unread):
    """The press's own work, after the read: draft from books read today, holding the figures the person was shown."""
    Case.objects.select_for_update().get(pk=claimed.case_id)
    job = ReportPreparation.objects.select_for_update().filter(pk=claimed.pk,revision=claimed.revision,state='running').first()
    if not job:
        return
    permitted(job)
    shown = ReportLedgerReading.objects.get(pk=job.findings['reading'],case_id=job.case_id)
    current = report_ledger.inspect_current(job.actor,job.case,job.period,job.kind)
    if not current:
        try:
            report_ledger.grant(job.actor,job.case)   # lost rights are said as that
        except ValidationError:
            pass   # a lapsed connection is said below
    if not current or not report_ledger.current_today(current[2],current[1]):
        error = unread or ('unavailable' if current else 'reconnect')
        raise NotDrafted(report_gaps.unread(error,shown))
    if month_finished.changed_since(shown):
        raise NotDrafted(report_gaps.figures_changed(job.period,shown),changed=True)
    # it records the edition and the job's new state itself; this older copy of the job is never saved over them
    report_gaps.draft(job.actor,job.case_id,job.period,job.kind,job.findings['draft'])


def press_words(error):
    if isinstance(error,NotDrafted):
        return error.words
    if isinstance(error,(PermissionDenied,Http404)):
        return 'The person who asked can no longer prepare this report. The Finance Lead can press again.'
    if isinstance(error,ValidationError):
        if error.messages[0].startswith('STALE_VERSION'):
            return 'The books or the records changed after you pressed. Check what is listed here, then press again.'
        return error.messages[0]
    return 'Chidi stopped before it was finished. Press again.'


@transaction.atomic
def not_drafted(claimed,error):
    Case.objects.select_for_update().get(pk=claimed.case_id)
    job = ReportPreparation.objects.select_for_update().filter(pk=claimed.pk,revision=claimed.revision,state='running').first()
    if not job:
        return
    old = ReportEdition.objects.filter(case=job.case,period=job.period,kind=job.kind).order_by('-version').first()
    latest = report_ledger.latest(job.case,job.period,job.kind)
    # never 'waiting': nothing will resume by itself, and an approved version goes back to being left as signed
    job.state = reports.status(old) if old else 'failed'
    job.edition = old
    job.findings = {'press': {'reason': 'No draft was made. '+press_words(error), 'at': timezone.now().isoformat(),
                              'reading': latest.pk if latest else None, 'changed': getattr(error,'changed',False),
                              **({'behind': True} if getattr(error,'behind',False) else {})}}
    job.save()
    log(job,'not_drafted',error=type(error).__name__)


def correction_context(job):
    if job.edition_id and job.findings.get('corrects')==str(job.edition_id):
        return {'corrects':str(job.edition_id)}
    return {}


@transaction.atomic
def request_run(actor,case_id,period,kind,*,refresh_books=False,corrects=None):
    case = scope(actor,case_id,period,kind,lock=True)
    if refresh_books:
        report_ledger.grant(actor,case)
    job = ReportPreparation.objects.select_for_update().filter(case=case,period=period,kind=kind).first()
    current = reports.correction_target(actor,case,period,kind,corrects)
    if current and not corrects:
        view = reports.read(actor,current)
        if view['state'] in ('submitted','approved') or (
                not refresh_books and not view['stale'] and view['state']=='draft'):
            event(actor,case,'finance.preparation_opened',edition=current.pk,state=view['state'])
            answer = describe(ReportPreparation(state=view['state'],edition=current,revision=current.version),actor)
            if refresh_books and view['state']=='submitted':   # nothing is read under a review: say so, and what frees it
                answer['message'] = (f'The books were not read. Version {current.version} of the {TITLES[kind].lower()} is waiting for '
                                     'review. Approve or return it first, then read the books again.')
            return answer
        if current.actor_id!=actor.pk and not revenue.finance_cases(actor,True).filter(pk=case.pk).exists():
            raise PermissionDenied()
    if not (refresh_books or corrects) and failed_press(job):
        return describe(job,actor)
    if job and job.state in ('running','queued'):
        if corrects and (job.findings.get('corrects')!=corrects or job.actor_id!=actor.pk or
                         bool(job.findings.get('refresh_books'))!=refresh_books):
            raise ValidationError('STALE_VERSION: Another check is in progress. Reopen the current report.')
        return describe(job,actor)
    if corrects and not refresh_books:
        # The signed version is immutable. A new approval requires changed source evidence.
        run = generation.Run(case,period,kind,actor)
        if current.result.get('source_pin') == run.pin:
            raise ValidationError('The approved figures already use these records. Check or update a source first.')
    if job and job.state == 'waiting' and not (refresh_books or corrects):
        if not report_ledger.needs_check(actor, case, period, kind):
            return describe(job,actor)
    if not job:
        job = ReportPreparation(actor=actor,case=case,period=period,kind=kind,revision=0)
    job.actor = actor
    job.edition = current
    request = {'corrects':corrects} if corrects else {}
    if refresh_books:
        request['refresh_books'] = True
    queue(job,'requested',request=request)
    if corrects:
        log(job,'correction_requested',edition=current.pk,refresh_only=refresh_books)
    if refresh_books:
        log(job,'books_requested')
    return describe(job,actor)


def _working(case,kinds):
    # Called inside the source transaction under its case lock. Never replace
    # a submitted or signed edition. Already queued jobs read the latest inputs.
    return ReportPreparation.objects.filter(case=case,kind__in=kinds,
        state__in=['waiting','running','draft','returned','failed'])


def _wake(jobs,reason):
    for job in jobs.select_for_update().order_by('pk'):
        # Looking at the books after approval never subscribes the signed
        # report to automatic changes. The Lead requests a new draft separately.
        if job.state == 'failed' and job.findings.get('unconfirmed'):
            continue
        if correction_context(job) and job.findings.get('refresh_books'):
            continue
        queue(job,reason)


def wake(case,period,kinds,reason):
    _wake(_working(case,kinds).filter(period=period),reason)


def invoice_changed(case,issue_ids,when,reason):
    """Only the most recent bill selection in each open month subscribes to an invoice."""
    if not issue_ids:
        return
    from apps.policy.organisation_rules import current_set
    from .models import InvoiceIssue
    month = when.astimezone(revenue.ZONE).strftime('%Y-%m')
    organisation = current_set(case.tenant, case.synthetic)
    destinations = [case]
    if organisation and organisation.home_id != case.pk:
        # A project writer can wait for the receiving review. A report reader
        # never locks the originating project, so the reverse order cannot occur.
        destinations.append(organisation.home)
    for target in destinations:
        bills = ReportInput.objects.filter(case=target,source='bills', period__gte=month)
        if not bills.exists():
            continue
        if target.pk != case.pk:
            Case.objects.select_for_update().get(pk=target.pk)
        jobs = _working(target,['receivables']).filter(period__gte=month)
        matches = InvoiceIssue.objects.filter(pk__in=issue_ids,invoice__case=case).values_list(
            'pk','invoice__reference','number__number')
        selected = Q()
        for pk, ref, number in matches:
            selected |= Q(records__contains=[{'type':'registered','issue_id':pk,'project_id':str(case.pk)}])
            if target.pk == case.pk:
                for alias in (ref, number):
                    if alias:
                        selected |= Q(records__contains=[{'type':'factory','invoice':alias}])
        if selected:
            newer = bills.filter(period=OuterRef('period'),version__gt=OuterRef('version'))
            current = bills.filter(period=OuterRef('period')).exclude(Exists(newer))
            chosen = current.filter(selected)
            _wake(jobs.filter(Exists(chosen)),reason)
            # A signed report remains frozen. A new forecast cannot use a stale debt figure.
            for period in bills.filter(Exists(chosen)).values_list('period',flat=True).distinct():
                wake_collections(target,period,reason)


def fee_changed(entry,reviewed=False):
    """A year-to-date sale can use a fee from an earlier month of the same year."""
    month = entry.day.strftime('%Y-%m')
    jobs = _working(entry.case,['accounts','units']).filter(
        period__range=(month,entry.day.strftime('%Y-12')))
    # The month comparison includes accepted activity even without a sales link.
    # Later months depend only on a matching sales row, never a superseded file.
    periods = {month} if reviewed else set()
    inputs = ReportInput.objects.filter(case=entry.case,source='sales',
        period__in=jobs.values('period')).order_by('period','-version').distinct('period')
    for period,records in inputs.values_list('period','records').iterator(chunk_size=1):
        if any(r.get('activity','').upper()==entry.reference for r in records):
            periods.add(period)
    _wake(jobs.filter(period__in=periods),'activity_review' if reviewed else 'activity_received')


def wake_collections(case, month, reason):
    period = period_after(period_start(month),1)
    jobs = _working(case,['forecast']).filter(period=period)
    if not jobs.exists():
        return
    plan = ReportInput.objects.filter(case=case,period=period,source='plan').order_by('-version').first()
    if any(row['invoice'] for row in generation.records(plan)):
        _wake(jobs,reason)


def changed(case, period, source):
    kinds = [kind for kind,names in report_inputs.REQUIRED.items() if source in names]
    if source == 'split' and 'split' not in generation.active_inputs(case,period,'units'):
        return
    wake(case,period,['units'] if source=='split' else kinds,'input:'+source)
    if 'receivables' in kinds:
        wake_collections(case,period,'receivables_changed')


def reviewed(case,row,action):
    if action in ('approved','submitted','returned'):
        ReportPreparation.objects.filter(case=case,kind=row.kind,period=row.period).update(
            state=action,edition=row,findings={})
    if action=='approved' and row.kind=='receivables':
        wake_collections(case,row.period,'receivables_approved')


@transaction.atomic
def claim():
    now = timezone.now()
    job = ReportPreparation.objects.select_for_update(skip_locked=True).filter(
        state__in=['queued','running'],available__lte=now).order_by('available','pk').first()
    if not job:
        return None
    expired = job.state=='running'
    job.state = 'running'
    job.available = now+timedelta(minutes=4)
    job.revision += 1
    job.save()
    log(job,'started',recovered=expired)
    return job,expired


def permitted(job):
    if not job.actor.is_active:
        raise PermissionDenied()
    case = scope(job.actor,job.case_id,job.period,job.kind)
    if job.findings.get('corrects'):
        reports.correction_target(job.actor,case,job.period,job.kind,job.findings['corrects'])


@transaction.atomic
def finish_recheck(claimed):
    """Complete a requested ledger refresh without re-issuing a signed workbook."""
    Case.objects.select_for_update().get(pk=claimed.case_id)
    job = ReportPreparation.objects.select_for_update().filter(pk=claimed.pk,revision=claimed.revision,state='running').first()
    if not job:
        return
    permitted(job)
    if not correction_context(job) or not job.findings.get('refresh_books'):
        raise ValidationError('Reopen the approved report to refresh its sources.')
    job.state = 'approved'
    job.findings = {}
    job.save(update_fields=['state','findings'])
    log(job,'correction_checked',edition=job.edition_id)


@transaction.atomic
def finish(claimed,pin,routing):
    Case.objects.select_for_update().get(pk=claimed.case_id)
    job = ReportPreparation.objects.select_for_update().filter(pk=claimed.pk,revision=claimed.revision,state='running').first()
    if not job:
        log(claimed,'superseded',receipts=routing['receipts'])
        return
    permitted(job)
    run = generation.Run(job.case,job.period,job.kind,job.actor)
    if run.pin != pin:
        log(job,'superseded',receipts=routing['receipts'])
        queue(job,'evidence_changed')
        return
    old = ReportEdition.objects.filter(case=job.case,period=job.period,kind=job.kind).order_by('-version').first()
    correction = correction_context(job)
    if old and (old.pk!=job.edition_id or reports.status(old)=='submitted' or
                (reports.status(old)=='approved' and not correction)):
        # A concurrent manual preparation or review wins. Never overwrite it.
        job.state = reports.status(old)
        job.edition = old
        job.save()
        log(job,'superseded',edition=old.pk,receipts=routing['receipts'])
        return
    run.calculate()
    result = agents.verify(run,routing)
    log(job,'checked',route=routing,tools=result['tools'],sources=run.result['input_ids'],
        missing=[x['source'] for x in result['gaps']],differences=len(result['differences']),
        approved_debt=run.debt.pk if run.debt else None,
        registered_invoices=len(generation.report_invoices.native_selection(run.batches.get('bills')) or []),
        passed=result['passed'],checks=result['checks'])
    if routing['source'] == 'local_after_unverified_reply':
        # Keep the calculation and source checks available. A rejected live
        # request is never an automatic draft or a completed model review.
        job.state = 'failed'
        job.findings = {'provider_status': routing.get('provider_status'), 'failed_role': routing['failed_role']}
        job.findings.update({k: True for k in ('unconfirmed', 'missing_credentials') if routing.get(k)})
        job.save(update_fields=['state','findings'])
        log(job,'failed',error='unverified_provider',**job.findings)
        return
    if correction and old and reports.provisional(old):
        correct_with_gaps(job,run,old,pin)
        return
    job.findings = {**correction, 'gaps':[{'source':x['source']} for x in result['gaps']]}
    job.state = 'waiting'
    if not result['gaps'] and any(run.batches.values()):
        row = generation.generate(job.actor,job.case_id,job.period,job.kind,
            {'pin':pin,'prior':str(old.pk if old else 0)})
        job.edition = row
        job.state = reports.status(row)
        if correction and row.pk!=old.pk:
            job.findings = {}
            log(job,'correction_drafted',edition=row.pk,previous=old.pk)
    job.save()
    log(job,job.state,edition=job.edition_id,pin=pin)


def correct_with_gaps(job,run,old,pin):
    """A correction of a version signed as provisional is drafted now with what is not in listed, as "Prepare the draft" drafts it. It
    never waits for those records. Where the books can't be used yet it says why, and the signed version stays."""
    from .month_hub import ledger_checked
    found = report_gaps.plan(job.actor,job.case,job.period,job.kind)
    checked = found and ledger_checked(job.actor,job.case,job.period,found['read'])
    if not checked and (old.result.get('ledger_sources') or run.withheld_ledger):
        news, step = report_gaps.behind(old,checked=False,lead=True)
        not_drafted(job,NotDrafted(f'{news} {step}',changed=news.startswith('QuickBooks'),behind=True))
        return
    if checked:   # it records the edition and the job's new state itself
        # The files it writes from the books must not queue this same job again: a request is answered on its own revision.
        ReportPreparation.objects.filter(pk=job.pk).update(state=reports.status(old))
        row = report_gaps.draft(job.actor,job.case_id,job.period,job.kind,found['pin'])
    else:
        row = generation.generate(job.actor,job.case_id,job.period,job.kind,{'pin':pin,'prior':str(old.pk)})
        ReportPreparation.objects.filter(pk=job.pk).update(state=reports.status(row),edition=row,findings={})
    job.state, job.edition = reports.status(row), row
    if row.pk!=old.pk:
        log(job,'correction_drafted',edition=row.pk,previous=old.pk)
    log(job,job.state,edition=row.pk,pin=row.result['source_pin'])


def process():
    item = claim()
    if not item:
        return False
    job,expired = item
    try:
        permitted(job)
        unread = report_ledger.obtain(job)
        if 'draft' in job.findings:
            finish_draft(job,unread)   # no AI request is made for a press
            return True
        if correction_context(job) and job.findings.get('refresh_books'):
            finish_recheck(job)
            return True
        if not ReportPreparation.objects.filter(pk=job.pk,state='running',revision=job.revision).exists():
            return True
        permitted(job)
        run = generation.Run(job.case,job.period,job.kind,job.actor)
        # Never repeat a model call after an abandoned lease. Missing data can be
        # reported immediately with the local tools, without a paid request.
        books = report_ledger.inspect_current(job.actor,job.case,job.period,job.kind)
        has_books = bool(books and report_ledger.usable(books[2],books[1]))
        routing = agents.route(job,run.checklist(),local_only=not (all(run.batches.values()) or has_books),expired=expired)
        finish(job,run.pin,routing)
    except Exception as exc:
        if 'draft' in job.findings:
            not_drafted(job,exc)
        else:
            with transaction.atomic():
                if ReportPreparation.objects.filter(pk=job.pk,state='running',revision=job.revision).update(state='failed'):
                    log(job,'failed',error=type(exc).__name__)
        logger.warning('Report preparation %s stopped (%s)',job.pk,type(exc).__name__)
        if not isinstance(exc,(NotDrafted,ValidationError,PermissionDenied,Http404)):
            raise
    return True
