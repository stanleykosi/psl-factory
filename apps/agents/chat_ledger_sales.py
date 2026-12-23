"""A private, human-checked sales worksheet for Chidi. Never classify a journal line in chat."""
from dataclasses import dataclass
from decimal import Decimal, localcontext
import hashlib
import re

from django.core.exceptions import ObjectDoesNotExist, PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.http import Http404

from adapters import case_uploads
from apps.core.presentation import workspace_name
from apps.documents.contracts import digest
from apps.finance import ledger_sales, report_inputs, report_ledger, reports
from apps.finance.report_calculations import TITLES
from apps.finance.report_models import ReportLedgerSource
from apps.finance.revenue import ZONE
from apps.identity.factory_access import finance_lead_membership
from apps.policy.organisation_rules import current_set

from . import chat_report_intents as language, chat_report_uploads as uploads
from .chat_report_intents import has, month_label, text
from .chat_types import Reply, link, metric


OPEN = 'Show the sales review sheet'
RECHECK = 'Check report inputs again'
KINDS = ('accounts', 'units')
STAGES = {'period', 'blocked', 'sheet', 'note', 'confirm', 'saved'}
DENIED = (PermissionDenied, Http404, ObjectDoesNotExist)
NOTE = re.compile(r'^(?:review note|note|supporting reference|reference)\s*[:=]\s*(.*)$', re.I | re.S)
CHOICE = re.compile(r'(?:for )?(?:' + language.MONTH + r')(?:[, ]+20[0-9]{2})?|'
                    r'(?:for )?(?:20[0-9]{2}-[0-9]{1,2}|(?:last|this|current|previous|prior) month)')


def _opens(q):
    if NOTE.fullmatch(q) or has(r'send|approve|post|submit|save|create|replace|upload|accept|generate|forecast|receivables?', q):
        return False
    return (has(r'sales?', q) and (has(r'sales? review (?:sheet|workbook|file|spreadsheet)|'
            r'(?:posted|journal|ledger) sales?|sales? (?:posted|from (?:the )?(?:books|ledger|journals?))', q)
            or has('review|check|inspect|download|show|open', q) and has('postings?|posted|journals?', q)))


def matches(conversation, question, previous=None):
    if conversation.persona != 'chidi':
        return False
    previous = previous or {}
    q = text(question)
    if _opens(q):
        return True
    if previous.get('stage') not in STAGES or q == text(RECHECK):
        return False
    return bool(previous.get('attachments') or CHOICE.fullmatch(q) or re.fullmatch(language.CANCEL, q)
                or q in ('yes', 'ok', 'confirm', 'go ahead', 'proceed', 'download', 'show the sheet',
                         'change review note', 'show input codes', 'show sales codes', 'save this breakdown')
                or q.startswith('i reviewed all ') or NOTE.fullmatch(question.strip()))


def _confirmation(state):
    phrase = f"I reviewed all {month_label(state['period'])} sales postings. Save this breakdown"
    if state.get('corrects'):
        phrase += f" for correction of {TITLES[state['kind']].lower()} v{state['version']}"
    return phrase


def _confirmed(question, previous):
    return (previous.get('stage') == 'confirm' and ' '.join(question.split()).casefold().removesuffix('.')
            == _confirmation(previous).casefold())


def needs_worker(conversation, question, state):
    return bool(state.get('attachments') or _confirmed(question, state))


def _scope(conversation, *, lock=False):
    from .assistant import check
    actor, anchor = conversation.actor, conversation.case
    if conversation.persona != 'chidi' or not actor.is_active:
        raise PermissionDenied
    check(actor, conversation)
    rules = current_set(anchor.tenant, anchor.synthetic)
    if not rules or conversation.scope not in ('project', 'department') or (
            conversation.scope == 'project' and conversation.case_id != rules.home_id):
        raise PermissionDenied
    case = rules.home
    if lock:
        case = type(case).objects.select_for_update().get(pk=case.pk)
    cfg, _, tag = report_ledger.grant(actor, case, lock=lock)
    membership = finance_lead_membership(actor, case)
    if not membership:
        raise PermissionDenied
    authority = digest(['chat/posted-sales/1', str(conversation.pk), actor.pk, membership,
                        conversation.scope, str(anchor.pk), rules.pk, str(case.pk), workspace_name(case), tag])
    return case, cfg, tag, authority


