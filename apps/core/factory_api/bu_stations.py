"""The business-unit line's work page as eight stations (FL7 Business-unit report boards, design engineer, 14 Dec 2026).

One read (GET /work/{id}/bu-stations) and one write (POST /work/{id}/bu-stations). Chidi has already done the work when a station
opens. Stations 1 to 3 and 7 sit on the native BU services (sources and rules, the calculation, the result review, publication and the
recipients' receipts) and call them as the person pressing, so each permission and independence check still applies. Year to date,
Chart and commentary, the report's own review and Scope change have no native record yet: a person saves them
(apps/workflows/finance_station_records) and the page says so. Whatever PSL has not set (the budget prorating method, a tolerance, who
else agrees to a reporting change, profit before tax) is returned as `null` and drawn as "PSL to confirm": never 0, never a guess.
The totals are the native aggregate: a reader without private BU access gets no figure at all.
"""
import calendar
from datetime import date, timedelta
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone

from apps.core.services import add_evidence
from apps.finance import bu as domain, business_units
from apps.finance.bu_models import BUReceipt, BUReview
from apps.identity.services import can
from apps.identity.factory_access import finance_lead_self_review
from apps.policy.bu_validators import DISCLOSE
from apps.workflows import factory, factory_bu as native, finance_station_records as records
from apps.workflows.finance_line_rows import BU_SAVED, finance_lead, saved_flags

from .commands import require_line
from .delivery import RESPONSE, recorded
from .http import BOOLEAN, DATETIME, ID, REVISION, TEXT, Problem, array, choice, endpoint, nullable, obj
from .reviews import VERSIONS
from .work import observed_work

DEFINITION = native.DEFINITION
NOTE = {'type': 'string', 'maxLength': 2000}
AMOUNT = nullable({'type': 'string'})
COUNT = {'type': 'integer', 'minimum': 0}
SAVES = BU_SAVED

UNIT = obj({'unit': TEXT, 'amount': AMOUNT})
RESULT = obj({'id': ID, 'kind': choice('event', 'staff'), 'status': choice('held', 'complete'), 'held': array(TEXT, limit=40),
              'units': array(UNIT, limit=100), 'your_call': array(UNIT, limit=100), 'source_total': AMOUNT, 'allocated_total': AMOUNT, 'company_only': AMOUNT,
              'residual': AMOUNT, 'conserved': BOOLEAN, 'company_total': AMOUNT, 'difference': AMOUNT,
              'currency': nullable(TEXT), 'period': nullable(TEXT)})
SUBJECT = obj({'id': ID, 'kind': TEXT, 'purpose': TEXT})
REVIEW = obj({'purpose': TEXT, 'verdict': TEXT, 'by': TEXT, 'at': DATETIME})
RECIPIENT = obj({'name': TEXT, 'received': BOOLEAN, 'received_at': nullable(DATETIME)})
INVOICE = obj({'reference': TEXT, 'amount': TEXT, 'day': TEXT})
REVENUE = obj({'line': TEXT, 'projects': COUNT, 'first': TEXT, 'last': TEXT, 'invoiced': AMOUNT, 'received': AMOUNT,
               'invoices': array(INVOICE, limit=1500), 'payments': array(INVOICE, limit=1500), 'left_out': COUNT,
               'other_currency': COUNT, 'limited': BOOLEAN})
BUSINESS_UNIT = obj({'name': TEXT, 'line_title': nullable(TEXT), 'connected': BOOLEAN, 'revenue': nullable(REVENUE), 'staff_cost': AMOUNT})
BUSINESS_UNITS = obj({'confirmed': BOOLEAN, 'count': COUNT, 'connected': COUNT, 'period': TEXT, 'units': array(BUSINESS_UNIT, limit=business_units.MAX_UNITS),
                      'shared_split': nullable(TEXT)})
