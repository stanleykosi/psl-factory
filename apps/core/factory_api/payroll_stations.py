"""The payroll line's work page as seven stations (FL6 Payroll costs boards, design engineer, 14 Dec 2026).

One read (GET /work/{id}/payroll-stations) and one write (POST /work/{id}/payroll-stations). Chidi has already done the work when a
station opens: the read lays Chidi's combined sheet, match and totals beside the people who decide them, each from the native payroll
records. The write calls the same native services the Django payroll pages call (factory_payroll.human_action: the HR receipt, the
reviews, publication), as the person pressing, so every permission, authority and independence check those services make still applies.

Privacy is decided here, on the server, per reader. The payroll visibility setting names the admitted readers (the same check every
native private read makes). An admitted reader sees held rows by staff number and the totals by business unit. Every other reader of
this page sees counts and held row numbers only: no staff number, no pay, no business-unit totals and no reviewer's note. Counts are the
only thing derived from private rows for them.
"""
import json
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.core.evidence_access import public_evidence
from apps.core.services import add_evidence
from apps.finance import payroll as native, payroll_working
from apps.finance.hrfinance_models import HRHandoffRecord, HRReadSnapshot
from apps.finance.payroll_models import PayrollInput, PayrollReportReceipt, PayrollReview, PayrollReviewNote, PayrollRun
from apps.identity.services import can, require
from apps.policy.payroll_validators import AUTH, REPORT
from apps.policy.services import active_component, reference_values
from apps.workflows import factory_payroll, finance_station_records as records
from apps.workflows.finance_line_rows import PAYROLL_STAGES, finance_lead, saved_flags

from .commands import require_line
from .delivery import RESPONSE, recorded
from .http import BOOLEAN, DATETIME, ID, REVISION, TEXT, Problem, array, choice, endpoint, nullable, obj
from .reviews import VERSIONS
from .work import observed_work

DEFINITION = factory_payroll.DEFINITION
COUNT = {'type': 'integer', 'minimum': 0}
NOTE = {'type': 'string', 'maxLength': 2000}
MAX_HELD = 50
PURPOSE = choice('input', 'combine', 'match', 'aggregate')
SAVES = ('combine', 'match', 'bu_costs', 'other_costs')

HELD = obj({'row': COUNT, 'finding': TEXT, 'staff': nullable(TEXT)})
FILE = obj({'id': ID, 'provider': TEXT, 'version': COUNT, 'status': choice('complete', 'held'), 'people': nullable(COUNT),
            'control_total_matches': nullable(BOOLEAN), 'added_by': TEXT, 'added_at': DATETIME})
SHEET = obj({'run_id': ID, 'people': COUNT, 'complete': COUNT, 'held': COUNT, 'held_rows': array(HELD, limit=MAX_HELD)})
MATCH = obj({'run_id': ID, 'people': COUNT, 'matched': nullable(COUNT), 'held': COUNT, 'held_rows': array(HELD, limit=MAX_HELD)})
HR = obj({'snapshot_id': ID, 'sent_at': DATETIME, 'people': nullable(COUNT), 'received': BOOLEAN, 'can_confirm': BOOLEAN})
UNIT = obj({'unit': TEXT, 'amount': nullable(TEXT), 'staff': nullable(COUNT)})
TOTALS = obj({'run_id': ID, 'units': array(UNIT, limit=100), 'total': nullable(TEXT), 'staff': COUNT, 'held_staff': COUNT,
              'currency': TEXT})
REVIEW = obj({'purpose': PURPOSE, 'verdict': TEXT, 'by': TEXT, 'at': DATETIME, 'note': nullable(TEXT)})
DECISION = obj({'purpose': PURPOSE, 'subjects': array(ID, limit=2), 'can_decide': BOOLEAN, 'waiting_for': nullable(TEXT)})
RECIPIENT = obj({'name': TEXT, 'received': BOOLEAN, 'received_at': nullable(DATETIME)})
PUBLISH = obj({'can_publish': BOOLEAN, 'published': BOOLEAN, 'publication_id': nullable(ID), 'recipients': array(RECIPIENT, limit=40),
               'reviewed_by': nullable(TEXT), 'reviewed_at': nullable(DATETIME), 'publisher': nullable(TEXT), 'can_receive': BOOLEAN,
               'received': BOOLEAN})