@dataclass
class _View:
    case: object
    kind: str
    period: str
    pin: str
    review: object = None
    prior: object = None
    editions: dict | None = None
    problem: str = ''

    @property
    def editable(self):
        return bool(self.review and self.review.read.payload['complete']
                    and self.editions.get(self.kind, {}).get('status') != 'submitted')

    def state(self, stage, **fields):
        data = dict(stage=stage, kind=self.kind, period=self.period, case_id=str(self.case.pk), **fields)
        if self.review:
            data['ledger_pin'] = self.review.pin
        target = (self.editions or {}).get(self.kind, {})
        if stage != 'saved' and target.get('status') == 'approved':
            data.update(corrects=target['id'], version=target['version'])
        # A new downstream draft does not invalidate a receipt for the current accepted sales source.
        data['pin'] = digest([self.pin, self.editions if stage != 'saved' else None, data])
        return data


def _view(actor, scope, period, kind, *, ledger_pin='', lock=False):
    case, cfg, tag, authority = scope
    if kind not in KINDS:
        raise PermissionDenied
    view = _View(case, kind, period, authority)
    if not period:
        return view
    # Derive a new worksheet only when opening. Follow-ups use Finance's exact saved pin.
    initial = None
    if not ledger_pin:
        initial = report_ledger.latest(case, period, kind)
        layout = report_ledger.layout_for(case, cfg)
        view.pin = digest([authority, initial.pk if initial else None, layout.pk if layout else None])
        if not report_ledger.usable(initial, tag):
            view.problem = 'I need a current, verified ledger reading for this month. Check report inputs and refresh the books.'
            return view
        prior = report_inputs.current(case, period).get('sales')
        candidate = ledger_sales.Review(initial, layout, ledger_sales.carry(initial), prior)
        view.pin = digest([view.pin, candidate.pin])
        if not candidate.rows:
            view.problem = candidate.preview(False)['message']
            return view
        if sum(max(1, len(candidate.suggestions.get(ledger_sales.signature(row), ())))
               for row in candidate.rows) > ledger_sales.MAX_ROWS:
            view.problem = 'This list exceeds the review sheet limit. Use the full sales input file.'
            return view
        ledger_pin = candidate.pin
    view.review, _, _, view.prior = ledger_sales.current(actor, case.pk, period, kind, ledger_pin, lock=lock)
    if initial and view.review.read.pk != initial.pk:
        raise ValidationError('The ledger changed.')
    view.pin = digest([authority, view.review.read.pk, view.review.pin])
    view.editions = {
        key: dict(id=str(row.pk), version=row.version, status=reports.status(row),
                  actions=[a.pk for a in row.actions.all()])
        for key, row in reports.active(case, period).items() if key in KINDS
    }
    return view


def _file(actor, view, info):
    upload, = uploads.files(actor, view.case, [info['id']])
    if not view.editable or upload.sha256 != info['sha'] or upload.size != info['size']:
        raise ValidationError('The file or sales records changed.')
    return upload


def _validated(conversation, view, state):
    fields = {k: state[k] for k in ('file', 'note', 'batch') if k in state}
    stage = state['stage']
    if stage not in STAGES or view.state(stage, **fields) != state:
        raise ValidationError('The worksheet or its authority changed.')
    if stage in ('note', 'confirm'):
        _file(conversation.actor, view, state['file'])
    if stage == 'saved' and (not view.prior or view.prior.pk != state['batch'] or
            not ReportLedgerSource.objects.filter(batch=view.prior, reading=view.review.read).exists()):
        raise ValidationError('The current sales breakdown changed.')


def current(conversation, state):
    from .chat_reports import _cached
    if state in ({}, {'stage': 'denied'}, {'stage': 'changed'}, {'stage': 'cancelled'}):
        return conversation.persona == 'chidi'
    try:
        scope = _cached(conversation, ('sales-authority', str(conversation.pk)), lambda: _scope(conversation))
        key = ('posted-sales', scope[3], state['period'], state['kind'])
        # One current projection suffices across historical rows even when their old pins differ.
        pin = '' if hasattr(conversation, '_chat_read_cache') else state.get('ledger_pin', '')
        view = _cached(conversation, key, lambda: _view(
            conversation.actor, scope, state['period'], state['kind'], ledger_pin=pin))
        _validated(conversation, view, state)
        return True
    except (*DENIED, ValidationError, KeyError, ValueError, TypeError):
        return False


def refresh(conversation, state):
    return None


