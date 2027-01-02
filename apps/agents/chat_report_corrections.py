"""A signed report can be rechecked or superseded. Keep those requests and receipts separate."""
import re

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import Http404

from apps.core.models import Audit
from apps.core.presentation import workspace_name
from apps.documents.contracts import digest
from apps.finance import generation, preparation, report_ledger, reports, revenue
from apps.finance.report_calculations import TITLES
from apps.finance.report_models import ReportPreparation

from . import chat_report_intents as language
from .chat_report_book import interim
from .chat_report_intents import has, month_label, text
from .chat_types import Reply, link


RECHECK = 'Recheck signed sources'
DRAFT = 'Prepare a corrected draft'
READ, REVISE = 'signed_recheck', 'signed_draft'
PROMPT = 'signed_proposal'
PENDING = 'signed_pending'
DENIED = (PermissionDenied, ValidationError, Http404)


def command(question, previous):
    q = text(question)
    if re.fullmatch(language.CANCEL, q):
        return ''
    if previous.get('stage') == PROMPT and (q.startswith('confirm ') or q in (
            'confirm', 'proceed', 'yes', 'go ahead', 'do it', 'ok', 'okay')):
        return previous['action']
    if previous.get('stage') in ('kind', 'period', 'workspace') and previous.get('action') in (READ, REVISE):
        if not has('download|approve|submit|generate|compare|upload|show|explain|start', q):
            return previous['action']
    if not re.match(r'^(?:(?:please|chidi,?|can you|could you|would you) )*'
                    r'(?:prepare|create|make|draft|build|correct|revise|refresh|recheck|check|update)\b', q):
        return ''
    if has('invoice|payment|payroll|change request|policy|sow|contract|project report', q):
        return ''
    if has(r'(?:corrected|revised) (?:draft|version|copy|report)|correction (?:of|for|to)', q):
        return REVISE
    if has('approved|signed|signed-off', q):
        if has('correct|revise|new draft|new version', q):
            return REVISE
        if has('refresh|recheck|check', q) and (has('sources|records|inputs|ledger|books|report', q)
                                                or language.kind_for(q, {})):
            return READ
    return ''


def _scope(actor, case, kind, month, *, lock=False):
    if not revenue.finance_cases(actor, True).filter(pk=case.pk).exists():
        raise PermissionDenied
    row = reports.active(case, month).get(kind)
    if not row or reports.status(row) != 'approved':
        return None
    view = reports.read(actor, row)
    plan = generation.plan(actor, case.pk, month, kind)
    if plan.get('corrects') != str(row.pk):
        raise ValidationError('Open the current signed version.')
    if lock:
        try:
            report_ledger.grant(actor, case, lock=True)
        except (PermissionDenied, ValidationError):
            if plan.get('books'):
                raise
    access = report_ledger.inspect_current(actor, case, month, kind)
    connection = access[1] if access else ''
    last = access[2] if access else None
    selected = dict(predecessor=row.pk, version=row.version, pin=view['pin'], input_pin=plan['pin'],
                    stale=view['stale'], reading=last.pk if last else None, connection=connection,
                    ledger=digest(plan.get('books') or {}))
    return selected, row, view, plan


def current(conversation, case, state):
    actor = conversation.actor
    if state['stage'] == PROMPT:
        target = _scope(actor, case, state['kind'], state['period'])
        return bool(target and target[0] == state.get('selection'))
    if not revenue.finance_cases(actor, True).filter(pk=case.pk).exists():
        return False
    row = reports.source(actor, case.pk, state['predecessor'])
    if row.period != state['period'] or row.kind != state['kind'] or reports.status(row) != 'approved':
        return False
    if state['action'] == READ:
        access = report_ledger.inspect_current(actor, case, row.period, row.kind)
        if not access or access[1] != state['connection']:
            return False
    return True


def _label(state):
    return f"{TITLES[state['kind']]} · {month_label(state['period'])} · v{state['version']}"


def _phrase(state):
    verb = 'recheck of' if state['action'] == READ else 'new draft after'
    return (f"Confirm {verb} {TITLES[state['kind']].lower()} "
            f"{month_label(state['period'])} v{state['version']}")


