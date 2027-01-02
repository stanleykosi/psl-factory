"""The work pages of three Finance lines as stations: FL4 Fixed assets, FL5 Schedules and FL8 Cash forecast (design engineer, 14 Dec 2026).

One read per line (GET /work/{id}/ppe-stations, /schedules-stations, /forecast-stations) puts what Chidi found beside the person's
own recordings and the sums the boards show (added in the month, depreciation by class, known money in and out), worked out here
with the line's exact decimals so the page never adds anything. Unknown stays null, never 0. The reviews, dates, actuals and
disclosure commands are the lines' existing ones (assets, finance-schedule, forecast routes); the one new command is
POST /work/{id}/station-record, which records that the person checked a station (apps/workflows/finance_line_records).
"""
import re
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404

from adapters.forecast import opening_eligible
from apps.core.read_observation import read_observation
from apps.finance import finding_words, month_books, month_forecast, ppe, register_file, reviewers
from apps.finance import schedules as finance_schedules
from apps.finance.models import ForecastReview, ScheduleWork
from apps.finance.rules import number, total
from apps.identity.services import can
from apps.policy.services import resolve
from apps.workflows import factory_forecast, factory_ppe, factory_schedules, line_stations
from apps.workflows import finance_forecast_records as forecast_records
from apps.workflows import finance_line_records as records

from .commands import require_line
from .finance_reports import MAPPING_REVIEW
from .http import BOOLEAN, DATETIME, ID, REVISION, TEXT, array, choice, endpoint, nullable, obj
from .reviews import VERSIONS
from .work import WORK_RESULT, observed_work

AMOUNT = nullable({'type': 'string'})
NOTE = {'type': 'string'}
UNKNOWN_PERSON = 'Someone no longer on the case'
WHEN = nullable(obj({'by': TEXT, 'at': DATETIME, 'note': NOTE}))
DECISION = nullable(obj({'verdict': TEXT, 'by': TEXT, 'at': DATETIME, 'note': NOTE}))
PERSON = obj({'id': ID, 'name': TEXT, 'role': nullable(TEXT)})
HEADER = obj({'entity': nullable(TEXT), 'period': nullable(TEXT), 'finance_lead': nullable(TEXT), 'preparer': nullable(TEXT)})
CONFIRMED = choice('confirmed', 'not_confirmed')
STATION_WORDS = {'texts': {'type': 'object', 'additionalProperties': nullable(TEXT)}}


def name(user):
    return (user.get_full_name() or user.username) if user else None


def finance_lead(case):
    """The Finance Lead named on this workspace, for the board's sub-line."""
    from apps.identity.team_models import StaffMembership
    row = (StaffMembership.objects.filter(active=True, role='finance-lead', mode='lead', user__is_active=True,
                                          case__tenant=case.tenant, case__synthetic=case.synthetic)
           .select_related('user').order_by('pk').first())
    return name(row.user) if row else None


def header(work, entity=None, period=None):
    return {'entity': entity, 'period': period, 'finance_lead': finance_lead(work.case), 'preparer': name(work.actor)}


def month_name(day):
    """'2026-11-30' or '2026-11' as 'November 2026'."""
    from datetime import date
    if not day:
        return None
    try:
        return date(int(day[:4]), int(day[5:7]), 1).strftime('%B %Y')
    except (ValueError, TypeError):
        return None


def decision_of(row):
    return {'verdict': row.verdict, 'by': name(row.actor), 'at': row.created_at, 'note': row.note} if row else None


def active(case, key):
    try:
        return 'confirmed' if resolve(key, case).status == 'ACTIVE' else 'not_confirmed'
    except (ValidationError, PermissionDenied, KeyError):
        return 'not_confirmed'


# --- FL4 Fixed assets --------------------------------------------------------------------------------------------------------

def undated(asset):
    dates = asset.get('dates')
    return not dates or (not dates.get('delivery_date') and not dates.get('in_service_date'))


def register_summary(payload):
    assets, events = payload['assets'], payload['events']
    category = {a['asset_id']: a['category'] for a in assets}
    moved = total(e['cost_delta'] for e in events) if events else Decimal(0)
    opening = total(a['opening_cost'] for a in assets)
    closing = None if opening is None or moved is None else opening + moved
    control = payload['closing_controls']['cost']
    added = [e for e in events if e['kind'] == 'addition']
    disposed = [e for e in events if e['kind'] == 'disposal']
    by_category = {}
    for e in added:
        row = by_category.setdefault(category.get(e['asset_id']) or 'Other', {'category': category.get(e['asset_id']) or 'Other', 'assets': set(), 'costs': []})
        row['assets'].add(e['asset_id'])
        row['costs'].append(e['cost_delta'])
    return {
        'currency': payload['currency'], 'as_of': payload['label_as_of'], 'period_end': payload['period_end'], 'completeness': payload['completeness'],
        'assets': len(assets), 'opening_cost': number(opening),
        'added': {'count': len({e['asset_id'] for e in added}), 'cost': number(total(e['cost_delta'] for e in added)) if added else None,
                  'by_category': [{'category': r['category'], 'assets': len(r['assets']), 'cost': number(total(r['costs']))} for r in by_category.values()]},
        'disposed': {'count': len({e['asset_id'] for e in disposed}), 'cost': number(total(e['cost_delta'] for e in disposed)) if disposed else None},
        'closing_cost': number(closing), 'control_cost': control,
        'ties': None if closing is None or control is None else closing == Decimal(control),
        'undated': [{'asset_id': a['asset_id'], 'category': a['category']} for a in assets if undated(a)],
    }


def schedule_summary(result, register):
    rows = result['rows']
    classes = {}
    for r in rows:
        c = classes.setdefault(r['category'], {'category': r['category'], 'cost': [], 'charge': [], 'book': [], 'unknown': 0})
        for key, field in (('cost', 'closing_cost'), ('charge', 'charge'), ('book', 'book_value')):
            if r[field] is not None:
                c[key].append(r[field])
        c['unknown'] += r['charge'] is None
    known = lambda values: number(total(values)) if values else None
    undated_ids = {a['asset_id'] for a in register['assets'] if undated(a)} if register else set()
    return {
        'status': result['status'], 'findings': result['findings'], 'currency': result['scope']['currency'],
        'by_class': [{'category': c['category'], 'cost': known(c['cost']), 'charge': known(c['charge']), 'book_value': known(c['book']), 'unknown': c['unknown']}
                     for c in classes.values()],
        'cost': result['totals']['cost'], 'charge_known': known([r['charge'] for r in rows if r['charge'] is not None]),
        'book_value_known': known([r['book_value'] for r in rows if r['book_value'] is not None]),
        'unknown_assets': sum(r['charge'] is None for r in rows), 'undated_assets': len(undated_ids),
        'ties': None if not register or result['totals']['cost'] is None or register['closing_controls']['cost'] is None
        else Decimal(result['totals']['cost']) == Decimal(register['closing_controls']['cost']),
    }


PPE_REGISTER = obj({
    'currency': TEXT, 'as_of': TEXT, 'period_end': TEXT, 'completeness': TEXT, 'assets': {'type': 'integer'}, 'opening_cost': AMOUNT,
    'added': obj({'count': {'type': 'integer'}, 'cost': AMOUNT, 'by_category': array(obj({'category': TEXT, 'assets': {'type': 'integer'}, 'cost': AMOUNT}), limit=100)}),
    'disposed': obj({'count': {'type': 'integer'}, 'cost': AMOUNT}), 'closing_cost': AMOUNT, 'control_cost': AMOUNT, 'ties': nullable(BOOLEAN),
    'undated': array(obj({'asset_id': TEXT, 'category': TEXT}), limit=100)})
PPE_SCHEDULE = obj({
    'status': TEXT, 'findings': array(TEXT), 'currency': TEXT,
    'by_class': array(obj({'category': TEXT, 'cost': AMOUNT, 'charge': AMOUNT, 'book_value': AMOUNT, 'unknown': {'type': 'integer'}}), limit=100),
    'cost': AMOUNT, 'charge_known': AMOUNT, 'book_value_known': AMOUNT, 'unknown_assets': {'type': 'integer'}, 'undated_assets': {'type': 'integer'},
    'ties': nullable(BOOLEAN)})


