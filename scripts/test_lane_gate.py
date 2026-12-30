#!/usr/bin/env python3
"""Offline tests for scripts/lane-gate step timeouts, signal handling, and reporting."""
import json
import os
import pathlib
import shlex
import signal
import subprocess
import sys
import tempfile
import time
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
LANE_GATE = REPO_ROOT / "scripts" / "lane-gate"
STARTUP_WAIT_TIMEOUT = 20.0
CLEANUP_WAIT_TIMEOUT = 30.0
DEAD_WAIT_TIMEOUT = 5.0
TIMEOUT_STEP_BUDGET = "8.0"
FAIL_FAST_SLEEP_SEC = 25
FAIL_FAST_BUDGET_SEC = 15.0


def wait_until_dead(pid: int, timeout: float = 5.0) -> bool:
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


def wait_for_pids(
    pid_file: pathlib.Path,
    count: int,
    timeout: float = STARTUP_WAIT_TIMEOUT,
    proc=None,
):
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
        if proc is not None and proc.poll() is not None:
            if pid_file.exists():
                lines = [
                    line.strip()
                    for line in pid_file.read_text(encoding="utf-8").splitlines()
                    if line.strip()
                ]
                if len(lines) >= count:
                    return [int(x) for x in lines[:count]]
            return []
        time.sleep(0.05)
    return []


