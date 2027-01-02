"""Chidi's starting records for the Finance station lines, made from the month's QuickBooks read (design engineer, 18 Dec 2026).

The month's books are read once (apps/finance/report_ledger.obtain stores a ReportLedgerReading at the organisation home). From that stored
read, never a new call to QuickBooks, Chidi makes the records the monthly hub's lines start from, each through the line's own validator and
service:

- a private copy of the read (`qbo_month_read`): the accounts, their balances and the month's sales lines as QuickBooks returned them;
- the ledger reading (`ledger_source`, the shape `apps.finance.ledger.SOURCE` checks) for the ledger line;
- the account mapping (a `FinanceRun` of kind `mapping`, from the trial balance through `analysis.capture_source` and `map_source`) and
  the income detail (`income_detail`, the shape `apps.finance.schedules.DETAIL` checks) for the schedules line.

Every record names its origin ("Read from QuickBooks by Chidi", the read's id and when it was checked) in its evidence source. One read makes
one record of each kind; a newer read makes a new version. A value the read does not give stays unknown (null, or an empty amount the import
marks "Unknown amount; not zero"), never 0; the one exception is an income or cost account with no postings in a complete read of the
month, which is ₦0 and labelled so (`no_postings`). Values the read cannot give (which company the rules name, whose postings are checked and the Finance
treatment of the ledger checks, the income report line and units) come only from PSL's own active rules; when a rule is missing or does not
name one value, the record is not made and the hub says what to set. Nothing is written to QuickBooks.
"""
import csv
import hashlib
import io
import json
import re
from types import SimpleNamespace
from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.core.models import Case, Evidence
from apps.core.read_observation import observed_value
from apps.core.services import add_evidence, event
from apps.documents.contracts import digest, validate
from apps.policy.services import reference_values, resolve

from . import month_finished, report_ledger
from .models import FinanceRun, FinancialImport
from .report_models import ReportLedgerReading
from .rules import number, total

ORIGIN = 'chidi:quickbooks-read:'
READ_KIND = 'qbo_month_read'
PROTOCOL = 'finance-quickbooks-month/v1'
SETUP = '/setup/rules/finance'
# Each rule's own section of Setup › Finance rules (apps/finance/books_rules.py), so the hub links straight to it.
WHERE = {'ledger': SETUP + '#ledger-sources', 'maps': SETUP + '#management-accounts', 'income': SETUP + '#income-schedules'}
HELD = 'finance.month_books_held'
INPUT_KEY = 'quickbooks-month-read'
FEED = 'quickbooks-trial-balance'
MAJOR = 'major_currency'
LEDGER_RULES = 'F01.verification_rules'
INCOME_RULES = 'F12.detail_rules'
MAPS = 'D06.account_bu_maps'
CONVENTION = 'D06.unit_sign_currency_period'
MAP_RULES = (MAPS,)
KEY = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.:-]{0,99}$')
# Whose postings the ledger checks cover (F01 `incumbent_user_references`). Only Finance posts in PSL's QuickBooks (design engineer,
# 18 Dec 2026), so Setup stores this one fixed reference, meaning every posting in the connected company, instead of a QuickBooks user.
# The ledger validator is unchanged: the reading names it as its `incumbent_user_reference` and it is in the rules' list.
ALL_POSTINGS = 'quickbooks-company-all'
ALL_POSTINGS_WORDS = 'All postings in PSL’s QuickBooks'
MAX_ROWS = 100
# 31 days (design engineer): the oldest a stored read may be while work is in progress, whatever the ledger rules allow.
LONGEST_AGE = 2678400


class Held(Exception):
    """A record Chidi cannot make yet: the plain things to set or confirm, each (title, text), and where in Setup they are set."""

    def __init__(self, *items, where=None):
        super().__init__('; '.join(text for _, text in items))
        self.items = list(items)
        self.where = where


def month_label(period):
    from .report_calculations import period_start
    return period_start(period).strftime('%B %Y')


# --- the stored read ----------------------------------------------------------------------------------------------------------------------

def _fresh(read, tag):
    """A complete read serves until the age the ledger rules allow, never past 31 days; a read of part of a month only on its day."""
    if not read or not report_ledger.usable(read, tag):
        return False
    if month_finished.covers(read):  # an approved month stays finished: its figures do not go stale
        return True
    if not read.payload.get('complete') and not report_ledger.current_today(read, tag):
        return False
    rules = _rule(read.case, LEDGER_RULES)
    age = (timezone.now() - read.created_at).total_seconds()
    return 0 <= age <= (min(rules[0]['max_age_seconds'], LONGEST_AGE) if rules else LONGEST_AGE)


def current(actor, case, period):
    """(connection settings, the usable stored company read) for the month, or None. Only a Finance Lead at the organisation home reads it."""
    found = report_ledger.inspect_current(actor, case, period, 'accounts')
    if not found:
        return None
    cfg, tag, read = found
    if not _fresh(read, tag) or read.payload.get('lane') != 'company':
        return None
    return cfg, read


def newest_to_check(actor, case, period):
    """(connection settings, the newest complete stored read) to check an approved month again from, or None when there is none. A read
    past the age the ledger rules allow, or made before the books were connected again, is named and a new one asked for."""
    found = report_ledger.inspect_current(actor, case, period, 'accounts')
    if not found:
        return None
    cfg, tag, _ = found
    read = (ReportLedgerReading.objects.filter(case=case, period=period, lane='company', payload__complete=True,
                                               grant__in=report_ledger.company_grants(case, cfg) | {tag})
            .exclude(payload__has_key='error').order_by('-pk').first())
    if not read:
        return None
    if not _fresh(read, tag):
        day = timezone.localtime(read.created_at)
        raise ValidationError(f'The books were last read on {day.day} {day:%b %Y}. Read them again to check the new figures.')
    return cfg, read


def origin(read):
    return f'{ORIGIN}{read.pk}:{read.created_at.isoformat()}'