PPE_CORRECTION = obj({'register_id': ID, 'prior_id': nullable(ID), 'ledger_id': nullable(ID), 'newer_version': nullable({'type': 'integer'}),
                      'notes': array(obj({'id': ID, 'label': TEXT}), limit=20)})


def ppe_correction(actor, work, panel):
    """What the person can do about a schedule held for want of an accounting note: choose one. Nothing else is offered."""
    from apps.core.factory_api.intake_sources import MAPPING, mapping_text
    from apps.finance.models import FinanceRun
    register = panel.get('register')
    if not register or work.cancel_requested or work.status in ('verified', 'cancelled', 'followup_needed'):
        return None
    if not factory_schedules.may_correct(actor, work.case, factory_ppe.DEFINITION, 'ppe.capture') or not all(
            can(actor, work.case, action) for action in ('evidence.add', 'finance.read', 'ppe.report')):
        return None
    newer = ScheduleWork.objects.filter(case=work.case, kind='ppe_register', reference=register.reference,
                                        version__gt=register.version).order_by('-version').first()
    if newer:
        data = factory_ppe.source(work, actor, False)[1]
        return {'register_id': newer.pk, 'prior_id': data['prior_id'], 'ledger_id': data['ledger_id'], 'notes': [], 'newer_version': newer.version}
    held = panel.get('schedule')
    if not held or held.result['status'] != 'held' or 'ledger_note_required' not in held.result['findings']:
        return None
    rows = FinanceRun.objects.filter(case=work.case, kind='mapping').order_by('-pk').values_list('pk', *MAPPING)[:20]
    notes = [{'id': pk, 'label': mapping_text(*values)} for pk, *values in rows]
    return {'register_id': register.pk, 'prior_id': panel['inputs']['prior_id'], 'ledger_id': None, 'notes': notes, 'newer_version': None} if notes else None


@endpoint(response=obj({**VERSIONS, 'stage': TEXT, 'investigated': BOOLEAN, 'texts': STATION_WORDS['texts'], 'header': HEADER,
    'sent': WHEN, 'register_review': DECISION, 'schedule_review': DECISION, 'register': nullable(PPE_REGISTER), 'schedule': nullable(PPE_SCHEDULE),
    'rules': CONFIRMED, 'reviewers': array(TEXT, limit=20), 'can_record': BOOLEAN, 'can_review': BOOLEAN,
    'attached': nullable(TEXT), 'hold': nullable(TEXT), 'correction': nullable(PPE_CORRECTION)}),
    summary='Read the fixed asset line as its stations: the register check, the schedule and what was reviewed')
@read_observation
def ppe_read(request, work_id):
    from apps.policy.ppe_validators import CALC, SOURCE
    actor = request.user
    work, row, _ = observed_work(actor, work_id)
    if work.definition != factory_ppe.DEFINITION:
        raise Http404
    panel = row['ppe']
    stage = (panel['native'] or {}).get('stage') or 'source_review'
    permitted = can(actor, work.case, 'ppe.report')
    register = panel['register'].payload if permitted and panel.get('register') else None
    result = panel['schedule'].result if permitted and panel.get('schedule') and stage in ('output_review', 'complete') else None
    sent = records.latest(work, 'register')
    investigated = work.activities.filter(kind='ACT04', status='succeeded').exists()
    texts = {'register': None if investigated else 'Chidi is working', 'prepare': None, 'review': None, 'review_register': None, 'verify': None}
    if stage == 'returned':
        texts['register'] = 'Returned to you' if panel['schedule'] is None else None
    registered = panel.get('register')
    return {'expected_revision': work.revision, 'case_revision': work.case.revision, 'stage': stage, 'investigated': investigated, 'texts': texts,
            'header': header(work, register['entity'] if register else None, month_name(register['period_end']) if register else None),
            'sent': records.said(sent) and {k: v for k, v in records.said(sent).items() if k != 'payload'},
            'register_review': decision_of(ppe.latest(registered, 'register')) if registered else None,
            'schedule_review': decision_of(ppe.latest(panel['schedule'], 'schedule')) if panel.get('schedule') else None,
            'register': register_summary(register) if register else None, 'schedule': schedule_summary(result, register) if result else None,
            'rules': 'confirmed' if active(work.case, SOURCE) == 'confirmed' and active(work.case, CALC) == 'confirmed' else 'not_confirmed',
            'reviewers': panel['reviewer_names'], 'can_record': records.may_record(actor, work, 'register'), 'can_review': bool(panel['can_review']),
            'attached': register_file.attached_words(registered) if registered and permitted and panel['can_review'] else None,
            'hold': (panel['native'] or {}).get('finding') or None if stage == 'calculation' and permitted else None,
            'correction': ppe_correction(actor, work, panel) if permitted and stage != 'complete' else None}


SCHEDULE_CONFIRMATION = obj({'work_revision': REVISION, 'case_revision': REVISION, 'source_head_id': ID, **MAPPING_REVIEW})
# A press that counts accounts with no postings as ₦0 also says what the page listed.
COUNTING_CONFIRMATION = obj({**SCHEDULE_CONFIRMATION['properties'], 'fingerprint': TEXT}, optional=('fingerprint',))

# --- FL5 Schedules ------------------------------------------------------------------------------------------------------------

GAP_WORDS = {
    'actual_owner_missing': 'An owner', 'source_links_missing': 'Where its figures come from', 'formula_definition_missing': 'Its formulas',
    'consumer_links_missing': 'What it feeds', 'owner_validation_package_missing': 'A worked example, normal and exception',
    'current_owner_examples_acceptance_missing': 'Its examples accepted', 'workbook_missing': 'The workbook',
}


def gap_words(code):
    if code.startswith('missing_dependency:'):
        return 'A linked file: ' + code.split(':', 1)[1]
    if code.startswith('upstream_excluded:'):
        return 'Its upstream schedule ' + code.split(':', 1)[1]
    return GAP_WORDS.get(code) or code.replace('_', ' ').capitalize()


def delivery_of(audit, people, seen, reminders):
    """The receipt of a request: who it was delivered to, when, and when they opened it."""
    if audit is None:
        return None
    return {'to': name(people.get(audit.data['to'])) or UNKNOWN_PERSON, 'at': audit.created_at, 'seen_at': seen.get(records.delivery_key(audit)), 'reminders': reminders}


def reply_of(audit):
    return {'by': name(audit.actor), 'at': audit.created_at, 'note': audit.data['note'], 'evidence_id': audit.data['evidence_id']} if audit else None


# The roles that make someone a fit owner of a schedule or a person to ask for its evidence; accounts that hold none of them are not listed.
OWNER_ACTIONS = ('schedules.read', 'schedules.prepare', 'schedules.report', 'schedules.review')


def people_on(case):
    """The people a schedule's owner can be chosen from: staff holding a schedules role on the case."""
    ids = set(case.grant_set.filter(active=True, action__in=OWNER_ACTIONS).order_by().values_list('user_id', flat=True).distinct()[:200])
    users = get_user_model().objects.filter(is_active=True, pk__in=ids).order_by('first_name', 'username')[:50]
    return [{'id': u.pk, 'name': name(u), 'role': None} for u in users if can(u, case, 'case.read')]


SCHEDULE_ROW = obj({'key': TEXT, 'purpose': TEXT, 'feeds': array(TEXT), 'owner_id': nullable(ID), 'owner': nullable(TEXT), 'owner_named_in_workbook': BOOLEAN,
                    'needs': array(TEXT), 'restricted': BOOLEAN, 'request': nullable(TEXT), 'reminded': BOOLEAN,
                    'delivery': nullable(obj({'to': TEXT, 'at': DATETIME, 'seen_at': nullable(DATETIME), 'reminders': {'type': 'integer'}})),
                    'reply': nullable(obj({'by': TEXT, 'at': DATETIME, 'note': NOTE, 'evidence_id': ID})),
                    # income only: the line itself, in parts the page lays out
                    'line': nullable(obj({'account': TEXT, 'journal': nullable(TEXT), 'line': nullable(TEXT), 'day': nullable(TEXT),
                                          'amount': AMOUNT, 'currency': nullable(TEXT), 'unit': nullable(TEXT),
                                          'group': choice('breakdown', 'added', 'moved')}))})