SAVED = obj({'by': TEXT, 'at': DATETIME, 'values': {'type': 'object'}})
PUBLISH = obj({'can_publish': BOOLEAN, 'published': BOOLEAN, 'publication_id': nullable(ID), 'recipients': array(RECIPIENT, limit=40),
               'reviewed_by': nullable(TEXT), 'reviewed_at': nullable(DATETIME), 'can_receive': BOOLEAN, 'received': BOOLEAN})
READ = obj({
    'work_id': ID, 'expected_revision': REVISION, 'case_revision': REVISION, 'view': choice('full', 'recipient'),
    'viewer': obj({'name': TEXT, 'can_review': BOOLEAN, 'can_prepare': BOOLEAN, 'can_publish': BOOLEAN, 'finance_lead': BOOLEAN,
                   'can_see_figures': BOOLEAN}),
    'stage': nullable(TEXT), 'finding': nullable(TEXT), 'mode': nullable(choice('staff', 'event')), 'period': nullable(TEXT),
    'currency': nullable(TEXT), 'result': nullable(RESULT), 'subjects': array(SUBJECT, limit=60),
    'sources': obj({'count': COUNT, 'reviewed': COUNT}), 'reviews': array(REVIEW, limit=40), 'publish': nullable(PUBLISH),
    'saved': obj({key: nullable(SAVED) for key in SAVES}), 'returned': nullable(obj({'by': TEXT, 'at': DATETIME, 'note': nullable(TEXT)})),
    'chidi_is': nullable(TEXT), 'waiting': nullable(TEXT), 'business_units': nullable(BUSINESS_UNITS),
})


def _name(user):
    return user.get_full_name() or user.get_username()


def _saved(work):
    out = {}
    for key in SAVES:
        row = records.saved(work, key)
        out[key] = None if row is None else {'by': _name(row.actor), 'at': row.created_at, 'values': records.values_of(row)}
    return out


def _amount(value):
    return None if value is None else str(value)


def _units(result):
    return [{'unit': unit, 'amount': _amount(amount)} for unit, amount in (result.payload.get('by_bu') or {}).items()]


def _one_list(case, native):
    """The native totals on the Business units setting's list: one row per setting unit, a native name matched to it ignoring case and
    spacing (rows naming the same unit are added; any unknown one makes it unknown). A native name that is no unit in the setting is
    not shown as a second unit: it comes back separately as Chidi's "your call" item. Nothing is dropped or invented."""
    key = lambda name: ' '.join(name.split()).casefold()
    names = business_units.names(case)
    rows = {key(n): [] for n in names}
    your_call = []
    for unit in native:
        (rows[key(unit['unit'])] if key(unit['unit']) in rows else your_call).append(unit)
    units = []
    for name in names:
        found = rows[key(name)]
        amounts = [u['amount'] for u in found]
        total = None if not found or any(a is None for a in amounts) else str(sum(Decimal(a) for a in amounts))
        units.append({'unit': name, 'amount': total})
    return units, your_call


def _result(actor, work, selected):
    """The native result for a reader who may see private BU figures; None for any other reader."""
    try:
        row = native.checked_result(work, actor, selected=selected, current=False)
        if row is None:
            return None
        domain.private_access(actor, row)
    except (PermissionDenied, ValidationError):
        return None
    value = row.payload
    comparison = value.get('finance_company_comparison') if isinstance(value.get('finance_company_comparison'), dict) else {}
    diff = domain.private_comparison_difference(value.get('source_total'), comparison.get('company_total'),
                                                bool(row.metadata.get('comparison')) and comparison.get('reference') == row.metadata.get('comparison'))
    scope = row.metadata.get('scope') or {}
    units, your_call = _one_list(work.case, _units(row))
    return {'id': row.pk, 'kind': row.kind, 'status': row.metadata['status'], 'held': list(row.metadata.get('codes') or [])[:40],
            'units': units, 'your_call': your_call, 'source_total': _amount(value.get('source_total')), 'allocated_total': _amount(value.get('allocated_total')),
            'company_only': _amount(value.get('company_only')), 'residual': _amount(value.get('residual')),
            'conserved': bool(value.get('conserved')), 'company_total': _amount(comparison.get('company_total')),
            'difference': diff.get('difference'), 'currency': scope.get('currency'), 'period': scope.get('period')}


