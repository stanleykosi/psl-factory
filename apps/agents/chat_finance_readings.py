"""Private originals, citation checks and independent Finance decisions in Chidi."""
import re
from decimal import Decimal, localcontext

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from adapters.finance_documents import EXTENSIONS, MAX_ROWS
from apps.core.factory_api import finance_readings as api
from apps.core.models import Case
from apps.core.presentation import workspace_name
from apps.finance import document_review as native
from apps.finance.document_forms import FigureForm, ReviewForm
from apps.finance.document_models import FinanceDocument
from apps.identity.services import can
from apps.workflows.factory_accounting_intake import latest

from . import chat_finance_original as original
from .chat_accounting_intake import STATUS
from .chat_line_inputs import project
from .chat_line_tools import Stop, Unavailable, cache_read, cases, command_text, display, file_for, invoke, normal
from .chat_types import Reply, link, metric

READERS = (api.read,)
PROMPTS = {
    'original': original.REQUEST, 'upload': 'Read a Finance document', 'list': 'Show Finance readings', 'status': 'Check Finance reading',
    'more': 'More cited figures', 'back': 'Previous cited figures', 'approve': 'Approve Finance reading',
    'retry': 'Retry Finance reading', 'return': 'Return Finance reading', 'handoff': 'Use approved Finance figures',
}
PAGE = 6
NEW = 'Attach one private PDF (up to 20 pages), Excel, Word, CSV or text file, up to 5 MiB. I’ll ask before submitting it.'
SENDING = ('The configured Finance reader will process this private file using its AI provider. '
           'It can propose figures and citations. Only a different person in Finance can approve them.')


def command(q):
    if not re.search(r'\b(?:financ(?:e|ial) (?:documents?|files?|readings?|originals?)|'
                     r'approved finance figures|cited figures)\b', q):
        return ''
    if re.search(r'\b(?:qbo|quick ?books?|reports?|reminders?|trial balance|accounting extract)\b', q):
        return ''
    if re.search(r'\bdownload\b', q) and re.search(r'\boriginal\b', q):
        return 'original'
    if re.search(r'\b(?:handoff|hand off|use|transfer|submit|send)\b', q) and (
            'approved finance figures' in q or re.search(r'\b(?:to|for) (?:management )?accounts\b', q)):
        return 'handoff'
    if re.search(r'\b(?:return|send back)\b', q):
        return 'return'
    if re.search(r'\b(?:retry|restart|reread)\b', q):
        return 'retry'
    if re.search(r'\b(?:approve|correct|edit)\b', q):
        return 'approve'
    if re.search(r'\b(?:more|next)\b', q):
        return 'more'
    if re.search(r'\b(?:previous|back)\b', q):
        return 'back'
    if re.search(r'\b(?:list|all|readings|documents|files)\b', q):
        return 'list'
    if re.search(r'\b(?:upload|attach|read|extract|provide|submit|add|new)\b', q) and not re.search(
            r'\b(?:reading|status|saved|originals?|existing)\b|\d', q):
        return 'upload'
    return 'status'


def plan(f, previous, op):
    first = command_text(f.text)
    f.state['reading'] = op
    ref = re.search(r'\b(?:reading|document|file|original)\s*(?:#|number|id)?\s*([1-9]\d{0,17})\b', first, re.I)
    if ref:
        f.state['document_id'] = int(ref[1])
    if (previous.get('flow') == 'billing_receipt' and previous.get('action') == 'finance_reading'
            and 'project' not in f.raw and not re.search(r'\b(?:another|different|other|project)\b', first, re.I)):
        f.state['case_id'] = previous['case_id']
        if not ref and op not in ('upload', 'list') and previous.get('document_id'):
            f.state['document_id'] = previous['document_id']
            f.state['offset'] = previous.get('offset', 0)


def _projects(conversation):
    return cases(conversation).filter(pk__in=native.workspaces(conversation.actor).values('pk')).order_by('title', 'pk')