INCOME_TOTALS = obj({'count': {'type': 'integer'}, 'total': AMOUNT, 'quickbooks_total': AMOUNT, 'label': nullable(TEXT), 'difference': AMOUNT,
                     'allowed': AMOUNT, 'result': choice('same', 'within', 'apart', 'unknown'), 'total_after': AMOUNT,
                     'currency': nullable(TEXT), 'unit': nullable(TEXT), 'by_account': BOOLEAN, 'line_label': TEXT})
CHECK = obj({'state': choice('not_reviewed', 'checking', 'not_running', 'checked', 'changed', 'withdrawn'), 'at': nullable(DATETIME)})
MINE = obj({'schedule': TEXT, 'text': TEXT, 'at': DATETIME, 'answered': BOOLEAN})
REQUEST = obj({'schedule': TEXT, 'owner_id': ID, 'owner': TEXT, 'text': TEXT})


def plain_entity(entity):
    """The company the books came from, by its plain name, never the connection's own key (quickbooks-<number>)."""
    return 'From QuickBooks' if (entity or '').startswith('quickbooks-') else entity


RELATIONSHIP = {'disaggregation': 'A breakdown row.', 'reclassification': 'Moved from another report line.', 'additive': 'Added to the report line.'}


def income_row_words(row, body, names):
    """One income row in words: its account, its amount and what it is treated as."""
    accounts = ', '.join(names.get(a) or a for a in row.get('source_accounts') or []) or row['key']
    return f"{accounts} · {income_amount(row.get('amount'), body.get('currency'))} · " + RELATIONSHIP.get(row['relationship'], 'Treated as ' + row['relationship'].replace('_', ' ') + '.')


def income_value(amount):
    """A stored amount as a Decimal, or None when it cannot be read (never 0)."""
    try:
        value = Decimal(str(amount).replace(',', '').strip())
    except (ArithmeticError, ValueError):
        return None
    return value if value.is_finite() else None


def income_said(value, turn):
    """A stored figure for the page, or None. A mapping drawn from QuickBooks keeps the books' signs (a sale is negative there), so it is
    turned round to read as money earned; a reduction of income stays negative."""
    value = income_value(value) if value is not None else None
    if value is None:
        return None
    return format(abs(value) if value == 0 else value.copy_negate() if turn else value, 'f')


def income_lines(actor, work, parent, body):
    """{row key: its line} for the page: account names, journal and day, only for a person who may open the books."""
    from apps.finance import month_books
    say = month_books.account_words(actor, parent)
    turn = month_books.read_of(parent) is not None
    evidence = factory_schedules.source(work, actor, False)[1]
    sales = {}
    for origin in (parent.source.evidence.source, evidence.source):
        read = month_books.opened_read(actor, work.case, origin)
        sales.update({s['ref']: s for s in (read.payload.get('sales') or [])} if read else {})
    lines = {}
    for r in body['rows']:
        sale = sales.get(r['key']) or {}
        accounts = ', '.join(say(a) for a in r.get('source_accounts') or [])
        target = r.get('unit')
        lines[r['key']] = {'account': accounts or ('Income line' if re.fullmatch('[0-9a-f]{32}', r['key']) else r['key']),
                           'journal': sale.get('journal'), 'line': sale.get('line'), 'day': sale.get('date'),
                           'amount': income_said(r.get('amount'), turn), 'currency': body.get('currency'),
                           'unit': None if target == month_books.MAJOR or not target else target.replace('_', ' '),
                           'group': {'additive': 'added', 'reclassification': 'moved'}.get(r['relationship'], 'breakdown')}
    return lines


def income_totals(parent, body, schedule):
    """The total being signed and what it is compared with, from the saved result: nothing is worked out again but the sign."""
    from apps.finance import month_books
    from apps.finance.books_rules import LINE_NAMES
    from apps.finance.schedules import INCOME
    from apps.policy.models import Configuration
    from apps.policy.services import reference_values
    result = schedule.result
    turn = month_books.read_of(parent) is not None
    children = [r for r in body['rows'] if r['relationship'] == 'disaggregation']
    extra = any(r['relationship'] != 'disaggregation' for r in body['rows'])
    total = income_said(result.get('child_total'), turn) if children else None
    quickbooks = income_said(result.get('converted_parent'), turn)
    gap = income_value(result.get('child_residual')) if result.get('child_residual') is not None else None
    allowed = None
    pinned = Configuration.objects.filter(case_id=schedule.case_id, component=INCOME, pk=(schedule.snapshot.get('policy') or {}).get('id')).first()
    if pinned:
        try:
            allowed = reference_values(pinned)[0]['child_tolerance']
        except (ValidationError, PermissionDenied, KeyError):
            pass
    outcome = ('unknown' if total is None or quickbooks is None or gap is None
               else 'apart' if 'child_parent_difference' in result['findings'] else 'same' if gap == 0 else 'within')
    unit = result.get('target_unit')
    accounts = [r['source_accounts'][:1] for r in body['rows']]
    return {'count': len(children), 'total': total, 'quickbooks_total': quickbooks,
            'label': result.get('parent_label') if result.get('parent_basis') else 'Income for the year so far' if turn else None,
            'difference': None if outcome == 'unknown' else format(abs(gap), 'f'), 'allowed': allowed, 'result': outcome,
            'total_after': income_said(result.get('adjusted_total'), turn) if extra else None,
            'currency': body.get('currency'), 'unit': None if unit == month_books.MAJOR or not unit else unit.replace('_', ' '),
            'line_label': LINE_NAMES.get(result.get('report_line'), result.get('report_line') or ''),
            # Over the most one detail holds, each row is an account's total for the month (month_books.income_body).
            'by_account': turn and all(a and r['key'] == f'{a[0]}-{body["period"]}' for a, r in zip(accounts, body['rows']))}


def drawn_from_books(evidence, data):
    """Whether the income detail itself was drawn from the books: Chidi's record, with no other figures supplied in its place."""
    from apps.finance import month_books
    from adapters.schedules import SuppliedScheduleAdapter

    if not month_books.made_by_chidi(evidence):
        return False
    if data['payload'] is None:
        return True
    rows = lambda body: sorted((r['key'], str(r['amount']), r['source_accounts']) for r in body['rows'])
    return rows(data['payload']) == rows(SuppliedScheduleAdapter().read(evidence, 'income_detail'))


def schedule_check(work, row, schedule, latest, stage):
    """Where the factory's check of this exact schedule stands, each state with its own time."""
    from .work import verification_events
    if latest and latest.verdict == 'revoke':
        return {'state': 'withdrawn', 'at': latest.created_at}
    if not latest or latest.verdict != 'approve':
        return {'state': 'not_reviewed', 'at': None}
    at = verification_events().filter(activity__work=work, result__schedule=schedule.pk).values_list('created_at', flat=True).first()
    if stage != 'complete':
        return {'state': 'changed', 'at': at}
    if at is not None and work.status == 'verified':
        return {'state': 'checked' if line_stations.verified(work, row) else 'changed', 'at': at}
    return {'state': 'checking' if factory_schedules.running(work) else 'not_running', 'at': None}


def income_amount(amount, currency):
    """An income row's amount as the rest of Finance writes money ("₦945,157", "−₦1,200.50", "USD 1,200"); an unreadable amount says so, never 0."""
    from apps.pmo.sow_document import money

    try:
        value = Decimal(str(amount).replace(',', '').strip())
    except (ArithmeticError, ValueError):
        return 'Amount not available'
    return ('−' if value < 0 and money(currency, abs(value)) != money(currency, Decimal(0)) else '') + money(currency, abs(value))


