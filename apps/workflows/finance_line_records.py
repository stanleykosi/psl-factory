"""A Finance person's recorded step on a station that has no native record of its own (14 Dec 2026, FL4 Fixed assets, FL5 Schedules,
FL8 Cash forecast boards).

Chidi has already done the reading when a station opens; the person checks it and records that they did. That record is an Audit row
('factory.station_recorded') naming the work, the station, the person, the time and the exact intake it was recorded against, so a
corrected intake clears it and the station is walked again. Nothing here approves, calculates or moves cash: the native services keep
those. The page's own Finance permission (the grant the station needs) is checked on the record, as the other native commands do.
"""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.core.models import Audit
from apps.core.services import event, lock_case
from apps.identity.services import require

from . import finance_forecast_records as forecast_records

ACTION = 'factory.station_recorded'
DELIVERY, REMINDER, REPLY = 'factory.schedule_request', 'factory.schedule_reminder', 'factory.schedule_reply'
REPLY_LIMIT = 4000
PPE, FORECAST, SCHEDULES = 'finance-ppe/v1', 'finance-forecast/v1', 'finance-schedules/v1'
# the grants a person needs to record each station (all of them: the first is the one the case is locked on)
STATIONS = {
    PPE: {'register': ('ppe.capture', 'evidence.add')},
    FORECAST: {'inputs': ('finance.forecast.capture',), 'opening': ('finance.forecast.capture',),
               'release': ('finance.publish', 'finance.read'), 'roll': ('finance.forecast.capture', 'finance.read')},
    SCHEDULES: {'inventory': ('schedules.prepare',), 'requests': ('schedules.prepare',), 'reminder': ('schedules.prepare',)},
}
# a station is recorded only after the ones before it
BEFORE = {(FORECAST, 'opening'): 'inputs', (FORECAST, 'roll'): 'release', (SCHEDULES, 'requests'): 'inventory', (SCHEDULES, 'reminder'): 'requests'}
REQUEST_LIMIT = 1000
MONTHLY = ('separate', 'existing_output')


def records(work, station):
    """The recordings of this station for the work's current intake, newest first."""
    return Audit.objects.filter(case_id=work.case_id, action=ACTION, data__work=work.pk, data__station=station,
                                data__source=work.source_head_id).select_related('actor').order_by('-pk')


def latest(work, station):
    return records(work, station).first()


def _original(row):
    original = row
    while original.data.get('carried_from'):
        original = Audit.objects.select_related('actor').get(
            case_id=row.case_id, action=ACTION, pk=original.data['carried_from'], pk__lt=original.pk,
            data__work=row.data['work'], data__station=row.data['station'])
    return original


def said(row):
    """Who recorded it and when, for a station's receipt."""
    if row is None:
        return None
    original = _original(row)
    return {'by': original.actor.get_full_name() or original.actor.username, 'at': original.created_at, 'note': row.data.get('note', ''),
            'payload': row.data.get('payload') or {}}


def holds(actor, case, *actions):
    try:
        for action in actions:
            require(actor, case, action)
    except PermissionDenied:
        return False
    return True


def may_record(actor, work, station):
    from .factory import access
    if actor is None:
        return False
    try:
        access(actor, work.case, 'factory.read', work.definition)
    except PermissionDenied:
        return False
    return holds(actor, work.case, *STATIONS[work.definition][station])


def _owner(case, owner_id):
    from django.contrib.auth import get_user_model
    if isinstance(owner_id, str) and owner_id.isascii() and owner_id.isdigit() and len(owner_id) <= 19:
        owner_id = int(owner_id)
    if type(owner_id) is not int or not -(2**63) <= owner_id < 2**63:
        raise ValidationError('Choose a valid schedule owner.', code='invalid_station_payload')
    user = get_user_model().objects.filter(pk=owner_id, is_active=True, grant__case=case, grant__active=True).distinct().first()
    if user is None:
        raise ValidationError('Choose a person who works on this case.')
    return user