def made_by_chidi(evidence):
    return evidence.source.startswith(ORIGIN)


def checked_at(evidence):
    """When the read behind one of Chidi's records was checked, from the record's own origin."""
    try:
        return datetime.fromisoformat(evidence.source[len(ORIGIN):].split(':', 1)[1])
    except (IndexError, ValueError):
        return evidence.created_at


def label(evidence):
    return 'Read from QuickBooks by Chidi, ' + timezone.localtime(checked_at(evidence)).strftime('%d %b %H:%M').lstrip('0')


def _made(case, kind, read):
    return Evidence.objects.filter(case=case, kind=kind, source=origin(read)).order_by('-pk').first()


def account_key(account):
    """The account as the import and the account maps name it: its QuickBooks number when that number is unique, else its QuickBooks id."""
    number = account.get('number') or ''
    return number if account.get('unique') and KEY.fullmatch(number) else f'qbo-{account["id"]}'


def reading_body(cfg, read):
    data = read.payload
    sales = data.get('sales')
    return {
        'protocol': PROTOCOL, 'provider': 'quickbooks', 'realm': cfg['realm'], 'reading_id': read.pk, 'checked_at': read.created_at.isoformat(),
        'period': read.period, 'start': data['start'], 'through': data['through'], 'complete': bool(data['complete']),
        'accounts': [{'id': a['id'], 'key': account_key(a), 'number': a['number'], 'name': a['name'], 'type': a['type'],
                      'opening': a['opening'], 'closing': a['closing'], 'journal': a.get('journal')} for a in data['accounts']],
        'counts': data['counts'], 'issues': data['issues'],
        # None: the sales lines were not read (unknown); []: QuickBooks has no posted sales lines in the month.
        'sales': None if sales is None else [s for s in sales if s['date'][:7] == read.period],
    }


def reading(actor, case, cfg, read):
    """Chidi's private copy of the read (one per read)."""
    made = _made(case, READ_KIND, read)
    if made:
        return made
    body = json.dumps(reading_body(cfg, read), sort_keys=True)
    if len(body) > 100000:
        raise Held(('The read of the books', 'The month’s books are too large for Chidi to keep as one record. Add the records by hand.'))
    return add_evidence(actor, case.pk, READ_KIND, body, origin(read))


# --- PSL's own rules the records need -----------------------------------------------------------------------------------------------------

def _rule(case, component):
    resolved = resolve(component, case)
    return reference_values(resolved.configuration) if resolved.status == 'ACTIVE' else None


def posted_by(rules):
    """The reference the ledger reading names as whose postings it covers: the fixed all-postings one when the rules list it, else the
    rules' only reference, else None (several references and none of them the fixed one: PSL has to say which)."""
    refs = rules['incumbent_user_references']
    return ALL_POSTINGS if ALL_POSTINGS in refs else refs[0] if len(refs) == 1 else None


def posted_by_words(reference):
    """What the pages say for it: never the raw reference."""
    return ALL_POSTINGS_WORDS if reference == ALL_POSTINGS else 'One QuickBooks user named in the ledger check rules' if reference else None


def ledger_settings(case, cfg):
    """The ledger check rules for the connected company, whose postings they cover and the Finance treatment, or Held naming what to set."""
    values = _rule(case, LEDGER_RULES)
    where = 'Set them in Setup › Finance rules › Ledger sources.'
    if not values:
        raise Held(('The ledger check rules', 'The Finance treatment the ledger checks use and how long a confirmed check stays current. ' + where),
                   where=WHERE['ledger'])
    rules = values[0]
    items = []
    if rules['provider'] != 'quickbooks' or rules['realm'] != cfg['realm']:
        items.append(('The ledger check rules', 'The ledger check rules were set for an earlier QuickBooks connection. Save them again. ' + where))
    if posted_by(rules) is None:
        items.append(('Whose postings are checked', 'The ledger check rules name several QuickBooks users. Save them again to check all postings. '
                      + where))
    if len(rules['treatment_evidence_ids']) != 1:
        items.append(('The Finance treatment', 'The ledger check rules must name the one Finance treatment the checks use. ' + where))
    if items:
        raise Held(*items, where=WHERE['ledger'])
    return rules


def mapping_settings(case, period):
    """(the company the account maps name for the month, those maps), or Held naming what to set."""
    where = 'Set them in Setup › Finance rules › Management accounts.'
    convention, maps = _rule(case, CONVENTION), _rule(case, MAPS)
    if not convention or not maps or not _rule(case, 'D06.source_schema_ref'):
        raise Held(('The account maps', 'Which report line and business unit each account belongs to, and the month and units they apply to. ' + where),
                   where=WHERE['maps'])
    convention = convention[0]
    if convention['currency'] != 'NGN' or convention['unit'] != MAJOR:
        raise Held(('The account map units', f'The account mapping rules are set in {convention["currency"]}, not naira as QuickBooks gives '
                    'the books. ' + where), where=WHERE['maps'])
    if convention['period'] != period:
        # One convention names one month (D06.unit_sign_currency_period): Setup carries the confirmed maps to the next month.
        raise Held(('The account map month', f'The account maps are set for {month_label(convention["period"])}, not {month_label(period)}. '
                    f'Use them for {month_label(period)} in Setup › Finance rules › Management accounts.'), where=WHERE['maps'])
    effective = [m for m in maps if m['from_period'] <= period <= m['to_period']]
    entities = {m['entity'] for m in effective}
    if len(entities) != 1:
        raise Held(('The account maps', f'The account maps for {month_label(period)} were set for more than one QuickBooks connection. '
                    'Save them again. ' + where),
                   where=WHERE['maps'])
    return entities.pop(), effective


