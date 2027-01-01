"""A cash forecast may be approved with gaps, marked "Provisional" with the gaps listed (design engineer, 24 Dec 2026; PSL to confirm), in
the words and shape of `report_gaps`. Only what is missing is let through: where the figures disagree or a record is out of date, approval
stays held with the reason. Nothing here works out a missing figure.
"""
from datetime import date
import json

from django.core.exceptions import ValidationError

from adapters.forecast import opening_eligible
from apps.policy.services import reference_values, resolve

from . import forecast, month_forecast
from .models import ForecastActual
from .report_calculations import period_start
from .rules import decimal

WHO = 'Finance Lead'

NO_METHOD = 'The forecast can’t be approved: the calculation method is not set up. Ask the set-up account to put it in force.'
NO_GAPS_ALLOWED = 'The forecast method in Setup does not let a forecast with gaps be approved. Ask the set-up account to change it.'
SUPPORT_TO_CONFIRM = ('The support recorded for a row has to be confirmed again before this can be approved, because who may confirm it '
                      'has changed.')


def _month(value):
    return f'{period_start(value):%B %Y}'


def _words(values):
    return values[0] if len(values) == 1 else ', '.join(values[:-1]) + ' and ' + values[-1]


def _count(n, one, many):
    return one if n == 1 else f'{n} {many}'


def _item(key, what, instead, who=WHO):
    return dict(key=key, what=what, instead=instead, who=who)


def _actuals(run):
    """The recorded actuals the calculation reads, as (actual, row) for those with an amount not matched to a row."""
    v = run.scenario.payload
    unmatched = {a['id'] for a in run.result['actuals'] if a['verified'] and a['unmatched'] is not None and decimal(a['unmatched']) > 0}
    rows = ForecastActual.objects.filter(case=run.case, pk__in=unmatched).order_by('pk')
    return [a for a in rows if all(a.payload[k] == v[k] for k in ('entity', 'currency', 'basis'))
            and a.payload['account'] in v['coverage']['accounts'] and date.fromisoformat(a.payload['occurred_on']) >= date.fromisoformat(v['as_of'])
            and forecast.stored_month(a.payload['occurred_on']) in v['months']]


def require_current_activity(run, manifest, result):
    """The run hash already binds these records. Check them without replacing the signed disclosure."""
    def unordered(rows):
        # JSON encodes tuples as arrays. Sort the row collection only, never the
        # fields of a row (acceptance id and hash, job id/status/fence, etc.).
        return sorted(rows, key=lambda row: json.dumps(row, sort_keys=True, separators=(',', ':')))

    def activity(inputs, output):
        ledger = {k: unordered(v) if isinstance(v, (list, tuple)) else v
                  for k, v in inputs['receivables'].items()}
        queues = {k: unordered(v) for k, v in output['queues'].items()}
        return forecast.digest([ledger, queues, unordered(output['omitted_receivables'])])

    if activity(run.manifest, run.result) != activity(manifest, result):
        raise ValidationError('Receivables or outstanding activity changed. Calculate the forecast again for a new review.')


def missing(run):
    """[{key, what, instead, who}]: what is not in this forecast. Counts and months, never a customer or account name: the same list is
    signed with the approval and printed on the version that is sent."""
    v, result = run.scenario.payload, run.result
    out = []
    unknown = [o['account'] for o in v['openings'] if o['amount'] is None]
    unknown += [a for a in v['coverage']['accounts'] if a not in {o['account'] for o in v['openings']}]
    if unknown:
        what = _count(len(unknown), 'a bank account', 'bank accounts')
        out.append(_item('opening', f'Opening balance of {what}', 'Opening and closing cash are not in.'))
    elif any(not opening_eligible(o, v['as_of']) for o in v['openings']) or v['months'][0] > v['as_of'][:7]:
        out.append(_item('opening', 'Opening cash on the first day of the forecast', 'Opening and closing cash are not in.'))
    drafted = month_forecast.drafted(run.scenario)
    silent = month_forecast.unrecorded(v) if drafted else {}
    for direction, words in (('inflow', 'Money in'), ('outflow', 'Money out')):
        if silent.get(direction):
            months = _words([_month(m) for m in silent[direction]])
            out.append(_item(direction, f'{words} for {months}', f'{words} and closing cash are not in from {_month(silent[direction][0])}.'))
    amounts = [i['key'] for i in result['items'] if i['residual'] is None]
    if amounts:
        out.append(_item('amounts', 'Amount of ' + _count(len(amounts), 'one row', 'rows'), 'Its month and every later closing are not in.'))
    undated = [i['key'] for i in result['items'] if not i['expected_on'] or forecast.stored_month(i['expected_on']) not in v['months']]
    if undated:
        out.append(_item('dates', 'Expected date of ' + _count(len(undated), 'one row', 'rows'), 'Closing cash is not in until it has one.'))
    if drafted:
        standard = (month_forecast.NO_PAYMENTS, month_forecast.ONLY_INVOICES)
        left = [line for line in v['coverage']['omissions'] if line not in standard and ' after this forecast ends' not in line]
    else:
        left = list(v['coverage']['omissions'])
        for key, words in (('inflows', 'money in'), ('outflows', 'money out')):
            if v['coverage'][key] != 'complete':
                out.append(_item(key, f'All of the {words}', f'Only the {words} listed is counted.'))
        if result['omitted_receivables']:
            out.append(_item('invoices', 'Some open invoices', 'They are not counted.'))
    if left:
        out.append(_item('left_out', _count(len(left), 'One record on file', 'records on file'), 'Not counted in the forecast.'))
    for key, label in (
        ('unbilled_drafts', 'Unbilled drafts'), ('uncertain_issuance', 'Invoices awaiting confirmation'),
        ('pending_corrections', 'Pending corrections'), ('uncertain_corrections', 'Corrections awaiting confirmation'),
        ('pending_cash_successors', 'Pending replacement receipts'), ('reported_unverified', 'Unverified receipts'),
        ('unmatched_cash', 'Unmatched cash'), ('verified_unallocated_cash', 'Unallocated cash'),
    ):
        if result.get('queues', {}).get(key):
            out.append(_item(key, label, 'Outstanding activity is outside the selected cash assumptions.'))
    unchecked = [a for a in result['actuals'] if not a['verified']]
    if unchecked:
        out.append(_item('unchecked', 'The check of ' + _count(len(unchecked), 'one recorded actual', 'recorded actuals'),
                         'Not counted until checked.'))
    loose = _actuals(run)
    if loose:
        out.append(_item('unmatched', 'The row for ' + _count(len(loose), 'one recorded actual', 'recorded actuals'),
                         'Counted on its own, beside the rows.'))
    books = month_forecast.in_the_books(run.scenario)
    if any(b['excess'] for b in books):
        out.append(_item('books_excess', 'More placed than the books show', 'Correct the excess before approval.'))
    owed = [b for b in books if b['group'] == 'owed' and not b['added'] and not b['excess']]
    if owed:
        out.append(_item('books', 'Money the books show as owed in ' + _count(len(owed), 'one account', 'accounts'), 'Not counted in the forecast.'))
    return out


