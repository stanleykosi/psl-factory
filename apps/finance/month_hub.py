"""The monthly reports page as the hub for the Finance station lines (FL1 boards, design engineer, 17 Dec 2026).

One read (`board`) puts, for a workspace and month, what Chidi read from QuickBooks, the four inputs (Ledger checks, Fixed asset
schedule, Schedules, Payroll costs) and the four reports (Management accounts, Business-unit report, Receivables, Cash forecast) side by
side. Each item has a plain state and ONE action: open the line's work page (`/work/{id}`) when the line already has work for the month,
start it for the month when it has none and its source record exists, or say what is needed and where. Payroll is HR's line: Finance sees
whether it is done and can remind HR. Nothing here decides anything: every start goes through the line's own `start`, every state is read
from the line's own work and records, and permissions are checked per record and action (`factory_views.visible`, `may_start`).
"""
import json
import re
from datetime import datetime, timedelta

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone

from apps.core.models import Audit, Evidence
from apps.core.read_budget import ReadLimit
from apps.core.read_observation import observed_value
from apps.core.services import event
from apps.documents.contracts import validate
from apps.identity.factory_access import finance_lead_membership, may_start, require_line
from apps.identity.services import can, subject_scope
from apps.identity.team_models import StaffMembership
from apps.workflows import factory, line_stations
from apps.workflows.models import FactoryWork

from . import reviewers as reviewers_rules
from . import asset_books, month_books, month_finished, month_forecast, register_file, report_gaps, report_inputs, report_ledger, revenue
from .reports import provisional, read as read_edition, status as reports_status
from .models import (FinanceAdjustment, FinanceMonthWork, FinanceRun, FinanceSource, ForecastScenario, LedgerDecision, PayrollRequest,
                     PayrollRun, ScheduleReview, ScheduleWork)
from .ledger_station_models import LedgerStationRecord
from .report_calculations import period_start
from .report_models import ReportPreparation

PROVIDER = 'QuickBooks'
REMINDER = 'finance.month_hub_reminder'
SETUP_TEAM = '/setup/your-team'

# Engineering proposal, not a PSL rule: which inputs each report must have, and which it goes ahead without and lists as not in
# (design engineer, 23 Dec 2026). Management accounts and the Business-unit report need the checked ledger (and, for both, a usable,
# complete read of the month, which is not a line); the cash forecast starts from the checked ledger. The backend has no such mapping of
# its own (its sources are raw files, not station lines), so this is the versioned, validated setting the hub reads. PSL can replace it.
PROTOCOL = 'finance-month-hub/v2'
SETTING = {
    'protocol': PROTOCOL, 'status': 'engineering_proposal',
    'inputs': {'ledger': 'finance-ledger/v1', 'ppe': 'finance-ppe/v1', 'schedules': 'finance-schedules/v1', 'payroll': 'finance-payroll/v1'},
    'reports': {'accounts': 'finance-accounts/v1', 'units': 'finance-bu/v1', 'receivables': None, 'forecast': 'finance-forecast/v1'},
    'needs': {'accounts': ['ledger'], 'units': ['ledger'], 'receivables': [], 'forecast': ['ledger']},
    'without': {'accounts': ['ppe', 'schedules'], 'units': ['accounts', 'payroll'], 'receivables': [], 'forecast': []},
}
_KEYS = {'type': 'string', 'enum': ['ledger', 'ppe', 'schedules', 'payroll', 'accounts', 'units', 'receivables', 'forecast']}
SCHEMA = {
    'type': 'object', 'additionalProperties': False, 'required': ['protocol', 'status', 'inputs', 'reports', 'needs', 'without'],
    'properties': {
        'protocol': {'const': PROTOCOL}, 'status': {'const': 'engineering_proposal'},
        'inputs': {'type': 'object', 'additionalProperties': {'type': 'string'}},
        'reports': {'type': 'object', 'additionalProperties': {'anyOf': [{'type': 'string'}, {'type': 'null'}]}},
        'needs': {'type': 'object', 'additionalProperties': {'type': 'array', 'items': _KEYS, 'uniqueItems': True}},
        'without': {'type': 'object', 'additionalProperties': {'type': 'array', 'items': _KEYS, 'uniqueItems': True}},
    },
}
validate(SCHEMA, SETTING)
INPUTS = tuple(SETTING['inputs'])
REPORTS = tuple(SETTING['reports'])
LINE = {**SETTING['inputs'], **{k: v for k, v in SETTING['reports'].items() if v}}
TITLES = {'ledger': 'Ledger checks', 'ppe': 'Fixed asset schedule', 'schedules': 'Schedules', 'payroll': 'Payroll costs',
          'accounts': 'Management accounts', 'units': 'Business-unit report', 'receivables': 'Receivables report',
          'forecast': 'Cash forecast'}
AREA = {'ledger': 'Ledger', 'ppe': 'Fixed assets', 'schedules': 'Schedules', 'payroll': 'Payroll costs', 'accounts': 'Management accounts',
        'units': 'Business units', 'forecast': 'Cash forecast'}
START_WORDS = {'ledger': 'Check the ledger', 'ppe': 'Prepare it', 'schedules': 'Prepare the schedules', 'accounts': 'Start the accounts',
               'units': 'Start the report', 'forecast': 'Start the forecast', 'receivables': 'Prepare the report'}
OPEN_WORDS = {'accounts': 'Open the accounts', 'units': 'Open the report', 'forecast': 'Open the forecast', 'receivables': 'Open the report'}
WAITS_FOR = {'receivables': 'Chidi needs the unpaid invoices, the payments against them and the accounts that hold what customers owe. '
                            'Open it to see what is still missing.'}
SELF_STARTED = {'payroll'}   # HR's line: Finance never starts it from the hub
PREPARE_WORDS = {'schedules': 'Draft the mapping'}   # 18 Dec 2026: Chidi drafts the schedules' records from the books; the ledger's start makes its own
CONFIRM_WORDS = 'Confirm the account mapping'
WHY = {'ledger': 'The ledger checks are the books the reports are built from.',
       'ppe': 'Until the schedule is reviewed, the accounts list the fixed assets as not in. Depreciation is what QuickBooks has recorded.',
       'schedules': 'The schedules (loans, tax, bank) back the balances. Until they are in, balances come straight from the books.',
       'payroll': 'Payroll holds pay by person, so only HR starts it and only admitted readers see rows.'}
STATES = {'ready': 'positive', 'needs_you': 'danger', 'attention': 'warning', 'waiting_hr': 'info', 'with_other': 'info', 'in_progress': 'info',
          'not_started': 'neutral', 'waiting_inputs': 'neutral', 'ready_to_start': 'info', 'ready_to_review': 'info', 'stopped': 'neutral',
          'draft': 'neutral', 'can_go_ahead': 'info', 'has_gaps': 'warning'}
LABELS = {'ready': 'Ready', 'needs_you': 'Needs you', 'attention': 'Needs attention', 'waiting_hr': 'Waiting on HR',
          'in_progress': 'In progress', 'not_started': 'Not started', 'waiting_inputs': 'Waiting on inputs',
          'ready_to_start': 'Ready to start', 'ready_to_review': 'Ready to review', 'stopped': 'Stopped', 'draft': 'Draft',
          'with_other': 'With a reviewer', 'can_go_ahead': 'Can go ahead', 'has_gaps': 'Submitted, can’t be approved yet'}
HOLDS = {'blocked', 'owner_needed', 'configuration_needed', 'followup_needed', 'waiting_effect'}


def name(user):
    return (user.get_full_name() or user.get_username()) if user else None


def first_name(user):
    return (user.first_name or user.get_username()) if user else ''


def month_label(period):
    return period_start(period).strftime('%B %Y')


def house(case):
    """People of the same organisation as the workspace, whichever project their own seat sits on."""
    return StaffMembership.objects.filter(active=True, user__is_active=True, case__tenant=case.tenant, case__synthetic=case.synthetic,
                                          case__kind='project')


def people(case, role):
    from apps.core.read_observation import observed_value
    def _load():
        seats = house(case).filter(role=role).select_related('user').order_by('user__first_name', 'user__pk')
        seen, rows = set(), []
        for seat in seats:
            if seat.user_id not in seen:
                seen.add(seat.user_id)
                rows.append(seat.user)
        return rows
    return observed_value(('month-hub.people', case.tenant, bool(case.synthetic), role), _load)


# --- the work a line has for the month --------------------------------------------------------------------------------------------------

def _linked(case, period, key):
    from apps.core.read_observation import is_observing, observed_value
    if is_observing():
        by_key = observed_value(
            ('month-hub.links', case.pk, period),
            lambda: {r.input: r for r in FinanceMonthWork.objects.filter(case=case, period=period).select_related('work__case')},
        )
        return by_key.get(key)
    return FinanceMonthWork.objects.filter(case=case, period=period, input=key).select_related('work__case').first()


def _discovered(case, period, key):
    """Work a line already has for the month, found by the month on its own source record (only where that record carries one)."""
    line = LINE.get(key)
    if key == 'payroll':
        refs = [r for r, month in PayrollRequest.objects.filter(case=case).values_list('reference', 'metadata__period') if month == period]
        field = 'payroll_reference'
    elif key == 'ppe':
        refs = [reference for reference, end in ScheduleWork.objects.filter(case=case, kind='ppe_register')
                .values_list('reference', 'payload__period_end') if str(end)[:7] == period]
        field = 'register_reference'
    elif key == 'forecast':
        refs = [row.reference for row in ForecastScenario.objects.filter(case=case).select_related('evidence').only('reference', 'payload', 'evidence__source')
                if month_forecast.period_of(row) == period]
        field = 'scenario_reference'
    else:
        return None
    if not refs:
        return None
    return FactoryWork.objects.filter(case=case, definition=line, **{f'request__{field}__in': refs}).select_related('case').order_by('-pk').first()


def work_for(case, period, key):
    link = _linked(case, period, key)
    if link:
        return link.work
    return _discovered(case, period, key) if LINE.get(key) else None


def _remember(actor, case, period, key, work):
    FinanceMonthWork.objects.get_or_create(case=case, period=period, input=key, defaults={'work': work, 'actor': actor})


# --- the source record a line starts from -------------------------------------------------------------------------------------------------

def _body(evidence):
    try:
        value = json.loads(evidence.body)
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _evidence(case, kind, period, field):
    """The newest evidence of this kind whose own month is the month; one that names no month is not guessed at."""
    for row in Evidence.objects.filter(case=case, kind=kind).order_by('-pk')[:30]:
        if str(_body(row).get(field, ''))[:7] == period:
            return row
    return None


def _need(title, text, items=None):
    return {'title': title, 'text': text, 'items': items or [], 'where': None, 'stations': [], 'choices': [], 'upload': None}


