#!/usr/bin/env python3
"""Offline tests verifying scripts/walk empty-state, error-state, and pre-checkout shot checks."""
import json
import os
import pathlib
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
    print("Usage: ward audit [--days N] [--since-last] [--share] [--json]")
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
    has_any = any((home / rel).is_dir() and any((home / rel).rglob("*.jsonl")) for rel in (".claude/projects", ".codex/sessions"))
    if not has_any:
        print("ward audit · last 7 days · no Claude Code or Codex sessions found")
        print("Older history? Try: ward audit --days 365")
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
            timeout=20,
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
