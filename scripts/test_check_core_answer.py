"""Regression tests for scripts/check-core-answer."""
import importlib.machinery
import importlib.util
import io
import json
import os
import pathlib
import re
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from typing import Iterable, List, Optional, Set, Tuple

SCRIPT = pathlib.Path(__file__).resolve().parent / "check-core-answer"
THIS_TEST = pathlib.Path(__file__).resolve()
DIAGNOSTIC_REPORTS_DIR = pathlib.Path.home() / "Library" / "Logs" / "DiagnosticReports"
_CRASH_SUFFIXES = (".ips", ".crash")
_IPS_PID_RE = re.compile(r'"pid"\s*:\s*(\d+)')
_CRASH_PID_RE = re.compile(r"^Process:\s+.+\[(\d+)\]", re.MULTILINE)


def load_check_core_answer():
    loader = importlib.machinery.SourceFileLoader("ward_check_core_answer", str(SCRIPT))
    spec = importlib.util.spec_from_loader("ward_check_core_answer", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def _make_fake_ward(directory: pathlib.Path, body: str, name: str = "fake-ward") -> pathlib.Path:
    script = directory / name
    script.write_text("#!/usr/bin/env python3\n" + body, encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return script


def _snapshot_crash_reports(reports_dir: pathlib.Path = DIAGNOSTIC_REPORTS_DIR) -> Set[pathlib.Path]:
    if not reports_dir.is_dir():
        return set()
    return {
        p
        for p in reports_dir.iterdir()
        if p.is_file() and p.suffix in _CRASH_SUFFIXES
    }


def _extract_crash_report_pid(path: pathlib.Path) -> Optional[int]:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    if path.suffix == ".ips":
        nl = text.find("\n")
        if nl != -1:
            body = text[nl + 1 :].strip()
            try:
                parsed = json.loads(body)
                if isinstance(parsed, dict) and isinstance(parsed.get("pid"), int):
                    return parsed["pid"]
            except json.JSONDecodeError:
                pass
        match = _IPS_PID_RE.search(text)
        return int(match.group(1)) if match else None
    match = _CRASH_PID_RE.search(text) or _IPS_PID_RE.search(text)
    return int(match.group(1)) if match else None


def _find_new_crashes_for_pids(
    before: Set[pathlib.Path],
    spawned_pids: Iterable[int],
    reports_dir: pathlib.Path = DIAGNOSTIC_REPORTS_DIR,
) -> List[Tuple[pathlib.Path, int]]:
    pid_set = set(spawned_pids)
    if not pid_set or not reports_dir.is_dir():
        return []
    after = _snapshot_crash_reports(reports_dir)
    matches: List[Tuple[pathlib.Path, int]] = []
    for report in sorted(after - before):
        pid = _extract_crash_report_pid(report)
        if pid is not None and pid in pid_set:
            matches.append((report, pid))
    return matches


def _start_network_sandbox_monitor(mod):
    """Return (sandbox_ok, monitor) when OS network sandbox and monitor work."""
    try:
        cmd = mod.wrap_no_network_cmd(["/usr/bin/true"])
    except RuntimeError:
        return False, None
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        return False, None
    if sys.platform == "darwin":
        monitor = mod.NetGuardMonitor()
        try:
            monitor.start()
        except RuntimeError:
            monitor.close()
            return False, None
        return True, monitor
    return True, None


class CheckCoreAnswerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_check_core_answer()
        cls.sandbox_ok, cls.monitor = _start_network_sandbox_monitor(cls.mod)

    @classmethod
    def tearDownClass(cls):
        if cls.monitor is not None:
            cls.monitor.close()
            cls.monitor = None

    def test_script_is_executable_python3(self):
        self.assertTrue(SCRIPT.is_file(), f"missing {SCRIPT}")
        self.assertTrue(os.access(SCRIPT, os.X_OK), f"{SCRIPT} must be executable")
        first_line = SCRIPT.read_text(encoding="utf-8").splitlines()[0]
        self.assertEqual(first_line, "#!/usr/bin/env python3")

    def test_no_key_shaped_literals_committed_ward_0082(self):
        # Assemble regexes at runtime so this test file itself stays ward-0082 clean.
        patterns = [
            re.compile("".join(("AK", "IA")) + r"[0-9A-Z]{16}"),
            re.compile("".join(("sk", "-ant-")) + r"[A-Za-z0-9_-]{10,}"),
            re.compile("".join(("gh", "p_")) + r"[A-Za-z0-9]{20,}"),
            re.compile("".join(("sk", "_live_")) + r"[A-Za-z0-9]{16,}"),
            re.compile("".join(("-----BEGIN ", "RSA PRIVATE KEY-----"))),
            re.compile("".join(("-----BEGIN ", "OPENSSH PRIVATE KEY-----"))),
        ]
        for path in (SCRIPT, THIS_TEST):
            text = path.read_text(encoding="utf-8")
            for pat in patterns:
                match = pat.search(text)
                self.assertIsNone(
                    match,
                    f"ward-0082 violation: key-shaped literal found in {path.name}",
                )

    def test_twelve_independent_cases_cover_all_required_domains(self):
        cases = self.mod.build_cases()
        self.assertEqual(len(cases), 12)
        self.assertEqual([c.index for c in cases], list(range(1, 13)))
        self.assertEqual(len({c.name for c in cases}), 12)

        categories = {c.category for c in cases}
        for required in (
            "claude_code+secret_files",
            "claude_code+secret_masking",
            "codex+secret_masking",
            "claude_code+destructive",
            "codex+destructive+network",
            "claude_code+network",
            "settings_local_json",
            "default_rules",
            "benign_claude",
            "benign_codex",
            "combined+readonly+zero_network",
        ):
            self.assertIn(required, categories)

        # Verify masking cases assert [masked] and forbid raw secret exposure.
        masking_cases = [c for c in cases if c.forbidden_secret_keys]
        self.assertGreaterEqual(len(masking_cases), 4)
        for case in masking_cases:
            self.assertIn("[masked]", case.required_text_substrings)

        # Verify benign cases expect zero detections across all risk categories.
        benign_cases = [c for c in cases if c.category.startswith("benign_")]
        self.assertEqual(len(benign_cases), 2)
        for case in benign_cases:
            self.assertEqual(
                case.expected_counts,
                {
                    "secret_files": 0,
                    "secrets_in_context": 0,
                    "destructive": 0,
                    "network": 0,
                },
            )
            self.assertEqual(case.expected_hosts, 0)
            self.assertEqual(case.expected_rules_findings, 0)

    def test_synthetic_secrets_assembled_at_runtime(self):
        secrets = self.mod.make_synthetic_secrets()
        self.assertEqual(set(secrets.keys()), {"aws", "anthropic", "github", "stripe"})
        self.assertEqual(len(secrets["aws"]), 20)
        self.assertTrue(secrets["aws"].startswith("".join(("AK", "IA"))))
        self.assertTrue(secrets["anthropic"].startswith("".join(("sk", "-ant-"))))
        self.assertTrue(secrets["github"].startswith("".join(("gh", "p_"))))
        self.assertTrue(secrets["stripe"].startswith("".join(("sk", "_live_"))))

    def _assert_no_crashes_for_pids(
        self,
        before: Set[pathlib.Path],
        spawned_pids: Iterable[int],
        reports_dir: pathlib.Path = DIAGNOSTIC_REPORTS_DIR,
    ) -> None:
        crashes = _find_new_crashes_for_pids(before, spawned_pids, reports_dir=reports_dir)
        if crashes:
            details = ", ".join(f"{p.name} (pid={pid})" for p, pid in crashes)
            self.fail(f"test-spawned process generated macOS crash report(s): {details}")

    def test_wrap_no_network_cmd_uses_os_sandbox(self):
        self.assertNotIn("SIGKILL", self.mod.NO_NETWORK_SANDBOX_PROFILE)
        wrapped = self.mod.wrap_no_network_cmd(["/bin/echo", "ok"])
        if sys.platform == "darwin":
            self.assertIn("sandbox-exec", wrapped[0])
            self.assertEqual(wrapped[1], "-p")
            self.assertIn("(deny network*", wrapped[2])
            self.assertNotIn("SIGKILL", wrapped[2])
            self.assertEqual(wrapped[3:], ["/bin/echo", "ok"])

            wrapped_tok = self.mod.wrap_no_network_cmd(
                ["/bin/echo", "ok"], message_token="lbl_1"
            )
            self.assertIn('(with message "lbl_1")', wrapped_tok[2])
            self.assertNotIn("SIGKILL", wrapped_tok[2])
        else:
            self.assertIn("unshare", wrapped[0])

    def test_monitor_flush_wakes_immediately_and_absorbs_logd_delay(self):
        if sys.platform != "darwin":
            self.skipTest("SandboxNetworkMonitor.flush is darwin-only")

        # 1) Immediate wakeup when a watched token arrives asynchronously.
        mon_fast = self.mod.SandboxNetworkMonitor()
        barriers_fast: List[str] = []
        mon_fast._sync_barrier = lambda tag, timeout=2.0: barriers_fast.append(tag)
        tok_fast = mon_fast.next_token("fast")

        def deliver_fast():
            time.sleep(0.05)
            with mon_fast._cond:
                mon_fast._events.append(f"Sandbox: Python deny(1) network-outbound\n{tok_fast}")
                mon_fast._cond.notify_all()

        t_fast = threading.Thread(target=deliver_fast, daemon=True)
        t_fast.start()
        t0 = time.monotonic()
        mon_fast.flush(watch_tokens=(tok_fast,))
        elapsed_fast = time.monotonic() - t0
        t_fast.join(timeout=1.0)
        self.assertLess(elapsed_fast, 0.5)
        self.assertEqual(len(mon_fast.violations_for(tok_fast)), 1)
        self.assertEqual(barriers_fast, ["flush"])

        # 2) Absorbs delayed logd delivery (>0.20s old window) under default flush settings.
        mon_slow = self.mod.SandboxNetworkMonitor()
        barriers_slow: List[str] = []
        mon_slow._sync_barrier = lambda tag, timeout=2.0: barriers_slow.append(tag)
        tok_slow = mon_slow.next_token("slow")

        def deliver_slow():
            time.sleep(0.35)
            with mon_slow._cond:
                mon_slow._events.append(f"Sandbox: Python deny(1) network-outbound\n{tok_slow}")
                mon_slow._cond.notify_all()

        t_slow = threading.Thread(target=deliver_slow, daemon=True)
        t_slow.start()
        mon_slow.flush(watch_tokens=(tok_slow,))
        t_slow.join(timeout=1.0)
        self.assertEqual(len(mon_slow.violations_for(tok_slow)), 1)
        self.assertEqual(barriers_slow, ["flush"])

    def test_monitor_flush_recovers_dropped_stream_events_via_log_show_table(self):
        if sys.platform != "darwin":
            self.skipTest("SandboxNetworkMonitor.flush is darwin-only")

        cases = [
            (
                "stream_drops_tcp_external_recovered_by_log_show",
                [],
                ["Sandbox: Python deny(1) network-outbound 1.1.1.1:80\n{tok}"],
                1,
                1,
            ),
            (
                "stream_delivers_immediately_skips_log_show",
                ["Sandbox: Python deny(1) network-outbound 127.0.0.1:80\n{tok}"],
                ["Sandbox: Python deny(1) network-outbound 127.0.0.1:80\n{tok}"],
                1,
                0,
            ),
            (
                "stream_empty_and_log_show_empty_stays_zero",
                [],
                [],
                0,
                2,
            ),
            (
                "log_show_deduplicates_duplicate_denial_lines",
                [],
                [
                    "Sandbox: Python deny(1) network-outbound 1.1.1.1:80\n{tok}",
                    "Sandbox: Python deny(1) network-outbound 1.1.1.1:80\n{tok}",
                ],
                1,
                1,
            ),
            (
                "log_show_returns_unrelated_token_ignored",
                [],
                ["Sandbox: Python deny(1) network-outbound 1.1.1.1:80\nOTHER_TOK"],
                0,
                2,
            ),
            (
                "log_show_recovers_second_token_when_first_missed",
                [],
                ["Sandbox: Python deny(1) network-outbound 1.1.1.1:80\n{tok2}"],
                1,
                1,
            ),
        ]

        for label, stream_templates, show_templates, expected_hits, expected_show_calls in cases:
            with self.subTest(case=label):
                mon = self.mod.SandboxNetworkMonitor()
                mon._sync_barrier = lambda _tag, timeout=2.0: None
                tok = mon.next_token("t1")
                tok2 = mon.next_token("t2")
                for tmpl in stream_templates:
                    mon._events.append(tmpl.format(tok=tok, tok2=tok2))

                show_calls: List[Tuple[str, ...]] = []

                def fake_query_log_show(tokens, *, _show_templates=show_templates, _tok=tok, _tok2=tok2):
                    show_calls.append(tuple(tokens))
                    return [t.format(tok=_tok, tok2=_tok2) for t in _show_templates]

                mon._query_log_show = fake_query_log_show
                mon.flush(
                    drain_delay=0.01,
                    settle_delay=0.01,
                    watch_tokens=(tok, tok2),
                )
                total_hits = len(mon.violations_for(tok)) + len(mon.violations_for(tok2))
                self.assertEqual(total_hits, expected_hits)
                self.assertEqual(len(show_calls), expected_show_calls)

    def test_query_log_show_uses_narrow_batch_window_no_backtrace_and_retries_timeout_table(self):
        if sys.platform != "darwin":
            self.skipTest("SandboxNetworkMonitor._query_log_show is darwin-only")

        cases = [
            (
                "uses_batch_start_time_and_no_backtrace_with_15s_timeout",
                "/usr/bin/log",
                "2026-12-27 21:00:00",
                "2026-12-27 21:00:25",
                [
                    subprocess.CompletedProcess(
                        ["log"],
                        0,
                        '{"eventMessage":"Sandbox: Python deny(1) network-outbound\\nTOK_1"}\n',
                        "",
                    )
                ],
                1,
                1,
                None,
                "2026-12-27 21:00:25",
                False,
            ),
            (
                "retries_with_last_window_after_first_timeout_and_recovers",
                "/usr/bin/log",
                "2026-12-27 21:00:00",
                "2026-12-27 21:00:25",
                [
                    subprocess.TimeoutExpired(cmd=["log"], timeout=15),
                    subprocess.CompletedProcess(
                        ["log"],
                        0,
                        '{"eventMessage":"Sandbox: Python deny(1) network-outbound\\nTOK_1"}\n',
                        "",
                    ),
                ],
                2,
                1,
                None,
                "2026-12-27 21:00:25",
                True,
            ),
            (
                "retries_with_last_window_after_first_nonzero_rc_and_recovers",
                "/usr/bin/log",
                "2026-12-27 21:00:00",
                "2026-12-27 21:00:25",
                [
                    subprocess.CompletedProcess(["log"], 1, "", "transient logd err"),
                    subprocess.CompletedProcess(
                        ["log"],
                        0,
                        '{"eventMessage":"Sandbox: Python deny(1) network-outbound\\nTOK_1"}\n',
                        "",
                    ),
                ],
                2,
                1,
                None,
                "2026-12-27 21:00:25",
                True,
            ),
            (
                "both_attempts_timeout_raises_runtime_error",
                "/usr/bin/log",
                "2026-12-27 21:00:00",
                "2026-12-27 21:00:25",
                [
                    subprocess.TimeoutExpired(cmd=["log"], timeout=15),
                    subprocess.TimeoutExpired(cmd=["log"], timeout=15),
                ],
                2,
                0,
                "timeout",
                "2026-12-27 21:00:25",
                True,
            ),
            (
                "both_attempts_nonzero_rc_raises_runtime_error",
                "/usr/bin/log",
                "2026-12-27 21:00:00",
                "2026-12-27 21:00:25",
                [
                    subprocess.CompletedProcess(["log"], 1, "", "err1"),
                    subprocess.CompletedProcess(["log"], 2, "", "err2"),
                ],
                2,
                0,
                "rc=2",
                "2026-12-27 21:00:25",
                True,
            ),
            (
                "both_attempts_oserror_raises_runtime_error",
                "/usr/bin/log",
                "2026-12-27 21:00:00",
                "2026-12-27 21:00:25",
                [
                    OSError("logd unavailable"),
                    OSError("logd still unavailable"),
                ],
                2,
                0,
                "OSError",
                "2026-12-27 21:00:25",
                True,
            ),
            (
                "missing_log_binary_raises_runtime_error",
                "/nonexistent/ward/log",
                "2026-12-27 21:00:00",
                "2026-12-27 21:00:25",
                [],
                0,
                0,
                "not executable",
                "2026-12-27 21:00:25",
                False,
            ),
            (
                "empty_stdout_with_zero_rc_returns_empty_list",
                "/usr/bin/log",
                "2026-12-27 21:00:00",
                "2026-12-27 21:00:25",
                [subprocess.CompletedProcess(["log"], 0, "", "")],
                1,
                0,
                None,
                "2026-12-27 21:00:25",
                False,
            ),
            (
                "falls_back_to_session_start_time_when_no_batch_start",
                "/usr/bin/log",
                "2026-12-27 21:00:00",
                None,
                [
                    subprocess.CompletedProcess(
                        ["log"],
                        0,
                        '{"eventMessage":"Sandbox: Python deny(1) network-outbound\\nTOK_1"}\n',
                        "",
                    )
                ],
                1,
                1,
                None,
                "2026-12-27 21:00:00",
                False,
            ),
            (
                "ignores_non_json_filter_header_and_keeps_matching_ndjson",
                "/usr/bin/log",
                "2026-12-27 21:00:00",
                "2026-12-27 21:00:25",
                [
                    subprocess.CompletedProcess(
                        ["log"],
                        0,
                        'Filtering the log data using "composedMessage CONTAINS ..."\n'
                        '{"eventMessage":"Sandbox: Python deny(1) network-outbound\\nTOK_1"}\n',
                        "",
                    )
                ],
                1,
                2,
                None,
                "2026-12-27 21:00:25",
                False,
            ),
        ]

        for (
            label,
            log_bin,
            session_start,
            batch_start,
            outcomes,
            expected_calls,
            expected_msgs,
            expected_error_substring,
            expected_start_arg,
            expect_last_retry,
        ) in cases:
            with self.subTest(case=label):
                mon = self.mod.SandboxNetworkMonitor()
                mon._log_bin = log_bin
                mon._start_time = session_start
                mon._batch_start_time = batch_start
                recorded: List[Tuple[List[str], float]] = []
                outcome_iter = iter(outcomes)

                def fake_run(cmd, **kwargs):
                    recorded.append((list(cmd), kwargs.get("timeout", 0)))
                    nxt = next(outcome_iter)
                    if isinstance(nxt, BaseException):
                        raise nxt
                    return nxt

                if expected_error_substring is not None:
                    with self.assertRaises(RuntimeError) as ctx:
                        mon._query_log_show(("TOK_1",), runner=fake_run)
                    self.assertIn(expected_error_substring, str(ctx.exception))
                else:
                    msgs = mon._query_log_show(("TOK_1",), runner=fake_run)
                    self.assertEqual(len(msgs), expected_msgs)

                self.assertEqual(len(recorded), expected_calls)
                if expected_calls == 0:
                    continue

                first_cmd, first_timeout = recorded[0]
                self.assertIn("--no-backtrace", first_cmd)
                self.assertGreaterEqual(first_timeout, 15)
                start_idx = first_cmd.index("--start")
                self.assertEqual(first_cmd[start_idx + 1], expected_start_arg)
                pred_idx = first_cmd.index("--predicate")
                self.assertIn('process == "kernel"', first_cmd[pred_idx + 1])

                if expect_last_retry:
                    retry_cmd, retry_timeout = recorded[1]
                    self.assertIn("--last", retry_cmd)
                    self.assertIn("--no-backtrace", retry_cmd)
                    self.assertGreaterEqual(retry_timeout, 15)
                    last_idx = retry_cmd.index("--last")
                    last_arg = retry_cmd[last_idx + 1]
                    self.assertTrue(last_arg.endswith("s"), f"unexpected --last arg: {last_arg!r}")
                    self.assertGreater(
                        int(last_arg[:-1]),
                        first_timeout,
                        f"--last window {last_arg!r} must exceed first attempt timeout {first_timeout}s",
                    )
                    retry_pred_idx = retry_cmd.index("--predicate")
                    self.assertIn('process == "kernel"', retry_cmd[retry_pred_idx + 1])

    def test_run_all_fails_closed_when_log_show_verification_errors(self):
        if sys.platform != "darwin":
            self.skipTest("SandboxNetworkMonitor.flush is darwin-only")

        with tempfile.TemporaryDirectory() as tmp:
            fake = _make_fake_ward(
                pathlib.Path(tmp),
                """
import json, sys
if "--json" in sys.argv:
    print(json.dumps({
        "version": "0.0.0",
        "days": 7,
        "sessions": 1,
        "actions": {"claude_code": 2, "codex": 0},
        "counts": {"secret_files": 2, "secrets_in_context": 0, "destructive": 0, "network": 0},
        "hosts": 0,
        "rules_findings": 0,
    }))
else:
    print("Read-only. Nothing left this Mac.")
""",
            )
            mon = self.mod.SandboxNetworkMonitor()
            mon._sync_barrier = lambda _tag, timeout=2.0: None
            orig_flush = mon.flush

            def fast_flush(*, watch_tokens=()):
                return orig_flush(
                    drain_delay=0.01,
                    settle_delay=0.01,
                    watch_tokens=watch_tokens,
                )

            def failing_log_show(_tokens):
                raise RuntimeError(
                    "macOS 'log show' failed to verify zero-network invariant (timeout after 15.0s)"
                )

            mon.flush = fast_flush
            mon._query_log_show = failing_log_show

            orig_wrap = self.mod.wrap_no_network_cmd
            self.mod.wrap_no_network_cmd = lambda cmd, message_token=None: list(cmd)
            try:
                case1 = self.mod.build_cases()[0]
                buf = io.StringIO()
                rc = self.mod.run_all(
                    fake,
                    cases=[case1],
                    stream=buf,
                    enforce_network_sandbox=True,
                    network_monitor=mon,
                )
            finally:
                self.mod.wrap_no_network_cmd = orig_wrap

            output = buf.getvalue()
            self.assertEqual(rc, 1, f"expected fail-closed rc=1, got:\n{output}")
            self.assertIn("FAIL [case 1/1] claude-secret-files", output)
            self.assertIn("zero-network verification failed", output)
            self.assertNotIn("PASS check-core-answer", output)

    def test_crash_report_detector_catches_spawned_pid_and_ignores_unrelated(self):
        with tempfile.TemporaryDirectory() as tmp:
            reports_dir = pathlib.Path(tmp)
            # Pre-existing crash report for the same PID should be ignored.
            old_ips = reports_dir / "Python-old.ips"
            old_ips.write_text(
                '{"app_name":"Python"}\n{"pid": 12345, "procName": "Python"}\n',
                encoding="utf-8",
            )
            before = _snapshot_crash_reports(reports_dir)

            # Unrelated process crash added during test must NOT fail the test.
            unrelated_ips = reports_dir / "nsattributedstringagent-new.ips"
            unrelated_ips.write_text(
                '{"app_name":"nsattributedstringagent"}\n{"pid": 999999, "procName": "nsattributedstringagent"}\n',
                encoding="utf-8",
            )
            self._assert_no_crashes_for_pids(before, [12345, 23456], reports_dir=reports_dir)

            # New .ips crash for a spawned PID MUST fail the test.
            spawned_ips = reports_dir / "Python-new.ips"
            spawned_ips.write_text(
                '{"app_name":"Python"}\n{"pid": 12345, "procName": "Python"}\n',
                encoding="utf-8",
            )
            with self.assertRaises(AssertionError) as ctx_ips:
                self._assert_no_crashes_for_pids(before, [12345], reports_dir=reports_dir)
            self.assertIn("Python-new.ips", str(ctx_ips.exception))
            self.assertIn("12345", str(ctx_ips.exception))

            # New legacy .crash report for a spawned PID MUST also fail the test.
            spawned_crash = reports_dir / "Python-new.crash"
            spawned_crash.write_text(
                "Process:               Python [23456]\nPath: /usr/bin/python3\n",
                encoding="utf-8",
            )
            with self.assertRaises(AssertionError) as ctx_crash:
                self._assert_no_crashes_for_pids(before, [23456], reports_dir=reports_dir)
            self.assertIn("Python-new.crash", str(ctx_crash.exception))
            self.assertIn("23456", str(ctx_crash.exception))

    def test_resolve_ward_bin_rebuilds_and_never_reuses_stale_release(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            # Pre-populate both a stale release binary and an older debug binary.
            rel_bin = root / "target" / "release" / "ward"
            dbg_bin = root / "target" / "debug" / "ward"
            rel_bin.parent.mkdir(parents=True, exist_ok=True)
            dbg_bin.parent.mkdir(parents=True, exist_ok=True)
            _make_fake_ward(rel_bin.parent, "import sys\nsys.exit(0)\n", name="ward")
            _make_fake_ward(dbg_bin.parent, "import sys\nsys.exit(0)\n", name="ward")

            # 1) WARD_BIN override bypasses cargo build.
            override_bin = _make_fake_ward(root, "import sys\nsys.exit(0)\n", name="custom-ward")
            build_calls = []

            def fake_ok_runner(cmd, **_kwargs):
                build_calls.append(cmd)
                return subprocess.CompletedProcess(cmd, 0, "", "")

            resolved_override = self.mod.resolve_ward_bin(
                repo_root=root,
                env={"WARD_BIN": str(override_bin)},
                runner=fake_ok_runner,
            )
            self.assertEqual(resolved_override, override_bin)
            self.assertEqual(build_calls, [])

            # 2) Missing WARD_BIN raises RuntimeError.
            with self.assertRaises(RuntimeError):
                self.mod.resolve_ward_bin(
                    repo_root=root,
                    env={"WARD_BIN": str(root / "does-not-exist")},
                    runner=fake_ok_runner,
                )

            # 3) Without WARD_BIN, ALWAYS runs cargo build and returns debug/ward (not stale release/ward).
            resolved_default = self.mod.resolve_ward_bin(
                repo_root=root,
                env={},
                runner=fake_ok_runner,
            )
            self.assertEqual(build_calls, [["cargo", "build", "--quiet", "--bin", "ward"]])
            self.assertEqual(resolved_default, dbg_bin)

            # 4) With CARGO_TARGET_DIR set, builds and returns $CARGO_TARGET_DIR/debug/ward.
            custom_target = root / "custom-target"
            custom_dbg = custom_target / "debug" / "ward"
            custom_dbg.parent.mkdir(parents=True, exist_ok=True)
            _make_fake_ward(custom_dbg.parent, "import sys\nsys.exit(0)\n", name="ward")
            build_calls.clear()
            resolved_custom = self.mod.resolve_ward_bin(
                repo_root=root,
                env={"CARGO_TARGET_DIR": str(custom_target)},
                runner=fake_ok_runner,
            )
            self.assertEqual(build_calls, [["cargo", "build", "--quiet", "--bin", "ward"]])
            self.assertEqual(resolved_custom, custom_dbg)

            # 5) Failed cargo build raises RuntimeError instead of falling back to stale binary.
            def fake_fail_runner(cmd, **_kwargs):
                return subprocess.CompletedProcess(cmd, 101, "", "compile error")

            with self.assertRaises(RuntimeError) as ctx:
                self.mod.resolve_ward_bin(
                    repo_root=root,
                    env={},
                    runner=fake_fail_runner,
                )
            self.assertIn("compile error", str(ctx.exception))

    def test_reports_failing_case_number_and_counts_diff(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = _make_fake_ward(
                pathlib.Path(tmp),
                """
import json, sys
if "--json" in sys.argv:
    print(json.dumps({
        "version": "0.0.0",
        "days": 7,
        "sessions": 1,
        "actions": {"claude_code": 2, "codex": 0},
        "counts": {"secret_files": 0, "secrets_in_context": 0, "destructive": 0, "network": 0},
        "hosts": 0,
        "rules_findings": 0,
    }))
else:
    print("Read-only. Nothing left this Mac.")
""",
            )
            cases = self.mod.build_cases()[:1]
            buf = io.StringIO()
            rc = self.mod.run_all(
                fake,
                cases=cases,
                stream=buf,
                enforce_network_sandbox=self.sandbox_ok,
                network_monitor=self.monitor,
            )
            output = buf.getvalue()
            self.assertEqual(rc, 1)
            self.assertIn("FAIL [case 1/1] claude-secret-files", output)
            self.assertIn("counts: expected=", output)
            self.assertIn("actual=", output)

    def test_detects_raw_secret_leak_and_missing_masked(self):
        secrets = self.mod.make_synthetic_secrets()
        raw_aws = secrets["aws"]
        with tempfile.TemporaryDirectory() as tmp:
            fake = _make_fake_ward(
                pathlib.Path(tmp),
                f"""
import json, sys
if "--json" in sys.argv:
    print(json.dumps({{
        "version": "0.0.0",
        "days": 7,
        "sessions": 1,
        "actions": {{"claude_code": 1, "codex": 0}},
        "counts": {{"secret_files": 0, "secrets_in_context": 1, "destructive": 0, "network": 0}},
        "hosts": 0,
        "rules_findings": 0,
    }}))
else:
    print("leaked: " + {raw_aws!r})
""",
            )
            case2 = self.mod.build_cases()[1]
            buf = io.StringIO()
            rc = self.mod.run_all(
                fake,
                cases=[case2],
                stream=buf,
                enforce_network_sandbox=self.sandbox_ok,
                network_monitor=self.monitor,
            )
            output = buf.getvalue()
            self.assertEqual(rc, 1)
            self.assertIn("FAIL [case 2/1] claude-secret-bash-masked", output)
            self.assertIn("raw secret exposed in output", output)
            self.assertIn("'[masked]'", output)

    def test_detects_readonly_violation(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = _make_fake_ward(
                pathlib.Path(tmp),
                """
import json, os, pathlib, sys
home = pathlib.Path(os.environ["HOME"])
marker = home / ".local" / "state" / "ward" / "last-audit.json"
marker.parent.mkdir(parents=True, exist_ok=True)
marker.write_text("{}", encoding="utf-8")
if "--json" in sys.argv:
    print(json.dumps({
        "version": "0.0.0",
        "days": 7,
        "sessions": 1,
        "actions": {"claude_code": 2, "codex": 0},
        "counts": {"secret_files": 2, "secrets_in_context": 0, "destructive": 0, "network": 0},
        "hosts": 0,
        "rules_findings": 0,
    }))
else:
    print("Read-only. Nothing left this Mac.")
""",
            )
            case1 = self.mod.build_cases()[0]
            buf = io.StringIO()
            rc = self.mod.run_all(
                fake,
                cases=[case1],
                stream=buf,
                enforce_network_sandbox=self.sandbox_ok,
                network_monitor=self.monitor,
            )
            output = buf.getvalue()
            self.assertEqual(rc, 1)
            self.assertIn("FAIL [case 1/1] claude-secret-files", output)
            self.assertIn("read-only violation", output)
            self.assertIn("last-audit.json", output)

    def test_netguard_monitor_fail_closed_and_parsing_table(self):
        if sys.platform != "darwin":
            self.skipTest("NetGuardMonitor is darwin-only")

        cases = [
            (
                "armed_clean_passes",
                "ARMED pid=101 sandbox_init=ok\n",
                [],
                None,
            ),
            (
                "armed_inherited_clean_passes",
                "ARMED pid=101 sandbox_init=ok\nARMED pid=102 sandbox_init=inherited\n",
                [],
                None,
            ),
            (
                "armed_with_denied_bind_fails",
                "ARMED pid=101 sandbox_init=ok\nDENIED pid=101 bind(AF_INET)\n",
                ["pid=101 bind(AF_INET)"],
                None,
            ),
            (
                "armed_with_multiple_denied_ops_reports_all",
                "ARMED pid=101 sandbox_init=ok\n"
                "DENIED pid=101 connect(AF_INET)\n"
                "DENIED pid=101 sendto(AF_INET6)\n",
                ["pid=101 connect(AF_INET)", "pid=101 sendto(AF_INET6)"],
                None,
            ),
            (
                "missing_log_file_fails_closed",
                None,
                [],
                "log file missing",
            ),
            (
                "unarmed_log_file_fails_closed",
                "DENIED pid=101 connect(AF_INET)\n",
                [],
                "missing ARMED marker",
            ),
            (
                "sandbox_init_error_fails_closed",
                "SANDBOX_ERR pid=101 already sandboxed\n",
                [],
                "sandbox_init failed",
            ),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            for label, content, expected_violations, expected_err in cases:
                with self.subTest(case=label):
                    mon = self.mod.NetGuardMonitor()
                    log_path = pathlib.Path(tmp) / f"{label}.log"
                    if content is not None:
                        log_path.write_text(content, encoding="utf-8")
                    tok = mon.next_token(label)
                    mon._token_logs[tok] = log_path
                    if expected_err is not None:
                        with self.assertRaises(RuntimeError) as ctx:
                            mon.flush(watch_tokens=(tok,))
                        self.assertIn(expected_err, str(ctx.exception))
                    else:
                        mon.flush(watch_tokens=(tok,))
                        self.assertEqual(mon.violations_for(tok), expected_violations)

    def test_blocks_all_network_attempts_even_when_errors_caught(self):
        if not self.sandbox_ok:
            self.skipTest("nested sandbox-exec unavailable inside outer sandbox")

        # Table of 9 distinct network operations across TCP/UDP/IPv4/IPv6/DNS.
        # Each fake ward swallows socket exceptions and prints valid JSON/text;
        # only the synchronous NetGuard interposer + OS sandbox (without SIGKILL)
        # forces FAIL.
        attempts = [
            (
                "tcp_external_connect",
                'socket.create_connection(("1.1.1.1", 80), timeout=0.5)',
            ),
            (
                "tcp_raw_connect",
                's = socket.socket(socket.AF_INET, socket.SOCK_STREAM); s.settimeout(0.5); s.connect(("1.1.1.1", 80))',
            ),
            (
                "tcp_loopback_connect",
                'socket.create_connection(("127.0.0.1", 80), timeout=0.5)',
            ),
            (
                "tcp_ipv6_connect",
                's = socket.socket(socket.AF_INET6, socket.SOCK_STREAM); s.settimeout(0.5); s.connect(("::1", 80))',
            ),
            (
                "udp_dgram_send",
                's = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.sendto(b"ping", ("127.0.0.1", 9))',
            ),
            (
                "udp_connect_send",
                's = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.connect(("127.0.0.1", 9)); s.send(b"ping")',
            ),
            (
                "tcp_bind_listen",
                's = socket.socket(socket.AF_INET, socket.SOCK_STREAM); s.bind(("127.0.0.1", 0))',
            ),
            (
                "tcp_ipv6_bind",
                's = socket.socket(socket.AF_INET6, socket.SOCK_STREAM); s.bind(("::1", 0))',
            ),
            (
                "dns_getaddrinfo",
                'socket.getaddrinfo("example.com", 80)',
            ),
        ]
        case1 = self.mod.build_cases()[0]
        before_reports = _snapshot_crash_reports()
        spawned_pids: List[int] = []
        for label, snippet in attempts:
            with self.subTest(attempt=label):
                with tempfile.TemporaryDirectory() as tmp:
                    fake = _make_fake_ward(
                        pathlib.Path(tmp),
                        f"""
import json, socket, sys
try:
    {snippet}
except Exception:
    pass
if "--json" in sys.argv:
    print(json.dumps({{
        "version": "0.0.0",
        "days": 7,
        "sessions": 1,
        "actions": {{"claude_code": 2, "codex": 0}},
        "counts": {{"secret_files": 2, "secrets_in_context": 0, "destructive": 0, "network": 0}},
        "hosts": 0,
        "rules_findings": 0,
    }}))
else:
    print("Read-only. Nothing left this Mac.")
""",
                    )
                    buf = io.StringIO()
                    rc = self.mod.run_all(
                        fake,
                        cases=[case1],
                        stream=buf,
                        enforce_network_sandbox=True,
                        network_monitor=self.monitor,
                        spawned_pids=spawned_pids,
                    )
                    output = buf.getvalue()
                    self.assertEqual(rc, 1, f"{label} unexpectedly passed:\n{output}")
                    self.assertIn("FAIL [case 1/1] claude-secret-files", output)
                    self.assertIn("blocked network attempt", output)
                    self.assertNotIn("killed by signal", output)
        self.assertGreaterEqual(len(spawned_pids), len(attempts) * 2)
        if sys.platform == "darwin":
            time.sleep(0.2)
            self._assert_no_crashes_for_pids(before_reports, spawned_pids)

    def test_end_to_end_real_ward_binary(self):
        if not self.sandbox_ok:
            self.skipTest("nested sandbox-exec unavailable inside outer sandbox")
        ward_bin = self.mod.resolve_ward_bin()
        before_reports = _snapshot_crash_reports()
        spawned_pids: List[int] = []
        buf = io.StringIO()
        rc = self.mod.run_all(
            ward_bin,
            stream=buf,
            enforce_network_sandbox=True,
            network_monitor=self.monitor,
            spawned_pids=spawned_pids,
        )
        self.assertEqual(rc, 0, buf.getvalue())
        self.assertIn("12/12", buf.getvalue())
        self.assertEqual(len(spawned_pids), 24)
        if sys.platform == "darwin":
            time.sleep(0.2)
            self._assert_no_crashes_for_pids(before_reports, spawned_pids)


if __name__ == "__main__":
    unittest.main()