def inventory_keys(work, actor):
    from . import factory_schedules as native
    body = native.source(work, actor, False)[3]
    return {row['key']: row for row in body.get('schedules', [])}


def payload_for(actor, work, station, given):
    """The typed part of a recording, checked here; a key the station does not take is refused."""
    given = given if isinstance(given, dict) else {}
    if work.definition == FORECAST and station != 'release' and station != 'roll':
        return (forecast_records.inputs_payload if station == 'inputs' else forecast_records.opening_payload)(actor, work, given)
    if work.definition == FORECAST:
        return (forecast_records.release_payload if station == 'release' else forecast_records.roll_payload)(actor, work, given)
    if work.definition != SCHEDULES:
        if given:
            raise ValidationError('This station records nothing but your check.')
        return {}
    keys = inventory_keys(work, actor)
    if station == 'inventory':
        owners, monthly = given.get('owners', {}), given.get('monthly_performance')
        if set(given) - {'owners', 'monthly_performance'} or not isinstance(owners, dict) or set(owners) - set(keys):
            raise ValidationError('Choose owners only for schedules in the inventory.')
        if monthly is not None and monthly not in MONTHLY:
            raise ValidationError('Choose whether monthly performance reporting is handled separately or kept with the accounts.')
        for owner_id in owners.values():
            _owner(work.case, owner_id)
        return {'owners': {key: int(value) for key, value in owners.items()}, 'monthly_performance': monthly}
    chosen = (said(latest(work, 'inventory')) or {}).get('payload', {})
    owners = {key: row['owner_id'] for key, row in keys.items() if row['owner_id']} | {k: int(v) for k, v in chosen.get('owners', {}).items()}
    if station == 'requests':
        items = given.get('requests')
        if set(given) != {'requests'} or not isinstance(items, list) or not items or len(items) > 100:
            raise ValidationError('Write a request for each owner.')
        out, seen = [], set()
        for item in items:
            key, text = item.get('schedule') if isinstance(item, dict) else None, item.get('text') if isinstance(item, dict) else None
            if isinstance(key, (list, dict)):
                raise ValidationError('Supply a single schedule key.', code='invalid_station_payload')
            if key not in keys or key in seen or key not in owners or not isinstance(text, str) or not text.strip() or len(text) > REQUEST_LIMIT:
                raise ValidationError('Each request needs a schedule that has an owner, and words (up to 1,000 characters).')
            seen.add(key)
            if not holds(_owner(work.case, owners[key]), work.case, 'case.read', 'factory.read', 'evidence.add'):
                raise ValidationError('Choose an owner who can open this work and answer the request.')
            out.append({'schedule': key, 'owner_id': owners[key], 'text': text.strip()})
        return {'requests': out}
    sent = {r['schedule'] for r in (said(latest(work, 'requests')) or {}).get('payload', {}).get('requests', [])}
    asked = given.get('schedules')
    if isinstance(asked, list) and any(not isinstance(key, str) for key in asked):
        raise ValidationError('Supply schedule keys as text.', code='invalid_station_payload')
    if set(given) != {'schedules'} or not isinstance(asked, list) or not asked or not set(asked) <= sent:
        raise ValidationError('Remind only owners a request was sent to.')
    current = deliveries(work, actor)
    if not set(asked) <= current.keys():
        raise ValidationError('Send a new request to the current owner before reminding them.')
    if set(asked) & set(replies(work, current)):
        raise ValidationError('Remind only owners who have not answered.')
    return {'schedules': sorted(set(asked))}


