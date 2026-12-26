#!/usr/bin/env python3
"""Offline tests for scripts/lane-gate step timeouts, signal handling, and reporting."""
import os
import pathlib
import signal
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


def wait_for_pids(pid_file: pathlib.Path, count: int, timeout: float = 5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pid_file.exists():
            lines = [
                line.strip()
                for line in pid_file.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            if len(lines) >= count:
                return [int(x) for x in lines[:count]]
        time.sleep(0.05)
    return []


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
        self.assertIn("WARD_GATE_STEP_TIMEOUT:-300", source)
        self.assertNotIn("start_new_session", source)
        self.assertIn('echo "PASS lane-gate: $passed (${elapsed}s)"', source)

    def test_pass_with_fake_cmd_marks_fake_and_keeps_single_line_output(self):
        res = self.run_gate(
            cargo_cmd="echo 'test fake::ok ... ok'",
            unittest_cmd="echo 'test_ok (test_fake.FakeCase.test_ok) ... ok' >&2",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stderr, "")
        self.assertRegex(
            res.stdout,
            r"^PASS lane-gate \(fake cmd\): shell-syntax, python-syntax, cargo-test, python-unittest \(\d+s\)\n$",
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
            r"^PASS lane-gate \(fake cmd\): shell-syntax, python-syntax, cargo-test, python-unittest \(\d+s\)\n$",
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
            pids = wait_for_pids(pid_file, 1, timeout=1.0)
            self.assertEqual(len(pids), 1, "child process did not start")
            self.assertTrue(wait_until_dead(pids[0]), f"child pid {pids[0]} still alive")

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

    def test_unittest_timeout_kills_stubborn_grandchildren_exits_124_and_prints_last_test(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            pid_file = pathlib.Path(tmpdir) / "tree.pids"
            unittest_cmd = (
                "echo 'test_fast (test_fake.FakeCase.test_fast) ... ok' >&2; "
                "printf 'test_hang (test_fake.FakeCase.test_hang) ... ' >&2; "
                f"sh -c \"sleep 60 & echo \\$! >> '{pid_file}'; trap '' TERM; wait\" & "
                f"echo $! >> '{pid_file}'; "
                "wait"
            )
            res = self.run_gate(
                cargo_cmd="echo 'test fake::ok ... ok'",
                unittest_cmd=unittest_cmd,
                step_timeout="0.5",
            )
            self.assertEqual(res.returncode, 124, res.stdout + res.stderr)
            pids = wait_for_pids(pid_file, 2, timeout=1.0)
            self.assertEqual(len(pids), 2, f"expected child+grandchild pids, got {pids}")
            for pid in pids:
                self.assertTrue(wait_until_dead(pid), f"descendant pid {pid} still alive")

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

    def test_external_signals_to_gate_process_group_kill_children_and_grandchildren(self):
        cases = [
            ("cargo-SIGTERM", "cargo", signal.SIGTERM),
            ("cargo-SIGINT", "cargo", signal.SIGINT),
            ("cargo-SIGKILL", "cargo", signal.SIGKILL),
            ("cargo-SIGHUP", "cargo", signal.SIGHUP),
            ("unittest-SIGTERM", "unittest", signal.SIGTERM),
            ("unittest-SIGKILL", "unittest", signal.SIGKILL),
        ]
        for label, step, sig in cases:
            with self.subTest(case=label):
                with tempfile.TemporaryDirectory() as tmpdir:
                    pid_file = pathlib.Path(tmpdir) / "descendants.pids"
                    hang_cmd = (
                        f"sh -c \"sleep 60 & echo \\$! >> '{pid_file}'; wait\" & "
                        f"echo $! >> '{pid_file}'; "
                        "wait"
                    )
                    env = dict(os.environ)
                    env["WARD_GATE_STEP_TIMEOUT"] = "30"
                    if step == "cargo":
                        env["WARD_GATE_CARGO_CMD"] = hang_cmd
                        env["WARD_GATE_UNITTEST_CMD"] = "echo 'test_ok ... ok'"
                    else:
                        env["WARD_GATE_CARGO_CMD"] = "echo 'test fake::ok ... ok'"
                        env["WARD_GATE_UNITTEST_CMD"] = hang_cmd

                    proc = subprocess.Popen(
                        [str(LANE_GATE)],
                        cwd=REPO_ROOT,
                        env=env,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        text=True,
                        start_new_session=True,
                    )
                    pids = []
                    try:
                        pids = wait_for_pids(pid_file, 2, timeout=5.0)
                        self.assertEqual(len(pids), 2, f"{label}: descendants did not start")
                        os.killpg(proc.pid, sig)
                        proc.wait(timeout=5)
                        for pid in pids:
                            self.assertTrue(
                                wait_until_dead(pid, timeout=2.0),
                                f"{label}: descendant pid {pid} survived {sig.name}",
                            )
                    finally:
                        for pid in pids:
                            try:
                                os.kill(pid, signal.SIGKILL)
                            except ProcessLookupError:
                                pass
                        if proc.poll() is None:
                            try:
                                os.killpg(proc.pid, signal.SIGKILL)
                            except ProcessLookupError:
                                pass
                            proc.wait(timeout=5)
                        if proc.stdout:
                            proc.stdout.close()
                        if proc.stderr:
                            proc.stderr.close()


    def test_reparented_orphan_descendants_killed_table(self):
        """Table-driven regression for descendants reparented to PID 1 before cleanup."""
        cases = [
            # (label, step, mode, sig, trap_clause)
            ("cargo-SIGINT-reparented-bg", "cargo", "signal", signal.SIGINT, ""),
            ("unittest-SIGINT-reparented-bg", "unittest", "signal", signal.SIGINT, ""),
            ("cargo-SIGTERM-trapped-orphan", "cargo", "signal", signal.SIGTERM, "trap '' TERM; "),
            ("unittest-SIGTERM-trapped-orphan", "unittest", "signal", signal.SIGTERM, "trap '' TERM; "),
            ("cargo-SIGHUP-trapped-orphan", "cargo", "signal", signal.SIGHUP, "trap '' HUP; "),
            ("unittest-SIGHUP-trapped-orphan", "unittest", "signal", signal.SIGHUP, "trap '' HUP; "),
            ("cargo-timeout-reparented-orphan", "cargo", "timeout", None, "trap '' TERM; "),
        ]
        for label, step, mode, sig, trap_clause in cases:
            with self.subTest(case=label):
                with tempfile.TemporaryDirectory() as tmpdir:
                    pid_file = pathlib.Path(tmpdir) / "orphan.pids"
                    # Intermediate subshell spawns stubborn grandchild and immediately exits,
                    # reparenting the grandchild to PID 1 while the outer command still runs.
                    orphan_cmd = (
                        f"sh -c \"{trap_clause}sleep 60 & echo \\$! >> '{pid_file}'\"; "
                        "sleep 60"
                    )
                    env = dict(os.environ)
                    env["WARD_GATE_STEP_TIMEOUT"] = "0.4" if mode == "timeout" else "30"
                    if step == "cargo":
                        env["WARD_GATE_CARGO_CMD"] = orphan_cmd
                        env["WARD_GATE_UNITTEST_CMD"] = "echo 'test_ok ... ok'"
                    else:
                        env["WARD_GATE_CARGO_CMD"] = "echo 'test fake::ok ... ok'"
                        env["WARD_GATE_UNITTEST_CMD"] = orphan_cmd

                    proc = subprocess.Popen(
                        [str(LANE_GATE)],
                        cwd=REPO_ROOT,
                        env=env,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        text=True,
                        start_new_session=True,
                    )
                    pids = []
                    try:
                        pids = wait_for_pids(pid_file, 1, timeout=5.0)
                        self.assertEqual(len(pids), 1, f"{label}: orphan did not start")
                        if mode == "signal":
                            os.killpg(proc.pid, sig)
                            proc.wait(timeout=5)
                        else:
                            proc.wait(timeout=10)
                            self.assertEqual(proc.returncode, 124)
                        self.assertTrue(
                            wait_until_dead(pids[0], timeout=2.0),
                            f"{label}: reparented orphan pid {pids[0]} survived",
                        )
                    finally:
                        for pid in pids:
                            try:
                                os.kill(pid, signal.SIGKILL)
                            except ProcessLookupError:
                                pass
                        if proc.poll() is None:
                            try:
                                os.killpg(proc.pid, signal.SIGKILL)
                            except ProcessLookupError:
                                pass
                            proc.wait(timeout=5)
                        if proc.stdout:
                            proc.stdout.close()
                        if proc.stderr:
                            proc.stderr.close()


    def test_pipeline_sibling_survives_timeout_and_signals_table(self):
        """A non-descendant pipeline sibling in the same pgroup (e.g. `lane-gate | tee`) must not be killed."""
        cases = [
            # (label, step, mode, sig)
            ("cargo-timeout-preserves-sibling", "cargo", "timeout", None),
            ("unittest-timeout-preserves-sibling", "unittest", "timeout", None),
            ("cargo-SIGTERM-preserves-sibling", "cargo", "signal", signal.SIGTERM),
            ("cargo-SIGINT-preserves-sibling", "cargo", "signal", signal.SIGINT),
            ("unittest-SIGINT-preserves-sibling", "unittest", "signal", signal.SIGINT),
        ]
        for label, step, mode, sig in cases:
            with self.subTest(case=label):
                with tempfile.TemporaryDirectory() as tmpdir:
                    orphan_pid_file = pathlib.Path(tmpdir) / "orphan.pids"
                    sibling_pid_file = pathlib.Path(tmpdir) / "sibling.pid"
                    sibling_out_file = pathlib.Path(tmpdir) / "sibling.out"

                    orphan_cmd = (
                        f"sh -c \"trap '' TERM; sleep 60 & echo \\$! >> '{orphan_pid_file}'\"; "
                        "sleep 60"
                    )
                    env = dict(os.environ)
                    env["WARD_GATE_STEP_TIMEOUT"] = "0.4" if mode == "timeout" else "30"
                    if step == "cargo":
                        env["WARD_GATE_CARGO_CMD"] = orphan_cmd
                        env["WARD_GATE_UNITTEST_CMD"] = "echo 'test_ok ... ok'"
                    else:
                        env["WARD_GATE_CARGO_CMD"] = "echo 'test fake::ok ... ok'"
                        env["WARD_GATE_UNITTEST_CMD"] = orphan_cmd

                    # Start lane-gate as its own process group leader in the current session
                    # (exactly like a shell job-control pipeline head: `lane-gate | tee`).
                    gate = subprocess.Popen(
                        [str(LANE_GATE)],
                        cwd=REPO_ROOT,
                        env=env,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        text=True,
                        process_group=0,
                    )
                    # Start a sibling reader (like `tee -i`) in the SAME process group as lane-gate,
                    # whose parent is this test process (not lane-gate and not PID 1).
                    sibling_code = (
                        "import os, pathlib, signal, sys\n"
                        "for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):\n"
                        "    signal.signal(s, signal.SIG_IGN)\n"
                        "pathlib.Path(sys.argv[1]).write_text(str(os.getpid()), encoding='utf-8')\n"
                        "data = sys.stdin.read()\n"
                        "pathlib.Path(sys.argv[2]).write_text(data, encoding='utf-8')\n"
                    )
                    sibling = subprocess.Popen(
                        ["python3", "-c", sibling_code, str(sibling_pid_file), str(sibling_out_file)],
                        cwd=REPO_ROOT,
                        stdin=gate.stdout,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.PIPE,
                        text=True,
                        process_group=gate.pid,
                    )
                    assert gate.stdout is not None
                    gate.stdout.close()
                    orphan_pids = []
                    try:
                        sib_pids = wait_for_pids(sibling_pid_file, 1, timeout=5.0)
                        self.assertEqual(len(sib_pids), 1, f"{label}: sibling did not start")
                        orphan_pids = wait_for_pids(orphan_pid_file, 1, timeout=5.0)
                        self.assertEqual(len(orphan_pids), 1, f"{label}: orphan did not start")

                        if mode == "signal":
                            os.killpg(gate.pid, sig)
                            gate.wait(timeout=5)
                        else:
                            gate.wait(timeout=10)
                            self.assertEqual(gate.returncode, 124)

                        sibling.wait(timeout=5)
                        self.assertEqual(
                            sibling.returncode,
                            0,
                            f"{label}: pipeline sibling was killed (rc={sibling.returncode})",
                        )
                        if mode == "timeout":
                            self.assertIn(
                                "FAIL lane-gate:",
                                sibling_out_file.read_text(encoding="utf-8"),
                                f"{label}: sibling did not receive FAIL lane-gate output",
                            )
                        self.assertTrue(
                            wait_until_dead(orphan_pids[0], timeout=2.0),
                            f"{label}: reparented orphan pid {orphan_pids[0]} survived",
                        )
                    finally:
                        for pid in orphan_pids:
                            try:
                                os.kill(pid, signal.SIGKILL)
                            except ProcessLookupError:
                                pass
                        if sibling.poll() is None:
                            sibling.kill()
                            sibling.wait(timeout=5)
                        if gate.poll() is None:
                            try:
                                os.killpg(gate.pid, signal.SIGKILL)
                            except ProcessLookupError:
                                pass
                            gate.wait(timeout=5)
                        if gate.stderr:
                            gate.stderr.close()
                        if sibling.stderr:
                            sibling.stderr.close()


if __name__ == "__main__":
    unittest.main()
