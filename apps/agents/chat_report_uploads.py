"""Preview and confirm classified report extracts without exposing rows to a model."""
import re
from pathlib import PurePath

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction

from adapters import case_uploads
from apps.core.presentation import workspace_name
from apps.core.services import event
from apps.finance import generation, report_inputs, reports, revenue
from apps.finance.report_books import Book
from apps.finance.report_calculations import TITLES, calculate
from apps.finance.report_layout import Layout
from apps.identity.services import require

from .chat_report_book import NEXT, headlines
from .chat_report_intents import has, month_label, text
from .chat_types import Reply, metric
from .models import CaseUpload
from .report_answers import display

ATTEST = 'Confirm complete coverage'
IMPORT = 'Confirm workbook import'
ALIASES = {
    'sales': 'revenue|sale|fees?', 'costs': 'expenses?|other income|overheads?',
    'pay': 'payroll|staff costs?|hr costs?|team pay|salaries', 'split': 'shared costs?|weights?|allocations?',
    'position': 'balance sheet|opening and closing|trial balance', 'cash': 'cash adjustments?|historical cash',
    'budget': 'targets?|budgets?', 'bills': 'invoices?|opening debts?', 'settlements': 'payments?|corrections?',
    'control': 'ledger|control balance', 'banks': 'bank balances?|opening cash|available cash',
    'plan': 'cash plan|receipts and spending|forecast plan',
}


def choices(kind):
    return (*report_inputs.REQUIRED[kind], *(['split'] if kind == 'units' else []))


def named(kind, question):
    for source in choices(kind):
        title = report_inputs.SPECS[source][0]
        if re.search(r'\b(?:' + re.escape(source) + '|' + re.escape(title.casefold()) + r')\b', text(question)):
            return source
    candidates = [s for s in choices(kind) if has(ALIASES[s], text(question))]
    return candidates[0] if len(candidates) == 1 else ''


PREFILL = 'Prefill sales input template from checked fees'


def wants_prefill(question):
    q = text(question)
    return (has(r'prefill|pre-fill|prepare|download|create|draft|make|fill', q)
            and has(r'sales (?:input|template|sheet|worksheet|extract)', q)
            and has(r'(?:accepted|checked) (?:service )?(?:fees?|activit(?:y|ies))', q)
            and not has(r"blank|do not|don't|avoid|without|cancel", q))


def sales_candidates(run, cutoff=''):
    """Only offer complete, importable selections where Finance has no sales extract yet."""
    if run.kind not in ('accounts', 'units') or run.batches.get('sales'):
        return []
    candidates = [item for item in run.activity.values()
                  if getattr(getattr(item, 'decision', None), 'accepted', False)
                  and item.rate is not None and (not cutoff or item.day.isoformat() <= cutoff)]
    # Book.read permits 60,000 populated cells in a single input sheet. Leave
    # enough room for every heading and completed row. Never truncate a source.
    if ((len(candidates) + 1) * len(report_inputs.columns('sales')) > 60_000
            or any(re.search(r'[\x00-\x1f]', item.customer + item.reference) for item in candidates)):
        return []
    return sorted(candidates, key=lambda item: (item.day, item.pk))


def prefill(state, actor, case):
    run = generation.Run(case, state['period'], state['kind'], actor)
    rows = sales_candidates(run, state.get('cutoff', ''))
    title = f"Sales input · {workspace_name(case)} · {month_label(run.period)}"
    state.update(stage='upload')
    state.pop('selected_source', None)
    if not rows:
        message = ('This month already has a sales extract. Prepare a complete replacement from the current records.'
                   if run.batches.get('sales') else
                   'I couldn’t build a complete sheet of accepted, priced service fees for this period. '
                   'Check service activity or use a blank sales template.')
        return Reply(message, state=state, title=title, status='No draft created',
                     suggestions=['Upload sales', 'Check report inputs again', 'Show pending service activities'])
    state.update(selected_source='sales', sales_candidates=len(rows), input_pin=run.pin)
    count = 'one checked fee' if len(rows) == 1 else f'{len(rows):,} checked fees'
    through = state.get('cutoff') or month_label(run.period)
    return Reply(f'I found {count} in the year-to-date records through {through}. The private worksheet includes only '
                 'the service date, customer and activity reference. I haven’t recorded any sales.\n\n'
                 'Keep only fees earned in the reporting period. Add a unique sales reference, revenue code, '
                 'product and reporting unit. Give the Finance classification reference where required. '
                 'Leave quantity and rate blank for linked fees.\n\n'
                 'Include other sales, corrections and months with no activity. Attach the completed sheet here '
                 'for a coverage check before saving.',
                 title=title, state=state, status='Incomplete sales input', upload_case_id=state['case_id'],
                 suggestions=['Show input codes', 'Upload sales', 'Cancel'])


