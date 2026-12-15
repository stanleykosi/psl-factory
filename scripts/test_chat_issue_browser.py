"""Disposable Railway rehearsal. From /app run python scripts/test_chat_issue_browser.py."""
import json
import os
import re
import secrets
import select
import socket
import subprocess
import sys
import time
from contextlib import ExitStack, contextmanager
from http.client import HTTPConnection
from pathlib import Path


class RehearsalFailure(Exception):
    pass


def check(condition, step):
    if not condition:
        raise RehearsalFailure(step)


db = os.environ.get('PGDATABASE', '')
if (os.environ.get('RAILWAY_SERVICE_NAME') != 'psl-chat-checks' or os.environ.get('PGHOST') != '/tmp'
        or not re.fullmatch(r'test_chat_browser_[0-9]+(?:_[0-9]+)*', db) or Path.cwd() != Path('/app')):
    sys.exit('Refusing to run outside the private checks service and its disposable database.')

# No provider environment, external delivery settings, test bypass or production credentials.
root = Path.cwd()
sys.path.insert(0, str(root))
base = {k: os.environ[k] for k in (
    'PATH', 'HOME', 'LANG', 'LC_ALL', 'LD_LIBRARY_PATH', 'VIRTUAL_ENV', 'PLAYWRIGHT_BROWSERS_PATH',
    'RAILWAY_SERVICE_NAME', 'PGHOST', 'PGDATABASE') if k in os.environ}
base.update(API_ORIGIN='http://127.0.0.1:3212', FRAME_FIXTURES='1', NEXT_TELEMETRY_DISABLED='1')
database = {k: os.environ[k] for k in ('PGPORT', 'PGUSER', 'PGPASSWORD') if k in os.environ}
os.environ.clear()
os.environ.update(base, **database, DJANGO_SETTINGS_MODULE='config.settings', PSL_ENV='development',
                  PSL_FRONTEND_ORIGINS='http://127.0.0.1:3213', PSL_SECRET_KEY=secrets.token_urlsafe(48))
os.environ.setdefault('PGPORT', '5432')


@contextmanager
def child(args, **options):
    proc = subprocess.Popen(args, stderr=subprocess.DEVNULL, **options)
    try:
        yield proc
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def server(stack, port, path, args, cwd, env):
    with socket.socket() as probe:
        check(probe.connect_ex(('127.0.0.1', port)) != 0, 'port already occupied')
    proc = stack.enter_context(child(args, cwd=cwd, env=env, stdout=subprocess.DEVNULL))
    deadline = time.monotonic() + 60
    while proc.poll() is None and time.monotonic() < deadline:
        conn = HTTPConnection('127.0.0.1', port, timeout=3)
        try:
            conn.request('GET', path)
            if conn.getresponse().status == 200 and proc.poll() is None:
                return
        except OSError:
            pass
        finally:
            conn.close()
        time.sleep(0.2)
    raise RehearsalFailure(f'loopback server {port} unavailable')