def income_settings(case, period, entity):
    where = 'Set them in Setup › Finance rules › Income schedules.'
    values = _rule(case, INCOME_RULES)
    if not values:
        raise Held(('The income detail rules', 'Which report line the income detail explains, for which month and in which units. ' + where),
                   where=WHERE['income'])
    rule = values[0]
    if rule['period'] != period or rule['entity'] != entity or rule['currency'] != 'NGN':
        raise Held(('The income detail month', f'The income detail rules are not set for {month_label(period)} in naira for these account maps. ' + where),
                   where=WHERE['income'])
    if rule['source_unit'] != MAJOR or rule['target_unit'] != MAJOR:
        raise Held(('The income detail units', 'The income detail rules use another unit. Chidi does not convert the amounts QuickBooks gives. ' + where),
                   where=WHERE['income'])
    return rule


# --- the records --------------------------------------------------------------------------------------------------------------------------

def ledger_body(case, cfg, read, copy):
    from . import ledger
    rules = ledger_settings(case, cfg)
    data = read.payload
    body = {'provider': 'quickbooks', 'realm': cfg['realm'], 'entity': rules['entity'], 'source_reference': f'quickbooks-month-{read.period}',
            'transaction_date': data['through'], 'accounting_period': read.period, 'treatment_evidence_id': rules['treatment_evidence_ids'][0],
            'incumbent_user_reference': posted_by(rules), 'posting_evidence_id': copy.pk,
            # QuickBooks gives no single posting for a month, so there is no target to name; the person checking names it.
            'target_reference': None, 'outcome': 'reported_posted' if data['complete'] else 'uncertain', 'provenance': []}
    validate(ledger.SOURCE, body)
    if not Evidence.objects.filter(case=case, pk=body['treatment_evidence_id']).exists():
        raise Held(('The Finance treatment', 'The Finance treatment the ledger check rules name is not in this workspace. '
                    'Set it in Setup › Finance rules › Ledger sources.'), where=WHERE['ledger'])
    return body


def month_reading(lineage):
    """What Chidi read, for a ledger source Chidi made from the month's QuickBooks read; None for any other source (one a person supplied).

    The source must be Chidi's own record, name the month and no single posting, and point at Chidi's stored copy of that read."""
    found = observed_value(('month-books.reading', lineage.case_id, lineage.pk), lambda: _month_reading(lineage))
    return dict(found) if found else None


def awaited_reading(case, evidence, source, predecessor_id=None):
    """Chidi's month source before the line has recorded it: what `month_reading` will say, and the capture it replaces."""
    from .models import LedgerLineage
    before = LedgerLineage.objects.filter(case=case, pk=predecessor_id).first() if predecessor_id else None
    pending = SimpleNamespace(pk=None, case=case, case_id=case.pk, payload=source, evidence=evidence,
                              predecessor=before, predecessor_id=before and before.pk)
    return (_month_reading(pending), pending)


def _month_reading(lineage):
    p = lineage.payload
    if not made_by_chidi(lineage.evidence) or p['target_reference'] is not None or p['source_reference'] != f'quickbooks-month-{p["accounting_period"]}':
        return None
    copy = Evidence.objects.filter(case_id=lineage.case_id, pk=p['posting_evidence_id'], kind=READ_KIND).first()
    try:
        data = json.loads(copy.body) if copy else None
        return None if not data else {
            'evidence': copy, 'company': lineage.case.title, 'period': data['period'], 'month': month_label(data['period']),
            'checked_at': data['checked_at'], 'accounts': data['counts'].get('trial'), 'entries': data['counts'].get('JournalEntry'),
            'through': data['through'], 'complete': bool(data['complete'])}
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def ledger_source(actor, case, cfg, read):
    made = _made(case, 'ledger_source', read)
    if made:
        return made
    copy = reading(actor, case, cfg, read)
    body = ledger_body(case, cfg, read, copy)
    return add_evidence(actor, case.pk, 'ledger_source', json.dumps(body, sort_keys=True), origin(read))


NO_POSTINGS = 'no_postings'
NO_POSTINGS_WORDS = 'No postings in QuickBooks this month'
PROFIT_TYPES = {'Income', 'Other Income', 'Cost of Goods Sold', 'Expense', 'Other Expense'}


def no_postings(data, index=None):
    """The ids of the income and cost accounts with no posting in the read's month: their month is ₦0 activity, not unknown (design
    engineer, 22 Dec 2026). Only a complete company read whose trial balance and month-by-month profit and loss came back, and reach the
    month, says so; then an account the profit and loss leaves out or leaves blank had nothing posted (the read reconciles that to the
    ledger). Balance-sheet accounts and every other read stay unknown."""
    if (data.get('lane') != 'company' or not data.get('complete') or {'chart', 'closing', 'income'} & set(data.get('issues') or ())
            or not (data.get('counts') or {}).get('profit')):
        return set()
    index = int(data['period'][5:7]) - 1 if index is None else index   # an earlier month of the same read, by index
    # The adapter uses [] for an account absent from the report. A non-empty
    # series that ends early is incomplete, even when another account reaches this month.
    if not any(a['type'] in PROFIT_TYPES and len(a.get('monthly') or []) > index for a in data['accounts']):
        return set()
    return {a['id'] for a in data['accounts'] if a['type'] in PROFIT_TYPES
            and (a.get('monthly') == [] or (len(a.get('monthly') or []) > index and a['monthly'][index] is None))}


def counted_as_nothing(data):
    """The accounts among them with no balance in the trial balance and no figure in any month: the mapping counts these as 0."""
    empty = no_postings(data)
    return {a['id'] for a in data['accounts'] if a['id'] in empty and a['closing'] is None
            and all(v is None for v in a.get('monthly') or [])}


def read_period(case_id, source_origin):
    """The month of the stored read that a source names as its origin, or None for a source that did not come from the books."""
    if not source_origin.startswith(ORIGIN):
        return None
    key = source_origin[len(ORIGIN):].split(':', 1)[0]
    return observed_value(('month-books.read-period', case_id, key), lambda: ReportLedgerReading.objects.filter(
        case_id=case_id, pk=key).values_list('period', flat=True).first())


