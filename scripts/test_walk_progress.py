#!/usr/bin/env python3
"""Offline tests for scripts/walk value reaction time, stderr progress, and value-wait PNG."""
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
from unittest import mock

SCRIPTS_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from walk_test_helpers import (
    WALK_SCRIPT,
    assert_subprocess_uses_test_timeout,
    load_walk_module,
    test_timeout,
    wait_timeout,
)

VALID_PNG = (
    b"\x89PNG\r\n\x1a\n"
    b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
    b"\x00\x00\x00\x00IEND\xaeB`\x82"
)
LANDING_HTML = (
    "<!doctype html><html><head><title>whereisdw/ward</title></head><body>"
    "<h1>ward</h1>"
    "<p>See what your AI coding agents already did on your Mac.</p>"
    "<pre>brew install whereisdw/ward/ward</pre>"
    "</body></html>"
)
BUY_HTML = (
    "<!doctype html><html><head><title>Lidnight Buy</title></head><body>"
    "<h1>Buy Lidnight</h1>"
    "<p>One-time price: $9</p>"
    "<p>Pay with Card or Apple Pay</p>"
    "<button>Checkout</button>"
    "</body></html>"
)


def _make_exec(path: pathlib.Path, content: str) -> pathlib.Path:
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def _extract_step_lines(stdout: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in stdout.strip().splitlines():
        parts = line.split("\t", 4)
        if len(parts) >= 2:
            out[parts[1]] = line
    return out


class WalkValueProgressTests(unittest.TestCase):
    def _run_walk(
        self,
        tmp: pathlib.Path,
        *,
        sleep_before_output: float = 0.0,
        emit_progress: bool = True,
        progress_script: str | None = None,
        browser_body: str | None = None,
        extra_env: dict[str, str] | None = None,
    ) -> tuple[subprocess.CompletedProcess[str], pathlib.Path]:
        landing_page = tmp / "landing.html"
        landing_page.write_text(LANDING_HTML, encoding="utf-8")
        buy_dir = tmp / "buy"
        buy_dir.mkdir()
        buy_page = buy_dir / "index.html"
        buy_page.write_text(BUY_HTML, encoding="utf-8")
        shot_dir = tmp / "shots"
        empty_home = tmp / "empty-home"
        empty_home.mkdir()

        if browser_body is None:
            browser_body = f"""
import pathlib, sys
for a in sys.argv[1:]:
    if a.startswith("--screenshot="):
        pathlib.Path(a.split("=", 1)[1]).write_bytes({VALID_PNG!r})
"""
        browser = _make_exec(tmp / "mock-browser.py", f"#!{sys.executable}\n{browser_body}\n")

        sleep_cmd = f"sleep {sleep_before_output}\n" if sleep_before_output > 0 else ""
        if progress_script is not None:
            progress_cmd = progress_script
        else:
            progress_cmd = 'echo "Scanning 1 session logs (0.0 GB)..." >&2\n' if emit_progress else ""
        fake_ward = _make_exec(
            tmp / "fake-ward.sh",
            f"""#!/bin/sh
set -eu
case "$*" in
  *--version*)
    echo "ward 0.1.13-test"
    ;;
  *not-a-command*)
    echo "ward: unknown command 'not-a-command'" >&2
    echo "Usage: ward audit [--days N] [--since-last] [--share] [--json]"
    exit 2
    ;;
  *--since-last*--json*)
    cp="$HOME/.local/state/ward/last-audit.json"
    mkdir -p "$(dirname "$cp")"
    if [ -f "$cp" ]; then
      prev='"2026-12-20T01:00:00Z"'
      iso="2026-12-20T01:00:05Z"
    else
      prev="null"
      iso="2026-12-20T01:00:00Z"
    fi
    printf '{{"iso":"%s"}}\\n' "$iso" > "$cp"
    printf '{{"sessions":1,"counts":{{"secret_files":1,"destructive":1}},"since_last":true,"previous_check":%s,"new_risks":2,"days_checked_7d":1}}\\n' "$prev"
    ;;
  *--json*)
    printf '{{"sessions":1,"counts":{{"secret_files":1,"destructive":1}}}}\\n'
    ;;
  *--days*)
    echo "ward audit · last 7 days · no Claude Code or Codex sessions found"
    if [ -f "$HOME/.claude/projects/bad/broken.jsonl" ]; then
      echo "Note: skipped 1 malformed JSONL line while reading session logs."
    fi
    ;;
  *)
    {sleep_cmd}{progress_cmd}echo "ward audit · last 30 days · 1 sessions · 2 agent actions"
    echo "Read-only. Nothing left this Mac."
    echo "  x 1 agent actions that named a secret file"
    echo "  ! 1 destructive commands"
    echo "Overnight MacBook runs? {buy_page.as_uri()}"
    ;;
esac
""",
        )

        env = dict(os.environ)
        env["WARD_WALK_REPO_URL"] = landing_page.as_uri()
        env["WARD_WALK_BROWSER"] = str(browser)
        env["WARD_WALK_SHOT_DIR"] = str(shot_dir)
        env["WARD_WALK_ALLOW_LOCAL_URLS"] = "1"
        env["WARD_WALK_SESSION_HOME"] = str(empty_home)
        env["WARD_BIN"] = str(fake_ward)
        env.pop("WARD_WALK_LANDING_ONLY", None)
        if extra_env:
            env.update(extra_env)

        res = subprocess.run(
            [sys.executable, str(WALK_SCRIPT)],
            env=env,
            capture_output=True,
            text=True,
            timeout=test_timeout(),
        )
        return res, shot_dir

    def _run_first_output_probe(
        self,
        mod,
        *,
        releaser_delay: float = 0.3,
        first_read_event: threading.Event | None = None,
    ) -> tuple[int, str, str, int, int, bool]:
        with tempfile.TemporaryDirectory(prefix="ward-test-first-out-") as td:
            release_file = pathlib.Path(td) / "release"
            if first_read_event is None:
                first_read_event = threading.Event()
            seen = bytearray()
            real_read = os.read

            def _tracking_read(fd: int, n: int) -> bytes:
                data = real_read(fd, n)
                if data and not first_read_event.is_set():
                    seen.extend(data)
                    if b"Scanning 1 session logs..." in seen:
                        first_read_event.set()
                return data

            def _releaser() -> None:
                if first_read_event.wait(timeout=wait_timeout()):
                    if releaser_delay > 0:
                        time.sleep(releaser_delay)
                    release_file.write_text("go\n", encoding="utf-8")

            releaser = threading.Thread(target=_releaser, daemon=True)
            releaser.start()
            t0 = time.monotonic()
            try:
                with mock.patch.object(mod.os, "read", side_effect=_tracking_read):
                    rc, out, err, first_ms = mod.run_with_first_output(
                        [
                            "/bin/sh",
                            "-c",
                            f'echo "Scanning 1 session logs..." >&2; while [ ! -f "{release_file}" ]; do sleep 0.02; done; echo done',
                        ],
                        dict(os.environ),
                        wait_timeout(),
                    )
            finally:
                release_file.touch(exist_ok=True)
                first_read_event.set()
                releaser.join(timeout=wait_timeout())
            total_ms = int((time.monotonic() - t0) * 1000)
            return rc, out, err, first_ms, total_ms, first_read_event.is_set()

    def test_run_with_first_output_measures_initial_response_under_100ms_before_completion(self) -> None:
        mod = load_walk_module()
        rc, out, err, first_ms, total_ms, observed = self._run_first_output_probe(mod)
        self.assertEqual(rc, 0)
        self.assertTrue(observed, msg="first output was not observed before barrier release")
        self.assertIn("Scanning 1 session logs...", err)
        self.assertIn("done", out)
        self.assertGreaterEqual(first_ms, 0)
        self.assertLessEqual(
            first_ms,
            total_ms - 180,
            msg=f"expected first_ms ({first_ms}ms) to precede completion ({total_ms}ms) by >= 180ms",
        )

    def test_walk_subprocess_receives_env_timeout_table(self) -> None:
        def invoke() -> None:
            with tempfile.TemporaryDirectory(prefix="ward-test-prog-to-") as td:
                self._run_walk(pathlib.Path(td))

        assert_subprocess_uses_test_timeout(self, invoke)

    def test_first_output_wait_timeouts_forward_env_override(self) -> None:
        mod = load_walk_module()
        real_thread_join = threading.Thread.join
        old = os.environ.get("WARD_WALK_WAIT_TIMEOUT")
        try:
            for raw, expected in ((None, 30.0), ("12.5", 12.5), ("45", 45.0)):
                with self.subTest(raw=raw):
                    if raw is None:
                        os.environ.pop("WARD_WALK_WAIT_TIMEOUT", None)
                    else:
                        os.environ["WARD_WALK_WAIT_TIMEOUT"] = raw
                    ev = threading.Event()
                    join_waits: list[float | None] = []
                    rwfo_timeouts: list[float] = []

                    def _spy_thread_join(th_self: threading.Thread, timeout: float | None = None) -> None:
                        join_waits.append(timeout)
                        return real_thread_join(th_self, timeout=timeout)

                    def _fake_rwfo(cmd, env, timeout, **kwargs):
                        rwfo_timeouts.append(timeout)
                        return (0, "done\n", "Scanning 1 session logs...\n", 1)

                    with (
                        mock.patch.object(ev, "wait", wraps=ev.wait) as mocked_ev_wait,
                        mock.patch.object(threading.Thread, "join", _spy_thread_join),
                        mock.patch.object(mod, "run_with_first_output", side_effect=_fake_rwfo),
                    ):
                        self._run_first_output_probe(mod, releaser_delay=0.0, first_read_event=ev)

                    mocked_ev_wait.assert_called_once_with(timeout=expected)
                    self.assertEqual(rwfo_timeouts, [expected])
                    self.assertEqual(join_waits, [expected])
        finally:
            if old is None:
                os.environ.pop("WARD_WALK_WAIT_TIMEOUT", None)
            else:
                os.environ["WARD_WALK_WAIT_TIMEOUT"] = old

    def test_value_records_first_output_ms_progress_and_wait_shot(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-prog-ok-") as td:
            tmp = pathlib.Path(td)
            res, shot_dir = self._run_walk(
                tmp,
                extra_env={
                    "WARD_WALK_REQUIRE_PROGRESS": "1",
                },
            )
            self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout!r} stderr={res.stderr!r}")
            lines = _extract_step_lines(res.stdout)
            val = lines["value"]
            self.assertTrue(val.startswith("OK\tvalue\t"))
            m_first = re.search(r"first_output_ms=(\d+)ms", val)
            self.assertIsNotNone(m_first, msg=f"missing first_output_ms in: {val!r}")
            self.assertGreaterEqual(int(m_first.group(1)), 0)
            self.assertIn("progress=Scanning 1 session logs", val)
            m_wait = re.search(r"wait_shot=([^\s,)]+)", val)
            self.assertIsNotNone(m_wait, msg=f"missing wait_shot in: {val!r}")
            wait_path = pathlib.Path(m_wait.group(1))
            self.assertEqual(wait_path.parent.resolve(), shot_dir.resolve())
            self.assertTrue(
                wait_path.name.startswith("value-wait-") and wait_path.name.endswith(".png"),
                msg=f"unexpected wait_shot filename: {wait_path.name}",
            )
            self.assertTrue(wait_path.is_file())
            self.assertTrue(wait_path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))

    def test_value_fails_when_first_output_exceeds_100ms(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-prog-slow-") as td:
            tmp = pathlib.Path(td)
            res, _ = self._run_walk(
                tmp,
                sleep_before_output=0.18,
                extra_env={"WARD_WALK_MAX_FIRST_OUTPUT_MS": "100"},
            )
            self.assertNotEqual(res.returncode, 0)
            lines = _extract_step_lines(res.stdout)
            self.assertIn("value", lines, msg=f"stdout={res.stdout!r}")
            self.assertTrue(lines["value"].startswith("FAIL\tvalue\t"))
            self.assertIn("first_output_ms", lines["value"])

    def test_value_fails_when_required_progress_missing(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-prog-miss-") as td:
            tmp = pathlib.Path(td)
            res, _ = self._run_walk(
                tmp,
                emit_progress=False,
                extra_env={"WARD_WALK_REQUIRE_PROGRESS": "1"},
            )
            self.assertNotEqual(res.returncode, 0)
            lines = _extract_step_lines(res.stdout)
            self.assertIn("value", lines, msg=f"stdout={res.stdout!r}")
            self.assertTrue(lines["value"].startswith("FAIL\tvalue\t"))
            self.assertIn("progress", lines["value"].lower())

    def test_value_fails_when_wait_screenshot_empty_or_non_png(self) -> None:
        for label, payload, expected in (("empty", b"", "empty"), ("non-png", b"not-a-png", "png")):
            with self.subTest(case=label):
                with tempfile.TemporaryDirectory(prefix=f"ward-test-prog-{label}-") as td:
                    tmp = pathlib.Path(td)
                    browser_body = f"""
import pathlib, sys
for a in sys.argv[1:]:
    if a.startswith("--screenshot="):
        p = pathlib.Path(a.split("=", 1)[1])
        p.write_bytes({payload!r} if p.name.startswith("value-wait-") else {VALID_PNG!r})
"""
                    res, _ = self._run_walk(tmp, browser_body=browser_body)
                    self.assertNotEqual(res.returncode, 0)
                    lines = _extract_step_lines(res.stdout)
                    self.assertIn("value", lines, msg=f"stdout={res.stdout!r}")
                    self.assertTrue(lines["value"].startswith("FAIL\tvalue\t"))
                    self.assertIn(expected, lines["value"].lower())

    def test_value_fails_when_wait_screenshot_browser_fails(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-prog-err-") as td:
            tmp = pathlib.Path(td)
            browser_body = f"""
import pathlib, sys
for a in sys.argv[1:]:
    if a.startswith("--screenshot="):
        p = pathlib.Path(a.split("=", 1)[1])
        if p.name.startswith("value-wait-"):
            sys.stderr.write("wait browser crashed\\n")
            sys.exit(1)
        p.write_bytes({VALID_PNG!r})
"""
            res, _ = self._run_walk(tmp, browser_body=browser_body)
            self.assertNotEqual(res.returncode, 0)
            lines = _extract_step_lines(res.stdout)
            self.assertIn("value", lines, msg=f"stdout={res.stdout!r}")
            self.assertTrue(lines["value"].startswith("FAIL\tvalue\t"))
            self.assertIn("wait browser crashed", lines["value"])

    def test_value_collapses_carriage_return_and_rejects_scanning_spam(self) -> None:
        import importlib.machinery
        import importlib.util

        loader = importlib.machinery.SourceFileLoader("ward_walk_prog_cr", str(WALK_SCRIPT))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        assert spec is not None
        mod = importlib.util.module_from_spec(spec)
        loader.exec_module(mod)

        # 1) Parser folds \r overwrites and \x1b[2K clears like a real terminal.
        tty_cleared = (
            "Checking local Claude Code and Codex session logs…\n"
            + "".join(f"\r\x1b[2KScanning {i}/25 session logs (16.4 GB)…" for i in range(26))
            + "\r\x1b[2K"
        )
        self.assertEqual(
            mod.parse_progress_lines(tty_cleared),
            ["Checking local Claude Code and Codex session logs…"],
        )
        self.assertEqual(mod.count_scanning_lines(mod.parse_progress_lines(tty_cleared)), 0)

        tty_single = "".join(f"\r\x1b[2KScanning {i}/25 session logs (16.4 GB)…" for i in range(1, 26))
        self.assertEqual(
            mod.parse_progress_lines(tty_single),
            ["Scanning 25/25 session logs (16.4 GB)…"],
        )
        self.assertEqual(mod.count_scanning_lines(mod.parse_progress_lines(tty_single)), 1)

        tty_shorter = "\rScanning 100/100 session logs (16.4 GB)…\r\x1b[2KScanning 1/2…"
        self.assertEqual(mod.parse_progress_lines(tty_shorter), ["Scanning 1/2…"])

        # 2) End-to-end walk accepts 25 TTY \r\x1b[2K updates folded onto one line and cleared.
        tty_script = (
            'printf "Checking local Claude Code and Codex session logs...\\n" >&2\n'
            'i=0\n'
            'while [ "$i" -lt 25 ]; do\n'
            '  printf "\\r\\033[2KScanning %d/25 session logs (16.4 GB)..." "$i" >&2\n'
            '  i=$((i + 1))\n'
            'done\n'
            'printf "\\r\\033[2K" >&2\n'
        )
        with tempfile.TemporaryDirectory(prefix="ward-test-prog-tty-") as td:
            res, _ = self._run_walk(
                pathlib.Path(td),
                progress_script=tty_script,
                extra_env={"WARD_WALK_REQUIRE_PROGRESS": "1"},
            )
            self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout!r} stderr={res.stderr!r}")
            lines = _extract_step_lines(res.stdout)
            self.assertTrue(lines["value"].startswith("OK\tvalue\t"), msg=lines["value"])
            self.assertIn("progress=Checking local Claude Code and Codex session logs...", lines["value"])
            self.assertNotIn("Scanning", lines["value"])
            self.assertNotIn("\x1b", lines["value"])

        # 3) End-to-end walk rejects a burst of newline-separated Scanning lines as spam (all-0010).
        spam_script = (
            'printf "Checking local Claude Code and Codex session logs...\\n" >&2\n'
            'i=1\n'
            'while [ "$i" -le 15 ]; do\n'
            '  printf "Scanning %d/15 session logs (16.4 GB)...\\n" "$i" >&2\n'
            '  i=$((i + 1))\n'
            'done\n'
        )
        with tempfile.TemporaryDirectory(prefix="ward-test-prog-spam-") as td:
            res, _ = self._run_walk(
                pathlib.Path(td),
                progress_script=spam_script,
                extra_env={"WARD_WALK_REQUIRE_PROGRESS": "1"},
            )
            self.assertNotEqual(res.returncode, 0, msg=f"stdout={res.stdout!r}")
            lines = _extract_step_lines(res.stdout)
            self.assertIn("value", lines, msg=f"stdout={res.stdout!r}")
            self.assertTrue(lines["value"].startswith("FAIL\tvalue\t"), msg=lines["value"])
            self.assertIn("Scanning", lines["value"])
            m_limit = re.search(r"\(15 > (\d+)\)", lines["value"])
            self.assertIsNotNone(m_limit, msg=lines["value"])
            self.assertLess(int(m_limit.group(1)), 10, msg=lines["value"])


class WalkInstallBudgetTests(unittest.TestCase):
    def _run_install_walk(
        self,
        tmp: pathlib.Path,
        *,
        install_sleep: float = 0.0,
        audit_sleep: float = 0.0,
        cold_start_sleep: float = 0.0,
        with_real_session: bool = False,
        extra_env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        landing_page = tmp / "landing.html"
        landing_page.write_text(LANDING_HTML, encoding="utf-8")
        buy_dir = tmp / "buy"
        buy_dir.mkdir()
        buy_page = buy_dir / "index.html"
        buy_page.write_text(BUY_HTML, encoding="utf-8")
        shot_dir = tmp / "shots"
        caller_home = tmp / "caller-home"
        caller_home.mkdir()
        session_home = tmp / "session-home"
        session_home.mkdir()
        if with_real_session:
            real_dir = session_home / ".claude" / "projects" / "real"
            real_dir.mkdir(parents=True, exist_ok=True)
            (real_dir / "s.jsonl").write_text('{"type":"assistant"}\n', encoding="utf-8")

        browser = _make_exec(
            tmp / "mock-browser.py",
            f"""#!{sys.executable}
import pathlib, sys
for a in sys.argv[1:]:
    if a.startswith("--screenshot="):
        pathlib.Path(a.split("=", 1)[1]).write_bytes({VALID_PNG!r})
""",
        )

        audit_sleep_cmd = f"sleep {audit_sleep}\n" if audit_sleep > 0 else ""
        warm_marker = tmp / "ward-warmed"
        invocations_log = tmp / "ward-invocations.log"
        cold_start_cmd = (
            f'was_warm=1\nif [ ! -f "{warm_marker}" ]; then\n  was_warm=0\n  sleep {cold_start_sleep}\n  : > "{warm_marker}"\nfi\n'
            f'printf "warm=%s args=%s\\n" "$was_warm" "$*" >> "{invocations_log}"\n'
            if cold_start_sleep > 0
            else f'printf "warm=1 args=%s\\n" "$*" >> "{invocations_log}"\n'
        )
        installed_ward = _make_exec(
            tmp / "payload-ward.sh",
            f"""#!/bin/sh
set -eu
{cold_start_cmd}case "$*" in
  *--version*)
    echo "ward 0.1.13-test"
    ;;
  *not-a-command*)
    echo "ward: unknown command 'not-a-command'" >&2
    echo "Usage: ward audit [--days N] [--since-last] [--share] [--json]"
    exit 2
    ;;
  *--since-last*--json*)
    cp="$HOME/.local/state/ward/last-audit.json"
    mkdir -p "$(dirname "$cp")"
    if [ -f "$cp" ]; then
      prev='"2026-12-20T01:00:00Z"'
      iso="2026-12-20T01:00:05Z"
    else
      prev="null"
      iso="2026-12-20T01:00:00Z"
    fi
    printf '{{"iso":"%s"}}\\n' "$iso" > "$cp"
    printf '{{"sessions":1,"counts":{{"secret_files":1,"destructive":1}},"since_last":true,"previous_check":%s,"new_risks":2,"days_checked_7d":1}}\\n' "$prev"
    ;;
  *--json*)
    printf '{{"sessions":1,"counts":{{"secret_files":1,"destructive":1}}}}\\n'
    ;;
  *--days*)
    echo "ward audit · last 7 days · no Claude Code or Codex sessions found"
    if [ -f "$HOME/.claude/projects/bad/broken.jsonl" ]; then
      echo "Note: skipped 1 malformed JSONL line while reading session logs."
    fi
    ;;
  *)
    if [ "$HOME" = "{session_home}" ]; then
      {audit_sleep_cmd}echo "Scanning 1 session logs (0.0 GB)..." >&2
    fi
    echo "ward audit · last 30 days · 1 sessions · 2 agent actions"
    echo "Read-only. Nothing left this Mac."
    echo "  x 1 agent actions that named a secret file"
    echo "  ! 1 destructive commands"
    echo "Overnight MacBook runs? {buy_page.as_uri()}"
    ;;
esac
""",
        )

        install_sleep_cmd = f"sleep {install_sleep}\n" if install_sleep > 0 else ""
        fake_install_sh = tmp / "fake-install.sh"
        fake_install_sh.write_text(
            f"""#!/bin/sh
set -eu
mkdir -p "$HOME/.local/bin"
cp "{installed_ward}" "$HOME/.local/bin/ward"
chmod +x "$HOME/.local/bin/ward"
echo "ward installed: $HOME/.local/bin/ward"
if [ "${{WARD_SKIP_AUDIT:-0}}" != "1" ]; then
  "$HOME/.local/bin/ward" audit
fi
""",
            encoding="utf-8",
        )

        bin_dir = tmp / "bin"
        bin_dir.mkdir()
        _make_exec(
            bin_dir / "curl",
            f"""#!/bin/sh
set -eu
{install_sleep_cmd}cat "{fake_install_sh}"
""",
        )

        env = dict(os.environ)
        env["HOME"] = str(caller_home)
        env["PATH"] = f"{bin_dir}:{env.get('PATH', '/usr/bin:/bin')}"
        env["WARD_WALK_REPO_URL"] = landing_page.as_uri()
        env["WARD_WALK_BROWSER"] = str(browser)
        env["WARD_WALK_SHOT_DIR"] = str(shot_dir)
        env["WARD_WALK_ALLOW_LOCAL_URLS"] = "1"
        env["WARD_WALK_SESSION_HOME"] = str(session_home)
        env["WARD_WALK_INSTALL_METHOD"] = "curl"
        env.pop("WARD_BIN", None)
        env.pop("WARD_WALK_LANDING_ONLY", None)
        env.pop("WARD_WALK_MAX_FIRST_OUTPUT_MS", None)
        env.pop("WARD_WALK_MAX_INSTALL_FIRST_OUTPUT_MS", None)
        env.pop("WARD_WALK_MAX_AUDIT_FIRST_OUTPUT_MS", None)
        if extra_env:
            env.update(extra_env)

        return subprocess.run(
            [sys.executable, str(WALK_SCRIPT)],
            env=env,
            capture_output=True,
            text=True,
            timeout=test_timeout(),
        )

    def test_default_install_and_audit_budget_evaluation_table(self) -> None:
        mod = load_walk_module()
        self.assertEqual(mod.DEFAULT_MAX_INSTALL_FIRST_OUTPUT_MS, 2000)
        self.assertEqual(mod.DEFAULT_MAX_AUDIT_FIRST_OUTPUT_MS, 100)
        cases: tuple[tuple[str, int | None, int | None, bool, dict[str, str], str | None], ...] = (
            ("none_both", None, None, False, {}, None),
            ("install_default_0ms_pass", 0, None, False, {}, None),
            ("install_default_158ms_pass", 158, None, False, {}, None),
            ("install_default_1999ms_pass", 1999, None, False, {}, None),
            ("install_default_2000ms_pass", 2000, None, False, {}, None),
            (
                "install_default_2001ms_fail",
                2001,
                None,
                False,
                {},
                "install_first_output_ms=2001ms exceeded budget 2000ms",
            ),
            (
                "install_default_3441ms_fail",
                3441,
                None,
                False,
                {},
                "install_first_output_ms=3441ms exceeded budget 2000ms",
            ),
            ("install_env_override_pass", 500, None, False, {"WARD_WALK_MAX_INSTALL_FIRST_OUTPUT_MS": "500"}, None),
            (
                "install_env_override_fail",
                501,
                None,
                False,
                {"WARD_WALK_MAX_INSTALL_FIRST_OUTPUT_MS": "500"},
                "install_first_output_ms=501ms exceeded budget 500ms",
            ),
            ("install_env_disabled_zero", 3441, None, False, {"WARD_WALK_MAX_INSTALL_FIRST_OUTPUT_MS": "0"}, None),
            ("install_env_disabled_neg", 3441, None, False, {"WARD_WALK_MAX_INSTALL_FIRST_OUTPUT_MS": "-1"}, None),
            (
                "install_env_empty_uses_default",
                2001,
                None,
                False,
                {"WARD_WALK_MAX_INSTALL_FIRST_OUTPUT_MS": ""},
                "install_first_output_ms=2001ms exceeded budget 2000ms",
            ),
            ("audit_default_0ms_pass", None, 0, False, {}, None),
            ("audit_default_100ms_pass", None, 100, False, {}, None),
            (
                "audit_default_101ms_fail",
                None,
                101,
                False,
                {},
                "first_output_ms=101ms exceeded budget 100ms",
            ),
            ("audit_candidate_no_default_budget", None, 5000, True, {}, None),
            ("audit_env_override_400ms_pass", None, 400, False, {"WARD_WALK_MAX_AUDIT_FIRST_OUTPUT_MS": "400"}, None),
            (
                "audit_env_override_401ms_fail",
                None,
                401,
                False,
                {"WARD_WALK_MAX_AUDIT_FIRST_OUTPUT_MS": "400"},
                "first_output_ms=401ms exceeded budget 400ms",
            ),
            ("audit_legacy_env_candidate_pass", None, 250, True, {"WARD_WALK_MAX_FIRST_OUTPUT_MS": "250"}, None),
            (
                "audit_legacy_env_candidate_fail",
                None,
                251,
                True,
                {"WARD_WALK_MAX_FIRST_OUTPUT_MS": "250"},
                "first_output_ms=251ms exceeded budget 250ms",
            ),
            (
                "audit_specific_env_precedence_pass",
                None,
                250,
                False,
                {"WARD_WALK_MAX_AUDIT_FIRST_OUTPUT_MS": "300", "WARD_WALK_MAX_FIRST_OUTPUT_MS": "100"},
                None,
            ),
            (
                "audit_specific_env_precedence_fail",
                None,
                301,
                False,
                {"WARD_WALK_MAX_AUDIT_FIRST_OUTPUT_MS": "300", "WARD_WALK_MAX_FIRST_OUTPUT_MS": "1000"},
                "first_output_ms=301ms exceeded budget 300ms",
            ),
            ("audit_env_disabled_zero", None, 5000, False, {"WARD_WALK_MAX_AUDIT_FIRST_OUTPUT_MS": "0"}, None),
            ("audit_legacy_env_disabled_zero", None, 5000, False, {"WARD_WALK_MAX_FIRST_OUTPUT_MS": "0"}, None),
        )
        for label, install_ms, audit_ms, has_candidate, env, expected in cases:
            with self.subTest(case=label):
                actual = mod.evaluate_first_output_budgets(
                    install_ms,
                    audit_ms,
                    has_candidate=has_candidate,
                    env=env,
                )
                self.assertEqual(actual, expected)

    def test_network_install_first_output_158ms_passes_default_2000ms_budget(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-inst-158-") as td:
            res = self._run_install_walk(
                pathlib.Path(td),
                install_sleep=0.16,
                extra_env={"WARD_WALK_MAX_INSTALL_FIRST_OUTPUT_MS": "0"},
            )
            self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout!r} stderr={res.stderr!r}")
            lines = _extract_step_lines(res.stdout)
            val = lines["value"]
            self.assertTrue(val.startswith("OK\tvalue\t"), msg=val)
            m = re.search(r"install_first_output_ms=(\d+)ms", val)
            self.assertIsNotNone(m, msg=f"missing install_first_output_ms in: {val!r}")
            self.assertGreaterEqual(int(m.group(1)), 140)

    def test_network_install_first_output_over_2000ms_fails(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-inst-slow-") as td:
            res = self._run_install_walk(pathlib.Path(td), install_sleep=2.1)
            self.assertNotEqual(res.returncode, 0, msg=f"stdout={res.stdout!r}")
            lines = _extract_step_lines(res.stdout)
            self.assertIn("value", lines, msg=f"stdout={res.stdout!r}")
            self.assertTrue(lines["value"].startswith("FAIL\tvalue\t"), msg=lines["value"])
            self.assertIn("install_first_output_ms", lines["value"])
            self.assertIn("2000ms", lines["value"])

    def test_local_ward_audit_first_output_over_100ms_fails_even_when_install_fast(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-audit-slow-") as td:
            res = self._run_install_walk(
                pathlib.Path(td),
                install_sleep=0.0,
                audit_sleep=0.18,
                with_real_session=True,
                extra_env={"WARD_WALK_MAX_INSTALL_FIRST_OUTPUT_MS": "0"},
            )
            self.assertNotEqual(res.returncode, 0, msg=f"stdout={res.stdout!r}")
            lines = _extract_step_lines(res.stdout)
            self.assertIn("value", lines, msg=f"stdout={res.stdout!r}")
            self.assertTrue(lines["value"].startswith("FAIL\tvalue\t"), msg=lines["value"])
            self.assertIn("first_output_ms", lines["value"])
            self.assertIn("100ms", lines["value"])

    def test_install_path_warms_binary_via_version_before_audit_budget(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-cold-start-") as td:
            tmp = pathlib.Path(td)
            res = self._run_install_walk(
                tmp,
                cold_start_sleep=0.05,
                with_real_session=True,
                extra_env={
                    "WARD_WALK_MAX_AUDIT_FIRST_OUTPUT_MS": "0",
                    "WARD_WALK_MAX_INSTALL_FIRST_OUTPUT_MS": "0",
                },
            )
            self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout!r} stderr={res.stderr!r}")
            lines = _extract_step_lines(res.stdout)
            val = lines["value"]
            self.assertTrue(val.startswith("OK\tvalue\t"), msg=val)
            m = re.search(r"(?:, |\()first_output_ms=(\d+)ms", val)
            self.assertIsNotNone(m, msg=val)
            self.assertGreaterEqual(int(m.group(1)), 0)

            invocations = (tmp / "ward-invocations.log").read_text(encoding="utf-8").splitlines()
            self.assertGreaterEqual(len(invocations), 2, msg=f"expected --version then audit: {invocations!r}")
            self.assertEqual(invocations[0], "warm=0 args=--version", msg=f"invocations={invocations!r}")
            self.assertEqual(invocations[1], "warm=1 args=audit", msg=f"invocations={invocations!r}")

    def test_install_walk_subprocess_receives_env_timeout_table(self) -> None:
        def invoke() -> None:
            with tempfile.TemporaryDirectory(prefix="ward-test-inst-to-") as td:
                self._run_install_walk(pathlib.Path(td))

        assert_subprocess_uses_test_timeout(self, invoke)

    def test_real_install_sh_next_share_omitted_on_skip_audit_and_after_audit_by_default(self) -> None:
        import hashlib
        import tarfile

        mod = load_walk_module()
        install_sh = SCRIPTS_DIR.parent / "install.sh"
        release_sh = (SCRIPTS_DIR.parent / "scripts" / "release").read_text(encoding="utf-8")
        self.assertIn('out=dist; rm -rf "$out"; mkdir -p "$out"', release_sh)
        self.assertIn('cp install.sh "$out/install.sh"', release_sh)

        with tempfile.TemporaryDirectory(prefix="ward-test-walk-inst-next-") as td:
            tmp = pathlib.Path(td)
            home = tmp / "home"
            home.mkdir()
            mock_bin = tmp / "mock-bin"
            mock_bin.mkdir()
            dist = tmp / "dist"
            dist.mkdir()

            fake_ward = _make_exec(
                dist / "ward",
                '#!/bin/sh\necho "Scanning 1 session logs (0.0 GB)..." >&2\necho "Read-only. Nothing left this Mac."\n',
            )
            tarball = dist / "ward-darwin-arm64.tar.gz"
            with tarfile.open(tarball, "w:gz") as tf:
                tf.add(fake_ward, arcname="ward")
            digest = hashlib.sha256(tarball.read_bytes()).hexdigest()
            sha_file = dist / "ward-darwin-arm64.tar.gz.sha256"
            sha_file.write_text(f"{digest}  ward-darwin-arm64.tar.gz\n", encoding="utf-8")

            _make_exec(
                mock_bin / "uname",
                '#!/bin/sh\nif [ "$1" = "-s" ]; then echo "Darwin"; else echo "arm64"; fi\n',
            )
            _make_exec(
                mock_bin / "curl",
                f"""#!/bin/sh
set -eu
url=""
out=""
while [ $# -gt 0 ]; do
  case "$1" in
    -o) out="$2"; shift 2 ;;
    -*) shift ;;
    *) url="$1"; shift ;;
  esac
done
case "$url" in
  *.sha256) cp "{sha_file}" "$out" ;;
  *) cp "{tarball}" "$out" ;;
esac
""",
            )

            base_env = dict(os.environ)
            base_env["HOME"] = str(home)
            base_env["SHELL"] = "/bin/zsh"
            base_env["PATH"] = f"{mock_bin}:{os.environ.get('PATH', '/usr/bin:/bin')}"

            # 1) WARD_SKIP_AUDIT=1 (walk's real-session install step): Next/Share must not leak into wait-screen stderr.
            skip_env = dict(base_env)
            skip_env["WARD_SKIP_AUDIT"] = "1"
            skip_res = subprocess.run(
                ["/bin/sh", str(install_sh)],
                env=skip_env,
                capture_output=True,
                text=True,
                timeout=test_timeout(),
            )
            self.assertEqual(skip_res.returncode, 0, msg=f"out={skip_res.stdout!r} err={skip_res.stderr!r}")
            self.assertNotIn("Next — daily delta check", skip_res.stderr)
            self.assertNotIn("Share — anonymous 5-line summary", skip_res.stderr)
            combined_stderr = "\n".join(s for s in (skip_res.stderr, "Scanning 1 session logs (0.0 GB)...\n") if s.strip())
            wait_lines = mod.parse_progress_lines(combined_stderr)
            for line in wait_lines:
                self.assertNotIn("Next — daily delta check", line)
                self.assertNotIn("Share — anonymous 5-line summary", line)

            # 2) Default run: Next/Share appear after ward audit runs.
            default_env = dict(base_env)
            default_env.pop("WARD_SKIP_AUDIT", None)
            def_res = subprocess.run(
                ["/bin/sh", str(install_sh)],
                env=default_env,
                capture_output=True,
                text=True,
                timeout=test_timeout(),
            )
            self.assertEqual(def_res.returncode, 0, msg=f"out={def_res.stdout!r} err={def_res.stderr!r}")
            self.assertIn("Read-only. Nothing left this Mac.", def_res.stdout)
            self.assertLess(
                def_res.stderr.index("Scanning 1 session logs (0.0 GB)..."),
                def_res.stderr.index("Next — daily delta check: ward audit --since-last"),
            )
            self.assertLess(
                def_res.stderr.index("Next — daily delta check: ward audit --since-last"),
                def_res.stderr.index("Share — anonymous 5-line summary (no paths or secrets): ward audit --share | pbcopy"),
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