def _documents(case):
    return FinanceDocument.objects.filter(case=case).defer('approved', 'draft', 'key').select_related('receipt')


def current(conversation, state):
    if conversation.persona != 'chidi' or state.get('reading') not in PROMPTS:
        return False
    pk = state.get('case_id')
    ids = [pk] if pk else state.get('option_cases', [])
    if not ids:
        return False
    rows = cache_read(conversation, ('finance-readings', tuple(ids)),
                      lambda: list(_projects(conversation).filter(pk__in=ids)))
    if len(rows) != len(ids):
        return False
    if not pk:
        return state.get('asking') == 'project' and not state.get('attachments')
    case = rows[0]
    if state['reading'] == 'upload':
        return case if can(conversation.actor, case, 'evidence.add') and len(state.get('attachments', [])) <= 1 else False
    if state.get('attachments'):
        return False
    if state['reading'] == 'original' and state['flow'] == 'billing_receipt':
        return case if original.current(conversation.actor, case, state) else False
    target = state.get('document_id')
    ids = [target] if target else state.get('option_docs', [])
    docs = cache_read(conversation, ('reading-access', pk, tuple(ids)),
                      lambda: dict(_documents(case).filter(pk__in=ids).values_list('pk', 'sha256')))
    if len(docs) != len(ids) or target and docs[target] != state.get('document_sha'):
        return False
    return case


def _select(f):
    options = _documents(f.case)
    pk = f.state.get('document_id')
    if not pk:
        rows = [(d.pk, f'#{d.pk} · {d.name} · {d.status_label}', str(d.pk), d.name, f'Reading {d.pk}')
                for d in options.order_by('-updated_at', '-pk')[:100]]
        if not rows:
            allowed = can(f.actor, f.case, 'evidence.add')
            answer = 'There are no Finance readings here yet.'
            if allowed:
                answer += ' I can prepare a cited reading from a private original.'
            raise Stop(Reply(answer, title=f.title, status='No readings', links=f.links,
                             state=dict(flow='billing_receipt', action='finance_reading', reading='list', case_id=str(f.case.pk)),
                             suggestions=[PROMPTS['upload']] if allowed else []))
        f.state['option_docs'] = [r[0] for r in rows]
        pk = f.choose('document_id', 'Reading', rows, auto=f.state['reading'] == 'status',
                      prompt='Which private Finance reading should I open?')
        f.facts.pop()
    doc = options.filter(pk=pk).first()
    if not doc:
        raise PermissionDenied
    f.state.pop('option_docs', None)
    f.state.update(document_id=doc.pk, document_sha=doc.sha256)
    f.facts.append(('Original', f'{display(doc.name)} · #{doc.pk}'))
    return doc


def _unit(label):
    return {'file': 'file units', 'unknown': 'units unclear'}.get(label, display(label))


def _line(row, index):
    return (f"{index}. {display(row['account'])} · {display(row['amount']) or 'Unknown'} · "
            f"{_unit(row['unit'])} · {display(row['citation'])}")