def _sales_template(state, actor, case):
    if (actor is None or case is None or state.get('case_id') != str(case.pk)
            or state.get('selected_source') != 'sales' or state.get('kind') not in ('accounts', 'units')
            or not revenue.finance_cases(actor).filter(pk=case.pk).exists()):
        raise PermissionDenied
    run = generation.Run(case, state['period'], state['kind'], actor)
    rows = sales_candidates(run, state.get('cutoff', ''))
    if not rows or len(rows) != state['sales_candidates'] or state.get('input_pin') != run.pin:
        raise ValidationError('The service records changed. Check the current sales input before downloading.')
    columns = report_inputs.columns('sales')
    sheet = 'Incomplete sales input'
    layout = Layout()
    layout.row(sheet, 1, columns, True)
    expected = [columns]
    for index, item in enumerate(rows, 2):
        source = dict(date=item.day.isoformat(), customer=item.customer, activity=item.reference)
        layout.row(sheet, index, [source.get(key) for key in columns])
        expected.append([source.get(key, '') for key in columns])
    data = layout.render()
    name = f"sales-{run.period}-incomplete.xlsx"
    # Exercise the same passive single-sheet reader used for uploaded records.
    if report_inputs.read_rows('sales', SimpleUploadedFile(name, data), data) != expected:
        raise ValidationError('I couldn’t verify the service dates and references on this sheet.')
    return name, data


def template(state, *, actor=None, case=None):
    """One sheet with exactly the columns accepted by Finance, blank unless the user opted in."""
    if state.get('sales_candidates'):
        return _sales_template(state, actor, case)
    key = state.get('selected_source')
    if key not in choices(state['kind']):
        raise PermissionDenied
    columns = report_inputs.columns(key)
    layout = Layout()
    layout.row('Input', 1, columns, True)
    data = layout.render()
    check = Book(data)
    if [check.label('Input', chr(65 + i) + '1') for i in range(len(columns))] != columns:
        raise ValidationError('The input layout changed. Request the current template.')
    return f"{key}-{state['period']}-input.xlsx", data


def ask(state, question):
    if state.get('action') == 'upload_workbook':
        state['stage'] = 'workbook'
        return Reply('Attach one completed .xlsx workbook in the Finance layout. I’ll check the reporting period, '
                     'headline figures and existing version before asking you to save a draft. '
                     'For a CSV or single-sheet source, choose “Upload an input”.',
                     title=f"{TITLES[state['kind']]} · {month_label(state['period'])}",
                     state=state, status='Awaiting workbook', upload_case_id=state['case_id'],
                     suggestions=['Upload an input', 'Cancel'])
    source = named(state['kind'], question) or state.get('selected_source', '')
    items = [source] if source else choices(state['kind'])
    lines = ['Attach one CSV or single-sheet Excel file per input. Include all records for the periods listed, '
             'including corrections. I’ll check the files and ask for confirmation before saving.']
    if source:
        lines.extend([NEXT[source], 'I’ve attached the blank Excel template. Keep the headings in order.\n'
                      + ','.join(report_inputs.columns(source))])
        if has('codes?|examples?|format|allowed values', text(question)):
            lines.append(report_inputs.guide(source).replace('2026-04-03', state['period'] + '-03'))
    else:
        lines.append('\n'.join('• ' + report_inputs.SPECS[s][0] for s in items))
    state.update(stage='upload', selected_source=source)
    return Reply('\n\n'.join(lines), title=f"{TITLES[state['kind']]} · {month_label(state['period'])}",
                 state=state, status='Awaiting files', upload_case_id=state['case_id'],
                 suggestions=['Show input codes', 'Cancel'] if source else
                 [f'Upload {report_inputs.SPECS[s][0]}' for s in items[:3]] + ['Cancel'])


def files(actor, case, ids):
    require(actor, case, 'evidence.add')
    if not 1 <= len(ids) <= 3 or any(type(i) is not int or i < 1 for i in ids) or len(set(ids)) != len(ids):
        raise ValidationError('Attach up to three distinct Finance extracts.')
    items = CaseUpload.objects.filter(case=case, actor=actor, pk__in=ids).in_bulk()
    if set(items) != set(ids):
        raise PermissionDenied
    return [items[i] for i in ids]


