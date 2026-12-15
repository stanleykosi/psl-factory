"""Check the queue supervisor with a deliberately blocked model process."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from unittest import TestCase, skipUnless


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