def _month(period):
    """(first day, last day) of the report's month; before a result names one, the last whole calendar month (an engineering proposal)."""
    if period:
        year, month = map(int, period.split('-'))
    else:
        before = timezone.localdate().replace(day=1) - timedelta(days=1)
        year, month = before.year, before.month
    return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])


def _business_units(actor, work, result):
    """PSL Group's business units (the Setup setting) with, for each connected one, what the factory's own records issued and received
    in the report's month, and its staff cost when the reviewed staff totals carry a unit of that name. A unit with no connected
    line carries no figure at all: never 0. The shared-cost split has no rule yet, so it is always PSL to confirm."""
    first, last = _month(result['period'] if result else None)
    now = business_units.current(work.case)
    lines = {row['key']: row for row in business_units.lines()}
    staff = {u['unit'].casefold(): u['amount'] for u in result['units']} if result else {}
    units = []
    for unit in now['units']:
        line = lines.get(unit['line'])
        connected = bool(line and line['connected'])
        units.append({'name': unit['name'], 'line_title': line['title'] if line else None, 'connected': connected,
                      'revenue': business_units.revenue(actor, unit, first, last) if connected else None,
                      'staff_cost': staff.get(unit['name'].casefold()) if connected else None})
    return {'confirmed': now['version'] is not None, 'count': len(units), 'connected': sum(u['connected'] for u in units),
            'period': first.strftime('%Y-%m'), 'units': units, 'shared_split': None}


def _subjects(actor, work, panel):
    out = []
    if not panel.get('can_review'):
        return out
    for item in panel.get('subjects', []):
        row = domain.exact(work.case, item['id'])
        for purpose in [row.kind] + (['historical'] if row.metadata.get('historical') else []):
            try:
                domain.authority(actor, row, purpose)
            except (PermissionDenied, ValidationError):
                continue
            current = row.reviews.filter(purpose=purpose).order_by('-pk').first()
            if not (current and current.verdict == 'approve'):
                out.append({'id': row.pk, 'kind': row.kind, 'purpose': purpose})
    return out


def _reviews(work, panel):
    out = []
    for item in panel.get('subjects', []):
        for review in BUReview.objects.filter(work_id=item['id']).select_related('actor').order_by('pk'):
            out.append({'purpose': review.purpose, 'verdict': review.verdict, 'by': _name(review.actor), 'at': review.created_at})
    return out[-40:]


def _recipients(work, report):
    from django.contrib.auth import get_user_model
    try:
        ids = domain.config(DISCLOSE, work.case)[1]['recipient_ids']
    except (PermissionDenied, ValidationError, KeyError, TypeError):
        return []
    got = {r.actor_id: r.created_at for r in BUReceipt.objects.filter(report=report)} if report else {}
    users = {u.pk: u for u in get_user_model().objects.filter(pk__in=ids)}
    return [{'name': _name(users[pk]), 'received': pk in got, 'received_at': got.get(pk)} for pk in ids if pk in users]


def _publish(actor, work, panel, result):
    report = native.publication(work) if work.pk else None
    reviewer = None
    if result is not None:
        reviewer = BUReview.objects.filter(work_id=result['id'], purpose=result['kind'], verdict='approve').select_related('actor').order_by('-pk').first()
    return {'can_publish': bool(panel.get('can_publish')), 'published': report is not None, 'publication_id': report.pk if report else None,
            'recipients': _recipients(work, report), 'reviewed_by': _name(reviewer.actor) if reviewer else None,
            'reviewed_at': reviewer.created_at if reviewer else None, 'can_receive': False, 'received': False}


