"""Check the queue supervisor with a deliberately blocked model process."""
import os
import runpy
import tarfile
from pathlib import Path
import shutil
import subprocess
import tempfile
from unittest import TestCase, skipUnless
from unittest.mock import patch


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
export PATH="$PWD/bin:$PATH"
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
