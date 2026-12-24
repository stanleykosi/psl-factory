"""Setup › Finance rules: the rules Chidi's records of the month's QuickBooks read need (design engineer, 18 Dec 2026).

apps/finance/month_books.py makes the ledger reading, the account mapping and the income detail only from PSL's own active rules. This
module sets those rules through the existing typed, versioned policy components and their validators (no other settings store):

- Ledger sources: F01.verification_rules. The provider and company come from the live QuickBooks connection and are never shown. Only
  Finance posts in PSL's QuickBooks (design engineer, 18 Dec 2026), so the checks cover all postings in the company: the rules store the
  fixed month_books.ALL_POSTINGS reference, not a QuickBooks user. The Finance treatment record (PSL's booking guide) is Finance's choice,
  never prefilled; once chosen, it is kept for every later month and save. How old a reading may be at the approval is prefilled with our
  suggestion of 31 days (one check covers a month; engineering suggestion, design engineer 18 Dec 2026) and saved only when Finance saves.
- Management accounts: D06.account_bu_maps (each account to a report line; an income-statement account to a business unit, a shared
  pool or the company level; balance-sheet accounts are company-wide, the maps' `company` treatment with no unit: design engineer,
  18 Dec 2026), D06.unit_sign_currency_period and
  D06.source_schema_ref. The convention names ONE month (`period`, YYYY-MM) and month_books uses it only for that month, so each month
  needs its own version: `carry` makes it from the last confirmed maps. The source schema is the reviewed controlled CSV the trial
  balance is written in (apps/policy/services.py accepts exactly one value), so it is a technical constant set with the maps.
- Income schedules: F12.detail_rules for the maps' month and company in naira and the units QuickBooks gives; Finance picks the line.

Who may set them is the existing check: an administrator with the policy actions sets them as themselves; the organisation's Finance Lead
sets them through the organisation's set-up account, as for the costing rule (apps/core/factory_api/costing_setup.use, 7 Dec 2026), with a
recorded decision that names her. Everyone else reads them. Each save is a policy decision record, a draft, a reviewed and an in-force
version through apps/policy/services.py.

The draft maps (`proposal`) come from the stored chart of accounts in the month's read, never a new call to QuickBooks. An account is placed
only where its QuickBooks type (or its type and name together) gives a clear basis, which is said on the row. A balance-sheet account is
company-wide. For an income-statement account Chidi only suggests (`suggestion`, applied when Finance accepts the suggestions): a unit where
the name clearly says it, a shared pool for operating expenses and staff costs that name no unit, and the company level for other income
and tax, as PSL's BU sheet reports them (engineering proposal, from PSL's Notes and account names; design engineer, 18 Dec 2026).
Everything else stays unmapped for Finance to choose.
"""
import hashlib
import json
import re
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.core.models import Audit, Evidence
from apps.core.services import add_evidence, event
from apps.identity.factory_access import finance_lead_membership
from apps.identity.services import can
from apps.policy import organisation_rules
from apps.policy.finance_validators import BALANCE_SHEET, limit
from apps.policy.models import Configuration, PolicyState
from apps.policy.services import reference_values, resolve

from . import business_units, intuit_connection as conn, month_books

LEDGER = month_books.LEDGER_RULES
MAPS = month_books.MAPS
CONVENTION = month_books.CONVENTION
SCHEMA = 'D06.source_schema_ref'
INCOME = month_books.INCOME_RULES
POOLS_RULE = 'D07.allocation_pool_rules'
ROUNDING = 'D07.rounding_residual_rule_id'
DEFAULT_ROUNDING = {'decimal_places': 2, 'rounding': 'half_up', 'residual': 'hold', 'residual_bu': None,
                    'source_precision': 'reject_excess_precision'}
STAFF_METHODS = (('salary_weighted', 'Salary %'), ('headcount_weighted', 'Headcount %'))
COLUMNS = {'columns': ['account', 'amount', 'currency', 'period']}   # the trial balance month_books writes (trial_balance_csv)
SOURCE = 'setup-finance-rules/v1'
SET = 'policy.finance_rule_set'
TREATMENT = 'finance_treatment'
MAX_MAPPED = limit(MAPS)   # accounts one version of the maps holds (apps/policy/finance_validators.LIMITS)
PERIOD = re.compile(r'^\d{4}-(0[1-9]|1[0-2])$')
KEY = month_books.KEY
SECTIONS = {'ledger': ('Ledger sources', 'ledger-sources'), 'maps': ('Management accounts', 'management-accounts'),
            'income': ('Income schedules', 'income-schedules'), 'pools': ('Business unit splits', 'business-unit-splits')}
# Report lines named by what the account maps record as the line's measure (`metric`). Engineering proposal: one line per measure.
LINES = (('revenue', 'Revenue'), ('direct_cost', 'Direct costs'), ('staff_cost', 'Staff costs'), ('opex', 'Operating expenses'),
         ('other', 'Other income and expenses'), ('asset', 'Assets'), ('liability', 'Liabilities'), ('equity', 'Equity'))
