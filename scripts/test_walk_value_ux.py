#!/usr/bin/env python3
"""Offline tests for scripts/walk PTY stdout/stderr capture and last-line checkout link check."""
import html as html_lib
import importlib.machinery
import importlib.util
import os
import pathlib
import re
import signal
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import urllib.parse

SCRIPTS_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from walk_test_helpers import (
    DEFAULT_WAIT_TIMEOUT,
    WALK_SCRIPT,
    assert_subprocess_uses_test_timeout,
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


def _load_walk():
    loader = importlib.machinery.SourceFileLoader("ward_walk_value_ux", str(WALK_SCRIPT))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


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


class WalkValueUxTests(unittest.TestCase):
    def _run_walk(
        self,
        tmp: pathlib.Path,
        *,
        audit_body: str,
        capture_wait_html: pathlib.Path | None = None,
        extra_env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        landing_page = tmp / "landing.html"
        landing_page.write_text(LANDING_HTML, encoding="utf-8")
        buy_dir = tmp / "buy"
        buy_dir.mkdir()
        buy_page = buy_dir / "index.html"
        buy_page.write_text(BUY_HTML, encoding="utf-8")
        shot_dir = tmp / "shots"
        empty_home = tmp / "empty-home"
        empty_home.mkdir()

        capture_code = ""
        if capture_wait_html is not None:
            capture_code = f"""
if shot_path is not None and shot_path.name.startswith("value-wait-") and url.startswith("file://"):
    html_src = pathlib.Path(urllib.parse.unquote(urllib.parse.urlparse(url).path))
    pathlib.Path({str(capture_wait_html)!r}).write_text(html_src.read_text(encoding="utf-8"), encoding="utf-8")
"""

        browser = _make_exec(
            tmp / "mock-browser.py",
            f"""#!{sys.executable}
import pathlib, sys, urllib.parse
shot_path = None
url = sys.argv[-1]
for a in sys.argv[1:]:
    if a.startswith("--screenshot="):
        shot_path = pathlib.Path(a.split("=", 1)[1])
{capture_code}
if shot_path is not None:
    shot_path.write_bytes({VALID_PNG!r})
""",
        )

        rendered_audit_body = audit_body.replace("__BUY_URL__", buy_page.as_uri())
        fake_ward = _make_exec(
            tmp / "fake-ward.sh",
            f"""#!/bin/sh
set -eu
case "$*" in
  *--version*)
    echo "ward 0.1.69-test"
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
{rendered_audit_body}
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

        return subprocess.run(
            [sys.executable, str(WALK_SCRIPT)],
            env=env,
            capture_output=True,
            text=True,
            timeout=test_timeout(),
        )

    def test_run_with_first_output_stderr_pty_gives_child_tty(self) -> None:
        walk = _load_walk()
        rc, out, err, first_ms = walk.run_with_first_output(
            [
                sys.executable,
                "-c",
                (
                    "import sys; "
                    "print('tty=' + str(sys.stderr.isatty())); "
                    "sys.stderr.write('\\r\\x1b[2KScanning 10/100 session logs (10% · ~20s left · 16.4 GB)…'); "
                    "sys.stderr.write('\\r\\x1b[2KScanning 62/100 session logs (62% · ~15s left · 16.4 GB)…'); "
                    "sys.stderr.write('\\r\\x1b[2K'); "
                    "sys.stderr.flush()"
                ),
            ],
            dict(os.environ),
            5,
            stderr_pty=True,
        )
        self.assertEqual(rc, 0)
        self.assertIn("tty=True", out)
        self.assertIn("62%", err)
        self.assertIn("~15s left", err)
        self.assertGreaterEqual(first_ms, 0)

    def _wait_for_child(self, proc: subprocess.Popen[bytes]) -> int:
        return proc.wait(timeout=wait_timeout())

    def test_run_with_first_output_stderr_pty_retains_output_when_child_exits_before_poll(self) -> None:
        """Deterministically simulate parent preemption until child exit; PTY stderr must not be lost."""
        walk = _load_walk()
        real_popen = subprocess.Popen

        def popen_then_wait(*args, **kwargs):
            proc = real_popen(*args, **kwargs)
            self._wait_for_child(proc)
            return proc

        with mock.patch.object(walk.subprocess, "Popen", side_effect=popen_then_wait):
            rc, out, err, first_ms = walk.run_with_first_output(
                [
                    sys.executable,
                    "-c",
                    (
                        "import sys; "
                        "print('tty=' + str(sys.stderr.isatty())); "
                        "sys.stderr.write('\\r\\x1b[2KScanning 62/100 session logs (62% · ~15s left · 16.4 GB)…'); "
                        "sys.stderr.write('\\r\\x1b[2K'); "
                        "sys.stderr.flush()"
                    ),
                ],
                dict(os.environ),
                5,
                stderr_pty=True,
            )
        self.assertEqual(rc, 0)
        self.assertIn("tty=True", out)
        self.assertIn("62%", err)
        self.assertIn("~15s left", err)
        self.assertGreaterEqual(first_ms, 0)

    def test_run_with_first_output_stderr_pty_no_loss_on_short_lived_child_repeat(self) -> None:
        """Repeated short-lived children writing to PTY stderr must never drop buffered output."""
        walk = _load_walk()
        cmd = [
            "/bin/sh",
            "-c",
            (
                "if [ -t 2 ]; then echo tty=True; else echo tty=False; fi; "
                "printf '\\r\\033[2KScanning 10/100 session logs (10%% · ~20s left · 16.4 GB)...' >&2; "
                "printf '\\r\\033[2KScanning 62/100 session logs (62%% · ~15s left · 16.4 GB)...' >&2; "
                "printf '\\r\\033[2K' >&2"
            ),
        ]
        for iteration in range(40):
            with self.subTest(iteration=iteration):
                rc, out, err, first_ms = walk.run_with_first_output(
                    cmd,
                    dict(os.environ),
                    5,
                    stderr_pty=True,
                )
                self.assertEqual(rc, 0)
                self.assertIn("tty=True", out)
                self.assertIn("62%", err, msg=f"iteration={iteration} dropped PTY stderr: {err!r}")
                self.assertIn("~15s left", err)
                self.assertGreaterEqual(first_ms, 0)

    def test_extract_wait_progress_lines_keeps_latest_overwritten_line_before_clear(self) -> None:
        walk = _load_walk()
        raw_tty = (
            "Checking local Claude Code and Codex session logs…\r\n"
            "\r\x1b[2KScanning 0/100 session logs (0% · 16.4 GB)…"
            "\r\x1b[2KScanning 31/100 session logs (31% · ~28s left · 16.4 GB)…"
            "\r\x1b[2KScanning 62/100 session logs (62% · ~15s left · 16.4 GB)…"
            "\r\x1b[2K"
        )
        self.assertEqual(
            walk.extract_wait_progress_lines(raw_tty),
            [
                "Checking local Claude Code and Codex session logs…",
                "Scanning 62/100 session logs (62% · ~15s left · 16.4 GB)…",
            ],
        )

        raw_stacked = (
            "Checking local Claude Code and Codex session logs…\n"
            "Scanning 10/100 session logs (10% · ~30s left · 16.4 GB)…\n"
            "Scanning 62/100 session logs (62% · ~15s left · 16.4 GB)…\n"
        )
        self.assertEqual(
            walk.extract_wait_progress_lines(raw_stacked),
            [
                "Checking local Claude Code and Codex session logs…",
                "Scanning 62/100 session logs (62% · ~15s left · 16.4 GB)…",
            ],
        )
        self.assertEqual(walk.extract_wait_progress_lines(""), [])

    def test_value_wait_screen_captures_single_pty_overwritten_line(self) -> None:
        audit_body = """    if [ -t 2 ]; then
      printf "Checking local Claude Code and Codex session logs...\\n" >&2
      printf "\\r\\033[2KScanning 15/100 session logs (15%% · ~25s left · 16.4 GB)..." >&2
      printf "\\r\\033[2KScanning 62/100 session logs (62%% · ~15s left · 16.4 GB)..." >&2
      printf "\\r\\033[2K" >&2
    else
      printf "Scanning 15/100 session logs (15%% · ~25s left · 16.4 GB)...\\n" >&2
      printf "Scanning 62/100 session logs (62%% · ~15s left · 16.4 GB)...\\n" >&2
      printf "NOT_A_TTY\\n" >&2
    fi
    echo "ward audit · last 7 days · 1 sessions · 2 agent actions"
    echo "Read-only. Nothing left this Mac."
    echo "  x 1 agent actions that named a secret file"
    echo "  ! 1 destructive commands"
    echo "Overnight MacBook runs? __BUY_URL__"
"""
        with tempfile.TemporaryDirectory(prefix="ward-test-ux-pty-") as td:
            tmp = pathlib.Path(td)
            wait_html_path = tmp / "captured-wait.html"
            res = self._run_walk(tmp, audit_body=audit_body, capture_wait_html=wait_html_path)
            self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout!r} stderr={res.stderr!r}")
            self.assertTrue(wait_html_path.is_file(), msg="value-wait-screen.html was not captured")
            wait_html = wait_html_path.read_text(encoding="utf-8")
            m_pre = re.search(r"<pre>(.*?)</pre>", wait_html, flags=re.S)
            self.assertIsNotNone(m_pre, msg=f"missing <pre> in wait html: {wait_html!r}")
            pre_text = html_lib.unescape(m_pre.group(1))
            self.assertNotIn("NOT_A_TTY", pre_text, msg=f"ward audit stderr was not a PTY: {pre_text!r}")
            self.assertNotIn("\x1b", pre_text)
            scanning_lines = [ln for ln in pre_text.splitlines() if ln.startswith("Scanning ")]
            self.assertEqual(
                scanning_lines,
                ["Scanning 62/100 session logs (62% · ~15s left · 16.4 GB)..."],
                msg=f"expected single latest progress line, got: {pre_text!r}",
            )

    def test_run_with_first_output_stdout_and_stderr_pty_separate_crlf_and_no_hang(self) -> None:
        walk = _load_walk()
        rc, out, err, first_ms = walk.run_with_first_output(
            [
                sys.executable,
                "-c",
                (
                    "import sys; "
                    "print('out_tty=' + str(sys.stdout.isatty())); "
                    "print('err_tty=' + str(sys.stderr.isatty())); "
                    "sys.stderr.write('\\r\\x1b[2KScanning 1/1...\\n'); "
                    "sys.stderr.flush()"
                ),
            ],
            dict(os.environ),
            5,
            stdout_pty=True,
            stderr_pty=True,
        )
        self.assertEqual(rc, 0)
        self.assertIn("out_tty=True", out)
        self.assertIn("err_tty=True", out)
        self.assertNotIn("\r\n", out)
        self.assertNotIn("Scanning", out)
        self.assertIn("Scanning 1/1", err)
        self.assertGreaterEqual(first_ms, 0)

        with tempfile.TemporaryDirectory(prefix="ward-test-stdout-pty-gc-") as td:
            pid_file = pathlib.Path(td) / "gc.pid"
            try:
                rc, out, err, _ = walk.run_with_first_output(
                    [
                        sys.executable,
                        "-c",
                        (
                            "import pathlib, subprocess, sys; "
                            "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); "
                            "pathlib.Path(sys.argv[1]).write_text(str(p.pid), encoding='utf-8'); "
                            "print('tty-parent-done')"
                        ),
                        str(pid_file),
                    ],
                    dict(os.environ),
                    timeout=5,
                    stdout_pty=True,
                    stderr_pty=True,
                )
            finally:
                if pid_file.is_file():
                    try:
                        os.kill(int(pid_file.read_text(encoding="utf-8").strip()), signal.SIGKILL)
                    except (ValueError, ProcessLookupError, PermissionError, OSError):
                        pass
            self.assertEqual(rc, 0)
            self.assertIn("tty-parent-done", out)
            self.assertNotIn("\r\n", out)

    def test_value_passes_when_tty_only_last_line_link_emitted_even_past_line_15_and_under_ci_no_tips(self) -> None:
        filler = "\n".join(f'    echo "  example finding line {i}"' for i in range(1, 20))
        audit_body = f"""    printf "\\r\\033[2KScanning 62/100 session logs (62%% · ~15s left · 16.4 GB)..." >&2
    printf "\\r\\033[2K" >&2
    echo "ward audit · last 7 days · 1 sessions · 2 agent actions"
    echo "Read-only. Nothing left this Mac."
    echo "  x 1 agent actions that named a secret file"
    echo "  ! 1 destructive commands"
{filler}
    echo "     2027-01-01  Claude Code  curl -s __BUY_URL__"
    if [ -t 1 ] && [ -z "${{CI:-}}" ] && [ -z "${{WARD_NO_TIPS:-}}" ]; then
      echo "Overnight MacBook runs? __BUY_URL__"
      echo ""
    fi
"""
        with tempfile.TemporaryDirectory(prefix="ward-test-ux-last-ok-") as td:
            res = self._run_walk(
                pathlib.Path(td),
                audit_body=audit_body,
                extra_env={"CI": "true", "WARD_NO_TIPS": "1"},
            )
            self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout!r} stderr={res.stderr!r}")
            lines = _extract_step_lines(res.stdout)
            self.assertTrue(lines["value"].startswith("OK\tvalue\t"), msg=lines["value"])

    def test_value_fails_when_checkout_link_missing_duplicate_or_middle(self) -> None:
        cases = (
            (
                "missing",
                "",
                "missing shared-wallet",
            ),
            (
                "duplicate",
                (
                    '    if [ -t 1 ]; then echo "Overnight MacBook runs? __BUY_URL__"; fi\n'
                    '    echo "  extra detail line"\n'
                    '    if [ -t 1 ]; then echo "Overnight MacBook runs? __BUY_URL__"; fi\n'
                ),
                "expected exactly 1 checkout link line",
            ),
            (
                "middle",
                (
                    '    if [ -t 1 ]; then echo "Overnight MacBook runs? __BUY_URL__"; fi\n'
                    '    echo "  trailing summary line after link"\n'
                ),
                "last non-empty line",
            ),
        )
        for label, tail, expected_msg in cases:
            with self.subTest(case=label):
                audit_body = (
                    '    printf "\\r\\033[2KScanning 62/100 session logs (62%% · ~15s left · 16.4 GB)..." >&2\n'
                    '    printf "\\r\\033[2K" >&2\n'
                    '    echo "ward audit · last 7 days · 1 sessions · 2 agent actions"\n'
                    '    echo "Read-only. Nothing left this Mac."\n'
                    '    echo "  x 1 agent actions that named a secret file"\n'
                    '    echo "  ! 1 destructive commands"\n'
                    f"{tail}"
                )
                with tempfile.TemporaryDirectory(prefix=f"ward-test-ux-link-{label}-") as td:
                    res = self._run_walk(pathlib.Path(td), audit_body=audit_body)
                    self.assertNotEqual(res.returncode, 0, msg=f"case={label} expected FAIL: {res.stdout!r}")
                    lines = _extract_step_lines(res.stdout)
                    self.assertIn("value", lines, msg=f"stdout={res.stdout!r}")
                    self.assertTrue(lines["value"].startswith("FAIL\tvalue\t"), msg=lines["value"])
                    self.assertIn(expected_msg, lines["value"])

    def test_brew_and_curl_paths_run_audit_on_stdout_pty_without_ci_or_no_tips(self) -> None:
        for method in ("brew", "curl"):
            with self.subTest(install_method=method):
                with tempfile.TemporaryDirectory(prefix=f"ward-test-ux-tty-{method}-") as td:
                    tmp = pathlib.Path(td)
                    landing_page = tmp / "landing.html"
                    landing_page.write_text(LANDING_HTML, encoding="utf-8")
                    buy_dir = tmp / "buy"
                    buy_dir.mkdir()
                    buy_page = buy_dir / "index.html"
                    buy_page.write_text(BUY_HTML, encoding="utf-8")
                    shot_dir = tmp / "shots"
                    caller_home = tmp / "caller-home"
                    caller_home.mkdir()
                    empty_home = tmp / "empty-home"
                    empty_home.mkdir()
                    brew_prefix = tmp / "homebrew"
                    brew_prefix.mkdir()

                    browser = _make_exec(
                        tmp / "mock-browser.py",
                        f"""#!{sys.executable}
import pathlib, sys
for a in sys.argv[1:]:
    if a.startswith("--screenshot="):
        pathlib.Path(a.split("=", 1)[1]).write_bytes({VALID_PNG!r})
""",
                    )
                    ward_payload = _make_exec(
                        tmp / "payload-ward.sh",
                        f"""#!/bin/sh
set -eu
case "$*" in
  *--version*)
    echo "ward 0.1.71-test"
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
    printf '{{"iso":"%s"}}\n' "$iso" > "$cp"
    printf '{{"sessions":1,"counts":{{"secret_files":1,"destructive":1}},"since_last":true,"previous_check":%s,"new_risks":2,"days_checked_7d":1}}\n' "$prev"
    ;;
  *--json*)
    printf '{{"sessions":1,"counts":{{"secret_files":1,"destructive":1}}}}\n'
    ;;
  *--days*)
    echo "ward audit · last 7 days · no Claude Code or Codex sessions found"
    if [ -f "$HOME/.claude/projects/bad/broken.jsonl" ]; then
      echo "Note: skipped 1 malformed JSONL line while reading session logs."
    fi
    ;;
  *)
    echo "Scanning 1 session logs..." >&2
    echo "ward audit · last 7 days · 1 sessions · 2 agent actions"
    echo "Read-only. Nothing left this Mac."
    echo "  x 1 agent actions that named a secret file"
    echo "  ! 1 destructive commands"
    if [ -t 1 ] && [ -z "${{CI:-}}" ] && [ -z "${{WARD_NO_TIPS:-}}" ]; then
      echo "Overnight MacBook runs? {buy_page.as_uri()}"
    fi
    ;;
