"""Chidi's dated receivables register. Only Finance can resolve and link an issuance."""
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal, localcontext
import re

from django.core.exceptions import ObjectDoesNotExist, PermissionDenied, ValidationError
from django.db import transaction
from django.http import Http404

from apps.core.presentation import workspace_name
from apps.documents.contracts import digest
from apps.finance import report_invoices, report_register, reports, revenue
from apps.finance.report_calculations import money
from apps.identity.factory_access import finance_lead_membership
from apps.policy.organisation_rules import current_set
from . import chat_report_intents as language
from .chat_report_intents import month_label, text
from .chat_types import Reply, link, metric


OPEN = 'Show the invoice register'
OLDER = 'Older invoices'
LATEST = 'Latest invoices'
REVIEW = 'Review payment coverage'
MORE = 'Next linked invoices'
START = re.compile(
    r'^(?:(?:chidi,?|please|can you|could you|would you) )*'
    r'(?:(?:show|open|view|list|check|review|see|read|pull up)(?: me)? )?(?:the |our |my )?'
    r'(?:issued )?invoice register\b')
MONTH = re.compile(r'(?:(?:for|through|in) )?(?:(' + language.MONTH + r')\.?(?:[, ]+20[0-9]{2})?|'
                   r'20[0-9]{2}[-/][0-9]{1,2}|[0-9]{1,2}/20[0-9]{2}|'
                   r'(?:last|this|current|previous|prior) month)(?: please)?')
SELECT = re.compile(r'^(?:(?:please )?(?:select|choose|pick|include|add|link) )?(?:rows?|invoices?|psl-inv-)\b'
                    r'|^(?:select|choose|pick) ')
FOLLOW = {text(OLDER), text(LATEST), text(REVIEW), text(MORE), 'next', 'next page', 'first page',
          'yes', 'ok', 'confirm', 'proceed', 'go ahead', 'link these invoices', 'confirm payment coverage'}
ACTIVE = {'page', 'preview', 'linked', 'coverage', 'confirmed'}
DENIED = (PermissionDenied, Http404, ObjectDoesNotExist)


def matches(conversation, question, previous=None):
    if conversation.persona != 'chidi':
        return False
    q = text(question)
    if START.match(q):
        return True
    if (previous or {}).get('stage') not in ACTIVE | {'period'}:
        return False
    return bool(q in FOLLOW or SELECT.match(q) or q.startswith('i checked the ') or MONTH.fullmatch(q)
                or re.fullmatch(language.CANCEL, q))


def _attestation(stage, period, version=None):
    label = month_label(period)
    if stage == 'preview':
        phrase = f'I checked the {label} invoice list. Link these invoices'
    else:
        phrase = (f'I checked the {label} list. All payments and corrections are recorded here. '
                  'I have no separate adjustments to add.')
    return phrase + f' For correction of receivables v{version}.' if version else phrase


def needs_worker(conversation, question, previous):
    # The register stores a private file. Never promote a generic assent or an extracted argument.
    stage = previous.get('stage')
    if stage not in ('preview', 'coverage') or not previous.get('period'):
        return False
    if stage == 'coverage' and not previous.get('last_page'):
        return False
    phrase = _attestation(stage, previous['period'], previous.get('version'))
    return ' '.join(question.split()).casefold().removesuffix('.') == phrase.casefold().removesuffix('.')


def _period(value):
    if MONTH.fullmatch(value):
        try:
            [(period, _)] = language.dates(value, language.today_local(), 'receivables')
            return period
        except ValueError:
            pass


class _WrongScope(Exception):
    pass


def _scope(conversation, *, lock=False):
    from .assistant import check
    actor, anchor = conversation.actor, conversation.case
    if conversation.persona != 'chidi' or not actor.is_active:
        raise PermissionDenied
    check(actor, conversation)
    grant = finance_lead_membership(actor, anchor)
    if not grant:
        raise PermissionDenied
    rules = current_set(anchor.tenant, anchor.synthetic)
    if conversation.scope == 'department':
        if not rules:
            raise _WrongScope('The organisation needs a current home workspace for its invoice register.')
        target = rules.home_id
    elif conversation.scope == 'project':
        if rules and rules.home_id == anchor.pk:
            raise _WrongScope('This workspace holds the company register. Open a Finance department chat '
                              'with Chidi to review invoices across projects.')
        target = anchor.pk
    else:
        raise PermissionDenied
    cases = revenue.finance_cases(actor, True).filter(tenant=anchor.tenant, synthetic=anchor.synthetic)
    case = (cases.select_for_update() if lock else cases).get(pk=target)
    pin = digest(['chat/register/1', str(conversation.pk), actor.pk, grant, conversation.scope, str(anchor.pk),
                  anchor.tenant, anchor.synthetic, rules.pk if rules else None, str(case.pk), workspace_name(case)])
    return case, pin, rules.pk if rules else None


