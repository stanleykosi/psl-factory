"""Conversational review of the Finance coordinator's exact, dated ledger proposals.

The native service owns all classification options, account identities, amount
signs, input versioning and permissions. Chat never queries the provider here.
"""
import hashlib
import re
from dataclasses import dataclass
from decimal import Decimal
from urllib.parse import urlencode

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection, transaction
from django.db.migrations.recorder import MigrationRecorder
from django.http import Http404

from apps.core.presentation import workspace_name
from apps.documents.contracts import digest
from apps.finance import generation, preparation, report_gaps, report_inputs, report_models, reports, revenue
from apps.finance.report_calculations import TITLES
from apps.finance.report_books import Book
from apps.finance.report_layout import Layout

from .chat_report_book import interim
from .chat_report_intents import month_label, text
from .chat_types import Reply, link, metric


OPEN = 'Review ledger proposals'
REFRESH = 'Refresh ledger proposals'
CONFIRM_READ = 'Confirm ledger refresh'
PREVIEW = 'Preview ledger input'
CONFIRM = 'Confirm ledger input'
RECHECK = 'Check report inputs again'
SIGNED_RECHECK = 'Recheck signed sources'
CORRECTED_DRAFT = 'Prepare a corrected draft'
POSTED_SALES = 'Review posted sales'
CORRECTION = 'Confirm ledger correction for v'
CLEAR = 'Clear ledger choices'
SUGGESTED = 'Use suggested mappings'
PAGE = 6
LABELS = {
    'costs': 'Expense schedule',
    'position': 'Balance schedule',
    'control': 'Receivables control',
    'banks': 'Opening bank balances',
}
ALIASES = {
    'costs': r'(?:expenses?|costs?)(?: and other income)?(?: schedule)?',
    'position': r'(?:balance|position|balance sheet|opening and closing balance)s?(?: schedule)?',
    'control': r'(?:receivables?|customer debt|ledger) control(?: schedule)?',
    'banks': r'(?:opening |available )?bank(?: balances?| schedule)|cash availability',
}
LEDGER = r'(?:ledger|company books?|quick ?books?|qbo)'
START = re.compile(r'^(?:(?:chidi,?|please|can you|could you|would you) )*'
                   r'(review|show|open|check|refresh|reload|read|inspect)(?: me)? (?:the |my |our )?'
                   r'(?:report )?' + LEDGER + r' (?:(?:report )?(?:proposals?|schedules?|inputs?)|'
                   + '|'.join(ALIASES.values()) + r')\b', re.I)


DOWNLOAD = re.compile(
    r'(?:(?:please|can (?:i|you)|could (?:i|you)|would you) )*'
    r'(?:(?:download|export|get|show|give)(?: me)? (?:the |my |this |that |a )?'
    r'(?:(?:quick ?books? |qbo |ledger |excel |proposal |review |schedule ){0,3}'
    r'(?:review sheet|spreadsheet|sheet|workbook|excel file|xlsx|schedule|ledger review)|'
    r'ledger proposals?)|download|export)(?: please)?')
EDIT = re.compile(
    r'^(?:(?:choose|select|include|remove|exclude|use|clear) (?:rows?|accounts?)\b|'
    r'(?:(?:map|classify|set|assign) )?(?:row|account) .+? (?:to|as) |'
    r'show (?:(?:codes|options) for )?row \d{1,4}$|(?:reset|clear) selections$|use previous selection$)')


def _confirmation(state):
    return CORRECTION + str(state['version']) if state.get('corrects') else CONFIRM


def _confirms(question, state):
    if state.get('stage') != 'ledger' or state.get('step') != 'confirm':
        return False
    if state.get('corrects'):
        return bool(state.get('version') and
                    ' '.join(question.split()).casefold().removesuffix('.') == _confirmation(state).casefold())
    return text(question) == text(CONFIRM)


def matches(question, previous=None):
    """Route specific schedule requests without intercepting ordinary ledger lookups."""
    q = text(question)
    if START.match(q) and re.search(r'\b(?:proposals?|schedules?|inputs?)\b', q):
        return True
    if (previous or {}).get('stage') != 'ledger' or q in (
            text(RECHECK), text(SIGNED_RECHECK), text(CORRECTED_DRAFT), text(POSTED_SALES)):
        return False
    if q.startswith(text(CORRECTION)):
        return True
    if DOWNLOAD.fullmatch(q) or EDIT.match(q) or q.isdigit() and previous.get('step') == 'menu':
        return True
    if q in (text(OPEN), text(REFRESH), text(CONFIRM_READ), text(PREVIEW), text(CONFIRM), text(CLEAR),
              text(SUGGESTED), 'show next rows', 'next', 'next page', 'previous', 'previous page',
              'show previous rows', 'show ledger options', 'show available codes', 'change review note',
              'cancel', 'yes', 'go ahead', 'no', 'confirm', 'proceed', 'check again', 'show selections'):
        return True
    if any(re.fullmatch(r'(?:review |open |show )?(?:the )?' + pattern, q) for pattern in ALIASES.values()):
        return True
    if previous.get('step') != 'note':
        return False
    if re.match(r'^(?:review note|note|reason)\s*[:=]', q):
        return True
    # A new question or tool request must not become a proposed financial review note.
    return ('?' not in question
            and not re.match(r'^(?:please|can|could|may|would|should|do|does|is|are|who|when|what|why|where|how|'
                             r'check|show|open|view|inspect|read|use|select|give|get|tell|run|explain|compare|'
                             r'record|capture|request|log|create|send|pay|update|change|edit|draft|build|'
                             r'summarise|summarize|list|find|review|quick ?books?|qbo)\b', q)
            and not re.search(r'\b(?:start|generate|prepare|approve|submit|return|upload|refresh|download|'
                              r'check report inputs|cancel)\b', q))