def _reply(view, state, lines, status, suggestions, *, key='', metrics=()):
    label = month_label(view.period)
    url = f'/finance/reports?case={view.case.pk}&period={view.period}&generate={view.kind}'
    links = [link('Open Finance review', url)]
    if key:
        links.insert(0, link('Download sales review sheet', f'/api/v1/assistant/turns/{key}/download', True))
    sources = []
    if view.review:
        sources.append(dict(label='Finance ledger reading', url=url,
                            record={'field': 'finance_ledger_reading', 'pk': view.review.read.pk}))
    workspace = workspace_name(view.case) + (' · Sample' if view.case.synthetic else '')
    return Reply('\n\n'.join([f'{workspace} · {TITLES[view.kind]} · {label}', *lines]),
                 title='Posted sales · ' + label, kind='reports', status=status, state=state,
                 links=links, sources=sources, metrics=list(metrics), suggestions=suggestions,
                 upload_case_id=str(view.case.pk) if key and view.editable else '')


def _impact(view):
    messages = [
        f'Saving will replace sales v{view.prior.version} with v{view.prior.version + 1} for both management accounts '
        'and business-unit financials.' if view.prior else
        'Saving will create the first sales input for both management accounts and business-unit financials.']
    if view.editions:
        messages.append('Existing reports · ' + ', '.join(
            f"{TITLES[k]} v{v['version']} ({v['status']})" for k, v in view.editions.items()) + '.')
        if any(row['status'] == 'approved' for row in view.editions.values()):
            messages.append('Signed copies stay unchanged. Corrected reports need separate drafts and approval.')
    return ' '.join(messages)


def _sheet(view, key, *, notice='', codes=False):
    if not view.period:
        return Reply('Which reporting month should I use? The sales sheet covers postings from January '
                     'through the date of the ledger reading.', state=view.state('period'), kind='reports',
                     title='Review posted sales', suggestions=['Last month', 'This month'])
    if view.problem:
        return _reply(view, view.state('blocked'), [view.problem], 'Check sales coverage',
                      ['Match QuickBooks to the template', RECHECK, 'Refresh ledger proposals'])
    review = view.review
    details = review.preview(bool(view.prior and ReportLedgerSource.objects.filter(
        batch=view.prior, reading__fingerprint=review.read.fingerprint).exists()))
    through = review.read.payload['through']
    lines = [notice] if notice else []
    with localcontext() as ctx:
        ctx.prec = 64
        posted = sum(Decimal(row['amount']) for row in review.rows)
    stamp = review.read.created_at.astimezone(ZONE).strftime('%d %b %Y · %H:%M')
    lines.append(f"From January through {through}, the ledger reconciles to {details['count']:,} posted "
                 f"{'line' if details['count'] == 1 else 'lines'}. Journal descriptions are omitted.")
    if details['carried']:
        lines.append('Check the earlier choices carried into the sheet. Only matching postings have suggestions.')
    if details['accepted']:
        lines.append('A checked breakdown is already on file for this ledger reading.')
    if codes:
        lines.extend(['Product codes · ' + ', '.join(details['products']), 'Units · ' + ', '.join(details['units'])])
    lines.append('In the private sheet, check columns F to K. Fill in the customer, product, reporting unit and '
                 'date earned. For a split, copy the row and divide Share NGN. Keep the sign and match each posting.')
    lines.append('Use a checked activity only for the exact share it supports. For an approved change of unit, '
                 'give the reference in column M. Use a separate sales file for adjustments across months.')
    suggestions = ['Show sales codes', RECHECK]
    if view.editable:
        lines += [_impact(view), 'Attach one completed .xlsx file here. I’ll check it before asking for your review note.']
        status = 'Awaiting worksheet'
    elif not review.read.payload['complete']:
        status = 'Open period'
        lines.append(f'This is a preparation copy through {through}. The month is still open. '
                     'Refresh the books after month end before confirming.')
        suggestions.insert(0, 'Refresh ledger proposals')
    else:
        status = 'Submitted for review'
        lines.append('The report is under review. It must be returned for changes before the sales input can be edited.')
    return _reply(view, view.state('sheet'), lines, status, suggestions, key=key, metrics=[
        metric('Net posted', f'NGN {posted:,.2f}', 'January through ' + through),
        metric('Posted lines', details['count'], 'Before splits'),
        metric('Earlier choices', details['carried'], 'Review each one'),
        metric('Ledger read', stamp, 'Lagos time')])


def _bytes(item):
    raw = case_uploads.read(item)
    if len(raw) != item.size or hashlib.sha256(raw).hexdigest() != item.sha256:
        raise ValidationError('The worksheet changed.')
    return raw


