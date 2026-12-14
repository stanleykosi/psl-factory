"""What a person saved at a Finance station that no native record holds yet (FL6 Payroll costs, FL7 Business-unit report; 14 Dec 2026).

The boards end some stations with "Records <name> and the time": a person's confirmation or draft of values (a hand-off to the
reviewer, the components that count as staff cost, the commentary on a chart). Those live as audit events, so who saved what and
when is never lost and a later save does not erase the earlier one: the latest is the current one, the rest stay in the history.
Nothing here decides anything: a save is a person's own words and figures, and the station that reads it says so.
"""
from apps.core.models import Audit
from apps.core.services import event

ACTION = 'factory.finance_station'


def saved(work, station):
    """The latest save at this station for this work (an Audit row: .actor, .created_at, .data['values']), or None."""
    return (Audit.objects.filter(case_id=work.case_id, action=ACTION, data__work=work.pk, data__station=station)
            .select_related('actor').order_by('-pk').first())


def history(work, station):
    return list(Audit.objects.filter(case_id=work.case_id, action=ACTION, data__work=work.pk, data__station=station)
                .select_related('actor').order_by('pk'))


def save(actor, work, station, values):
    return event(actor, work.case, ACTION, work=work.pk, station=station, values=values)


def values_of(row):
    return (row.data.get('values') or {}) if row is not None else {}


def reminders_for(actor):
    """Alert rows for a payroll reviewer a preparer has nudged (the latest nudge per work). No payroll values, only that a review waits."""
    from apps.documents.contracts import digest
    rows, seen = [], set()
    for audit in (Audit.objects.filter(action=ACTION, data__station='reminder', data__values__to=actor.pk)
                  .select_related('case').order_by('-pk')[:20]):
        work = audit.data.get('work')
        if work in seen:
            continue
        seen.add(work)
        rows.append({'key': digest(['finance_reminder', audit.pk]), 'label': 'Payroll costs are waiting for your review',
                     'subject': audit.case.title, 'detail': '', 'url': f'/work/{work}', 'group': 'action', 'at': audit.created_at,
                     'target_kind': 'work', 'api_url': f'/api/v1/work/{work}'})
    return rows