def _who(user):
    return name(user) or 'someone'


def _choice(ref, title, at, user, inputs):
    return {'ref': ref, 'title': title, 'at': at, 'by': _who(user), 'inputs': inputs}


def _chidi(ref, row, inputs):
    """One of Chidi's records from the month's QuickBooks read, named by its origin."""
    return {'ref': ref, 'title': month_books.label(row), 'at': month_books.checked_at(row), 'by': 'Chidi', 'inputs': inputs}


# The line's review and the rule that names who does it (apps/finance/reviewers.py).
REVIEW_RULES = {'ledger': 'ledger', 'schedules': 'schedules', 'ppe': 'assets', 'accounts': 'accounts', 'units': 'bu', 'forecast': 'forecast'}
UPLOADS = {'ledger': 'the ledger reading', 'ppe': 'the fixed asset register', 'schedules': 'the income detail'}
# 18 Dec 2026: the register is read from an ordinary file; the structured (.json) records stay for engineers.
ACCEPT = {'ledger': ['.json'], 'ppe': [*register_file.FILES, '.json'], 'schedules': ['.json']}
# 18 Dec 2026 (design engineer): the ledger reading and the income detail are made from the books; their structured file is for
# administrators only, never offered to Finance on the hub.
STRUCTURED_ONLY = ('ledger', 'schedules')


def structured(actor, case, key):
    """Whether this person may add the line's structured (.json) record by hand here."""
    from apps.identity.primary_roles import is_admin
    return key not in STRUCTURED_ONLY or is_admin(actor, case)


def candidates(case, period, key):
    """Every record that could be this month's source for the line, newest first, each with the typed inputs its start takes."""
    label = month_label(period)
    found = []
    if key == 'ledger':
        chidi = False
        for row in Evidence.objects.filter(case=case, kind='ledger_source').select_related('created_by').order_by('-pk')[:30]:
            if str(_body(row).get('accounting_period', ''))[:7] != period:
                continue
            if month_books.made_by_chidi(row):
                # one record per month from the books: a newer read is a new version of it, and only the newest is offered
                if not chidi:
                    chidi = True
                    found.append(_chidi(f'e{row.pk}', row, {'evidence_id': row.pk, 'predecessor_id': None}))
                continue
            found.append(_choice(f'e{row.pk}', f'Ledger reading for {label}', row.created_at, row.created_by, {'evidence_id': row.pk, 'predecessor_id': None}))
    elif key == 'ppe':
        mapping = _mapping_id(case, period)
        seen = set()
        for row in ScheduleWork.objects.filter(case=case, kind='ppe_register').select_related('actor').order_by('-version', '-pk'):
            if row.reference in seen or str(row.payload.get('period_end', ''))[:7] != period:
                continue
            seen.add(row.reference)
            found.append(_choice(f'r{row.pk}', f'Fixed asset register for {label}, version {row.version}', row.created_at, row.actor,
                                 {'register_id': row.pk, 'prior_id': None, 'ledger_id': mapping}))
    elif key == 'schedules':
        mapping = _mapping_id(case, period)
        for kind, evidence_kind in (('income', 'income_detail'), ('inventory', 'schedule_inventory')):
            if kind == 'income' and mapping is None:
                continue
            chidi = False
            for row in Evidence.objects.filter(case=case, kind=evidence_kind).select_related('created_by').order_by('-pk')[:30]:
                if str(_body(row).get('period', ''))[:7] == period and month_books.made_by_chidi(row):
                    if not chidi:
                        chidi = True
                        found.append(_chidi(f'{"n" if kind == "income" else "v"}{row.pk}', row, {'kind': kind, 'parent_id': mapping if kind == 'income' else None,
                                                                                                  'evidence_id': row.pk, 'payload': None}))
                elif str(_body(row).get('period', ''))[:7] == period:
                    found.append(_choice(f'{"n" if kind == "income" else "v"}{row.pk}', ('Income detail' if kind == 'income' else 'Schedule inventory') + f' for {label}', row.created_at,
                                         row.created_by, {'kind': kind, 'parent_id': mapping if kind == 'income' else None, 'evidence_id': row.pk, 'payload': None}))
    elif key == 'accounts':
        following = (period_start(period).replace(day=28) + timedelta(days=5)).strftime('%Y-%m')
        for row in FinanceSource.objects.filter(case=case).select_related('actor').order_by('-pk')[:30]:
            if row.extracted_at.strftime('%Y-%m') in (period, following):
                found.append(_choice(f's{row.pk}', f'{row.entity}, extracted {row.extracted_at.strftime("%d %b").lstrip("0")}', row.created_at, row.actor,
                                     {'source_id': row.pk, 'adjustment_ids': sorted(FinanceAdjustment.objects.filter(source=row).values_list('pk', flat=True))}))
    elif key == 'forecast':
        from apps.finance.forecast_workbook import source_ids
        from apps.workflows.factory_forecast_sources import PROTOCOL as FORECAST
        seen = set()
        for row in ForecastScenario.objects.filter(case=case).select_related('actor', 'evidence').order_by('-number', '-pk')[:30]:
            if row.reference in seen or month_forecast.period_of(row) != period:
                continue
            seen.add(row.reference)
            payload = row.payload
            ids = sorted({row.evidence_id, *source_ids(row), *(i['evidence_id'] for i in payload['openings'] + payload['items'])})
            found.append(_choice(f'f{row.pk}', f'Forecast scenario starting {month_label(payload["months"][0])}, version {row.number}', row.created_at, row.actor,
                                 {'value': {'protocol': FORECAST, 'scenario_id': row.pk, 'as_of': payload['as_of'], 'months': payload['months'],
                                            'source_ids': ids, 'template_id': None, 'audience': 'internal'}}))
    elif key == 'units':
        for row in PayrollRun.objects.filter(request__case=case, kind='match').select_related('request', 'actor').order_by('-pk')[:20]:
            if row.request.metadata.get('period') == period:
                found.append(_choice(f'p{row.pk}', f'Published payroll costs for {label}', row.created_at, row.actor,
                                     {'inputs': {'mode': 'staff', 'payroll_id': row.pk, 'source_id': None, 'rule_ids': [], 'comparison': None}}))
    return found


MISSING = {
    'ledger': lambda label: ('A ledger reading for ' + label, f'Chidi has no reading of the books for {label} yet.',
                             'The supplied read of the books for the month, with its treatment and posting evidence.'),
    'ppe': lambda label: ('A fixed asset register for ' + label, f'There is no fixed asset register for {label} yet, so Chidi cannot work out depreciation.',
                          'What PSL owns, what each item cost, when it was bought and anything sold or scrapped.'),
    'schedules': lambda label: ('The income detail for ' + label, f'There is no income detail or schedule inventory for {label} yet, so Chidi has nothing to build the schedules from.',
                                'The sales detail the schedules are built from, with the checked mapping of the accounts.'),
    'accounts': lambda label: ('Accounting records for ' + label, f'No accounting extract has been read for {label} yet.',
                               'The trial balance and entries the accounts are built from.'),
    'forecast': lambda label: ('A forecast scenario starting ' + label, f'No cash forecast scenario starts in {label} yet.', 'Opening balances, expected receipts and spending.'),
    'units': lambda label: ('Published payroll costs for ' + label, f'The Business-unit report needs the payroll costs HR publishes for {label}.', ''),
}


def source_for(case, period, key, chosen=None):
    """(the typed inputs the line's start takes, None) or (None, what is needed). One match is used; several are listed for the person to
    pick; none says what to add (with an upload where the line takes a supplied file). Never an id the person has to type."""
    label = month_label(period)
    found = candidates(case, period, key)
    if chosen is not None:
        match = next((c for c in found if c['ref'] == chosen), None)
        if match is None:
            raise ValidationError('That record is not available for this month. Choose again.')
        return match['inputs'], None
    if len(found) == 1:
        return found[0]['inputs'], None
    title, text, detail = MISSING[key](label)
    if found:
        need = _need(f'Choose the {TITLES[key].lower()} source for {label}', f'More than one record matches {label}. Choose the one to use.')
        need['choices'] = [{k: v for k, v in c.items() if k != 'inputs'} for c in found]
        return None, need
    need = _need(title, text, [{'state': 'missing', 'title': title, 'text': detail}] if detail else [])
    if key in UPLOADS:
        need['upload'] = {'label': 'Add ' + UPLOADS[key], 'accept': ACCEPT[key]}
    return None, need


def _mapping_id(case, period):
    """The month's newest account mapping among the last 20 drawn, or None. Only each one's month and origin are loaded, never its rows.
    One labelled with this month although its books were read for another is passed over."""
    drawn = FinanceRun.objects.filter(case=case, kind='mapping').order_by('-pk').values_list(
        'pk', 'result__period', 'source__evidence__source')[:20]
    return next((pk for pk, month, source_origin in drawn
                 if month == period and month_books.read_period(case.pk, source_origin) in (None, period)), None)


# --- reading one item ---------------------------------------------------------------------------------------------------------------

def _reviewed(work):
    """Who reviewed a finished line and when, where the line records it; None otherwise (never guessed)."""
    try:
        if work.definition == 'finance-ledger/v1':
            from apps.workflows import factory_ledger
            lineage = factory_ledger.lineage(work)
            row = _approval_row(lineage) if lineage else None
        elif work.definition in ('finance-schedules/v1', 'finance-ppe/v1'):
            from apps.workflows import factory_ppe, factory_schedules
            version = (factory_ppe if work.definition == 'finance-ppe/v1' else factory_schedules).schedule(work)
            row = ScheduleReview.objects.filter(work=version, verdict='approve').select_related('actor').order_by('-pk').first() if version else None
        else:
            row = None
    except (ValidationError, PermissionDenied, ValueError, KeyError, AttributeError, TypeError):
        row = None
    return (name(row.actor), row.created_at) if row else (None, None)


def _approval_row(lineage):
    return LedgerDecision.objects.filter(verification__lineage=lineage, verdict='approve').select_related('actor').order_by('-pk').first()


def approved_before(lineage):
    """(the approval, the month reading approved) for this source or the latest one before it that was approved; None for a month never
    approved. It still finds it after the check was started again more than once."""
    while lineage is not None:
        row = _approval_row(lineage)
        read = month_finished.reviewed(lineage) if row else None
        if read:
            return row, read
        lineage = lineage.predecessor
    return None


def day(at):
    at = timezone.localtime(at)
    return f'{at.day} {at:%b %Y}'