@dataclass
class _Reading:
    case: object
    scope: str
    period: str
    before: str
    page: dict
    resolved: tuple
    edition: dict

    def state(self, stage, selected=(), offset=0):
        state = dict(stage=stage, case_id=str(self.case.pk), period=self.period, before=self.before,
                     selected=list(selected), offset=offset)
        if self.edition.get('state') == 'approved':
            state.update(corrects=str(self.edition['id']), version=self.edition['version'])
        if stage == 'coverage':
            state['last_page'] = offset + report_register.PAGE >= self.page['linked']
        resolved = self.resolved if stage in ('coverage', 'confirmed') else ()
        state['pin'] = digest([self.scope, state, report_register.PAGE, self.page, resolved, self.edition])
        return state


def _read(actor, scope, period, before='', *, coverage=False):
    case, pin, rules_id = scope
    page = report_register.page(actor, case.pk, period, before or None)
    bills, payments = report_register.batches(case, period)
    if (page['prior'], page['payments']) != (report_register.prior(bills), report_register.prior(payments)):
        raise ValidationError('The invoice or payment file changed.')
    # A previous selection may refer to a project which no longer appears on any page.
    report_invoices.check_access(actor, case, True, report_invoices.project_ids(bills))
    resolved = ()
    if coverage and page['linked'] and page['can_confirm']:
        resolved = report_invoices.compiled(case, period, report_invoices.native_selection(bills))
    # The native query expands to other projects only for the current home. A concurrent
    # change of home must never turn a project chat into an organisation-wide view.
    rules = current_set(case.tenant, case.synthetic)
    if (rules.pk if rules else None) != rules_id:
        raise PermissionDenied
    edition = {}
    signed = reports.active(case, period).get('receivables')
    if signed and reports.status(signed) in ('submitted', 'approved'):
        view = reports.read(actor, signed)
        edition = {k: view[k] for k in ('id', 'state', 'version', 'pin', 'stale')}
    return _Reading(case, pin, period, before, page, resolved, edition)


def _validated(conversation, scope, state):
    from .chat_reports import _cached
    stage = state['stage']
    if stage not in ACTIVE:
        raise ValidationError('Open the current invoice register.')
    period, before = state['period'], state['before']
    coverage = stage in ('coverage', 'confirmed')
    key = ('invoice-register', scope[1], period, before, coverage)
    live = _cached(conversation, key, lambda: _read(conversation.actor, scope, period, before, coverage=coverage))
    if state != live.state(stage, state['selected'], state['offset']):
        raise ValidationError('The invoice list or access changed.')
    return live


def _month_prompt(scope):
    case, pin, _ = scope
    return Reply('Which reporting month should I use? The register includes earlier invoices issued through '
                 'that month. Choose a single month, such as November 2026.',
                 state=dict(stage='period', case_id=str(case.pk), pin=pin), title='Invoice register', kind='reports',
                 suggestions=['Last month', 'This month'])


def current(conversation, state):
    from .chat_reports import _cached
    # The dispatcher uses {} for its generic, unscoped recovery response.
    if state in ({}, {'stage': 'denied'}, {'stage': 'changed'}, {'stage': 'cancelled'}):
        return conversation.persona == 'chidi'
    try:
        scope = _cached(conversation, ('register-authority', str(conversation.pk)), lambda: _scope(conversation))
        if state.get('stage') == 'period':
            return state == _month_prompt(scope).state
        _validated(conversation, scope, state)
        return True
    except (*DENIED, _WrongScope, ValidationError, KeyError, TypeError, ValueError):
        return False


def refresh(conversation, state):
    return None


