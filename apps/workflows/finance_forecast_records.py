"""FL8 Cash forecast: what the person changes, who releases it, what is rolled and the weeks (15 Dec 2026).

The native scenario is evidence-backed and append-only, so a person's change of an input or an opening balance is recorded beside it
(finance_line_records, 'factory.station_recorded') with the value it replaced and the person's reason. A new evidence-backed revision carries the changes into native calculation, matching and approval. The release approver is whoever
Setup names for the audience (D10.audience_projection_rules, publisher_roles); with none named nothing is released and the page says so.
Unknown stays None, never 0.
"""
from copy import deepcopy
from apps.core.read_observation import observed_value
import json
import re
from datetime import date, timedelta
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError

from apps.finance.rules import decimal, number, total
from apps.identity.models import Grant

WHY_LIMIT = 500
NOT_SET = 'PSL to confirm who approves the release of the forecast.'
SOURCES_LOST = ('It can’t be released: the person who prepared its inputs no longer has access to do that. Give them that access again.')
ITEM_KEYS = {'key', 'amount', 'expected_on', 'why'}
ADDED_KEYS = {'book_key', 'key', 'direction', 'what', 'amount', 'expected_on', 'why'}
ADDED_LIMIT, WHAT_LIMIT = 50, 160
OPENING_KEYS = {'account', 'amount', 'why'}
ROLL_KEYS = {'start', 'weeks', 'items'}
ROLL_ITEM_KEYS = {'key', 'new_date', 'why'}


def _day(value):
    try:
        if not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', value):
            raise ValueError
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValidationError('Use a calendar date written YYYY-MM-DD.') from None


def _stored_day(value):
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        return _day(value)


def _amount(value, *, signed=False):
    """An amount written as plain digits with up to eight decimals: no exponent, spaces, signs or other digits."""
    if not isinstance(value, str) or not re.fullmatch(r'-?[0-9]{1,23}(\.[0-9]{1,8})?' if signed else r'[0-9]{1,23}(\.[0-9]{1,8})?', value):
        raise ValidationError('Write the amount in digits only, with at most eight decimals.')
    return number(decimal(value))


def amount_rule(case):
    """The forecast method Setup holds, whose decimal places are the most a calculation can use; None while none is active."""
    from apps.finance.forecast import METHOD
    from apps.policy.services import reference_values, resolve
    found = resolve(METHOD, case)
    return reference_values(found.configuration)[0] if found.status == 'ACTIVE' else None


def decimals_words(places):
    return 'whole amounts' if places == 0 else f'at most {places} decimal{"" if places == 1 else "s"}'


def usable(amount, rule):
    """Whether the calculation can take this amount as it is written. Nothing is ever rounded for the person."""
    from apps.finance.forecast import precise
    if rule is None:
        return True
    try:
        precise(amount, rule)
    except ValidationError:
        return False
    return True


def usable_text(amount, rule, *, signed=False):
    """False only for a plain decimal, of any length, with more decimals than the method can use."""
    plain = r'-?[0-9]{1,23}\.[0-9]+' if signed else r'[0-9]{1,23}\.[0-9]+'
    return not (isinstance(amount, str) and re.fullmatch(plain, amount)) or usable(amount, rule)


def _fits(amount, rule, name, *, signed=False):
    # Asked before `_amount`, which would refuse a ninth decimal without the row's name or the method's real limit.
    if not usable_text(amount, rule, signed=signed):
        raise ValidationError(f'Use {decimals_words(rule["decimal_places"])} for {name}.')


def _why(row):
    why = row.get('why')
    if not isinstance(why, str) or not why.strip() or len(why) > WHY_LIMIT:
        raise ValidationError(f'Give a reason for each change (up to {WHY_LIMIT} characters).')
    return why.strip()