def _inspect(actor, view, ids):
    if not view.editable or len(ids) != 1:
        raise ValidationError('Attach one completed .xlsx sales review sheet.')
    item, = uploads.files(actor, view.case, ids)
    if not item.name.lower().endswith('.xlsx') or not 0 < item.size <= case_uploads.LIMIT:
        raise ValidationError('Attach one completed .xlsx file up to 5 MiB.')
    rows = report_inputs.read_rows('sales', item, _bytes(item), headings=ledger_sales.COLUMNS)
    records = view.review.classify(rows)
    with localcontext() as ctx:
        ctx.prec = 64
        values = [Decimal(r['posted_amount']) for r in records]
        total = sum(values)
    return dict(id=item.pk, sha=item.sha256, size=item.size, digest=digest(records), count=len(records),
                months=len({r['date'][:7] for r in records}), negative=sum(v < 0 for v in values),
                amount=f'{total:,.2f}')


def _preview(view, info, note='', notice=''):
    state = view.state('confirm' if note else 'note', file=info, note=note)
    lines = [notice] if notice else []
    lines += [f"All {len(view.review.rows):,} postings reconcile to {info['count']:,} shares across "
              f"{info['months']} reporting {'month' if info['months'] == 1 else 'months'}. The signed total is NGN {info['amount']}. "
              f"Negative shares · {info['negative']:,}.",
              _impact(view),
              'This checks the arithmetic. You decide whether the classifications and supporting records are correct. '
              'Saving can resume waiting preparations. It leaves QuickBooks unchanged.']
    if not note:
        lines.append('What record supports this review? Start your answer with “Review note:” or “Reference:” '
                     'and give the evidence you checked, up to 800 characters.')
        return _reply(view, state, lines, 'Review note needed', [OPEN, 'Cancel'])
    confirm = _confirmation(state)
    lines += ['Your review note · ' + note, 'Only after checking the customer, product, reporting unit, date earned '
              f'and corrections for every posting, reply “{confirm}”.']
    return _reply(view, state, lines, 'Your confirmation', [confirm, 'Change review note', 'Cancel'])


@transaction.atomic
def _save(conversation, state, raw):
    actor = conversation.actor
    scope = _scope(conversation, lock=True)
    view = _view(actor, scope, state['period'], state['kind'], ledger_pin=state['ledger_pin'], lock=True)
    _validated(conversation, view, state)
    if not state.get('note') or state['stage'] != 'confirm' or hashlib.sha256(raw).hexdigest() != state['file']['sha']:
        raise ValidationError('Check the current sales review.')
    body = dict(pin=view.review.pin, prior=view.review.prior, coverage='all-postings-reviewed', note=state['note'])
    if state.get('corrects'):
        body['corrects'] = state['corrects']
    from .chat_operations import EXTERNAL_RESERVATION, begin_effect
    begin_effect(EXTERNAL_RESERVATION, view.case.pk)
    batch = ledger_sales.accept(actor, view.case.pk, view.period, view.kind,
                                SimpleUploadedFile('sales-review.xlsx', raw), body)
    receipt = ReportLedgerSource.objects.filter(batch=batch, reading=view.review.read).first()
    if (not receipt or receipt.reason != state['note'] or batch.actor_id != actor.pk
            or batch.source != 'sales' or digest(batch.records) != state['file']['digest']):
        raise ValidationError('The reviewed input changed before it was saved.')
    after = _view(actor, scope, view.period, view.kind)
    if not after.review or after.review.read.pk != view.review.read.pk or after.prior != batch:
        raise ValidationError('The ledger reading changed before the review was recorded.')
    lines = [f'Finance saved sales v{batch.version} with {len(batch.records):,} shares for both management '
             'accounts and business-unit financials. Your review note is on file.',
             'QuickBooks and signed reports are unchanged. Check the remaining inputs before preparing a report.']
    return _reply(after, after.state('saved', batch=batch.pk), lines, 'Sales breakdown saved', [RECHECK, OPEN])


def _period(q, previous):
    try:
        dates = language.dates(q, language.today_local(), 'accounts')
    except ValueError:
        return ''
    if not dates:
        if has(r'years?|months?|weeks?|quarters?|days?|[0-9]{4}|q[1-4]', q):
            return ''
        return previous.get('period', '')
    if len(dates) == 1:
        period, day = dates[0]
        if not day or has('current month|this month', q):
            return period
    return ''