@endpoint(response=READ, summary='Read the business-unit report’s eight stations for this reader')
def read(request, work_id):
    actor = request.user
    work, row, _ = observed_work(actor, work_id)
    if work.definition != DEFINITION:
        raise PermissionDenied
    panel = row.get('bu') or {}
    out = {'work_id': work.pk, 'expected_revision': work.revision, 'case_revision': work.case.revision, 'view': 'full',
           'viewer': {'name': _name(actor), 'can_review': bool(panel.get('can_review')), 'can_prepare': bool(row.get('can_advance')),
                      'can_publish': bool(panel.get('can_publish')), 'finance_lead': finance_lead(actor, work.case), 'can_see_figures': False},
           'stage': row.get('bu_stage'), 'finding': panel.get('finding') or None, 'mode': (panel.get('inputs') or {}).get('mode'),
           'period': None, 'currency': None, 'result': None, 'subjects': [], 'sources': {'count': 0, 'reviewed': 0}, 'reviews': [],
           'publish': None, 'saved': _saved(work), 'returned': None, 'chidi_is': None, 'waiting': None,
           'business_units': None}
    if panel.get('recipient_only'):
        report = native.publication(work)
        received = BUReceipt.objects.filter(report=report, actor=actor).exists() if report else False
        units = [{'unit': unit, 'amount': _amount(amount)} for unit, amount in (panel.get('totals') or {}).items()]
        out.update(view='recipient', period=panel.get('period'), currency=panel.get('currency'),
                   result={'id': report.pk if report else 1, 'kind': 'staff', 'status': 'complete', 'held': [], 'units': units, 'your_call': [],
                           'source_total': None, 'allocated_total': None, 'company_only': None, 'residual': None, 'conserved': True,
                           'company_total': None, 'difference': None, 'currency': panel.get('currency'), 'period': panel.get('period')},
                   publish={'can_publish': False, 'published': True, 'publication_id': report.pk if report else None, 'recipients': [],
                            'reviewed_by': None, 'reviewed_at': None, 'can_receive': not received, 'received': received})
        out['viewer']['can_see_figures'] = True
        return out
    result = _result(actor, work, row.get('bu_selection'))
    stage = out['stage']
    out['subjects'] = _subjects(actor, work, panel)
    out['reviews'] = _reviews(work, panel)
    out['sources'] = {'count': len(panel.get('subjects') or []), 'reviewed': sum(1 for s in panel.get('subjects') or [] if _approved(s['id']))}
    if result is not None:
        out.update(result=result, period=result['period'], currency=result['currency'])
        out['viewer']['can_see_figures'] = True
    out['business_units'] = _business_units(actor, work, result)
    out['publish'] = _publish(actor, work, panel, result)
    out['chidi_is'] = 'calculating the totals from the approved sources' if stage == 'calculate' else None
    out['waiting'] = {'source_review': 'the BU reviewer to approve the sources', 'result_review': 'the BU reviewer to review the totals',
                      'historical_review': 'the BU reviewer to review the restated months', 'publish': 'the BU publisher to publish the report',
                      'disclosure_held': 'the disclosure rule to allow publication', 'receipt': 'each recipient to confirm they received the report'}.get(stage)
    returned = records.saved(work, 'totals_return')
    latest = returned and records.values_of(returned)
    if latest and latest.get('returned') and stage in ('result_review', 'historical_review'):
        out['returned'] = {'by': _name(returned.actor), 'at': returned.created_at, 'note': latest.get('note')}
    return out


def _approved(pk):
    last = BUReview.objects.filter(work_id=pk).order_by('-pk').first()
    return bool(last and last.verdict == 'approve')


# --- the write ---------------------------------------------------------------------------------------------------------------

ACTIONS = {
    'approve_sources': {},
    'calculate': {},
    'decide': {'verdict': choice('approve', 'return'), 'note': NOTE},
    'send_back': {'reason': {**TEXT, 'maxLength': 2000}},
    'save': {'station': choice('ytd', 'chart', 'scope'), 'values': {'type': 'object'}},
    'review_report': {'verdict': choice('approve', 'return'), 'note': NOTE},
    'publish': {},
    'receive': {},
}