LINE_NAMES = dict(LINES)
# The measures of the balance-sheet lines: their accounts belong to no business unit (design engineer, 18 Dec 2026). Every other measure is
# an income-statement one, whose accounts need a business unit (or a shared pool the maps already use).
COMPANY_WIDE = BALANCE_SHEET   # the maps validator refuses a unit or pool on them (apps/policy/finance_validators)
# How old Chidi's reading may be when the month is checked and approved (F01 `max_age_seconds`); an approved month stays finished
# (apps/finance/month_finished). Finance chooses; the form starts on SUGGESTED_AGE, an engineering suggestion (one check covers a month;
# design engineer, 18 Dec 2026), saved only when Finance saves.
AGES = ((3600, '1 hour'), (86400, '1 day'), (604800, '7 days'), (2592000, '30 days'), (2678400, '31 days'))
SUGGESTED_AGE = 2678400
# QuickBooks account types (adapters/quickbooks_close) and the line each one clearly is.
TYPE_LINES = {'Income': 'revenue', 'Other Income': 'other', 'Cost of Goods Sold': 'direct_cost', 'Expense': 'opex', 'Other Expense': 'other',
              'Bank': 'asset', 'Accounts Receivable': 'asset', 'Other Current Asset': 'asset', 'Fixed Asset': 'asset', 'Other Asset': 'asset',
              'Accounts Payable': 'liability', 'Credit Card': 'liability', 'Other Current Liability': 'liability',
              'Long Term Liability': 'liability', 'Equity': 'equity'}
STAFF = re.compile(r'\b(salary|salaries|wages?|payroll|pension|staff)\b', re.I)
# Engineering proposal from PSL's Notes and account names (design engineer, 18 Dec 2026), never a PSL rule. Words that say an account's unit
# (only units listed in Setup › Business units are suggested; a unit's own name always counts):
UNIT_WORDS = {'BaaS': re.compile(r'\b(baas|pos)\b', re.I), 'IT Services': re.compile(r'\bit services\b', re.I)}
# app build, app maintenance, implementation and the cost of apps developed can be SaaS or Core Banking work: no unit is suggested;
EITHER = re.compile(r'\b(apps?\s+(build|development|developed|maintenance)|implementation)\b', re.I)
# PSL's BU sheet splits shared services, operating expenses and staff costs by unit, so those naming no unit go to a shared pool (how a pool
# is split, D07.allocation_pool_rules, is PSL to confirm; no weights are set here);
POOLS = (('shared-costs', 'Shared costs'), ('staff-costs', 'Staff costs'))
POOL_FOR = {'opex': 'shared-costs', 'staff_cost': 'staff-costs'}
# and it reports other income and tax below unit profit, at the company level only.
COMPANY_LEVEL = re.compile(r'\b(other income|investment income|gains?\s+on\s+(the\s+)?(sale|disposal)\b[\w\s]*|income tax|deferred tax)', re.I)
PROPOSAL = 'Engineering proposal from PSL’s Notes and account names'


def where(section):
    return f'/setup/rules/finance#{SECTIONS[section][1]}'


def month_label(period):
    return month_books.month_label(period)


def next_month(period):
    year, month = int(period[:4]), int(period[5:])
    return f'{year + month // 12}-{month % 12 + 1:02d}'


def name(user):
    return (user.get_full_name() or user.get_username()) if user else None


# --- where and who --------------------------------------------------------------------------------------------------------------------

def require_home(case):
    rule_set = organisation_rules.current_set(case.tenant, case.synthetic)
    if rule_set is None or rule_set.home_id != case.pk:
        raise ValidationError('The Finance rules are set on the organisation’s own workspace. Open Setup › Finance rules from the menu.')


def administers(actor, case):
    return all(can(actor, case, action) for action in ('policy.configure', 'policy.activate', 'evidence.add'))


def may_set(actor, case):
    """Whether this person may set the rules here (read only: nothing is granted)."""
    return administers(actor, case) or bool(finance_lead_membership(actor, case))


def runner(actor, case):
    """The account that runs the policy steps: an administrator as themselves, the Finance Lead through the set-up account."""
    require_home(case)
    if administers(actor, case):
        return actor
    if finance_lead_membership(actor, case):
        return organisation_rules.setup_account(case)
    raise PermissionDenied('Only the Finance Lead or an administrator sets the Finance rules.')


def connection(case):
    """The live QuickBooks connection of the organisation, or None: provider, company (realm) and the company's name."""
    cfg = conn.options()
    if (case.tenant, case.synthetic) != (cfg['tenant'], cfg['synthetic']) or not conn.ready(cfg):
        return None
    row = conn.IntuitConnection.objects.filter(home=case).first()
    if conn.live_status(row, cfg) != 'connected':
        return None
    return {'provider': 'quickbooks', 'realm': cfg['realm'], 'company': row.company_name or None}


def entity(realm):
    """The company key the rules and the maps name: the connected QuickBooks company."""
    return f'quickbooks-{realm}'


def unit_key(unit):
    return re.sub(r'[^a-z0-9]+', '-', unit.lower()).strip('-')[:100] or 'unit'


# --- what is set now ------------------------------------------------------------------------------------------------------------------

def _active(case, component):
    resolved = resolve(component, case)
    return resolved.configuration if resolved.status == 'ACTIVE' else None


def _latest(case, component):
    return Configuration.objects.filter(case=case, component=component).order_by('-revision').values_list('revision', flat=True).first()


def _by(config):
    """Who set the version (the person, not the set-up account that ran the steps) and when it was put in force."""
    put = PolicyState.objects.filter(configuration=config, state='active').select_related('actor').order_by('-pk').first()
    audit = Audit.objects.filter(case=config.case, action=SET, data__configuration=config.pk).select_related('actor').order_by('-pk').first()
    who = audit.actor if audit else put.actor if put else None
    return name(who), put.created_at if put else None