def _selection(q, items):
    """Only complete lists of visible row numbers or exact printed numbers, never free-text guesses."""
    value = re.sub(r'^(?:please )?(?:select|choose|pick|include|add|link) ', '', q)
    value = re.sub(r'^(?:rows?|invoices?) ', '', value)
    rows = []
    for part in re.split(r'\s*,\s*(?:and )?| and | & ', value):
        match = re.fullmatch(r'#?([1-9][0-9]?)(?:(?: *[-–] *| to | through )#?([1-9][0-9]?))?', part)
        if match:
            first, last = int(match[1]), int(match[2] or match[1])
            if not first <= last <= len(items):
                return []
            rows.extend(items[first-1:last])
        elif re.fullmatch(r'psl-inv-[0-9]{4}-[0-9]+', part):
            found = [r for r in items if r['numbered'] and r['number'].casefold() == part]
            if len(found) != 1:
                return []
            rows.extend(found)
        else:
            return []
        if len(rows) > len(items):
            return []
    if len({r['id'] for r in rows}) != len(rows) or any(r['state'] != 'ready' for r in rows):
        return []
    return [r['id'] for r in rows]


def _clean(label):
    return ' '.join(str(label or '').split())


def _line(index, row):
    label = _clean(row['number'])
    if not row['numbered']:
        label += ' (original invoice reference)'
    status = {'ready': 'Ready', 'linked': 'Already linked', 'overlap': 'Overlaps a file',
              'review': 'Check invoice details'}[row['state']]
    due = 'Due ' + row['due'] if row['due'] else 'Due date missing'
    return (f"{index}. {label} · {row['currency']} {row['amount']} · {status}\n"
            f"{_clean(row['customer']) or 'Customer missing'} · {_clean(row['project'])} · "
            f"Issued {row['date']} · {due}")


def _reply(live, state, body, status, suggestions):
    label = month_label(live.period)
    workspace = _clean(workspace_name(live.case)) + (' · Sample' if live.case.synthetic else '')
    url = f'/finance/reports?case={live.case.pk}&period={live.period}&generate=receivables'
    if state.get('corrects'):
        body += (f"\n\nReceivables v{state['version']} is signed. Any updates to these records will need "
                 'a separate draft and fresh approval.')
    return Reply(body, state=state, kind='reports', title=f'Invoice register · {label}', status=status,
                 metrics=[metric('Receivables', label, workspace), metric('Linked invoices', live.page['linked'])],
                 suggestions=suggestions, links=[link('Open receivables', url)])


def _return(live):
    return 'Check receivables for ' + month_label(live.period)


def _page(live, note='', stage='page'):
    page = live.page
    lines, suggestions = [], []
    if note:
        lines.append(note)
    held = live.edition.get('state') == 'submitted'
    if held:
        lines.append('Receivables is under review. Return the submitted version before updating this list.')
    if page['items']:
        lines.append(f"Issued through {month_label(live.period)} · Lagos dates. These are invoice amounts "
                     "before payments and corrections.")
        lines.extend(_line(i, row) for i, row in enumerate(page['items'], 1))
        ready = [i for i, row in enumerate(page['items'], 1) if row['state'] == 'ready']
        if ready and not held:
            lines.append(f'Choose ready rows on this page, for example “Select row {ready[0]}”, '
                         'or use the full PSL-INV number. I’ll show your choices before linking.')
            suggestions.append(f'Select row {ready[0]}')
    else:
        lines.append(f'I found no issued invoices in this view through {month_label(live.period)}. '
                     'That alone cannot establish a zero balance.')
    if page['confirmed']:
        lines.append('Payment coverage confirmed for the current list.')
    elif not page['can_confirm']:
        lines.append('Keep the separate payments file for other bills and adjustments. '
                     'I can’t confirm payment coverage from this register.')
    elif page['linked'] and not held:
        lines.append('Payment coverage is still open. Review it only after linking all the invoices you need.')
        suggestions.insert(0, REVIEW)
    if page['before']:
        suggestions.append(OLDER)
    if live.before:
        suggestions.append(LATEST)
    suggestions.insert(1, _return(live))
    if page['confirmed'] and live.edition.get('state') == 'approved':
        suggestions.insert(0, 'Prepare a corrected draft')
    return _reply(live, live.state(stage), '\n\n'.join(lines),
                  {'linked': 'Invoices linked', 'confirmed': 'Coverage confirmed'}.get(stage, 'Issued invoices'),
                  suggestions)


