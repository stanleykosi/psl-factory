"""Railway supervisor. One thread per independent queue, one active command per thread."""
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
import os
from pathlib import Path
import signal
import subprocess
import sys
from threading import Event
from time import monotonic, time

GROUPS = {
    'effects': (
        'work_outbox --limit 20', 'work_publications --limit 20', 'work_archive_files --limit 10',
        'work_invoices --limit 20', 'work_payment_reminders', 'work_rfp_followup',
        'work_issue_messages --limit 20', 'work_account_delivery --limit 20', 'work_approval_routes --limit 20',
    ),
    'progress': (
        'work_native_stations --limit 20', 'work_factory_progress', 'work_reports --limit 20',
        'work_escalations --limit 50', 'work_delivery_obligations --limit 50',
        'work_emergency_obligations --limit 50',
    ),
    # "It is your turn" alerts: on their own, so a slow pass holds up nothing else. A pass stops itself after 60 seconds.
    'turns': ('work_turns',),
    'uploads': ('work_agent_uploads',),
    'documents': ('work_pmo_document_checks',),
    'specialist': ('work_specialist_readings --watch',),
    'specialist_2': ('work_specialist_readings --watch',),
    'assistant_2': ('work_assistant --watch',),
    'weekly': ('work_weekly --watch',),
    'finance': ('work_finance_reports --watch',),
    'assistant': ('work_assistant --watch',),
}


def watch_progress():
    """Only a completed watch iteration renews its deadline, including an idle queue."""
    path = os.getenv('PSL_WORKER_PROGRESS_FILE')
    if path:
        Path(path).touch()


def positive(name, default):
    value = int(os.getenv(name, default))
    if value <= 0:
        raise ValueError(f'{name} must be positive')
    return value


PENDING = 75


def setup_django():
    import django
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
    django.setup()


def migration_status():
    """Only a valid plan with outstanding migrations is retryable."""
    setup_django()
    from django.db import connection
    from django.db.migrations.executor import MigrationExecutor

    executor = MigrationExecutor(connection)
    executor.loader.check_consistent_history(connection)
    if executor.loader.detect_conflicts():
        raise RuntimeError('Conflicting migrations')
    return PENDING if executor.migration_plan(executor.loader.graph.leaf_nodes()) else 0


def consumer(command):
    """Run one warm consumer per process so each lease has its own deadline."""
    stop = Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    setup_django()
    from django.db import close_old_connections, connections
    if command == 'work_specialist_readings':
        from apps.agents.management.commands.work_specialist_readings import run_once
    elif command == 'work_finance_reports':
        from apps.finance.preparation import process as run_once
    elif command == 'work_weekly':
        from apps.agents.weekly_writer import worker_once as run_once
    elif command == 'work_assistant':
        from apps.agents.assistant import worker_once as run_once
    else:
        raise ValueError('Unknown consumer')
    cleanup_at = 0
    try:
        while not stop.is_set():
            close_old_connections()
            if command == 'work_assistant' and monotonic() >= cleanup_at:
                # Preserve work_assistant's abandoned-turn and expired-cache cleanup.
                from apps.agents.assistant import expire_claims
                from django.utils import timezone
                from apps.agents.assistant_models import AssistantBookCache, AssistantTurn
                now = timezone.now()
                expire_claims(AssistantTurn.objects.all(), now)
                AssistantBookCache.objects.filter(expires_at__lte=now).delete()
                cleanup_at = monotonic() + 60
            if stop.is_set():
                break
            handled = run_once()
            watch_progress()
            if handled:
                Path(os.environ['PSL_WORKER_PROGRESS_FILE']).with_suffix('.handled').touch()
            else:
                stop.wait(0.3 if command == 'work_assistant' else 3)
    finally:
        connections.close_all()