def _prompt(case, state, *, repeat=False):
    from . import chat_reports as chat
    if state['action'] == READ:
        action = ('I’ll request a fresh QuickBooks reading. The approved copy will stay intact. '
                  'This step cannot replace a Finance input, create a draft or post to QuickBooks.')
    else:
        action = ('The source records have changed. I can ask Finance to check them and prepare a new draft. '
                  'The signed workbook stays in history. Any new version needs its own submission and approval.')
    lead = 'Please confirm the exact month and version below. I haven’t started anything.' if repeat else action
    phrase = _phrase(state)
    return Reply(f"{workspace_name(case)} · {_label(state)}\n\n{lead}\n\nReply “{phrase}” to proceed.",
                 state=state, title='Check the signed version', status='Your confirmation',
                 suggestions=[phrase, 'Cancel'], sources=[chat._source(state, state['predecessor'])],
                 links=[link('View signed report', chat._url(state, state['predecessor']))])


def handle(conversation, case, request, previous, question, key):
    from . import chat_reports as chat
    actor, month, kind = conversation.actor, request['period'], request['kind']
    if interim(kind, request.get('cutoff')):
        return Reply('Choose the full month of the signed report. A dated working copy cannot be revised here.',
                     title='Full month needed', suggestions=['Show my latest reports'])
    if previous.get('stage') == PROMPT and command(question, previous) and (
            text(question).startswith('confirm') or text(question) in ('proceed', 'yes', 'go ahead', 'do it', 'ok', 'okay')):
        if ' '.join(question.split()).casefold().removesuffix('.') != _phrase(previous).casefold():
            return _prompt(case, dict(previous, key=str(key)), repeat=True)
        try:
            return _start(conversation, previous, key)
        except DENIED:
            return chat._changed()
    try:
        target = _scope(actor, case, kind, month)
    except DENIED:
        return Reply('Only the Finance Lead with access to the signed version and its records can request this check.',
                     title='Check access', suggestions=['Show my latest reports'])
    title = f"{TITLES[kind]} · {month_label(month)}"
    if not target:
        return Reply(f'I couldn’t find a current approved version of {title} in {workspace_name(case)}. '
                     'I haven’t requested a change.', title=title, suggestions=['Show my latest reports', chat.REFRESH])
    selection, row, view, plan = target
    supplied = re.findall(r'\b(?:v|version )(\d+)\b', text(question))
    if supplied and supplied != [str(row.version)]:
        return Reply(f'The current signed report is v{row.version}. Open it before requesting changes.',
                     title=title, status='Version changed', suggestions=['Show my latest reports'])
    if request['action'] == READ and not selection['connection']:
        return chat._edition(case, request, key, view, message='I can’t verify QuickBooks access for this workspace.')
    if request['action'] == REVISE:
        if row.result.get('source_pin') == plan['pin']:
            return chat._edition(case, request, key, view, message=(
                'The signed workbook already uses these records. I haven’t requested another draft.'))
        # A provisional version's correction is drafted with its gaps listed, so nothing more has to arrive first.
        if not reports.provisional(row) and any(item['status'] != 'received' for item in plan['inputs']):
            run = generation.Run(case, month, kind, actor).calculate()
            return chat._readiness(conversation, case, request, key, run, message=(
                f'The signed v{row.version} is intact. Supply the remaining inputs for a new draft.'))
    state = chat._context(request, key, PROMPT, version=row.version, predecessor=row.pk, selection=selection)
    return _prompt(case, state)


@transaction.atomic
def _start(conversation, state, key):
    from . import chat_reports as chat
    actor, kind, month = conversation.actor, state['kind'], state['period']
    case = preparation.scope(actor, state['case_id'], month, kind, lock=True)
    target = _scope(actor, case, kind, month, lock=True)
    if not target or target[0] != state['selection'] or state['predecessor'] != target[1].pk:
        raise ValidationError('The signed edition or the underlying records changed.')
    refresh = state['action'] == READ
    progress = preparation.request_run(actor, case.pk, month, kind, refresh_books=refresh,
                                       corrects=str(state['predecessor']))
    job = ReportPreparation.objects.get(case=case, actor=actor, period=month, kind=kind)
    if (job.state not in ('queued', 'running') or progress['revision'] != job.revision or
            job.edition_id != state['predecessor'] or job.findings.get('corrects') != str(job.edition_id)
            or bool(job.findings.get('refresh_books')) != refresh):
        raise ValidationError('Check the active request.')
    revision = job.revision - int(job.state == 'running')
    selected = state['selection']
    pending = chat._context(state, key, PENDING, request_id=job.pk, revision=revision,
                            predecessor=job.edition_id, version=state['version'], reading=selected['reading'],
                            connection=selected['connection'])
    return _waiting(case, pending)