def _inspect(kind, period, upload, raw, source):
    candidates = [source] if source else list(choices(kind))
    possible, problems = [], {}
    for key in candidates:
        try:
            rows = report_inputs.parse(key, period, upload, raw)
        except ValidationError as exc:
            problems[key] = exc.messages[0]
        else:
            possible.append((key, rows))
    if not possible:
        presumed = source or named(kind, PurePath(upload.name).stem.replace('_', ' '))
        if presumed:
            raise ValidationError(problems[presumed])
        raise ValidationError('I couldn’t match the headings and rows to this report. Name the input and attach '
                              'the file again to check its exact format.')
    if len(possible) > 1:
        titles = ' or '.join(report_inputs.SPECS[k][0] for k, _ in possible)
        raise ValidationError(f'These headings fit {titles}. Choose one and attach the file again.')
    return possible[0]


def _prior(current, source):
    return str(current[source].pk) if source in current else '0'


def _describe(state, case):
    lines = [f"{workspace_name(case)} · {TITLES[state['kind']]} · {month_label(state['period'])}"]
    for detail in state['imports']:
        months = ', '.join(detail['months'])
        replace = f"replaces v{detail['version']}" if detail['version'] else 'first version'
        if detail['same']:
            replace = 'already current'
        lines.append(f"• {report_inputs.SPECS[detail['source']][0]} · {detail['name']} · "
                     f"{detail['rows']} rows · {replace}\n  Periods covered · {months}")
    if any(d['source'] in ('sales', 'costs', 'pay') for d in state['imports']):
        lines.append('Management accounts and business-unit financials share these records.')
    if any(d['version'] and not d['same'] for d in state['imports']):
        lines.append('A replacement supersedes the entire prior extract. Reports using it may need a fresh review.')
    lines.append('Do these extracts cover all entries and corrections for the periods listed? '
                 f'Reply “{ATTEST}” to save the versions above, or “Cancel” to leave them unchanged.')
    return Reply('\n\n'.join(lines), state=state, title='Check file coverage', status='Your confirmation',
                 suggestions=[ATTEST, 'Cancel'])


def current(actor, case, state):
    uploads = files(actor, case, state['attachments'])
    if state['stage'] == 'workbook_offer':
        info = state['workbook']
        return (len(uploads) == 1 and uploads[0].pk == info['id'] and uploads[0].sha256 == info['sha']
                and _existing(actor, case, state)[0] == info['prior'])
    before = report_inputs.current(case, state['period'])
    return len(uploads) == len(state['imports']) and all(
        item.pk == detail['id'] and item.sha256 == detail['sha'] and _prior(before, detail['source']) == detail['prior']
        for item, detail in zip(uploads, state['imports']))


def receive(actor, case, state, previous, question):
    ids = previous['attachments']
    uploads = files(actor, case, ids)
    kind, period = state['kind'], state['period']
    if previous.get('stage') in ('workbook', 'workbook_offer') or 'workbook' in text(question):
        return _workbook(actor, case, state, uploads, previous, question)
    if previous.get('stage') == 'coverage' and [x['id'] for x in previous['imports']] == list(ids):
        state.update(stage='coverage', attachments=ids, imports=previous['imports'])
        if not current(actor, case, state):
            raise ValidationError('Another version arrived. Check the latest records before replacing them.')
        if text(question) != text(ATTEST):
            return _describe(state, case)
        # Read protected bytes before acquiring the case lock. The service verifies each content hash.
        raw = [case_uploads.read(item) for item in uploads]
        with transaction.atomic():
            if not revenue.finance_cases(actor).select_for_update().filter(pk=case.pk).first():
                raise PermissionDenied
            if not current(actor, case, state):
                raise ValidationError('Another version arrived. Check the latest records before replacing them.')
            versions = []
            for info, data in zip(state['imports'], raw):
                row = report_inputs.replace(actor, case.pk, period, info['source'],
                                            SimpleUploadedFile(info['name'], data), info['prior'])
                versions.append({'source': row.source, 'version': row.version, 'upload': info['id'], 'sha256': row.sha256})
            event(actor, case, 'finance.report_input_coverage_confirmed', period=period, kind=kind,
                  versions=versions, coverage='complete-for-listed-periods', turn=state['key'])
        state.pop('imports')
        state.pop('attachments')
        state['stage'] = 'uploaded'
        names = ', '.join(f"{report_inputs.SPECS[v['source']][0]} v{v['version']}" for v in versions)
        return Reply(f"{workspace_name(case)} · {month_label(period)}\n\nSaved {names}. "
                     'I’ll use these versions on the next check. Any waiting preparation will resume automatically.',
                     state=state, title=TITLES[kind], status='Inputs saved', upload_case_id=str(case.pk),
                     suggestions=['Check report inputs again', 'Generate it'])
    before = report_inputs.current(case, period)
    details = []
    for upload in uploads:
        raw = case_uploads.read(upload)
        selected = (previous.get('selected_source') or named(kind, question)) if len(ids) == 1 else ''
        source, rows = _inspect(kind, period, upload, raw, selected)
        if any(d['source'] == source for d in details):
            raise ValidationError('Supply one complete file per input, including all corrections.')
        prior = before.get(source)
        if prior and prior.actor_id != actor.pk and not revenue.finance_cases(actor, True).filter(pk=case.pk).exists():
            raise PermissionDenied
        months = sorted({r['date'][:7] for r in rows})
        if len(months) > 24:
            months = [f"{months[0]} to {months[-1]} · {len(months)} distinct months"]
        details.append(dict(id=upload.pk, source=source, name=upload.name, sha=upload.sha256,
                            months=months, rows=len(rows), prior=_prior(before, source),
                            version=prior.version if prior else 0, same=bool(prior and prior.sha256 == upload.sha256)))
    state.update(stage='coverage', attachments=ids, imports=details)
    return _describe(state, case)


