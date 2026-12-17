"""Coordinate the four native Finance preparations. Every decision stays per edition."""
import re

from django.db import transaction

from apps.finance import generation, preparation, reports
from apps.finance.report_calculations import TITLES, period_after, period_start
from apps.finance.report_models import ReportEdition

from . import chat_report_intents as language
from .chat_types import Reply

PACK = (r'month[ -]end (?:report(?:ing)? )?pack|(?:monthly|finance|financial) reporting pack|'
        r'all (?:four |4 )(?:monthly |finance |financial )?reports|all monthly finance reports')
CONFIRM = 'Confirm pack preparation'
CHECK = 'Check pack status'
STAGES = ('pack', 'pack_month', 'pack_workspace')


def _selection(q):
    # A pack's forecast belongs to the following month. Keep that period when opening by name.
    for i, title in enumerate(TITLES.values()):
        if re.fullmatch(r'(?:(?:open|show|show me|inspect|view) )?(?:the )?' +
                        re.escape(language.text(title)) + r'(?: report)?(?: please)?', q):
            return i
    return language.selection(q, len(TITLES))


def close_overview(q):
    """A dated, read-only month close is the same resource as the four-report pack."""
    if not language.has(r'clos(?:e|ing|ure)|month[ -]end', q):
        return False
    if not language.has(r'block\w*|stop\w*|missing|ready|readiness|pending|outstanding|left|status|gaps?|need', q):
        return False
    if (language.kind_for(q, {}) or language.has(
            r'if|would|compare|vs|suppose|explain|imagine|hypothetical|cash|profit|quickbooks|'
            r'projects?|accounts?|bank|invoices?|bills?|deals?|sales|clients?|jobs?|workspaces?|'
            r'upload|send|submit|approv\w*|cancel|reopen|sign off|payroll|ledger|transactions?', q)):
        return False
    request = language.intent(q, {})
    return bool(request.get('period') and not request.get('other') and not request.get('cutoff')
                and request['period'] < language.today_local().strftime('%Y-%m'))


def _billing(conversation):
    from . import chat_briefing, chat_invoice_readiness
    stages, partial = chat_invoice_readiness.available(conversation, chat_briefing._scope(conversation))
    return dict(items=[stage['text'] for stage in stages], partial=partial)


def matches(question, previous):
    q = language.text(question)
    stage = previous.get('stage')
    if language.has(PACK, q) or (stage not in ('note', 'confirm') and close_overview(q)):
        return True
    if stage not in STAGES or re.fullmatch(language.CANCEL, q):
        return False
    if stage == 'pack_month':
        return bool(language.intent(question, {}).get('time_explicit'))
    if stage == 'pack_workspace':
        return language.selection(q, len(previous['choices'])) is not None or q.startswith('workspace ')
    return (q in (CONFIRM.lower(), CHECK.lower(), 'status', 'check again', 'refresh the pack',
                  'start the pack', 'yes', 'go ahead', 'what is missing', "what's missing")
            or _selection(q) is not None)


def _rows(actor, case, month):
    for kind in TITLES:
        period = period_after(period_start(month), 1) if kind == 'forecast' else month
        progress = preparation.check(actor, case.pk, period, kind)
        latest = ReportEdition.objects.filter(case=case, period=period, kind=kind).order_by('-version').first()
        if latest:
            latest = reports.source(actor, case.pk, latest.pk)
        yield dict(kind=kind, period=period, progress=progress, edition=latest.pk if latest else None,
                   version=latest.version if latest else None, status=reports.status(latest) if latest else '',
                   edition_pin=latest.result.get('source_pin') if latest else None,
                   run=generation.Run(case, period, kind, actor))


def current(conversation, case, state):
    # Progress may advance between turns. Check access to both current and earlier source sets.
    if 'billing' in state and state['billing'] != _billing(conversation):
        return False
    for item in state['pack_rows']:
        if item['edition']:
            reports.source(conversation.actor, case.pk, item['edition'])
        run = generation.Run(case, item['period'], item['kind'], conversation.actor)
        if run.pin != item['pin']:
            return False
    return True


def dependency(run):
    if run.kind == 'forecast' and any(row['invoice'] for row in run.rows['plan']):
        label = language.month_label(period_after(period_start(run.period), -1))
        return (f'Uses {label} receivables v{run.debt.version} for expected payments' if run.debt else
                f'Expected payments from invoices need current, approved {label} receivables. '
                'Open the receivables report to check what is holding it up')
    if run.kind == 'units' and 'split' in run.batches and not run.batches['split']:
        return 'Shared costs need a breakdown by business unit'
    return ''


def _snapshot(actor, case, month):
    rows = []
    for entry in _rows(actor, case, month):
        run = entry.pop('run')
        if any(run.batches.values()):
            run.calculate()
        progress = entry.pop('progress')
        gaps = [item['title'] for item in run.checklist() if item['status'] != 'received']
        prior = entry.pop('edition_pin')
        entry['changed'] = bool(prior and prior != run.pin)
        entry['differences'] = [
            f"{check['label']} differs by ₦{check['difference']}. {check['action']}"
            for check in run.result['checks'] if not check['passed'] and check['difference'] is not None]
        entry['dependency'] = dependency(run)
        rows.append(dict(entry, pin=run.pin, gaps=gaps, revision=progress['revision'], job=progress['state']))
    return rows


def _eligible(row):
    # A stopped check can have an uncertain provider receipt. Investigate it separately.
    return not row['edition'] and row['job'] == 'idle'