def _rows(given, name, allowed):
    rows = given.get(name) if isinstance(given, dict) else None
    if not isinstance(given, dict) or set(given) != {name} or not isinstance(rows, list) or len(rows) > 100:
        raise ValidationError('Send the changes you made.')
    if any(not isinstance(r, dict) or set(r) - allowed for r in rows):
        raise ValidationError('A change may carry only its own fields.')
    return rows


def scenario_of(work, actor):
    from . import factory_forecast as native
    return native.source(work, actor)[0]


def inputs_payload(actor, work, given):
    """What Finance changed on the items, the rows Finance added (the whole list, when sent) and the dates given to items that had none
    inside the forecast (those are calculated, `apps.finance.month_forecast.apply_inputs`)."""
    from apps.finance import month_forecast

    scenario = scenario_of(work, actor)
    months = scenario.payload['months']
    added = month_forecast.added_rows(scenario)
    items = {i['key']: i for i in original(work, scenario)['items'] if i['key'] not in added}
    if not isinstance(given, dict) or set(given) - {'changes', 'added'}:
        raise ValidationError('Send the changes you made.')
    out, seen, scheduled = [], set(), []
    rule = amount_rule(work.case)
    labels = None
    for row in _rows({k: v for k, v in given.items() if k == 'changes'}, 'changes', ITEM_KEYS):
        key = row.get('key')
        if not isinstance(key, str) or key not in items or key in seen:
            raise ValidationError('Change each item of the forecast once.')
        seen.add(key)
        change = {'key': key, 'why': _why(row)}
        if 'amount' in row:
            if row['amount'] is None:
                raise ValidationError('An amount you do not know stays as the source gives it; leave it unchanged.')
            if not usable_text(row['amount'], rule):
                labels = labels or month_forecast.item_labels(actor, scenario)
                _fits(row['amount'], rule, labels.get(key, key))
            amount = _amount(row['amount'])
            if amount != items[key]['amount']:
                change['amount'] = amount
        if 'expected_on' in row:
            on = _day(row['expected_on']).isoformat()
            if on != items[key]['expected_on']:
                change['expected_on'] = on
        if set(change) == {'key', 'why'}:
            raise ValidationError('Each listed item must change its amount or its date.')
        due = items[key]['original_due']
        if 'expected_on' in change and (due is None or due[:7] not in months):
            scheduled.append({'key': key, 'expected_on': change.pop('expected_on'), 'was': items[key]['expected_on'], 'why': change['why']})
        if set(change) != {'key', 'why'}:
            out.append(change)
    saved = {'changes': out}
    if scheduled:
        saved['scheduled'] = scheduled
    if 'added' in given:
        saved['added'] = _added(given['added'], added, months, rule)
        if any('book_key' in r for r in saved['added']):
            from .factory_ledger import readable
            readable(actor, work.case)
            available = {b['key'] for b in month_forecast.in_the_books(scenario)}
            if any(r['book_key'] not in available for r in saved['added'] if 'book_key' in r):
                raise ValidationError('Choose an account from the books for this forecast.')
    return saved


def _added(rows, current, months, rule):
    """The rows Finance adds: what it is, money in or out, the amount or not known yet, the date it is expected and why."""
    if not isinstance(rows, list) or len(rows) > ADDED_LIMIT or any(not isinstance(r, dict) or set(r) - ADDED_KEYS for r in rows):
        raise ValidationError(f'Add up to {ADDED_LIMIT} rows, each with its own fields.')
    out, seen = [], set()
    for row in rows:
        key, what = row.get('key'), row.get('what')
        if key is not None and (not isinstance(key, str) or key not in current or key in seen):
            raise ValidationError('A row you added earlier is listed once.')
        seen.add(key)
        if row.get('direction') not in ('in', 'out'):
            raise ValidationError('Say whether each row is money in or money out.')
        if not isinstance(what, str) or not what.strip() or len(what) > WHAT_LIMIT:
            raise ValidationError(f'Say what each row is (up to {WHAT_LIMIT} characters).')
        amount = None
        if row.get('amount') is not None:
            _fits(row['amount'], rule, what.strip())
            amount = _amount(row['amount'])
        on = _day(row.get('expected_on'))
        if on.isoformat()[:7] not in months:
            raise ValidationError(f'Choose an expected date inside the forecast, from {_month(months[0])} to {_month(months[-1])}.')
        kept = {'key': key} if key else {}
        book = row.get('book_key', current.get(key, {}).get('book_key'))
        if book is not None:
            if not isinstance(book, str) or not book:
                raise ValidationError('Choose an account from the books.')
            kept['book_key'] = book
        out.append({**kept, 'direction': row['direction'], 'what': what.strip(), 'amount': amount, 'expected_on': on.isoformat(),
                    'why': _why(row)})
    return out