def count_offer(actor, case, parent, names):
    """The ₦0 button for a mapping drafted before accounts with no postings counted as 0. Offered only on the month's current read; a
    person who is not the Finance Lead is told who can, from the read the mapping was drawn from."""
    from apps.identity.factory_access import finance_lead_membership
    read = month_books.current_read(actor, case, parent)
    lead = bool(finance_lead_membership(actor, case))
    if read is None and lead:
        return None   # no current read (QuickBooks not connected, or not read since): nothing to count on
    read = read or month_books.read_of(parent)
    keys = month_books.countable(parent, read)
    if not keys:
        return None
    can_do = month_books.can_count(actor, case, parent)
    if can_do and month_books.standing(actor, parent) != 'open':
        return None   # the count adopts this mapping, so it is offered only on one that can be opened
    maps = can_do and month_books.maps_unreviewed(case) and bool(month_books.rules_pending(actor, case, parent))
    what = 'this account' if len(keys) == 1 else f'these {len(keys)} accounts'
    return {'label': f'Count {what} as ₦0 and confirm the mapping' + (' and account maps' if maps else ''), 'can': can_do,
            'why': None if can_do else 'Ask the Finance Lead: they can count these as ₦0 and confirm the mapping.',
            'accounts': [names.get(k) or k for k in keys], 'counting': keys, 'covers_maps': maps,
            'fingerprint': month_books.counted_fingerprint(parent, read, keys), 'said': None, 'redraw': False}


def maps_to_confirm(actor, case, parent, body, names, latest=None):
    """The hold on the mapping has an action where it is (factory_schedules.confirm_maps): confirm the account maps for the month, or, for
    a mapping still missing figures for accounts with no postings, count them as ₦0 and confirm it, naming each one first. Where a rule
    now gives other rows than the newest mapping has, the action is to draw it again; nothing is confirmed until the new one is read."""
    month = month_name(body.get('period') or '') or 'the month'
    offer = count_offer(actor, case, parent, names) if parent.kind == 'mapping' else None
    if offer:
        return offer
    latest = latest or month_books.latest_mapping(case, parent.result['period']) or parent
    if not month_books.same_figures(parent, latest):
        return {'label': f'Check the account maps for {month}', 'can': False,
                'why': 'The account rows changed. Review the new mapping on the monthly reports page, then use the newer records.',
                'accounts': [], 'covers_maps': True, 'fingerprint': None, 'said': None, 'redraw': False}
    waiting = latest.pk != parent.pk or month_books.maps_unreviewed(case) or month_books.unconfirmed(case, latest)
    if not waiting and month_books.is_current(latest):
        return None
    may = month_books.can_confirm(actor, case) and can(actor, case, 'finance.calculate')
    state = month_books.standing(actor, latest) if may else 'open'
    if state == 'open' and not waiting:
        return None
    if reviewers.missing(case, 'accounts'):
        return {'label': f'Confirm the account maps for {month}', 'can': False, 'why': 'No one is named to review this yet. ' + reviewers.ASK,
                'accounts': [], 'covers_maps': True, 'fingerprint': None, 'said': month_books.why_again(case, latest), 'redraw': False}
    if state != 'open':
        drawable = state == 'redraw'
        why, where = (None, None) if drawable else month_books.not_drawn(case, latest)
        return {'label': 'Draw the mapping again', 'can': drawable,
                'why': why, 'where': where, 'accounts': [], 'covers_maps': drawable,
                'fingerprint': None, 'redraw': True,
                'said': ('A finance rule changed the account mapping after it was drawn. Draw it again, then check it before you confirm it.'
                         if drawable else 'The account mapping cannot be confirmed yet.')}
    pending = latest.pk != parent.pk or month_books.rules_pending(actor, case, latest) or month_books.unconfirmed(case, latest)
    can_do = may and bool(pending)
    return {'label': f'Confirm the account maps for {month}', 'can': can_do,
            'why': None if can_do else 'Only the Finance Lead, or the reviewer Finance names for the account maps, confirms them.',
            'accounts': [], 'covers_maps': True, 'fingerprint': None,
            'said': month_books.why_again(case, latest), 'redraw': False}


@endpoint(response=obj({**VERSIONS, 'kind': choice('income', 'inventory'), 'stage': TEXT, 'investigated': BOOLEAN, 'texts': STATION_WORDS['texts'],
    'header': HEADER, 'workbook': nullable(TEXT), 'coverage': nullable(TEXT), 'holds': array(TEXT, limit=40),
    'fixes': array(obj({'text': TEXT, 'url': TEXT, 'where': TEXT}), limit=20),
    'accounts': array(obj({'account': TEXT, 'why': TEXT, 'url': TEXT, 'where': TEXT}), limit=30), 'accounts_total': {'type': 'integer'},
    'no_postings': array(obj({'account': TEXT, 'basis': choice('no_postings')}), limit=30), 'no_postings_total': {'type': 'integer'},
    'no_postings_words': TEXT,
    'correction': nullable(obj({'label': TEXT, 'source': obj({'kind': choice('income', 'inventory'), 'parent_id': nullable(ID), 'evidence_id': ID,
                                                             'payload': nullable(finance_schedules.DETAIL)})})),
    'confirm': nullable(obj({'label': TEXT, 'can': BOOLEAN, 'why': nullable(TEXT), 'where': nullable(obj({'label': TEXT, 'url': TEXT})), 'accounts': array(TEXT, limit=500), 'covers_maps': BOOLEAN,
                             'fingerprint': nullable(TEXT), 'said': nullable(TEXT), 'redraw': BOOLEAN,
                             'review': SCHEDULE_CONFIRMATION})), 'schedules': array(SCHEDULE_ROW, limit=100),
    'people': array(PERSON, limit=50), 'inventory': WHEN, 'requests': WHEN, 'reminder': WHEN,
    'monthly_performance': obj({'policy': TEXT, 'recorded': nullable(TEXT)}), 'rules': CONFIRMED, 'review_hold': nullable(TEXT),
    'reviewers': array(TEXT, limit=20), 'can_record': BOOLEAN, 'can_review': BOOLEAN, 'links': {'type': 'integer'},
    'mine': array(MINE, limit=100), 'replies': {'type': 'integer'},
    'income': nullable(INCOME_TOTALS), 'drawn_from_books': BOOLEAN, 'decision': DECISION, 'check': nullable(CHECK)}),
    summary='Read the schedule inventory as its stations: what each schedule feeds, owns and still needs, the requests and what came back')