def _readback(actor, case, doc, *, offset=0):
    data = invoke(actor, api.read, str(case.pk), doc.pk)
    if data['status'] != doc.status:
        doc.refresh_from_db()
        data = api.detail(doc)
    state = dict(flow='billing_receipt', action='finance_reading', reading='status', case_id=str(case.pk),
                 document_id=doc.pk, document_sha=doc.sha256)
    status = doc.status_label
    offers, stats = [], []
    parts = [f"{display(data['filename'])} · Reading #{doc.pk} · {workspace_name(case)}"]
    pending = data['status'] in ('queued', 'reading')
    if pending:
        parts.append('I’ll check for the cited reading. No figures have been approved.')
        offers.append(PROMPTS['status'])
    if data['message']:
        parts.append(display(data['message']))
    if data['status'] == 'held':
        offers.append(PROMPTS['retry'])
    elif data['status'] in ('review', 'approved', 'returned'):
        offers.append(PROMPTS['original'])
    if data['status'] in ('review', 'approved'):
        rows = data['rows']
        offset = min(max(0, offset), max(0, (len(rows) - 1) // PAGE * PAGE))
        state['offset'] = offset
        parts.append(f"{display(data['entity']) or 'Entity unknown'} · {data['period'] or 'Month unknown'} · "
                     f"{data['currency'] or 'Currency unknown'} · {data['unit'] or 'Units unknown'}")
        if data['unit_evidence']:
            parts.append('Units · ' + display(data['unit_evidence']))
        if data['printed_total']:
            parts.append(f"Printed total · {display(data['printed_total'])} {_unit(data['printed_unit'])} · "
                         f"{display(data['printed_source']) or 'Check the original'}")
        elif data['status'] == 'review':
            parts.append('Check the original for a printed total.')
        stats = [metric('Cited rows', len(rows)), metric('Calculated in full units', data['calculated_total'] or 'Unknown')]
        if data['status'] == 'review':
            if data['source_reconciliation'] == 'difference':
                parts.append('The detail and printed total differ. Recheck the signs, amounts and units.')
            parts.extend('• ' + display(issue) for issue in data['issues'][:4])
            if actor.pk == doc.uploader_id:
                parts.append('Someone else in Finance needs to check your upload against the original.')
            else:
                offers.append(PROMPTS['approve'])
            offers.append(PROMPTS['return'])
        elif doc.receipt_id:
            result = latest(doc.receipt)
            label = STATUS.get(result['status'], 'Check the submission')
            parts.append(f"Management accounts submission #{doc.receipt_id} · {label}")
            if result['status'] == 'configuration_needed' and doc.receipt.actor_id == actor.pk:
                offers.append(PROMPTS['handoff'])
        else:
            offers.append(PROMPTS['handoff'])
        parts.extend(_line(r, i) for i, r in enumerate(rows[offset:offset + PAGE], offset + 1))
        if offset + PAGE < len(rows):
            offers.append(PROMPTS['more'])
        if offset:
            offers.append(PROMPTS['back'])
    offers.append(PROMPTS['list'])
    if can(actor, case, 'evidence.add'):
        offers.append(PROMPTS['upload'])
    return Reply('\n'.join(parts), state=state, title='Finance reading', status=status, suggestions=offers,
                 links=[link('Open project', f'/projects/{case.pk}')], metrics=stats, refresh=pending)


def refresh(conversation, state):
    # Projection only. A poll never submits, retries, decides or starts accounts.
    case = current(conversation, state)
    if case and state.get('flow') == 'billing_receipt' and state.get('reading') == 'status':
        doc = _documents(case).get(pk=state['document_id'])
        return _readback(conversation.actor, case, doc)


def _upload(f):
    if not can(f.actor, f.case, 'evidence.add'):
        raise PermissionDenied
    if len(f.state.get('attachments', [])) > 1:
        f.state.pop('attachments', None)
        f.ask('original', NEW, upload=True)
    upload = f.uploaded('original', 'Private original', EXTENSIONS, NEW)
    f.facts.append(('File size', f'{upload.size:,} bytes'))
    f.confirm('Confirm Finance reading', [upload.pk, upload.sha256], SENDING, durable=True)
    from .chat_operations import EXTERNAL_RESERVATION, begin_effect
    original = file_for(upload)
    begin_effect(EXTERNAL_RESERVATION, f.case.pk)
    data = invoke(f.actor, api.upload, str(f.case.pk), body={}, files={'file': original})
    return _documents(f.case).get(pk=data['id'], sha256=upload.sha256)


EDIT = re.compile(r'(?:^|[;\n,]\s*)(entity|company code|currency|period|unit|unit evidence|printed total|total unit|note|'
                  r'row \d{1,4}|add row|basis|coverage)\s*[:=]\s*', re.I)
HEADER = {'entity': 'entity', 'currency': 'currency', 'period': 'period', 'unit': 'unit', 'unit evidence': 'unit_evidence',
          'printed total': 'control_total', 'total unit': 'control_unit', 'note': 'note'}
INTAKE = {'company code': 'entity', 'entity': 'entity', 'basis': 'basis', 'coverage': 'completeness'}
EDIT_HELP = ('Correct a detail with “unit: thousands” or “row 2: Account | 125 | file | Page 1”. '
             'You can also use “add row: …”, “row 2: remove” or “note: …”.')


def _fields(f):
    matches = list(EDIT.finditer(f.text))
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(f.text)
        f.confirmation = ''
        f.edited = True
        yield match[1].lower(), f.text[match.end():end].strip()


def _review_input(f, data):
    # Only explicit human edits persist between turns. Read the exact source
    # rows and questions again at every step. Never pass them through a model.
    changes = f.state.setdefault('corrections', {})
    replacements = f.state.setdefault('row_changes', {})
    rows = {i: row for i, row in enumerate(data['rows'], 1)}
    for num, row in replacements.items():
        rows[int(num)] = row
    for field, value in _fields(f):
        f.state.pop('checked_pages', None)
        if field in HEADER:
            changes[HEADER[field]] = (value.upper() if field == 'currency' else
                                      value.lower() if field in ('unit', 'total unit') else value)
        elif field == 'add row' or field.startswith('row '):
            num = max(rows, default=0) + 1 if field == 'add row' else int(field[4:])
            if not 1 <= num <= MAX_ROWS or field != 'add row' and num not in rows:
                f.ask('correction', 'Choose an existing row number or use “add row”. ' + EDIT_HELP)
            if normal(value) == 'remove' and field != 'add row':
                row = None
            else:
                parts = [part.strip() for part in value.split('|')]
                if len(parts) != 4:
                    f.ask('correction', EDIT_HELP)
                row = dict(account=parts[0], amount=parts[1], unit=parts[2].lower(), citation=parts[3])
            rows[num] = replacements[str(num)] = row
        else:
            f.ask('correction', 'Use the details shown for this reading. ' + EDIT_HELP)
    if normal(f.text) == 'no printed total':
        changes.update(no_total=True, control_total='')
        f.confirmation = ''
        f.state.pop('checked_pages', None)
    values = {name: data[name] for name in ('entity', 'period', 'currency', 'unit', 'unit_evidence')}
    values.update(control_total=data['printed_total'], control_unit=data['printed_unit'], no_total=False, note='', checked=True)
    values.update(changes)
    return values, dict(sorted(rows.items()))


def _validate(f, data, values, rows):
    def fix(message):
        f.ask('correction', message + '\n' + EDIT_HELP, suggestions=['Cancel'])

    if not values['control_total'] and not values['no_total']:
        f.ask('correction', 'What total is printed for these rows? Enter “printed total: 325” with the actual amount, '
              'or explicitly confirm the original has no printed total for them.',
              suggestions=['No printed total', 'Cancel'] if not data['printed_source'] else ['Cancel'])
    if data['printed_source'] and not values['control_total']:
        fix('Check the printed total at ' + display(data['printed_source']) + '.')
    if data['issues'] and not values['note']:
        fix('Explain how you resolved the reading questions.\n' + '\n'.join('• ' + display(q) for q in data['issues']))
    header = ReviewForm(values)
    if not header.is_valid():
        names = ', '.join(label for label, key in HEADER.items() if key in header.errors)
        fix('Check the following against the original · ' + names + '.')
    if values['unit'] == 'unknown':
        fix('Confirm the scale with “unit: units”, “unit: thousands”, “unit: millions” or “unit: mixed”.')
    if not any(rows.values()):
        fix('At least one cited figure is required.')

    def amount(value, unit):
        return Decimal(native.full_amount(value, values['unit'] if unit == 'file' else unit))

    with localcontext() as context:
        context.prec = 512
        total = Decimal(0)
        for index, row in rows.items():
            if not row:
                continue
            if not FigureForm(row).is_valid():
                fix(f'Check the account, amount, units and citation for row {index}.')
            try:
                total += amount(row['amount'], row['unit'])
            except ValidationError as exc:
                fix(f'Row {index} · {exc.messages[0]}')
        if values['control_total']:
            try:
                printed = amount(values['control_total'], values['control_unit'])
            except ValidationError as exc:
                fix('Printed total · ' + exc.messages[0])
            if total != printed:
                fix(f'The rows add to {total:f} in full units. The printed total is {printed:f} in full units. '
                    'Check the signs, scales and figures before approving.')
    return format(total, 'f')


def _approve(f, doc, data):
    if doc.uploader_id == f.actor.pk:
        raise Unavailable('A different Finance reviewer must check and approve your upload.')
    values, rows = _review_input(f, data)
    total = _validate(f, data, values, rows)
    shown = [_line(r, i) if r else f'{i}. Removed from proposal' for i, r in rows.items()]
    facts = [f"{values['entity']} · {values['period']} · {values['currency']}",
             f"File units · {values['unit']} · {values['unit_evidence']}",
             (f"Printed total · {values['control_total']} {_unit(values['control_unit'])}" if values['control_total']
              else 'Your declaration · No printed total for these rows'),
             f'Calculated in full currency units · {total}']
    if data['printed_source']:
        facts.append('Total citation · ' + display(data['printed_source']))
    if values['note']:
        facts.append('Review note · ' + values['note'])
    questions = ['Question · ' + display(q) for q in data['issues']]
    # No silent truncation of the set a reviewer attests to. Changes reset
    # the page checks, and every subsequent request re-pins the native reading.
    entries = questions + shown
    pages = (len(entries) + PAGE - 1) // PAGE
    page = f.state.get('checked_pages', 0)
    if f.waiting == 'reading_page' and normal(f.text) == f'checked page {page + 1}':
        page += 1
        f.state['checked_pages'] = page
    facts.extend(entries[page * PAGE:(page + 1) * PAGE])
    if page < pages - 1:
        f.ask('reading_page', f'Check page {page + 1} of {pages} against the original.\n' + '\n'.join(facts) +
              '\n' + EDIT_HELP, suggestions=[f'Checked page {page + 1}', 'Cancel'])
    body = dict(attempt=data['attempt'], header=values, rows=[row for row in rows.values() if row])
    f.facts.append((f'Figures · page {pages} of {pages}', '\n'.join(facts)))
    f.confirm('Confirm checked figures', body,
              f"Approve {len(body['rows'])} figures only if you checked the original, every row, the units and any questions. "
              + EDIT_HELP)
    result = invoke(f.actor, api.approve, str(f.case.pk), doc.pk, body=body)
    if result['status'] != 'approved' or result['reviewed_by'] != f.actor.pk:
        raise Unavailable('I couldn’t verify your approval. Check the saved decision before retrying.')


def _handoff(f, doc, data):
    prior = latest(doc.receipt) if doc.receipt_id else None
    if prior:
        if prior['status'] != 'configuration_needed' or doc.receipt.actor_id != f.actor.pk:
            return
        original = doc.receipt.data['request']
        body = dict(entity=original['entity'], basis=original['accounting_basis'], completeness=original['completeness'])
        f.facts.extend([('Company code', body['entity']), ('Basis', body['basis']), ('Coverage', body['completeness'])])
    else:
        for field, value in _fields(f):
            if field in INTAKE:
                f.clear(INTAKE[field])
                f.raw[INTAKE[field]] = value
        body = dict(entity=f.field('entity', 'Company code', 'Which management accounts company code should I use?', max_len=100),
                    basis=f.field('basis', 'Accounting basis', 'What accounting basis applies?', max_len=100,
                                  suggestions=['Accrual', 'Cash']),
                    completeness=f.choose('completeness', 'Coverage', [('complete', 'Complete'), ('partial', 'Partial'),
                                            ('unknown', 'Unknown')], prompt='How much of the reporting scope is covered?'))
    f.facts.extend([('Approved original', f"{data['entity']} · {data['period']} · {data['currency']}"),
                    ('Approved rows', len(data['rows'])), ('Total in full units', data['calculated_total'])])
    effect = (f'I’ll resume your original management accounts submission #{doc.receipt_id}.' if prior else
              'I’ll submit the approved figures for accounting checks. Any missing setup or review remains required.')
    f.confirm('Confirm accounts handoff', [body, f.case.revision, doc.receipt_id, prior], effect)
    with transaction.atomic():
        # Match the lock order used by the source. A different handoff made
        # after the proposal cannot silently substitute its accounting choices.
        case = Case.objects.select_for_update().get(pk=f.case.pk)
        saved = FinanceDocument.objects.select_for_update().get(case=case, pk=doc.pk)
        if case.revision != f.case.revision or saved.receipt_id != doc.receipt_id:
            raise Unavailable('The project or submission changed. Check the latest reading first.')
        result = invoke(f.actor, api.handoff, str(case.pk), doc.pk, body=body)
        saved.refresh_from_db(fields=['receipt_id'])
        if (not saved.receipt_id or saved.receipt_id != result['receipt_id']
                or latest(saved.receipt)['status'] != result['status']):
            raise Unavailable('I couldn’t verify the accounting handoff. Check its original receipt.')


def _resolve(f, doc, data, op):
    body = dict(attempt=data['attempt'], action=op)
    if op == 'return':
        body['reason'] = f.field('reason', 'Reason', 'What needs clarification in this original?', max_len=1000)
        f.confirm('Confirm reading return', body,
                  'I’ll record your reason and keep the original and the proposed figures on file, without approval.')
    else:
        f.confirm('Confirm reading retry', body, 'I’ll retry this interrupted reading once. ' + SENDING)
    invoke(f.actor, api.resolve, str(f.case.pk), doc.pk, body=body)


def apply(f):
    op = f.state.get('reading')
    if f.conversation.persona != 'chidi' or op not in PROMPTS or f.state.get('attachments') and op != 'upload':
        raise PermissionDenied
    f.title = 'Finance reading'
    if f.state.get('case_id') and 'project' in f.raw:
        if f.state.get('attachments'):
            raise PermissionDenied
        for key in ('document_id', 'document_sha', 'offset', 'row_changes', 'corrections', 'checked_pages'):
            f.state.pop(key, None)
    project(f, '', rows=_projects(f.conversation))
    if op == 'upload':
        try:
            doc = _upload(f)
        except (ValidationError, OSError) as exc:
            raise Unavailable('I couldn’t verify that private file. Check the original before trying again.') from exc
        return _readback(f.actor, f.case, doc)
    doc = _select(f)
    if (op == 'original' or normal(f.text) == normal(original.REQUEST)) and doc.status in ('review', 'approved', 'returned'):
        return original.receipt(f, doc)
    if op in ('status', 'list', 'more', 'back'):
        offset = f.state.get('offset', 0) + PAGE * (int(op == 'more') - int(op == 'back'))
        return _readback(f.actor, f.case, doc, offset=offset)
    data = f.read(api.read, str(f.case.pk), doc.pk)
    needed = {'approve': 'review', 'return': 'review', 'retry': 'held', 'handoff': 'approved'}
    if data['status'] != needed[op] or data['sha256'] != doc.sha256 or not data['attempt']:
        return _readback(f.actor, f.case, doc)
    if op == 'approve':
        _approve(f, doc, data)
    elif op == 'handoff':
        _handoff(f, doc, data)
    else:
        _resolve(f, doc, data, op)
    return _readback(f.actor, f.case, _documents(f.case).get(pk=doc.pk))