def _stamp(config, status, why=None):
    by, at = _by(config) if config else (None, None)
    return {'status': status, 'why': why, 'version': config.revision if config else None, 'set_by': by, 'set_at': at}


def ledger_state(case):
    config = _active(case, LEDGER)
    if config is None:
        return _stamp(None, 'not_set'), None
    rules = reference_values(config)[0]
    live = connection(case)
    why = None
    if live is None:
        why = 'QuickBooks is not connected, so Chidi cannot use these rules.'
    elif rules['provider'] != 'quickbooks' or rules['realm'] != live['realm']:
        why = 'These rules were set for an earlier QuickBooks connection. Set them again.'
    elif month_books.posted_by(rules) is None or len(rules['treatment_evidence_ids']) != 1:
        why = 'These rules must check all postings and name one Finance treatment. Set them again.'
    return _stamp(config, 'confirm' if why else 'set', why), rules


def maps_state(case):
    maps, convention, schema = (_active(case, c) for c in (MAPS, CONVENTION, SCHEMA))
    if not (maps and convention and schema):
        return _stamp(maps, 'not_set'), None, None
    rule = reference_values(convention)[0]
    why = None
    if rule['currency'] != 'NGN' or rule['unit'] != month_books.MAJOR:
        why = f'The maps are set in {rule["currency"]}, not naira as QuickBooks gives the books. Set them again.'
    return _stamp(maps, 'confirm' if why else 'set', why), rule, reference_values(maps)


def controls_state(case, convention):
    """The report checks on the month's source total (D06 report_controls): what Finance set, or nothing. Never a default: PSL sets them."""
    values = (convention or {}).get('report_controls') or {}
    return {'version': _latest(case, CONVENTION), 'require_source_total': values.get('require_source_total'), 'tolerance': values.get('tolerance'),
            'bu_tolerance': values.get('bu_tolerance')}


def income_state(case, convention, maps):
    config = _active(case, INCOME)
    if config is None:
        return _stamp(None, 'not_set'), None
    rule = reference_values(config)[0]
    why = None
    if convention is None:
        why = 'Set the account maps first: the income detail explains one of their report lines.'
    elif rule['period'] != convention['period']:
        why = f'These rules are for {month_label(rule["period"])} and the maps for {month_label(convention["period"])}. Use them for the same month.'
    elif rule['report_line'] not in {m['report_line'] for m in maps or ()}:
        why = 'The report line these rules explain is not in the account maps. Choose a line again.'
    return _stamp(config, 'confirm' if why else 'set', why), rule


def pools_state(case, convention, units):
    config = _active(case, POOLS_RULE)
    if config is None:
        return _stamp(None, 'not_set'), None, {}, None
    items = reference_values(config)
    unit_name = {unit_key(u): u for u in units}
    shared = next((r for r in items if r.get('pool') == 'shared-costs'), None)
    staff = next((r for r in items if r.get('pool') == 'staff-costs'), None)
    weights = {unit_name.get(w['bu'], w['bu']): w['weight'] for w in (shared.get('weights') or ())} if shared else {}
    staff_method = staff.get('method') if staff else None
    period = (shared or staff or {}).get('to_period')
    why = None
    if convention is None:
        why = 'Set the account maps first: the business unit splits follow the account maps month and company.'
    elif not shared or not staff:
        why = 'Configure both the Shared Services & OPEX split and the Other Staff Cost split method.'
    elif not (shared['from_period'] <= convention['period'] <= shared['to_period']) or not (staff['from_period'] <= convention['period'] <= staff['to_period']):
        why = f'These splits cover through {month_label(period)} and the maps are for {month_label(convention["period"])}. Save or carry them for the same month.'
    elif any(u not in weights for u in units):
        why = 'Every business unit in Setup › Business units needs a percentage in the Shared Services & OPEX split.'
    return _stamp(config, 'confirm' if why else 'set', why), period, weights, staff_method


# --- the account maps Chidi drafts from the books ---------------------------------------------------------------------------------------

def _units(case):
    return business_units.names(case)


def needs_unit(metric):
    return metric not in COMPANY_WIDE


def _named_unit(account_name, units):
    """(unit, the words that say it) when the name clearly says exactly one Setup unit, else None."""
    found = {}
    for u in units:
        said = re.search(r'(?<![A-Za-z0-9])' + re.escape(u) + r'(?![A-Za-z0-9])', account_name, re.I) or (
            UNIT_WORDS[u].search(account_name) if u in UNIT_WORDS else None)
        if said:
            found[u] = said.group(0)
    return next(iter(found.items())) if len(found) == 1 else None