def _show(case, month, rows, key, note=''):
    from .chat_reports import SAVED, _label
    lines = [f'{_label(case)} · {language.month_label(month)}. The cash forecast starts the following month.']
    if note:
        lines.append(note)
    for index, row in enumerate(rows, 1):
        title = TITLES[row['kind']]
        if row['kind'] == 'forecast':
            title += ' from ' + language.month_label(row['period'])
        parts = []
        if row['edition']:
            parts.append(f"v{row['version']} · {SAVED[row['status']]}")
        if row['job'] in ('queued', 'running', 'waiting', 'failed'):
            parts.append({'queued': 'queued', 'running': 'checking', 'waiting': 'waiting for inputs',
                          'failed': 'stopped, inspect before retrying'}[row['job']])
        if (_eligible(row) or row['job'] == 'waiting') and (row['gaps'] or not row['differences']):
            parts.append('Check ' + ', '.join(row['gaps']) if row['gaps'] else 'Inputs present, checks pending')
        if row['changed']:
            parts.append('The records changed since this version. Review the latest inputs before using it')
        if row.get('dependency'):
            parts.append(row['dependency'])
        if row['differences']:
            parts.extend(row['differences'][:3])
            if len(row['differences']) > 3:
                parts.append('Open the report for the remaining differences')
        lines.append(f'{index}. {title} — ' + '. '.join(parts))
    count = sum(_eligible(row) for row in rows)
    suggestions = [CHECK]
    if count:
        lines.append(f'I can start {count} new preparation{"s" if count != 1 else ""}. '
                     'Finance will resume automatically when missing inputs arrive. '
                     'Existing work stays in place. Nothing will be submitted or approved. '
                     f'Say “{CONFIRM}” to start.')
        suggestions.insert(0, CONFIRM)
    lines.append('Name a report to inspect the inputs, open its draft or check the next step.')
    return Reply('\n\n'.join(lines), title='Month-end pack', status='Review preparation' if count else 'Pack status',
                 suggestions=suggestions + ['Open ' + title for title in TITLES.values()],
                 state=dict(stage='pack', case_id=str(case.pk), period=month, pack_rows=rows, key=str(key)))


@transaction.atomic
def _start(conversation, case, previous, key):
    actor, month = conversation.actor, previous['period']
    case = preparation.scope(actor, case.pk, month, 'accounts', lock=True)
    rows = _snapshot(actor, case, month)
    if rows != previous['pack_rows']:
        return _show(case, month, rows, key, 'The records or progress changed. I started nothing. Review this update first.')
    started = []
    for row in rows:
        if _eligible(row):
            progress = preparation.request_run(actor, case.pk, row['period'], row['kind'])
            row.update(job=progress['state'], revision=progress['revision'])
            started.append(TITLES[row['kind']])
    note = ('Queued ' + ', '.join(started) + '. Check progress here before review.' if started
            else 'No new preparation is needed. I left the current work in place.')
    return _show(case, month, rows, key, note)


def _open(conversation, case, item, key):
    from . import chat_reports as chat
    actor, kind, period = conversation.actor, item['kind'], item['period']
    request = dict(kind=kind, period=period, case_id=str(case.pk), action='status')
    progress = preparation.check(actor, case.pk, period, kind)
    if progress['state'] in ('queued', 'running', 'failed', 'waiting'):
        return chat._progress_reply(conversation, case, request, key, progress)
    latest = ReportEdition.objects.filter(case=case, period=period, kind=kind).order_by('-version').first()
    if latest:
        return chat._edition(case, request, key, reports.read(actor, reports.source(actor, case.pk, latest.pk)))
    return chat._readiness(conversation, case, request, key, generation.Run(case, period, kind, actor).calculate())


def handle(conversation, question, previous, key):
    from . import chat_reports as chat
    q = language.text(question)
    overview = close_overview(q)
    new = language.has(PACK, q) or overview
    if not new and previous.get('stage') == 'pack':
        case = chat._workspace(conversation, previous['case_id'])
        selected = _selection(q)
        if selected is not None:
            return _open(conversation, case, previous['pack_rows'][selected], key)
        if q == CONFIRM.lower():
            return _start(conversation, case, previous, key)
        month = previous['period']
    else:
        selecting = not new and previous.get('stage') == 'pack_workspace'
        request = previous if selecting else language.intent(question, {})
        month = request.get('period', '')
        if (not month or month >= language.today_local().strftime('%Y-%m') or request.get('other')
                or request.get('cutoff') or not month.startswith('20')):
            return Reply('Which completed month should I check for all four reports?',
                         title='Month-end pack', state=dict(stage='pack_month', key=str(key)),
                         suggestions=['Last month', 'Two months ago'])
        # Do not infer the whole pack workspace from just one report's records.
        target = dict(period=month, kind='accounts', action='summary')
        before = dict(previous, stage='workspace') if selecting else {}
        if not selecting and not language.has('workspace|project', q) and conversation.scope != 'project':
            home = chat._home(conversation)
            if home and chat._cases(conversation).filter(pk=home).exists():
                before = dict(case_id=home)
            else:
                q = 'which workspace'
        case = chat._choose_workspace(conversation, target, before, q, key)
        if isinstance(case, Reply):
            if case.state.get('stage') == 'workspace':
                case.state.update(stage='pack_workspace')
                case.title = 'Month-end pack'
            return case
    rows = _snapshot(conversation.actor, case, month)
    reply = _show(case, month, rows, key)
    if overview and conversation.scope == 'department':
        from . import chat_books
        billing = _billing(conversation)
        if billing['items'] or billing['partial']:
            reply.state['billing'] = billing
            more = ' · partial list' if billing['partial'] else ''
            reply.answer += '\n\nReady for invoice preparation' + more
            for stage in billing['items']:
                reply.answer += '\n- ' + stage
        if any(row['gaps'] for row in rows):
            reply.answer += '\n\nI can also prepare a private draft with gaps marked. Which report should I open?'
        chat_books.warm_close(conversation, month)
    return reply