SAVED = obj({'by': TEXT, 'at': DATETIME, 'values': {'type': 'object'}})
PERSON = obj({'name': TEXT, 'admitted': BOOLEAN, 'can_prepare': BOOLEAN, 'can_review': BOOLEAN, 'can_publish': BOOLEAN,
              'finance_lead': BOOLEAN})
READ = obj({
    'work_id': ID, 'expected_revision': REVISION, 'case_revision': REVISION, 'period': nullable(TEXT), 'currency': nullable(TEXT),
    'reviewer': nullable(TEXT), 'viewer': PERSON, 'view': choice('admitted', 'restricted', 'recipient'),
    'stage': nullable(TEXT), 'chidi_is': nullable(TEXT), 'waiting': nullable(TEXT),
    'files': array(FILE, limit=2), 'combined': nullable(SHEET), 'hr': nullable(HR), 'match': nullable(MATCH),
    'totals': nullable(TOTALS), 'decision': nullable(DECISION), 'reviews': array(REVIEW, limit=40), 'publish': nullable(PUBLISH),
    'saved': obj({key: nullable(SAVED) for key in SAVES}),
    'matched_by_unit': array(obj({'unit': TEXT, 'staff': COUNT}), limit=100),
}, optional=('matched_by_unit',))


def _name(user):
    return user.get_full_name() or user.get_username()


def _admitted(actor, request):
    try:
        native.access(request, actor, True)
    except (PermissionDenied, ValidationError):
        return False
    return True


def _held(run, admitted, kind):
    """Held rows of one working run by row number; the staff number only for an admitted reader."""
    table = payroll_working.rows(run.result, kind)
    rows = table['page'].paginator.object_list
    held = [{'row': r['position'], 'finding': '; '.join(r['findings']) or 'Needs review',
             'staff': r['employee'] if admitted else None} for r in rows if not r['ready']]
    return table, held[:MAX_HELD]


def _sheet(run, admitted):
    table, held = _held(run, admitted, 'combine')
    people = len({r['employee'] for r in table['page'].paginator.object_list})
    return {'run_id': run.pk, 'people': people, 'complete': table['ready'], 'held': table['held'], 'held_rows': held}


def _match(run, admitted):
    table, held = _held(run, admitted, 'match')
    return {'run_id': run.pk, 'people': table['total'], 'matched': table['matched'], 'held': table['held'], 'held_rows': held}


def _units(match_run):
    """Staff counted in each business unit from the matched rows (a count, never a name)."""
    seen = {}
    for row in match_run.result.get('rows', []):
        if row.get('match_status') == 'matched' and row.get('bu') and row.get('amount') is not None:
            seen.setdefault(row['bu'], set()).add(row['employee_id'])
    return {unit: len(people) for unit, people in seen.items()}


def _totals(aggregate, match_run):
    counts = _units(match_run)
    result = aggregate.result
    by_bu = result.get('by_bu') or {}
    request = aggregate.request.metadata
    held = len({r['employee_id'] for r in match_run.result.get('rows', []) if r.get('match_status') != 'matched' or r.get('amount') is None})
    units = [{'unit': unit, 'amount': None if amount is None else str(amount), 'staff': counts.get(unit)} for unit, amount in by_bu.items()]
    total = result.get('eligible_total')
    return {'run_id': aggregate.pk, 'units': units, 'total': None if total is None else str(total), 'staff': sum(counts.values()),
            'held_staff': held, 'currency': request['currency']}


def _file(item):
    meta = item.metadata
    rows = item.payload.get('rows') if isinstance(item.payload, dict) else None
    return {'id': item.pk, 'provider': item.provider, 'version': item.version, 'status': meta['status'],
            'people': None if rows is None else len({r['employee_id'] for r in rows}),
            'control_total_matches': None if not meta['accepted'] else 'source_control_unresolved' not in meta['codes'],
            'added_by': _name(item.actor), 'added_at': item.created_at}


def _reviews(request, admitted, work):
    out = []
    for review in PayrollReview.objects.filter(request=request).select_related('actor', 'input', 'run').order_by('pk'):
        purpose = 'input' if review.input_id else review.run.kind
        note = PayrollReviewNote.objects.filter(review=review).values_list('note', flat=True).first()
        out.append({'purpose': purpose, 'verdict': review.verdict, 'by': _name(review.actor), 'at': review.created_at,
                    'note': note if admitted else None})
    return out[-40:]