def needs_worker(question, previous):
    return _confirms(question, previous)


def available():
    """Safe during the handoff between the chat and native Finance releases."""
    return bool(hasattr(generation, 'active_inputs') and hasattr(report_models, 'ReportLedgerReading')
                and MigrationRecorder(connection).migration_qs.filter(app='finance', name='0097_report_ledger').exists())


def unavailable():
    return Reply('Ledger review is not available here yet. I can still check the report inputs.',
                 title='Ledger review', status='Unavailable', suggestions=['Generate a report'])


def command(question):
    start = START.match(text(question))
    return 'ledger_refresh' if start and start[1].lower() in ('refresh', 'reload', 'read') else 'ledger_review'


def preflight(conversation, case, run, cutoff):
    if not run.missing or not available():
        return ''
    from apps.finance import ledger_schedules, report_ledger

    if not any(run.missing.get(s) for s in ledger_schedules.SOURCES[run.kind]):
        return ''
    access = report_ledger.inspect_current(conversation.actor, case, run.period, run.kind)
    if not access:
        return ''
    if report_ledger.usable(access[2], access[1]):
        return OPEN if not interim(run.kind, cutoff) or access[2].payload['through'] == cutoff else ''
    if interim(run.kind, cutoff):
        return ''
    edition = reports.active(case, run.period).get(run.kind)
    status = reports.status(edition) if edition else None
    if status in ('submitted', 'approved'):
        return OPEN if status == 'approved' else ''
    return REFRESH


@dataclass
class Snapshot:
    view: dict
    active: dict
    reading: object
    editions: dict
    pin: str
    signed: dict
    layout: object


def _approval(actor, rows, kind):
    """Only the current, accessible signed edition can be a correction target."""
    row = rows.get(kind)
    if row and reports.status(row) == 'approved':
        view = reports.read(actor, row, rows=rows)  # Checks access to each underlying invoice project.
        return dict(corrects=str(row.pk), version=row.version, pin=view['pin'], stale=view['stale'])
    return {}


def _target(state):
    return {k: state[k] for k in ('corrects', 'version') if k in state}


def _snapshot(conversation, case, state):
    from apps.finance import report_ledger

    kind, period, actor = state['kind'], state['period'], conversation.actor
    if (conversation.persona != 'chidi' or not actor.is_active or str(case.pk) != state['case_id']
            or conversation.scope == 'project' and conversation.case_id != case.pk
            or (conversation.case.tenant, conversation.case.synthetic) != (case.tenant, case.synthetic)
            or not revenue.finance_cases(actor, True).filter(pk=case.pk).exists()):
        raise PermissionDenied
    cfg, _, grant = report_ledger.grant(actor, case)
    active = generation.active_inputs(case, period, kind)
    view = report_ledger.present(actor, case, period, kind, active)
    if not view:
        raise PermissionDenied
    reading = report_ledger.latest(case, period, kind)
    if view['state'] == 'ready' and (
            not report_ledger.usable(reading, grant) or view['reading'] != reading.pk):
        raise ValidationError('The accounting read changed during review.')
    kinds = ('accounts', 'units') if kind in ('accounts', 'units') else (kind,)
    rows = reports.active(case, period)
    editions = {k: [r.pk, r.version, reports.status(r)] for k, r in rows.items() if k in kinds}
    approval = _approval(actor, rows, kind)
    layout = report_ledger.layout_for(case, cfg) if view.get('has_layout') and kind == 'accounts' else None
    inputs = {k: b.pk if b else None for k, b in active.items()}
    signature = digest(['chat/ledger/1', str(conversation.pk), actor.pk, str(case.pk), workspace_name(case),
                        period, kind, state.get('cutoff', ''), grant, view.get('pin'), view['state'],
                        reading.pk if reading else None, inputs, editions])
    if approval:
        signature = digest([signature, approval])
    return Snapshot(view, active, reading, editions, signature, _target(approval), layout)


def _validated(conversation, case, state):
    snapshot = _snapshot(conversation, case, state)
    if state.get('ledger_pin') != snapshot.pin or (
            state.get('stage') == 'ledger' and _target(state) != snapshot.signed):
        raise ValidationError('The schedule changed.')
    return snapshot


