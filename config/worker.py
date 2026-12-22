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
    'uploads': ('work_agent_uploads',),
    'documents': ('work_pmo_document_checks',),
    'specialist': ('work_specialist_readings --watch',),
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


class Supervisor:
    def __init__(self):
        self.stop = Event()
        self.timeout = positive('PSL_WORKER_CMD_TIMEOUT', 180)
        self.limit = positive('PSL_WORKER_MAX_CONSECUTIVE_FAILURES', 10)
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
        if watch is None:
            args = ['timeout', '--kill-after=5s', str(self.timeout), *args]
        else:
            # --watch never normally exits. Give it a renewable deadline.
            watch.unlink(missing_ok=True)
            env['PSL_WORKER_PROGRESS_FILE'] = str(watch.resolve())
            seen = None
            deadline = monotonic() + self.timeout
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
                        if stamp != seen:
                            seen = stamp
                            deadline = monotonic() + self.timeout
                            on_progress()
                        if monotonic() >= deadline:
                            return 124
                return 0
            finally:
                if child.poll() is None:
                    # Signal the whole command, including its subprocesses. Bound shutdown.
                    try:
                        if watch is None:
                            child.terminate()  # GNU timeout forwards TERM to its process group.
                        else:
                            os.killpg(child.pid, signal.SIGTERM)
                        try:
                            child.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            os.killpg(child.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass

    def poll(self, name, commands):
        failures = 0
        self.record(name, 'failures', 0)
        (self.directory / f'{name}.last_success').unlink(missing_ok=True)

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
                status = self.command(['python', 'manage.py', *command.split()], watch, success)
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

    def run(self):
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, lambda *_: self.stop.set())
        status = self.command(['python', '-c', 'import config.settings'])
        if status:
            return status
        while self.command(['python', 'manage.py', 'migrate', '--check']):
            if self.stop.wait(10):
                return 0

        groups = dict(GROUPS)
        if os.getenv('PSL_PMO_TRACKERS') or os.getenv('PSL_JIRA_CONNECTIONS'):
            groups['trackers'] = ('sync_pmo_trackers',)
        with ThreadPoolExecutor(max_workers=len(groups)) as pool:
            workers = [pool.submit(self.poll, name, commands) for name, commands in groups.items()]
            done, _ = wait(workers, return_when=FIRST_COMPLETED)
            self.stop.set()
            for worker in done:
                worker.result()
        return 0


if __name__ == '__main__':
    try:
        sys.exit(Supervisor().run())
    except (OSError, RuntimeError, ValueError) as error:
        print(f'Stopping worker service: {error}', file=sys.stderr)
        sys.exit(1)