def _reviewer_name(case):
    try:
        value = reference_values(active_component(AUTH, case))[0]
        for item in value['assignments']:
            if 'match' in item['purposes']:
                from django.contrib.auth import get_user_model
                return _name(get_user_model().objects.get(pk=item['user_id']))
    except (PermissionDenied, ValidationError, KeyError, LookupError):
        pass
    return None


def _publisher_name(case):
    try:
        value = reference_values(active_component(AUTH, case))[0]
        for item in sorted(value['assignments'], key=lambda i: 'match' in i['purposes']):
            if 'publish' in item['purposes']:
                from django.contrib.auth import get_user_model
                return _name(get_user_model().objects.get(pk=item['user_id']))
    except (PermissionDenied, ValidationError, KeyError, LookupError):
        pass
    return None


def _recipients(work, publication):
    from django.contrib.auth import get_user_model
    try:
        ids = reference_values(active_component(REPORT, work.case))[0]['recipient_ids']
    except (PermissionDenied, ValidationError, KeyError):
        return []
    got = {r.actor_id: r.created_at for r in PayrollReportReceipt.objects.filter(publication=publication)} if publication else {}
    users = {u.pk: u for u in get_user_model().objects.filter(pk__in=ids)}
    return [{'name': _name(users[pk]), 'received': pk in got, 'received_at': got.get(pk)} for pk in ids if pk in users]


def _saved(work):
    out = {}
    for key in SAVES:
        row = records.saved(work, key)
        out[key] = None if row is None else {'by': _name(row.actor), 'at': row.created_at, 'values': records.values_of(row)}
    return out


def _decision(actor, work, state, panel, saved):
    """The review the reader may decide now: files and combined sheet at Combine the files, the match, the totals."""
    stage = state['stage'] if state else None
    purpose = {'input_review': 'input', 'combine_review': 'combine', 'match_review': 'match', 'aggregate_review': 'aggregate'}.get(stage)
    if purpose is None:
        return None
    if purpose in ('input', 'combine') and not saved['combine']:
        return {'purpose': purpose, 'subjects': [], 'can_decide': False, 'waiting_for': 'the payroll preparer to hand the files on'}
    if purpose == 'match' and not saved['match']:
        return {'purpose': purpose, 'subjects': [], 'can_decide': False, 'waiting_for': 'the payroll preparer to send the match'}
    subjects = _pending(work, state, purpose)
    return {'purpose': purpose, 'subjects': [s.pk for s in subjects], 'can_decide': bool(panel.get('can_review') and subjects),
            'waiting_for': None}


def _pending(work, state, purpose):
    """The native subjects of this decision that still have no current approval."""
    if purpose == 'input':
        items = PayrollInput.objects.defer('payload').filter(pk__in=state['inputs']['input_ids'])
    else:
        run = factory_payroll.run(work, purpose)
        items = [run] if run else []
    return [i for i in items if not (i.reviews.order_by('-pk').first() and i.reviews.order_by('-pk').first().verdict == 'approve')]