def _month(value):
    return date(int(value[:4]), int(value[5:]), 1).strftime('%B %Y')


def opening_payload(actor, work, given):
    from apps.finance import month_forecast
    scenario = scenario_of(work, actor)
    openings = {o['account']: o for o in original(work, scenario)['openings']}
    out, seen = [], set()
    rule = amount_rule(work.case)
    for row in _rows(given, 'changes', OPENING_KEYS):
        account = row.get('account')
        if isinstance(account, (list, dict)):
            raise ValidationError('Supply a single opening account.', code='invalid_station_payload')
        if account not in openings or account in seen or row.get('amount') is None:
            raise ValidationError('Change each account of the opening cash once, to an amount.')
        seen.add(account)
        if not usable_text(row['amount'], rule, signed=True):
            _fits(row['amount'], rule, month_forecast.account_labels(scenario).get(account, account), signed=True)
        amount = _amount(row['amount'], signed=True)
        if amount == openings[account]['amount']:
            raise ValidationError('Each listed account must change its amount.')
        out.append({'account': account, 'amount': amount, 'why': _why(row)})
    return {'changes': out}


def original(work, scenario):
    # Restore only the fields this intake changed, including original opening evidence.
    from .finance_line_records import latest
    value = dict(scenario.payload)
    for station, field, key in (('inputs', 'items', 'key'), ('opening', 'openings', 'account')):
        record = latest(work, station)
        before = (record.data.get('payload') or {}).get('original', {}) if record else {}
        value[field] = [dict(row, **before.get(row[key], {})) for row in value[field]]
    return value


def overlaid(payload, inputs, opening):
    """The scenario with the person's saved changes laid over it, and what each changed value was."""
    items = {i['key']: dict(i) for i in payload['items']}
    openings = {o['account']: dict(o) for o in payload['openings']}
    for change in ((inputs or {}).get('changes') or []):
        item = items.get(change['key'])
        if item is None:
            continue
        item['was'] = {k: item[k] for k in ('amount', 'expected_on') if k in change}
        item['why'] = change['why']
        item.update({k: change[k] for k in ('amount', 'expected_on') if k in change})
    for change in ((opening or {}).get('changes') or []):
        row = openings.get(change['account'])
        if row is not None:
            row['was'] = {'amount': row['amount']}
            row['why'] = change['why']
            row['amount'] = change['amount']
    return dict(payload, items=list(items.values()), openings=list(openings.values()))


def saved_changes(scenario):
    """The amounts and dates Finance has saved beside this forecast's own, as its approval rests on them."""
    return deepcopy(observed_value(('forecast.saved-changes',scenario.pk),lambda:_saved_changes(scenario)))


def _saved_changes(scenario):
    from . import finance_line_records as records
    from .factory_forecast import DEFINITION
    from .models import FactoryWork
    out = []
    for work in FactoryWork.objects.filter(case=scenario.case, definition=DEFINITION,
                                           request__scenario_reference=scenario.reference).select_related('source_head').order_by('pk'):
        if not work.source_head or json.loads(work.source_head.body)['scenario_id'] != scenario.pk:
            continue
        for station in ('inputs', 'opening'):
            row = records.latest(work, station)
            out += ((row.data.get('payload') or {}).get('changes') or []) if row else []
    return out