def propose(account, units):
    """Chidi's draft for one account: {line, treatment, unit, suggestion, why}. Only a clear basis places a line; the rest stays unmapped. A
    balance-sheet account is company-wide. For an income-statement account the unit, pool or company level is only a `suggestion`
    ({treatment, unit, pool}) that Finance accepts or changes; nothing is applied until then."""
    kind, label = account.get('type') or '', account.get('name') or ''
    line = TYPE_LINES.get(kind)
    staff = STAFF.search(label)
    none = {'line': None, 'treatment': None, 'unit': None, 'suggestion': None}
    if line is None:
        reason = f'QuickBooks gives the type “{kind}”, which does not say which line it is.' if kind else 'QuickBooks gives no type.'
        return {**none, 'why': reason + ' Finance to choose.'}
    if staff and kind == 'Expense':
        line, reason = 'staff_cost', f'QuickBooks type “{kind}” and the name says “{staff.group(0)}”: {LINE_NAMES["staff_cost"].lower()}.'
    elif staff and line in ('direct_cost', 'other'):
        return {**none, 'why': f'QuickBooks type “{kind}”, but the name says “{staff.group(0)}”. Which line it is, is Finance’s choice.'}
    else:
        reason = f'QuickBooks type “{kind}”: {LINE_NAMES[line].lower()}.'
    placed = dict(none, line=line)
    if not needs_unit(line):
        return {**placed, 'treatment': 'company', 'why': reason + ' A balance-sheet account is company-wide: no business unit.'}
    level = COMPANY_LEVEL.search(label)
    level = level.group(0).strip() if level else 'other income' if kind == 'Other Income' else None
    if level:
        return {**placed, 'suggestion': {'treatment': 'company', 'unit': None, 'pool': None},
                'why': reason + f' {PROPOSAL}: PSL’s BU sheet reports {level.lower()} below unit profit, at the company level only, so Chidi '
                                'suggests Company level. Finance to confirm.'}
    either = EITHER.search(label)
    if either:
        return {**placed, 'why': reason + f' The name says “{either.group(0)}”: the account can be SaaS or Core Banking work, so Chidi suggests '
                                          'no business unit. Finance chooses.'}
    named = _named_unit(label, units)
    if named:
        unit, said = named
        return {**placed, 'suggestion': {'treatment': 'direct', 'unit': unit, 'pool': None},
                'why': reason + f' {PROPOSAL}: the name says “{said}”, so Chidi suggests {unit}. Finance to confirm.'}
    if line in POOL_FOR:
        pool = POOL_FOR[line]
        return {**placed, 'suggestion': {'treatment': 'pool', 'unit': None, 'pool': pool},
                'why': reason + f' No business unit in the name. {PROPOSAL}: PSL’s BU sheet splits shared services, operating expenses and staff '
                                f'costs by unit, so Chidi suggests the shared pool “{dict(POOLS)[pool]}”. How it is split is PSL to confirm.'}
    return {**placed, 'why': reason + ' No business unit in the name: Finance to choose.'}


def proposal(actor, case, period):
    """The draft maps for the month from the stored read: every account in the chart, with the current map where one exists."""
    require_home(case)
    if not PERIOD.fullmatch(period or ''):
        raise ValidationError('Choose a month.')
    found = month_books.current(actor, case, period)
    if not found:
        if not finance_lead_membership(actor, case):
            raise PermissionDenied('Only the Finance Lead reads the books from QuickBooks.')
        raise ValidationError(f'Chidi has not read the books for {month_label(period)} yet. Prepare a report for that month first.')
    _, read = found
    units = _units(case)
    _, _, maps = maps_state(case)
    live = connection(case)
    company = entity(live['realm']) if live else None
    # Only maps confirmed for the connected company carry over; maps of another company are not this company's choices.
    current = {m['account']: m for m in maps or () if m['entity'] == company}
    version = _latest(case, MAPS)
    rows = []
    for account in read.payload['accounts']:
        key = month_books.account_key(account)
        row = {'account': key, 'name': account.get('name') or key, 'number': account.get('number') or None, 'type': account.get('type') or None}
        mapped = current.get(key)
        if mapped:
            unit = next((u for u in units if unit_key(u) == mapped['bu']), mapped['bu']) if mapped['bu'] else None
            row.update(line=mapped['report_line'], treatment=mapped['treatment'], unit=unit, pool=mapped['pool'], suggestion=None,
                       why=f'In the maps Finance confirmed (version {version}).')
        else:
            row.update(propose(account, units), pool=None)
        rows.append(row)
    return {'period': period, 'checked_at': read.created_at, 'rows': rows}


# --- the page -----------------------------------------------------------------------------------------------------------------------

def _months(case):
    """The months Chidi has read the organisation's books for (their periods only; a read that failed is not one), newest first."""
    from .report_models import ReportLedgerReading
    return list(ReportLedgerReading.objects.filter(case=case, lane='company').exclude(payload__has_key='error').order_by('-period')
                .values_list('period', flat=True).distinct()[:12])


def _names(actor, case, period):
    """Account names and types from the month's read, for a person who may read the books; else nothing."""
    found = month_books.current(actor, case, period) if period else None
    if not found:
        return {}
    return {month_books.account_key(a): a for a in found[1].payload['accounts']}


def read(actor, case):
    from apps.core.read_observation import observation_scope
    with observation_scope():
        return _read(actor, case)