class Supervisor:
    def __init__(self):
        self.stop = Event()
        self.timeout = positive('PSL_WORKER_CMD_TIMEOUT', 180)
        self.limit = positive('PSL_WORKER_MAX_CONSECUTIVE_FAILURES', 10)
        self.startup_limit = positive('PSL_WORKER_STARTUP_ATTEMPTS', self.limit)
        self.recovery = positive('PSL_WORKER_RECOVERY_SECONDS', 60)
        self.grace = positive('PSL_WORKER_GRACE_SECONDS', 120)
        self.interval = positive('PSL_WORKER_POLL_SECONDS', 30)
        self.directory = Path(os.getenv('PSL_WORKER_STATE_DIR', '/tmp/psl-worker'))
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)

    def record(self, name, field, value):
        target = self.directory / f'{name}.{field}'
        temp = target.with_suffix(f'.{field}.tmp')
        temp.write_text(f'{value}\n', encoding='ascii')
        temp.replace(target)

    def command(self, args, watch=None, on_progress=None):
        env = os.environ.copy()
        deadline = monotonic() + self.timeout
        if watch is not None:
            # --watch never normally exits. Give it a renewable deadline.
            watch.unlink(missing_ok=True)
            env['PSL_WORKER_PROGRESS_FILE'] = str(watch.resolve())
            seen = None
        if self.stop.is_set():
            return 0
        with subprocess.Popen(args, start_new_session=True, env=env) as child:
            try:
                while not self.stop.wait(0.25):
                    status = child.poll()
                    if status is not None:
                        return status if watch is None else status or 1
                    if watch is not None:
                        try:
                            stamp = watch.stat().st_mtime_ns
                        except FileNotFoundError:
                            stamp = None
                        if stamp is not None and stamp != seen:
                            seen = stamp
                            deadline = monotonic() + self.timeout
                            on_progress()
                    if monotonic() >= deadline:
                        return 124
                return 0
            finally:
                if child.poll() is None:
                    # Warm consumers stop claiming and finish the active operation.
                    # Batch commands may have descendants and need group forwarding.
                    try:
                        if watch is not None and self.stop.is_set():
                            child.terminate()
                        else:
                            os.killpg(child.pid, signal.SIGTERM)
                        try:
                            child.wait(timeout=self.grace if self.stop.is_set() else 5)
                        except subprocess.TimeoutExpired:
                            os.killpg(child.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass

    def poll(self, name, commands):
        failures = 0
        self.record(name, 'failures', 0)
        (self.directory / f'{name}.last_success').unlink(missing_ok=True)

        (self.directory / f'{name}.last_progress').unlink(missing_ok=True)
        (self.directory / f'{name}.handled').unlink(missing_ok=True)

        def progress():
            nonlocal failures, first_progress
            now = monotonic()
            if first_progress is None:
                first_progress = now
            self.record(name, 'heartbeat', int(time()))
            self.record(name, 'last_progress', int(time()))
            # Only sustained progress in this process can clear a restart streak.
            if failures and now - first_progress >= self.recovery:
                failures = 0
                self.record(name, 'failures', 0)

        def success():
            nonlocal failures
            failures = 0
            self.record(name, 'heartbeat', int(time()))
            self.record(name, 'last_success', int(time()))
            self.record(name, 'failures', 0)

        while not self.stop.is_set():
            failed = False
            for command in commands:
                if self.stop.is_set():
                    return
                self.record(name, 'heartbeat', int(time()))
                watch = self.directory / f'{name}.progress' if '--watch' in command else None
                first_progress = None
                args = ['python', '-m', 'config.worker'] if watch else ['python', 'manage.py']
                status = self.command([*args, *command.split()], watch, progress)
                if watch and not status:
                    status = 1  # A watcher must stay alive until shutdown.
                if self.stop.is_set():
                    return
                if status:
                    failed = True
                    print(f'Worker {name}: {command.split()[0]} exited with status {status}', file=sys.stderr)
            # Count failed passes. A successful sibling must not hide a stuck command.
            if failed:
                failures += 1
                self.record(name, 'failures', failures)
                if failures >= self.limit:
                    raise RuntimeError(f'Worker {name} failed {failures} consecutive polls')
            else:
                success()
            self.stop.wait(self.interval)

    def health(self, state, failures):
        self.record('startup', 'heartbeat', int(time()))
        self.record('startup', 'failures', failures)
        self.record('startup', 'state', state)

    def startup(self):
        self.health('checking_settings', 0)
        status = self.command(['python', '-c', 'import config.settings'])
        if status:
            self.health('fatal_settings', 1)
            return status
        for attempt in range(1, self.startup_limit + 1):
            if self.stop.is_set():
                return 0
            self.health('checking_migrations', attempt - 1)
            status = self.command(['python', '-m', 'config.worker', 'check-migrations'])
            if not status:
                return 0
            if status != PENDING:
                self.health('fatal_migrations', attempt)
                return status
            if attempt == self.startup_limit:
                self.health('exhausted', attempt)
                return PENDING
            self.health('pending_migrations', attempt)
            if self.stop.wait(10):
                return 0

    def run(self):
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, lambda *_: self.stop.set())
        status = self.startup()
        if status:
            print(f'Worker startup failed with status {status}', file=sys.stderr)
            return status
        if self.stop.is_set():
            self.health('stopped', 0)
            return 0
        groups = dict(GROUPS)
        if os.getenv('PSL_PMO_TRACKERS') or os.getenv('PSL_JIRA_CONNECTIONS'):
            groups['trackers'] = ('sync_pmo_trackers',)
        with ThreadPoolExecutor(max_workers=len(groups)) as pool:
            workers = [pool.submit(self.poll, name, commands) for name, commands in groups.items()]
            try:
                self.health('ready', 0)
                done, _ = wait(workers, return_when=FIRST_COMPLETED)
                for worker in done:
                    worker.result()
            except BaseException:
                self.health('failed', 0)
                raise
            finally:
                self.stop.set()
        self.health('stopped', 0)
        return 0


if __name__ == '__main__':
    if sys.argv[1:] == ['check-migrations']:
        sys.exit(migration_status())
    if len(sys.argv) == 3 and sys.argv[2] == '--watch':
        sys.exit(consumer(sys.argv[1]))
    try:
        sys.exit(Supervisor().run())
    except (OSError, RuntimeError, ValueError) as error:
        print(f'Stopping worker service: {error}', file=sys.stderr)
        sys.exit(1)