def wrong_month(source, period):
    """Why books read for one month may not be mapped as `period`, in words, or None."""
    month = read_period(source.case_id, source.evidence.source)
    if month in (None, period):
        return None
    return (f'These books were read for {month_label(month)}, so they cannot be used for {month_label(period)}. '
            'Check which month the account maps are set for in Setup › Finance rules › Management accounts.')


def read_of(run):
    """The stored read a mapping was drawn from (named by its own source context), or None for one that did not come from the books."""
    source = run.source.evidence.source
    if not source.startswith(ORIGIN):
        return None
    return ReportLedgerReading.objects.filter(case=run.case, pk=source[len(ORIGIN):].split(':', 1)[0]).first()


def _counted_keys(read):
    # Labels what a stored mapping was drawn from, so no age: the mapping keeps counting these as 0 however old its read gets.
    if not report_ledger.usable(read, read.grant):
        return set()
    empty = counted_as_nothing(read.payload)
    return {account_key(a) for a in read.payload['accounts'] if a['id'] in empty}


def mapped_without_postings(run):
    """The account keys this mapping counts as ₦0 because QuickBooks has no postings for them, so a page can say so beside the figure (a
    zero QuickBooks or a person gave carries no such label, and a mapping drafted before the rule still has no figure, so none)."""
    read = read_of(run)
    if read is None:
        return set()
    keys = _counted_keys(read)
    return {r['account'] for r in run.result['rows']
            if r['origin'] == 'import' and r['account'] in keys and r['amount'] is not None and Decimal(r['amount']) == 0}


MONTH_ACTIVITY = 'month_activity'


def month_activity(run, line):
    """What the month itself added on one report line of a mapping drafted from the books, from the same read's month-by-month profit and
    loss (debit positive, as the mapping is). The mapping's own amounts are the trial balance's, which for income is the year so far.
    None: the mapping is not from the books. amount None: a month's figure is not known (never zero, except the no-postings rule)."""
    read = read_of(run)
    if read is None:
        return None
    label = f'Income in {month_label(read.period)}, from QuickBooks'
    if not _fresh(read, read.grant):
        return {'amount': None, 'label': label}
    index = int(read.period[5:7]) - 1
    accounts = {account_key(a): a for a in read.payload['accounts']}
    nothing = no_postings(read.payload)

    def of(row):
        if row['origin'] != 'import':  # a reporting adjustment is already the month's own
            return row['amount']
        account = accounts.get(row['account'])
        monthly = (account or {}).get('monthly') or []
        value = monthly[index] if len(monthly) > index else None
        return '0' if value is None and account and account['id'] in nothing else value
    amounts = [of(r) for r in run.result['rows'] if r['report_line'] == line]
    return {'amount': number(total(amounts)) if amounts else None,
            'label': label}


def countable(run, read):
    """The account keys a mapping drawn from the books still has no figure for although `read` shows no postings for them."""
    if run.kind != 'mapping' or read_of(run) is None or read is None or read.period != run.result['period']:
        return []
    counted = _counted_keys(read)
    return sorted({r['account'] for r in run.result['rows']
                   if r['origin'] == 'import' and r['amount'] is None and r['account'] in counted})


def current_read(actor, case, run):
    """The month's current read for this person, or None: QuickBooks is not connected, the month is not read since it was connected, or
    they may not read it."""
    try:
        found = current(actor, case, run.result['period'])
    except (PermissionDenied, ValidationError):
        return None
    return found[1] if found else None


def only_counted(old, new, keys):
    """Whether the new draft differs from the old one only in the accounts `keys` going from no figure to 0."""
    unknown = 'Unknown or invalid exact source amount; not zero'
    # Line numbers and evidence ids are the new input version's own.
    if any(old.result[k] != new.result[k] for k in ('entity', 'period', 'currency', 'sign_convention', 'reporting_adjustment_ids')):
        return False
    def signatures(run, before):
        for item in run.result['rows']:
            fields = {k: v for k, v in item.items() if k not in ('source_line', 'source_evidence')}
            if item['origin'] == 'import' and item['account'] in keys:
                if before and item['amount'] is None:
                    fields['findings'] = [f for f in item['findings'] if f != unknown]
                    fields.update(amount='0', raw_amount='0')
                elif not before and item['amount'] is not None and Decimal(item['amount']) == 0:
                    fields.update(amount='0', raw_amount='0')
            yield (item['source_line'] is None, json.dumps(fields, sort_keys=True))
    return sorted(signatures(old, True)) == sorted(signatures(new, False))


def same_figures(old, new):
    """Whether `new` holds `old`'s figures, so that only where an account sits (line, business unit) may differ: the same draft read again,
    or the same imported file with the same reporting adjustments and every account's amount unchanged."""
    if only_counted(old, new, set()):
        return True

    def figures(run):  # a mapped account the file does not have carries no figure
        return sorted(json.dumps([r['account'], r['origin'], r['raw_amount'], r['amount']])
                      for r in run.result['rows'] if r['origin'] != 'missing_source')
    return (old.source.batch_id == new.source.batch_id
            and all(old.result[k] == new.result[k] for k in ('entity', 'period', 'currency', 'sign_convention', 'reporting_adjustment_ids'))
            and figures(old) == figures(new))


def can_count(actor, case, run):
    """Whether this person may draw the mapping again and confirm it: the drawing is their own, so the source review's own authority
    check is asked with them as the preparer."""
    from . import analysis
    from apps.identity.services import can
    if not can_confirm(actor, case) or not all(can(actor, case, a) for a in ('finance.import', 'finance.source', 'finance.calculate')):
        return False
    try:
        with _scope(actor, case, run):
            analysis.review_authority(actor, case, 'source', 'Finance', 'approve', actor.pk, source=run.source)
    except PermissionDenied:
        return False
    return True


def counted_fingerprint(run, read, keys):
    """Binds a press to what the page listed."""
    return digest({'mapping': run.pk, 'read': read.pk, 'accounts': keys})