@read_observation
def schedules_read(request, work_id):
    from apps.finance.schedules import INCOME, INVENTORY
    actor = request.user
    work, row, _ = observed_work(actor, work_id)
    if work.definition != factory_schedules.DEFINITION:
        raise Http404
    panel = row['schedules']
    kind = (work.request or {}).get('kind', 'income')
    stage = (panel['native'] or {}).get('stage') or 'preparation'
    investigated = work.activities.filter(kind='ACT04', status='succeeded').exists()
    body, parent, drawn = {}, None, False
    if can(actor, work.case, 'schedules.read'):
        data, evidence, parent, body = factory_schedules.source(work, actor, False)
        drawn = kind == 'income' and drawn_from_books(evidence, data)
    held = panel['schedule'].result if panel.get('schedule') and panel['schedule'].result['status'] == 'held' else None
    saved, asked, reminded = records.latest(work, 'inventory'), records.latest(work, 'requests'), records.latest(work, 'reminder')
    chosen = records.said(saved)['payload'] if saved else {}
    sent = {r['schedule']: r['text'] for r in (records.said(asked) or {}).get('payload', {}).get('requests', [])}
    nudged = set((records.said(reminded) or {}).get('payload', {}).get('schedules', []))
    keys = {s['key'] for s in body.get('schedules', [])}
    users = {u.pk: u for u in get_user_model().objects.filter(pk__in={s['owner_id'] for s in body.get('schedules', []) if s['owner_id']}
                                                              | {int(v) for v in chosen.get('owners', {}).values()})}
    sent_rows = records.deliveries(work, actor)
    answers = records.replies(work, sent_rows)
    from apps.core.alert_models import AlertRead
    from apps.core.models import Audit
    seen = dict(AlertRead.objects.filter(key__in=[records.delivery_key(a) for a in sent_rows.values()]).values_list('key', 'read_at'))
    nudges = {}
    for r in Audit.objects.filter(case_id=work.case_id, action=records.REMINDER, data__work=work.pk, data__source=work.source_head_id):
        nudges[r.data['schedule']] = nudges.get(r.data['schedule'], 0) + 1
    people = {u.pk: u for u in get_user_model().objects.filter(pk__in={a.data['to'] for a in sent_rows.values()})}
    ready = panel['schedule'].result if panel.get('schedule') else None
    gaps = {r['key']: r['gaps'] for r in (ready or {}).get('schedules', [])}
    schedules = []
    say = month_books.account_words(actor, parent) if kind == 'income' and parent is not None else None
    names = {r['account']: say(r['account']) for r in parent.result['rows']} if say else {}
    lines = income_lines(actor, work, parent, body) if say and body.get('rows') else {}
    if kind == 'income':
        # the income schedule's own rows, read from the same record the schedule page shows
        needs = {}
        for code in (held or {}).get('findings', []):
            key, _, row_key = code.partition(':')
            if row_key:
                needs.setdefault(row_key, []).extend(factory_schedules.finding_words({'findings': [code]}))
        for r in body.get('rows', []):
            schedules.append({'key': r['key'], 'purpose': income_row_words(r, body, names), 'feeds': [body['report_line']], 'owner_id': None,
                              'owner': None, 'owner_named_in_workbook': False, 'needs': needs.get(r['key'], []), 'restricted': False, 'request': None,
                              'reminded': False, 'delivery': None, 'reply': None, 'line': lines.get(r['key'])})
    for s in body.get('schedules', []):
        owner_id = int(chosen.get('owners', {}).get(s['key']) or 0) or s['owner_id']
        if s['key'] in gaps:
            codes = gaps[s['key']]
        else:
            codes = list(s['gaps'])
            codes += ['missing_dependency:' + k for k in s['dependencies'] if k not in keys]
            codes += [c for c, empty in (('actual_owner_missing', not owner_id), ('source_links_missing', not s['source_evidence_ids']),
                                         ('formula_definition_missing', not s['formula_evidence_ids']), ('consumer_links_missing', not s['consumer_refs'])) if empty]
        codes = [c for c in codes if not (c == 'actual_owner_missing' and owner_id)]
        schedules.append({'key': s['key'], 'purpose': s['purpose'], 'feeds': s['consumer_refs'], 'owner_id': owner_id or None,
                          'owner': name(users.get(owner_id)), 'owner_named_in_workbook': bool(s['owner_id']), 'needs': [gap_words(c) for c in codes],
                          'restricted': s['restricted'], 'request': sent.get(s['key']), 'reminded': s['key'] in nudged,
                          'delivery': delivery_of(sent_rows.get(s['key']), people, seen, nudges.get(s['key'], 0)), 'reply': reply_of(answers.get(s['key'])),
                          'line': None})
    policy = (ready or {}).get('monthly_performance')
    if policy is None:
        try:
            from apps.policy.services import active_component, reference_values
            policy = reference_values(active_component(INVENTORY, work.case))[0]['monthly_performance']
        except (ValidationError, PermissionDenied):
            policy = 'undecided'
    empty = month_books.mapped_without_postings(parent) if parent is not None and kind == 'income' else set()
    nothing = [{'account': names.get(r['account']) or r['account'], 'basis': month_books.NO_POSTINGS}
               for r in (parent.result['rows'] if empty else []) if r['account'] in empty]
    confirm = None
    # A verified schedule adopts a confirmed successor through correction only.
    if parent is not None and kind == 'income' and work.status != 'verified':
        latest = month_books.latest_mapping(work.case, parent.result['period']) or parent
        confirm = maps_to_confirm(actor, work.case, parent, body, names, latest)
    counting = set(confirm.pop('counting', ())) if confirm else set()
    held_accounts, held_total = finding_words.accounts(parent.result['rows'], names, counting=counting) if parent is not None and kind == 'income' else ([], 0)
    # The maps hold stays said when the button on offer does not cover it.
    answered = confirm is not None and (confirm['covers_maps'] or not month_books.maps_unreviewed(work.case))
    if confirm:
        confirm.setdefault('where', None)   # the page that puts it right, where something else has to change first
        confirm['review'] = {'work_revision': work.revision, 'case_revision': work.case.revision,
                             'source_head_id': work.source_head_id, **month_books.mapping_review(
                                 parent if confirm['fingerprint'] or not confirm['can'] else latest)}
    correction = None
    if (can(actor, work.case, 'schedules.report') and not work.cancel_requested and work.status not in ('cancelled', 'followup_needed')
            and factory_schedules.may_correct(actor, work.case, factory_schedules.DEFINITION, 'schedules.prepare')):
        try:
            correction = factory_schedules.newer_source(work, actor)
        except (ValidationError, PermissionDenied):
            pass
    texts = {'inventory': None if investigated else 'Chidi is working', 'ask': None, 'wait': None, 'review': None, 'verify': None}
    from apps.core.factory_api.schedule_work import review_hold
    # The saved version of exactly what is on the page: after a correction and before the rebuild there is none.
    saved_schedule = panel.get('schedule')
    if saved_schedule is not None and (not body or saved_schedule.payload != body or saved_schedule.parent_id != (parent.pk if parent else None)):
        saved_schedule = None
    latest_review = saved_schedule.reviews.select_related('actor').order_by('-pk').first() if saved_schedule else None
    return {'expected_revision': work.revision, 'case_revision': work.case.revision, 'kind': kind, 'stage': stage, 'investigated': investigated,
            'texts': texts, 'header': header(work, plain_entity(body.get('entity')), month_name(body.get('period') or '') or None),
            'workbook': 'The workbook is attached' if body.get('workbook_evidence_id') else None, 'coverage': body.get('coverage'),
            'holds': factory_schedules.finding_words(held) if held and kind == 'income' else [],
            'fixes': [f for f in (panel['native'] or {}).get('fixes') or [] if not (answered and f['text'] in finding_words.CONFIRMED_HERE)], 'accounts': held_accounts, 'accounts_total': held_total,
            'no_postings': nothing[:finding_words.ACCOUNT_LIMIT], 'no_postings_total': len(nothing),
            'no_postings_words': month_books.NO_POSTINGS_WORDS,
            'confirm': confirm, 'correction': correction,
            'schedules': schedules, 'people': people_on(work.case) if can(actor, work.case, 'schedules.prepare') else [],
            'inventory': records.said(saved) and {k: v for k, v in records.said(saved).items() if k != 'payload'},
            'requests': records.said(asked) and {k: v for k, v in records.said(asked).items() if k != 'payload'},
            'reminder': records.said(reminded) and {k: v for k, v in records.said(reminded).items() if k != 'payload'},
            'monthly_performance': {'policy': policy, 'recorded': chosen.get('monthly_performance')},
            'income': income_totals(parent, body, saved_schedule) if kind == 'income' and saved_schedule and parent is not None else None,
            'drawn_from_books': drawn,
            'decision': decision_of(latest_review),
            'check': schedule_check(work, row, saved_schedule, latest_review, stage) if saved_schedule else None,
            'rules': active(work.case, INCOME if kind == 'income' else INVENTORY), 'review_hold': review_hold(work.case, kind, stage) if can(actor, work.case, 'schedules.read') else None,
            'reviewers': panel['reviewer_names'], 'can_record': records.may_record(actor, work, 'inventory'), 'can_review': bool(panel['can_review']),
            'links': len(panel.get('links') or []),
            'mine': [{'schedule': k, 'text': a.data['text'], 'at': a.created_at, 'answered': k in answers} for k, a in sent_rows.items() if a.data['to'] == actor.pk],
            'replies': len(answers)}


# --- FL8 Cash forecast ------------------------------------------------------------------------------------------------------