def _evidence(actor, work):
    existing = work.case.evidence.filter(kind='bu_review').order_by('-pk').first()
    if existing is not None:
        return existing
    return add_evidence(actor, work.case_id, 'bu_review', 'Decision recorded on the business-unit report page. No private values.',
                        'psl:bu-stations/v1')


def _fresh(work):
    work.refresh_from_db()
    work.case.refresh_from_db(fields=['revision'])
    return work.revision, work.case.revision


@endpoint(method='POST', request={'oneOf': [obj({'action': {'const': action}, **VERSIONS, **fields},
                                                optional=('note',) if action in ('decide', 'review_report') else ())
                                           for action, fields in ACTIONS.items()]},
          response=RESPONSE, summary='Approve the sources, calculate, decide the totals, save a draft, review the report, publish or confirm receipt')
def act(request, work_id, *, body):
    actor = request.user
    work = require_line(actor, work_id, DEFINITION)
    action = body['action']
    expected, case_expected = body['expected_revision'], body['case_revision']
    if action == 'calculate':
        factory.advance(actor, work.pk, expected)
        work.refresh_from_db()
        return recorded(work, _marker(actor, work, 'calculate'))
    if action == 'approve_sources':
        return _decide_subjects(actor, work, 'approve', None, kinds=('source', 'rule'))
    if action == 'decide':
        return _decide_result(actor, work, body)
    if action == 'send_back':
        return _send_back(actor, work, body)
    if action == 'save':
        return _save(actor, work, body)
    if action == 'review_report':
        return _review_report(actor, work, body)
    if action == 'receive':
        report = native.publication(work)
        if report is None:
            raise Problem(409, 'not_here', 'Nothing has been published yet.')
        row = native.human_action(actor, work.pk, expected, case_expected, 'receive', {'publication_id': report.pk})
        return recorded(work, row)
    return _publish_report(actor, work, body)


def _marker(actor, work, station):
    return records.save(actor, work, station, {'ran': True})


def _pending(actor, work, kinds):
    from apps.workflows.factory_bu_views import presentation
    row = presentation(actor, work)
    panel = row['bu']
    if not panel.get('can_review'):
        raise PermissionDenied
    out = []
    for item in panel.get('subjects', []):
        subject = domain.exact(work.case, item['id'])
        if subject.kind in kinds:
            for purpose in [subject.kind] + (['historical'] if subject.metadata.get('historical') else []):
                if kinds != ('source', 'rule') or purpose == subject.kind:
                    current = subject.reviews.filter(purpose=purpose).order_by('-pk').first()
                    if not (current and current.verdict == 'approve'):
                        out.append((subject, purpose))
    return out


def _decide_subjects(actor, work, verdict, note, kinds):
    items = _pending(actor, work, kinds)
    if not items:
        raise Problem(409, 'not_here', 'There is nothing to decide here now.')
    last = None
    for subject, purpose in items:
        proof = _evidence(actor, work)
        expected, case_expected = _fresh(work)
        last = native.human_action(actor, work.pk, expected, case_expected, 'review',
                                   {'work_id': subject.pk, 'purpose': purpose, 'verdict': verdict,
                                    'operation_key': f'stations-{subject.pk}-{purpose}-{verdict}-{timezone.now().timestamp():.6f}',
                                    'evidence_id': proof.pk})
    return recorded(work, last)


def _decide_result(actor, work, body):
    verdict, note = body['verdict'], (body.get('note') or '').strip()
    if verdict == 'return' and not note:
        raise Problem(422, 'note_needed', 'Tell the Finance Lead what to change.')
    answer = _decide_subjects(actor, work, verdict, note, kinds=('event', 'staff'))
    if verdict == 'return':
        records.save(actor, work, 'totals_return', {'returned': True, 'note': note})
    else:
        records.save(actor, work, 'totals_return', {'returned': False})
    return answer