def trial_balance_csv(read):
    out = io.StringIO()
    writer = csv.writer(out, lineterminator='\n')
    writer.writerow(['account', 'amount', 'currency', 'period'])
    nothing = counted_as_nothing(read.payload) if _fresh(read, read.grant) else set()
    for account in read.payload['accounts']:
        # An account QuickBooks gives no closing balance for is left empty (the import records it as an unknown amount, not zero), except
        # an income or cost account with no postings at all, which is 0.
        writer.writerow([account_key(account), account['closing'] or ('0' if account['id'] in nothing else ''), 'NGN', read.period])
    return out.getvalue()


def _source_units(actor, case, batch):
    from .source_units import evidence_identity
    body = {'schema': 'finance-source-unit-assertion/v1', 'batch_id': batch.pk, 'source_sha256': batch.source_sha256,
            'input_key': INPUT_KEY, 'feed': FEED, 'unit': MAJOR}
    identity = evidence_identity(batch.pk, INPUT_KEY, FEED)
    assertion = json.dumps(body, sort_keys=True)
    # Reuse the current, identical unit assertion for shared bytes. Reissuing it
    # would invalidate the unit evidence pinned to earlier source contexts.
    proof = case.evidence.filter(kind='finance_source_unit', source=identity).order_by('-version').first()
    if proof is None or proof.body != assertion:
        proof = add_evidence(actor, case.pk, 'finance_source_unit', assertion, identity)
    return {'schema': 'finance-source-units/v1', 'batch': {'id': batch.pk, 'sha256': batch.source_sha256}, 'input_key': INPUT_KEY,
            'declarations': [{'feed': FEED, 'unit': MAJOR, 'evidence': {'id': proof.pk, 'version': proof.version, 'sha256': proof.sha256}}]}


def mapping(actor, case, read):
    """The month's account mapping drafted from the trial balance through the mapping service; unmapped accounts stay unmapped."""
    from . import analysis
    from .services import capture_import
    period = read.period
    entity, _ = mapping_settings(case, period)
    text = trial_balance_csv(read)
    completeness = 'complete' if read.payload['complete'] else 'partial'
    context_body = json.dumps({
        'protocol': PROTOCOL, 'reading_id': read.pk, 'checked_at': read.created_at.isoformat(), 'through': read.payload['through'],
        'basis': 'accrual', 'statement': 'QuickBooks trial balance, accrual basis, in naira'}, sort_keys=True)
    # The import is content-addressed. Its source context and review belong to a particular reading.
    batch = FinancialImport.objects.filter(case=case, evidence__kind='financial_input', evidence__source__startswith=ORIGIN,
                                           source_sha256=hashlib.sha256(text.encode()).hexdigest()).first()
    if batch is not None:
        run = FinanceRun.objects.filter(
            case=case, kind='mapping', source__batch=batch, source__entity=entity, source__accounting_basis='accrual',
            source__extracted_at=read.created_at, source__completeness=completeness,
            source__evidence__source=origin(read), source__evidence__body=context_body,
        ).order_by('-pk').first()
        if run is not None:
            if is_current(run):
                return run
            # A rule changed since the draft on hand: the same source, drawn again.
            case.refresh_from_db(fields=['revision'])
            return analysis.map_source(actor, case.pk, run.source_id, run.request['adjustment_ids'], case.revision)
    else:
        raw = add_evidence(actor, case.pk, 'financial_input', text, origin(read))
        case.refresh_from_db(fields=['revision'])
        batch = capture_import(actor, case.pk, raw.pk, case.revision)
    units = _source_units(actor, case, batch)
    context = add_evidence(actor, case.pk, 'finance_source', context_body, origin(read))
    case.refresh_from_db(fields=['revision'])
    # The adapter accepts a trial balance only when its debit and credit totals agree, so the signed closing amounts add up to exactly 0.
    source = analysis.capture_source(actor, case.pk, batch.pk, entity, 'accrual', read.created_at,
                                     completeness, '0', context.pk, case.revision, unit_declaration=units)
    case.refresh_from_db(fields=['revision'])
    return analysis.map_source(actor, case.pk, source.pk, [], case.revision)


def income_body(case, read, copy, entity):
    _, maps = mapping_settings(case, read.period)
    rule = income_settings(case, read.period, entity)
    sales = json.loads(copy.body)['sales']
    label = month_label(read.period)
    if sales is None:
        raise Held(('The sales lines', f'Chidi could not read the sales lines from QuickBooks for {label}. Read the books again or add the income detail.'))
    keys = {a['id']: account_key(a) for a in read.payload['accounts']}
    mapped = {m['account'] for m in maps if m['report_line'] == rule['report_line']}
    lines = [s for s in sales if keys.get(s['account'], f'qbo-{s["account"]}') in mapped]
    if not lines:
        raise Held(('The sales accounts', f'No account with posted sales in {label} is mapped to {rule["report_line"]}. Finance to confirm the account maps.'))

    def row(key, accounts, amount):
        # Sales lines are credit-positive; the mapping keeps the books' debit-positive signs, so a sale is negative here as it is there.
        return {'key': key, 'relationship': 'disaggregation', 'amount': format(-amount, '.2f'), 'unit': rule['target_unit'],
                'source_accounts': accounts, 'evidence_id': copy.pk, 'duplicate_state': 'already_represented',
                'duplicate_resolution_evidence_id': None, 'adjustment_lines': []}

    if len(lines) <= MAX_ROWS:
        rows = [row(s['ref'], [keys.get(s['account'], f'qbo-{s["account"]}')], Decimal(s['amount'])) for s in lines]
    else:
        totals = defaultdict(Decimal)
        for s in lines:
            totals[keys.get(s['account'], f'qbo-{s["account"]}')] += Decimal(s['amount'])
        if len(totals) > MAX_ROWS:
            raise Held(('The income detail', f'{label} has more sales accounts than one income detail holds. Add the income detail by hand.'))
        rows = [row(f'{account}-{read.period}', [account], amount) for account, amount in sorted(totals.items())]
    body = {'entity': entity, 'period': read.period, 'currency': 'NGN', 'report_line': rule['report_line'], 'source_unit': MAJOR,
            'target_unit': rule['target_unit'], 'rows': rows}
    from .schedules import DETAIL
    validate(DETAIL, body)
    return body