def current(conversation, case, state):
    if not available():
        return False
    try:
        if state.get('step') == 'saved':
            from apps.finance import report_ledger
            _, _, grant = report_ledger.grant(conversation.actor, case)
            if _target(state):
                approval = _approval(conversation.actor, reports.active(case, state['period']), state['kind'])
                # The saved input can itself make the approved source stale.
                if _target(state) != _target(approval):
                    return False
            batch = report_inputs.current(case, state['period']).get(state['source'])
            return bool(batch and batch.pk == state['batch'] and grant == state['grant']
                        and report_models.ReportLedgerSource.objects.filter(
                            batch=batch, reading_id=state['reading']).exists())
        _validated(conversation, case, state)
        return True
    except (PermissionDenied, ValidationError, Http404, KeyError, ValueError):
        return False


def _rows(snapshot, source):
    return [row for row in snapshot.view['rows'] if row['source'] == source]


def _heading(state):
    label = LABELS.get(state.get('source'), 'Ledger proposals')
    return f"{label} · {month_label(state['period'])}"


def _message(state, case, copy, status, suggestions, *, metrics=()):
    url = '/finance/reports?' + urlencode(dict(case=state['case_id'], period=state['period'], generate=state['kind']))
    links = [link('Open Finance review', url)]
    if state.get('source') and state.get('step') in ('edit', 'note', 'confirm', 'inspect'):
        links.insert(0, link('Download review sheet', f"/api/v1/assistant/turns/{state['key']}/download", True))
    sources = []
    if state.get('reading'):
        sources.append(dict(label='Finance ledger reading', url=url,
                            record={'field': 'finance_ledger_reading', 'pk': state['reading']}))
    return Reply(workspace_name(case) + ' · ' + TITLES[state['kind']] + '\n\n' + copy, state=state,
                 title=_heading(state), status=status, links=links, metrics=list(metrics),
                 sources=sources, suggestions=list(suggestions)[:4])


def _source(q, sources):
    for name in sources:
        if re.fullmatch(r'(?:(?:review|open|show|choose) )?(?:the )?' + ALIASES[name], q):
            return name
    if START.match(q):
        return next((s for s in sources if re.search(r'\b' + ALIASES[s] + r'\b', q)), '')
    return ''


def _menu(state, case, snapshot):
    view = snapshot.view
    state.update(step='menu')
    lines = [view['message'], *view['summaries'], f"Read on {view['observed']}."]
    suggestions = []
    for i, item in enumerate(view['schedules'], 1):
        source = item['source']
        count = len(_rows(snapshot, source))
        label = LABELS[source]
        active = snapshot.active.get(source)
        status = f"Current input v{active.version}." if active else 'No current input.'
        if item['accepted']:
            status += ' Finance has already used this reading.'
        lines.append(f"{i}. {label} · {count} accounts. {status}\n{item['guidance']}")
        if count:
            suggestions.append('Review ' + label.lower())
    sales = view.get('sales_review')
    whole = not interim(state['kind'], state.get('cutoff'))
    if whole and view['complete'] and sales and sales['count'] > 0:
        lines.append(sales['message'])
        suggestions.append(POSTED_SALES)
    if state.get('corrects'):
        lines.append(f"Signed v{state['version']} stays unchanged. A corrected schedule is a separate input.")
        if whole:
            suggestions.append(SIGNED_RECHECK)
    elif snapshot.editions.get(state['kind'], [None])[-1] != 'submitted':
        suggestions.append(REFRESH)
    lines.append('Open a schedule to check the individual accounts. No Finance input has changed.')
    return _message(state, case, '\n\n'.join(lines), 'Ledger proposals', [*suggestions, RECHECK])


def _money(value):
    if value is None:
        return 'Unknown'
    return f'₦{Decimal(value):,.2f}'


def _changes(state):
    return {choice['ref']: choice for choice in state.get('selection', [])}


def _mapping(choice):
    return ' · '.join(filter(None, (choice['code'], choice['unit']))) or 'Selected'


def _row_text(row, index, state, changes, *, details=False):
    label = f"{index}. {row['number'] or 'No number'} · {row['name']} · {row['category']}"
    if state['source'] == 'costs':
        months = row['months']
        words = row.get('months_words') or [''] * len(months)
        shown = [_money(v) + (f' ({said})' if said else '') for v, said in zip(months, words)]
        if details:
            figures = ' · '.join(f"{month_label(state['period'][:4] + f'-{n:02}')} {v}" for n, v in enumerate(shown, 1))
        else:
            figures = f"{month_label(state['period'])} {shown[-1] if shown else 'Unknown'}"
    elif state['source'] == 'position':
        said = f" ({row['opening_words']})" if row['opening_words'] else ''
        figures = f"Opening {_money(row['opening'])}{said} · Closing {_money(row['closing'])}"
    else:
        figures = 'Balance ' + _money(row['closing'])
    choice = changes.get(row['ref'])
    if choice:
        note = 'Your choice · ' + _mapping(choice)
    elif row['reused'] or row['code']:
        note = ('Previous choice' if row['reused'] else 'Proposed') + ' · ' + _mapping(row)
    else:
        note = 'Unassigned' if row['options'] else 'Not selected'
    if row['comparison'] == 'different':
        note += ' · differs from the reference workbook'
    return f'{label}\n{figures} · {note}'