def dec_sum(values):
    values = list(values)
    return number(total(values)) if values else None


def group_sum(items):
    known = [i['amount'] for i in items if i['amount'] is not None]
    return {'count': len(items), 'known': len(known), 'unknown': len(items) - len(known), 'known_total': dec_sum(known)}


def inputs_summary(payload, labels=None, accounts=None, added=()):
    labels, accounts = labels or {}, accounts or {}
    items = payload['items']
    kinds = {'receivable': 'receivable', 'other_inflow': 'other_inflow', 'outflow': 'outflow'}
    groups = {k: group_sum([i for i in items if i['kind'] == k]) for k in kinds}
    commitments = {c: group_sum([i for i in items if i['kind'] == 'outflow' and i['commitment'] == c]) for c in ('reported_commitment', 'forecast_only')}
    money_in = [i['amount'] for i in items if i['kind'] != 'outflow' and i['amount'] is not None]
    money_out = [i['amount'] for i in items if i['kind'] == 'outflow' and i['amount'] is not None]
    net = number(total([*money_in, *(Decimal(value).copy_negate() for value in money_out)]))
    return {
        'as_of': payload['as_of'], 'months': payload['months'], 'currency': payload['currency'], 'entity': payload['entity'],
        'receivable': groups['receivable'], 'other_inflow': groups['other_inflow'], 'outflow': groups['outflow'], 'commitments': commitments,
        'money_in_known': dec_sum(money_in), 'money_out_known': dec_sum(money_out), 'net_known': net,
        'items': [{'key': i['key'], 'label': labels.get(i['key'], i['key']), 'added': i['key'] in added,
                   'book_key': added[i['key']].get('book_key') if i['key'] in added else None, 'kind': i['kind'],
                   'owner': i['owner'], 'amount': i['amount'], 'expected_on': i['expected_on'], 'original_due': i['original_due'],
                   'commitment': i['commitment'], 'uncertainty': i.get('uncertainty'), 'changed': sorted(i.get('was', {})),
                   'was_amount': i.get('was', {}).get('amount'), 'was_expected_on': i.get('was', {}).get('expected_on'), 'why': added[i['key']]['why'] if i['key'] in added else i.get('why')} for i in items[:100]],
        'openings': [{'account': o['account'], 'label': accounts.get(o['account'], o['account']), 'amount': o['amount'], 'observed_on': o['observed_on'], 'changed': 'was' in o,
                      'was_amount': o.get('was', {}).get('amount'), 'why': o.get('why')} for o in payload['openings']],
        'opening_total': dec_sum([o['amount'] for o in payload['openings']]) if (
            {o['account'] for o in payload['openings']} == set(payload['coverage']['accounts'])
            and payload['months'][0] <= payload['as_of'][:7]
            and all(o['amount'] is not None and opening_eligible(o, payload['as_of']) for o in payload['openings'])) else None,
        'accounts': payload['coverage']['accounts'], 'inflows': payload['coverage']['inflows'], 'outflows': payload['coverage']['outflows'],
        'omissions': payload['coverage']['omissions'],
    }


GROUP = obj({'count': {'type': 'integer'}, 'known': {'type': 'integer'}, 'unknown': {'type': 'integer'}, 'known_total': AMOUNT})
INPUTS = obj({
    'as_of': TEXT, 'months': array(TEXT, limit=24), 'currency': TEXT, 'entity': TEXT, 'receivable': GROUP, 'other_inflow': GROUP, 'outflow': GROUP,
    'commitments': obj({'reported_commitment': GROUP, 'forecast_only': GROUP}), 'money_in_known': AMOUNT, 'money_out_known': AMOUNT, 'net_known': AMOUNT,
    'items': array(obj({'key': TEXT, 'label': TEXT, 'added': BOOLEAN, 'book_key': nullable(TEXT), 'kind': TEXT, 'owner': TEXT, 'amount': AMOUNT, 'expected_on': nullable(TEXT), 'original_due': nullable(TEXT),
                        'commitment': TEXT, 'uncertainty': nullable(TEXT), 'changed': array(TEXT, limit=2), 'was_amount': AMOUNT,
                        'was_expected_on': nullable(TEXT), 'why': nullable(TEXT)}), limit=100),
    'openings': array(obj({'account': TEXT, 'label': TEXT, 'amount': AMOUNT, 'observed_on': TEXT, 'changed': BOOLEAN, 'was_amount': AMOUNT, 'why': nullable(TEXT)}), limit=100),
    'opening_total': AMOUNT,
    'accounts': array(TEXT, limit=100), 'inflows': TEXT, 'outflows': TEXT, 'omissions': array(TEXT, limit=100)})
FORECAST_DECISION = nullable(obj({'verdict': TEXT, 'role': TEXT, 'by': TEXT, 'at': DATETIME, 'note': NOTE}))


def unsettled(result, work, carried, labels):
    """Items with an amount still owed (or unknown) after the month's expected date: what a roll would carry, and what was chosen."""
    return [{'key': i['key'], 'label': labels.get(i['key'], i['key']), 'kind': i['kind'], 'residual': i['residual'], 'expected_on': i['expected_on'], 'owner': i['owner'],
             'rolled': forecast_records.rolled_times(work, i['key']), 'carry': carried.get(i['key'])}
            for i in result['items'] if i['residual'] is None or Decimal(i['residual']) > 0]


WEEK = obj({'week': {'type': 'integer'}, 'from': TEXT, 'to': TEXT, 'inflow': AMOUNT, 'outflow': AMOUNT, 'closing': AMOUNT})
FORECAST_GAP = obj({'key': TEXT, 'what': TEXT, 'instead': TEXT, 'who': TEXT})
RELEASE = obj({'configured': BOOLEAN, 'roles': array(TEXT, limit=20), 'approvers': array(TEXT, limit=50), 'done': WHEN, 'for_this_forecast': BOOLEAN,
               'can_release': BOOLEAN, 'hold': nullable(TEXT)})
CARRY = obj({'new_date': TEXT, 'why': TEXT})
ROLL = obj({'hold': nullable(TEXT), 'done': WHEN, 'start': nullable(TEXT), 'weeks': nullable({'type': 'integer'}), 'can_roll': BOOLEAN, 'new_version': nullable(TEXT),
            'carried': {'type': 'integer'}})


@endpoint(response=obj({**VERSIONS, 'stage': TEXT, 'audience': choice('internal', 'management', 'group'), 'investigated': BOOLEAN,
    'texts': STATION_WORDS['texts'], 'header': HEADER, 'inputs': nullable(INPUTS), 'inputs_saved': WHEN, 'opening_saved': WHEN,
    'review': FORECAST_DECISION, 'method': CONFIRMED, 'lowest': nullable(obj({'month': TEXT, 'closing': AMOUNT})),
    'opening_cost': AMOUNT, 'closing': AMOUNT, 'weeks': array(WEEK, limit=14), 'lowest_week': nullable(obj({'week': {'type': 'integer'}, 'closing': AMOUNT})),
    'release': RELEASE, 'roll': ROLL, 'changes': {'type': 'integer'},
    'basis': nullable(TEXT), 'asks': array(TEXT, limit=200), 'unsettled': array(obj({'key': TEXT, 'label': TEXT, 'kind': TEXT, 'residual': AMOUNT, 'expected_on': nullable(TEXT), 'owner': TEXT, 'rolled': {'type': 'integer'},
                            'carry': nullable(CARRY)}), limit=200),
    'reviewers': array(TEXT, limit=20), 'can_record': BOOLEAN, 'can_review': BOOLEAN, 'can_actuals': BOOLEAN, 'receipts': {'type': 'integer'},
    'recipients': array(TEXT, limit=100), 'provisional': BOOLEAN, 'not_in': array(FORECAST_GAP, limit=32), 'hold': nullable(TEXT),
    'internal_waits': nullable(TEXT), 'decimals': nullable({'type': 'integer'}), 'not_worked_out': nullable(TEXT),
    'approve_again': nullable(TEXT), 'approve_by': nullable(TEXT),
    'earlier': obj({'rows': array(obj({'key': TEXT, 'label': TEXT, 'added': BOOLEAN, 'direction': nullable(choice('in', 'out')), 'book_key': nullable(TEXT),
                                       'amount': AMOUNT, 'expected_on': nullable(TEXT), 'why': TEXT, 'usable': BOOLEAN}), limit=200),
                    'openings': array(obj({'account': TEXT, 'label': TEXT, 'amount': AMOUNT, 'why': TEXT, 'usable': BOOLEAN}), limit=100)}),
    'approval_current': BOOLEAN, 'decisions': obj({v: array(TEXT, limit=20) for v in ('approve', 'return', 'reject')}),
    'in_books': array(obj({'key': TEXT, 'account': TEXT, 'balance': TEXT, 'remaining': TEXT, 'excess': BOOLEAN, 'direction': nullable(choice('in', 'out')),
                           'group': choice('owed', 'check'), 'note': nullable(TEXT), 'added': BOOLEAN}), limit=1000)}),
    summary='Read the cash forecast as its stations: the inputs, the opening cash, the calculation and what happened after')