def typed_before_redraft(work):
    """(forecast, added rows, changed rows, changed balances) as typed on the draft a redraft from the books replaced, or None. Nothing
    here enters a calculation: a person uses a row again and saves it."""
    from apps.core.models import Audit, Evidence
    from apps.finance import month_forecast
    from apps.finance.models import ForecastScenario
    from .factory_forecast import REDRAFTED
    from .finance_line_records import ACTION
    for redraft in Audit.objects.filter(case=work.case, action='factory.forecast_corrected', data__work=work.pk,
                                        data__reason=REDRAFTED).order_by('-pk'):
        previous = Evidence.objects.filter(case=work.case, pk=redraft.data['previous']).first()
        scenario = previous and ForecastScenario.objects.filter(case=work.case, pk=json.loads(previous.body)['scenario_id']).first()
        if not scenario:
            continue
        saved = {}
        for station in ('inputs', 'opening'):
            row = Audit.objects.filter(case=work.case, action=ACTION, data__work=work.pk, data__station=station,
                                       data__source=previous.pk).order_by('-pk').first()
            saved[station] = (row.data.get('payload') or {}) if row else {}
        added = month_forecast.added_rows(scenario)
        changes = {}
        for change in (saved['inputs'].get('changes') or []) + (saved['inputs'].get('scheduled') or []):
            changes.setdefault(change['key'], {}).update({k: v for k, v in change.items() if k != 'was'})
        balances = saved['opening'].get('changes') or []
        if added or changes or balances:
            return scenario, added, list(changes.values()), balances
    return None


# --- the release approval ----------------------------------------------------------------------------------------------------

def release_roles(case, audience):
    """The roles Setup names to release this audience's forecast; none when it names none."""
    from apps.policy.services import active_component, reference_values
    try:
        rows = reference_values(active_component('D10.audience_projection_rules', case))[0].get('forecast', [])
    except (ValidationError, PermissionDenied, KeyError):
        return []
    return [r for row in rows if row.get('audience') == audience for r in row.get('publisher_roles', [])]


def holds_release(user, case, roles):
    from apps.policy.services import decision_authority
    for role in roles:
        try:
            decision_authority(user, case, role)
            return True
        except (ValidationError, PermissionDenied):
            continue
    return False


def approvers(work, roles):
    """The people who may release: a current right to publish and read Finance and one of the configured roles."""
    if not roles:
        return []
    from django.contrib.auth import get_user_model
    from .finance_line_records import may_record
    case = work.case
    ids = set(Grant.objects.filter(case=case, action='finance.publish', active=True).values_list('user_id', flat=True)[:100])
    users = get_user_model().objects.filter(pk__in=ids, is_active=True).order_by('first_name', 'username')
    return [u for u in users if may_record(u, work, 'release') and holds_release(u, case, roles)]


def release_audience(actor, work):
    from . import factory_forecast as native
    from .finance_line_records import may_record
    if not may_record(actor, work, 'release'):
        raise PermissionDenied('Current release access is required.')
    audience = native.source(work, actor, False)[1]['audience']
    if audience == 'group':
        raise ValidationError('The group version is released by its own reviewer.')
    roles = release_roles(work.case, audience)
    if not roles:
        raise ValidationError(NOT_SET)
    if not holds_release(actor, work.case, roles):
        raise PermissionDenied('You are not named to approve this forecast.')
    return audience


def sources_current(actor, work):
    """Whether the people the forecast's sources rest on still have access. A release and a roll forward are refused otherwise."""
    from . import factory_forecast as native
    try:
        native.source(work, actor)
        return True
    except (ValidationError, PermissionDenied):
        return False


def release_payload(actor, work, given):
    from apps.finance import forecast
    from . import factory_forecast as native
    if given:
        raise ValidationError('The release records your approval and nothing else.')
    native.source(work, actor)  # whoever wrote the intake must still have access to it
    audience = release_audience(actor, work)
    run = native.calculation(work, actor)
    if run is None:
        raise ValidationError('The forecast has not been calculated yet.')
    review = forecast.approved(run)
    return {'review': review.pk, 'run': run.pk, 'run_hash': run.sha256, 'audience': audience}


