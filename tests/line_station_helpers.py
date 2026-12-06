"""Reads a work item's own stations and next step from its real records (6 Dec 2026, apps/workflows/line_stations)."""
from apps.core.factory_api.work import panels_for
from apps.workflows import line_stations
from apps.workflows.factory_views import presentation


def walk(test, actor, work):
    """(current station, {key: status}, next step for `actor`, next step for a reader with nothing to do) on the tracking read."""
    work.refresh_from_db()
    test.client.force_login(actor)
    reply = test.client.get(f'/api/v1/work/{work.pk}/tracking')
    test.assertEqual(reply.status_code, 200, reply.content)
    line = reply.json()['line']
    test.assertIsNotNone(line)
    row = presentation(actor, work, include_progress=True)
    panels = {panel['key'] for panel in panels_for(work, row)[0]}
    other = line_stations.next_step(work, {**row, 'needs_me': False}, line['current_station'], panels)
    return line['current_station'], {s['key']: s['status'] for s in line['stations']}, line['next_step'], other