@read_observation
def forecast_read(request, work_id):
    from apps.finance import forecast as forecast_line
    from apps.finance.forecast import METHOD
    actor = request.user
    work, row, _ = observed_work(actor, work_id)
    if work.definition != factory_forecast.DEFINITION:
        raise Http404
    panel = row['forecast']
    status = panel['status']
    permitted = can(actor, work.case, 'finance.read')
    scenario, run = panel['scenario'], panel['run']
    stage = status['stage']
    investigated = work.activities.filter(kind='ACT04', status='succeeded').exists()
    saved_inputs, saved_opening = records.latest(work, 'inputs'), records.latest(work, 'opening')
    laid = forecast_records.overlaid(forecast_records.original(work, scenario), saved_inputs and saved_inputs.data.get('payload'), saved_opening and saved_opening.data.get('payload'))
    # a forecast Chidi drafted shows the books' account names, invoice numbers and its start; a row Finance added shows Finance's words
    drafted = month_forecast.drafted(scenario)
    from apps.workflows.factory_ledger import readable
    try:
        readable(actor, work.case)
        private = True
    except PermissionDenied:
        private = False
    labels = month_forecast.item_labels(actor, scenario) if permitted else {}
    added = month_forecast.added_rows(scenario) if permitted else {}
    if not private:
        added = {key: {'why': body['why']} for key, body in added.items()}
    inputs = inputs_summary(laid, labels, month_forecast.account_labels(scenario) if private else {}, added) if permitted and panel['intake_current'] else None
    result = run.result if permitted and run is not None and stage not in ('source', 'rework') else None
    review = ForecastReview.objects.filter(run=run).select_related('actor').order_by('-pk').first() if permitted and run and stage != 'source' else None
    periods = result['periods'] if result else []
    closings = [(p['month'], p['closing']) for p in periods if p['closing'] is not None]
    low = min(closings, key=lambda c: Decimal(c[1])) if closings else None
    texts = {'inputs': None if investigated else 'Chidi is working', 'opening': None, 'review': 'Calculating' if stage in ('calculate',) and investigated else None,
             'versions': None, 'actuals': None, 'roll': None}
    docs = row.get('jobs') or []
    recipients = [u['username'] for u in (panel['group_disclosure'] or {}).get('recipients', [])]
    audience = status.get('audience') or (panel.get('selection') or {}).get('audience') or 'internal'
    weekly = forecast_records.weeks(result, forecast_records.weekly_actuals(run)) if result else []
    known_weeks = [(w['week'], w['closing']) for w in weekly if w['closing'] is not None]
    low_week = min(known_weeks, key=lambda w: Decimal(w[1])) if known_weeks else None
    roles = forecast_records.release_roles(work.case, audience) if audience != 'group' else []
    approvers = forecast_records.approvers(work, roles)
    released = records.latest(work, 'release')
    state = gaps_state(actor, work, run if result else None, review, panel['selection'])
    stands = state.pop('stands')
    again = state['approve_again']
    as_of = scenario.payload['as_of']
    approve_by = forecast_line.approve_by(as_of).isoformat() if run and not stands and forecast_line.current_start(as_of) else None
    can_record = records.may_record(actor, work, 'inputs')
    earlier = earlier_typed(actor, work, scenario) if private and inputs is not None and can_record and not stands else {'rows': [], 'openings': []}
    if review and review.verdict == 'approve' and not stands:
        review = None
    state['hold'] = state['hold'] or status.get('approval_held')
    if stage == 'rework':
        state['hold'] = status.get('finding') or 'Recalculate before approving.'
    may_roll = bool(released and run and forecast_records.released(work, run))
    # Once sent, a later staff or Setup change does not turn the release into one for an earlier calculation.
    exact_release = may_roll or bool(released and run and stands and work.status == 'verified' and (released.data.get('payload') or {}).get('run') == run.pk)
    rolled = records.latest(work, 'roll')
    carried = {i['key']: {'new_date': i['new_date'], 'why': i['why']} for i in ((rolled.data.get('payload') or {}).get('items', []) if rolled else [])}
    # A release and a roll forward are offered only when they would be accepted: `again` is empty while a set-up reason shows instead.
    sourced = stands and forecast_records.sources_current(actor, work)
    strict = sourced and not forecast_line.approve_again(run)
    release = {'configured': bool(roles), 'roles': roles, 'approvers': [name(u) for u in approvers], 'done': records.said(released) and {k: v for k, v in records.said(released).items() if k != 'payload'},
               'for_this_forecast': exact_release and stands,
               'can_release': strict and bool(roles) and records.may_record(actor, work, 'release') and forecast_records.holds_release(actor, work.case, roles),
               'hold': forecast_records.NOT_SET if not roles and audience != 'group' else
               forecast_records.SOURCES_LOST if stands and not sourced and not again and work.status != 'verified' else None}
    roll = {'hold': forecast_records.roll_hold(work, run) if released and run and not may_roll else None,
            'done': records.said(rolled) and {k: v for k, v in records.said(rolled).items() if k != 'payload'},
            'start': (rolled.data.get('payload') or {}).get('start') if rolled else None, 'weeks': (rolled.data.get('payload') or {}).get('weeks') if rolled else None,
            'can_roll': sourced and may_roll and records.may_record(actor, work, 'roll') and audience != 'group',
            'new_version': 'A new forecast version needs the bank statements for the new start before it can be made.' if rolled else None, 'carried': len(carried)}
    waits = factory_forecast.internal_waits(work, panel['selection']) if month_forecast.drafted(scenario) and audience != 'group' else None
    return {'expected_revision': work.revision, 'case_revision': work.case.revision, 'stage': stage, 'audience': audience,
            'investigated': investigated, 'texts': texts, **state,
            'approval_current': stands, 'decisions': panel['decisions'],
            'decimals': (forecast_records.amount_rule(work.case) or {}).get('decimal_places'), 'not_worked_out': status.get('not_worked_out'),
            'in_books': month_forecast.in_the_books(scenario) if private and inputs is not None else [], 'internal_waits': waits if stands and not again else None,
            'approve_by': approve_by, 'earlier': earlier,
            'basis': month_forecast.basis_line(date.fromisoformat(scenario.payload['as_of'])) if drafted else None,
            'asks': month_forecast.asks(laid, labels) if drafted and inputs is not None else [],
            'header': header(work, work.case.title if drafted else scenario.payload['entity'], scenario.payload['as_of'][:7] and month_name(scenario.payload['as_of'])),
            'inputs': inputs, 'inputs_saved': records.said(saved_inputs) and {k: v for k, v in records.said(saved_inputs).items() if k != 'payload'},
            'opening_saved': records.said(saved_opening) and {k: v for k, v in records.said(saved_opening).items() if k != 'payload'},
            'review': {'verdict': review.verdict, 'role': review.role, 'by': name(review.actor), 'at': review.created_at, 'note': review.reason} if review else None,
            'method': active(work.case, METHOD), 'lowest': {'month': low[0], 'closing': low[1]} if low else None,
            'opening_cost': periods[0]['opening'] if periods else None, 'closing': periods[-1]['closing'] if periods else None,
            'weeks': weekly, 'lowest_week': {'week': low_week[0], 'closing': low_week[1]} if low_week else None, 'release': release, 'roll': roll,
            'changes': sum(len((r.data.get('payload') or {}).get('changes', [])) for r in (saved_inputs, saved_opening) if r),
            'unsettled': unsettled(result, work, carried, labels) if result else [], 'reviewers': [name(actor)] if panel['review_roles'] else [],
            'can_record': can_record, 'can_review': bool(panel['review_roles']),
            'can_actuals': can(actor, work.case, 'finance.forecast.actual'), 'receipts': sum(len(j.receipts) for j in docs), 'recipients': recipients}