esac
""",
                    )
                    bin_dir = tmp / "bin"
                    bin_dir.mkdir()
                    _make_exec(
                        bin_dir / "brew",
                        f"""#!/bin/sh
set -eu
case "${{1:-}}" in
  install)
    mkdir -p "{brew_prefix}/bin"
    cp "{ward_payload}" "{brew_prefix}/bin/ward"
    chmod +x "{brew_prefix}/bin/ward"
    echo "==> Pouring ward--0.1.71.arm64.bottle.tar.gz"
    ;;
  --prefix)
    printf '%s\n' "{brew_prefix}"
    ;;
esac
""",
                    )
                    fake_install_sh = tmp / "fake-install.sh"
                    fake_install_sh.write_text(
                        f"""#!/bin/sh
set -eu
mkdir -p "$HOME/.local/bin"
cp "{ward_payload}" "$HOME/.local/bin/ward"
chmod +x "$HOME/.local/bin/ward"
echo "ward installed: $HOME/.local/bin/ward"
if [ "${{WARD_SKIP_AUDIT:-0}}" != "1" ]; then
  "$HOME/.local/bin/ward" audit
fi
""",
                        encoding="utf-8",
                    )
                    _make_exec(
                        bin_dir / "curl",
                        f'#!/bin/sh\nset -eu\ncat "{fake_install_sh}"\n',
                    )

                    env = dict(os.environ)
                    env["HOME"] = str(caller_home)
                    env["PATH"] = f"{bin_dir}:/usr/bin:/bin"
                    env["WARD_WALK_REPO_URL"] = landing_page.as_uri()
                    env["WARD_WALK_BROWSER"] = str(browser)
                    env["WARD_WALK_SHOT_DIR"] = str(shot_dir)
                    env["WARD_WALK_ALLOW_LOCAL_URLS"] = "1"
                    env["WARD_WALK_SESSION_HOME"] = str(empty_home)
                    env["WARD_WALK_INSTALL_METHOD"] = method
                    env["WARD_WALK_MAX_INSTALL_FIRST_OUTPUT_MS"] = "5000"
                    env["WARD_WALK_MAX_AUDIT_FIRST_OUTPUT_MS"] = "5000"
                    env["CI"] = "1"
                    env["WARD_NO_TIPS"] = "1"
                    env.pop("WARD_BIN", None)
                    env.pop("WARD_WALK_LANDING_ONLY", None)
                    env.pop("WARD_WALK_BREW_WARD_BIN", None)

                    res = subprocess.run(
                        [sys.executable, str(WALK_SCRIPT)],
                        env=env,
                        capture_output=True,
                        text=True,
                        timeout=test_timeout(),
                    )
                    self.assertEqual(res.returncode, 0, msg=f"method={method} stdout={res.stdout!r} stderr={res.stderr!r}")
                    lines = _extract_step_lines(res.stdout)
                    self.assertTrue(lines["value"].startswith("OK\tvalue\t"), msg=lines["value"])

    def test_walk_subprocess_and_wait_receive_env_timeout_table(self) -> None:
        def invoke_walk() -> None:
            with tempfile.TemporaryDirectory(prefix="ward-test-value-ux-to-") as td:
                self._run_walk(pathlib.Path(td), audit_body="    echo ok\n")

        assert_subprocess_uses_test_timeout(self, invoke_walk)

        wait_cases = (
            (None, DEFAULT_WAIT_TIMEOUT),
            ("", DEFAULT_WAIT_TIMEOUT),
            ("0", DEFAULT_WAIT_TIMEOUT),
            ("-2", DEFAULT_WAIT_TIMEOUT),
            ("12.5", 12.5),
            (" 45 ", 45.0),
        )
        old_wait = os.environ.get("WARD_WALK_WAIT_TIMEOUT")
        try:
            for raw, expected in wait_cases:
                with self.subTest(wait_raw=raw):
                    if raw is None:
                        os.environ.pop("WARD_WALK_WAIT_TIMEOUT", None)
                    else:
                        os.environ["WARD_WALK_WAIT_TIMEOUT"] = raw
                    fake_proc = mock.Mock()
                    fake_proc.wait.return_value = 0
                    self._wait_for_child(fake_proc)
                    fake_proc.wait.assert_called_once_with(timeout=expected)
        finally:
            if old_wait is None:
                os.environ.pop("WARD_WALK_WAIT_TIMEOUT", None)
            else:
                os.environ["WARD_WALK_WAIT_TIMEOUT"] = old_wait


if __name__ == "__main__":
    unittest.main(verbosity=2)
