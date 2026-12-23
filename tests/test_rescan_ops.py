"""Release gates that need no live credentials or deployment."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from config.worker import PENDING, Supervisor
from scripts.railway_archive import BLOCKED_DIRS, BLOCKED_SUFFIXES, validate

ROOT = Path(__file__).resolve().parents[1]
SHELL = shutil.which("sh") or (Path(os.getenv("LOCALAPPDATA", "")) / "Programs/MinGit/usr/bin/sh.exe")
SENSITIVE = [
    "PSL_Factory_Production_QA_Logins.XlSm", "apps/a/.EnV.production", "config/keys/test.PEm",
    "adapters/secret.KeY", "reference/release.TaR.Gz", "fixtures/.AwS/config",
    "contracts/inner/HanDOffs/file.txt", "apps/a/.GiT/file", "apps/old.SqLite3",
    "apps/bundle.TbZ2", "apps/data.XLSX.bak", "config/sub/db.DuMP",
    *[f"apps/sub/{name.swapcase()}/file.py" for name in BLOCKED_DIRS],
    *[f"apps/sub/file{ext.swapcase()}" for ext in BLOCKED_SUFFIXES],
]
ALLOWED = ["apps/real/module.py", "adapters/example.py", "config/settings.py",
           "contracts/example.json", "fixtures/demo.json", "reference/spec.md", "requirements.lock"]


class ContextTests(unittest.TestCase):
    def test_archive_rejects_case_collisions_traversal_and_links(self):
        validate(map(tarfile.TarInfo, ALLOWED))
        for name in SENSITIVE + ["../x", "/absolute", "C:/drive", "apps/a\\b", "apps/a.pem./b"]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                validate([tarfile.TarInfo(name)])
        with self.assertRaises(ValueError):
            validate(map(tarfile.TarInfo, ["apps/a", "APPS/A"]))
        for kind in (tarfile.LNKTYPE, tarfile.SYMTYPE, tarfile.FIFOTYPE):
            entry = tarfile.TarInfo("apps/link")
            entry.type = kind
            with self.assertRaises(ValueError):
                validate([entry])

    def test_scan_blocks_tracked_workbook_and_redacts_matching_content(self):
        scanner = ROOT / ".github/scripts/scan_secrets.py"
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "init", "-q"], cwd=tmp, check=True)
            for name, content in (("apps.py", "gh" + "p_" + "X" * 36), ("credentials.XlSX", "synthetic")):
                (Path(tmp) / name).write_text(content)
                subprocess.run(["git", "add", "-f", name], cwd=tmp, check=True)
                result = subprocess.run([sys.executable, str(scanner)], cwd=tmp, capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(name, result.stdout + result.stderr)
                self.assertNotIn(content, result.stdout + result.stderr)

    def test_upload_ignore_matches_nested_files_on_case_sensitive_git(self):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "init", "-q"], cwd=tmp, check=True)
            for rules in (".railwayignore",):
                shutil.copyfile(ROOT / rules, Path(tmp) / ".gitignore")
                ignored = subprocess.run(
                    ["git", "-c", "core.ignoreCase=false", "check-ignore", "--no-index", "--stdin", "-z"],
                    cwd=tmp, input="\0".join(SENSITIVE + ALLOWED) + "\0", text=True, capture_output=True, check=True)
                self.assertSetEqual(set(ignored.stdout.rstrip("\0").split("\0")), set(SENSITIVE), rules)

    @unittest.skipUnless(os.getenv("PSL_TEST_DOCKER") == "1", "Docker build gate runs in security-checks")
    def test_buildkit_exports_only_allowed_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "context"
            output = Path(tmp) / "result"
            for name in SENSITIVE + ALLOWED + ["unrelated.txt", "docs/private.txt"]:
                path = root / name
                path.parent.mkdir(exist_ok=True, parents=True)
                path.write_text("synthetic", encoding="ascii")
            shutil.copyfile(ROOT / ".dockerignore", root / ".dockerignore")
            subprocess.run(["docker", "build", "-f", "-", "--output", f"type=local,dest={output}", str(root)],
                           input="FROM scratch\nCOPY . /\n", text=True, check=True, timeout=90)
            self.assertSetEqual({p.relative_to(output).as_posix() for p in output.rglob("*") if p.is_file()},
                                set(ALLOWED))


class SupervisorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        with patch.dict(os.environ, PSL_WORKER_STATE_DIR=tmp.name, PSL_WORKER_STARTUP_ATTEMPTS="2",
                        PSL_WORKER_MAX_CONSECUTIVE_FAILURES="2"):
            self.worker = Supervisor()

    def read(self, name):
        return (self.root / name).read_text().strip()

    def test_startup_budget_fatal_errors_and_interruption(self):
        for codes, state, failures in (([42], "fatal_settings", 1), ([0, 1], "fatal_migrations", 1),
                                       ([0, 124], "fatal_migrations", 1), ([0, PENDING, PENDING], "exhausted", 2)):
            with self.subTest(codes=codes), patch.object(self.worker, "command", side_effect=codes) as run, \
                    patch.object(self.worker.stop, "wait", return_value=False) as wait:
                self.assertEqual(self.worker.startup(), codes[-1])
                self.assertEqual(run.call_count, len(codes))
                self.assertEqual(wait.call_count, failures - 1)
                self.assertEqual(self.read("startup.state"), state)
                self.assertEqual(int(self.read("startup.failures")), failures)
                self.assertGreater(int(self.read("startup.heartbeat")), 0)
        with patch.object(self.worker, "command", side_effect=[0, PENDING]), \
                patch.object(self.worker.stop, "wait", return_value=True):
            self.assertEqual(self.worker.startup(), 0)
            self.assertEqual(self.read("startup.state"), "pending_migrations")

    def test_pending_then_ready_then_stopped(self):
        def finish(_workers, **_):
            self.assertEqual(self.read("startup.state"), "ready")
            return [], []

        with patch("config.worker.signal.signal"), patch("config.worker.wait", finish), \
                patch.object(self.worker, "command", side_effect=[0, PENDING, 0]), \
                patch.object(self.worker, "poll"), patch.object(self.worker.stop, "wait", return_value=False):
            self.assertEqual(self.worker.run(), 0)
        self.assertEqual(self.read("startup.state"), "stopped")

    def test_restart_budget_only_resets_after_sustained_progress(self):
        for counts, times in (([1, 1], [0, 300]), ([1, 2, 1], [0, 10, 10 + self.worker.recovery, 100])):
            iterations = iter(counts)

            def crash(args, watch, progress):
                for _ in range(next(iterations)):
                    progress()
                return 17

            with patch.object(self.worker, "command", side_effect=crash) as run, \
                    patch("config.worker.monotonic", side_effect=times), \
                    patch.object(self.worker.stop, "wait"), self.assertRaisesRegex(RuntimeError, "2 consecutive"):
                self.worker.poll("assistant", ("work_assistant --watch",))
            self.assertEqual(run.call_count, len(counts))
            self.assertEqual(self.read("assistant.failures"), "2")
            self.assertFalse((self.root / "assistant.last_success").exists())


@unittest.skipUnless(Path(SHELL).is_file(), "POSIX shell required")
class EntrypointTests(unittest.TestCase):
    def invoke(self, **settings):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env = {key: value for key, value in os.environ.items() if not key.startswith("PSL_")}
            env.update(settings)
            script = (ROOT / "scripts/railway-entrypoint.sh").read_text()
            # Substitute the isolated mount and executables, exercising real sh control flow.
            script = script.replace("/app/.runtime", ".")
            for cmd in ("id", "python", "gunicorn"):
                body = "echo 10001" if cmd == "id" else f'echo {cmd} "$@" >> calls\nexit "${cmd.upper()}_EXIT"'
                env.setdefault(cmd.upper() + "_EXIT", "0")
                path = root / cmd
                path.write_text("#!/bin/sh\n" + body + "\n", newline="\n")
                path.chmod(0o755)
            result = subprocess.run([str(SHELL), "-c", 'PATH="$PWD:$PATH"\n' + script], cwd=tmp,
                                    env=env, text=True, capture_output=True, timeout=10)
            return result.returncode, (root / "calls").read_text() if (root / "calls").exists() else ""

    def test_invalid_roles_and_modes_cannot_start_anything(self):
        for role in ("", "workr", "API", " worker", "backend"):
            self.assertEqual(self.invoke(PSL_SERVICE_ROLE=role), (64, ""))
        self.assertEqual(self.invoke(PSL_RUN_MIGRATIONS=""), (64, ""))
        self.assertEqual(self.invoke(PSL_RUN_MIGRATIONS="false"), (64, ""))
        self.assertEqual(self.invoke(PSL_RUN_MIGRATIONS="0", PSL_MIGRATION_MODE="startup"), (64, ""))

    def test_modes_and_failed_predeploy_check(self):
        for settings, command in (({}, "scripts/run_migrations.py"),
                                  ({"PSL_RUN_MIGRATIONS": "0"}, "manage.py migrate --check"),
                                  ({"PSL_MIGRATION_MODE": "predeploy"}, "manage.py migrate --check")):
            code, calls = self.invoke(**settings)
            self.assertEqual(code, 0, calls)
            self.assertTrue(calls.startswith(f"python {command}\ngunicorn "), calls)
            self.assertIn("--graceful-timeout 120", calls)
        self.assertEqual(self.invoke(PSL_RUN_MIGRATIONS="0", PYTHON_EXIT="7"), (7, "python manage.py migrate --check\n"))


class InventoryTests(unittest.TestCase):
    def test_resolved_versions_must_exactly_match(self):
        from scripts.check_dependency_pins import check_inventory
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "inventory"
            for value in ("sample_pkg==1", "sample-pkg==2", "sample-pkg==1\nextra==1", "sample_pkg>=1"):
                path.write_text(value)
                self.assertEqual(bool(check_inventory(path, {"sample-pkg": "1"})), value != "sample_pkg==1")


@unittest.skipUnless(os.getenv("PGDATABASE") == "test_lock" and os.getenv("PSL_ENV") == "development",
                     "Requires a dedicated empty PostgreSQL database")
class MigrationLockTests(unittest.TestCase):
    def test_second_session_times_out_without_applying_any_ddl(self):
        import psycopg
        from scripts.run_migrations import MIGRATION_LOCK

        with psycopg.connect(autocommit=True) as owner:
            owner.execute("SELECT pg_advisory_lock(%s)", [MIGRATION_LOCK])
            result = subprocess.run([sys.executable, "scripts/run_migrations.py"], cwd=ROOT,
                                    text=True, capture_output=True, timeout=60)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("lock timeout", result.stderr.lower())
            self.assertIsNone(owner.execute("SELECT to_regclass('django_migrations')").fetchone()[0])