def income_detail(actor, case, cfg, read):
    made = _made(case, 'income_detail', read)
    if made:
        return made
    entity, _ = mapping_settings(case, read.period)
    copy = reading(actor, case, cfg, read)
    body = income_body(case, read, copy, entity)
    return add_evidence(actor, case.pk, 'income_detail', json.dumps(body, sort_keys=True), origin(read))


# --- what the hub offers and does ---------------------------------------------------------------------------------------------------------

KEYS = ('ledger', 'schedules')


def offer(actor, case, period, key):
    """Read only: None when there is no usable read of the month's books; else {'ready': True} or {'ready': False, 'items': [...]}."""
    if key not in KEYS:
        return None
    found = current(actor, case, period)
    if not found:
        return None
    cfg, read = found
    try:
        if key == 'ledger':
            ledger_settings(case, cfg)
        else:
            entity, maps = mapping_settings(case, period)
            if read.payload.get('sales') is None:
                raise Held(('The sales lines', f'Chidi could not read the sales lines from QuickBooks for {month_label(period)}. '
                            'Read the books again or add the income detail.'))
            income_settings(case, period, entity)
    except Held as held:
        return {'ready': False, 'items': held.items, 'where': held.where, 'read': read}
    return {'ready': True, 'items': [], 'read': read}


def prepare(actor, case, period, key, found=None):
    """Make the records the line starts from for the month's stored read. Idempotent; Held says what is missing."""
    if key not in KEYS:
        raise ValidationError('Chidi does not prepare this from the books.')
    found = found or current(actor, case, period)
    if not found:
        raise ValidationError(f'Chidi has not read the books for {month_label(period)} yet. Prepare a report to read them.')
    cfg, read = found
    with transaction.atomic():
        if key == 'ledger':
            return {'ledger_source': ledger_source(actor, case, cfg, read)}
        run = mapping(actor, case, read)
        return {'mapping': run, 'income_detail': income_detail(actor, case, cfg, read)}


def after_read(actor, case, period):
    """When a month's read completes: make every record the read can give now, and note (never raise) the ones that wait for a rule."""
    for key in KEYS:
        try:
            prepare(actor, case, period, key)
        except Held as held:
            event(actor, case, HELD, period=period, input=key, items=[title for title, _ in held.items])
        except (ValidationError, PermissionDenied) as exc:
            event(actor, case, HELD, period=period, input=key, items=[], error=type(exc).__name__)


def from_books(source):
    """Whether this FinanceSource came from Chidi's stored QuickBooks month read."""
    return source.batch.evidence.source.startswith(ORIGIN)


def can_confirm(actor, case):
    """Whether this actor may confirm the month's drafted account mapping (Finance Lead directly, or an authorised Finance reviewer)."""
    from apps.identity.factory_access import finance_lead_membership
    from apps.identity.services import can
    return can(actor, case, 'finance.review') or bool(finance_lead_membership(actor, case))


def unconfirmed(case, run):
    """The month's mapping still needs Finance to confirm its source (the mapping service's own source review)."""
    from . import analysis
    return not analysis.current_review(case, 'source', source=run.source)['valid']


def _scope(actor, case, run):
    """The Finance Lead of a QuickBooks-drafted mapping reviews it with the review action for the moment (the same grant the source review uses)."""
    from contextlib import nullcontext
    from apps.identity.factory_access import finance_lead_membership
    from apps.identity.services import can, subject_actions
    return (subject_actions(actor, case, ['finance.review'])
            if not can(actor, case, 'finance.review') and finance_lead_membership(actor, case) and from_books(run.source)
            else nullcontext())


def rules_pending(actor, case, run):
    """The account map versions in force whose review is not recorded and that this person may review (never one they may not: a rule review
    that is refused to them is not asked for again here)."""
    from . import analysis
    pending = []
    for component in MAP_RULES:
        resolved = resolve(component, case)
        config = resolved.configuration
        if resolved.status != 'ACTIVE' or analysis.current_review(case, analysis.PURPOSE[component], configuration=config)['valid']:
            continue
        try:
            with _scope(actor, case, run):
                analysis.review_authority(actor, case, analysis.PURPOSE[component], 'Finance', 'approve', config.created_by_id)
        except PermissionDenied:
            continue
        pending.append(config)
    return pending


def maps_unreviewed(case):
    """Whether an account map version in force has no recorded review (the hold "The review of the account maps isn't recorded")."""
    from . import analysis
    for component in MAP_RULES:
        resolved = resolve(component, case)
        if resolved.status == 'ACTIVE' and not analysis.current_review(case, analysis.PURPOSE[component], configuration=resolved.configuration)['valid']:
            return True
    return False


HIDDEN_ACCOUNT = 'Account name is for Finance'


def opened_read(actor, case, origin_source):
    """The stored read named by a record's source, whatever its age, for a person who may open the books today (the same people as
    before); None for anyone else, or for a record that did not come from the books."""
    if not origin_source.startswith(ORIGIN):
        return None
    try:
        cfg, _, tag = report_ledger.grant(actor, case)
    except (PermissionDenied, ValidationError):
        return None
    read = ReportLedgerReading.objects.filter(case=case, pk=origin_source[len(ORIGIN):].split(':', 1)[0]).first()
    if not read or read.grant not in report_ledger.company_grants(case, cfg) | {tag} or not report_ledger.usable(read, read.grant):
        return None
    return read