def released(work, run):
    """True when the latest release was approved for this exact calculation."""
    from . import finance_line_records as records
    row = records.latest(work, 'release')
    if row is None or run is None:
        return False
    from apps.finance import forecast
    try:
        audience = release_audience(row.actor, work)
        review = forecast.approved(run)
    except (ValidationError, PermissionDenied):
        return False
    payload = row.data.get('payload') or {}
    return bool(payload.get('audience') == audience and review and review.verdict == 'approve' and payload.get('run') == run.pk
                and payload.get('run_hash') == run.sha256 and payload.get('review') == review.pk)


# --- the roll forward ----------------------------------------------------------------------------------------------------------

NO_ROLL_AFTER_SENDING = ('This forecast was sent, but finance records, a Setup rule or someone’s access have changed since it was approved, '
                         'so its items can’t be rolled forward. Start next month’s forecast from the monthly page and enter the new dates there.')


def roll_hold(work, run):
    """Why a forecast that was released and sent can no longer be rolled forward, in plain words, or None."""
    from . import finance_line_records as records
    row = records.latest(work, 'release') if work.status == 'verified' else None
    if not row or (row.data.get('payload') or {}).get('run') != run.pk or released(work, run):
        return None
    return NO_ROLL_AFTER_SENDING

def unsettled(run):
    return {i['key']: i for i in run.result['items'] if i['residual'] is None or Decimal(i['residual']) > 0}


def roll_payload(actor, work, given):
    from . import factory_forecast as native
    native.source(work, actor)  # whoever wrote the intake must still have access to it
    run = native.calculation(work, actor)
    if not released(work, run):
        raise ValidationError(roll_hold(work, run) or 'Release the forecast before you roll it forward.')
    left = unsettled(run)
    if not isinstance(given, dict) or set(given) != ROLL_KEYS:
        raise ValidationError('Send the new start, the number of weeks and the items you carry.')
    start, weeks = _day(given['start']), given['weeks']
    if start <= _day(run.result['as_of']):
        raise ValidationError('The new forecast starts after the one you are rolling.')
    if type(weeks) is not int or not 1 <= weeks <= 13:
        raise ValidationError('Choose between 1 and 13 weeks.')
    try:
        end = start + timedelta(weeks=weeks)
    except OverflowError:
        raise ValidationError('The horizon exceeds the calendar.', code='invalid_station_payload') from None
    rows, seen, out = given['items'], set(), []
    if not isinstance(rows, list) or len(rows) > 100 or any(not isinstance(r, dict) or set(r) != ROLL_ITEM_KEYS for r in rows):
        raise ValidationError('Each carried item needs its own new date and a reason.')
    for row in rows:
        key = row['key']
        if isinstance(key, (list, dict)):
            raise ValidationError('Supply a single carried item key.', code='invalid_station_payload')
        item = left.get(key)
        if item is None or key in seen:
            raise ValidationError('Carry only items that are still owed, once each.')
        if item['residual'] is None:
            raise ValidationError('An item whose amount is unknown stays unknown and is not rolled.')
        seen.add(key)
        new = _day(row['new_date'])
        if not start <= new < end:
            raise ValidationError('A new date falls inside the new horizon.')
        out.append({'key': key, 'new_date': new.isoformat(), 'was_expected_on': item['expected_on'], 'amount': item['residual'], 'why': _why(row)})
    return {'start': start.isoformat(), 'weeks': weeks, 'items': out}


def rolled_times(work, key):
    from . import finance_line_records as records
    return sum(any(i['key'] == key for i in (r.data.get('payload') or {}).get('items', [])) for r in records.records(work, 'roll'))


# --- the weeks -------------------------------------------------------------------------------------------------------------------