def main():
    import django
    django.setup()
    from django.contrib.auth import get_user_model
    from django.db import connection, transaction
    from apps.agents.assistant_models import AssistantTurn
    from apps.core.models import Case
    from apps.identity import role_work, teams
    from apps.identity.team_models import StaffMembership
    from apps.identity.services import require
    from apps.pmo.models import Issue, IssueFollowUp
    from apps.workflows import factory, factory_issues
    from apps.workflows.models import FactoryProgress, FactoryWork
    from tests.test_issue_line_end_to_end import Line
    from tests.test_lines_by_role import organisation, place
    from tests.test_pm_projects import name_roles

    with connection.cursor() as cur:
        cur.execute('SELECT current_database(), inet_server_addr() IS NULL')
        check(cur.fetchone() == (db, True), 'unexpected database or transport')
    users = get_user_model().objects
    check(not Case.objects.exists() and not users.exists(), 'requires empty test clone')
    with transaction.atomic():
        f = Line()
        f.setUp()
        check(f.case.synthetic, 'expected synthetic project')
        # Both participants are staff members named on the project. Only engineer.one
        # owns this issue. A separate team lead does not act for either participant.
        name_roles(f.actor, f.case, [{'role': 'PM', 'user_id': u.pk} for u in (f.actor, f.owner)])
        _, admin, home = organisation(f.case.tenant)
        team = teams.create_team(admin, home.pk, 'pmo-lead', 'Project management')
        place(admin, home, users.create_user('issue-test-lead'), 'pmo-lead', 'lead', team)
        fixture = {'project': str(f.case.pk)}
        for name, actor in [('pm', f.actor), ('owner', f.owner)]:
            place(admin, home, actor, 'pmo-lead', 'member', team)
            password = secrets.token_urlsafe(30)
            actor.set_password(password)
            actor.save(update_fields=['password'])
            fixture[name] = {'username': actor.username, 'password': password}
        pm, owner = (users.get(pk=u.pk) for u in (f.actor, f.owner))
        require(pm, f.case, 'issue.manage')
        require(owner, f.case, 'issue.own')
        require(owner, f.case, 'issue.work')
    print('Fixture ready. Two assigned members and a separate lead.', flush=True)

    with ExitStack() as stack:
        server(stack, 3212, '/health/', [sys.executable, 'manage.py', 'runserver', '127.0.0.1:3212', '--noreload'],
               root, os.environ.copy())
        server(stack, 3213, '/sign-in', ['node', 'node_modules/next/dist/bin/next', 'start', '-p', '3213', '-H', '127.0.0.1'],
               root / 'frontend', base)
        ui = stack.enter_context(child(['node', str(Path(__file__).with_suffix('.mjs'))], env=base,
                                       stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True))

        def advance(expected, data=None):
            ui.stdin.write(json.dumps(data or {}) + '\n')
            ui.stdin.flush()
            check(select.select([ui.stdout], [], [], 120)[0], 'browser timeout at ' + expected)
            event = json.loads(ui.stdout.readline(1024) or '{}')
            if 'failed' in event and re.fullmatch(r'[a-z0-9 -]{1,64}', event['failed']):
                raise RehearsalFailure('browser check failed at ' + event['failed'])
            check(event.get('step') == expected, 'unexpected browser exit at ' + expected)
            print('Browser passed', expected, flush=True)
            return event

        def turns(person):
            return AssistantTurn.objects.filter(conversation__actor=person, conversation__case=f.case,
                                                conversation__persona='tola', conversation__scope='project')
        advance('edited proposal', fixture)
        check(turns(pm).count() == 2 and not Issue.objects.exists() and not FactoryWork.objects.exists(),
              'proposal changed business state')
        receipt = advance('confirmed start')
        issue = Issue.objects.get(case=f.case)
        work = FactoryWork.objects.get(case=f.case, definition='pmo-issues/v1')
        check(issue.current.title == 'Empty CSV export' and issue.current.owner_id == owner.pk
              and issue.current.actor_id == pm.pk, 'incorrect issue or owner')
        check(work.pk == receipt['work'] == IssueFollowUp.objects.get(issue=issue).work_id
              and FactoryProgress.objects.filter(work=work).exists()
              and turns(pm).get(question='Confirm start').started_work_id == work.pk, 'incorrect work receipt')
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        task = factory_issues.tasks(work).get(status='open')
        check(work.status == 'waiting' and task.context['owner_id'] == owner.pk, 'missing owner wait')
        advance('owner review')
        issue.refresh_from_db()
        check(issue.current.acknowledged_at is None and turns(owner).count() == 1
              and turns(pm).get(question='Acknowledge this issue').operation['result']['status'] == 'On hold',
              'owner boundary or premature acknowledgement')
        advance('owner acknowledgement')
        issue.refresh_from_db()
        check(issue.current.acknowledged_at and issue.current.actor_id == owner.pk
              and turns(owner).get(question='Confirm issue update').started_work_id == work.pk, 'missing acknowledgement')
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        if work.status == 'waiting':
            advance('owner progress', {'progress': True})
            factory.run_until_wait(work.pk)
            work.refresh_from_db()
        check(work.status == 'verified' and Issue.objects.count() == 1 and FactoryWork.objects.count() == 1,
              'unexpected work or verification state')
        proof = factory_issues.verify(work, owner)
        check(proof['verified'] and proof['issue_id'] == issue.pk and proof['issue_resolution_verified'] is False,
              'incorrect verification scope')
        advance('verified readback', {'verified': True})
        # A separate assignment in the owner's home project must not be
        # available in the issue project, even to the same signed-in person.
        home.refresh_from_db()
        member = StaffMembership.objects.get(case=home, user=owner, active=True)
        item = role_work.assign_action(admin, home.pk, member.pk, reference='QA-REVIEW-EXPORT',
                                      description='Review the export checklist', reason='Synthetic rehearsal',
                                      expected=home.revision)
        advance('assignment check', {'assignment': item.pk, 'home': str(home.pk)})
        item.action.refresh_from_db()
        check(item.action.current.status == 'open', 'preview or cancelled approval changed an action')
        advance('assignment complete', {'confirm': True})
        item.action.refresh_from_db()
        check(item.action.current.status == 'completed' and item.action.current.reason == 'Verified the export checklist',
              'the action confirmation did not produce the expected record')
        check(ui.wait(timeout=20) == 0, 'browser cleanup failed')
        print('PASS: verified owner follow-up and separately confirmed assigned action. The issue stays open.', flush=True)


if __name__ == '__main__':
    try:
        main()
    except RehearsalFailure as exc:
        sys.exit(str(exc))
    except Exception as exc:
        # No credentials, query contents, raw API errors or Playwright traces in logs.
        frame = exc.__traceback__
        while frame.tb_next:
            frame = frame.tb_next
        sys.exit(f'Private rehearsal failed: {type(exc).__name__} at {Path(frame.tb_frame.f_code.co_filename).name} line {frame.tb_lineno}')
