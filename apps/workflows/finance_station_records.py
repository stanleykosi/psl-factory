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

ACTION = 'factory.station_recorded'
PPE, FORECAST, SCHEDULES = 'finance-ppe/v1', 'finance-forecast/v1', 'finance-schedules/v1'
# the grants a person needs to record each station (all of them: the first is the one the case is locked on)
STATIONS = {
    PPE: {'register': ('ppe.capture', 'evidence.add')},
    FORECAST: {'inputs': ('finance.forecast.capture',), 'opening': ('finance.forecast.capture',)},
    SCHEDULES: {'inventory': ('schedules.prepare',), 'requests': ('schedules.prepare',), 'reminder': ('schedules.prepare',)},
}
# a station is recorded only after the ones before it
BEFORE = {(FORECAST, 'opening'): 'inputs', (SCHEDULES, 'requests'): 'inventory', (SCHEDULES, 'reminder'): 'requests'}
REQUEST_LIMIT = 1000
MONTHLY = ('separate', 'existing_output')


def records(work, station):
    """The recordings of this station for the work's current intake, newest first."""
    return Audit.objects.filter(case_id=work.case_id, action=ACTION, data__work=work.pk, data__station=station,
                                data__source=work.source_head_id).select_related('actor').order_by('-pk')


def latest(work, station):
    return records(work, station).first()


def said(row):
    """Who recorded it and when, for a station's receipt."""
    if row is None:
        return None
    return {'by': row.actor.get_full_name() or row.actor.username, 'at': row.created_at, 'note': row.data.get('note', ''),
            'payload': row.data.get('payload') or {}}


def holds(actor, case, *actions):
    try:
        for action in actions:
            require(actor, case, action)
    except PermissionDenied:
        return False
    return True


def may_record(actor, work, station):
    return actor is not None and holds(actor, work.case, 'case.read', *STATIONS[work.definition][station])


def _owner(case, owner_id):
    from django.contrib.auth import get_user_model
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
            if key not in keys or key in seen or key not in owners or not isinstance(text, str) or not text.strip() or len(text) > REQUEST_LIMIT:
                raise ValidationError('Each request needs a schedule that has an owner, and words (up to 1,000 characters).')
            seen.add(key)
            out.append({'schedule': key, 'owner_id': owners[key], 'text': text.strip()})
        return {'requests': out}
    sent = {r['schedule'] for r in (said(latest(work, 'requests')) or {}).get('payload', {}).get('requests', [])}
    asked = given.get('schedules')
    if set(given) != {'schedules'} or not isinstance(asked, list) or not asked or not set(asked) <= sent:
        raise ValidationError('Remind only owners a request was sent to.')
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
    event(actor, case, ACTION, work=work.pk, station=station, source=work.source_head_id, revision=work.revision, note=note.strip(), payload=body)
    work.revision += 1
    work.save(update_fields=['revision', 'updated_at'])
    from .factory_progress import wake_waiting
    wake_waiting(work.pk)
    return work