def _needs_unit(code):
    from apps.finance import ledger_schedules as schedules
    return code and code not in schedules.COMPANY_ONLY and code != schedules.PAY_GROUP


def _complete(source, choice):
    return bool(choice and (source != 'costs' or not _needs_unit(choice['code']) or choice['unit']))


def _row(rows, key, literal):
    if key.startswith('row'):
        if literal.isdigit() and len(literal) < 5 and 1 <= int(literal) <= len(rows):
            return rows[int(literal) - 1]
    else:
        hits = [row for row in rows if row['number'] and row['number'].casefold() == literal.casefold()]
        if len(hits) == 1:
            return hits[0]
    raise ValidationError('I need an exact, unique account number or the row number shown here.')


def _option(value, options):
    def simplify(s):
        return ' '.join(s.lower().replace('_', ' ').replace('-', ' ').split())
    matches = [o for o in options if simplify(o) == simplify(value)]
    if len(matches) != 1:
        raise ValidationError('Choose a listed classification or team. Ask for the options for that row.')
    return matches[0]


def _edit(q, source, rows, choices):
    from apps.finance import ledger_schedules as schedules

    if q in (text(CLEAR), 'reset selections', 'clear selections'):
        choices.clear()
        return
    if q in (text(SUGGESTED), 'use previous selection'):
        for row in rows:
            if row['ref'] in choices or not (row['reused'] or row['code']):
                continue
            if q == 'use previous selection' and not row['reused']:
                continue
            if source in ('banks', 'control') and not row['reused']:
                continue
            choices[row['ref']] = dict(ref=row['ref'], code=row['code'], unit=row['unit'])
        return
    selected = re.fullmatch(r'(include|select|choose|use|exclude|remove|clear) (rows?|accounts?)\s+(.+)', q)
    if selected:
        removing = selected[1] in ('exclude', 'remove', 'clear')
        if not removing and source in ('costs', 'position'):
            raise ValidationError('Give a classification for each account. You can use the listed suggestions.')
        for token in re.split(r'\s*,\s*|\s+and\s+', selected[3]):
            row = _row(rows, selected[2], token)
            if removing:
                choices.pop(row['ref'], None)
            else:
                choices[row['ref']] = dict(ref=row['ref'], code='', unit='')
        return
    match = re.fullmatch(r'(?:(?:classify|map|set|assign) )?(row|account) (.+?) (?:as|to) (.+?)(?: (?:for|in) (.+))?', q)
    if not match or source not in ('costs', 'position'):
        raise ValidationError('Use the row numbers or exact account numbers shown here.')
    row = _row(rows, match[1], match[2])
    code = _option(match[3], row['options'])
    unit = ''
    if match[4]:
        if source != 'costs' or not _needs_unit(code):
            raise ValidationError('This classification does not take a business unit.')
        unit = _option(schedules.SHARED if match[4] == 'shared' else match[4], (*report_inputs.UNITS, schedules.SHARED))
    choices[row['ref']] = dict(ref=row['ref'], code=code, unit=unit)