def again(actor, work):
    """Whether the month's ledger check has newer books to be checked against, and who can start it; None when nothing needs it.

    One answer for the monthly page, the Ledger page and the start itself. It must not use _row: the work page asks this from inside
    the presentation that _row reads. Names and amounts are not in it (the accounts that differ are counted only)."""
    from apps.workflows import factory_ledger
    from . import ledger as checks
    if work.definition != 'finance-ledger/v1' or work.cancel_requested or work.status in ('cancelled', 'followup_needed'):
        return None
    try:
        factory_ledger.source(work, actor, False)
        lineage, read = factory_ledger.month_reading_of(work)
    except (ValidationError, PermissionDenied):
        return None
    if read is None:
        return None
    latest = month_finished.changed_since(read)
    changed, sent_back, too_old = latest is not None, False, False
    if not changed:
        # the same figures: only a check that can no longer be confirmed or approved on its own reading starts over from a newer one
        try:
            _, rules = checks.config(work.case, checks.RULES)
        except (ValidationError, PermissionDenied):
            return None
        stale = lambda row: (timezone.now() - row.created_at).total_seconds() > rules['max_age_seconds']
        check = lineage.checks.order_by('-pk').first()
        # a sent-back reading is never accepted again, however fresh it is
        sent_back = bool(check) and check.decisions.order_by('-pk').values_list('verdict', flat=True).first() == 'reject'
        if not sent_back and (not stale(read) or factory_ledger.approval_stands(work, actor)):
            return None
        latest = month_finished.newer(read)
        too_old = latest is not None and stale(latest)
    case, period = work.case, read.period
    month, start, why, reread = month_books.month_label(period), None, None, False
    mine = work_for(case, period, 'ledger')
    elsewhere = mine is None or mine.pk != work.pk
    if elsewhere:
        why = f'The monthly reports page holds another ledger check for {month}.'
    elif not (may_start(actor, LINE['ledger']) and finance_lead_membership(actor, case)):
        why = 'The Finance Lead checks the new figures.' if changed else 'The Finance Lead checks this month again.'
    elif not changed and (latest is None or too_old):
        seen = f'The books were last read on {day(latest.created_at)}. ' if too_old else ''
        why, reread = f'{seen}Read the books again from the monthly reports page.', True
    else:
        try:
            found = month_books.newest_to_check(actor, case, period)
        except ValidationError as exc:
            why, reread = exc.messages[0], True
        else:
            if found is None or found[1].pk <= read.pk or changed and month_finished.same(read.payload, found[1].payload):
                why, reread = 'Read the books again to check the new figures.', True
            else:
                start, latest = found, found[1]
    url = f'/finance/reports?case={case.pk}&period={period}' if reread or elsewhere else None   # wherever she is sent there
    approved = approved_before(lineage)
    after = latest or read
    accounts = len(month_finished.differences(month_finished.compared(approved[1]), month_finished.compared(after))['accounts']) if approved else 0
    heading = f'QuickBooks’ figures for {month} changed'
    if changed:
        words = (f'QuickBooks’ figures for {month} changed after this was approved.' if accounts
                 else f'QuickBooks’ figures for {month} changed after Chidi read them for this check.')
    else:
        ready = latest is not None and not too_old and not reread
        spent = latest is not None and not too_old and reread   # read before QuickBooks was connected again, for one
        heading = f'A newer reading of {month} is ready' if ready else f'{month} needs a new reading'
        old = 'This reading is older than the ledger rules allow'
        if sent_back:
            words = ('This check was sent back, and Chidi has a newer reading of the same figures.' if ready
                     else 'This check was sent back, and the newer reading is older than the ledger rules allow.' if too_old
                     else 'This check was sent back, and the newer reading can’t be used.' if spent
                     else 'This check was sent back, and there is no newer reading yet.')
        else:
            words = (f'{old}, and Chidi has a newer one.' if ready
                     else f'Both readings of {month} are older than the ledger rules allow.' if too_old
                     else f'{old}, and the newer one can’t be used.' if spent
                     else f'{old}, and there is no newer one.')
    return {'month': month, 'period': period, 'approved': bool(accounts), 'approved_by': name(approved[0].actor) if accounts else None,
            'approved_at': approved[0].created_at if accounts else None, 'read_at': (approved[1] if accounts else read).created_at,
            'new_read_at': latest and latest.created_at, 'count': accounts or None, 'changed': changed, 'can_start': start is not None,
            'why': why, 'monthly_url': url, 'heading': heading, 'words': words, 'reread': reread, 'start': start,
            'before': approved[1] if accounts else None, 'after': after}


def _again(item, work, found):
    """The ledger card when the month has newer books to be checked."""
    label = 'Check the new figures' if found['changed'] else 'Check the newest reading'
    text = f'{found["words"]} {label}.' if found['changed'] or found['can_start'] else found['words']
    if found['count'] and found['new_read_at']:
        n = found['count']
        differ = f'{n} account{"s are" if n != 1 else " is"} different'
        # the same figures as the check sent back still differ from the month approved before it, so say which is meant
        text += (f' Read on {day(found["read_at"])} and again on {day(found["new_read_at"])}: {differ}.' if found['changed']
                 else f' {differ} from the month approved on {day(found["approved_at"])}.')
    if found['count'] or not found['changed']:
        item['also'] = {'label': 'See what changed' if found['count'] else 'Open the check', 'url': f'/work/{work.pk}'}
    _set(item, 'attention', text=text)
    # this card is on the monthly page, where "Read the books again" is
    why = found['why'] and found['why'].replace('Read the books again from the monthly reports page.', 'Press Read the books again above.')
    item['action'] = _action('start', label, **({} if found['can_start'] else {'enabled': False, 'why': why}))
    return item


def _verified_at(work):
    from apps.core.factory_api.work import verification_events
    return verification_events().filter(activity__work=work).values_list('created_at', flat=True).first() or work.updated_at


def _published(work):
    """Payroll: who published the staff totals and when. No rows, no amounts."""
    from apps.workflows import factory_payroll
    try:
        row = factory_payroll.publication(work)
    except (ValidationError, PermissionDenied, ValueError, KeyError, TypeError, AttributeError):
        row = None
    return (name(row.actor), row.created_at) if row else (None, None)


def _station(work, row):
    from apps.core.factory_api.work import line_station
    try:
        return line_station(work, row)
    except (ValidationError, PermissionDenied, ReadLimit):
        return None


def _row(actor, work):
    from apps.workflows import factory_views
    visible = factory_views.visible(actor, work_id=work.pk).first()
    if visible is None:
        return None, None
    try:
        if visible.status == 'verified':
            # List rows deliberately suppress later changes to verified work.
            return visible, factory_views.presentation(actor, visible, queue=True)
        return visible, factory_views.listed_presentation(actor, visible)
    except (ValidationError, PermissionDenied, ReadLimit):
        return visible, {'state': '', 'needs_me': False, 'owner': '', 'tasks': [], 'readiness_changed': True}


def _in_review(station):
    """The line is at one of its review stations (every Finance line names them 'Review ...'); a person's own station is not a review."""
    return bool(station) and station['name'].lower().startswith('review')


def _item(key, kind):
    return {'key': key, 'kind': kind, 'title': TITLES[key], 'state': 'not_started', 'state_label': LABELS['not_started'], 'tone': STATES['not_started'],
            'text': '', 'work_id': None, 'station': None, 'finished': None, 'ask': None, 'needs': None, 'review': None, 'progress': None,
            'why': None, 'action': None, 'holds': [], 'start': None, 'edition': None, 'reading': None, 'register': None, 'also': None,
            'missing': [], 'from_books': [], 'pin': None}


def _set(item, state, label=None, text=None):
    item.update(state=state, state_label=label or LABELS[state], tone=STATES[state])
    if text is not None:
        item['text'] = text


def _action(kind, label, *, url=None, enabled=True, why=None, report=None):
    return {'kind': kind, 'label': label, 'url': url, 'enabled': enabled, 'why': why, 'report': report}


def _stamp(at):
    return timezone.localtime(at).strftime('%d %b %H:%M').lstrip('0')


def _through(value):
    """A record's last day ('2026-11-30') the way people read it: 30 Nov 2026."""
    return datetime.strptime(value, '%Y-%m-%d').strftime('%d %b %Y').lstrip('0')


def _team(actor, case, preparer):
    """Finance people other than the preparer: who can review (the line's own independence rule: never the person who prepared).
    The current Finance Lead's review of her own work (19 Dec 2026) comes from the line itself, through `needs_me`."""
    return [u for u in people(case, 'finance-lead') if u.pk != getattr(preparer, 'pk', None)]


def _needs_redraft(actor, work, period):
    from apps.workflows import factory_forecast
    if work.cancel_requested or work.status in ('cancelled', 'followup_needed'):
        return False
    try:
        scenario, selection = factory_forecast.source(work, actor, False)
    except (PermissionDenied, ValidationError):
        return False
    return (selection['audience'] == 'internal' and scenario.reference == month_forecast.reference(period)
            and month_forecast.opening_changed(scenario))


def _held(work):
    from apps.workflows import factory_schedules
    return factory_schedules.held_count(work)


def _ledger_stage(row):
    return ((row.get('ledger') or {}).get('native') or {}).get('stage')