def weekly_actuals(run):
    # Use the calculation's verified ids, never the latest verification status.
    from apps.finance.models import ForecastActual
    v = run.scenario.payload
    ids = [a['id'] for a in run.result['actuals'] if a['verified']]
    return [dict(kind=a['direction'], expected_on=_stored_day(a['occurred_on']).isoformat(), residual=a['amount'])
            for a in ForecastActual.objects.filter(case=run.case, pk__in=ids).values_list('payload', flat=True)
            if all(a[k] == v[k] for k in ('entity', 'currency', 'basis')) and a['account'] in v['coverage']['accounts']
            and _stored_day(a['occurred_on']) >= _stored_day(v['as_of']) and a['amount'] is not None]


def weeks(result, actuals=()):
    """Weekly money in, out and closing cash from the calculation's items; a week that cannot be known stays None, never 0.

    Weeks start on the later of the as-of day and the first forecast month. An item counts in the week of its expected date (an earlier one in the first week). An item with an
    unknown amount makes its direction unknown from its week on, and an item with no date in the horizon makes every week unknown. Recorded
    actuals are counted on the day they occurred, alongside the remaining expected amounts.
    """
    if not result or not result['periods']:
        return []
    start = max(_day(result['as_of']), _day(result['periods'][0]['month'] + '-01'))
    last_month = result['periods'][-1]['month']
    end = date(int(last_month[:4]) + (int(last_month[5:]) == 12), int(last_month[5:]) % 12 + 1, 1) - timedelta(days=1)
    # Preserve the 13-week preview for longer supplied plans. A three-month quarter can span 92 days.
    limit = 14 if len(result['periods']) == 3 else 13
    count = min(limit, max(1, -(-((end - start).days + 1) // 7)))
    months = {p['month'] for p in result['periods']}
    undated = any(not i['expected_on'] or _stored_day(i['expected_on']).isoformat()[:7] not in months for i in result['items'])
    out, closing = [], result['periods'][0]['opening']
    # A missing amount with a known date affects its own week first. Only
    # unexplained monthly gaps and unrecorded directions affect the whole month.
    unknown_months = {}
    for direction in ('inflow', 'outflow'):
        dated_gaps = {_stored_day(i['expected_on']).isoformat()[:7] for i in result['items'] if i['expected_on'] and i['residual'] is None
                      and (i['kind'] == 'outflow') == (direction == 'outflow')}
        unknown_months[direction] = {p['month'] for p in result['periods']
                                     if direction in p and p[direction] is None and p['month'] not in dated_gaps}
    from apps.finance.forecast import REVERSED
    held = result.get('status') == 'held' or REVERSED in result.get('findings', ())
    closing = None if held or undated or closing is None else Decimal(closing)
    for n in range(count):
        first = start + timedelta(days=7 * n)
        last = first + timedelta(days=6)
        flow = {}
        for direction in ('inflow', 'outflow'):
            rows = [i for i in [*result['items'], *actuals] if i['expected_on'] and _stored_day(i['expected_on']).isoformat()[:7] in months
                    and (i['kind'] == 'outflow') == (direction == 'outflow')
                    and (first <= _stored_day(i['expected_on']) <= last or (n == 0 and _stored_day(i['expected_on']) < first))]
            # a week touching a month nothing is recorded for in this direction is unknown (only drafted forecasts carry the list)
            unknown = unknown_months[direction] | set((result.get('unrecorded') or {}).get(direction, ()))
            silent = {first.isoformat()[:7], min(last, end).isoformat()[:7]} & unknown
            flow[direction] = None if silent else Decimal(0) if not rows else total([i['residual'] for i in rows])
        # once a week is unknown every later closing stands on it and stays unknown
        closing = None if closing is None or None in flow.values() else total([closing, flow['inflow'], flow['outflow'].copy_negate()])
        out.append({'week': n + 1, 'from': first.isoformat(), 'to': min(last, end).isoformat(), 'inflow': number(flow['inflow']),
                    'outflow': number(flow['outflow']), 'closing': number(closing)})
    return out
