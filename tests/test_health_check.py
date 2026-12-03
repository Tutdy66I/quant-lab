import io
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools import check_health


class HealthCheckTests(unittest.TestCase):
    def run_checks(self, outcomes):
        with tempfile.TemporaryDirectory(prefix="quant lab health ") as directory:
            root = Path(directory)
            (root / "tools").mkdir()
            (root / "tools" / "verify_por1_archive.py").touch()
            (root / "tests").mkdir()
            out, err = io.StringIO(), io.StringIO()
            with (
                patch.object(check_health.subprocess, "run", side_effect=outcomes) as run,
                redirect_stdout(out),
                redirect_stderr(err),
            ):
                code = check_health.check(root)
            commands = [call.args[0] for call in run.call_args_list]
            self.assertEqual(commands, [
                [sys.executable, "-B", "tools/verify_por1_archive.py"],
                [sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-v"],
            ])
            for call in run.call_args_list:
                self.assertEqual(call.kwargs, {"cwd": root, "check": False})
            return code, out.getvalue(), err.getvalue()

    def test_success_requires_both_checks(self):
        code, out, err = self.run_checks([subprocess.CompletedProcess([], 0)] * 2)
        self.assertEqual(code, 0)
        self.assertIn("health check passed", out)
        self.assertEqual(err, "")

    def test_archive_failure_still_runs_tests_and_fails(self):
        code, out, err = self.run_checks([
            subprocess.CompletedProcess([], 1), subprocess.CompletedProcess([], 0),
        ])
        self.assertEqual(code, 1)
        self.assertIn("archive", err)
        self.assertNotIn("health check passed", out)

    def test_spawn_failure_is_reported_and_does_not_skip_tests(self):
        code, _, err = self.run_checks([OSError("spawn failed"), subprocess.CompletedProcess([], 1)])
        self.assertEqual(code, 1)
        self.assertIn("spawn failed", err)
        self.assertIn("Unit tests (exit 1)", err)

    def test_incomplete_checkout_does_not_run_any_commands(self):
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(check_health.subprocess, "run") as run,
            redirect_stderr(io.StringIO()) as err,
        ):
            self.assertEqual(check_health.check(Path(directory)), 1)
        run.assert_not_called()
        self.assertIn("incomplete quant-lab checkout", err.getvalue())