def _work_item(actor, case, period, key, item, work):
    if key == 'payroll':
        return _payroll_item(actor, case, period, item, work)
    visible, row = _row(actor, work)
    item['work_id'] = work.pk
    if visible is None:
        _set(item, 'in_progress', text='This work is held by people with access to it.')
        return item
    item['station'] = _station(work, row)
    prepared = name(work.actor)
    if key == 'schedules' and _schedules_now(actor, work, row, item):
        return item
    if key == 'forecast' and _needs_redraft(actor, work, period):
        _set(item, 'attention', text='The books changed. Prepare a fresh draft and review the previous adjustments again.')
        item['action'] = _action('start', 'Redraft from corrected books', **(
            {} if may_start(actor, LINE[key]) else {'enabled': False, 'why': NOT_YOURS}))
    elif work.status == 'verified' and not row.get('readiness_changed'):
        by, at = _reviewed(work)
        at = at or _verified_at(work)
        item['finished'] = {'by': by, 'prepared_by': prepared, 'at': at}
        _set(item, 'ready', text=(f'Reviewed by {by}, {_stamp(at)}. Prepared by {prepared}.' if by else f'Verified {_stamp(at)}. Prepared by {prepared}.'))
        item['action'] = _action('open', OPEN_WORDS.get(key, 'Open'), url=f'/work/{work.pk}')
    elif key == 'ledger' and (found := again(actor, work)):
        _again(item, work, found)
    elif work.status == 'verified':
        _set(item, 'attention', text='The records changed after verification. Check the updated sources.')
        item['action'] = _action('open', 'Open', url=f'/work/{work.pk}')
    elif work.status == 'cancelled':
        _set(item, 'stopped', text='This work was stopped.')
        item['action'] = _action('open', 'Open', url=f'/work/{work.pk}')
    elif key == 'forecast':
        _forecast_item(actor, case, item, work, row, prepared)
    elif _in_review(item['station']):
        _review_item(actor, case, key, item, work, row, prepared)
    elif key == 'ledger' and _ledger_stage(row) == 'capture':
        stopped = row['ledger'].get('stalled') or work.status in HOLDS
        _set(item, 'attention' if stopped else 'in_progress',   # Chidi's turn, not the reader's
             text=_next_words(actor, work, row, 'Chidi is reading the books.'))
        item['action'] = _action('open', 'Open', url=f'/work/{work.pk}')
    elif row.get('needs_me'):
        _set(item, 'needs_you', text=plain(row.get('next_action') or row.get('state') or ''))
        item['action'] = _action('open', 'Open', url=f'/work/{work.pk}')
    elif work.status in HOLDS:
        _set(item, 'attention', text=plain(row.get('next_action') or row.get('state') or ''))
        item['action'] = _action('open', 'Open', url=f'/work/{work.pk}')
    elif key == 'schedules' and (held := _held(work)):
        _set(item, 'attention', text=f'Held for {held} reason{"" if held == 1 else "s"}. Open it to see what each one needs.')
        item['action'] = _action('open', 'Open', url=f'/work/{work.pk}')
    else:
        _set(item, 'in_progress', text='Chidi has read the books. Waiting for the Finance Lead to check them.'
             if key == 'ledger' and _ledger_stage(row) == 'observation' else plain(row.get('state') or 'Chidi is working on it.'))
        item['action'] = _action('open', 'Open', url=f'/work/{work.pk}')
    if key == 'forecast' and work.status == 'verified':
        _say_provisional(actor, work, item)
    return item


def _schedules_now(actor, work, row, item):
    """A returned or withdrawn schedule says so; an income schedule whose next step is the app's own says that, never "Needs you"."""
    from apps.workflows import factory_schedules
    from apps.workflows.factory_execution import can_control
    state, review = factory_schedules.now(work, actor)
    income = (work.request or {}).get('kind') == 'income'
    if state is None or (state in ('working', 'stopped') and not income):
        return False
    words = factory_schedules.now_words(state, review) or _next_words(actor, work, row, 'Chidi is working on it.')
    _set(item, 'in_progress' if state == 'working' else 'needs_you' if state == 'stopped' and can_control(actor, work) else 'attention',
         text=words)
    item['action'] = _action('open', 'Open', url=f'/work/{work.pk}')
    return True


def _approval(actor, work):
    """(calculation, its review) while the forecast's approval stands, else None."""
    from apps.workflows import factory_forecast
    from . import forecast
    try:
        run = factory_forecast.calculation(work, actor)
        if run is None or not forecast.approval_stands(run):
            return None
        return run, forecast.latest_review(run)
    except (ValidationError, PermissionDenied):
        return None


def _next_words(actor, work, row, unread='Open the forecast to see where it is.'):
    """The line's own plain sentence for what happens now. The factory's status text is never shown on the card."""
    from apps.workflows import line_stations
    try:
        walked = line_stations.progress(work, row)
        return line_stations.next_step(work, row, walked[1], [], actor)['text']
    except (ValidationError, PermissionDenied, ReadLimit):
        return unread


def _forecast_item(actor, case, item, work, row, prepared):
    """The cash forecast's card while its line is open: approved, waiting on a person, held, or being worked on."""
    stopped = work.status == 'followup_needed'
    approval = None if stopped else _approval(actor, work)
    if approval:
        _approved_item(actor, item, work, row, *approval)
        return
    # A forecast that can't be worked out waits for nobody's review: the card says why, as the work page does.
    status = (row.get('forecast') or {}).get('status') or {}
    # Only at the review itself: while an earlier station is still the person's to do, the card asks for that.
    held = status.get('approval_held') if _in_review(item['station']) else None
    back = _in_review(item['station']) and not (status.get('not_worked_out') or held) and _returned(actor, work)
    if back:
        from apps.workflows import finance_line_records
        mine = finance_line_records.may_record(actor, work, 'inputs')
        _set(item, 'needs_you' if mine else 'in_progress', back.split(' ', 1)[0], back)
        item['action'] = _action('open', 'Open', url=f'/work/{work.pk}')
        return
    if _in_review(item['station']) and not (status.get('not_worked_out') or held):
        _review_item(actor, case, 'forecast', item, work, row, prepared)
        return
    elsewhere = held or status.get('not_worked_out') and not status.get('fix_in_figures')
    state = 'attention' if elsewhere else 'needs_you' if row.get('needs_me') else 'attention' if work.status in HOLDS else 'in_progress'
    _set(item, state, text=_next_words(actor, work, row))
    item['action'] = _action('open', 'Open', url=f'/work/{work.pk}')


def _returned(actor, work):
    from apps.workflows import factory_forecast
    try:
        return factory_forecast.returned_words(work, actor)
    except (ValidationError, PermissionDenied):
        return None


def _approved_item(actor, item, work, row, run, review):
    """An approved forecast reads as approved (decision 4), with who approved it and what, if anything, still waits. It is not 'ready':
    that counts as a finished report, which it is only once verified."""
    from apps.workflows import factory_forecast
    from . import forecast_gaps
    by = name(review.actor)
    provisional_approval, not_in = forecast_gaps.signed(run)
    words = f'Approved{" as provisional" if provisional_approval else ""} by {by}, {_stamp(review.created_at)}.'
    if provisional_approval:
        words += ' Not in yet: ' + '; '.join(i['what'] for i in not_in) + '.'
    held = work.status in HOLDS  # stopped on the way out, or a send nobody can yet say arrived
    waits = None
    if not row.get('needs_me') and work.status != 'waiting_effect':
        try:
            waits = factory_forecast.internal_waits(work, factory_forecast.source(work, actor, False)[1])
        except (ValidationError, PermissionDenied):
            pass
    words += ' ' + (waits or (_next_words(actor, work, row) if row.get('needs_me') or held else 'It has not been sent yet.'))
    if row.get('needs_me') or held:
        _set(item, 'needs_you' if row.get('needs_me') else 'attention', text=words)
    else:
        _set(item, 'in_progress', 'Provisional' if provisional_approval else 'Approved', words)
        item['tone'] = 'warning' if provisional_approval else 'positive'
    item['action'] = _action('open', 'Open', url=f'/work/{work.pk}')


def _say_provisional(actor, work, item):
    """A forecast approved with gaps says so on its card, and what is not in (design engineer, 24 Dec 2026)."""
    from apps.workflows import factory_forecast
    from . import forecast, forecast_gaps
    try:
        run = factory_forecast.calculation(work, actor)
        if run is None or not forecast.approval_stands(run):
            return
    except (ValidationError, PermissionDenied):
        return
    provisional_approval, not_in = forecast_gaps.signed(run)
    if provisional_approval:
        item['state_label'] = 'Provisional'
        item['text'] = 'Approved as provisional. Not in yet: ' + '; '.join(i['what'] for i in not_in) + '. ' + item['text']


def _review_item(actor, case, key, item, work, row, prepared):
    """Reviewer independence: the reviewer is named; the preparer cannot review their own work."""
    team = _team(actor, case, work.actor)
    owners = [n for n in (row.get('owner') or '').split(', ') if n and n != 'Unassigned']
    reviewers = owners or [name(u) for u in team]
    mine = work.actor_id == actor.pk
    # 19 Dec 2026: the current Finance Lead may review her own work where the line offers her the review.
    own = mine and bool(row.get('needs_me')) and finance_lead_membership(actor, case) is not None
    station = item['station']
    review = {'preparer': prepared, 'prepared_at': work.created_at, 'you_prepared': mine, 'reviewers': reviewers, 'can_review': False,
              'message': '', 'reviewer_names': [name(u) for u in team]}
    item['review'] = review
    where = f'Opens {AREA.get(key, TITLES[key])}' + (f', station {station["index"]} of {station["count"]}, {station["name"]}' if station else '')
    unnamed = REVIEW_RULES.get(key)
    if unnamed and reviewers_rules.missing(case, unnamed):
        review['message'] = 'No one is named to review this yet. ' + reviewers_rules.ASK
        _set(item, 'attention', 'No reviewer set', review['message'])
        item['action'] = _action('setup', 'Setup → Finance rules', url=reviewers_rules.URL)
    elif mine and not own:
        review['message'] = (f'You prepared this on {work.created_at.strftime("%d %b").lstrip("0")}, so you can’t review it.'
                             + (f' {", ".join(reviewers)} can review it.' if reviewers else ''))
        _set(item, 'with_other', f'With {reviewers[0]}' if reviewers else 'Needs a reviewer', f'Prepared by {prepared}. Needs the review of someone else.')
        if team:
            first = team[0]
            item['action'] = _action('remind', f'Remind {first_name(first)}')
        else:
            review['message'] = ('No one else on the Finance team can review this. You prepared it, and you are the only Finance member, '
                                 'so nobody else can check it. Invite a Finance member in Setup → Your team.')
            _set(item, 'attention', 'Needs a second person')
            item['action'] = _action('setup', 'Setup → Your team', url=SETUP_TEAM)
    elif row.get('needs_me'):
        review['can_review'] = True
        _set(item, 'ready_to_review', text=f'Prepared by {prepared}')
        review['message'] = (('You prepared this. As Finance Lead you can also approve it. ' if own else '')
                             + f'Records {name(actor)} and the time. {where}. Approve or return with a reason.')
        item['action'] = _action('review', f'Review the {TITLES[key].lower()}', url=f'/work/{work.pk}')
    else:
        _set(item, 'with_other', f'With {reviewers[0]}' if reviewers else 'With a reviewer', f'Prepared by {prepared}')
        item['action'] = _action('open', 'Open', url=f'/work/{work.pk}')


def _payroll_item(actor, case, period, item, work):
    """Finance sees whether payroll is done and who published it; never rows, amounts or the work page itself."""
    if work is not None and work.status == 'verified':
        by, at = _published(work)
        at = at or work.updated_at
        item['finished'] = {'by': by, 'prepared_by': name(work.actor), 'at': at}
        _set(item, 'ready', text=f'Published by {by or "HR"}, {_stamp(at)}.')
        return item
    _set(item, 'waiting_hr', text=('HR has started payroll for this month. It is not published yet.' if work is not None
                                   else 'HR starts this from Start work. Not started yet.'))
    item['ask'] = {**_ask(case), 'asked': _asked(case, period, 'payroll')}
    item['action'] = _action('remind', 'Remind HR')
    item['why'] = WHY['payroll']
    return item