def _existing(actor, case, state):
    row = reports.active(case, state['period']).get(state['kind'])
    if not row:
        return {'id': 0}, None
    view = reports.read(actor, row)
    return {key: view[key] for key in ('id', 'version', 'state', 'pin', 'stale')}, row


def _workbook_preview(case, state):
    info = state['workbook']
    prior = info['prior']
    target = (f"This would supersede v{prior['version']} ({prior['state']}) and preserve its history."
              if prior['id'] else 'This would be the first version.')
    lines = [f"{workspace_name(case)} · {TITLES[state['kind']]} · {month_label(state['period'])}",
             f"{info['name']} · {info['checks']} checks need attention · {info['missing']} unsupported figures.",
             target, f'Reply “{IMPORT}” to save this file as a draft. Submission and approval remain separate.']
    return Reply('\n\n'.join(lines), state=state, title='Check the workbook', status='Your confirmation',
                 metrics=info['metrics'], suggestions=[IMPORT, 'Cancel'])


def _workbook(actor, case, state, uploads, previous, question):
    """Use the native calculator for a private preview. Bind import to the prior edition and decision."""
    if len(uploads) != 1 or PurePath(uploads[0].name).suffix.lower() != '.xlsx':
        raise ValidationError('Choose one complete Finance workbook in .xlsx format.')
    upload = uploads[0]
    state.update(stage='workbook_offer', attachments=[upload.pk])
    kind, period = state['kind'], state['period']
    if previous.get('stage') == 'workbook_offer' and previous['workbook']['id'] == upload.pk:
        state['workbook'] = previous['workbook']
        changed = 'This source or the saved report changed. Check the latest version before replacing it.'
        if not current(actor, case, state):
            raise ValidationError(changed)
        if text(question) != text(IMPORT):
            return _workbook_preview(case, state)
        raw = case_uploads.read(upload)
        with transaction.atomic():
            if not revenue.finance_cases(actor).select_for_update().filter(pk=case.pk).first():
                raise PermissionDenied
            if not current(actor, case, state):
                raise ValidationError(changed)
            prior = state['workbook']['prior']['id']
            row = reports.upload(actor, case.pk, SimpleUploadedFile(upload.name, raw), period, kind, str(prior))
            event(actor, case, 'finance.report_workbook_confirmed', period=period, kind=kind, prior=prior,
                  edition=row.pk, upload=upload.pk, turn=state['key'])
            return row
    prior, old = _existing(actor, case, state)
    if old:
        if prior['state'] != 'returned' and old.sha256 == upload.sha256:
            return old
        if prior['state'] == 'submitted':
            raise ValidationError('Return the submitted version before changing its source.')
        if old.actor_id != actor.pk and not revenue.finance_cases(actor, True).filter(pk=case.pk).exists():
            raise PermissionDenied
    raw = case_uploads.read(upload)
    if {'Draft and coverage', 'Inputs and checks', 'QuickBooks observations'}.intersection(Book(raw).paths):
        raise ValidationError('An incomplete chat draft cannot be imported as a completed workbook.')
    result = calculate(raw, kind, period)
    metrics = [metric(label, display(f['amount']), f['source']) for label, f in headlines(kind, result['figures'])
               if f['amount'] is not None][:3]
    state['workbook'] = dict(id=upload.pk, name=upload.name, sha=upload.sha256, prior=prior, metrics=metrics,
                             checks=sum(not c['passed'] for c in result['checks']),
                             missing=sum(bool(f['gap']) or f['amount'] is None for f in result['figures']))
    return _workbook_preview(case, state)
