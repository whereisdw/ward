#!/usr/bin/env python3
"""Offline tests verifying PNG screenshot capture for every visited web screen in scripts/walk."""
import json
import os
import pathlib
import re
import signal
import stat
import subprocess
import sys
import tempfile
import unittest

SCRIPTS_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from walk_test_helpers import (
    WALK_SCRIPT,
    grandchild_sleep_seconds,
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


def _make_fake_ward(tmp: pathlib.Path, target_url: str) -> pathlib.Path:
    return _make_exec(
        tmp / "fake-ward.py",
        f"""#!{sys.executable}
import json, os, pathlib, sys
args = sys.argv[1:]
if "--version" in args:
    print("ward 0.1.7-test")
elif not args or args[0] != "audit":
    cmd = args[0] if args else ""
    print(f"ward: unknown command '{{cmd}}'", file=sys.stderr)
    print("Usage: ward audit [--days N] [--since-last] [--share] [--json]")
    sys.exit(2)
elif "--json" in args:
    cp = pathlib.Path(os.environ["HOME"]) / ".local/state/ward/last-audit.json"
    prev = json.loads(cp.read_text(encoding="utf-8"))["iso"] if cp.is_file() else None
    if "--since-last" in args:
        cp.parent.mkdir(parents=True, exist_ok=True)
        iso = "2026-12-20T01:00:00Z" if prev is None else "2026-12-20T01:00:05Z"
        cp.write_text(json.dumps({{"iso": iso}}) + "\\n", encoding="utf-8")
    print(json.dumps({{"sessions": 1, "counts": {{"secret_files": 1, "destructive": 1}}, "since_last": "--since-last" in args, "previous_check": prev, "new_risks": 2, "days_checked_7d": 1}}))
else:
    home = pathlib.Path(os.environ["HOME"])
    if (home / ".claude/projects/bad/broken.jsonl").is_file():
        print("ward audit · last 7 days · no Claude Code or Codex sessions found")
        print("Note: skipped 1 malformed JSONL line while reading session logs.")
        sys.exit(0)
    has_any = any((home / rel).is_dir() and any((home / rel).rglob("*.jsonl")) for rel in (".claude/projects", ".codex/sessions"))
    if not has_any:
        print("no Claude Code or Codex sessions found")
        sys.exit(0)
    print("Read-only. Nothing left this Mac.")
    print("  x 1 agent actions that named a secret file")
    print("  ! 1 destructive commands")
    print("Running long sessions? Keep your Mac awake while agents work: {target_url}")
""",
    )


def _extract_step_lines(stdout: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in stdout.strip().splitlines():
        parts = line.split("\t", 4)
        if len(parts) >= 2:
            out[parts[1]] = line
    return out


class WalkWebScreenshotsTests(unittest.TestCase):
    def _run_walk(
        self,
        tmp: pathlib.Path,
        target_url: str,
        browser_body: str,
    ) -> tuple[subprocess.CompletedProcess[str], pathlib.Path]:
        landing_page = tmp / "landing.html"
        landing_page.write_text(LANDING_HTML, encoding="utf-8")
        shot_dir = tmp / "shots"
        browser = _make_exec(tmp / "mock-browser.py", f"#!{sys.executable}\n{browser_body}\n")
        fake_ward = _make_fake_ward(tmp, target_url)

        env = dict(os.environ)
        env["WARD_WALK_REPO_URL"] = landing_page.as_uri()
        env["WARD_WALK_BROWSER"] = str(browser)
        env["WARD_WALK_SHOT_DIR"] = str(shot_dir)
        env["WARD_WALK_ALLOW_LOCAL_URLS"] = "1"
        env["WARD_WALK_SESSION_HOME"] = str(tmp / "no-real-sessions")
        env["WARD_BIN"] = str(fake_ward)
        env.pop("WARD_WALK_LANDING_ONLY", None)

        res = subprocess.run(
            [sys.executable, str(WALK_SCRIPT)],
            env=env,
            capture_output=True,
            text=True,
            timeout=test_timeout(),
        )
        return res, shot_dir

    def _assert_valid_shot(self, line: str, step: str, shot_dir: pathlib.Path) -> pathlib.Path:
        self.assertRegex(line, rf"^OK\t{re.escape(step)}\t\d+ms\ttouches=\d+\t")
        m = re.search(r"shot=([^\s,)]+)", line)
        self.assertIsNotNone(m, msg=f"missing shot=<path> for {step}: {line!r}")
        shot_path = pathlib.Path(m.group(1))
        self.assertEqual(shot_path.parent.resolve(), shot_dir.resolve())
        self.assertTrue(
            shot_path.name.startswith(f"{step}-") and shot_path.name.endswith(".png"),
            msg=f"unexpected filename for {step}: {shot_path.name}",
        )
        self.assertTrue(shot_path.is_file(), msg=f"screenshot not created: {shot_path}")
        data = shot_path.read_bytes()
        self.assertTrue(data.startswith(b"\x89PNG\r\n\x1a\n"), msg=f"invalid PNG: {shot_path}")
        return shot_path

    def test_direct_buy_captures_landing_and_pre_checkout_pngs(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-shots-") as td:
            tmp = pathlib.Path(td)
            buy_dir = tmp / "buy"
            buy_dir.mkdir()
            buy_page = buy_dir / "index.html"
            buy_page.write_text(BUY_HTML, encoding="utf-8")

            browser_body = f"""
import pathlib, sys
for a in sys.argv[1:]:
    if a.startswith("--screenshot="):
        pathlib.Path(a.split("=", 1)[1]).write_bytes({VALID_PNG!r})
"""
            res, shot_dir = self._run_walk(tmp, buy_page.as_uri(), browser_body)
            self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout!r} stderr={res.stderr!r}")
            lines = _extract_step_lines(res.stdout)
            self._assert_valid_shot(lines["landing"], "landing", shot_dir)
            self._assert_valid_shot(lines["pre-checkout"], "pre-checkout", shot_dir)
            self.assertIn("skipped extra hop", lines["pricing"])

    def test_non_direct_captures_landing_pricing_and_pre_checkout_pngs(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-shots-") as td:
            tmp = pathlib.Path(td)
            buy_dir = tmp / "buy"
            buy_dir.mkdir()
            buy_page = buy_dir / "index.html"
            buy_page.write_text(BUY_HTML, encoding="utf-8")

            pricing_page = tmp / "pricing.html"
            pricing_page.write_text(
                "<!doctype html><html><head><title>Lidnight Pricing</title></head><body>"
                "<h1>Pricing</h1><p>$9 one-time</p>"
                f"<a href='{buy_page.as_uri()}'>Buy now</a>"
                "</body></html>",
                encoding="utf-8",
            )

            browser_body = f"""
import pathlib, sys
for a in sys.argv[1:]:
    if a.startswith("--screenshot="):
        pathlib.Path(a.split("=", 1)[1]).write_bytes({VALID_PNG!r})
"""
            res, shot_dir = self._run_walk(tmp, pricing_page.as_uri(), browser_body)
            self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout!r} stderr={res.stderr!r}")
            lines = _extract_step_lines(res.stdout)
            self._assert_valid_shot(lines["landing"], "landing", shot_dir)
            self._assert_valid_shot(lines["pricing"], "pricing", shot_dir)
            self._assert_valid_shot(lines["pre-checkout"], "pre-checkout", shot_dir)

    def test_pre_checkout_fails_when_screenshot_fails(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-shots-") as td:
            tmp = pathlib.Path(td)
            buy_dir = tmp / "buy"
            buy_dir.mkdir()
            buy_page = buy_dir / "index.html"
            buy_page.write_text(BUY_HTML, encoding="utf-8")

            browser_body = f"""
import pathlib, sys
for a in sys.argv[1:]:
    if a.startswith("--screenshot="):
        p = pathlib.Path(a.split("=", 1)[1])
        if p.name.startswith("pre-checkout-"):
            sys.stderr.write("pre-checkout capture failed\\n")
            sys.exit(1)
        p.write_bytes({VALID_PNG!r})
"""
            res, _ = self._run_walk(tmp, buy_page.as_uri(), browser_body)
            self.assertNotEqual(res.returncode, 0)
            lines = _extract_step_lines(res.stdout)
            self.assertIn("pre-checkout", lines, msg=f"stdout={res.stdout!r}")
            self.assertTrue(lines["pre-checkout"].startswith("FAIL\tpre-checkout\t"))
            self.assertIn("pre-checkout capture failed", lines["pre-checkout"])

    def test_pre_checkout_fails_when_screenshot_empty_or_non_png(self) -> None:
        for label, payload, expected in (("empty", b"", "empty"), ("non-png", b"not-a-png", "png")):
            with self.subTest(case=label):
                with tempfile.TemporaryDirectory(prefix="ward-test-shots-") as td:
                    tmp = pathlib.Path(td)
                    buy_dir = tmp / "buy"
                    buy_dir.mkdir()
                    buy_page = buy_dir / "index.html"
                    buy_page.write_text(BUY_HTML, encoding="utf-8")

                    browser_body = f"""
import pathlib, sys
for a in sys.argv[1:]:
    if a.startswith("--screenshot="):
        p = pathlib.Path(a.split("=", 1)[1])
        p.write_bytes({payload!r} if p.name.startswith("pre-checkout-") else {VALID_PNG!r})
"""
                    res, _ = self._run_walk(tmp, buy_page.as_uri(), browser_body)
                    self.assertNotEqual(res.returncode, 0)
                    lines = _extract_step_lines(res.stdout)
                    self.assertTrue(lines["pre-checkout"].startswith("FAIL\tpre-checkout\t"))
                    self.assertIn(expected, lines["pre-checkout"].lower())

    def test_pricing_fails_when_screenshot_fails_in_non_direct_mode(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-shots-") as td:
            tmp = pathlib.Path(td)
            buy_dir = tmp / "buy"
            buy_dir.mkdir()
            buy_page = buy_dir / "index.html"
            buy_page.write_text(BUY_HTML, encoding="utf-8")

            pricing_page = tmp / "pricing.html"
            pricing_page.write_text(
                "<!doctype html><html><body><p>$9</p>"
                f"<a href='{buy_page.as_uri()}'>Buy</a></body></html>",
                encoding="utf-8",
            )

            browser_body = f"""
import pathlib, sys
for a in sys.argv[1:]:
    if a.startswith("--screenshot="):
        p = pathlib.Path(a.split("=", 1)[1])
        if p.name.startswith("pricing-"):
            p.write_bytes(b"bad-bytes")
        else:
            p.write_bytes({VALID_PNG!r})
"""
            res, _ = self._run_walk(tmp, pricing_page.as_uri(), browser_body)
            self.assertNotEqual(res.returncode, 0)
            lines = _extract_step_lines(res.stdout)
            self.assertTrue(lines["pricing"].startswith("FAIL\tpricing\t"))
            self.assertIn("png", lines["pricing"].lower())

    def test_run_with_first_output_exits_cleanly_table(self) -> None:
        """run_with_first_output must not hang after child exit even if a grandchild holds stdout/PTY open."""
        walk_mod = load_walk_module()
        wait_budget = wait_timeout()
        grandchild_sleep = grandchild_sleep_seconds(wait_budget)
        self.assertGreater(grandchild_sleep, wait_budget)
        self.assertGreaterEqual(grandchild_sleep, 120.0)

        cases = [
            (
                "pty-stdout-only",
                True,
                "print('stdout-only')",
                0,
                "stdout-only",
                "",
            ),
            (
                "pty-stderr-progress",
                True,
                "import sys; sys.stderr.write('Scanning 1/1\\n'); sys.stderr.flush(); print('done')",
                0,
                "done",
                "Scanning 1/1",
            ),
            (
                "pty-empty-nonzero",
                True,
                "import sys; sys.exit(3)",
                3,
                "",
                "",
            ),
            (
                "pty-grandchild-holds-slave",
                True,
                (
                    "import pathlib, subprocess, sys; "
                    f"p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep({grandchild_sleep:g})']); "
                    "pathlib.Path(sys.argv[1]).write_text(str(p.pid), encoding='utf-8'); "
                    "print('parent-done')"
                ),
                0,
                "parent-done",
                "",
            ),
            (
                "pipe-grandchild-holds-fds",
                False,
                (
                    "import pathlib, subprocess, sys; "
                    f"p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep({grandchild_sleep:g})']); "
                    "pathlib.Path(sys.argv[1]).write_text(str(p.pid), encoding='utf-8'); "
                    "print('pipe-parent-done')"
                ),
                0,
                "pipe-parent-done",
                "",
            ),
        ]

        for label, stderr_pty, code, expected_rc, expected_out, expected_err in cases:
            with self.subTest(case=label):
                with tempfile.TemporaryDirectory(prefix="ward-test-rwfo-") as td:
                    pid_file = pathlib.Path(td) / "grandchild.pid"
                    try:
                        rc, out, err, first_ms = walk_mod.run_with_first_output(
                            [sys.executable, "-c", code, str(pid_file)],
                            dict(os.environ),
                            timeout=wait_budget,
                            stderr_pty=stderr_pty,
                        )
                    finally:
                        if pid_file.is_file():
                            try:
                                gpid = int(pid_file.read_text(encoding="utf-8").strip())
                                os.kill(gpid, signal.SIGKILL)
                            except (ValueError, ProcessLookupError, PermissionError, OSError):
                                pass
                    self.assertEqual(rc, expected_rc)
                    if expected_out:
                        self.assertIn(expected_out, out)
                    if expected_err:
                        self.assertIn(expected_err, err)
                    self.assertGreaterEqual(first_ms, 0)

    def test_grandchild_sleep_exceeds_wait_timeout_table(self) -> None:
        """Grandchild sleep must always exceed wait_timeout so an EOF-hang regression times out instead of passing."""
        env_cases = (
            (None, 30.0, 120.0),
            ("", 30.0, 120.0),
            ("0", 30.0, 120.0),
            ("-5", 30.0, 120.0),
            ("bad", 30.0, 120.0),
            ("0.5", 0.5, 120.0),
            ("10", 10.0, 120.0),
            ("30", 30.0, 120.0),
            ("60", 60.0, 240.0),
            ("120", 120.0, 480.0),
        )
        old = os.environ.get("WARD_WALK_WAIT_TIMEOUT")
        try:
            for raw, expected_budget, expected_sleep in env_cases:
                with self.subTest(raw=raw):
                    if raw is None:
                        os.environ.pop("WARD_WALK_WAIT_TIMEOUT", None)
                    else:
                        os.environ["WARD_WALK_WAIT_TIMEOUT"] = raw
                    budget = wait_timeout()
                    sleep_sec = grandchild_sleep_seconds(budget)
                    self.assertEqual(budget, expected_budget)
                    self.assertEqual(sleep_sec, expected_sleep)
                    self.assertGreater(sleep_sec, budget)
                    self.assertGreaterEqual(sleep_sec, budget * 4.0)
        finally:
            if old is None:
                os.environ.pop("WARD_WALK_WAIT_TIMEOUT", None)
            else:
                os.environ["WARD_WALK_WAIT_TIMEOUT"] = old

        for bad_budget in (0.0, -1.0, float("nan"), float("inf"), float("-inf")):
            with self.subTest(bad_budget=bad_budget):
                with self.assertRaises(ValueError):
                    grandchild_sleep_seconds(bad_budget)


if __name__ == "__main__":
    unittest.main(verbosity=2)