@transaction.atomic
def record(actor, work_id, expected, case_expected, station, note='', payload=None):
    from .factory import access
    from .models import FactoryWork as Work
    work = Work.objects.select_for_update(of=('self',)).select_related('case', 'source_head', 'actor').filter(pk=work_id).first()
    if work is None or work.definition not in STATIONS or station not in STATIONS[work.definition]:
        raise ValidationError('This line has no such station to record.')
    access(actor, work.case, 'factory.read', work.definition)
    case = lock_case(actor, work.case_id, STATIONS[work.definition][station][0], case_expected)
    for action in STATIONS[work.definition][station][1:]:
        require(actor, case, action)
    work.case = case
    if type(expected) is not int or work.revision != expected or work.cancel_requested or work.status in ('cancelled', 'followup_needed'):
        raise ValidationError('STALE_VERSION: refresh the work before recording this station.')
    before = BEFORE.get((work.definition, station))
    if before and latest(work, before) is None:
        raise ValidationError('Record the station before this one first.')
    if not isinstance(note, str) or len(note) > 2000:
        raise ValidationError('Keep the note under 2,000 characters.')
    body = payload_for(actor, work, station, payload)
    if work.definition == FORECAST and station in ('inputs', 'opening'):
        from apps.finance.month_forecast import apply_inputs
        other = 'opening' if station == 'inputs' else 'inputs'
        prior = latest(work, other)
        carried = dict(prior.data.get('payload') or {}) if prior else {}
        carried.pop('added', None)
        carried.pop('scheduled', None)
        inputs, opening = (body, carried) if station == 'inputs' else (carried, body)
        if apply_inputs(actor, work, forecast_records.scenario_of(work, actor), inputs, opening):
            case = work.case
            if prior:
                original = _original(prior)
                event(original.actor, case, ACTION, work=work.pk, station=other, source=work.source_head_id,
                      revision=work.revision, note=prior.data.get('note', ''), payload=carried,
                      carried_from=original.pk, carried_by=actor.pk)
    event(actor, case, ACTION, work=work.pk, station=station, source=work.source_head_id, revision=work.revision, note=note.strip(), payload=body)
    if work.definition == SCHEDULES and station == 'requests':
        # delivered, not just recorded: each owner's alert is read from these rows (request_alerts), and the receipt shows when
        sent = deliveries(work, actor)
        for item in body['requests']:
            old = sent.get(item['schedule'])
            # The same words already sit with the same owner, so their answer still counts: nothing is sent to them again.
            if old and (old.data['to'], old.data['text']) == (item['owner_id'], item['text']):
                continue
            event(actor, case, DELIVERY, work=work.pk, schedule=item['schedule'], to=item['owner_id'], text=item['text'], source=work.source_head_id)
    if work.definition == SCHEDULES and station == 'reminder':
        sent = deliveries(work, actor)
        for key in body['schedules']:
            event(actor, case, REMINDER, work=work.pk, schedule=key, to=sent[key].data['to'], request=sent[key].pk, source=work.source_head_id,
                  text='A reminder: ' + sent[key].data['text'])
    work.revision += 1
    work.save(update_fields=['revision', 'updated_at', 'source_head', 'status', 'finding'])
    from .factory_progress import wake_waiting
    wake_waiting(work.pk)
    return work


# --- the owners' side of a schedule request ---------------------------------------------------------------------------------------

def delivery_key(audit):
    from apps.documents.contracts import digest
    return digest(['schedule_request', audit.pk])


def deliveries(work, actor=None):
    """The latest request sent for each schedule of this intake: {schedule: Audit}."""
    out = {}
    for row in Audit.objects.filter(case_id=work.case_id, action=DELIVERY, data__work=work.pk, data__source=work.source_head_id).order_by('pk'):
        out[row.data['schedule']] = row
    if not out:
        return out
    # Every intervening reassignment withdraws a delivery permanently, even
    # when a later inventory restores its recipient or clears the override.
    defaults = None
    first = min(row.pk for row in out.values())
    for inventory in records(work, 'inventory').filter(pk__gt=first).order_by('pk'):
        owners = (inventory.data.get('payload') or {}).get('owners', {})
        for key, row in list(out.items()):
            if row.pk > inventory.pk:
                continue
            if key not in owners and defaults is None:
                defaults = {k: item['owner_id'] for k, item in inventory_keys(work, actor).items()}
            if owners.get(key, (defaults or {}).get(key)) != row.data['to']:
                del out[key]
        if not out:
            break
    return out


