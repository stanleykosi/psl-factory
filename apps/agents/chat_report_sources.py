"""A follow-up on one checked template. No remote calls, approvals or input writes."""

import re

from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404

from apps.finance import generation
from apps.finance.report_calculations import TITLES
from . import chat_report_book as workbook, chat_report_ledger as ledger
from .chat_report_intents import month_label, text
from .chat_types import Reply, link, metric


QUESTION = 'Where do I get the missing inputs?'
_RECORDS = (r'(?:(?:all|each of|each|the|these|those|my|our|missing|required|remaining|outstanding|other) )*'
            r'(?:records?|inputs?|files?|figures?|documents?|items?|numbers?|data|information|details|gaps?)')
_ASK = re.compile(
    r'(?:(?:and|so|ok|okay|please) )?(?:(?:can|could|would) you (?:tell|show) me )?(?:'
    r'where (?:do|can|should|would) (?:i|we) (?:get|find|source|obtain|collect|pull) (?:'
    + _RECORDS + r'|these|those|them|it)(?: from)?|'
    r'what (?:exactly )?(?:is|are|do (?:i|we|you) need for) (?:still )?missing(?: from (?:this|the) report)?|'
    r'(?:explain|break down|walk me through|help me with|show me) ' + _RECORDS + r'|'
    r'how (?:can|do|should) (?:i|we) (?:fill|resolve|fix|close|collect|supply|complete) ' + _RECORDS + r'|'
    r'who (?:can (?:supply|provide)|should (?:i|we) ask for) ' + _RECORDS + r'|'
    r'(?:what|which (?:of )?(?:those|these|inputs|records)) can (?:we |you )?(?:get from )?'
    r'(?:quick ?books|qbo)(?: (?:fill|supply|provide|cover)(?: in)?)?'
    r')(?: for (?:me|this|the report|this report))?(?: please)?'
)


def matches(question, state):
    return bool(state.get('stage') in ('gaps', 'preview') and state.get('input_pin') and not state.get('attachments')
                and _ASK.fullmatch(text(question)))


def _notes(conversation, case, state):
    """Keep the specialist's advice only when this exact ledger read may be seen."""
    if not ledger.available():
        return None
    try:
        snapshot = ledger._snapshot(conversation, case, state)
        view = snapshot.view
        if (view['state'] == 'ready' and snapshot.reading.payload.get('complete')
                and (not state.get('cutoff') or state['cutoff'] == view['through']) and view.get('guidance')):
            return snapshot
    except (PermissionDenied, ValidationError, Http404):
        pass
    return None


def guide(conversation, previous, key):
    from . import chat_reports as reports

    if not reports.current(conversation, previous):
        return reports._changed()
    state = dict(previous, key=str(key))
    case = reports._workspace(conversation, state['case_id'])
    run = generation.Run(case, state['period'], state['kind'], conversation.actor).calculate()
    if run.pin != state['input_pin']:
        return reports._changed()
    inputs = run.checklist()
    missing = [item for item in inputs if item['status'] != 'received']
    if not missing:
        return Reply('Every input is present. Check the remaining reconciliation findings and the reporting dates '
                     'before using the figures.', state=state, title='Input check', suggestions=[reports.REFRESH])

    notes = _notes(conversation, case, state)
    source = [reports._source(state)]
    messages = {}
    partial = workbook.interim(run.kind, state.get('cutoff'))
    lines = [f"{reports._label(case)} · {TITLES[run.kind]} · {month_label(run.period)}"]
    if partial:
        lines.append('This list describes the full month. I’ve excluded individual records and month-end amounts.')
    if notes:
        state['guide_pin'] = notes.pin
        messages = {item['source']: item['message'] for item in notes.view['guidance']}
        source.append(dict(label='Finance ledger reading', url=reports._url(state),
                           record={'field': 'finance_ledger_reading', 'pk': notes.reading.pk}))
        lines.append(f"I checked the Finance ledger reading through {notes.view['through']}. "
                     "The figures still need the supporting records below.")
    elif state.get('books', {}).get('available'):
        lines.append('QuickBooks can show posted totals. I still need these records to check how they belong in the report.')
    else:
        lines.append('Here’s what to collect for this template. Each item below is still open.')

    for i, item in enumerate(missing, 1):
        code = item['source']
        detail = workbook.NEXT[code]
        if not partial and item['status'] == 'incomplete' and item['gaps']:
            detail = item['gaps'][0] + ' ' + detail
        elif code in messages:
            detail = messages[code].replace(' below.', ' in the ledger review.')
        lines.append(f"{i}. {item['title']} · {workbook.input_window(run, item)}\n{detail}")

    links = [link('Check inputs', reports._url(state))]
    suggestions = [f"Upload {missing[0]['title']}"]
    if notes:
        if (notes.view.get('sales_review', {}).get('count') and notes.view.get('complete')
                and any(item['source'] == 'sales' for item in missing)):
            suggestions.insert(0, 'Review posted sales')
        suggestions.append(ledger.OPEN)
    if state['stage'] == 'preview':
        links.insert(0, reports._file(state, 'Download working copy'))
    else:
        suggestions.append(reports.PREVIEW)
    suggestions.append(reports.REFRESH)
    return Reply('\n\n'.join(lines), state=state, title='Where to get the inputs', status='Inputs needed',
                 suggestions=suggestions[:4], links=links, sources=source, upload_case_id=state['case_id'],
                 metrics=[metric('Still needed', len(missing)), metric('Already complete', len(inputs) - len(missing))])