def _read(actor, case):
    from . import reviewers
    require_home(case)
    allowed = may_set(actor, case)
    ledger, rules = ledger_state(case)
    maps_stamp, convention, maps = maps_state(case)
    income, rule = income_state(case, convention, maps)
    live = connection(case)
    units = _units(case)
    pools_stamp, pools_period, shared_weights, staff_method = pools_state(case, convention, units)
    period = convention['period'] if convention else None
    accounts = _names(actor, case, period)
    lines = line_choices(maps)
    label = lambda key: LINE_NAMES.get(key, key)
    unit_name = {unit_key(u): u for u in units}
    treatment = None
    if rules:
        row = Evidence.objects.filter(case=case, pk=rules['treatment_evidence_ids'][0]).select_related('created_by').first()
        treatment = {'id': row.pk, 'title': (row.body.strip().splitlines() or [''])[0][:500]} if row else None
    months = _months(case)
    targets = sorted({*months, *([next_month(period)] if period else [])} - {period}, reverse=True)[:6] if period else []
    reader = bool(finance_lead_membership(actor, case))
    return {
        'organisation': case.tenant, 'can_set': allowed, 'reviewers': reviewers.state(actor, case),
        'set_note': None if allowed else 'Only the Finance Lead or an administrator sets these rules. You can read them.',
        # The company is filled in from the connection and never shown (design engineer, 18 Dec 2026).
        'connection': {'provider': 'QuickBooks'} if live else None,
        # Saving always checks all postings (the 18 Dec decision), so that is what the rules say before they are first set too.
        'ledger': {**ledger, 'title': SECTIONS['ledger'][0], 'anchor': SECTIONS['ledger'][1],
                   'posted_by': month_books.posted_by_words(month_books.posted_by(rules) if rules else month_books.ALL_POSTINGS),
                   'treatment': treatment, 'max_age_seconds': rules['max_age_seconds'] if rules else None, 'suggested_max_age_seconds': SUGGESTED_AGE,
                   'ages': [{'seconds': s, 'label': t} for s, t in AGES], 'treatments': treatments(case) if allowed else []},
        'maps': {**maps_stamp, 'title': SECTIONS['maps'][0], 'anchor': SECTIONS['maps'][1], 'period': period,
                 'rows': [{'account': m['account'], 'name': (accounts.get(m['account']) or {}).get('name'), 'line': m['report_line'],
                           'line_label': label(m['report_line']), 'treatment': m['treatment'],
                           'unit': unit_name.get(m['bu'], m['bu']) if m['bu'] else None, 'pool': m['pool']} for m in maps or ()],
                 'lines': [{'key': key, 'label': label(key), 'needs_unit': needs_unit(metric)} for key, metric in lines.items()], 'units': units,
                 'pools': [{'key': key, 'label': text} for key, text in POOLS],
                 'months': months if reader else [], 'carry_to': targets if allowed else [], 'can_draft': allowed and reader, 'max': MAX_MAPPED,
                 'controls': controls_state(case, convention)},
        'income': {**income, 'title': SECTIONS['income'][0], 'anchor': SECTIONS['income'][1],
                   'period': rule['period'] if rule else period, 'report_line': rule['report_line'] if rule else None,
                   'line_label': label(rule['report_line']) if rule else None,
                   'lines': [{'key': key, 'label': label(key)} for key in sorted({m['report_line'] for m in maps or ()})]},
        'pools': {**pools_stamp, 'title': SECTIONS['pools'][0], 'anchor': SECTIONS['pools'][1],
                  'period': pools_period or period,
                  'shared_weights': [{'unit': u, 'weight': shared_weights.get(u)} for u in units],
                  'staff_method': staff_method,
                  'staff_method_label': dict(STAFF_METHODS).get(staff_method) if staff_method else None,
                  'staff_methods': [{'key': key, 'label': text} for key, text in STAFF_METHODS]},
    }


# --- setting them ---------------------------------------------------------------------------------------------------------------------

class Stale(ValidationError):
    pass


def _stale(case, component, version):
    if _latest(case, component) != version:
        raise Stale('These rules changed while you were editing. Reload and try again.')


def _decision(actor, runner_, case, title, value):
    now = timezone.localtime()
    when = f'{now.day} {now:%b %Y %H:%M}'
    text = f'{name(actor)} set {title} in Setup › Finance rules on {when}.\n\n{json.dumps(value, sort_keys=True, default=str)}'
    return add_evidence(runner_, case.pk, 'policy_decision', text[:100000], SOURCE)


def _in_force(actor, runner_, case, config):
    from apps.policy.services import transition
    transition(runner_, config.pk, 'validated')
    transition(runner_, config.pk, 'active')
    event(actor, case, SET, component=config.component, configuration=config.pk, run_by=runner_.pk)
    return config


def _envelope(case, component, value, decision):
    from apps.policy.registry import components
    return {'slot_id': component.split('.')[0], 'component_id': component, 'component_schema_ref': components()[component]['schema_ref'],
            'schema_version': '1', 'policy_revision': 1, 'lifecycle': 'draft', 'subject_scope': {'kind': 'project', 'ref': str(case.pk)},
            'effective_from': (timezone.now() - timedelta(seconds=1)).isoformat(), 'effective_until': None,
            'evidence_refs': [f'evidence:{decision.pk}'], 'human_decision_ref': f'evidence:{decision.pk}',
            'implementation_id': 'psl.reference-validation', 'implementation_version': '1',
            'reviewed_implementation_ref': 'code:apps/policy/services.py#reference-validation-v1',
            'fixture_scope': 'synthetic_test' if case.synthetic else 'operational', 'value': value}


