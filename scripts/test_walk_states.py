#!/usr/bin/env python3
"""Offline tests verifying scripts/walk empty-state, error-state, and pre-checkout shot checks."""
import json
import os
import pathlib
import re
import stat
import subprocess
import sys
import tempfile
import unittest

SCRIPTS_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from walk_test_helpers import WALK_SCRIPT, assert_subprocess_uses_test_timeout, test_timeout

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
    "<p>One-time price: $9.99</p>"
    "<p>Pay with Card or Apple Pay</p>"
    "<button>Checkout</button>"
    "</body></html>"
)

GOOD_WARD_BODY = """
import json, os, pathlib, sys
args = sys.argv[1:]
if "--version" in args:
    print("ward 0.1.11-test")
elif not args or args[0] != "audit":
    cmd = args[0] if args else ""
    print(f"ward: unknown command '{cmd}'", file=sys.stderr)
    print("Usage: ward audit [--days N] [--since-last] [--share] [--json]")
    sys.exit(2)
elif "--json" in args and "--since-last" in args:
    home = pathlib.Path(os.environ["HOME"])
    cp = home / ".local/state/ward/last-audit.json"
    prev = json.loads(cp.read_text(encoding="utf-8"))["iso"] if cp.is_file() else None
    cp.parent.mkdir(parents=True, exist_ok=True)
    iso = "2026-12-20T01:00:00Z" if prev is None else "2026-12-20T01:00:05Z"
    cp.write_text(json.dumps({"iso": iso}) + "\\n", encoding="utf-8")
    print(json.dumps({
        "version": "0.1.11-test",
        "days": 30,
        "sessions": 1,
        "actions": {"claude_code": 2, "codex": 0},
        "counts": {"secret_files": 1, "secrets_in_context": 0, "destructive": 1, "network": 1},
        "hosts": 1,
        "since_last": True,
        "previous_check": prev,
        "checked_at": iso,
        "new_risks": 2,
        "days_checked_7d": 1,
    }))
elif "--json" in args:
    print(json.dumps({"sessions": 1, "counts": {"secret_files": 0, "destructive": 0}}))
else:
    home = pathlib.Path(os.environ["HOME"])
    files = [p for rel in (".claude/projects", ".codex/sessions") if (home / rel).is_dir() for p in (home / rel).rglob("*.jsonl")]
    if not files:
        print("ward audit · last 7 days · no Claude Code or Codex sessions found")
        print("Older history? Try: ward audit --days 365")
        sys.exit(0)
    malformed = 0
    valid = 0
    for p in files:
        for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
            if not line.strip():
                continue
            try:
                json.loads(line)
                valid += 1
            except Exception:
                malformed += 1
    if malformed and not valid:
        print("ward audit · last 7 days · no Claude Code or Codex sessions found")
        print(f"Note: skipped {malformed} malformed JSONL line while reading session logs.")
        sys.exit(0)
    print("Read-only. Nothing left this Mac.")
    print("  x 1 agent actions that named a secret file")
    print("  ! 1 destructive commands")
    print(f"Running long sessions? Keep your Mac awake while agents work: {BUY_URI}")
"""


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