def _twice(run):
    """An actual still to be matched, in a month and direction where a row is still open, would be counted twice. A person's note that it is
    left unmatched settles it."""
    from .forecast_actuals import NOTE, NOTE_SCHEMA
    for actual in _actuals(run):
        month, direction = forecast.stored_month(actual.payload['occurred_on']), actual.payload['direction']
        open_keys = {i['key'] for i in run.result['items'] if forecast.direction(i) == direction
                     and i['expected_on'] and forecast.stored_month(i['expected_on']) == month
                     and (i['residual'] is None or decimal(i['residual']) > 0)}
        decisions = run.case.audit.filter(action=NOTE, data__schema=NOTE_SCHEMA, data__scenario=run.scenario_id,
                                          data__month=month, data__actual=actual.pk)
        if open_keys and open_keys.difference(decisions.values_list('data__item', flat=True)):
            return True
    return False


def _gaps_allowed(run):
    """Whether the forecast method in force lets a forecast with gaps be approved."""
    found = resolve(forecast.METHOD, run.case)
    return found.status != 'ACTIVE' or reference_values(found.configuration)[0]['partial_publication'] != 'hold'


def hold(run):
    """None when this calculation may be approved, else the plain reason it may not. `forecast.review_snapshot` refuses for the first three
    as well, in the words the records keep."""
    if run.result['status'] == 'held':
        return NO_METHOD
    findings = run.result['findings']
    starts = date.fromisoformat(run.result['as_of'])
    reasons = []
    if run.result['status'] == 'partial' and not _gaps_allowed(run):
        reasons.append(NO_GAPS_ALLOWED)
    if any(not i.get('provenance', {}).get('support_authority_current', True) for i in run.result['items']):
        reasons.append(SUPPORT_TO_CONFIRM)
    if forecast.HISTORICAL in findings:
        last = forecast.approve_by(run.result['as_of'])
        reasons.append(f'This forecast starts on {starts.day} {starts:%B %Y} and can no longer be approved: the last day was '
                       f'{last.day} {last:%B %Y}. Start the forecast from the latest month.')
    if any(f.startswith(forecast.OLD_OPENING) for f in findings):
        reasons.append('An opening balance is older than the forecast method allows. Start again from the latest balances.')
    if any(f.startswith(forecast.CORRECTION) for f in findings):
        reasons.append('An invoice in this forecast has a correction still open. Finish the correction first.')
    if any(f.startswith(forecast.EXCEEDS) for f in findings):
        reasons.append('A row is more than its invoice still has open, so the figures disagree. Correct the row or the payment record.')
    if forecast.REVERSED in findings:
        reasons.append('A matched actual was reversed. Undo the match first.')
    if any(b['excess'] for b in month_forecast.in_the_books(run.scenario)):
        reasons.append('The amount placed exceeds the book balance. Correct the linked rows before approval.')
    if _twice(run):
        reasons.append('A recorded actual is not matched to its row yet, so it would be counted twice. Match it, or leave it unmatched '
                       'with a reason, under Record the actuals.')
    return ' '.join(reasons) or None


def in_words(items):
    return ' '.join(f"{i['what']}: {i['instead']}" for i in items)


def signed(run):
    """(provisional, the list) of the approval on this calculation, as it was signed."""
    review = forecast.latest_review(run)
    record = forecast.signed_for(review) if review and review.verdict == 'approve' else None
    return (record['provisional'], record['not_in']) if record else (False, [])