def replies(work, sent=None):
    """The latest reply on each schedule's request: {schedule: Audit}."""
    if sent is None:
        sent = deliveries(work)
    out = {}
    for row in Audit.objects.filter(case_id=work.case_id, action=REPLY, data__work=work.pk).select_related('actor').order_by('pk'):
        if sent.get(row.data['schedule']) is not None and row.data.get('request') == sent[row.data['schedule']].pk:
            out[row.data['schedule']] = row
    return out


def request_alerts(actor):
    """In-app alerts for the owners a request was sent to (the latest per schedule), until they have answered it."""
    from .models import FactoryWork
    from .factory import access
    rows, seen, active = [], set(), {}
    for audit in Audit.objects.filter(action__in=(DELIVERY, REMINDER), data__to=actor.pk).select_related('case').order_by('-pk')[:60]:
        ident = (audit.data['work'], audit.data['schedule'])
        if ident in seen:
            continue
        work_id, schedule = ident
        if work_id not in active:
            work = FactoryWork.objects.filter(pk=work_id, case=audit.case, definition=SCHEDULES,
                                              cancel_requested=False).exclude(status__in=('verified', 'cancelled', 'followup_needed')).first()
            active[work_id] = {}
            if work and holds(actor, audit.case, 'case.read', 'evidence.add'):
                try:
                    access(actor, audit.case, 'factory.read', SCHEDULES)
                except PermissionDenied:
                    continue
                active[work_id] = deliveries(work, actor)
        sent = active[work_id].get(schedule)
        if not sent or sent.data['to'] != actor.pk or sent.pk != audit.data.get('request', audit.pk):
            continue
        seen.add(ident)
        if Audit.objects.filter(case=audit.case, action=REPLY, data__request=sent.pk).exists():
            continue
        rows.append({'key': delivery_key(audit), 'label': f'{"Reminder" if audit.action == REMINDER else "Evidence asked of you"}: {audit.data["schedule"]}', 'subject': audit.case.title,
                     'detail': audit.data['text'][:200], 'url': f'/work/{audit.data["work"]}', 'group': 'action', 'at': audit.created_at,
                     'target_kind': 'work', 'api_url': f'/api/v1/work/{audit.data["work"]}'})
    return rows[:20]


@transaction.atomic
def reply(actor, work_id, schedule, note):
    """An owner answers the request sent to them: their words are kept as evidence on the case and the waiting station picks it up."""
    import json

    from apps.core.services import add_evidence
    from .factory import access
    from .models import FactoryWork as Work
    work = Work.objects.select_for_update(of=('self',)).select_related('case', 'source_head').filter(pk=work_id, definition=SCHEDULES).first()
    if work is None:
        raise ValidationError('This line has no such request.')
    access(actor, work.case, 'factory.read', SCHEDULES)
    case = lock_case(actor, work.case_id, 'evidence.add')
    require(actor, case, 'case.read')
    sent = deliveries(work, actor).get(schedule)
    if sent is None or sent.data['to'] != actor.pk:
        raise PermissionDenied('This request was not sent to you.')
    if work.cancel_requested or work.status in ('cancelled', 'followup_needed'):
        raise ValidationError('This work has stopped.')
    if not isinstance(note, str) or not note.strip() or len(note) > REPLY_LIMIT:
        raise ValidationError(f'Write your answer, up to {REPLY_LIMIT:,} characters.')
    evidence = add_evidence(actor, case.pk, 'schedule_reply', json.dumps({'schedule': schedule, 'work': work.pk, 'note': note.strip()}, sort_keys=True),
                            f'schedule-request:{work.pk}:{schedule}')
    event(actor, case, REPLY, work=work.pk, schedule=schedule, evidence_id=evidence.pk, request=sent.pk, note=note.strip())
    work.revision += 1
    work.save(update_fields=['revision', 'updated_at'])
    from .factory_progress import wake_waiting
    wake_waiting(work.pk)
    return work