class WalkStatesTests(unittest.TestCase):
    def _run_walk(self, tmp: pathlib.Path, fake_ward_body: str, browser_body: str | None = None) -> subprocess.CompletedProcess[str]:
        landing_page = tmp / "landing.html"
        landing_page.write_text(LANDING_HTML, encoding="utf-8")
        buy_dir = tmp / "buy"
        buy_dir.mkdir()
        buy_page = buy_dir / "index.html"
        buy_page.write_text(BUY_HTML, encoding="utf-8")
        shot_dir = tmp / "shots"

        if browser_body is None:
            browser_body = f"""#!{sys.executable}
import pathlib, sys
for a in sys.argv[1:]:
    if a.startswith("--screenshot="):
        pathlib.Path(a.split("=", 1)[1]).write_bytes({VALID_PNG!r})
"""
        browser = _make_exec(tmp / "mock-browser.py", browser_body)
        fake_ward = _make_exec(
            tmp / "fake-ward.py",
            f"#!{sys.executable}\nBUY_URI = {buy_page.as_uri()!r}\n{fake_ward_body}\n",
        )

        env = dict(os.environ)
        env["WARD_WALK_REPO_URL"] = landing_page.as_uri()
        env["WARD_WALK_BROWSER"] = str(browser)
        env["WARD_WALK_SHOT_DIR"] = str(shot_dir)
        env["WARD_WALK_ALLOW_LOCAL_URLS"] = "1"
        env["WARD_WALK_SESSION_HOME"] = str(tmp / "no-real-sessions")
        env["WARD_BIN"] = str(fake_ward)
        env.pop("WARD_WALK_LANDING_ONLY", None)

        return subprocess.run(
            [sys.executable, str(WALK_SCRIPT)],
            env=env,
            capture_output=True,
            text=True,
            timeout=test_timeout(),
        )

    def test_empty_error_and_pre_checkout_shot_pass(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-states-") as td:
            res = self._run_walk(pathlib.Path(td), GOOD_WARD_BODY)
            self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout!r} stderr={res.stderr!r}")
            lines = _extract_step_lines(res.stdout)
            self.assertTrue(lines["pre-checkout"].startswith("OK\tpre-checkout\t"))
            self.assertIn("shot=", lines["pre-checkout"])
            self.assertTrue(lines["empty-state"].startswith("OK\tempty-state\t"))
            self.assertTrue(lines["error-state"].startswith("OK\terror-state\t"))

    def test_empty_state_fails_when_guidance_missing(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-empty-fail-") as td:
            bad_empty = GOOD_WARD_BODY.replace(
                'print("ward audit · last 7 days · no Claude Code or Codex sessions found")',
                'print("nothing here")',
            )
            res = self._run_walk(pathlib.Path(td), bad_empty)
            self.assertNotEqual(res.returncode, 0)
            lines = _extract_step_lines(res.stdout)
            self.assertTrue(lines["empty-state"].startswith("FAIL\tempty-state\t"))

    def test_error_state_fails_when_panicking_or_missing_usage(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-err-fail-") as td:
            bad_err = GOOD_WARD_BODY.replace(
                'print("Usage: ward audit [--days N] [--since-last] [--share] [--json]")',
                'print("thread main panicked at src/main.rs:1", file=sys.stderr); sys.exit(101)',
            )
            res = self._run_walk(pathlib.Path(td), bad_err)
            self.assertNotEqual(res.returncode, 0)
            lines = _extract_step_lines(res.stdout)
            self.assertTrue(lines["error-state"].startswith("FAIL\terror-state\t"))

    def test_error_state_fails_when_human_output_omits_skipped_notice(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-err-no-skip-") as td:
            bad_err = GOOD_WARD_BODY.replace(
                'print(f"Note: skipped {malformed} malformed JSONL line while reading session logs.")',
                'pass',
            )
            res = self._run_walk(pathlib.Path(td), bad_err)
            self.assertNotEqual(res.returncode, 0, msg=f"stdout={res.stdout!r}")
            lines = _extract_step_lines(res.stdout)
            self.assertIn("error-state", lines, msg=f"stdout={res.stdout!r}")
            self.assertTrue(lines["error-state"].startswith("FAIL\terror-state\t"), msg=lines["error-state"])

    def test_error_state_fails_when_unknown_subcommand_exits_zero_or_lacks_stderr_or_usage(self) -> None:
        cases = (
            (
                "exit-zero",
                'sys.exit(2)',
                'sys.exit(0)',
            ),
            (
                "empty-stderr",
                'print(f"ward: unknown command \'{cmd}\'", file=sys.stderr)',
                'pass',
            ),
            (
                "stderr-without-error-keyword",
                'print(f"ward: unknown command \'{cmd}\'", file=sys.stderr)',
                'print("hello", file=sys.stderr)',
            ),
            (
                "missing-usage",
                'print("Usage: ward audit [--days N] [--since-last] [--share] [--json]")',
                'pass',
            ),
            (
                "human-missing-skipped-notice",
                'print(f"Note: skipped {malformed} malformed JSONL line while reading session logs.")',
                'pass',
            ),
            (
                "human-nonzero-exit",
                'print(f"Note: skipped {malformed} malformed JSONL line while reading session logs.")\n        sys.exit(0)',
                'print(f"Note: skipped {malformed} malformed JSONL line while reading session logs.")\n        sys.exit(1)',
            ),
            (
                "human-panic-stderr",
                'print(f"Note: skipped {malformed} malformed JSONL line while reading session logs.")',
                'print("thread main panicked at src/main.rs:9", file=sys.stderr)',
            ),
        )
        for label, old, new in cases:
            with self.subTest(case=label):
                with tempfile.TemporaryDirectory(prefix=f"ward-test-err-{label}-") as td:
                    bad_err = GOOD_WARD_BODY.replace(old, new, 1)
                    self.assertNotEqual(bad_err, GOOD_WARD_BODY)
                    res = self._run_walk(pathlib.Path(td), bad_err)
                    self.assertNotEqual(res.returncode, 0, msg=f"case={label} stdout={res.stdout!r}")
                    lines = _extract_step_lines(res.stdout)
                    self.assertIn("error-state", lines, msg=f"stdout={res.stdout!r}")
                    self.assertTrue(lines["error-state"].startswith("FAIL\terror-state\t"), msg=lines["error-state"])

    def test_error_state_accepts_combined_stderr_error_and_usage(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-err-stderr-usage-") as td:
            stderr_usage = GOOD_WARD_BODY.replace(
                'print(f"ward: unknown command \'{cmd}\'", file=sys.stderr)\n    print("Usage: ward audit [--days N] [--since-last] [--share] [--json]")',
                'print(f"ward: unknown command \'{cmd}\'. Usage: ward audit [--days N] [--since-last] [--share] [--json]", file=sys.stderr)',
            )
            self.assertNotEqual(stderr_usage, GOOD_WARD_BODY)
            res = self._run_walk(pathlib.Path(td), stderr_usage)
            self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout!r} stderr={res.stderr!r}")
            lines = _extract_step_lines(res.stdout)
            self.assertTrue(lines["error-state"].startswith("OK\terror-state\t"), msg=lines["error-state"])

    def test_walk_subprocess_receives_env_timeout_table(self) -> None:
        def invoke() -> None:
            with tempfile.TemporaryDirectory(prefix="ward-test-states-to-") as td:
                self._run_walk(pathlib.Path(td), "pass")

        assert_subprocess_uses_test_timeout(self, invoke)


class WalkStateScreenshotsTests(WalkStatesTests):
    def _assert_state_shot(self, line: str, step: str, shot_dir: pathlib.Path) -> pathlib.Path:
        self.assertTrue(line.startswith(f"OK\t{step}\t"), msg=line)
        self.assertRegex(line, r"shot_ms=\d+ms")
        m = re.search(r"shot=([^\s,)]+)", line)
        self.assertIsNotNone(m, msg=f"missing shot= for {step}: {line!r}")
        shot_path = pathlib.Path(m.group(1))
        self.assertEqual(shot_path.parent.resolve(), shot_dir.resolve())
        self.assertTrue(
            shot_path.name.startswith(f"{step}-") and shot_path.name.endswith(".png"),
            msg=f"unexpected filename for {step}: {shot_path.name}",
        )
        self.assertTrue(shot_path.is_file(), msg=f"screenshot missing: {shot_path}")
        self.assertTrue(shot_path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))
        return shot_path

    def test_empty_and_error_states_capture_valid_png_screenshots(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-state-shots-") as td:
            tmp = pathlib.Path(td)
            res = self._run_walk(tmp, GOOD_WARD_BODY)
            self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout!r} stderr={res.stderr!r}")
            lines = _extract_step_lines(res.stdout)
            shot_dir = tmp / "shots"
            self._assert_state_shot(lines["empty-state"], "empty-state", shot_dir)
            self._assert_state_shot(lines["error-state"], "error-state", shot_dir)

    def test_empty_state_fails_when_screenshot_fails_empty_or_non_png(self) -> None:
        cases = (
            ("browser-fail", "sys.stderr.write('empty shot boom\\n'); sys.exit(1)", "empty shot boom"),
            ("empty-file", "p.write_bytes(b'')", "empty"),
            ("non-png", "p.write_bytes(b'not-png')", "png"),
        )
        for label, action, expected in cases:
            with self.subTest(case=label):
                with tempfile.TemporaryDirectory(prefix=f"ward-test-empty-shot-{label}-") as td:
                    browser_body = f"""#!{sys.executable}
import pathlib, sys
for a in sys.argv[1:]:
    if a.startswith("--screenshot="):
        p = pathlib.Path(a.split("=", 1)[1])
        if p.name.startswith("empty-state-"):
            {action}
        else:
            p.write_bytes({VALID_PNG!r})
"""
                    res = self._run_walk(pathlib.Path(td), GOOD_WARD_BODY, browser_body=browser_body)
                    self.assertNotEqual(res.returncode, 0)
                    lines = _extract_step_lines(res.stdout)
                    self.assertIn("empty-state", lines, msg=f"stdout={res.stdout!r}")
                    self.assertTrue(lines["empty-state"].startswith("FAIL\tempty-state\t"), msg=lines["empty-state"])
                    self.assertIn(expected, lines["empty-state"].lower())

    def test_error_state_fails_when_screenshot_fails_empty_or_non_png(self) -> None:
        cases = (
            ("browser-fail", "sys.stderr.write('error shot boom\\n'); sys.exit(1)", "error shot boom"),
            ("empty-file", "p.write_bytes(b'')", "empty"),
            ("non-png", "p.write_bytes(b'not-png')", "png"),
        )
        for label, action, expected in cases:
            with self.subTest(case=label):
                with tempfile.TemporaryDirectory(prefix=f"ward-test-error-shot-{label}-") as td:
                    browser_body = f"""#!{sys.executable}
import pathlib, sys
for a in sys.argv[1:]:
    if a.startswith("--screenshot="):
        p = pathlib.Path(a.split("=", 1)[1])
        if p.name.startswith("error-state-"):
            {action}
        else:
            p.write_bytes({VALID_PNG!r})
"""
                    res = self._run_walk(pathlib.Path(td), GOOD_WARD_BODY, browser_body=browser_body)
                    self.assertNotEqual(res.returncode, 0)
                    lines = _extract_step_lines(res.stdout)
                    self.assertIn("error-state", lines, msg=f"stdout={res.stdout!r}")
                    self.assertTrue(lines["error-state"].startswith("FAIL\terror-state\t"), msg=lines["error-state"])
                    self.assertIn(expected, lines["error-state"].lower())


if __name__ == "__main__":
    unittest.main(verbosity=2)