def _convention(runner_, case, content, decision):
    """The month's convention, in the schema version it was confirmed in (v1 names no report tolerance: PSL to confirm)."""
    from apps.policy.finance_drafts import draft_finance_policy
    from apps.policy.services import register_reference, save_draft
    if 'report_controls' in content:
        return draft_finance_policy(runner_, case.pk, CONVENTION, content, decision.pk, timezone.now() - timedelta(seconds=1))
    ref = register_reference(runner_, case.pk, f'finance:{hashlib.sha256(json.dumps([str(case.pk), decision.pk]).encode()).hexdigest()[:32]}',
                             'schema:psl/source-conventions/v1', content, decision.pk)
    return save_draft(runner_, case.pk, _envelope(case, CONVENTION, {'artifact_ref': ref.ref, 'artifact_version': ref.version, 'sha256': ref.sha256,
                                                                    'schema_ref': ref.schema_ref}, decision))


def _current_treatment(case):
    """The treatment record the ledger rules in force name, when it is still on the workspace."""
    config = _active(case, LEDGER)
    ids = reference_values(config)[0]['treatment_evidence_ids'] if config else []
    return Evidence.objects.filter(case=case, pk=ids[0]).first() if len(ids) == 1 else None


def treatments(case):
    """The Finance treatment records on the organisation's workspace, newest first."""
    rows = Evidence.objects.filter(case=case, kind=TREATMENT).select_related('created_by').order_by('-pk')[:25]
    return [{'id': row.pk, 'title': (row.body.strip().splitlines() or [''])[0][:160], 'at': row.created_at, 'by': name(row.created_by)} for row in rows]


@transaction.atomic
def set_ledger(actor, case, body):
    run = runner(actor, case)
    _stale(case, LEDGER, body['version'])
    live = connection(case)
    if live is None:
        raise ValidationError('Connect QuickBooks in Setup › Accounting connection first: the rules name the connected company.')
    if body['max_age_seconds'] not in dict(AGES):
        raise ValidationError('Choose how old a reading may be when Finance approves it.')
    text = (body.get('treatment_text') or '').strip()
    if body.get('treatment') is not None and text:
        raise ValidationError('Choose a Finance treatment record or describe a new one, not both.')
    if text:
        treatment = add_evidence(actor, case.pk, TREATMENT, text, SOURCE)
    elif body.get('treatment') is not None:
        treatment = Evidence.objects.filter(case=case, kind=TREATMENT, pk=body['treatment']).first()
        if treatment is None:
            raise ValidationError('Choose a Finance treatment record from this workspace.')
    else:
        # Chosen once, kept: a save that names no treatment keeps the one the rules in force already use.
        treatment = _current_treatment(case)
        if treatment is None:
            raise ValidationError('Choose the Finance treatment the ledger checks use, or describe it.')
    from apps.policy.ledger_drafts import draft_ledger_policy
    value = {'entity': entity(live['realm']), 'realm': live['realm'], 'provider': 'quickbooks', 'mode': 'supplied_read_only',
             'incumbent_user_references': [month_books.ALL_POSTINGS], 'max_age_seconds': body['max_age_seconds'], 'evidence_kind': 'quickbooks_verification',
             'treatment_evidence_ids': [treatment.pk]}
    decision = _decision(actor, run, case, 'the ledger check rules', value)
    config = draft_ledger_policy(run, case.pk, LEDGER, value, decision.pk, timezone.now() - timedelta(seconds=1))
    return _in_force(actor, run, case, config)


def _map_rows(case, rows, period, company, lines):
    units = {unit_key(u): u for u in _units(case)}
    out, seen = [], set()
    for row in rows:
        account = row['account']
        if account in seen:
            raise ValidationError(f'{account} is listed twice. Map each account once.')
        seen.add(account)
        if not row.get('line'):
            continue   # unmapped: Finance has not chosen yet
        if row['line'] not in lines:
            raise ValidationError(f'Choose one of the report lines for {account}.')
        metric, treatment = lines[row['line']], row.get('treatment')
        bu = pool = None
        if not needs_unit(metric):
            # A balance-sheet account belongs to no business unit: it is never given one, and none is silently dropped either.
            if treatment not in (None, 'company') or row.get('unit') or row.get('pool'):
                raise ValidationError(f'{account} is on a balance-sheet line: it is company-wide and has no business unit.')
            treatment = 'company'
        elif treatment == 'direct':
            bu = unit_key(row.get('unit') or '')
            if not row.get('unit') or bu not in units:
                raise ValidationError(f'Choose a business unit from Setup › Business units for {account}.')
        elif treatment == 'pool':
            pool = row.get('pool')
            if not pool or not KEY.fullmatch(pool):
                raise ValidationError(f'Choose the shared pool for {account}.')
        elif treatment != 'company':
            raise ValidationError(f'Choose a business unit, a shared pool or Company level for {account}: income and cost accounts need one.')
        elif row.get('unit') or row.get('pool'):
            raise ValidationError(f'{account} is set to Company level: it has no business unit or pool.')
        out.append({'key': 'map-' + hashlib.sha256(account.encode()).hexdigest()[:20], 'entity': company, 'from_period': period, 'to_period': period,
                    'account': account, 'report_line': row['line'], 'metric': metric, 'treatment': treatment, 'bu': bu,
                    'pool': pool, 'source_rows': 'reject_duplicate_accounts'})
    if not out:
        raise ValidationError('Map at least one account to a report line, with a business unit where the line needs one.')
    if len(out) > MAX_MAPPED:
        raise ValidationError(f'The account maps hold at most {MAX_MAPPED} accounts in one version; {len(out)} are mapped. '
                              'Leave the ones the reports do not need unmapped.')
    return out