def account_words(actor, run):
    """A function from an account key of this mapping to the words this person may see: never the key itself for a mapping drawn from
    QuickBooks. A mapping from a supplied file shows the account as the file wrote it."""
    source = run.source.evidence.source
    if not source.startswith(ORIGIN):
        return lambda key: key
    read = opened_read(actor, run.case, source)
    if read is None:
        return lambda key: HIDDEN_ACCOUNT
    accounts = read.payload['accounts']
    repeated = Counter(a.get('name') for a in accounts)
    said = {}
    for position, a in enumerate(accounts, 1):   # the order of the trial balance (trial_balance_csv)
        name, number = a.get('name'), a.get('number')
        if name:
            said[account_key(a)] = name if repeated[name] == 1 else f'{name} ({number or f"line {position} of the trial balance"})'
        else:
            said[account_key(a)] = f'Account {number}' if number else f'Line {position} of the trial balance, no name given'
    # A key the read does not have: an account a rule names but these books do not.
    return lambda key: said.get(key) or ('An account not in this month’s books' if key.startswith('qbo-') else f'Account {key}')


def mapping_words(case):
    """A function from a mapping row to (report line or None, business unit) in words, by the same rules as Setup's mapped accounts."""
    from . import business_units
    from .books_rules import LINE_NAMES, POOLS, needs_unit, unit_key
    units = {unit_key(u): u for u in business_units.names(case)}
    pools = dict(POOLS)

    def words(row):
        if not row.get('report_line'):
            return None, 'Not set'
        line = LINE_NAMES.get(row['report_line'], row['report_line'])
        if row.get('treatment') == 'company':
            return line, 'Company level' if needs_unit(row.get('metric')) else 'Company-wide'
        if row.get('treatment') == 'pool' and row.get('pool'):
            return line, pools.get(row['pool'], f'Shared: {row["pool"]}')
        return line, units.get(row.get('bu'), row.get('bu')) or 'Not set'
    return words


def needs_confirming(actor, case, run):
    """Whether the mapping still waits for Finance: its source is not confirmed, or the account maps it was drawn with were never reviewed."""
    return unconfirmed(case, run) or bool(rules_pending(actor, case, run))


def is_current(run):
    from . import analysis
    try:
        analysis.ensure_current(run)
    except (ValidationError, PermissionDenied):
        return False
    return True


def latest_mapping(case, period):
    """The month's newest mapping. One labelled with this month although its books were read for another is passed over."""
    runs = FinanceRun.objects.filter(case=case, kind='mapping', result__period=period).select_related(
        'source__batch__evidence', 'source__evidence', 'actor').order_by('-pk')
    newest = runs.first()
    if newest is None or _read_month(newest) == period:
        return newest
    return next((run for run in runs.exclude(pk=newest.pk) if _read_month(run) == period), None)


def _read_month(run):
    """The month the books behind a mapping were read for (a source a person supplied has only the mapping's own month)."""
    return read_period(run.case_id, run.source.evidence.source) or run.result['period']


def _rows_now(actor, run):
    """The rows the rules now in force give from the run's own source, or None when nothing may be drawn: a rule is missing, the source was
    replaced, this person may not calculate, or the mapping would be labelled with another month than the books were read for."""
    from adapters.finance_analysis import LocalFinanceSourceAdapter

    from . import analysis
    from .mapping import map_rows
    try:
        _, configs = analysis.stage_snapshot(actor, run.source, 'mapping', None, run.request)
        if any(component not in configs for component in analysis.MAP_COMPONENTS):
            return None   # a rule was withdrawn or ended: nothing can be drawn on the rules in force
        result = map_rows(run.source, LocalFinanceSourceAdapter().read(run.source), configs, run.request['adjustment_ids'])
    except (ValidationError, PermissionDenied):
        return None
    month = _read_month(run)
    if result['period'] != month or run.result['period'] != month:
        return None
    return json.loads(json.dumps(result['rows']))


def _same_rows(actor, run):
    """Whether drawing the run again from its source on the rules now in force would give every account the same line, unit and amount."""
    return _rows_now(actor, run) == run.result['rows']


def standing(actor, run):
    """Where a drafted mapping stands on the rules now in force, for someone who may draw it: 'open' (it can be read and confirmed),
    'redraw' (the rules now give other rows) or 'blocked' (nothing can be drawn; `not_drawn` says why). Reads only."""
    if _read_month(run) != run.result['period']:
        return 'blocked'
    if is_current(run):
        return 'open'
    rows = _rows_now(actor, run)
    return 'blocked' if rows is None else 'open' if rows == run.result['rows'] else 'redraw'


def not_drawn(case, run):
    """Why a mapping cannot be drawn again, in words a person can act on, and the page where they put it right."""
    month = _read_month(run)
    monthly = {'label': 'Open the monthly reports page', 'url': f"/finance/reports?case={case.pk}&period={run.result['period']}"}
    if month != run.result['period']:
        label = month_label(run.result['period'])
        return (f'This mapping was drawn from the books for {month_label(month)}, not {label}, so it cannot be used. '
                f'Read the books for {label} and draft the mapping again.'), monthly
    try:
        mapping_settings(case, month)
    except Held as held:
        return ' '.join(text for _, text in held.items), {'label': 'Open Setup › Finance rules', 'url': held.where or WHERE['maps']}
    return 'This mapping cannot be drawn again. Read the books again on the monthly reports page, then check the new mapping.', monthly


def ensure_shown(actor, run, confirming=None):
    """A mapping is read while it is current. The one exception is the mapping a person is about to confirm: a rule may have changed, or the
    person who drew it may have left, since it was drawn. `confirm` still accepts it while the rules in force give exactly these rows, and
    they have to see it first. So it is shown to someone who may confirm it and names it by its review fingerprint (`confirming`). Every
    other reader is refused, as before."""
    from . import analysis
    try:
        analysis.ensure_current(run)
    except (ValidationError, PermissionDenied):
        if (not confirming or confirming != mapping_review(run)['review_fingerprint'] or not can_confirm(actor, run.case)
                or not _same_rows(actor, run)):
            raise