@endpoint(response=READ, summary='Read the payroll line’s seven stations for this reader: counts and row numbers, or rows for an admitted reader')
def read(request, work_id):
    actor = request.user
    work, row, _ = observed_work(actor, work_id)
    if work.definition != DEFINITION:
        raise PermissionDenied
    panel = row.get('payroll') or {}
    base = {'work_id': work.pk, 'expected_revision': work.revision, 'case_revision': work.case.revision, 'period': None, 'currency': None,
            'reviewer': _reviewer_name(work.case), 'stage': None, 'chidi_is': None, 'waiting': None, 'files': [], 'combined': None,
            'hr': None, 'match': None, 'totals': None, 'decision': None, 'reviews': [], 'publish': None, 'matched_by_unit': [],
            'saved': {key: None for key in SAVES}}
    if panel.get('recipient_only'):
        # a recipient of the published totals: the aggregate and their own receipt, nothing of the run
        return {**base, 'view': 'recipient', 'viewer': _person(actor, work, False, panel), 'stage': row.get('payroll_stage'),
                'totals': _published(work, panel), 'publish': _publish(actor, work, panel, factory_payroll.publication(work))}
    request_row = native.exact(work.case, native.PayrollRequest, factory_payroll.selected_request(work))
    admitted = _admitted(actor, request_row)
    state = _state(work, actor, admitted)
    saved = saved_flags(work, SAVES)
    view = 'admitted' if admitted else 'restricted'
    out = {**base, 'view': view, 'viewer': _person(actor, work, admitted, panel), 'period': request_row.metadata['period'],
           'currency': request_row.metadata['currency'], 'stage': state['stage'] if state else None}
    out['saved'] = _saved(work)
    inputs = json.loads(work.source_head.body)['inputs']
    out['files'] = [_file(i) for i in PayrollInput.objects.filter(pk__in=inputs['input_ids']).select_related('actor').order_by('provider')]
    combine, match, aggregate = (factory_payroll.run(work, kind) for kind in ('combine', 'match', 'aggregate'))
    combine_run = PayrollRun.objects.get(pk=combine.pk) if combine else None
    match_run = PayrollRun.objects.get(pk=match.pk) if match else None
    aggregate_run = PayrollRun.objects.get(pk=aggregate.pk) if aggregate else None
    if combine_run:
        out['combined'] = _sheet(combine_run, admitted)
    if inputs['hr_snapshot_id']:
        out['hr'] = _hr(actor, work, inputs['hr_snapshot_id'], state, panel)
    if match_run:
        out['match'] = _match(match_run, admitted)
        if admitted:
            out['matched_by_unit'] = [{'unit': unit, 'staff': n} for unit, n in sorted(_units(match_run).items())]
    reviews = _reviews(request_row, admitted, work)
    out['reviews'] = reviews
    approved_match = any(r['purpose'] == 'match' and r['verdict'] == 'approve' for r in reviews)
    if aggregate_run and match_run and admitted and approved_match:
        out['totals'] = _totals(aggregate_run, match_run)
    if admitted and state:
        out['decision'] = _decision(actor, work, state, panel, saved)
    elif state:
        out['decision'] = _decision(actor, work, state, {}, saved)
    stage = state['stage'] if state else None
    out['chidi_is'] = _chidi(stage, out['hr'])
    out['waiting'] = _waiting(stage, saved)
    if stage in ('publish', 'receipt', 'complete') or panel.get('publication'):
        published = factory_payroll.publication(work)
        out['publish'] = _publish(actor, work, panel, published)
    return out


def _state(work, actor, admitted):
    try:
        return factory_payroll.report(work, actor if admitted else None)
    except (PermissionDenied, ValidationError):
        return None


def _person(actor, work, admitted, panel):
    return {'name': _name(actor), 'admitted': admitted, 'can_prepare': bool(panel.get('can_advance')),
            'can_review': bool(panel.get('can_review')), 'can_publish': bool(panel.get('can_publish')),
            'finance_lead': finance_lead(actor, work.case)}


def _chidi(stage, hr):
    """What Chidi is doing now, when it is doing something."""
    if stage == 'input_review':
        return None
    if stage == 'combine':
        return 'lining the two files up by staff number'
    if stage == 'match':
        return None if hr and not hr['received'] else 'matching the people to HR’s staff list'
    if stage == 'aggregate':
        return 'adding up the staff cost by business unit'
    return None


def _waiting(stage, saved):
    if stage in ('input_review', 'combine_review') and saved['combine']:
        return 'the payroll reviewer to review the files and the combined sheet'
    if stage == 'match_review' and saved['match']:
        return 'the payroll reviewer to review the match'
    if stage == 'aggregate_review':
        return 'the payroll reviewer to review the totals'
    if stage == 'publish':
        return 'the payroll publisher to publish the totals'
    if stage == 'receipt':
        return 'each recipient to confirm they received the totals'
    return None


def _hr(actor, work, snapshot_id, state, panel):
    snapshot = HRReadSnapshot.objects.filter(pk=snapshot_id, contract__need__case=work.case).first()
    if snapshot is None:
        return None
    matcher = work.execution_actor
    received = HRHandoffRecord.objects.filter(snapshot_id=snapshot_id, actor=matcher, contract__need__case=work.case, kind='receipt').exists()
    rows = snapshot.payload.get('rows') if isinstance(snapshot.payload, dict) else None
    can_confirm = bool(not received and not work.cancel_requested and actor.pk == matcher.pk and can(actor, work.case, 'hrfinance.receive'))
    return {'snapshot_id': snapshot_id, 'sent_at': snapshot.created_at, 'people': None if rows is None else len(rows),
            'received': received, 'can_confirm': can_confirm}