def _preview(live, selected):
    lines = [f'Link these invoices to {month_label(live.period)} receivables?']
    lines.extend(_line(i, row) for i, row in enumerate(live.page['items'], 1) if row['id'] in selected)
    lines.append('Applied payments and approved corrections follow each invoice. I’ll keep other bills and '
                 'opening balances. A waiting preparation can resume under your access.')
    lines.append('This links only the invoices shown above. Payment coverage for the new list is separate.')
    confirm = _attestation('preview', live.period, live.edition.get('version'))
    lines.append(f'After checking the list, say “{confirm}”.')
    return _reply(live, live.state('preview', selected), '\n\n'.join(lines), 'Check your selection',
                  [confirm, LATEST, 'Cancel'])


def _coverage(live, offset):
    if live.page['confirmed']:
        return _page(live, 'That list already has a payment coverage confirmation.', 'confirmed')
    if not live.resolved:
        return _page(live, 'Coverage needs a linked invoice list with no separate payments file.')
    bills, events, problems = live.resolved
    if problems or len(bills) != live.page['linked']:
        return _page(live, 'The linked records need review before coverage can be confirmed. '
                     'Check the invoice references and payment details in receivables.')
    end = min(offset + report_register.PAGE, len(bills))
    if not 0 <= offset < end:
        raise ValidationError('Review the current linked amounts.')
    lines = [f"Linked invoices {offset+1}–{end} of {len(bills)} through {month_label(live.period)}. "
             "Check each against your records for other payments or corrections."]
    totals = defaultdict(lambda: defaultdict(Decimal))
    with localcontext() as ctx:
        ctx.prec = 80
        for event in events:
            totals[event['invoice']][event['type']] += Decimal(event['amount'])
        for i, row in enumerate(bills[offset:end], offset+1):
            detail = totals[row['invoice']]
            applied = [f'{name} NGN {money(detail[k])}' for k, name in (
                ('receipt', 'Applied'), ('debit', 'Debit corrections'), ('credit', 'Credit corrections')) if k in detail]
            lines.append(f"{i}. {_clean(row['invoice'])} · {_clean(row['customer'])} · Issued {row['date']} · "
                         f"NGN {row['amount']}\n" + (' · '.join(applied) or 'No applied payments or approved corrections found.'))
    if end < len(bills):
        action = MORE
        lines.append('Review the remaining invoices before confirming coverage.')
    else:
        action = _attestation('coverage', live.period, live.edition.get('version'))
        lines.append('A missing payment entry does not establish that nothing was paid. Only if you checked '
                     f'the entire list and have nothing else to include, say “{action}”')
    return _reply(live, live.state('coverage', offset=offset), '\n\n'.join(lines),
                  'Review payment coverage', [action, LATEST, 'Cancel'])


def _attach(conversation, live, previous):
    coverage = previous['stage'] == 'coverage'
    page = live.page
    items = [{'id': row['id'], 'pin': row['pin']} for row in page['items'] if row['id'] in previous['selected']]
    if coverage:
        if (not live.resolved or live.resolved[2] or page['confirmed'] or items
                or len(live.resolved[0]) != page['linked']
                or previous['offset'] + report_register.PAGE < page['linked']):
            raise ValidationError('Finish checking the full list.')
    elif not items or len(items) != len(previous['selected']):
        raise ValidationError('Select the exact invoices.')
    body = dict(items=items, prior=page['prior'], payments=page['payments'], checked=True, all_recorded=coverage)
    reports.correction_target(conversation.actor, live.case, live.period, 'receivables',
                              previous.get('corrects'), editing=True)
    from .chat_operations import EXTERNAL_RESERVATION, begin_effect
    begin_effect(EXTERNAL_RESERVATION, live.case.pk)
    result = report_register.attach(conversation.actor, live.case.pk, live.period, body)
    scope = _scope(conversation)
    if scope[1] != live.scope:
        raise ValidationError('The workspace changed.')
    saved = _read(conversation.actor, scope, live.period, live.before, coverage=coverage)
    if coverage:
        if not saved.page['confirmed'] or saved.resolved != live.resolved:
            raise ValidationError('Check the current payments.')
        return _page(saved, 'I recorded your confirmation that all payments and corrections for this list '
                     'are here. The report still needs its own checks.', 'confirmed')
    linked = {r['id'] for r in saved.page['items'] if r['state'] == 'linked'}
    if result['added'] != len(items) or not set(previous['selected']) <= linked:
        raise ValidationError('Review the current selections.')
    noun = 'invoice' if len(items) == 1 else 'invoices'
    return _page(saved, f"I linked {len(items)} {noun} to {month_label(live.period)} receivables. "
                 "I haven’t confirmed payment coverage.", 'linked')