@transaction.atomic
def redraw_if_changed(actor, case, period):
    """Draw the mapping again, in its own transaction, when the rules now give different lines or amounts: the new draft is kept beside the
    old one and returned (None when nothing was drawn). It confirms nothing. Also called before a confirmation, so the page then shows
    the new draft and the next press confirms what is on screen."""
    from apps.identity.services import require

    from . import analysis
    case = Case.objects.select_for_update().get(pk=case.pk)
    run = latest_mapping(case, period)
    if run is None or not can_confirm(actor, case) or is_current(run):
        return
    require(actor, case, 'finance.calculate')
    state = standing(actor, run)
    if state == 'open':
        return
    if state == 'blocked':
        raise ValidationError(not_drawn(case, run)[0])
    with _scope(actor, case, run):
        return analysis.map_source(actor, case.pk, run.source_id, run.request['adjustment_ids'], case.revision)


def why_again(case, run):
    """Why a confirmed mapping asks to be confirmed again, in words, or None when it never was confirmed or still is."""
    from apps.policy.models import Configuration

    from .models import FinanceReview
    review = FinanceReview.objects.filter(case=case, purpose='source', source=run.source, verdict='approve').order_by('-pk').first()
    now = resolve(CONVENTION, case).configuration
    if not review or not now or not unconfirmed(case, run):
        return None
    before = Configuration.objects.filter(case=case, pk=(review.authority or {}).get(CONVENTION)).first()
    if before is None or before.pk == now.pk:
        return None
    try:
        old, new = (dict(reference_values(c)[0]) for c in (before, now))
    except ValidationError:
        return None
    checks = old.pop('report_controls', None) != new.pop('report_controls', None)
    changed = 'The source-total check was' if checks and old == new else 'The finance rules for the month were'
    day = timezone.localtime(now.created_at)
    return f'{changed} changed on {day.day} {day:%B}. Confirm the maps again.'


class MappingChanged(Exception):
    """The reviewed mapping is no longer the one Finance can approve."""


def mapping_review(run):
    # Bind the full draft (including rows beyond the display limit) and its immutable inputs.
    return {
        'mapping_id': run.pk,
        'source_version': run.source.batch.evidence.version,
        'review_fingerprint': digest({
            'mapping': run.pk, 'source': run.source_id, 'snapshot': run.snapshot,
            'request': run.request, 'result': run.result,
        }),
    }


@transaction.atomic
def confirm(actor, case, period, reviewed):
    """Finance confirms the account mapping through the mapping service's source review (and reviews the account maps it was drawn with,
    which Setup saves without a review of that version), then the mapping is drawn again on them."""
    from . import analysis
    # map_source and review take this same lock. Select the head only after acquiring it.
    case = Case.objects.select_for_update().get(pk=case.pk)
    if not can_confirm(actor, case):
        raise PermissionDenied
    run = latest_mapping(case, period)
    if run is None or mapping_review(run) != reviewed:
        raise MappingChanged
    # A draft made before a rule change can still be what the rules give: confirming it then records exactly what was shown.
    stale = not is_current(run)
    if stale and not _same_rows(actor, run):
        raise MappingChanged
    from . import reviewers
    if needs_confirming(actor, case, run) and reviewers.missing(case, 'accounts'):
        raise ValidationError('No one is named to review the account mapping yet. ' + reviewers.ASK)
    if not needs_confirming(actor, case, run):
        if stale:
            return analysis.map_source(actor, case.pk, run.source_id, run.request['adjustment_ids'], case.revision)
        return run
    with transaction.atomic():
        who = actor.get_full_name() or actor.get_username()
        proof = add_evidence(actor, case.pk, 'finance_review', f'{who} confirmed the account mapping for {month_label(period)} on the monthly '
                             f'reports page, {timezone.localtime():%d %b %Y %H:%M}. Mapping {run.pk}, source version '
                             f'{reviewed["source_version"]}, fingerprint {reviewed["review_fingerprint"]}.', f'hub-confirm:{period}:{run.pk}')
        case.refresh_from_db(fields=['revision'])
        with _scope(actor, case, run):
            if unconfirmed(case, run):
                analysis.review(actor, case.pk, 'source', run.source_id, 'Finance', 'approve', proof.pk,
                                f'Account mapping for {month_label(period)} confirmed on the monthly reports page.', case.revision)
                case.refresh_from_db(fields=['revision'])
            for config in rules_pending(actor, case, run):
                analysis.review(actor, case.pk, analysis.PURPOSE[config.component], config.pk, 'Finance', 'approve', proof.pk,
                                f'The account maps for {month_label(period)} confirmed with the account mapping on the monthly reports page.', case.revision)
                case.refresh_from_db(fields=['revision'])
        return analysis.map_source(actor, case.pk, run.source_id, run.request['adjustment_ids'], case.revision)


def unmapped(run, limit=8):
    """Accounts the mapping could not place, for Finance to confirm (never a guessed line)."""
    rows = [r for r in run.result['rows'] if r['origin'] == 'import' and not r['mapping_key']]
    return rows[:limit], len(rows)


def mapping_view(actor, run, limit=60):
    """The drafted mapping to check before Finance confirms it, read only: each imported account with the line and business unit Chidi gave it
    (unmapped first, never a guessed line), then the accounts a rule names that this month's books do not have."""
    from . import finding_words
    say, words = account_words(actor, run), mapping_words(run.case)
    absent, absent_total = finding_words.accounts([r for r in run.result['rows'] if r['origin'] == 'missing_source'],
                                                  {r['account']: say(r['account']) for r in run.result['rows']})
    rows = [r for r in run.result['rows'] if r['origin'] == 'import']
    shown = sorted(rows, key=lambda r: bool(r['mapping_key']))[:limit]
    return {**mapping_review(run),
            'rows': [{'account': say(r['account']), **dict(zip(('line', 'unit'), words(r)))} for r in shown],
            'total': len(rows), 'unmapped': sum(not r['mapping_key'] for r in rows),
            'absent': [{'account': a['account'], 'why': a['why']} for a in absent], 'absent_total': absent_total}