def _ask(case):
    hr = people(case, 'hr')
    return {'name': name(hr[0]), 'role': 'HR', 'also': [name(u) for u in hr[1:]]} if hr else {'name': None, 'role': 'HR', 'also': []}


def _asked(case, period, key):
    row = Audit.objects.filter(case=case, action=REMINDER, data__period=period, data__input=key).select_related('actor').order_by('-pk').first()
    return {'by': name(row.actor), 'at': row.created_at} if row else None


def input_item(actor, case, period, key):
    item = _item(key, 'input')
    work = work_for(case, period, key)
    if work is not None:
        item = _work_item(actor, case, period, key, item, work)
        if key == 'ppe' and finance_lead_membership(actor, case) is not None:
            # work started from a register finishes as before; the schedule from the books is still there beside it
            item['also'] = {'label': 'Schedule from QuickBooks', 'url': _assets_url(case, period)}
        return item
    if key == 'payroll':
        return _payroll_item(actor, case, period, item, None)
    if key == 'ppe':
        return _assets(actor, case, period, item)
    return _unstarted(actor, case, period, key, item)


def _assets_url(case, period):
    return f'/finance/reports/assets?case={case.pk}&period={period}'


def _assets(actor, case, period, item):
    """The fixed asset schedule comes from the books (24 Dec 2026). The asset register is offered under it and never asked for."""
    lead = finance_lead_membership(actor, case) is not None
    url = _assets_url(case, period)
    item['why'] = WHY['ppe']
    done = asset_books.reviewed(case, period)
    if done:
        record, changed, at = done
        if changed:
            what = 'The account list' if asset_books.list_changed(case, period) else 'The books'
            _set(item, 'attention', text=f'{what} changed after {record["reviewed_by"]} reviewed it. Check it again.')
        else:
            _set(item, 'ready', text=f'Reviewed by {record["reviewed_by"]}, {_stamp(at)}. From the books, through {_through(record["through"])}.')
            item['finished'] = {'by': record['reviewed_by'], 'prepared_by': 'Chidi', 'at': at}
        item['action'] = _action('open', 'Open the schedule', url=url) if lead else None
    elif not lead:
        _set(item, 'not_started', text='The Finance Lead prepares this from the books.')
    else:
        cfg, read = asset_books.usable_read(actor, case, period)
        if read is None:
            _set(item, 'not_started', text=f'Chidi works this out from the books, once {month_label(period)} has a complete read from {PROVIDER}.')
        else:
            waiting = sum(not row['confirmed'] for row in asset_books.accounts(read, asset_books.confirmed(case, cfg), report_ledger.layout_for(case, cfg)))
            if waiting:
                _set(item, 'ready_to_start', text=f'Chidi can prepare it from the books read {_stamp(read.created_at)}. '
                     f'Check {waiting} account{"s" if waiting != 1 else ""} first.')
                item['action'] = _action('open', 'Prepare the schedule', url=url)
            else:
                _set(item, 'ready_to_review', text=f'Chidi prepared it from the books read {_stamp(read.created_at)}.')
                item['action'] = _action('open', 'Review the schedule', url=url)
    item['register'] = _register_offer(actor, case, period)
    if item['register'] and item['register']['source']:
        # what Chidi read from an added register file, unread rows included, before anyone checks it asset by asset
        register = ScheduleWork.objects.filter(pk=int(item['register']['source'][1:]), kind='ppe_register').first()
        item['reading'] = register_file.reading_for(register) if register else None
    return item


def _register_offer(actor, case, period):
    """The optional asset register: add one, or start the asset-by-asset check from the one already added."""
    if not may_start(actor, LINE['ppe']):
        return None
    found = candidates(case, period, 'ppe')
    single = found[0] if len(found) == 1 else None
    choices = []
    if len(found) > 1:
        registers = ScheduleWork.objects.filter(case=case, kind='ppe_register',
                                                pk__in=[row['inputs']['register_id'] for row in found]).select_related('evidence')
        readings = register_file.readings_for(case, registers)
        for row in found:
            choice = {k: v for k, v in row.items() if k != 'inputs'}
            choices.append(dict(choice, reading=readings.get(row['inputs']['register_id'])))
    return {'accept': ACCEPT['ppe'], 'added': single['title'] if single else None, 'source': single['ref'] if single else None,
            'choices': choices}


def _needing(case, item, need):
    """What the item still needs: a choice to make, a file to add here, a rule to set in Setup, or (where the line takes no file) where to
    add it."""
    item['needs'] = need
    if need['choices']:
        item['action'] = _action('pick', 'Choose the source', url=f"#mh-needs-{item['key']}")
    elif need['upload']:
        item['action'] = _action('upload', need['upload']['label'], url=f"#mh-needs-{item['key']}")
    elif need['where']:
        item['action'] = _action('where', 'Set it in Setup › Finance rules', url=need['where']['url'])
    else:
        need['where'] = {'label': 'Open the Finance workspace', 'url': f'/projects/{case.pk}'}
        item['action'] = _action('where', 'Add it in the Finance workspace', url=f'/projects/{case.pk}')


# 18 Dec 2026 (design engineer): "What happens next" names people, not station roles. A station a reviewer holds names the one other
# Finance person who can review it (the preparer never reviews their own work), else says so plainly; a station a preparer holds names the
# one Finance person, else the team. Automatic stations say so. "BU" and "PPE" are never shown.
SCREEN_WORDS = ((re.compile(r'\bBU\b'), 'business unit'), (re.compile(r'\bPPE\b'), 'fixed assets'))


def plain(text):
    for pattern, words in SCREEN_WORDS:
        text = pattern.sub(words, text)
    return text


def doer(actor, case, station):
    role = station.role
    if station.kind == line_stations.AUTO or role == 'the factory':
        return 'Automatic'
    if not role.startswith('the '):
        return plain(role)   # an agent's own name
    team = people(case, 'finance-lead')
    if 'reviewer' in role:
        others = [u for u in team if u.pk != actor.pk]
        if len(others) == 1:
            return f'{name(others[0])} (not you)'
        return 'You, or another Finance person'
    if len(team) == 1:
        return 'You' if team[0].pk == actor.pk else name(team[0])
    return 'You or another Finance team member'


def stations_for(actor, case, stations):
    if not stations:
        return []
    return [{'label': plain(s.label), 'role': doer(actor, case, s), 'status': 'current' if n == 0 else 'todo'} for n, s in enumerate(stations[0])]


NOT_YOURS = 'Your role does not start this. Ask your Lead if you need it.'


def _unstarted(actor, case, period, key, item):
    inputs, need = source_for(case, period, key)
    stations = line_stations.LINES.get(LINE[key])
    if key == 'schedules' and (inputs is None or inputs.get('kind') == 'income'):
        # the hub makes the income detail from the books; only a supplied inventory opens the inventory line's six stations
        stations = (line_stations.INCOME_STATIONS,)
    item['why'] = WHY.get(key)
    permitted = may_start(actor, LINE[key])
    first = stations[0][0] if stations else None
    where = f'Opens {AREA.get(key, TITLES[key])}' + (f', station 1 of {len(stations[0])}, {plain(first.label)}' if first else '')
    if inputs is None:
        if need['upload'] and not structured(actor, case, key):
            need['upload'] = None
        offered = None if need['choices'] else month_books.offer(actor, case, period, key)
        if offered and offered['ready']:
            return _from_books(item, key, offered['read'], where, permitted)
        if offered is None and key in month_books.KEYS and not need['choices'] and not need['upload']:
            shown = books(actor, case, period)
            if shown:   # connected, with no read that serves: the page's own "Read the books" comes first, so nothing is asked for here
                label = month_label(period)
                _set(item, 'not_started', text=f'Read the books for {label} first. Chidi prepares this from them.' if shown['state'] == 'none'
                     else f'Chidi needs a new read of the books for {label}. Read them again first.')
                return item
        _set(item, 'not_started', text=need['text'])
        if offered:
            # Chidi has the books but a rule PSL sets is missing: say which and link straight to where it is set.
            need['text'] = (f'Chidi has read the books for {month_label(period)}, but cannot make {UPLOADS[key]} from them until '
                            'these are set.')
            link = offered['where'] or month_books.SETUP
            need['items'] = [{'state': 'confirm', 'title': title, 'text': text, 'url': link} for title, text in offered['items']] + need['items']
            need['where'] = {'label': 'Open Setup › Finance rules', 'url': link}
            item['text'] = need['text']
        need['stations'] = stations_for(actor, case, stations)
        _needing(case, item, need)
        return item
    if key == 'schedules' and inputs.get('kind') == 'income':
        run = FinanceRun.objects.select_related('source').get(pk=inputs['parent_id'])
        if month_books.needs_confirming(actor, case, run):
            return _confirming(actor, case, period, item, run, stations)
    if key == 'ppe':
        register = ScheduleWork.objects.filter(pk=inputs['register_id']).first()
        item['reading'] = register_file.reading_for(register) if register else None
    item['start'] = {'where': where + '.'}
    _set(item, 'not_started', text='Chidi has what it needs to start.')
    if not permitted:
        item['action'] = _action('start', START_WORDS[key], enabled=False, why=NOT_YOURS)
    else:
        item['action'] = _action('start', START_WORDS[key])
    return item


def _from_books(item, key, read, where, permitted):
    """The books are read and PSL's rules name what Chidi needs: the line starts from Chidi's record of the read."""
    checked = _stamp(read.created_at)
    if key == 'ledger':
        _set(item, 'not_started', text=f'Chidi read the books from {PROVIDER} ({checked}). Starting makes the ledger reading from them.')
        item['start'] = {'where': where + '.'}
        item['action'] = _action('start', START_WORDS[key], **({} if permitted else {'enabled': False, 'why': NOT_YOURS}))
    else:
        _set(item, 'not_started', text=(f'Chidi read the books from {PROVIDER} ({checked}). Chidi drafts the account mapping and the income '
                                        'detail from them, then Finance confirms the mapping.'))
        item['action'] = _action('prepare', PREPARE_WORDS[key], **({} if permitted else {'enabled': False, 'why': NOT_YOURS}))
    return item