def _waiting(case, state):
    from . import chat_reports as chat
    task = 'a new QuickBooks reading' if state['action'] == READ else 'a separate draft from the updated records'
    return Reply(f"{workspace_name(case)} · {_label(state)}\n\nI’ve asked Finance for {task}. "
                 'The signed version stays in place. I’ll show the outcome here.',
                 state=state, title='Finance is checking', status='Checking sources', refresh=True,
                 suggestions=['Check report status'], links=[link('View preparation', chat._url(state) + '&prepare=1')])


def _unverified(state, message='I couldn’t verify the result of this request.'):
    return Reply(message + ' Check the current report and its source records before trying again.',
                 title=_label(state), state=state, status='Needs attention',
                 suggestions=['Check report inputs again', 'Show my latest reports'])


def refresh(conversation, case, state, *, polling=True):
    """A job is shared by a reporting month. A later request must not become this request's receipt."""
    from . import chat_reports as chat
    actor = conversation.actor
    month, kind, predecessor = state['period'], state['kind'], state['predecessor']
    job = ReportPreparation.objects.filter(pk=state['request_id'], actor=actor, case=case, period=month, kind=kind).first()
    rev = state['revision']
    if not job or job.revision != rev + int(job.state != 'queued'):
        return _unverified(state, 'This check has moved on to another revision.')
    if job.state in ('queued', 'running'):
        if (job.edition_id != predecessor or job.findings.get('corrects') != str(predecessor)
                or bool(job.findings.get('refresh_books')) != (state['action'] == READ)):
            return _unverified(state)
        return _waiting(case, state)
    progress = preparation.check(actor, case.pk, month, kind)
    if progress['state'] == 'failed':
        return _unverified(state, progress['message'])
    if job.findings.get('press'):   # no draft was made, and why; the why is out of date once the books are read again
        return _unverified(state, progress['message'] if preparation.failed_press(job) else
                           'No draft was made. The books have been read again since, so you can ask for it again.')
    if job.state == 'waiting':
        return _unverified(state, 'Finance needs more records before preparing a new version.')
    trail = Audit.objects.filter(case=case, actor=actor, data__period=month, data__report=kind)
    attempts = trail.filter(data__request=job.pk)
    start = attempts.filter(action='finance.preparation_correction_requested', data__revision=rev,
                            data__edition=predecessor, data__refresh_only=state['action'] == READ).first()
    if not start or not progress['edition'] or progress['edition'] != job.edition_id:
        return _unverified(state)
    completed = attempts.filter(pk__gt=start.pk, data__revision=rev+1, data__edition=job.edition_id)
    row = reports.source(actor, case.pk, job.edition_id)
    view = reports.read(actor, row)
    if not view['current'] or row.period != month or row.kind != kind:
        return _unverified(state)
    if state['action'] == REVISE:
        if (job.state != 'draft' or view['state'] != 'draft' or row.pk == predecessor
                or not completed.filter(action='finance.preparation_correction_drafted', data__previous=predecessor).exists()):
            return _unverified(state)
        return chat._edition(case, state, state['key'], view, refreshing=polling, message=(
            f"Finance prepared a separate draft. The approved v{state['version']} stays in history. "
            'Review the changes before submitting this new version for fresh approval.'))
    done = completed.filter(action='finance.preparation_correction_checked').first()
    access = report_ledger.inspect_current(actor, case, month, kind)
    reading = access[2] if access else None
    if (not done or job.state != 'approved' or row.pk != predecessor or not access
            or access[1] != state['connection'] or not report_ledger.usable(reading, access[1])
            or reading.pk == state['reading'] or reading.actor_id != actor.pk or not reading.payload.get('complete')
            or not trail.filter(pk__gt=start.pk, pk__lt=done.pk, action='finance.ledger_read',
                                data__reading=reading.pk, data__signature=reading.fingerprint).exists()):
        return _unverified(state, 'I couldn’t verify a new complete QuickBooks reading. The signed copy is unchanged.')
    through = reading.payload['through']
    message = (f"I verified a fresh QuickBooks reading through {through}. The approved v{row.version} is intact. "
               'Check the ledger proposals before changing the records.')
    reply = chat._edition(case, state, state['key'], view, refreshing=polling, message=message)
    reply.suggestions = ['Review ledger proposals', *reply.suggestions][:4]
    return reply