class LaneGateTests(unittest.TestCase):
    def run_gate(
        self,
        *,
        cargo_cmd: str,
        unittest_cmd: str = "",
        unittest_dir: str = "",
        py_jobs: str = "",
        step_timeout: str = "15",
    ):
        env = dict(os.environ)
        env["WARD_GATE_STEP_TIMEOUT"] = step_timeout
        env["WARD_GATE_CARGO_CMD"] = cargo_cmd
        if unittest_cmd:
            env["WARD_GATE_UNITTEST_CMD"] = unittest_cmd
        else:
            env.pop("WARD_GATE_UNITTEST_CMD", None)
        if unittest_dir:
            env["WARD_GATE_UNITTEST_DIR"] = unittest_dir
        else:
            env.pop("WARD_GATE_UNITTEST_DIR", None)
        if py_jobs:
            env["WARD_GATE_PY_JOBS"] = py_jobs
        else:
            env.pop("WARD_GATE_PY_JOBS", None)
        return subprocess.run(
            [str(LANE_GATE)],
            cwd=REPO_ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )

    def test_default_step_timeout_is_300_seconds(self):
        source = LANE_GATE.read_text(encoding="utf-8")
        self.assertIn("WARD_GATE_STEP_TIMEOUT:-300", source)
        self.assertIn("WARD_GATE_PY_JOBS:-4", source)
        self.assertNotIn("start_new_session", source)
        self.assertIn('print(f"PASS lane-gate: {passed_summary} ({elapsed}s)")', source)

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
            cargo_cmd="sleep 4.0; echo 'test fake::ok ... ok'",
            unittest_cmd="sleep 4.0; echo 'test_ok (test_fake.FakeCase.test_ok) ... ok' >&2",
            step_timeout="7.0",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertRegex(
            res.stdout,
            r"^PASS lane-gate \(fake cmd\): shell-syntax, python-syntax, cargo-test, python-unittest \(\d+s\)\n$",
        )

    def test_cargo_failure_kills_inflight_unittest_and_reports_rc(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            pid_file = pathlib.Path(tmpdir) / "py.pid"
            res = self.run_gate(
                cargo_cmd="sleep 0.15; echo 'test fake::boom ... FAILED'; exit 101",
                unittest_cmd=f"sleep 60 & echo $! > '{pid_file}'; wait",
            )
            self.assertEqual(res.returncode, 101)
            pids = wait_for_pids(pid_file, 1, timeout=1.0)
            for pid in pids:
                self.assertTrue(wait_until_dead(pid), f"in-flight unittest pid {pid} still alive")
            self.assertIn("test fake::boom ... FAILED", res.stderr)
            self.assertRegex(
                res.stdout,
                r"^FAIL lane-gate: cargo-test \(rc=101; passed=\[shell-syntax, python-syntax\]; \d+s\)\n$",
            )
            self.assertNotIn("timeout", res.stdout)

    def test_unittest_failure_reports_rc_last_test_and_passed_steps(self):
        res = self.run_gate(
            cargo_cmd="echo 'test fake::ok ... ok'",
            unittest_cmd="sleep 0.1; echo 'test_bad (test_fake.FakeCase.test_bad) ... FAIL' >&2; exit 1",
        )
        self.assertEqual(res.returncode, 1)
        self.assertIn("test_bad (test_fake.FakeCase.test_bad) ... FAIL", res.stderr)
        self.assertRegex(
            res.stdout,
            r"^last test: test_bad \(test_fake\.FakeCase\.test_bad\)\n"
            r"FAIL lane-gate: python-unittest \(rc=1; passed=\[shell-syntax, python-syntax, cargo-test\]; \d+s\)\n$",
        )
        self.assertNotIn("timeout", res.stdout)

    def test_parallel_per_file_unittest_and_cargo_concurrency_and_counts(self):
        cases = [
            # (label, num_files, py_jobs)
            ("4-files-4-jobs", 4, 4),
            ("4-files-2-jobs", 4, 2),
            ("4-files-1-job", 4, 1),
            ("2-files-4-jobs", 2, 4),
            ("6-files-3-jobs", 6, 3),
            ("1-file-4-jobs", 1, 4),
        ]
        helper_src = (
            "import fcntl, json, time\n"
            "def barrier_step(state_path, lock_path, kind, target, timeout=10.0):\n"
            "    def _update(fn):\n"
            "        with open(lock_path, 'a+', encoding='utf-8') as lf:\n"
            "            fcntl.flock(lf.fileno(), fcntl.LOCK_EX)\n"
            "            try:\n"
            "                try:\n"
            "                    with open(state_path, 'r', encoding='utf-8') as sf:\n"
            "                        st = json.load(sf)\n"
            "                except FileNotFoundError:\n"
            "                    st = {'active_py': 0, 'active_cargo': 0, 'max_py': 0, 'max_total': 0, 'arrived': 0}\n"
            "                res = fn(st)\n"
            "                with open(state_path, 'w', encoding='utf-8') as sf:\n"
            "                    json.dump(st, sf)\n"
            "                return res\n"
            "            finally:\n"
            "                fcntl.flock(lf.fileno(), fcntl.LOCK_UN)\n"
            "    def _enter(st):\n"
            "        if kind == 'py':\n"
            "            st['active_py'] += 1\n"
            "        else:\n"
            "            st['active_cargo'] += 1\n"
            "        st['arrived'] += 1\n"
            "        st['max_py'] = max(st['max_py'], st['active_py'])\n"
            "        st['max_total'] = max(st['max_total'], st['active_py'] + st['active_cargo'])\n"
            "    def _leave(st):\n"
            "        if kind == 'py':\n"
            "            st['active_py'] -= 1\n"
            "        else:\n"
            "            st['active_cargo'] -= 1\n"
            "    _update(_enter)\n"
            "    try:\n"
            "        deadline = time.monotonic() + timeout\n"
            "        while time.monotonic() < deadline:\n"
            "            if _update(lambda st: st['arrived'] >= target):\n"
            "                return\n"
            "            time.sleep(0.01)\n"
            "        raise AssertionError(f'concurrency barrier timed out (target={target})')\n"
            "    finally:\n"
            "        _update(_leave)\n"
        )
        for label, num_files, py_jobs in cases:
            with self.subTest(case=label):
                with tempfile.TemporaryDirectory() as tmpdir:
                    tmp_path = pathlib.Path(tmpdir)
                    (tmp_path / "barrier_helper.py").write_text(helper_src, encoding="utf-8")
                    state_path = str(tmp_path / "state.json")
                    lock_path = str(tmp_path / "state.lock")
                    expected_py = min(num_files, py_jobs)
                    expected_total = expected_py + 1
                    for idx in range(num_files):
                        (tmp_path / f"test_mod_{idx}.py").write_text(
                            "import unittest\n"
                            "import barrier_helper\n"
                            f"class Case{idx}(unittest.TestCase):\n"
                            "    def test_a(self):\n"
                            f"        barrier_helper.barrier_step({state_path!r}, {lock_path!r}, 'py', {expected_total})\n"
                            "    def test_b(self):\n"
                            "        self.assertEqual(1 + 1, 2)\n",
                            encoding="utf-8",
                        )
                    cargo_py = (
                        f"import sys; sys.path.insert(0, {tmpdir!r}); "
                        "import barrier_helper; "
                        f"barrier_helper.barrier_step({state_path!r}, {lock_path!r}, 'cargo', {expected_total}); "
                        "print('test fake::ok ... ok')"
                    )
                    res = self.run_gate(
                        cargo_cmd=f"{shlex.quote(sys.executable)} -c {shlex.quote(cargo_py)}",
                        unittest_dir=tmpdir,
                        py_jobs=str(py_jobs),
                        step_timeout="15",
                    )
                    self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
                    self.assertEqual(res.stderr, "")
                    state = json.loads((tmp_path / "state.json").read_text(encoding="utf-8"))
                    self.assertEqual(state["max_py"], expected_py, state)
                    self.assertEqual(state["max_total"], expected_total, state)
                    self.assertEqual(state["arrived"], num_files + 1, state)
                    self.assertRegex(
                        res.stdout,
                        rf"^PASS lane-gate \(fake cmd\): shell-syntax, python-syntax, cargo-test, "
                        rf"python-unittest \({num_files} files, {num_files * 2} tests\) \(\d+s\)\n$",
                    )

    def test_parallel_single_file_failure_prints_last_test_and_kills_siblings_and_cargo(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = pathlib.Path(tmpdir)
            cargo_pid_file = tmp_path / "cargo.pid"
            sib_pid_file = tmp_path / "sibling.pid"
            (tmp_path / "test_a_fail.py").write_text(
                "import time, unittest\n"
                "class FailCase(unittest.TestCase):\n"
                "    def test_ok_first(self):\n"
                "        time.sleep(0.2)\n"
                "    def test_boom(self):\n"
                "        self.assertEqual(1, 2)\n",
                encoding="utf-8",
            )
            (tmp_path / "test_b_slow.py").write_text(
                "import pathlib, subprocess, unittest\n"
                "class SlowCase(unittest.TestCase):\n"
                "    def test_hang(self):\n"
                "        p = subprocess.Popen(['sleep', '60'])\n"
                f"        pathlib.Path({str(sib_pid_file)!r}).write_text(str(p.pid), encoding='utf-8')\n"
                "        p.wait()\n",
                encoding="utf-8",
            )
            res = self.run_gate(
                cargo_cmd=f"sleep 60 & echo $! > '{cargo_pid_file}'; wait",
                unittest_dir=tmpdir,
                py_jobs="4",
                step_timeout="15",
            )
            self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
            for pf in (cargo_pid_file, sib_pid_file):
                for pid in wait_for_pids(pf, 1, timeout=0.5):
                    self.assertTrue(wait_until_dead(pid), f"pid {pid} from {pf.name} still alive")
            self.assertIn("AssertionError: 1 != 2", res.stderr)
            lines = res.stdout.splitlines()
            self.assertGreaterEqual(len(lines), 2, res.stdout)
            self.assertIn("test_a_fail.py", lines[0])
            self.assertIn("test_boom", lines[0])
            self.assertRegex(
                lines[1],
                r"^FAIL lane-gate: python-unittest \(.*test_a_fail\.py; rc=1; passed=\[.*\]; \d+s\)$",
            )

    def test_zero_test_files_or_zero_tests_fails_gate(self):
        cases = [
            ("zero-files", None, ("no test_*.py files found",)),
            ("zero-tests-in-file", "# empty test module\n", ("NO TESTS RAN", "ran 0 tests")),
        ]
        for label, content, expected_msgs in cases:
            with self.subTest(case=label):
                with tempfile.TemporaryDirectory() as tmpdir:
                    if content is not None:
                        (pathlib.Path(tmpdir) / "test_empty.py").write_text(
                            content, encoding="utf-8"
                        )
                    res = self.run_gate(
                        cargo_cmd="echo 'test fake::ok ... ok'",
                        unittest_dir=tmpdir,
                        py_jobs="4",
                        step_timeout="15",
                    )
                    self.assertNotEqual(res.returncode, 0, res.stdout + res.stderr)
                    self.assertTrue(
                        any(msg in res.stderr for msg in expected_msgs),
                        f"expected one of {expected_msgs!r} in stderr:\n{res.stderr}",
                    )
                    self.assertIn("FAIL lane-gate: python-unittest", res.stdout)

    def test_parallel_unittest_timeout_kills_all_workers_and_reports_last_test(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = pathlib.Path(tmpdir)
            pid_file = tmp_path / "hang.pid"
            (tmp_path / "test_fast.py").write_text(
                "import unittest\n"
                "class FastCase(unittest.TestCase):\n"
                "    def test_ok(self):\n"
                "        self.assertTrue(True)\n",
                encoding="utf-8",
            )
            (tmp_path / "test_hang.py").write_text(
                "import pathlib, subprocess, unittest\n"
                "class HangCase(unittest.TestCase):\n"
                "    def test_hang_forever(self):\n"
                "        p = subprocess.Popen(['sleep', '60'])\n"
                f"        pathlib.Path({str(pid_file)!r}).write_text(str(p.pid), encoding='utf-8')\n"
                "        p.wait()\n",
                encoding="utf-8",
            )
            res = self.run_gate(
                cargo_cmd="echo 'test fake::ok ... ok'",
                unittest_dir=tmpdir,
                py_jobs="4",
                step_timeout=TIMEOUT_STEP_BUDGET,
            )
            self.assertEqual(res.returncode, 124, res.stdout + res.stderr)
            pids = wait_for_pids(pid_file, 1, timeout=1.0)
            self.assertEqual(len(pids), 1, "hanging test child did not start")
            self.assertTrue(wait_until_dead(pids[0]), f"hanging child pid {pids[0]} still alive")
            lines = res.stdout.splitlines()
            self.assertGreaterEqual(len(lines), 2, res.stdout)
            self.assertIn("test_hang.py", lines[0])
            self.assertIn("test_hang_forever", lines[0])
            self.assertIn("FAIL lane-gate: python-unittest timeout", lines[1])
            self.assertIn("rc=124", lines[1])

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
                step_timeout=TIMEOUT_STEP_BUDGET,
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
                step_timeout=TIMEOUT_STEP_BUDGET,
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
                        pids = wait_for_pids(pid_file, 2, timeout=STARTUP_WAIT_TIMEOUT)
                        self.assertEqual(len(pids), 2, f"{label}: descendants did not start")
                        os.killpg(proc.pid, sig)
                        proc.wait(timeout=CLEANUP_WAIT_TIMEOUT)
                        for pid in pids:
                            self.assertTrue(
                                wait_until_dead(pid, timeout=DEAD_WAIT_TIMEOUT),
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
                    env["WARD_GATE_STEP_TIMEOUT"] = TIMEOUT_STEP_BUDGET if mode == "timeout" else "30"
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
                        pids = wait_for_pids(pid_file, 1, timeout=STARTUP_WAIT_TIMEOUT, proc=proc)
                        self.assertEqual(len(pids), 1, f"{label}: orphan did not start")
                        if mode == "signal":
                            os.killpg(proc.pid, sig)
                            proc.wait(timeout=CLEANUP_WAIT_TIMEOUT)
                        else:
                            proc.wait(timeout=STARTUP_WAIT_TIMEOUT)
                            self.assertEqual(proc.returncode, 124)
                        self.assertTrue(
                            wait_until_dead(pids[0], timeout=DEAD_WAIT_TIMEOUT),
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
                    env["WARD_GATE_STEP_TIMEOUT"] = TIMEOUT_STEP_BUDGET if mode == "timeout" else "30"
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
                        [sys.executable, "-c", sibling_code, str(sibling_pid_file), str(sibling_out_file)],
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
                        sib_pids = wait_for_pids(sibling_pid_file, 1, timeout=STARTUP_WAIT_TIMEOUT, proc=sibling)
                        self.assertEqual(len(sib_pids), 1, f"{label}: sibling did not start")
                        orphan_pids = wait_for_pids(orphan_pid_file, 1, timeout=STARTUP_WAIT_TIMEOUT, proc=gate)
                        self.assertEqual(len(orphan_pids), 1, f"{label}: orphan did not start")

                        if mode == "signal":
                            os.killpg(gate.pid, sig)
                            gate.wait(timeout=CLEANUP_WAIT_TIMEOUT)
                            self.assertEqual(
                                gate.returncode,
                                128 + int(sig),
                                f"{label}: expected rc={128 + int(sig)}, got {gate.returncode}",
                            )
                        else:
                            gate.wait(timeout=STARTUP_WAIT_TIMEOUT)
                            self.assertEqual(gate.returncode, 124)

                        sibling.wait(timeout=CLEANUP_WAIT_TIMEOUT)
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
                            wait_until_dead(orphan_pids[0], timeout=DEAD_WAIT_TIMEOUT),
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

    def test_signal_cleanup_unregistered_child_and_mid_reparent_sighup_orphan(self):
        """Table-driven live regression for Popen-before-append signal races and mid-reparent orphans."""
        # Part 1: Inject signal right after subprocess.Popen() returns and BEFORE
        # active_workers.append(w) executes (in a temp copy of scripts/lane-gate).
        # On pre-fix 80a4c27, _forward_signal skips kill_all_trees when active_workers
        # is empty (and collect_all_targets misses unregistered children of my_pid),
        # leaving the spawned worker/descendant alive.
        gate_source = LANE_GATE.read_text(encoding="utf-8")
        anchor = "    w = Worker(kind, label, proc, log_path, log_fh, time.monotonic())\n    active_workers.append(w)"
        self.assertIn(anchor, gate_source, "spawn_worker Popen->append anchor not found")

        popen_race_cases = [
            # (label, trigger_idx, sig, trap_clause, spawn_orphan)
            ("first-worker-SIGHUP-unregistered", 1, signal.SIGHUP, "trap '' HUP; ", False),
            ("first-worker-SIGTERM-unregistered", 1, signal.SIGTERM, "trap '' TERM; ", False),
            ("first-worker-SIGINT-unregistered", 1, signal.SIGINT, "trap '' INT; ", False),
            ("first-worker-SIGHUP-trapped-orphan", 1, signal.SIGHUP, "trap '' HUP; ", True),
            ("second-worker-SIGHUP-unregistered", 2, signal.SIGHUP, "trap '' HUP; ", False),
        ]
        for label, trigger_idx, sig, trap_clause, spawn_orphan in popen_race_cases:
            with self.subTest(case=label):
                with tempfile.TemporaryDirectory() as tmpdir:
                    tmp_path = pathlib.Path(tmpdir)
                    pid_file = tmp_path / "target.pids"
                    # Instrument a temp copy of lane-gate so that after the Nth Popen()
                    # writes its PID (confirming child is running) and strictly BEFORE
                    # active_workers.append(w), it delivers `sig` to the gate process group.
                    injected = (
                        "    _inject_idx = getattr(spawn_worker, '_n', 0) + 1\n"
                        "    spawn_worker._n = _inject_idx\n"
                        f"    if _inject_idx == {trigger_idx}:\n"
                        f"        _pf = pathlib.Path({str(pid_file)!r})\n"
                        f"        _dl = time.monotonic() + {STARTUP_WAIT_TIMEOUT}\n"
                        "        while time.monotonic() < _dl and (not _pf.exists() or not _pf.read_text(encoding='utf-8').strip()):\n"
                        "            time.sleep(0.01)\n"
                        f"        os.killpg(gate_pid, {int(sig)})\n"
                        "    w = Worker(kind, label, proc, log_path, log_fh, time.monotonic())\n"
                        "    active_workers.append(w)"
                    )
                    patched_gate = tmp_path / "lane-gate-race"
                    patched_text = gate_source.replace(anchor, injected, 1).replace(
                        'cd "$(dirname "$0")/.."',
                        f'cd {shlex.quote(str(REPO_ROOT))}',
                        1,
                    )
                    patched_gate.write_text(patched_text, encoding="utf-8")
                    patched_gate.chmod(0o755)

                    if spawn_orphan:
                        target_cmd = (
                            f"sh -c \"{trap_clause}sleep 60 & echo \\$! >> '{pid_file}'\"; "
                            "sleep 60"
                        )
                    else:
                        target_cmd = f"{trap_clause}sleep 60 & echo $! >> '{pid_file}'; wait"

                    env = dict(os.environ)
                    env["WARD_GATE_STEP_TIMEOUT"] = "30"
                    if trigger_idx == 1:
                        env["WARD_GATE_CARGO_CMD"] = target_cmd
                        env["WARD_GATE_UNITTEST_CMD"] = "echo 'test_ok ... ok'"
                    else:
                        env["WARD_GATE_CARGO_CMD"] = "sleep 60"
                        env["WARD_GATE_UNITTEST_CMD"] = target_cmd

                    proc = subprocess.Popen(
                        [str(patched_gate)],
                        cwd=REPO_ROOT,
                        env=env,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        text=True,
                        start_new_session=True,
                    )
                    pids = []
                    try:
                        proc.wait(timeout=STARTUP_WAIT_TIMEOUT + 5.0)
                        pids = wait_for_pids(pid_file, 1, timeout=1.0)
                        self.assertEqual(len(pids), 1, f"{label}: target child did not record PID")
                        self.assertEqual(
                            proc.returncode,
                            128 + int(sig),
                            f"{label}: expected rc={128 + int(sig)}, got {proc.returncode}; stderr={proc.stderr!r}",
                        )
                        self.assertTrue(
                            wait_until_dead(pids[0], timeout=DEAD_WAIT_TIMEOUT),
                            f"{label}: unregistered child/orphan pid {pids[0]} survived {sig.name}",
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

        # Part 2: Detached HUP+TERM-ignoring spawner creates a late grandchild
        # ~30ms after SIGHUP and immediately exits, verifying cleanup catches
        # both the spawner and its late-reparented grandchild.
        with self.subTest(case="late-spawned-reparented-SIGHUP-orphan"):
            with tempfile.TemporaryDirectory() as tmpdir:
                tmp_path = pathlib.Path(tmpdir)
                ready_file = tmp_path / "ready"
                orphan_pid_file = tmp_path / "late-orphan.pid"
                delayed_script = tmp_path / "spawn_late.py"
                delayed_script.write_text(
                    "import os, pathlib, signal, subprocess, sys, time\n"
                    "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
                    "ready = pathlib.Path(sys.argv[1])\n"
                    "pid_out = pathlib.Path(sys.argv[2])\n"
                    "hit = [False]\n"
                    "def _on_hup(_s, _f):\n"
                    "    hit[0] = True\n"
                    "signal.signal(signal.SIGHUP, _on_hup)\n"
                    "ready.write_text(str(os.getpid()), encoding='utf-8')\n"
                    "dl = time.monotonic() + 10.0\n"
                    "while not hit[0] and time.monotonic() < dl:\n"
                    "    time.sleep(0.005)\n"
                    "time.sleep(0.03)\n"
                    "signal.signal(signal.SIGHUP, signal.SIG_IGN)\n"
                    "p = subprocess.Popen(['sleep', '60'])\n"
                    "pid_out.write_text(str(p.pid), encoding='utf-8')\n",
                    encoding="utf-8",
                )
                orphan_cmd = (
                    f"sh -c \"{shlex.quote(sys.executable)} {shlex.quote(str(delayed_script))} "
                    f"{shlex.quote(str(ready_file))} {shlex.quote(str(orphan_pid_file))} &\"; "
                    "sleep 60"
                )
                env = dict(os.environ)
                env["WARD_GATE_STEP_TIMEOUT"] = "30"
                env["WARD_GATE_CARGO_CMD"] = orphan_cmd
                env["WARD_GATE_UNITTEST_CMD"] = "echo 'test_ok ... ok'"

                proc = subprocess.Popen(
                    [str(LANE_GATE)],
                    cwd=REPO_ROOT,
                    env=env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    start_new_session=True,
                )
                late_pids = []
                try:
                    ready_pids = wait_for_pids(ready_file, 1, timeout=STARTUP_WAIT_TIMEOUT)
                    self.assertEqual(len(ready_pids), 1, "delayed spawner did not start")
                    os.killpg(proc.pid, signal.SIGHUP)
                    proc.wait(timeout=CLEANUP_WAIT_TIMEOUT)
                    self.assertTrue(
                        wait_until_dead(ready_pids[0], timeout=DEAD_WAIT_TIMEOUT),
                        f"delayed spawner pid {ready_pids[0]} survived SIGHUP",
                    )
                    late_pids = wait_for_pids(orphan_pid_file, 1, timeout=0.5)
                    if late_pids:
                        self.assertTrue(
                            wait_until_dead(late_pids[0], timeout=DEAD_WAIT_TIMEOUT),
                            f"late-reparented orphan pid {late_pids[0]} survived SIGHUP",
                        )
                finally:
                    for pid in late_pids:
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

    def test_py_queue_prioritizes_fast_sync_tests_and_preserves_counts(self):
        """Fast doc/FAQ sync tests run first in priority order; remaining tests stay alphabetical with 0 omissions."""
        priority_files = [
            "test_readme_sync.py",
            "test_faq_schema_match.py",
            "test_landing_install_focus.py",
            "test_readme_links.py",
            "test_readme_reach.py",
        ]
        # Verify all priority test files exist in scripts/ so renames do not silently rot the list.
        for name in priority_files:
            self.assertTrue(
                (REPO_ROOT / "scripts" / name).is_file(),
                f"priority test file missing from scripts/: {name}",
            )

        cases = [
            (
                "all-priority-with-others",
                [
                    "test_zzz_last.py",
                    "test_readme_reach.py",
                    "test_aaa_first.py",
                    "test_faq_schema_match.py",
                    "test_mmm_mid.py",
                    "test_readme_sync.py",
                    "test_ggg_mid.py",
                    "test_readme_links.py",
                    "test_landing_install_focus.py",
                ],
                [
                    "test_readme_sync.py",
                    "test_faq_schema_match.py",
                    "test_landing_install_focus.py",
                    "test_readme_links.py",
                    "test_readme_reach.py",
                    "test_aaa_first.py",
                    "test_ggg_mid.py",
                    "test_mmm_mid.py",
                    "test_zzz_last.py",
                ],
            ),
            (
                "partial-priority-subset",
                [
                    "test_zeta.py",
                    "test_readme_reach.py",
                    "test_alpha.py",
                    "test_faq_schema_match.py",
                ],
                [
                    "test_faq_schema_match.py",
                    "test_readme_reach.py",
                    "test_alpha.py",
                    "test_zeta.py",
                ],
            ),
            (
                "no-priority-files",
                [
                    "test_gamma.py",
                    "test_alpha.py",
                    "test_beta.py",
                ],
                [
                    "test_alpha.py",
                    "test_beta.py",
                    "test_gamma.py",
                ],
            ),
            (
                "only-priority-subset",
                [
                    "test_readme_links.py",
                    "test_readme_sync.py",
                    "test_landing_install_focus.py",
                ],
                [
                    "test_readme_sync.py",
                    "test_landing_install_focus.py",
                    "test_readme_links.py",
                ],
            ),
        ]

        for label, filenames, expected_order in cases:
            with self.subTest(case=label):
                with tempfile.TemporaryDirectory() as tmpdir:
                    tmp_path = pathlib.Path(tmpdir)
                    order_log = tmp_path / "order.log"
                    for name in filenames:
                        (tmp_path / name).write_text(
                            "import pathlib, unittest\n"
                            "class OrderCase(unittest.TestCase):\n"
                            "    def test_record(self):\n"
                            f"        with open({str(order_log)!r}, 'a', encoding='utf-8') as f:\n"
                            f"            f.write({name!r} + '\\n')\n"
                            "    def test_second(self):\n"
                            "        self.assertTrue(True)\n",
                            encoding="utf-8",
                        )
                    res = self.run_gate(
                        cargo_cmd="echo 'test fake::ok ... ok'",
                        unittest_dir=tmpdir,
                        py_jobs="1",
                        step_timeout="15",
                    )
                    self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
                    self.assertEqual(res.stderr, "")
                    actual_order = [
                        line.strip()
                        for line in order_log.read_text(encoding="utf-8").splitlines()
                        if line.strip()
                    ]
                    self.assertEqual(actual_order, expected_order)
                    self.assertEqual(len(actual_order), len(filenames))
                    self.assertEqual(set(actual_order), set(filenames))
                    self.assertRegex(
                        res.stdout,
                        rf"^PASS lane-gate \(fake cmd\): shell-syntax, python-syntax, cargo-test, "
                        rf"python-unittest \({len(filenames)} files, {len(filenames) * 2} tests\) \(\d+s\)\n$",
                    )

    def test_py_queue_fast_sync_failure_fails_fast_before_slow_alphabetical_test(self):
        """A failing priority doc sync test fails fast before an alphabetically earlier slow test runs."""
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = pathlib.Path(tmpdir)
            slow_ran = tmp_path / "slow.ran"
            (tmp_path / "test_aaa_slow.py").write_text(
                "import pathlib, time, unittest\n"
                "class SlowCase(unittest.TestCase):\n"
                "    def test_slow(self):\n"
                f"        pathlib.Path({str(slow_ran)!r}).write_text('ran', encoding='utf-8')\n"
                f"        time.sleep({FAIL_FAST_SLEEP_SEC})\n",
                encoding="utf-8",
            )
            (tmp_path / "test_readme_sync.py").write_text(
                "import unittest\n"
                "class SyncFailCase(unittest.TestCase):\n"
                "    def test_sync_mismatch(self):\n"
                "        self.fail('doc mismatch')\n",
                encoding="utf-8",
            )
            t0 = time.monotonic()
            res = self.run_gate(
                cargo_cmd=f"sleep {FAIL_FAST_SLEEP_SEC}",
                unittest_dir=tmpdir,
                py_jobs="1",
                step_timeout=str(FAIL_FAST_SLEEP_SEC + 5),
            )
            elapsed = time.monotonic() - t0
            self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
            self.assertFalse(slow_ran.exists(), "alphabetically earlier slow test should not have run")
            self.assertLess(
                elapsed,
                FAIL_FAST_BUDGET_SEC,
                f"expected fail-fast < {FAIL_FAST_BUDGET_SEC:g}s, took {elapsed:.2f}s",
            )
            self.assertIn("test_readme_sync.py", res.stdout)
            self.assertIn("test_sync_mismatch", res.stdout)


    def test_darwin_libproc_byte_count_conversion_and_exec_python(self):
        """libproc byte counts must be divided by sizeof(c_int) and lane-gate must exec python3."""
        import ctypes

        source = LANE_GATE.read_text(encoding="utf-8")
        self.assertIn(
            'exec python3 - "$step_timeout" "$py_jobs" "$gate_pid" "$start_ts" "$passed"',
            source,
            "scripts/lane-gate must exec python3 to avoid sh/python3 signal races",
        )
        # Extract the darwin libproc setup + helpers from scripts/lane-gate and exercise
        # them against both a mock returning byte counts (n_pids * sizeof(c_int)) and
        # live libSystem on macOS.
        start_marker = "_darwin_libproc = None"
        end_marker = "def _ppid_table_via_ps():"
        start_idx = source.index(start_marker)
        end_idx = source.index(end_marker)
        helper_src = source[start_idx:end_idx]

        class FakeLibproc:
            def __init__(self, children_map, pgroup_map, ppid_map):
                self.children_map = children_map
                self.pgroup_map = pgroup_map
                self.ppid_map = ppid_map
                self.child_caps = []
                self.pgroup_caps = []

            def _fill(self, pids, buf, bufsize):
                if pids is None:
                    return -1
                pid_size = ctypes.sizeof(ctypes.c_int)
                cap = bufsize // pid_size
                n = min(len(pids), cap)
                for i in range(n):
                    buf[i] = pids[i]
                # Put non-zero sentinel values beyond the returned byte count to catch
                # any bug that iterates over raw nbytes instead of nbytes // sizeof(c_int).
                for i in range(n, cap):
                    buf[i] = 999999
                return n * pid_size

            def proc_listpids(self, ptype, typeinfo, buf, bufsize):
                cap = bufsize // ctypes.sizeof(ctypes.c_int)
                if ptype == 6:  # PROC_PPID_ONLY
                    self.child_caps.append(cap)
                    return self._fill(self.children_map.get(typeinfo), buf, bufsize)
                if ptype == 2:  # PROC_PGRP_ONLY
                    self.pgroup_caps.append(cap)
                    return self._fill(self.pgroup_map.get(typeinfo), buf, bufsize)
                return -1

            def proc_pidinfo(self, pid, flavor, arg, buf, bufsize):
                ppid = self.ppid_map.get(pid)
                if ppid is None:
                    return 0
                buf[3] = pid
                buf[4] = ppid
                return 20

        cases = [
            ("error", None, None, [64]),
            ("empty", [], [], [64]),
            ("three-pids", [101, 102, 103], [101, 102, 103], [64]),
            # 17 PIDs -> 68 bytes (> initial cap 64); must NOT double cap or read sentinels.
            ("seventeen-pids-68-bytes", list(range(200, 217)), list(range(200, 217)), [64]),
            # 65 PIDs -> fills cap 64, grows to 128, then reads all 65 cleanly.
            ("sixty-five-pids-grows-cap", list(range(300, 365)), list(range(300, 365)), [64, 128]),
        ]
        for label, pids, expected, expected_caps in cases:
            with self.subTest(case=label):
                orphans = [p for p in (pids or []) if p % 2 == 1]
                ppid_map = {p: (1 if p % 2 == 1 else 42) for p in (pids or [])}
                fake = FakeLibproc({10: pids}, {20: pids}, ppid_map)
                ns = {"ctypes": ctypes, "sys": sys}
                exec(helper_src, ns)
                ns["_darwin_libproc"] = fake
                self.assertEqual(ns["_children_via_darwin_libproc"](10), expected)
                self.assertEqual(fake.child_caps, expected_caps)
                expected_orphans = None if expected is None else orphans
                self.assertEqual(ns["_pgroup_orphans_via_darwin_libproc"](20), expected_orphans)
                self.assertEqual(fake.pgroup_caps, expected_caps)

        if sys.platform == "darwin":
            with self.subTest(case="live-darwin-child-discovery"):
                ns = {"ctypes": ctypes, "sys": sys}
                exec(helper_src, ns)
                child = subprocess.Popen(["sleep", "5"])
                try:
                    kids = ns["_children_via_darwin_libproc"](os.getpid())
                    self.assertIsNotNone(kids)
                    self.assertIn(child.pid, kids)
                finally:
                    child.terminate()
                    child.wait(timeout=5)

    def test_signal_cleanup_under_load_and_sigint_no_hang(self):
        """Table-driven regression: SIGINT/SIGTERM/SIGHUP exit within bounded time, clean trapped orphans, and preserve pipeline siblings (including under concurrent load)."""
        bounded_exit_timeout = 10.0
        sibling_code = (
            "import os, pathlib, signal, sys\n"
            "for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):\n"
            "    signal.signal(s, signal.SIG_IGN)\n"
            "pathlib.Path(sys.argv[1]).write_text(str(os.getpid()), encoding='utf-8')\n"
            "data = sys.stdin.read()\n"
            "pathlib.Path(sys.argv[2]).write_text(data, encoding='utf-8')\n"
        )

        def _launch_pair(tmp_path: pathlib.Path, step: str):
            orphan_pid_file = tmp_path / "orphan.pids"
            sibling_pid_file = tmp_path / "sibling.pid"
            sibling_out_file = tmp_path / "sibling.out"
            orphan_cmd = (
                f"sh -c \"trap '' TERM INT HUP; sleep 60 & echo \\$! >> '{orphan_pid_file}'\"; "
                "sleep 60"
            )
            env = dict(os.environ)
            env["WARD_GATE_STEP_TIMEOUT"] = "30"
            if step == "cargo":
                env["WARD_GATE_CARGO_CMD"] = orphan_cmd
                env["WARD_GATE_UNITTEST_CMD"] = "echo 'test_ok ... ok'"
            else:
                env["WARD_GATE_CARGO_CMD"] = "echo 'test fake::ok ... ok'"
                env["WARD_GATE_UNITTEST_CMD"] = orphan_cmd

            gate = subprocess.Popen(
                [str(LANE_GATE)],
                cwd=REPO_ROOT,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                process_group=0,
            )
            sibling = subprocess.Popen(
                [sys.executable, "-c", sibling_code, str(sibling_pid_file), str(sibling_out_file)],
                cwd=REPO_ROOT,
                stdin=gate.stdout,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
                process_group=gate.pid,
            )
            assert gate.stdout is not None
            gate.stdout.close()
            return gate, sibling, orphan_pid_file, sibling_pid_file

        def _cleanup_pair(gate, sibling, orphan_pids):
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

        cases = [
            ("cargo-SIGINT-trapped-orphan-sibling", "cargo", signal.SIGINT),
            ("cargo-SIGTERM-trapped-orphan-sibling", "cargo", signal.SIGTERM),
            ("cargo-SIGHUP-trapped-orphan-sibling", "cargo", signal.SIGHUP),
            ("unittest-SIGINT-trapped-orphan-sibling", "unittest", signal.SIGINT),
            ("unittest-SIGTERM-trapped-orphan-sibling", "unittest", signal.SIGTERM),
            ("unittest-SIGHUP-trapped-orphan-sibling", "unittest", signal.SIGHUP),
        ]
        for label, step, sig in cases:
            with self.subTest(case=label):
                with tempfile.TemporaryDirectory() as tmpdir:
                    gate, sibling, orphan_pf, sibling_pf = _launch_pair(pathlib.Path(tmpdir), step)
                    orphan_pids = []
                    try:
                        sib_pids = wait_for_pids(sibling_pf, 1, timeout=STARTUP_WAIT_TIMEOUT, proc=sibling)
                        self.assertEqual(len(sib_pids), 1, f"{label}: sibling did not start")
                        orphan_pids = wait_for_pids(orphan_pf, 1, timeout=STARTUP_WAIT_TIMEOUT, proc=gate)
                        self.assertEqual(len(orphan_pids), 1, f"{label}: orphan did not start")

                        t0 = time.monotonic()
                        os.killpg(gate.pid, sig)
                        gate.wait(timeout=bounded_exit_timeout)
                        elapsed = time.monotonic() - t0
                        self.assertLess(
                            elapsed,
                            bounded_exit_timeout,
                            f"{label}: gate took {elapsed:.2f}s (>= {bounded_exit_timeout}s) after {sig.name}",
                        )
                        self.assertEqual(
                            gate.returncode,
                            128 + int(sig),
                            f"{label}: expected rc={128 + int(sig)}, got {gate.returncode}",
                        )
                        sibling.wait(timeout=bounded_exit_timeout)
                        self.assertEqual(
                            sibling.returncode,
                            0,
                            f"{label}: pipeline sibling was killed (rc={sibling.returncode})",
                        )
                        self.assertTrue(
                            wait_until_dead(orphan_pids[0], timeout=DEAD_WAIT_TIMEOUT),
                            f"{label}: trapped orphan pid {orphan_pids[0]} survived {sig.name}",
                        )
                    finally:
                        _cleanup_pair(gate, sibling, orphan_pids)

        with self.subTest(case="concurrent-2x-SIGINT-SIGTERM-no-hang"):
            with tempfile.TemporaryDirectory() as tmpdir:
                root = pathlib.Path(tmpdir)
                runs = [
                    ("cargo-SIGINT", "cargo", signal.SIGINT, root / "r1"),
                    ("unittest-SIGTERM", "unittest", signal.SIGTERM, root / "r2"),
                ]
                launched = []
                try:
                    for label, step, sig, subdir in runs:
                        subdir.mkdir()
                        gate, sibling, orphan_pf, sibling_pf = _launch_pair(subdir, step)
                        launched.append((label, sig, gate, sibling, orphan_pf, sibling_pf, []))

                    ready = []
                    for label, sig, gate, sibling, orphan_pf, sibling_pf, _ in launched:
                        sib_pids = wait_for_pids(sibling_pf, 1, timeout=STARTUP_WAIT_TIMEOUT, proc=sibling)
                        self.assertEqual(len(sib_pids), 1, f"{label}: sibling did not start")
                        orphan_pids = wait_for_pids(orphan_pf, 1, timeout=STARTUP_WAIT_TIMEOUT, proc=gate)
                        self.assertEqual(len(orphan_pids), 1, f"{label}: orphan did not start")
                        ready.append((label, sig, gate, sibling, orphan_pids))

                    t0 = time.monotonic()
                    for _, sig, gate, _, _ in ready:
                        os.killpg(gate.pid, sig)

                    for label, sig, gate, sibling, orphan_pids in ready:
                        gate.wait(timeout=bounded_exit_timeout)
                        elapsed = time.monotonic() - t0
                        self.assertLess(
                            elapsed,
                            bounded_exit_timeout,
                            f"{label}: concurrent gate took {elapsed:.2f}s after {sig.name}",
                        )
                        self.assertEqual(
                            gate.returncode,
                            128 + int(sig),
                            f"{label}: expected rc={128 + int(sig)}, got {gate.returncode}",
                        )
                        sibling.wait(timeout=bounded_exit_timeout)
                        self.assertEqual(
                            sibling.returncode,
                            0,
                            f"{label}: pipeline sibling was killed (rc={sibling.returncode})",
                        )
                        self.assertTrue(
                            wait_until_dead(orphan_pids[0], timeout=DEAD_WAIT_TIMEOUT),
                            f"{label}: trapped orphan pid {orphan_pids[0]} survived {sig.name}",
                        )
                finally:
                    for item in launched:
                        _, _, gate, sibling, orphan_pf, _, _ = item
                        orphans = wait_for_pids(orphan_pf, 1, timeout=0.05)
                        _cleanup_pair(gate, sibling, orphans)


if __name__ == "__main__":
    unittest.main()