def _confirming(actor, case, period, item, run, stations):
    """The mapping Chidi drafted waits for Finance to confirm it (the mapping service's source review) before the schedules start."""
    rows, total = month_books.unmapped(run)
    say = month_books.account_words(actor, run)
    label = month_label(period)
    first = month_books.unconfirmed(case, run)
    need = _need(f'Confirm the account mapping for {label}',
                 ((again + ' Check the mapping first.') if (again := month_books.why_again(case, run)) else
                  f'Chidi drafted the account mapping for {label} from the {PROVIDER} trial balance. Check it, then confirm it so the schedules can start.'
                  if first else f'The review of the account maps is not recorded for {label}. Check the mapping, then confirm it so the schedules can start.')
                 + (f' {total} account{"s are" if total != 1 else " is"} not mapped; they stay unmapped until Finance confirms them.' if total else ''),
                 [{'state': 'finance', 'title': say(r['account']), 'text': 'Not mapped. Finance to confirm.'} for r in rows])
    need['stations'] = stations_for(actor, case, stations)
    need['mapping'] = month_books.mapping_view(actor, run)
    item['needs'] = need
    permitted = month_books.can_confirm(actor, case) and can(actor, case, 'finance.calculate')
    state = month_books.standing(actor, run) if permitted else 'open'
    if state != 'open':
        return _drawn_again(case, item, run, state)
    _set(item, 'needs_you' if permitted else 'attention', 'Confirm the mapping', need['text'])
    item['action'] = _action('confirm', CONFIRM_WORDS, url=f"#mh-needs-{item['key']}", **({} if permitted else {
        'enabled': False, 'why': 'Only the Finance Lead or a Finance reviewer named in the Finance rules confirms the mapping.'}))
    return item


def _drawn_again(case, item, run, state):
    """The drafted mapping can no longer be read: offer to draw it again, or say what stops that. There is no mapping panel until then."""
    item['needs'] = None
    if state == 'redraw':
        _set(item, 'needs_you', 'Mapping changed',
             'A finance rule changed the account mapping after it was drawn. Draw it again, then check it before you confirm it.')
        item['action'] = _action('redraw', 'Draw the mapping again')
    else:
        why, where = month_books.not_drawn(case, run)
        _set(item, 'attention', 'Mapping on hold', why)
        # the other place is this very page, which the words already name
        item['action'] = _action('where', where['label'], url=where['url']) if where['url'].startswith(month_books.SETUP) else None
    return item


def ledger_checked(actor, case, period, read):
    """The month's check is approved and still finished, and this read is the approved one or holds the same figures (24 Dec 2026)."""
    from apps.workflows import factory_ledger
    work = work_for(case, period, 'ledger')
    if not work or work.status != 'verified':
        return False
    def _stands():   # the accounts and the Business-unit report both ask; the whole ledger check is worked out once
        try:
            return not factory_ledger.projection(actor, work)['readiness_changed']
        except (PermissionDenied, ValidationError, ReadLimit):
            return False
    if not observed_value(('month-hub.ledger-stands', actor.pk, work.pk, subject_scope()), _stands):
        return False
    return read.period == period and month_finished.covers(read)


def _missing_now(case, period, key, found):
    """What a draft made now would list as not in."""
    batches = report_inputs.current(case, period)
    used = found['used'] + found['totals'] if found else []
    filled, reasons = (found['filled'], dict(found['left'])) if found else ([], {})
    keys = {s for s in ('sales', 'pay', 'cash', 'budget') if key == 'accounts' or s in ('sales', 'pay')}
    keys |= {'costs', 'position'} if key == 'accounts' else {'costs'}
    keys = {k for k in keys if (k not in batches or k in reasons) and not (k in ('costs', 'position') and k in filled)}
    # A supplied sales or payroll file that stops short of the year is listed on the draft, so it is said before the press too.
    year = [f'{period[:4]}-{m:02d}' for m in range(1, int(period[5:]) + 1)]
    for k in ('sales', 'pay'):
        absent = set(year) - {r['date'][:7] for r in batches[k].records} if k in batches else None
        if absent:
            keys.add(k)
            reasons[k] = ' '.join(filter(None, (
                f'Supply records or confirm no activity for {report_gaps.months_text(absent)}.', reasons.get(k))))
    if key == 'accounts':
        keys |= set(report_gaps.LINE_INPUTS) - set(report_gaps.lines_in(case, period))
    else:
        short = report_gaps.unit_gaps(case, period, found)
        keys |= set(short)
        reasons.update(short)
        if 'split' not in batches and not report_gaps.setup_split(case, [period]) and not any(report_gaps.year_rules(case, period)[0].values()):
            keys.add('split')   # with no account maps at all, no pool is known yet
    bank = 'books' if 'position' in filled else 'file' if 'position' in batches and 'position' not in reasons else None
    rows = report_gaps.missing_items(keys, used=used, bank=bank)
    for row in rows:
        if reasons.get(row['key']):
            row['instead'] += ' ' + reasons[row['key']]
    if key == 'units':
        from .report_models import ReportEdition
        accounts = ReportEdition.objects.filter(case=case, period=period, kind='accounts').order_by('-version').first()
        if not accounts or reports_status(accounts) != 'approved':
            rows.append(dict(key='accounts', what='Approved management accounts',
                             instead='Unit figures are taken straight from the books.', who='Finance'))
        elif provisional(accounts):
            rows.append(dict(key='accounts', what='Management accounts with nothing missing',
                             instead='They are approved as provisional. Unit figures are taken straight from the books.', who='Finance'))
    return rows


def _go_ahead(actor, case, period, key, item, ready):
    """No saved report yet: what it must have, what it goes ahead without, and the Finance Lead's one press."""
    lead = finance_lead_membership(actor, case) is not None
    found = report_gaps.plan(actor, case, period, key)
    held = [TITLES[k] for k in SETTING['needs'][key] if not ready[k]]
    if lead and found and not held and not ledger_checked(actor, case, period, found['read']):
        held.append('Ledger checks for the latest reading')
    # only the Finance Lead is told since when: the reading behind the approval is theirs to check
    changed = _reopened_words(case, period) if lead and held else None
    text = [f'the {t.lower()}' for t in held]
    if lead and not found:
        text.append(f'a complete read of {month_label(period)} from {PROVIDER}')
    if text:
        _set(item, 'waiting_inputs', text=changed if changed and len(text) == 1 else f'Needs {" and ".join(text)}.')
        item['holds'] = held
        item['progress'] = {'ready': len(SETTING['needs'][key]) - len(held), 'total': len(SETTING['needs'][key])}
        if lead and not found:
            current = report_ledger.inspect_current(actor, case, period, key)
            if current:
                item['action'] = _action('read', 'Read the books')
        return item
    item['missing'] = _missing_now(case, period, key, found)
    if not lead:
        _set(item, 'can_go_ahead', text='The Finance Lead prepares this from the books.')
        return item
    words, through = report_gaps.from_books(found)
    item['from_books'] = words
    item['pin'] = found['pin']
    notes = report_gaps.card_notes(case, period, found) if key == 'units' else []
    _set(item, 'can_go_ahead', text=' '.join([f'From the books, checked through {_through(through)}.', *notes]))
    item['action'] = _action('draft', 'Prepare the draft')
    return item


def _reopened_words(case, period):
    """What reopened an approved month: QuickBooks' figures, and since which reading. None when that is not why."""
    from apps.workflows import factory_ledger
    work = work_for(case, period, 'ledger')
    if not work or work.status != 'verified' or not month_finished.reopened(work):
        return None
    return report_gaps.figures_changed(period, month_finished.reviewed(factory_ledger.lineage(work)))


def _saved_report(actor, case, period, key, item, edition):
    """A saved version: its own state, what it lists as not in, and whether something it was waiting for has arrived."""
    status = reports_status(edition)
    view = read_edition(actor, edition)
    listed = edition.result.get('not_in', [])
    state, label = {'approved': ('ready', 'Approved'), 'submitted': ('has_gaps' if view['hold'] else 'ready_to_review', None),
                    'returned': ('needs_you', None), 'draft': ('draft', 'Draft, has gaps' if listed else None)}[status]
    words = f'Version {edition.version}, {status}.'
    if provisional(edition):
        label, words = 'Provisional', f'Version {edition.version}, approved as provisional.'
    if status == 'submitted' and view['hold']:
        words += ' ' + view['hold']
    words = ' '.join([words, *edition.result.get('month_notes', ())])
    _set(item, state, label, words)
    if provisional(edition):
        item['tone'] = 'warning'
    item['edition'] = edition.pk
    item['action'] = _action('report', OPEN_WORDS[key], report=edition.pk)
    # A version signed with gaps can be made again; one signed in full is left as signed until something it waited for arrives.
    stale = view['stale'] and (status in ('draft', 'returned') or provisional(edition))
    # The Finance Lead's list keeps the step that closes each gap for as long as it is true; the saved version is never changed.
    lead = finance_lead_membership(actor, case) is not None
    found = report_gaps.plan(actor, case, period, key) if (listed or stale) and lead else None
    arrived = report_gaps.arrived(case, edition, found, changed=view['stale'])
    reasons = dict(found['left']) if found else {}
    if found and key == 'units':
        reasons.update(report_gaps.unit_gaps(case, period, found))
    item['missing'] = [dict(m, instead=' '.join(filter(None, (m['instead'], reasons.get(m['key'])))))
                       for m in listed if m['key'] not in arrived]
    if not arrived and not stale:
        return item
    checked = bool(found and ledger_checked(actor, case, period, found['read']))
    names = ' and '.join(report_gaps.WORDS[k][0] for k in arrived)
    verb = 'are' if len(arrived) > 1 or set(arrived) & report_gaps.PLURAL else 'is'
    news, step = f'{names} {verb} in.' if arrived else '', ''
    if stale:   # what moved and what to do; an input that arrived is said by name unless QuickBooks' own figures moved
        why, step = report_gaps.behind(edition, checked=checked, lead=lead)
        if not arrived or why.startswith(('QuickBooks', 'The last read')):
            news = why
        else:
            step = ''
    if status == 'submitted':
        item['text'] = f'{words} {news} Return this version to make an updated one.'
        return item
    item['text'] = ' '.join(filter(None, (words, news, step)))
    if checked:
        item['from_books'] = report_gaps.from_books(found)[0]
        item['pin'] = found['pin']
        item['action'] = _action('draft', 'Make an updated version')
    return item


