#!/usr/bin/env python3
"""Offline tests for scripts/lane-gate step timeouts and reporting."""
import os
import pathlib
import re
import subprocess
import tempfile
import time
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
LANE_GATE = REPO_ROOT / "scripts" / "lane-gate"


def wait_until_dead(pid: int, timeout: float = 2.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        except PermissionError:
            return False
        time.sleep(0.05)
    try:
        os.kill(pid, 0)
        return False
    except ProcessLookupError:
        return True


class LaneGateTests(unittest.TestCase):
    def run_gate(self, *, cargo_cmd: str, unittest_cmd: str, step_timeout: str = "5"):
        env = dict(os.environ)
        env["WARD_GATE_STEP_TIMEOUT"] = step_timeout
        env["WARD_GATE_CARGO_CMD"] = cargo_cmd
        env["WARD_GATE_UNITTEST_CMD"] = unittest_cmd
        return subprocess.run(
            [str(LANE_GATE)],
            cwd=REPO_ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )

    def test_default_step_timeout_is_300_seconds(self):
        source = LANE_GATE.read_text(encoding="utf-8")
        self.assertIn('WARD_GATE_STEP_TIMEOUT:-300', source)

    def test_pass_keeps_clean_single_line_output(self):
        res = self.run_gate(
            cargo_cmd="echo 'test fake::ok ... ok'",
            unittest_cmd="echo 'test_ok (test_fake.FakeCase.test_ok) ... ok' >&2",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stderr, "")
        self.assertRegex(
            res.stdout,
            r"^PASS lane-gate: shell-syntax, python-syntax, cargo-test, python-unittest \(\d+s\)\n$",
        )

    def test_each_step_gets_its_own_timeout_budget(self):
        res = self.run_gate(
            cargo_cmd="sleep 0.35; echo 'test fake::ok ... ok'",
            unittest_cmd="sleep 0.35; echo 'test_ok (test_fake.FakeCase.test_ok) ... ok' >&2",
            step_timeout="0.7",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertRegex(
            res.stdout,
            r"^PASS lane-gate: shell-syntax, python-syntax, cargo-test, python-unittest \(\d+s\)\n$",
        )

    def test_cargo_failure_reports_rc_without_running_unittest(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            marker = pathlib.Path(tmpdir) / "ran_unittest"
            res = self.run_gate(
                cargo_cmd="echo 'test fake::boom ... FAILED'; exit 101",
                unittest_cmd=f"touch '{marker}'",
            )
            self.assertEqual(res.returncode, 101)
            self.assertFalse(marker.exists())
            self.assertIn("test fake::boom ... FAILED", res.stderr)
            self.assertRegex(
                res.stdout,
                r"^FAIL lane-gate: cargo-test \(rc=101; passed=\[shell-syntax, python-syntax\]; \d+s\)\n$",
            )
            self.assertNotIn("timeout", res.stdout)

    def test_unittest_failure_reports_rc_and_passed_steps(self):
        res = self.run_gate(
            cargo_cmd="echo 'test fake::ok ... ok'",
            unittest_cmd="echo 'test_bad (test_fake.FakeCase.test_bad) ... FAIL' >&2; exit 1",
        )
        self.assertEqual(res.returncode, 1)
        self.assertIn("test_bad (test_fake.FakeCase.test_bad) ... FAIL", res.stderr)
        self.assertRegex(
            res.stdout,
            r"^FAIL lane-gate: python-unittest \(rc=1; passed=\[shell-syntax, python-syntax, cargo-test\]; \d+s\)\n$",
        )
        self.assertNotIn("timeout", res.stdout)

    def test_cargo_timeout_kills_children_exits_124_and_prints_last_test_before_fail(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            pid_file = pathlib.Path(tmpdir) / "child.pid"
            cargo_cmd = (
                "echo 'test audit::tests::fast_one ... ok'; "
                "echo 'test audit::tests::hanging_case has been running for over 60 seconds'; "
                f"sleep 60 & echo $! > '{pid_file}'; "
                "wait"
            )
            res = self.run_gate(
                cargo_cmd=cargo_cmd,
                unittest_cmd="echo 'should not run'",
                step_timeout="0.4",
            )
            self.assertEqual(res.returncode, 124, res.stdout + res.stderr)
            self.assertTrue(pid_file.exists(), "child process did not start")
            child_pid = int(pid_file.read_text(encoding="utf-8").strip())
            self.assertTrue(wait_until_dead(child_pid), f"child pid {child_pid} still alive")

            lines = res.stdout.splitlines()
            self.assertGreaterEqual(len(lines), 2, res.stdout)
            fail_idx = next(
                (i for i, line in enumerate(lines) if line.startswith("FAIL lane-gate:")),
                None,
            )
            self.assertIsNotNone(fail_idx, res.stdout)
            fail_line = lines[fail_idx]
            self.assertIn("cargo-test", fail_line)
            self.assertIn("timeout", fail_line)
            self.assertIn("rc=124", fail_line)
            self.assertGreater(fail_idx, 0, res.stdout)
            self.assertIn("audit::tests::hanging_case", lines[fail_idx - 1])

    def test_unittest_timeout_kills_stubborn_children_exits_124_and_prints_last_test(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            pid_file = pathlib.Path(tmpdir) / "stubborn.pid"
            unittest_cmd = (
                "echo 'test_fast (test_fake.FakeCase.test_fast) ... ok' >&2; "
                "printf 'test_hang (test_fake.FakeCase.test_hang) ... ' >&2; "
                f"sh -c \"trap '' TERM; sleep 60\" & echo $! > '{pid_file}'; "
                "wait"
            )
            res = self.run_gate(
                cargo_cmd="echo 'test fake::ok ... ok'",
                unittest_cmd=unittest_cmd,
                step_timeout="0.4",
            )
            self.assertEqual(res.returncode, 124, res.stdout + res.stderr)
            self.assertTrue(pid_file.exists(), "stubborn child process did not start")
            child_pid = int(pid_file.read_text(encoding="utf-8").strip())
            self.assertTrue(wait_until_dead(child_pid), f"stubborn child pid {child_pid} still alive")

            lines = res.stdout.splitlines()
            self.assertGreaterEqual(len(lines), 2, res.stdout)
            fail_idx = next(
                (i for i, line in enumerate(lines) if line.startswith("FAIL lane-gate:")),
                None,
            )
            self.assertIsNotNone(fail_idx, res.stdout)
            fail_line = lines[fail_idx]
            self.assertIn("python-unittest", fail_line)
            self.assertIn("timeout", fail_line)
            self.assertIn("rc=124", fail_line)
            self.assertGreater(fail_idx, 0, res.stdout)
            self.assertIn("test_hang (test_fake.FakeCase.test_hang)", lines[fail_idx - 1])


if __name__ == "__main__":
    unittest.main()