def _changed():
    return Reply('I couldn’t verify the same worksheet, ledger and report versions. Nothing was confirmed. '
                 'Open the sales review sheet again.', kind='reports', state={'stage': 'changed'}, suggestions=[OPEN])


def _handle(conversation, question, previous, key):
    q = text(question)
    actor = conversation.actor
    scope = _scope(conversation)
    if previous.get('case_id') and previous['case_id'] != str(scope[0].pk):
        raise PermissionDenied
    if re.fullmatch(language.CANCEL, q):
        return Reply('I closed the sales review without saving a new breakdown.', kind='reports',
                     state={'stage': 'cancelled'}, suggestions=[OPEN])
    stage = previous.get('stage')
    ids = previous.pop('attachments', [])
    view = None
    if stage in STAGES:
        view = _view(actor, scope, previous['period'], previous['kind'], ledger_pin=previous.get('ledger_pin', ''))
        _validated(conversation, view, previous)
    if ids:
        if stage != 'sheet' or not view.editable:
            return _changed()
        try:
            info = _inspect(actor, view, ids)
        except ValidationError as exc:
            message = exc.messages[0]
            if message.startswith('Journal '):
                message = 'A posting is missing or its shares do not add up. Check every posting against the sheet.'
            elif not message.startswith(('Sales row ', 'Use the downloaded sales review headings',
                                         'Use one worksheet', 'Use plain records', 'Attach one completed',
                                         'A month has no posted activity')):
                message = 'Choose one readable, completed .xlsx with the current sales review headings.'
            return _sheet(view, key, notice=message + ' Nothing was saved. Correct the file and attach it again.')
        return _preview(view, info)
    if _opens(q) or CHOICE.fullmatch(q) or stage == 'period':
        kind = language.kind_for(q, {}) or ('units' if has('units?', q) else previous.get('kind', 'accounts'))
        if kind not in KINDS or previous.get('cutoff'):
            return _changed()
        period = _period(q, previous)
        if view and (period, kind) == (view.period, view.kind):
            return _sheet(view, key)
        return _sheet(_view(actor, scope, period, kind), key)
    if view is None:
        return _changed()
    if q in ('download', 'show the sheet', 'show input codes', 'show sales codes'):
        return _sheet(view, key, codes='codes' in q)
    if stage in ('note', 'confirm'):
        if _confirmed(question, previous):
            item = _file(actor, view, previous['file'])
            return _save(conversation, previous, _bytes(item))
        match = NOTE.fullmatch(question.strip())
        if match or q == 'change review note':
            note = match[1].strip() if match else ''
            if (not 0 < len(note) <= 800 or re.search(r'[\x00-\x1f]', note)
                    or text(note) in ('yes', 'no', 'ok', 'confirm', 'go ahead', 'proceed', 'cancel')
                    or text(note).startswith('i reviewed all ') or not any(c.isalnum() for c in note)):
                note = ''
            return _preview(view, previous['file'], note)
        return _preview(view, previous['file'], previous.get('note', ''), 'Nothing was saved.')
    if stage == 'saved':
        return _reply(view, previous, ['The checked sales input is already on file. I made no changes.'],
                      'Sales breakdown saved', [RECHECK, OPEN])
    return _sheet(view, key)


def handle(conversation, question, previous, key, *, hint=None):
    if conversation.persona != 'chidi':
        return None
    previous = dict(previous or {})
    if hint and not (hint == {'attached': True} and previous.get('attachments')):
        return _changed()
    try:
        return _handle(conversation, question, previous, key)
    except DENIED:
        return Reply('A current Finance Lead can review posted sales in the connected company workspace or '
                     'the Finance department chat.', state={'stage': 'denied'}, kind='reports')
    except (ValidationError, OSError):
        return _changed()


def download(conversation, state):
    if state.get('stage') != 'sheet':
        raise PermissionDenied
    try:
        scope = _scope(conversation)
        view = _view(conversation.actor, scope, state['period'], state['kind'], ledger_pin=state['ledger_pin'])
        _validated(conversation, view, state)
        if not view.review:
            raise PermissionDenied
        raw = ledger_sales.download(conversation.actor, view.case.pk, view.period, view.kind,
                                    dict(pin=view.review.pin, descriptions=False))
        if not current(conversation, state):
            raise PermissionDenied
        return f'sales-review-{view.period}.xlsx', raw
    except (ValidationError, ObjectDoesNotExist, Http404, KeyError):
        raise PermissionDenied from None