def _books_report(actor, case, period, key, ready, editions, preparations):
    """Management accounts and the Business-unit report: the saved report's own state wins, and nothing waiting hides the press."""
    item = _item(key, 'report')
    edition = editions.get(key)
    # the job itself, not the page's list: what the press asked for is private, and that list is not
    press = ReportPreparation.objects.filter(case=case, period=period, kind=key).first()
    running = press is not None and press.state in ('queued', 'running') and 'draft' in press.findings
    if edition is not None:
        item = _saved_report(actor, case, period, key, item, edition)
        if running:   # the saved version stays openable; there is no second press
            _set(item, 'in_progress', {'queued': 'Queued', 'running': 'Preparing'}[press.state],
                 f'Version {edition.version}, {"approved as provisional" if provisional(edition) else reports_status(edition)}. '
                 'Chidi is preparing an updated version.')
            item['action'] = _action('report', OPEN_WORDS[key], report=edition.pk)
            item.update(pin=None, from_books=[])
            return item
        return _after_press(actor, case, period, key, item, press, edition)
    job = next((p for p in preparations if p['kind'] == key), None)
    if job is not None and job['state'] in ('queued', 'running'):
        _set(item, 'in_progress', {'queued': 'Queued', 'running': 'Preparing'}[job['state']],
             'Chidi is preparing this from the available records.')
        item['action'] = _action('report', 'View progress', report=0)
        return item
    work = work_for(case, period, key)
    # a stuck or stopped station work never takes the report away
    if work is not None and work.status not in HOLDS | {'cancelled'}:
        return _work_item(actor, case, period, key, item, work)
    return _after_press(actor, case, period, key, _go_ahead(actor, case, period, key, item, ready), press)


def _after_press(actor, case, period, key, item, press, edition=None):
    """Why the last press made no draft, while the reading it ended on is still the latest; and no press while the other report's
    runs. That QuickBooks' figures changed is said from the stored readings (`_reopened_words`, `behind`), not from the job, except
    on an approved version, which has neither: there the job says it until the new figures are checked."""
    from .preparation import failed_press, presses
    lead = finance_lead_membership(actor, case) is not None
    said = failed_press(press) if lead else None
    if said and said['changed']:
        approved = edition is not None and reports_status(edition) == 'approved'
        # a provisional version made from the books says itself that it fell behind
        behind = approved and provisional(edition) and edition.result.get('ledger_sources')
        if not approved or behind or month_finished.covers(report_ledger.latest(case, period, key)):
            said = None
    # A refused correction kept what this card works out for itself: not said twice, and not after the checks are finished.
    if said and said.get('behind') and ((item['action'] or {}).get('kind') == 'draft'
                                        or said['reason'].removeprefix('No draft was made. ') in item['text']):
        said = None
    if said:
        item['text'] = f"{item['text']} {said['reason']}"
    action = item['action']
    if action and action['kind'] == 'draft':
        other = presses(case, period).exclude(kind=key).first()
        if other:
            item['action'] = _action('draft', action['label'], enabled=False, why=report_gaps.other_running(other.kind))
    return item


def report_item(actor, case, period, key, ready, editions, preparations):
    if key in report_gaps.KINDS:
        return _books_report(actor, case, period, key, ready, editions, preparations)
    item = _item(key, 'report')
    needs = SETTING['needs'][key]
    done = [k for k in needs if ready[k]]
    missing = [TITLES[k] for k in needs if not ready[k]]
    item['progress'] = {'ready': len(done), 'total': len(needs)} if needs else None
    work = work_for(case, period, key) if LINE.get(key) else None
    edition = editions.get(key)
    status = reports_status(edition) if edition else None
    job = next((p for p in preparations if p['kind'] == key), None)
    if work is not None:
        item = _work_item(actor, case, period, key, item, work)
        item['progress'] = {'ready': len(done), 'total': len(needs)} if needs else None
        return item
    if edition is not None:
        label = {'approved': ('ready', 'Approved'), 'submitted': ('ready_to_review', None), 'returned': ('needs_you', None), 'draft': ('draft', None)}[status]
        _set(item, label[0], label[1], f'Version {edition.version}, {status}.')
        item['edition'] = edition.pk
        item['action'] = _action('report', OPEN_WORDS[key], report=edition.pk)
        return item
    if job is not None:
        words = {'queued': 'Queued', 'running': 'Preparing', 'waiting': 'Waiting for records', 'failed': 'Needs attention'}[job['state']]
        # 18 Dec 2026: only a preparation that is queued or running is "preparing"; one that waits names what it waits for.
        text = {'queued': 'Chidi is preparing this from the available records.', 'running': 'Chidi is preparing this from the available records.',
                'waiting': f'Waiting for the {" and the ".join(m.lower() for m in missing)}.' if missing else WAITS_FOR.get(key, 'Waiting for the records Chidi asked for.'),
                'failed': 'Chidi stopped preparing this. Open it to see why.'}[job['state']]
        _set(item, 'attention' if job['state'] == 'failed' else 'in_progress', words, text)
        item['holds'] = missing
        item['action'] = _action('report', 'View progress', report=0)
        return item
    if missing:
        _set(item, 'waiting_inputs', text=f'Needs the {" and the ".join(m.lower() for m in missing)}.')
        item['holds'] = missing
        return item
    if key == 'receivables' or not LINE.get(key):
        _set(item, 'ready_to_start', text='Built from the books Chidi read.')
        item['action'] = _action('report', START_WORDS[key], report=0)
        return item
    inputs_for, need = source_for(case, period, key)
    if inputs_for is None and key == 'forecast' and not need['choices']:
        return _drafting(actor, case, period, item)
    if inputs_for is None:
        _set(item, 'ready_to_start' if key == 'forecast' else 'not_started', text=need['text'])
        _needing(case, item, need)
        return item
    _set(item, 'ready_to_start', text='All inputs are in.' if needs else 'Starts from the checked ledger balances.')
    if key == 'forecast':
        item['text'] = 'Starts from the checked ledger balances.'
    item['action'] = _action('start', START_WORDS[key], **({} if may_start(actor, LINE[key]) else
                             {'enabled': False, 'why': 'Your role does not start this. Ask your Lead if you need it.'}))
    return item


def _drafting(actor, case, period, item):
    """No supplied forecast: Chidi drafts one from the books it read. Without a usable read there is nothing to press."""
    offered = month_forecast.offer(actor, case, period)
    if offered is None:
        _set(item, 'not_started', text=f'Chidi starts this from the books for {month_label(period)}, once it has read them.')
    elif not offered['ready']:
        _set(item, 'not_started', text=offered['text'])
    else:
        _set(item, 'ready_to_start', text=offered['text'])
        item['action'] = _action('start', START_WORDS['forecast'], **({} if may_start(actor, LINE['forecast']) else
                                 {'enabled': False, 'why': NOT_YOURS}))
    return item


# --- the page -----------------------------------------------------------------------------------------------------------------------

def books(actor, case, period):
    """What Chidi read from QuickBooks for the month, from the reading the reports already share. None when books are not connected."""
    current = report_ledger.inspect_current(actor, case, period, 'accounts')
    if not current:
        return None
    _, tag, read = current
    if not read:
        return {'state': 'none', 'provider': PROVIDER, 'company': case.title, 'can_read': True,
                'message': f'Chidi has not read the books for {month_label(period)} yet.'}
    if not report_ledger.usable(read, tag):
        return {'state': 'failed', 'provider': PROVIDER, 'company': case.title, 'can_read': True,
                'message': report_ledger.ERRORS.get(read.payload.get('error'), report_ledger.ERRORS['unavailable'])}
    data = read.payload
    totals = data['counts']
    # A read past the age the rules allow no longer serves, so the page offers a new one; so does a ledger check waiting for one.
    work = work_for(case, period, 'ledger')
    waits = work is not None and (again(actor, work) or {}).get('reread')
    offer = {} if month_books.current(actor, case, period) and not waits else {'can_read': True}
    return {**offer, 'state': 'ready', 'provider': PROVIDER, 'company': case.title, 'message': '', 'checked_at': read.created_at, 'through': data['through'],
            'accounts': totals.get('trial'), 'entries': totals.get('JournalEntry'), 'complete': bool(data['complete'])}


def board(actor, case, period, editions, preparations):
    """The hub for the page: books, four inputs, four reports and what to say at the top."""
    inputs = {key: input_item(actor, case, period, key) for key in INPUTS}
    ready = {key: item['state'] == 'ready' for key, item in inputs.items()}
    reports = {}
    for key in ('accounts', 'units', 'receivables', 'forecast'):
        reports[key] = report_item(actor, case, period, key, ready, editions, preparations)
        ready[key] = reports[key]['state'] == 'ready'
    needs_you = [i for i in inputs.values() if i['state'] == 'needs_you']
    missing = [i for i in inputs.values() if i['needs']]
    review = next((r for r in reports.values() if r['review'] and r['review']['can_review']), None)
    if review:
        head = {'tone': 'danger', 'label': 'Your turn · review'}
    elif needs_you:
        head = {'tone': 'danger', 'label': f'{len(needs_you)} input{"s" if len(needs_you) > 1 else ""} need{"" if len(needs_you) > 1 else "s"} you'}
    elif missing:
        head = {'tone': 'danger', 'label': f'{len(missing)} input{"s" if len(missing) > 1 else ""} missing'}
    else:
        head = None
    count = lambda group: sum(i['state'] == 'ready' for i in group.values())
    return {'books': books(actor, case, period), 'headline': head, 'changes': changes(case, period, [*inputs.values(), *reports.values()]), 'inputs': list(inputs.values()), 'reports': list(reports.values()),
            'ready': {'inputs': count(inputs), 'reports': count(reports)}, 'setting': PROTOCOL}


# --- commands ---------------------------------------------------------------------------------------------------------------------

def _case(actor, case_id):
    return get_object_or_404(revenue.finance_cases(actor), pk=case_id)


def start(actor, case_id, period, key, chosen=None):
    """Open the line's work for the month: the existing one, or a new one started with the month's own source records."""
    from apps.core.factory_api import intake
    period_start(period)
    if key not in LINE or key in SELF_STARTED:
        raise ValidationError('This is not started from the monthly page.')
    line = LINE[key]
    case = _case(actor, case_id)
    existing = work_for(case, period, key)
    if existing is not None:
        if key == 'forecast' and _needs_redraft(actor, existing, period):
            from apps.workflows import factory_forecast, factory_progress
            require_line(actor, line)
            work = factory_forecast.redraft_month(actor, existing, period)
            factory_progress.take_over(actor, work.pk)
            return work, False
        # a verified month that cannot start says why; an open one just opens, and its page says why
        if key == 'ledger' and (found := again(actor, existing)) and (found['can_start'] or existing.status == 'verified'):
            return _check_again(actor, case, period, line, existing, found), False
        with transaction.atomic():
            _remember(actor, case, period, key, existing)
        return existing, False
    require_line(actor, line)
    if key == 'ledger' and chosen is None and not candidates(case, period, key):
        books = month_books.offer(actor, case, period, key)
        if books and books['ready']:
            month_books.prepare(actor, case, period, key)
    drafts = key == 'forecast' and chosen is None and not candidates(case, period, key)
    with transaction.atomic():
        work = _begin(actor, case, period, key, line, chosen, drafts)
    intake.progress_result(actor, work, True)
    return work, True


