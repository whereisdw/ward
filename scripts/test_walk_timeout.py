#!/usr/bin/env python3
"""Offline tests for screenshot timeout recovery and Chrome isolation flags in scripts/walk."""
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


def _make_mock_browser(tmp: pathlib.Path, body: str) -> pathlib.Path:
    script = tmp / "mock-browser.py"
    script.write_text(f"#!{sys.executable}\n{body}\n", encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return script


class WalkScreenshotTimeoutTests(unittest.TestCase):
    def _run_landing(self, tmp: pathlib.Path, browser_body: str, timeout_env: str = "0.5") -> tuple[subprocess.CompletedProcess[str], pathlib.Path]:
        page = tmp / "landing.html"
        page.write_text(LANDING_HTML, encoding="utf-8")
        shot_dir = tmp / "shots"
        browser = _make_mock_browser(tmp, browser_body)
        env = dict(os.environ)
        env["WARD_WALK_REPO_URL"] = page.as_uri()
        env["WARD_WALK_LANDING_ONLY"] = "1"
        env["WARD_WALK_BROWSER"] = str(browser)
        env["WARD_WALK_SHOT_DIR"] = str(shot_dir)
        env["WARD_WALK_SHOT_TIMEOUT"] = timeout_env
        res = subprocess.run(
            [sys.executable, str(WALK_SCRIPT)],
            env=env,
            capture_output=True,
            text=True,
            timeout=15,
        )
        return res, shot_dir

    def test_passes_background_and_keychain_isolation_flags(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-flags-") as td:
            tmp = pathlib.Path(td)
            args_log = tmp / "args.txt"
            browser_body = f"""
import pathlib, sys
args = sys.argv[1:]
pathlib.Path({str(args_log)!r}).write_text("\\n".join(args), encoding="utf-8")
for a in args:
    if a.startswith("--screenshot="):
        pathlib.Path(a.split("=", 1)[1]).write_bytes({VALID_PNG!r})
"""
            res, _ = self._run_landing(tmp, browser_body)
            self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout!r} stderr={res.stderr!r}")
            recorded = args_log.read_text(encoding="utf-8").splitlines()
            for flag in (
                "--disable-background-networking",
                "--disable-extensions",
                "--disable-sync",
                "--use-mock-keychain",
                "--password-store=basic",
            ):
                self.assertIn(flag, recorded)

    def test_reuses_valid_png_written_before_timeout(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-reuse-") as td:
            tmp = pathlib.Path(td)
            calls_log = tmp / "calls.txt"
            browser_body = f"""
import pathlib, sys, time
with open({str(calls_log)!r}, "a", encoding="utf-8") as f:
    f.write("call\\n")
for a in sys.argv[1:]:
    if a.startswith("--screenshot="):
        pathlib.Path(a.split("=", 1)[1]).write_bytes({VALID_PNG!r})
time.sleep(5)
"""
            res, shot_dir = self._run_landing(tmp, browser_body, timeout_env="0.3")
            self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout!r} stderr={res.stderr!r}")
            self.assertRegex(res.stdout, r"^OK\tlanding\t\d+ms\ttouches=1\t")
            m = re.search(r"shot=([^\s]+)", res.stdout)
            self.assertIsNotNone(m, msg=f"missing shot path: {res.stdout!r}")
            shot_path = pathlib.Path(m.group(1))
            self.assertEqual(shot_path.parent.resolve(), shot_dir.resolve())
            self.assertTrue(shot_path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertEqual(len(calls_log.read_text(encoding="utf-8").splitlines()), 1)

    def test_retries_without_virtual_time_budget_after_timeout(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-retry-") as td:
            tmp = pathlib.Path(td)
            calls_log = tmp / "calls.txt"
            browser_body = f"""
import pathlib, sys, time
args = sys.argv[1:]
has_vtb = any(a.startswith("--virtual-time-budget=") for a in args)
with open({str(calls_log)!r}, "a", encoding="utf-8") as f:
    f.write(f"vtb={{has_vtb}}\\n")
if has_vtb:
    time.sleep(5)
for a in args:
    if a.startswith("--screenshot="):
        pathlib.Path(a.split("=", 1)[1]).write_bytes({VALID_PNG!r})
"""
            res, shot_dir = self._run_landing(tmp, browser_body, timeout_env="0.3")
            self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout!r} stderr={res.stderr!r}")
            self.assertRegex(res.stdout, r"^OK\tlanding\t\d+ms\ttouches=1\t")
            m = re.search(r"shot=([^\s]+)", res.stdout)
            self.assertIsNotNone(m, msg=f"missing shot path: {res.stdout!r}")
            shot_path = pathlib.Path(m.group(1))
            self.assertEqual(shot_path.parent.resolve(), shot_dir.resolve())
            self.assertTrue(shot_path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertEqual(
                calls_log.read_text(encoding="utf-8").splitlines(),
                ["vtb=True", "vtb=False"],
            )

    def test_fails_when_both_attempts_time_out_without_png(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-fail-") as td:
            tmp = pathlib.Path(td)
            calls_log = tmp / "calls.txt"
            browser_body = f"""
import sys, time
has_vtb = any(a.startswith("--virtual-time-budget=") for a in sys.argv[1:])
with open({str(calls_log)!r}, "a", encoding="utf-8") as f:
    f.write(f"vtb={{has_vtb}}\\n")
time.sleep(5)
"""
            res, _ = self._run_landing(tmp, browser_body, timeout_env="0.25")
            self.assertNotEqual(res.returncode, 0)
            self.assertRegex(res.stdout, r"^FAIL\tlanding\t")
            self.assertIn("timed out", res.stdout.lower())
            self.assertEqual(
                calls_log.read_text(encoding="utf-8").splitlines(),
                ["vtb=True", "vtb=False"],
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