def _published(work, panel):
    value = {'run_id': 0, 'units': [], 'total': None, 'staff': 0, 'held_staff': 0, 'currency': panel.get('currency') or ''}
    for unit, amount in (panel.get('totals') or {}).items():
        value['units'].append({'unit': unit, 'amount': None if amount is None else str(amount), 'staff': None})
    return value


def _publish(actor, work, panel, published):
    reviewer = PayrollReview.objects.filter(run__kind='aggregate', request_id=factory_payroll.selected_request(work),
                                                    verdict='approve').select_related('actor').order_by('-pk').first() if published or panel.get('can_publish') else None
    return {'can_publish': bool(panel.get('can_publish')), 'published': bool(published), 'publication_id': published.pk if published else None,
            'recipients': _recipients(work, published), 'reviewed_by': _name(reviewer.actor) if reviewer else None,
            'reviewed_at': reviewer.created_at if reviewer else None, 'publisher': _publisher_name(work.case),
            'can_receive': bool(panel.get('recipient_only') and panel.get('receipt') is None and published),
            'received': bool(panel.get('recipient_only') and panel.get('receipt') is not None)}


# --- the write ---------------------------------------------------------------------------------------------------------------

ACTIONS = {
    'hand_on': {'station': choice('combine', 'match')},
    'decide': {'verdict': choice('approve', 'return'), 'note': {**NOTE}},
    'remind': {},
    'publish': {},
    'save': {'station': choice('bu_costs', 'other_costs'), 'values': {'type': 'object'}},
}


def _reviewer_id(case):
    try:
        for item in reference_values(active_component(AUTH, case))[0]['assignments']:
            if 'match' in item['purposes']:
                return item['user_id']
    except (PermissionDenied, ValidationError, KeyError, LookupError):
        pass
    return None


def _remind(actor, work):
    """The preparer's nudge: one internal alert for the payroll reviewer (core/alerts shows it), only while a review is waiting on them."""
    if work.cancel_requested or not _can_advance(actor, work):
        raise PermissionDenied
    stage = factory_payroll.report(work, actor)['stage']
    to = _reviewer_id(work.case)
    if stage not in ('input_review', 'combine_review', 'match_review', 'aggregate_review') or to is None:
        raise Problem(409, 'not_here', 'Nothing is waiting for the reviewer now.')
    row = records.save(actor, work, 'reminder', {'to': to, 'stage': stage})
    return recorded(work, row)


def _evidence(actor, work):
    """The review proof the native review asks for: a metadata-only record that the decision was made on this page."""
    existing = public_evidence(work.case.evidence.filter(kind='payroll_review')).order_by('-pk').first()
    if existing is not None:
        return existing
    return add_evidence(actor, work.case_id, 'payroll_review', 'Decision recorded on the payroll stations page. No payroll values.',
                        'psl:payroll-stations/v1')


def _fresh(work):
    work.refresh_from_db()
    work.case.refresh_from_db(fields=['revision'])
    return work.revision, work.case.revision


@endpoint(method='POST', request={'oneOf': [obj({'action': {'const': action}, **VERSIONS, **fields}, optional=('note',) if action == 'decide' else ())
                                           for action, fields in ACTIONS.items()]},
          response=RESPONSE, summary='Hand the files or the match on, decide a review, publish the totals, or save the staff costs')
def act(request, work_id, *, body):
    actor = request.user
    work = require_line(actor, work_id, DEFINITION)
    action = body['action']
    if action == 'hand_on':
        return _hand_on(actor, work, body)
    if action == 'decide':
        return _decide(actor, work, body)
    if action == 'remind':
        return _remind(actor, work)
    if action == 'publish':
        row = factory_payroll.human_action(actor, work.pk, body['expected_revision'], body['case_revision'], 'publish', {})
        return recorded(work, row)
    return _save(actor, work, body)