def _send_back(actor, work, body):
    """The Finance Lead's answer to a return: the same sources, recalculated, with the reason kept in the history."""
    state = native.report(work, actor)
    if state['stage'] not in ('result_review', 'historical_review') or not records.values_of(records.saved(work, 'totals_return')).get('returned'):
        raise Problem(409, 'not_here', 'The totals have not been returned.')
    expected, case_expected = _fresh(work)
    inputs = native.source(work, actor)[2]
    native.correct(actor, work.pk, expected, case_expected, inputs, body['reason'])
    records.save(actor, work, 'totals_return', {'returned': False})
    return recorded(work, _marker(actor, work, 'send_back'))


def _clean(station, values):
    if station == 'ytd':
        mode = values.get('draft')
        if mode not in ('straight_line', 'held'):
            raise Problem(422, 'invalid_choice', 'Choose to show the straight line as a draft or to hold the comparison.')
        return {'draft': mode}
    if station == 'chart':
        points = values.get('points')
        if not isinstance(points, list) or not 1 <= len(points) <= 8 or any(not isinstance(p, str) or not p.strip() or len(p) > 400 for p in points):
            raise Problem(422, 'invalid_points', 'Keep between one and eight points, each a sentence of at most 400 characters.')
        return {'points': [p.strip() for p in points]}
    kind, past = values.get('kind'), values.get('past')
    if station == 'scope':
        decision = values.get('decision')
        if kind not in ('service_line', 'business_unit') or past not in ('leave', 'restate') or decision not in (None, 'asked'):
            raise Problem(422, 'invalid_choice', 'Say what the change is and what happens to past months.')
        effective = values.get('effective_from')
        if effective is not None and (not isinstance(effective, str) or len(effective) != 10):
            raise Problem(422, 'invalid_date', 'Give the date the change starts.')
        name = (values.get('name') or '').strip()[:120] if isinstance(values.get('name'), str) else ''
        # who else must agree to a reporting change is not set (PSL to confirm), so a request is only ever asked here, never decided
        return {'kind': kind, 'past': past, 'decision': 'asked', 'effective_from': effective, 'name': name or None}
    raise Problem(422, 'invalid_station', 'Choose a station.')


def _save(actor, work, body):
    station = body['station']
    if not (finance_lead(actor, work.case) or can(actor, work.case, 'bu.review')):
        raise PermissionDenied
    if station != 'scope':
        state = native.report(work, actor)
        if state['stage'] in ('source_review', 'calculate', 'result_review', 'historical_review'):
            raise Problem(409, 'not_here', 'The totals have to be reviewed first.')
    if station == 'chart' and not records.saved(work, 'ytd'):
        raise Problem(409, 'not_here', 'Save the year to date first.')
    row = records.save(actor, work, station, _clean(station, body['values']))
    return recorded(work, row)


def _review_report(actor, work, body):
    verdict, note = body['verdict'], (body.get('note') or '').strip()
    if not can(actor, work.case, 'bu.review'):
        raise PermissionDenied
    if verdict == 'return' and not note:
        raise Problem(422, 'note_needed', 'Tell the Finance Lead what to change.')
    if not records.saved(work, 'chart'):
        raise Problem(409, 'not_here', 'The chart and commentary have not been saved yet.')
    # 19 Dec 2026: the current Finance Lead may review the report she saved; the review records it.
    own = finance_lead_self_review(actor, work.case, [records.saved(work, 'chart').actor_id], True, 'Someone else saves the report.')
    row = records.save(actor, work, 'report_review', {'verdict': verdict, 'note': note or None, **own})
    if verdict == 'return':
        records.save(actor, work, 'chart', {**records.values_of(records.saved(work, 'chart')), 'returned': True})
    return recorded(work, row)


def _publish_report(actor, work, body):
    flags = saved_flags(work, SAVES)
    if not (flags['ytd'] and flags['chart'] and flags['report_review']):
        raise Problem(409, 'not_ready', 'The report has to be saved and reviewed before it is published.')
    row = native.human_action(actor, work.pk, body['expected_revision'], body['case_revision'], 'publish', {})
    return recorded(work, row)
