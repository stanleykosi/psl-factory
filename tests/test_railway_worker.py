"""Check the queue supervisor with a deliberately blocked model process."""
import os
import runpy
import tarfile
from pathlib import Path
import shutil
import subprocess
import tempfile
from time import monotonic, sleep
from unittest import TestCase, skipUnless
from unittest.mock import call, patch


SHELL = shutil.which('sh') if os.name == 'posix' else None
ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'scripts' / 'railway-worker.sh'
if not SCRIPT.is_file():
    SCRIPT = ROOT / 'railway-worker.sh'
FAKE_PYTHON = '''#!/bin/sh
case "$2" in
    migrate) exit 0 ;;
    work_specialist_readings) exec sleep 30 ;;
    work_agent_uploads|work_assistant|work_pmo_document_checks)
        : > "$2"
        exec sleep 30
        ;;
    work_outbox|work_factory_progress|work_reports) : > "$2" ;;
esac
'''
PROBE = '''
set -eu
export PATH="$PWD/bin:$PATH" PSL_WORKER_STATE_DIR="$PWD/state"
sh "$1" &
worker=$!
trap 'kill "$worker" 2>/dev/null || true; wait "$worker" || true' EXIT
for attempt in 1 2 3 4 5 6 7 8 9 10; do
    if [ -f work_agent_uploads ] && [ -f work_assistant ] && [ -f work_pmo_document_checks ] &&
       [ -f work_outbox ] && [ -f work_factory_progress ] && [ -f work_reports ]; then
        exit 0
    fi
    sleep 1
done
exit 1
'''


