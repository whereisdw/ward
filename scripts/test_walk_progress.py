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
            timeout=20,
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
            ["/bin/sh", "-c", "echo 'Scanning 1 session logs...' >&2; sleep 0.2; echo done"],
            dict(os.environ),
            5,
        )
        total_ms = int((time.monotonic() - t0) * 1000)
        self.assertEqual(rc, 0)
        self.assertIn("Scanning 1 session logs...", err)
        self.assertIn("done", out)
        self.assertLessEqual(first_ms, 100, msg=f"expected first output <= 100ms, got {first_ms}ms")
        self.assertGreaterEqual(total_ms, 180)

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


if __name__ == "__main__":
    unittest.main(verbosity=2)