def _check_again(actor, case, period, line, work, found):
    """QuickBooks' figures changed, or the reading grew too old: the same line starts over from Chidi's newer reading. Earlier checks stay
    as history."""
    from apps.workflows import factory_ledger, factory_progress
    require_line(actor, line)
    if not found['can_start']:
        raise ValidationError(found['why'])
    try:
        prepared = month_books.prepare(actor, case, period, 'ledger', found['start'])
    except month_books.Held as held:
        raise ValidationError(' '.join(text for _, text in held.items)) from None
    case.refresh_from_db(fields=['revision'])
    work = factory_ledger.correct(actor, work.pk, work.revision, case.revision, prepared['ledger_source'].pk,
                                  factory_ledger.lineage(work).pk, f'{found["words"]} Checked again from a newer reading.', reopened=True)
    factory_progress.take_over(actor, work.pk)
    return work


def _begin(actor, case, period, key, line, chosen, drafts):
    from apps.core.factory_api import intake
    if drafts:
        inputs, need = month_forecast.selection_of(month_forecast.prepare(actor, case, period)), None
    else:
        inputs, need = source_for(case, period, key, chosen)
    if inputs is None:
        raise ValidationError(need['text'])
    if key == 'schedules' and inputs.get('kind') == 'income' and month_books.needs_confirming(actor, case, FinanceRun.objects.get(pk=inputs['parent_id'])):
        raise ValidationError('Confirm the account mapping first.')
    case = intake.start_projects(actor, line).filter(pk=case.pk).first()
    if case is None:
        raise PermissionDenied('You cannot start this in this workspace.')
    kwargs = dict(inputs)
    handle = f'month-hub:{key}:{period}'
    if line not in intake.NO_REFERENCE:
        kwargs['reference'] = intake.derived_reference(case, line, kwargs, handle)
    if line == 'finance-accounts/v1':
        kwargs['stations'] = True
    work = intake.STARTS[line][0](actor, case_id=case.pk, key=handle, expected=case.revision, **kwargs)
    _remember(actor, case, period, key, work)
    return work


def prepare(actor, case_id, period, key):
    """Chidi makes the line's records from the month's stored QuickBooks read (never a new read). What is missing is said plainly."""
    period_start(period)
    if key not in PREPARE_WORDS:
        raise ValidationError('Chidi does not prepare this from the books.')
    case = _case(actor, case_id)
    require_line(actor, LINE[key])
    try:
        month_books.prepare(actor, case, period, key)
    except month_books.Held as held:
        raise ValidationError(' '.join(text for _, text in held.items)) from None
    return [TITLES[key]]


def confirm(actor, case_id, period, key, reviewed):
    """Finance confirms the account mapping Chidi drafted, through the mapping service's source review."""
    period_start(period)
    if key != 'schedules':
        raise ValidationError('Only the account mapping is confirmed here.')
    case = _case(actor, case_id)
    month_books.redraw_if_changed(actor, case, period)
    return month_books.confirm(actor, case, period, reviewed)


def redraw(actor, case_id, period, key):
    """Draw the month's account mapping again where a finance rule now gives other rows. It confirms nothing; True when one was drawn."""
    period_start(period)
    if key != 'schedules':
        raise ValidationError('Only the account mapping is drawn again here.')
    case = _case(actor, case_id)
    if not month_books.can_confirm(actor, case):
        raise PermissionDenied
    return month_books.redraw_if_changed(actor, case, period) is not None


UPLOAD_LIMIT = 1_000_000


@transaction.atomic
def upload(actor, case_id, period, key, file):
    """Add the missing source record for the month right here, through the services the line already uses, and say which it is.

    The file is the line's own supplied record (strict JSON); it must name this month, so a file for another month is refused. The fixed
    asset register may also be an Excel, CSV or PDF file that Chidi reads into a draft register (apps/finance/register_file)."""
    from apps.core.services import add_evidence
    period_start(period)
    if key not in UPLOADS:
        raise ValidationError('This source is not added from the monthly page.')
    case = _case(actor, case_id)
    if not structured(actor, case, key):
        raise PermissionDenied('Chidi makes this from the books. Set the rules it needs in Setup › Finance rules.')
    if file.size > UPLOAD_LIMIT:
        raise ValidationError('Choose a file under 1 MB.')
    if key == 'ppe' and file.name.lower().endswith(register_file.FILES):
        return f'r{register_file.capture(actor, case, period, file, UPLOAD_LIMIT).pk}'
    if not file.name.lower().endswith('.json'):
        raise ValidationError('Choose the file as ' + ', '.join(ACCEPT[key]) + '.')
    try:
        text = file.read().decode('utf-8')
        body = json.loads(text)
    except (UnicodeDecodeError, ValueError):
        raise ValidationError('Choose the supplied file as UTF-8 JSON.') from None
    if not isinstance(body, dict):
        raise ValidationError('Choose the supplied file as UTF-8 JSON.')
    label = month_label(period)
    wrong = ValidationError(f'This file is not for {label}. Choose the file for that month.')
    source = f'hub-upload:{period}:{file.name[:60]}'
    if key == 'ledger':
        from apps.finance import ledger as native
        native.readable(actor, case)
        if str(body.get('accounting_period', ''))[:7] != period:
            raise wrong
        row = add_evidence(actor, case.pk, 'ledger_source', json.dumps(body, sort_keys=True), source, case.revision)
        return f'e{row.pk}'
    if key == 'ppe':
        from apps.finance import ppe
        if str(body.get('period_end', ''))[:7] != period:
            raise wrong
        row = add_evidence(actor, case.pk, 'ppe_register', json.dumps(body, sort_keys=True), source, case.revision)
        case.refresh_from_db(fields=['revision'])
        register = ppe.capture(actor, case.pk, f'asset-register-{period}', row.pk, case.revision)
        return f'r{register.pk}'
    if str(body.get('period', ''))[:7] != period:
        raise wrong
    row = add_evidence(actor, case.pk, 'income_detail', json.dumps(body, sort_keys=True), source, case.revision)
    return f'n{row.pk}'


def unread(actor, case_id, ref):
    """How many rows of an uploaded register file Chidi could not read (0 for any other record)."""
    if not ref.startswith('r'):
        return 0
    register = ScheduleWork.objects.filter(case=_case(actor, case_id), pk=int(ref[1:]), kind='ppe_register').first()
    reading = register_file.reading_for(register) if register else None
    return len(reading['unread']) if reading else 0


CHANGES = 5


def changes(case, period, items):
    """The last few things that happened for the month: who finished or started what, and who was reminded, newest first."""
    events = []
    for link in FinanceMonthWork.objects.filter(case=case, period=period).select_related('actor'):
        title = TITLES[link.input].lower()
        events.append({'who': _who(link.actor), 'what': f'started the {title}', 'at': link.created_at})
    for item in items:
        done = item['finished']
        if done and done['by']:
            events.append({'who': done['by'], 'what': f'reviewed the {item["title"].lower()}', 'at': done['at']})
        elif done:
            events.append({'who': done['prepared_by'] or 'Someone', 'what': f'finished the {item["title"].lower()}', 'at': done['at']})
    ledger = work_for(case, period, 'ledger')
    if ledger is not None:
        # the Business units step's two decisions (20 Dec 2026): the proposals sent for review and the totals approved
        words = {'units_proposal': lambda row: 'sent the unit proposals',
                 'units_review': lambda row: 'approved the unit totals' if row.payload.get('verdict') == 'approve' else 'sent the unit totals back'}
        for row in LedgerStationRecord.objects.filter(work=ledger, station__in=list(words)).select_related('actor'):
            events.append({'who': _who(row.actor), 'what': words[row.station](row), 'at': row.created_at})
    for audit in Audit.objects.filter(case=case, action=REMINDER, data__period=period).select_related('actor').order_by('-pk')[:5]:
        events.append({'who': _who(audit.actor), 'what': f'reminded someone about the {TITLES[audit.data["input"]].lower()}', 'at': audit.created_at})
    events.sort(key=lambda e: e['at'], reverse=True)
    return events[:CHANGES]


def payroll_hint(actor):
    """For HR: the month Finance is waiting on payroll costs for, once Finance has reminded them and nothing is published."""
    for audit in Audit.objects.filter(action=REMINDER, data__to=actor.pk, data__input='payroll').select_related('case').order_by('-pk')[:10]:
        work = work_for(audit.case, audit.data['period'], 'payroll')
        if work is None or work.status != 'verified':
            return f'{month_label(audit.data["period"])} · Finance is waiting for this'
    return None


def remind(actor, case_id, period, key):
    """An in-app alert to the people who can act on the item: HR for payroll, the other Finance people for a review."""
    period_start(period)
    case = _case(actor, case_id)
    if key == 'payroll':
        recipients, label = people(case, 'hr'), 'Finance is waiting for payroll costs'
        work = work_for(case, period, key)
        if work is not None and work.status == 'verified':
            raise ValidationError('Payroll costs are already published for this month.')
    elif key in LINE:
        work = work_for(case, period, key)
        if work is None or work.status in ('verified', 'cancelled'):
            raise ValidationError('There is nothing waiting for a review.')
        recipients, label = _team(actor, case, work.actor), f'{TITLES[key]} are waiting for your review'
    else:
        raise ValidationError('Choose an input or a report.')
    recipients = [u for u in recipients if u.pk != actor.pk]
    if not recipients:
        raise ValidationError('There is no one to remind. Invite them in Setup → Your team.')
    with transaction.atomic():
        for user in recipients:
            event(actor, case, REMINDER, to=user.pk, input=key, period=period, label=label, work=work.pk if key != 'payroll' and work else None)
    return [name(u) for u in recipients]


def alerts(actor):
    """In-app alert rows for the people a reminder was sent to: the latest per workspace, month and input."""
    from apps.documents.contracts import digest
    rows, seen = [], set()
    for audit in Audit.objects.filter(action=REMINDER, data__to=actor.pk).select_related('case', 'actor').order_by('-pk')[:30]:
        ident = (audit.case_id, audit.data['period'], audit.data['input'])
        if ident in seen:
            continue
        seen.add(ident)
        work = audit.data.get('work')
        mine = audit.data['input'] == 'payroll'
        url = '/my-work' if mine else (f'/work/{work}' if work else f'/finance/reports?case={audit.case_id}&period={audit.data["period"]}')
        rows.append({'key': digest(['finance_month_reminder', audit.pk]), 'label': audit.data['label'], 'subject': audit.case.title,
                     'detail': f'{month_label(audit.data["period"])} · asked by {name(audit.actor)}', 'url': url, 'group': 'action',
                     'at': audit.created_at, 'target_kind': 'work' if work else 'finance_reports',
                     'api_url': f'/api/v1/work/{work}' if work else None})
    return rows[:10]
