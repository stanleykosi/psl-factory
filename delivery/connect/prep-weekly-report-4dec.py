"""Demo prep (run once, morning of the demo, before the audience arrives).

Starts one weekly client report as the project manager and lets the factory prepare it, so it sits at
"Awaiting PMO Lead review" for Kemi to approve live. The Start report screen cannot choose the report template yet,
so a report started on screen stops at "Report template needed". This script chooses the template and narrative
exactly as the screen would, through the same API.

Run from the backend folder, against the demo database (never against another one):

  cd /Users/Hunchoo/psl-factory-worktrees/be-real
  PGDATABASE=psl_demo6 PGUSER=psl PGHOST=127.0.0.1 PGPORT=55433 PSL_ENV=development \
    /Users/Hunchoo/psl-factory/.venv/bin/python manage.py shell -c "exec(open('/Users/Hunchoo/psl-factory/delivery/connect/prep-weekly-report-4dec.py').read())"

It prints the work number to open. Safe to run once per project; a second run starts a second report.
"""
import json
import uuid

from django.contrib.auth import get_user_model
from django.test import Client

from apps.core.models import Case
from apps.workflows import factory_progress

PROJECT, PM = 'Kora Logistics', 'tunde.bello'      # Tunde drafts Kora's report
WEEK = ('2026-11-23T00:00:00+01:00', '2026-11-30T00:00:00+01:00')

client = Client(HTTP_HOST='localhost')
client.force_login(get_user_model().objects.get(username=PM + '@psl-demo.test'))
case = Case.objects.get(title__startswith=PROJECT)


def api(method, path, body=None):
    call = getattr(client, method)
    r = call('/api/v1/' + path, **({'data': json.dumps(body), 'content_type': 'application/json'} if body else {}))
    return r.status_code, r.json()


status, intake = api('get', 'projects/%s/weekly-report-intake' % case.pk)
template = next(t for t in intake['templates'] if t['name'] == 'Weekly client report')   # not the "(test template)"
narrative = max(intake['narratives'], key=lambda n: n['version'])
case.refresh_from_db()
status, started = api('post', 'work', {
    'line': 'pmo-weekly-report/v1', 'case_id': str(case.pk), 'case_revision': case.revision,
    'idempotency_key': str(uuid.uuid4()), 'reference': 'Weekly report, 23 to 30 November',
    'intake': {'inputs': {'template_id': template['id'], 'content_id': narrative['id'],
                          'start_at': WEEK[0], 'end_at': WEEK[1]}}})
print('start', status, started)
work = started['work_id']
for _ in range(8):                       # at most 8 factory steps
    if factory_progress.run_once(work_id=work) is None:
        break
status, item = api('get', 'work/%d' % work)
print('work', work, '->', item['status_label'], '|', item['next_step'])