def line_choices(maps):
    """The report lines a map row may name: the standard ones and any line the current maps already use, with its measure."""
    lines = {key: key for key, _ in LINES}
    for m in maps or ():
        lines.setdefault(m['report_line'], m['metric'])
    return lines


def _put_maps(actor, run, case, period, values, convention, title, summary):
    from apps.policy.finance_drafts import draft_finance_policy
    decision = _decision(actor, run, case, title, summary)
    made = [_in_force(actor, run, case, _convention(run, case, convention, decision))]
    if _active(case, SCHEMA) is None:
        made.append(_in_force(actor, run, case, draft_finance_policy(run, case.pk, SCHEMA, COLUMNS, decision.pk, timezone.now() - timedelta(seconds=1))))
    made.append(_in_force(actor, run, case, draft_finance_policy(run, case.pk, MAPS, values, decision.pk, timezone.now() - timedelta(seconds=1))))
    return made, decision


def _base_convention(rule, period):
    """The month's convention: the confirmed one moved to the month, in naira and the major units QuickBooks gives, debit-positive as
    the trial balance month_books writes is (closing balances as QuickBooks returns them)."""
    base = dict(rule) if rule else {}
    return dict(base, currency='NGN', unit=month_books.MAJOR, period=period, sign_convention='debit_positive')


@transaction.atomic
def set_maps(actor, case, body):
    run = runner(actor, case)
    period = body['period']
    if not PERIOD.fullmatch(period):
        raise ValidationError('Choose the month the maps are for.')
    _stale(case, MAPS, body['version'])
    live = connection(case)
    _, rule, maps = maps_state(case)
    company = entity(live['realm']) if live else (maps[0]['entity'] if maps else None)
    if company is None:
        raise ValidationError('Connect QuickBooks in Setup › Accounting connection first: the maps name the connected company.')
    values = _map_rows(case, body['rows'], period, company, line_choices(maps))
    made, _ = _put_maps(actor, run, case, period, values, _base_convention(rule, period), f'the account maps for {month_label(period)}',
                        {'period': period, 'mapped': len(values), 'rows': values})
    return made


@transaction.atomic
def carry(actor, case, body):
    """Use the last confirmed maps (and the income rules, when set) for another month: a new version of each for that month."""
    run = runner(actor, case)
    period = body['period']
    if not PERIOD.fullmatch(period):
        raise ValidationError('Choose the month to use the maps for.')
    _stale(case, MAPS, body['version'])
    _, rule, maps = maps_state(case)
    if not maps:
        raise ValidationError('There are no confirmed account maps to use. Set the maps first.')
    if rule['period'] == period:
        raise ValidationError(f'The maps are already in use for {month_label(period)}.')
    values = [dict(m, from_period=min(m['from_period'], period), to_period=max(m['to_period'], period)) for m in maps]
    made, decision = _put_maps(actor, run, case, period, values, _base_convention(rule, period),
                               f'the account maps for {month_label(period)}, carried from {month_label(rule["period"])}',
                               {'period': period, 'from_period': rule['period'], 'mapped': len(values)})
    income = _active(case, INCOME)
    if income is not None:
        content = dict(reference_values(income)[0], period=period)
        made.append(_income(actor, run, case, content, decision))
    pools = _active(case, POOLS_RULE)
    if pools is not None:
        from apps.policy.finance_drafts import draft_finance_policy
        carried = [dict(r, from_period=min(r['from_period'], period), to_period=max(r['to_period'], period)) for r in reference_values(pools)]
        made.append(_in_force(actor, run, case, draft_finance_policy(run, case.pk, POOLS_RULE, carried, decision.pk, timezone.now() - timedelta(seconds=1))))
    return made


def _amount(value, field):
    """A non-negative decimal as text with at most 4 places, else a plain refusal naming the field."""
    raw = str(value if value is not None else '').strip()
    try:
        number = Decimal(raw)
    except InvalidOperation:
        raise ValidationError(f'Enter {field} as a number, for example 0.50.') from None
    if not number.is_finite() or number < 0 or number.as_tuple().exponent < -4:
        raise ValidationError(f'Enter {field} as a number from 0 with at most 4 decimal places.')
    return raw


@transaction.atomic
def set_controls(actor, case, body):
    """PSL's check on the month's source total: whether one is required and how big a difference is allowed. A new version of the month's
    convention that keeps everything else in it. Nothing is set until Finance enters it."""
    run = runner(actor, case)
    _stale(case, CONVENTION, body['version'])
    _, rule, _ = maps_state(case)
    if rule is None:
        raise ValidationError('Set the account maps first: the report checks belong to the maps’ month.')
    if type(body.get('require_source_total')) is not bool:
        raise ValidationError('Say whether a source total is required.')
    controls = {'require_source_total': body['require_source_total'], 'tolerance': _amount(body.get('tolerance'), 'the allowed difference')}
    if body.get('bu_tolerance') not in (None, ''):
        controls['bu_tolerance'] = _amount(body['bu_tolerance'], 'the allowed business unit difference')
    content = dict(rule, report_controls=controls)
    decision = _decision(actor, run, case, f'the report checks for {month_label(rule["period"])}', {'period': rule['period'], 'report_controls': controls})
    return [_in_force(actor, run, case, _convention(run, case, content, decision))]