def _changed():
    return Reply('The list, your access or the report inputs may have changed. Nothing was linked or '
                 'confirmed by this request. Open the register again to check the current records.',
                 state={'stage': 'changed'}, kind='reports', suggestions=[OPEN])


@transaction.atomic
def _handle(conversation, question, previous):
    write = needs_worker(conversation, question, previous)
    scope = _scope(conversation, lock=write)
    q = text(question)
    start = START.match(q)
    stage = previous.get('stage')
    if previous.get('case_id') and previous['case_id'] != str(scope[0].pk):
        raise _WrongScope('That report belongs to another workspace. Open the invoice register in the '
                          'corresponding project chat or the Finance department chat for company reports.')
    if re.fullmatch(language.CANCEL, q):
        return Reply('I closed the register without changing the list.', state={'stage': 'cancelled'},
                     kind='reports', suggestions=[OPEN])
    if stage == 'period' and previous != _month_prompt(scope).state:
        return _changed()
    live = _validated(conversation, scope, previous) if stage in ACTIVE else None
    if write:
        return _attach(conversation, live, previous)
    if start or MONTH.fullmatch(q) or stage == 'period':
        value = q[start.end():].strip() if start else q
        # Only a verified report handoff or this conversation's own dated view supplies a missing date.
        period = _period(value) if value else previous.get('period')
        if not period:
            return _month_prompt(scope)
        return _page(_read(conversation.actor, scope, period))
    if not live:
        return _changed()
    if q in (text(LATEST), 'first page'):
        return _page(_read(conversation.actor, scope, live.period))
    if q in (text(OLDER), 'next page', 'next'):
        if live.page['before'] and stage not in ('preview', 'coverage'):
            return _page(_read(conversation.actor, scope, live.period, str(live.page['before'])))
        if stage not in ('preview', 'coverage'):
            return _page(live, 'There are no older invoices in this register.')
    if live.edition.get('state') == 'submitted':
        return _page(live)
    if stage in ('preview', 'coverage') and SELECT.match(q):
        return _page(live, 'I cleared the previous review. Select from the current rows below.')
    if stage == 'preview':
        return _preview(live, previous['selected'])
    if stage == 'coverage':
        offset = previous['offset']
        if q == text(MORE) and offset + report_register.PAGE < live.page['linked']:
            offset += report_register.PAGE
        return _coverage(live, offset)
    if stage == 'confirmed' and q == text(_attestation('coverage', live.period, live.edition.get('version'))):
        return _page(live, 'Your coverage confirmation is already on file. I made no changes.', 'confirmed')
    if stage == 'linked' and q == text(_attestation('preview', live.period, live.edition.get('version'))):
        return _page(live, 'Your last selection is already linked. I made no changes.', 'linked')
    if q == text(REVIEW):
        return _coverage(_read(conversation.actor, scope, live.period, live.before, coverage=True), 0)
    if SELECT.match(q):
        selected = _selection(q, live.page['items'])
        if selected:
            return _preview(live, selected)
        return _page(live, 'I couldn’t select that exact list. Choose each ready row once on this page. '
                     'Rows that overlap a file or need review can’t be added here.')
    return _page(live, 'Nothing changed. Select invoices first, then check the list before confirming.')


def handle(conversation, question, previous, key, *, hint=None):
    if conversation.persona != 'chidi':
        return None
    previous = previous or {}
    if hint or previous.get('attachments'):
        return _changed()
    try:
        return _handle(conversation, question, previous)
    except _WrongScope as exc:
        return Reply(str(exc), state={'stage': 'denied'}, kind='reports')
    except DENIED:
        return Reply('I can only open this register for a current Finance Lead with access to the '
                     'workspace and every linked project.', state={'stage': 'denied'}, kind='reports')
    except ValidationError:
        return _changed()