def gaps_state(actor, work, run, review, selected):
    """Provisional, what is not in, and why approval is held. After approval, the list as it was signed."""
    from apps.finance import forecast, forecast_gaps
    none = {'provisional': False, 'not_in': [], 'hold': None, 'stands': False, 'approve_again': None}
    if run is None:
        return none
    try:
        if review is not None and review.verdict == 'approve' and forecast.approval_stands(run):
            provisional, not_in = forecast_gaps.signed(run)
            again = None if work.status == 'verified' else factory_forecast.approve_again(work, run, selected)
            held = None
            if again and again not in forecast.NEEDS_ACCESS:
                # Approving again signs today's list, so that is the one to show, with what would stop it.
                missing, held, _ = forecast.fresh_gaps(run)
                if missing is not None:
                    provisional, not_in = bool(missing), missing
            return {'provisional': provisional, 'not_in': not_in, 'hold': held, 'stands': True, 'approve_again': again}
        if run.result['status'] == 'held':
            return {**none, 'hold': forecast_gaps.NO_METHOD if 'D10.forecast_inclusion_rule_id' in ' '.join(run.result['findings']) else
                    'The forecast can’t be approved while the calculation is held.'}
        try:
            forecast.check_sources(run)
        except ValidationError as exc:
            return {**none, 'hold': ' '.join(exc.messages)}
        missing = forecast_gaps.missing(run)
        return {**none, 'provisional': bool(missing), 'not_in': missing, 'hold': forecast_gaps.hold(run)}
    except (ValidationError, PermissionDenied):
        return none


def earlier_typed(actor, work, scenario):
    """What was typed before a redraft from the books, to read and use again. A row or account the new draft lacks cannot be used."""
    found = forecast_records.typed_before_redraft(work)
    if not found:
        return {'rows': [], 'openings': []}
    old, added, changes, balances = found
    labels = month_forecast.item_labels(actor, old)
    books = {b['key'] for b in month_forecast.in_the_books(scenario)}
    keys = {i['key'] for i in scenario.payload['items']}
    rows = [{'key': key, 'label': body['what'], 'added': True, 'direction': body['direction'],
             'book_key': body.get('book_key') if body.get('book_key') in books else None, 'amount': body['amount'],
             'expected_on': body['expected_on'], 'why': body['why'], 'usable': True} for key, body in added.items()]
    rows += [{'key': c['key'], 'label': labels.get(c['key'], c['key']), 'added': False, 'direction': None, 'book_key': None,
              'amount': c.get('amount'), 'expected_on': c.get('expected_on'), 'why': c['why'], 'usable': c['key'] in keys} for c in changes]
    names = month_forecast.account_labels(old)
    accounts = {o['account'] for o in scenario.payload['openings']}
    return {'rows': rows, 'openings': [{'account': b['account'], 'label': names.get(b['account'], b['account']), 'amount': b['amount'],
                                        'why': b['why'], 'usable': b['account'] in accounts} for b in balances]}


# --- the one new command -------------------------------------------------------------------------------------------------------

# More than eight decimals reaches the service, which names the row and the forecast method's own limit.
INPUT_AMOUNT = {**TEXT, 'pattern': r'^[0-9]{1,23}(\.[0-9]{1,30})?$'}
INPUT_DATE = {**TEXT, 'format': 'date'}
INPUT_WHY = {**TEXT, 'maxLength': forecast_records.WHY_LIMIT}
INPUT_CHANGE = {'anyOf': [
    obj({'key': TEXT, 'why': INPUT_WHY, 'amount': INPUT_AMOUNT, 'expected_on': INPUT_DATE}, optional=(optional,))
    for optional in ('amount', 'expected_on')
]}
INPUT_ADDITION = obj({'key': TEXT, 'book_key': TEXT, 'direction': choice('in', 'out'), 'what': {**TEXT, 'maxLength': forecast_records.WHAT_LIMIT},
                      'amount': nullable(INPUT_AMOUNT), 'expected_on': INPUT_DATE, 'why': INPUT_WHY}, optional=('key', 'book_key'))
INPUT_PAYLOAD = obj({'changes': array(INPUT_CHANGE, limit=month_forecast.LIMIT),
                     'added': array(INPUT_ADDITION, limit=forecast_records.ADDED_LIMIT)}, optional=('added',))
STATION_FIELDS = {**VERSIONS, 'note': {'type': 'string', 'maxLength': 2000}}
STATION_RECORD = {'oneOf': [
    obj({**STATION_FIELDS, 'station': choice('inputs'), 'payload': INPUT_PAYLOAD}, optional=('note',)),
    obj({**STATION_FIELDS, 'station': choice('register', 'opening', 'release', 'roll', 'inventory', 'requests', 'reminder'),
         'payload': {'type': 'object'}}, optional=('note', 'payload')),
]}


@endpoint(method='POST', request=STATION_RECORD,
    response=WORK_RESULT, summary='Record that you checked a Finance station: the register, the inputs, the opening cash, the inventory or the requests')
def station_record(request, work_id, *, body):
    from .work import result
    from apps.workflows.models import FactoryWork
    found = FactoryWork.objects.filter(pk=work_id).first()
    if found is None or found.definition not in records.STATIONS:
        raise Http404
    require_line(request.user, work_id, found.definition)
    work = records.record(request.user, work_id, body['expected_revision'], body['case_revision'], body['station'],
                          body.get('note', ''), body.get('payload'))
    return result(work)


@endpoint(method='POST', request=COUNTING_CONFIRMATION, response=obj({'confirmed': BOOLEAN}), status=201,
          summary='Finance confirms the account maps (or counts accounts with no postings as ₦0 and confirms the mapping) where the schedules '
                  'hold is, then the schedule is drawn again on them')
def schedule_confirm_maps(request, work_id, *, body):
    require_line(request.user, work_id, factory_schedules.DEFINITION)
    factory_schedules.redraw_before_confirming(request.user, work_id)
    factory_schedules.confirm_maps(request.user, work_id, **body)
    return {'confirmed': True}


@endpoint(method='POST', request=obj({}), response=obj({'drawn': BOOLEAN}), status=201,
          summary='Draw the account mapping again where a finance rule now gives other rows, keeping the old draft. Nothing is confirmed')
def schedule_redraw_maps(request, work_id, *, body):
    from apps.workflows.models import FactoryWork
    if not FactoryWork.objects.filter(pk=work_id, definition=factory_schedules.DEFINITION).exists():
        raise Http404
    require_line(request.user, work_id, factory_schedules.DEFINITION)
    return {'drawn': factory_schedules.redraw_before_confirming(request.user, work_id)}


@endpoint(method='POST', request=obj({'schedule': TEXT, 'note': {'type': 'string', 'maxLength': records.REPLY_LIMIT}}),
          response=WORK_RESULT, summary='Answer a request sent to you for a schedule: your words are kept as evidence and the waiting station picks them up')
def schedule_reply(request, work_id, *, body):
    from .work import result
    from apps.workflows.models import FactoryWork
    found = FactoryWork.objects.filter(pk=work_id).first()
    if found is None or found.definition != factory_schedules.DEFINITION:
        raise Http404
    require_line(request.user, work_id, found.definition)
    return result(records.reply(request.user, work_id, body['schedule'], body['note']))