def _income(actor, run, case, content, decision):
    from apps.policy.schedule_drafts import draft_schedule_policy
    return _in_force(actor, run, case, draft_schedule_policy(run, case.pk, INCOME, content, decision.pk, timezone.now() - timedelta(seconds=1)))


def income_value(rule, maps, line):
    """F12's value for the maps' month and company. Technical, from the books: naira, the major units QuickBooks gives (so no conversion,
    factor 1, checked by a known and an unknown amount) and only the disaggregation rows Chidi makes, held on any overlap and exact to
    the kobo. The line is Finance's."""
    return {'entity': maps[0]['entity'], 'period': rule['period'], 'currency': 'NGN', 'report_line': line, 'source_unit': month_books.MAJOR,
            'target_unit': month_books.MAJOR, 'factor': '1', 'child_tolerance': '0', 'allowed_relationships': ['disaggregation'],
            'source_overlap': 'hold', 'oracles': [{'input': '100', 'expected': '100'}, {'input': None, 'expected': None}]}


@transaction.atomic
def set_income(actor, case, body):
    run = runner(actor, case)
    _stale(case, INCOME, body['version'])
    _, rule, maps = maps_state(case)
    if not maps:
        raise ValidationError('Set the account maps first: the income detail explains one of their report lines.')
    line = body['report_line']
    if line not in {m['report_line'] for m in maps}:
        raise ValidationError('Choose a report line from the account maps.')
    entities = {m['entity'] for m in maps}
    if len(entities) != 1:
        raise ValidationError('The account maps name more than one company. Set the maps again.')
    content = income_value(rule, maps, line)
    decision = _decision(actor, run, case, f'the income detail rules for {month_label(rule["period"])}', content)
    return [_income(actor, run, case, content, decision)]


@transaction.atomic
def set_pools(actor, case, body):
    from apps.policy.finance_drafts import draft_finance_policy
    run = runner(actor, case)
    _stale(case, POOLS_RULE, body['version'])
    _, rule, maps = maps_state(case)
    if not maps or rule is None:
        raise ValidationError('Set the account maps first: the business unit splits follow the account maps month and company.')
    company = maps[0]['entity']
    period = rule['period']
    units = _units(case)
    if not units:
        raise ValidationError('Add business units in Setup › Business units first.')
    staff_method = body.get('staff_method')
    if staff_method not in dict(STAFF_METHODS):
        raise ValidationError('Choose Salary % or Headcount % for Other Staff Cost.')
    seen, cleaned, total = set(), [], Decimal('0')
    for row in body.get('shared_weights') or ():
        unit = row.get('unit')
        if unit not in units:
            raise ValidationError(f'Unknown business unit: {unit}.')
        if unit in seen:
            raise ValidationError(f'{unit} is listed twice in the Shared Services & OPEX split.')
        seen.add(unit)
        raw = str(row.get('weight') or '').strip()
        try:
            value = Decimal(raw)
        except InvalidOperation:
            raise ValidationError(f'Enter a valid percentage for {unit}.') from None
        if value < 0 or value > 100 or value.as_tuple().exponent < -4:
            raise ValidationError(f'Enter a percentage between 0 and 100 for {unit}.')
        total += value
        cleaned.append({'bu': unit_key(unit), 'weight': format(value.normalize(), 'f') if value != 0 else '0'})
    if set(seen) != set(units):
        raise ValidationError('Enter a percentage for every business unit in Setup › Business units.')
    if total != Decimal('100'):
        raise ValidationError(f'The Shared Services & OPEX percentages must total 100% (currently {total.normalize()}%).')
    existing = _active(case, POOLS_RULE)
    prior = reference_values(existing) if existing else []
    from_p = min([period, *(r['from_period'] for r in prior if r.get('entity') == company)])
    to_p = max([period, *(r['to_period'] for r in prior if r.get('entity') == company)])
    values = [
        {'key': 'pool-shared-costs', 'entity': company, 'from_period': from_p, 'to_period': to_p,
         'pool': 'shared-costs', 'metric': 'opex', 'method': 'fixed_weights',
         'weights': cleaned, 'excluded_bu_keys': [], 'excluded_accounts': []},
        {'key': 'pool-staff-costs', 'entity': company, 'from_period': from_p, 'to_period': to_p,
         'pool': 'staff-costs', 'metric': 'staff_cost', 'method': staff_method,
         'weights': [], 'excluded_bu_keys': [], 'excluded_accounts': []},
    ]
    decision = _decision(actor, run, case, f'the business unit splits for {month_label(period)}',
                         {'period': period, 'shared_weights': cleaned, 'staff_method': staff_method})
    made = [_in_force(actor, run, case, draft_finance_policy(run, case.pk, POOLS_RULE, values, decision.pk, timezone.now() - timedelta(seconds=1)))]
    if _active(case, ROUNDING) is None:
        made.append(_in_force(actor, run, case, draft_finance_policy(run, case.pk, ROUNDING, DEFAULT_ROUNDING, decision.pk, timezone.now() - timedelta(seconds=1))))
    return made


def set_reviewers(actor, case, body):
    from . import reviewers
    with transaction.atomic():
        reviewers.set_missing(actor, case, body)


SAVES = {'reviewers': set_reviewers, 'ledger': set_ledger, 'maps': set_maps, 'carry': carry, 'controls': set_controls, 'income': set_income, 'pools': set_pools}


def save(actor, case, body):
    return SAVES[body['rule']](actor, case, body)