def _page(state, case, snapshot, *, message='', details=None):
    source = state['source']
    rows = _rows(snapshot, source)
    schedules = snapshot.view['schedules']
    prompt = next(row['guidance'] for row in schedules if row['source'] == source)
    choices = _changes(state)
    submitted = snapshot.editions.get(state['kind'], [None])[-1] == 'submitted'
    locked = not snapshot.view['complete'] or interim(state['kind'], state.get('cutoff')) or submitted
    state['step'] = 'inspect' if locked else 'edit'
    state.pop('note', None)
    state.pop('confirmation', None)
    lines = [s for s in (message, prompt, f"Ledger amounts through {snapshot.view['through']} · NGN, accrual basis.") if s]
    if not rows:
        return _message(state, case, 'No eligible accounts in this reading. Check the other report inputs.',
                        'No eligible accounts', [OPEN, RECHECK])
    start = max(0, min(state.get('page', 0), (len(rows) - 1) // PAGE)) * PAGE
    state['page'] = start // PAGE
    suggestions = []
    if details is not None:
        row = rows[details]
        lines.append(_row_text(row, details + 1, state, choices, details=True))
        if row['options']:
            lines.append('Available codes · ' + ', '.join(row['options']))
    else:
        lines.extend(_row_text(row, n, state, choices) for n, row in enumerate(rows[start:start+PAGE], start + 1))
    if snapshot.signed and not locked:
        lines.append(f"You're reviewing a correction to the source for signed v{state['version']}. "
                     'The signed workbook and approval stay unchanged.')
    if locked:
        lines.append('This report is under review. Return it before changing an input.' if submitted else
                     'This view is read-only. Review a complete month before changing an input.')
    elif source in ('control', 'banks'):
        lines.append('Choose exact balances, for example “Include rows 1, 3” or “Exclude row 1”. '
                     'Only selected accounts will be used.')
    else:
        lines.append('Review every row. Use “Map row 1 to rent for SaaS” for an operating cost. '
                     'For shared costs use “for @shared”. Choose payroll to leave staff costs with HR.'
                     if source == 'costs' else
                     'Review every row. Use “Map row 1 to bank” with the correct code for that account.')
        index = next((i for i, r in enumerate(rows, 1) if not _complete(source, choices.get(r['ref']))), None)
        if index:
            suggestions.append(f'Show options for row {index}')
    if not locked:
        if any(row['ref'] not in choices and (row['code'] or row['reused']) for row in rows):
            suggestions.append(SUGGESTED if source in ('position', 'costs') else 'Use previous selection')
            lines.append('Applying suggestions uses all matching rows in this schedule and keeps your existing choices.')
        suggestions.append(PREVIEW)
    if start + PAGE < len(rows):
        suggestions.append('Show next rows')
    if start:
        suggestions.append('Show previous rows')
    suggestions.append(OPEN)
    done = sum(_complete(source, choice) for choice in choices.values())
    return _message(state, case, '\n\n'.join(lines), 'Read only' if locked else 'Review accounts', suggestions,
                    metrics=[metric('Complete choices', f'{done} of {len(rows)}', LABELS[source])])


def _input(snapshot, state):
    """Use the precise native row selection, sign rules and CSV validator before asking for confirmation."""
    from apps.finance import ledger_schedules as schedules, report_gaps, report_ledger
    if interim(state['kind'], state.get('cutoff')):
        raise ValidationError('Review the full period before using the ledger as a source.')
    if snapshot.editions.get(state['kind'], [None])[-1] == 'submitted' or _target(state) != snapshot.signed:
        raise ValidationError('Reopen the current report before changing its inputs.')
    source = state['source']
    case = snapshot.reading.case
    past = report_ledger.previous_choices(case, state['period'], snapshot.reading.grant, schedules.SOURCES[state['kind']])
    maps, pools = report_gaps.year_rules(case, state['period']) if 'costs' in schedules.SOURCES[state['kind']] else ({}, {})
    raw, selected = schedules.materialise(snapshot.reading, source, state.get('selection', []), layout=snapshot.layout,
                                          by_month=maps, pools=pools, manual=True, past=past.get(source))
    rows = report_inputs.parse(source, state['period'], SimpleUploadedFile(source + '.csv', raw), raw, from_books=True)
    batch = snapshot.active.get(source)
    data = dict(source=source, selection=state['selection'], note=state.get('note', ''), confirmed=True,
                prior=str(batch.pk if batch else 0), pin=snapshot.view['pin'])
    if snapshot.signed:
        data['corrects'] = snapshot.signed['corrects']
    signature = digest([state['ledger_pin'], data, hashlib.sha256(raw).hexdigest(), selected])
    return data, rows, signature, selected


def _preview(state, case, snapshot):
    source = state['source']
    data, rows, signature, _ = _input(snapshot, state)
    available = _rows(snapshot, source)
    batch = snapshot.active.get(source)
    count = len(data['selection'])
    lines = [f"{count} of {len(available)} accounts · {len(rows):,} input records · through {snapshot.view['through']}.",
             (f"This replaces the entire {LABELS[source].lower()} input v{batch.version} with v{batch.version + 1}."
              if batch else 'This creates the first input version for this schedule.')]
    if source in ('banks', 'control'):
        total = sum(Decimal(row['amount']) for row in rows)
        lines.append(f'Balance selected · {_money(total)}. Excluded accounts · {len(available) - count}.')
    if source == 'costs':
        lines.append('Management accounts and business-unit financials share these costs. '
                     'Payroll selections are excluded from this expense input.')
        months = sorted({row['date'][:7] for row in rows})
        lines.append('Months with amounts · ' + ', '.join(months))
        missing = [month for month in _months(state) if month not in months]
        if missing:
            lines.append('No amounts in this selection for ' + ', '.join(missing) + '. These months still need records.')
    if source == 'position':
        for row in rows:
            if row['reference'] == 'GL-prior-result':
                lines.append('Finance includes the prior-year result of ' + _money(row['amount']) + ' in opening equity.')
    if source in ('costs', 'position'):
        lines.append('The amounts below use QuickBooks signs. The Proposed input sheet shows the exact dates and '
                     'signed amounts Finance will save.')
    impacts = [f"{TITLES[kind]} v{version} · {status}" for kind, (_, version, status) in snapshot.editions.items()
               if source == 'costs' or kind == state['kind']]
    if impacts:
        lines.append('Existing reports affected · ' + ', '.join(impacts) + '. Their sources may need a fresh review.')
    if snapshot.signed:
        lines.append(f"Signed report v{state['version']} and its approval stay unchanged. "
                     "Any corrected draft will need separate submission and approval.")
    choices = _changes(state)
    selected = [(i, row) for i, row in enumerate(available, 1) if row['ref'] in choices]
    lines.extend(_row_text(row, i, state, choices) for i, row in selected[:PAGE])
    if count > PAGE:
        lines.append(f'The review sheet lists all {count} selected accounts and their classifications.')
    lines.append('Saving this Finance input can resume waiting preparations. It does not post to QuickBooks or approve a report.')
    if not data['note']:
        state.update(step='note')
        lines.append('What note or supporting reference should I record for this review?')
        return _message(state, case, '\n\n'.join(lines), 'Review note needed', ['Show selections', 'Cancel'])
    state.update(step='confirm', confirmation=signature)
    phrase = _confirmation(state)
    lines.extend(['Review note · ' + data['note'], f'Reply “{phrase}” to save or “Cancel” to leave the input unchanged.'])
    return _message(state, case, '\n\n'.join(lines), 'Your confirmation', [phrase, 'Change review note', 'Cancel'])


def _changed(state):
    minimal = {name: state[name] for name in ('kind', 'period', 'case_id', 'cutoff', 'key') if state.get(name)}
    return Reply('I couldn’t verify the exact proposal against the current report, grant and account selections. '
                 'No new input was confirmed. Open the current ledger before continuing.',
                 title='Review paused', status='Check current records', state=dict(minimal, stage='ready'),
                 suggestions=[OPEN, RECHECK])


@transaction.atomic
def _accept(conversation, case, state):
    from apps.finance import report_ledger

    actor = conversation.actor
    locked = preparation.scope(actor, case.pk, state['period'], state['kind'], lock=True)
    snapshot = _validated(conversation, locked, state)
    body, records, signature, selected = _input(snapshot, state)
    if (not body['note'] or len(body['note']) > 800 or signature != state.get('confirmation')
            or state.get('step') != 'confirm'):
        raise ValidationError('Review this selection again.')
    from .chat_operations import EXTERNAL_RESERVATION, begin_effect
    begin_effect(EXTERNAL_RESERVATION, locked.pk)
    batch = report_ledger.accept(actor, locked.pk, state['period'], state['kind'], body)
    receipt = report_models.ReportLedgerSource.objects.filter(batch=batch, reading=snapshot.reading).first()
    if (not receipt or receipt.selection != selected or receipt.reason != body['note']
            or batch.actor_id != actor.pk or batch.records != records or batch.source != state['source']):
        raise ValidationError('The saved source did not match the proposed input.')
    saved = {name: state[name] for name in ('stage', 'kind', 'period', 'case_id', 'source', 'key', 'reading')}
    saved.update(step='saved', batch=batch.pk, grant=snapshot.reading.grant, **snapshot.signed)
    next_steps = [RECHECK, 'Check report status', OPEN]
    message = 'Check the remaining inputs and reconciliations before report review.'
    if snapshot.signed:
        next_steps.insert(0, CORRECTED_DRAFT)
        message = (f"Signed report v{saved['version']} and its approval remain unchanged. "
                   "A corrected draft needs its own review.")
    return _message(saved, case, f"Finance saved {LABELS[batch.source].lower()} v{batch.version} with "
                    f"{len(records):,} records from the reading through {snapshot.view['through']}. "
                    "QuickBooks is unchanged. " + message, 'Ledger input saved', next_steps)


def _edit_page(state, case, snapshot, q, question):
    source = state['source']
    rows = _rows(snapshot, source)
    step = state.get('step')
    if DOWNLOAD.fullmatch(q) and rows:
        copy = 'The review sheet lists the source accounts and your current choices.'
        if step in ('note', 'confirm'):
            copy += ' The Proposed input tab shows the exact Finance rows.'
        if step == 'note':
            copy += ' Add a short review note or reference when you are ready.'
        suggestions = {'note': ['Show selections', 'Cancel'],
                       'confirm': [_confirmation(state), 'Change review note', 'Cancel'],
                       'inspect': [OPEN, RECHECK]}.get(step, [PREVIEW, OPEN])
        return _message(state, case, copy, 'Ledger review sheet', suggestions)
    details = re.fullmatch(r'show (?:(?:options|codes) for )?row (\d{1,4})', q)
    if details and 1 <= int(details[1]) <= len(rows):
        return _page(state, case, snapshot, details=int(details[1]) - 1)
    if q in ('show next rows', 'next', 'next page', 'previous', 'previous page', 'show previous rows'):
        state['page'] = state.get('page', 0) + (-1 if 'previous' in q else 1)
        return _page(state, case, snapshot)
    if step == 'inspect' or not rows:
        return _page(state, case, snapshot)
    if step in ('note', 'confirm') and (
            q in ('yes', 'go ahead', 'confirm', 'proceed', text(CONFIRM)) or q.startswith(text(CORRECTION))):
        return _preview(state, case, snapshot)
    if q in ('show selections', 'show ledger options', 'show available codes', 'check again'):
        return _page(state, case, snapshot)
    if q in (text(PREVIEW), 'change review note'):
        state.pop('note', None)
        state.pop('confirmation', None)
        return _preview(state, case, snapshot)
    if step == 'note' and not re.match(
            r'^(?:use|include|select|choose|exclude|remove|clear|reset|map|assign|classify|row|account|set)\b', q):
        note = re.sub(r'^(?:review note|note|reason)\s*[:=]\s*', '', question.strip(), flags=re.I)
        if (not note or len(note) > 800 or text(note) in ('ok', 'please', 'done', 'confirm', 'cancel')
                or any(ord(c) < 32 for c in note)):
            return _message(state, case, 'Give a review reference or short explanation of up to 800 characters.',
                            'Review note needed', ['Cancel'])
        state['note'] = note
        return _preview(state, case, snapshot)
    choices = _changes(state)
    for instruction in re.split(r'[;\n]+', q):
        _edit(instruction.strip(), source, rows, choices)
    state['selection'] = [choices[row['ref']] for row in rows if row['ref'] in choices]
    state.pop('note', None)
    state.pop('confirmation', None)
    return _page(state, case, snapshot, message='I updated your choices. Nothing has been saved.')


def handle(conversation, case, request, question, previous, key):
    """Only the explicit final phrase can reach accept. All other mutations are native queue requests."""
    if not available():
        return unavailable()
    q = text(question)
    continuing = (previous.get('stage') == 'ledger' and previous.get('step') != 'saved'
                  and not START.match(q))
    if continuing:
        state = dict(previous, key=str(key))
        if any(state.get(k) != request.get(k) for k in ('case_id', 'kind', 'period')):
            return _changed(state)
    else:
        state = {k: request[k] for k in ('case_id', 'period', 'kind', 'cutoff', 'day_explicit') if request.get(k)}
        state.update(stage='ledger', key=str(key))
    try:
        if continuing and _confirms(question, state):
            return _accept(conversation, case, state)
        snapshot = _validated(conversation, case, state) if continuing else _snapshot(conversation, case, state)
        state.update(ledger_pin=snapshot.pin, **snapshot.signed)
        view = snapshot.view
        refresh = request['action'] == 'ledger_refresh' or state.get('step') == 'refresh'
        if refresh or q == text(CONFIRM_READ) or view['state'] != 'ready':
            if snapshot.signed or snapshot.editions.get(state['kind'], [None])[-1] == 'submitted':
                state.update(step='pending')
                state.pop('confirmation', None)
                state.pop('note', None)
                if snapshot.signed:
                    whole = not interim(state['kind'], state.get('cutoff'))
                    copy = (f"Report v{state['version']} is signed. No refresh has started. "
                            "A separate source recheck leaves the signed workbook and its approval intact.")
                    if not whole:
                        copy += ' Open the full month for that check.'
                    return _message(state, case, copy, 'Signed report',
                                    [SIGNED_RECHECK, RECHECK] if whole else [RECHECK])
                return _message(state, case, 'This report is under review. Return it before refreshing its inputs.',
                                'Read only', [RECHECK])
        if continuing and state.get('step') == 'refresh' and q == text(CONFIRM_READ):
            from .chat_reports import _progress_reply
            progress = preparation.request_run(conversation.actor, case.pk, state['period'], state['kind'], refresh_books=True)
            return _progress_reply(conversation, case, request, key, progress)
        if refresh:
            if interim(state['kind'], state.get('cutoff')):
                return _message(state, case, 'The requested date is an interim cutoff. Use the report preview '
                                'or choose a closed month for this ledger check.', 'Interim period', [RECHECK])
            state.update(step='refresh')
            return _message(state, case, 'This asks the Finance coordinator to refresh the company ledger and '
                            'check the report inputs. It can prepare a draft if everything is available. '
                            f'It cannot approve a report or change QuickBooks. Reply “{CONFIRM_READ}” to continue.',
                            'Confirm refresh', [CONFIRM_READ, 'Cancel'])
        if view['state'] != 'ready':
            state['step'] = 'pending'
            return _message(state, case, view['message'], 'Reading needed', [REFRESH, RECHECK])
        if interim(state['kind'], state.get('cutoff')) and state['cutoff'] != view['through']:
            state['step'] = 'pending'
            return _message(state, case, 'This reading has a different cutoff. Use the interim preview for the '
                            'requested date or open the matching full month.', 'Different cutoff', [RECHECK])
        state['reading'] = snapshot.reading.pk
        sources = [s['source'] for s in view['schedules']]
        source = _source(q, sources)
        if state.get('step') == 'menu' and q.isdigit() and len(q) == 1 and 1 <= int(q) <= len(sources):
            source = sources[int(q) - 1]
        if source:
            if source != state.get('source'):
                state.update(source=source, selection=[], page=0)
            return _page(state, case, snapshot)
        if state.get('source'):
            try:
                return _edit_page(state, case, snapshot, q, question)
            except ValidationError as exc:
                return _page(state, case, snapshot, message=exc.messages[0])
        return _menu(state, case, snapshot)
    except (PermissionDenied, Http404):
        return Reply('Review is available to a Finance Lead in the connected company workspace. '
                     'I have not opened any other workspace.', status='Access required',
                     suggestions=['Show my latest reports'])
    except (ValidationError, OSError):
        return _changed(state)


def _months(state):
    return [state['period'][:4] + f'-{n:02}' for n in range(1, int(state['period'][-2:]) + 1)]


def _input_sheets(layout, state, snapshot, rows):
    """Compare the reviewed source to the validator's actual CSV values, including any derived rows."""
    _, records, signature, _ = _input(snapshot, state)
    if state.get('step') == 'confirm' and signature != state.get('confirmation'):
        raise PermissionDenied
    columns = report_inputs.columns(state['source'])
    source_rows = {'GL-' + row['ref']: str(i) for i, row in enumerate(rows, 1)}
    sheets = {}
    # The native reader allows up to 60,000 populated cells per sheet.
    for start in range(0, len(records), 5000):
        sheet = 'Proposed input' + (f' {start // 5000 + 1}' if start else '')
        layout.row(sheet, 1, ['Review only', LABELS[state['source']], month_label(state['period']), 'NGN'], True)
        layout.row(sheet, 2, ['Ledger row', *[c.capitalize() for c in columns]], True)
        sheets[sheet] = []
        for n, record in enumerate(records[start:start+5000], 3):
            reference = record['reference']
            match = source_rows.get('-'.join(reference.split('-')[:2]))
            cells = [match, *[Decimal(record[k]) if k == 'amount' else record[k] or None for k in columns]]
            sheets[sheet].append(cells)
            layout.row(sheet, n, cells)
    return sheets


def download(conversation, case, state):
    """Passive private review sheet. Only the chat proposal can be confirmed."""
    if not available() or state.get('step') not in ('edit', 'inspect', 'note', 'confirm'):
        raise PermissionDenied
    snapshot = _validated(conversation, case, state)
    rows = _rows(snapshot, state['source'])
    if not rows:
        raise PermissionDenied
    choices = _changes(state)
    layout = Layout()
    sheet = 'Ledger review only'
    layout.row(sheet, 1, ['Review only', workspace_name(case), LABELS[state['source']], month_label(state['period'])], True)
    layout.row(sheet, 2, ['Read on', snapshot.view['observed'], 'Through', snapshot.view['through'], 'NGN', 'Accrual'])
    layout.row(sheet, 3, ['Blank amounts', 'Unknown', 'Changes here cannot save a Finance input.'])
    months = _months(state) if state['source'] == 'costs' else []
    layout.row(sheet, 4, ['Row', 'Account number', 'Reported name', 'Category', 'Opening', 'Closing',
                          'Suggestion', 'Suggested unit', 'Basis', 'Your choice', 'Your unit', *months,
                          *(['About the opening'] if state['source'] == 'position' else
                            ['Months with no postings'] if state['source'] == 'costs' else [])], True)
    expected = []
    for n, item in enumerate(rows, 1):
        chosen = choices.get(item['ref'], {})
        basis = 'Previous choice' if item['reused'] else 'Native suggestion' if item['code'] else None
        values = [item['opening'], item['closing'], *(item['months'] or [])]
        amounts = [Decimal(value) if value is not None else None for value in values]
        cells = [str(n), item['number'] or None, item['name'], item['category'], *amounts[:2],
                 item['code'] or ('Selected' if item['reused'] else None), item['unit'] or None, basis,
                 (chosen['code'] or 'Selected') if chosen else None, chosen.get('unit') or None, *amounts[2:]]
        if state['source'] == 'position':
            cells.append(item['opening_words'] or None)
        elif state['source'] == 'costs':
            quiet = [month for month, said in zip(months, item.get('months_words') or []) if said]
            cells.extend([None] * (len(months) - len(item['months'] or [])))
            cells.append(report_gaps.months_text(quiet) if quiet else None)
        expected.append(cells)
        layout.row(sheet, n + 4, cells)
    verify = {sheet: (5, expected)}
    if state['step'] in ('note', 'confirm'):
        for tab, cells in _input_sheets(layout, state, snapshot, rows).items():
            verify[tab] = (3, cells)
    data = layout.render()
    book = Book(data)
    for tab, (start, cells) in verify.items():
        if any(book.value(tab, chr(65+i)+str(n)) != val
               for n, row in enumerate(cells, start) for i, val in enumerate(row)):
            raise ValidationError('The ledger review sheet needs a fresh read.')
    _validated(conversation, case, state)
    return f"ledger-{state['source']}-{state['period']}-review.xlsx", data
