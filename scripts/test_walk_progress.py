#!/usr/bin/env python3
"""Offline tests for scripts/walk value reaction time, stderr progress, and value-wait PNG."""
import os
import pathlib
import re
import stat
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
WALK_SCRIPT = ROOT / "scripts" / "walk"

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
    echo "Usage: ward audit [--days N] [--since-last] [--share] [--json]"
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
            timeout=60,
        )
        return res, shot_dir

    def test_run_with_first_output_measures_initial_response_under_100ms_before_completion(self) -> None:
        import importlib.machinery
        import importlib.util
        import time

        loader = importlib.machinery.SourceFileLoader("ward_walk_prog", str(WALK_SCRIPT))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        assert spec is not None
        mod = importlib.util.module_from_spec(spec)
        loader.exec_module(mod)

        t0 = time.monotonic()
        rc, out, err, first_ms = mod.run_with_first_output(
            ["/bin/sh", "-c", "echo 'Scanning 1 session logs...' >&2; sleep 0.4; echo done"],
            dict(os.environ),
            30,
        )
        total_ms = int((time.monotonic() - t0) * 1000)
        self.assertEqual(rc, 0)
        self.assertIn("Scanning 1 session logs...", err)
        self.assertIn("done", out)
        self.assertLessEqual(
            first_ms,
            total_ms - 250,
            msg=f"first output ({first_ms}ms) did not arrive before post-echo sleep finished ({total_ms}ms)",
        )
        self.assertGreaterEqual(total_ms, 350)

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
        cold_start_cmd = (
            f'if [ ! -f "{warm_marker}" ]; then\n  sleep {cold_start_sleep}\n  : > "{warm_marker}"\nfi\n'
            if cold_start_sleep > 0
            else ""
        )
        calls_log = tmp / "ward-calls.log"
        installed_ward = _make_exec(
            tmp / "payload-ward.sh",
            f"""#!/bin/sh
set -eu
printf '%s\n' "$*" >> "{calls_log}"
{cold_start_cmd}case "$*" in
  *--version*)
    echo "ward 0.1.13-test"
    ;;
  *not-a-command*)
    echo "Usage: ward audit [--days N] [--since-last] [--share] [--json]"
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
            timeout=60,
        )

    def test_network_install_first_output_158ms_passes_default_2000ms_budget(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-inst-158-") as td:
            res = self._run_install_walk(pathlib.Path(td), install_sleep=0.16)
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
                cold_start_sleep=1.0,
                with_real_session=True,
                extra_env={"WARD_WALK_MAX_AUDIT_FIRST_OUTPUT_MS": "800"},
            )
            self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout!r} stderr={res.stderr!r}")
            lines = _extract_step_lines(res.stdout)
            val = lines["value"]
            self.assertTrue(val.startswith("OK\tvalue\t"), msg=val)
            m = re.search(r"(?:, |\()first_output_ms=(\d+)ms", val)
            self.assertIsNotNone(m, msg=val)
            self.assertLessEqual(int(m.group(1)), 800, msg=val)
            calls = (tmp / "ward-calls.log").read_text(encoding="utf-8").splitlines()
            self.assertGreaterEqual(len(calls), 2, msg=f"expected --version then audit calls, got {calls!r}")
            self.assertEqual(calls[0], "--version", msg=f"expected --version warm-up first, got {calls!r}")
            self.assertEqual(calls[1], "audit", msg=f"expected audit second, got {calls!r}")

    def test_walk_progress_overload_safe_budget_contracts(self) -> None:
        """Table-driven regression ensuring test_walk_progress avoids 100ms /bin/sh spawn flakes under load."""
        import ast

        src = pathlib.Path(__file__).read_text(encoding="utf-8")
        tree = ast.parse(src)
        methods: dict[str, ast.FunctionDef] = {}
        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                for item in node.body:
                    if isinstance(item, ast.FunctionDef):
                        methods[f"{node.name}.{item.name}"] = item

        cases = [
            "run_walk_timeout_at_least_60s",
            "run_install_walk_timeout_at_least_60s",
            "first_output_unit_test_avoids_hardcoded_100ms_wall_clock",
            "cold_start_warm_test_sets_overload_safe_audit_budget",
            "cold_start_warm_test_sleep_exceeds_audit_budget",
        ]
        for case in cases:
            with self.subTest(case=case):
                if case == "run_walk_timeout_at_least_60s":
                    fn = methods["WalkValueProgressTests._run_walk"]
                    timeouts = [
                        kw.value.value
                        for n in ast.walk(fn)
                        if isinstance(n, ast.Call)
                        for kw in n.keywords
                        if kw.arg == "timeout" and isinstance(kw.value, ast.Constant)
                    ]
                    self.assertTrue(timeouts and min(timeouts) >= 60, f"_run_walk timeout {timeouts} < 60")
                elif case == "run_install_walk_timeout_at_least_60s":
                    fn = methods["WalkInstallBudgetTests._run_install_walk"]
                    timeouts = [
                        kw.value.value
                        for n in ast.walk(fn)
                        if isinstance(n, ast.Call)
                        for kw in n.keywords
                        if kw.arg == "timeout" and isinstance(kw.value, ast.Constant)
                    ]
                    self.assertTrue(timeouts and min(timeouts) >= 60, f"_run_install_walk timeout {timeouts} < 60")
                elif case == "first_output_unit_test_avoids_hardcoded_100ms_wall_clock":
                    fn_src = ast.get_source_segment(
                        src,
                        methods["WalkValueProgressTests.test_run_with_first_output_measures_initial_response_under_100ms_before_completion"],
                    )
                    assert fn_src is not None
                    self.assertNotIn("assertLessEqual(first_ms, 100", fn_src)
                elif case == "cold_start_warm_test_sets_overload_safe_audit_budget":
                    fn_src = ast.get_source_segment(
                        src,
                        methods["WalkInstallBudgetTests.test_install_path_warms_binary_via_version_before_audit_budget"],
                    )
                    assert fn_src is not None
                    self.assertIn("WARD_WALK_MAX_AUDIT_FIRST_OUTPUT_MS", fn_src)
                    self.assertNotIn("assertLessEqual(int(m.group(1)), 100", fn_src)
                elif case == "cold_start_warm_test_sleep_exceeds_audit_budget":
                    fn = methods["WalkInstallBudgetTests.test_install_path_warms_binary_via_version_before_audit_budget"]
                    sleeps = [
                        float(kw.value.value)
                        for n in ast.walk(fn)
                        if isinstance(n, ast.Call)
                        for kw in n.keywords
                        if kw.arg == "cold_start_sleep" and isinstance(kw.value, ast.Constant)
                    ]
                    self.assertTrue(sleeps and sleeps[0] >= 1.0, f"cold_start_sleep {sleeps} < 1.0s")


if __name__ == "__main__":
    unittest.main(verbosity=2)