def _hand_on(actor, work, body):
    """The preparer hands the files (Combine the files) or the match (Match to HR) to the reviewer, and records who and when."""
    station = body['station']
    state = factory_payroll.report(work, actor)
    stage = state['stage']
    if work.cancel_requested or not _can_advance(actor, work):
        raise PermissionDenied
    if station == 'combine' and stage not in ('input_review', 'combine', 'combine_review'):
        raise Problem(409, 'not_here', 'The files have already been handed on.')
    if station == 'match':
        if stage not in ('match', 'match_review'):
            raise Problem(409, 'not_here', 'The match is not ready to send.')
        inputs = state['inputs']
        snapshot = inputs['hr_snapshot_id']
        if snapshot and not HRHandoffRecord.objects.filter(snapshot_id=snapshot, actor=work.execution_actor, kind='receipt').exists():
            proof = public_evidence(work.case.evidence.filter(kind='hr_disclosure_decision')).order_by('-pk').first()
            if proof is None:
                raise Problem(409, 'no_hr_proof', 'HR’s decision on this staff list is not on file yet.')
            expected, case_expected = _fresh(work)
            factory_payroll.human_action(actor, work.pk, expected, case_expected, 'receive_hr', {'snapshot_id': snapshot, 'evidence_id': proof.pk})
    with transaction.atomic():
        row = records.save(actor, work, station, {'handed_on': True})
    _fresh(work)
    return recorded(work, row)


def _can_advance(actor, work):
    from apps.workflows.factory_views import permitted
    return permitted(actor, work, 'factory.execute')


def _decide(actor, work, body):
    verdict, note = body['verdict'], (body.get('note') or '').strip()
    if verdict == 'return' and not note:
        raise Problem(422, 'note_needed', 'Tell the preparer what to change.')
    state = factory_payroll.report(work, actor)
    saved = saved_flags(work, SAVES)
    purpose = {'input_review': 'input', 'combine_review': 'combine', 'match_review': 'match', 'aggregate_review': 'aggregate'}.get(state['stage'])
    if purpose is None:
        raise Problem(409, 'not_here', 'There is nothing to decide on this run now.')
    if purpose in ('input', 'combine') and not saved['combine'] or purpose == 'match' and not saved['match']:
        raise Problem(409, 'not_ready', 'The preparer has not handed this on yet.')
    subjects = _pending(work, state, purpose)
    if not subjects:
        raise Problem(409, 'not_here', 'This has already been decided.')
    last = None
    for item in subjects:
        proof = _evidence(actor, work)
        expected, case_expected = _fresh(work)
        values = {'kind': 'input' if purpose == 'input' else 'run', 'subject_id': item.pk, 'verdict': verdict,
                  'operation_key': f'stations-{item.pk}-{verdict}-{timezone.now().timestamp():.6f}', 'evidence_id': proof.pk,
                  'note': note or None}
        last = factory_payroll.human_action(actor, work.pk, expected, case_expected, 'review', values)
    if verdict == 'return':
        # the preparer changes it and hands it on again: the earlier hand-on no longer stands
        station = 'combine' if purpose in ('input', 'combine') else 'match'
        records.save(actor, work, station, {'handed_on': False, 'returned': True})
    return recorded(work, last)


def _save(actor, work, body):
    station, values = body['station'], body['values']
    if not (finance_lead(actor, work.case) or can(actor, work.case, 'payroll.review')):
        raise PermissionDenied
    require(actor, work.case, 'payroll.read')
    state = _state(work, None, False)
    if not state or PAYROLL_STAGES.index(state['stage']) < 8:
        raise Problem(409, 'not_here', 'The totals have to be published first.')
    if station == 'other_costs' and not records.saved(work, 'bu_costs'):
        raise Problem(409, 'not_here', 'Add the BU staff costs first.')
    clean = _clean(station, values)
    row = records.save(actor, work, station, clean)
    return recorded(work, row)


def _amount(value):
    if value is None or value == '':
        return None
    try:
        number = Decimal(str(value))
    except Exception:
        raise Problem(422, 'invalid_amount', 'Enter the amount as a number.') from None
    if not number.is_finite() or number < 0:
        raise Problem(422, 'invalid_amount', 'Enter the amount as a number, not below zero.')
    return str(number)


def _clean(station, values):
    """Only what a person may save: their choice and a pool amount; never a rule PSL has not set (those stay 'PSL to confirm')."""
    if station == 'bu_costs':
        choice_ = values.get('timing')
        if choice_ not in ('approved_totals', 'wait_for_publishing'):
            raise Problem(422, 'invalid_choice', 'Choose to use the approved totals or to wait for publishing.')
        return {'timing': choice_}
    return {'pool': _amount(values.get('pool'))}