@skipUnless(SHELL, 'A POSIX shell is required to exercise the Railway worker entrypoint.')
class RailwayWorkerTests(TestCase):
    def test_worker_release_only_starts_the_queue_supervisor(self):
        import json
        dockerfile = (ROOT / 'deploy' / 'worker' / 'Dockerfile').read_text()
        [entry] = [line for line in dockerfile.splitlines() if line.startswith('CMD ')]
        command = json.loads(entry[4:])
        self.assertEqual(command[:2], ['sh', '-ec'])
        self.assertNotIn('gunicorn', dockerfile)
        self.assertNotIn('manage.py migrate', dockerfile)
        self.assertIn('exec sh /app/railway-worker.sh', command[-1])
        wrong_role = subprocess.run([SHELL, *command[1:]], env={**os.environ, 'PSL_SERVICE_ROLE':'api'})
        self.assertNotEqual(wrong_role.returncode, 0)

    def test_bad_settings_stop_before_migration_retries(self):
        with tempfile.TemporaryDirectory() as directory:
            fake = Path(directory) / 'python'
            fake.write_text('#!/bin/sh\nexit 42\n', encoding='utf-8', newline='\n')
            fake.chmod(0o755)
            result = subprocess.run([SHELL, str(SCRIPT)], env={'PATH': directory + os.pathsep + os.environ['PATH']},
                                    timeout=5)
            self.assertEqual(result.returncode, 42)

    def test_native_work_advances_while_model_queues_are_blocked(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'bin').mkdir()
            fake = root / 'bin' / 'python'
            fake.write_text(FAKE_PYTHON, encoding='utf-8', newline='\n')
            fake.chmod(0o755)
            result = subprocess.run([SHELL, '-c', PROBE, 'probe', SCRIPT.as_posix()], cwd=root,
                                    capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def start_worker(self, body, **options):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        fake = root / 'python'
        fake.write_text('#!/bin/sh\n' + body, encoding='utf-8', newline='\n')
        fake.chmod(0o755)
        env = dict(os.environ, PATH=f'{root}:{os.environ["PATH"]}', PSL_WORKER_STATE_DIR=str(root),
                   PSL_WORKER_POLL_SECONDS='1', **options)
        worker = subprocess.Popen([SHELL, str(SCRIPT)], cwd=root, env=env, stderr=subprocess.PIPE, text=True)
        self.addCleanup(worker.stderr.close)

        def stop():
            if worker.poll() is None:
                worker.terminate()
                worker.wait(timeout=8)

        self.addCleanup(stop)
        return root, worker

    def wait_for(self, path, worker):
        deadline = monotonic() + 12
        while monotonic() < deadline:
            if path.exists():
                return
            if worker.poll() is not None:
                self.fail(worker.stderr.read())
            sleep(0.05)
        self.fail(f'Timed out waiting for {path.name}')

    def test_deadline_allows_next_command_and_watch_renews_heartbeat(self):
        root, worker = self.start_worker("""
case "$2" in
    work_invoices) exec sleep 60 ;;
    work_payment_reminders) touch continued ;;
    work_assistant) while true; do touch "$PSL_WORKER_PROGRESS_FILE"; sleep 0.2; done ;;
esac
""", PSL_WORKER_CMD_TIMEOUT='1')
        self.wait_for(root / 'assistant.last_success', worker)
        first = int((root / 'assistant.last_success').read_text())
        self.wait_for(root / 'continued', worker)
        self.wait_for(root / 'progress.last_success', worker)
        self.assertGreater(int((root / 'assistant.heartbeat').read_text()), first)
        self.assertEqual(int((root / 'assistant.failures').read_text()), 0)
        worker.terminate()
        self.assertEqual(worker.wait(timeout=8), 0)
        self.assertIn('work_invoices exited with status 124', worker.stderr.read())

    def test_unhealthy_group_stops_service(self):
        root, worker = self.start_worker("""
case "$2" in
    work_agent_uploads) exit 17 ;;
    work_assistant|work_specialist_readings|work_finance_reports) exec sleep 60 ;;
esac
""", PSL_WORKER_MAX_CONSECUTIVE_FAILURES='2')
        self.assertEqual(worker.wait(timeout=12), 1)
        self.assertEqual(int((root / 'uploads.failures').read_text()), 2)
        self.assertIn('uploads failed 2 consecutive polls', worker.stderr.read())

    def test_sigterm_stops_active_command_and_does_not_claim_next(self):
        root, worker = self.start_worker("""
case "$2" in
    work_outbox)
        trap 'touch stopped; exit 0' TERM
        touch started
        while true; do sleep 1; done ;;
    work_publications) touch claimed ;;
esac
""")
        self.wait_for(root / 'started', worker)
        worker.terminate()
        self.assertEqual(worker.wait(timeout=8), 0)
        self.assertTrue((root / 'stopped').exists())
        self.assertFalse((root / 'claimed').exists())


class WorkerProgressTests(TestCase):
    def setUp(self):
        from config.worker import Supervisor
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        with patch.dict(os.environ, PSL_WORKER_STATE_DIR=directory.name, PSL_WORKER_MAX_CONSECUTIVE_FAILURES='2'):
            self.worker = Supervisor()

    def test_successful_sibling_does_not_mask_failures_and_recovery_resets_count(self):
        outcomes = [124, 0, 0, 0, 124, 0, 124, 0]
        with patch.object(self.worker, 'command', side_effect=outcomes) as execute, \
             patch.object(self.worker.stop, 'wait'), self.assertRaisesRegex(RuntimeError, '2 consecutive'):
            self.worker.poll('effects', ('work_invoices', 'work_payment_reminders'))
        self.assertEqual(execute.call_count, len(outcomes))
        self.assertEqual(int((self.root / 'effects.failures').read_text()), 2)
        self.assertGreaterEqual(int((self.root / 'effects.heartbeat').read_text()),
                                int((self.root / 'effects.last_success').read_text()))

    @patch('config.worker.subprocess.Popen')
    def test_timeout_is_bounded_and_discards_stale_watch_progress(self, popen):
        child = popen.return_value.__enter__.return_value
        child.poll.return_value = 124
        with patch.object(self.worker.stop, 'wait', return_value=False):
            self.assertEqual(self.worker.command(['python', 'manage.py', 'work_invoices']), 124)
            self.assertEqual(popen.call_args.args[0][:3], ['timeout', '--kill-after=5s', str(self.worker.timeout)])
            watch = self.root / 'assistant.progress'
            watch.touch()
            child.poll.return_value = None
            with patch('config.worker.monotonic', side_effect=[0, self.worker.timeout + 1]), \
                 patch('config.worker.os.killpg', create=True) as terminate:
                self.assertEqual(self.worker.command(['python', 'manage.py', 'work_assistant', '--watch'],
                                                     watch, self.fail), 124)
                terminate.assert_called_once()
                child.wait.assert_called_once_with(timeout=5)
            self.assertFalse(watch.exists())


class MigrationTests(TestCase):
    @patch('scripts.run_migrations.connection')
    @patch('scripts.run_migrations.call_command')
    def test_migration_session_bounded_and_unlocked_on_success_or_failure(self, migrate, db):
        from scripts.run_migrations import MIGRATION_LOCK, run_migrations
        cursor = db.cursor.return_value.__enter__.return_value
        before = [call("SET lock_timeout = '15s'"), call("SET statement_timeout = '120s'"),
                  call('SELECT pg_advisory_lock(%s)', [MIGRATION_LOCK])]
        for fail in (False, True):
            with self.subTest(fail=fail):
                db.reset_mock()
                migrate.reset_mock()

                def execute(*args, **kwargs):
                    self.assertEqual(cursor.execute.call_args_list, before)
                    if fail:
                        raise RuntimeError('failed migration')

                migrate.side_effect = execute
                if fail:
                    with self.assertRaisesRegex(RuntimeError, 'failed migration'):
                        run_migrations()
                else:
                    run_migrations()
                migrate.assert_called_once_with('migrate', interactive=False, skip_checks=False)
                self.assertEqual(cursor.execute.call_args_list,
                                 before + [call('SELECT pg_advisory_unlock(%s)', [MIGRATION_LOCK])])
                db.close.assert_called_once_with()

    @patch('scripts.run_migrations.connection')
    @patch('scripts.run_migrations.call_command')
    def test_lock_timeout_never_runs_migrate(self, migrate, db):
        from django.db import OperationalError
        from scripts.run_migrations import run_migrations
        cursor = db.cursor.return_value.__enter__.return_value
        cursor.execute.side_effect = [None, None, OperationalError('timeout')]
        with self.assertRaises(OperationalError):
            run_migrations()
        migrate.assert_not_called()
        self.assertEqual(cursor.execute.call_count, 3)
        db.close.assert_called_once_with()

    @patch.dict(os.environ, PSL_SERVICE_ROLE='worker')
    @patch('scripts.run_migrations.connection')
    @patch('scripts.run_migrations.call_command')
    def test_no_worker_migrations(self, migrate, db):
        from django.core.management.base import CommandError
        from scripts.run_migrations import run_migrations
        with self.assertRaisesRegex(CommandError, 'worker'):
            run_migrations()
        db.cursor.assert_not_called()
        migrate.assert_not_called()


class StartupTests(TestCase):
    def settings(self, **environment):
        with patch.dict(os.environ, dict(PSL_BUILD_IDENTITY='a' * 64, **environment), clear=True):
            return runpy.run_path(str(ROOT / 'config/settings.py'), run_name='config._startup_test')

    def test_local_defaults_and_explicit_ci(self):
        self.assertTrue(self.settings()['DEBUG'])
        self.assertTrue(self.settings(PSL_ENV='development', PGHOST='/tmp/psl-pg')['DEBUG'])

    def test_missing_invalid_or_contradictory_environment(self):
        for env in ({'DJANGO_DEBUG': '0'}, {'RAILWAY_PROJECT_ID': 'project'}, {'RAILWAY_PUBLIC_DOMAIN': 'api.example.com'},
                    {'PSL_SERVICE_ROLE': 'worker'}, {'PSL_DEPLOYED': '1'}, {'PORT': '8080'},
                    {'PGHOST': 'postgres.internal'}, {'PSL_ALLOWED_HOSTS': 'example.com'},
                    {'PSL_FRONTEND_ORIGINS': 'https://app.example.com'},
                    {'PSL_ENV': 'development', 'RAILWAY_ENVIRONMENT': 'production'},
                    {'PSL_ENV': 'development', 'PSL_DEPLOYED': '1'},
                    {'PSL_ENV': ''}, {'PSL_ENV': 'prodution'}, {'PSL_ENV': 'Production'}):
            with self.subTest(env=env), self.assertRaisesRegex(RuntimeError, 'PSL_ENV'):
                self.settings(**env)

    def test_proxy_trust_requires_explicit_networks(self):
        for value in ('*', '0.0.0.0/0', '::/0', 'bad', '10.0.0.1/8', '10.0.0.1,'):
            with self.subTest(value=value), self.assertRaisesRegex(RuntimeError, 'PSL_TRUSTED_PROXIES'):
                self.settings(PSL_TRUSTED_PROXIES=value)
        settings = self.settings(PSL_TRUSTED_PROXIES='10.0.0.1, 2001:db8::/64')
        self.assertEqual(len(settings['PSL_TRUSTED_PROXIES']), 2)

    def test_production_deploy_check_and_worker(self):
        env = dict(PSL_ENV='production', PSL_SECRET_KEY='ci-ephemeral-deploy-check-key-' + '0123456789abcdef' * 2)
        for key in ('', 'local-development-only-do-not-deploy', 'x' * 60):
            with self.assertRaisesRegex(RuntimeError, 'PSL_SECRET_KEY'):
                self.settings(**{**env, 'PSL_SECRET_KEY': key})
        for host in ('', '*', '.example.com', 'https://app.example.com'):
            with self.assertRaisesRegex(RuntimeError, 'PSL_ALLOWED_HOSTS'):
                self.settings(**env, PSL_ALLOWED_HOSTS=host)
        with self.assertRaises(ValueError):
            self.settings(**env, PSL_ALLOWED_HOSTS='example.com', PSL_FRONTEND_ORIGINS='http://app.example.com')
        for extra in ({'RAILWAY_PUBLIC_DOMAIN': 'api.example.com'}, {'PSL_SERVICE_ROLE': 'worker'}):
            settings = self.settings(**env, **extra)
            self.assertFalse(settings['DEBUG'])
            for key in ('SECURE_SSL_REDIRECT', 'SESSION_COOKIE_SECURE', 'CSRF_COOKIE_SECURE'):
                self.assertTrue(settings[key])


class PackagingTests(TestCase):
    def test_api_and_worker_drop_root_and_omit_trial_startup(self):
        api = (ROOT / 'Dockerfile').read_text()
        worker = (ROOT / 'deploy/worker/Dockerfile').read_text()
        entry = (ROOT / 'scripts/railway-entrypoint.sh').read_text()
        self.assertIn('USER 10001:10001', worker)
        self.assertIn('/app/scripts/railway-entrypoint.sh', api)
        drop = entry.index('exec setpriv --reuid=10001 --regid=10001 --init-groups')
        self.assertLess(entry.index('chown -hR 10001:10001 /app/.runtime'), drop)
        self.assertLess(drop, entry.index('python scripts/run_migrations.py'))
        self.assertLess(drop, entry.index('exec gunicorn'))
        for name in ('provision_agent_trial', 'prepare_agent_trial_workflows', 'check_agent_trial_outcomes'):
            self.assertNotIn(name, api + entry + worker)

    def test_context_is_allowlisted_with_nested_exclusions_last(self):
        rules = [line for line in (ROOT / '.dockerignore').read_text().splitlines()
                 if line and not line.startswith('#')]
        self.assertEqual(rules[0], '**')
        last_include = max(i for i, rule in enumerate(rules) if rule.startswith('!'))
        for rule in ('**/.env*', '**/.venv', '**/handoffs', '**/*.[xX][lL][sS]*', '**/.git', '**/.runtime'):
            self.assertIn(rule, rules[last_include + 1:])
        for dockerfile in (ROOT / 'Dockerfile', ROOT / 'deploy/worker/Dockerfile'):
            self.assertIn('PSL_DEPLOYED=1', dockerfile.read_text())
            for line in dockerfile.read_text().splitlines():
                if line.startswith('COPY '):
                    for source in line.split()[1:-1]:
                        self.assertTrue('!' + source in rules or '!' + source + '/**' in rules, source)

    def test_manual_archives_reject_nested_secrets_and_links(self):
        from scripts.railway_archive import validate
        validate([tarfile.TarInfo('api/config/settings.py')])
        for name in ('PSL_Factory_Production_QA_Logins.xlsx', 'api/apps/demo.XLSX',
                     'frontend/.env.local', 'worker/adapters/.venv/file', 'docs/handoffs/logins.csv'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                validate([tarfile.TarInfo(name)])
        link = tarfile.TarInfo('api/apps/link')
        link.type = tarfile.SYMTYPE
        with self.assertRaises(ValueError):
            validate([link])
