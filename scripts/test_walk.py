#!/usr/bin/env python3
"""Offline tests for scripts/walk landing screenshot capture and validation."""
import importlib.machinery
import importlib.util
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


def _load_walk_module():
    prev = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        loader = importlib.machinery.SourceFileLoader("ward_walk", str(WALK_SCRIPT))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        assert spec is not None
        mod = importlib.util.module_from_spec(spec)
        loader.exec_module(mod)
        return mod
    finally:
        sys.dont_write_bytecode = prev


def _make_mock_browser(tmp: pathlib.Path, body: str) -> pathlib.Path:
    script = tmp / "mock-browser.py"
    script.write_text(f"#!{sys.executable}\n{body}\n", encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return script


class WalkLandingScreenshotTests(unittest.TestCase):
    def _write_landing_page(self, tmp: pathlib.Path) -> str:
        page = tmp / "landing.html"
        page.write_text(LANDING_HTML, encoding="utf-8")
        return page.as_uri()

    def _run_landing(self, landing_url: str, env_extra: dict[str, str]) -> subprocess.CompletedProcess[str]:
        env = dict(os.environ)
        env["WARD_WALK_REPO_URL"] = landing_url
        env["WARD_WALK_LANDING_ONLY"] = "1"
        env.update(env_extra)
        return subprocess.run(
            [sys.executable, str(WALK_SCRIPT)],
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
        )

    def test_landing_captures_valid_png_and_logs_shot_path(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-walk-") as td:
            tmp = pathlib.Path(td)
            landing_url = self._write_landing_page(tmp)
            shot_dir = tmp / "shots"
            args_log = tmp / "args.txt"
            browser = _make_mock_browser(
                tmp,
                f"""
import pathlib, sys
args = sys.argv[1:]
pathlib.Path({str(args_log)!r}).write_text("\\n".join(args), encoding="utf-8")
shot = None
for a in args:
    if a.startswith("--screenshot="):
        shot = pathlib.Path(a.split("=", 1)[1])
if shot is None:
    sys.exit(2)
shot.write_bytes({VALID_PNG!r})
""",
            )
            res = self._run_landing(
                landing_url,
                {
                    "WARD_WALK_BROWSER": str(browser),
                    "WARD_WALK_SHOT_DIR": str(shot_dir),
                },
            )
            self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout!r} stderr={res.stderr!r}")
            self.assertRegex(res.stdout, r"^OK\tlanding\t\d+ms\ttouches=1\t")
            m = re.search(r"shot=([^\s]+)", res.stdout)
            self.assertIsNotNone(m, msg=f"missing shot=<path> in stdout: {res.stdout!r}")
            shot_path = pathlib.Path(m.group(1))
            self.assertEqual(shot_path.parent.resolve(), shot_dir.resolve())
            self.assertTrue(shot_path.is_file(), msg=f"screenshot not found: {shot_path}")
            self.assertTrue(shot_path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))

            recorded = args_log.read_text(encoding="utf-8").splitlines()
            self.assertIn("--headless=new", recorded)
            self.assertIn("--window-size=1280,900", recorded)
            self.assertIn(landing_url, recorded)

    def test_landing_fails_when_browser_exits_nonzero(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-walk-") as td:
            tmp = pathlib.Path(td)
            landing_url = self._write_landing_page(tmp)
            browser = _make_mock_browser(
                tmp,
                """
import sys
sys.stderr.write("browser crashed\\n")
sys.exit(1)
""",
            )
            res = self._run_landing(
                landing_url,
                {
                    "WARD_WALK_BROWSER": str(browser),
                    "WARD_WALK_SHOT_DIR": str(tmp / "shots"),
                },
            )
            self.assertNotEqual(res.returncode, 0)
            self.assertRegex(res.stdout, r"^FAIL\tlanding\t")
            self.assertIn("browser crashed", res.stdout)

    def test_landing_fails_when_screenshot_is_empty(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-walk-") as td:
            tmp = pathlib.Path(td)
            landing_url = self._write_landing_page(tmp)
            browser = _make_mock_browser(
                tmp,
                """
import pathlib, sys
for a in sys.argv[1:]:
    if a.startswith("--screenshot="):
        pathlib.Path(a.split("=", 1)[1]).write_bytes(b"")
""",
            )
            res = self._run_landing(
                landing_url,
                {
                    "WARD_WALK_BROWSER": str(browser),
                    "WARD_WALK_SHOT_DIR": str(tmp / "shots"),
                },
            )
            self.assertNotEqual(res.returncode, 0)
            self.assertRegex(res.stdout, r"^FAIL\tlanding\t")
            self.assertIn("empty", res.stdout.lower())

    def test_landing_fails_when_screenshot_is_not_png(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-walk-") as td:
            tmp = pathlib.Path(td)
            landing_url = self._write_landing_page(tmp)
            browser = _make_mock_browser(
                tmp,
                """
import pathlib, sys
for a in sys.argv[1:]:
    if a.startswith("--screenshot="):
        pathlib.Path(a.split("=", 1)[1]).write_bytes(b"not a png image")
""",
            )
            res = self._run_landing(
                landing_url,
                {
                    "WARD_WALK_BROWSER": str(browser),
                    "WARD_WALK_SHOT_DIR": str(tmp / "shots"),
                },
            )
            self.assertNotEqual(res.returncode, 0)
            self.assertRegex(res.stdout, r"^FAIL\tlanding\t")
            self.assertIn("png", res.stdout.lower())

    def test_landing_fails_when_browser_missing(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-walk-") as td:
            tmp = pathlib.Path(td)
            landing_url = self._write_landing_page(tmp)
            res = self._run_landing(
                landing_url,
                {
                    "WARD_WALK_BROWSER": str(tmp / "does-not-exist-chrome"),
                    "WARD_WALK_SHOT_DIR": str(tmp / "shots"),
                },
            )
            self.assertNotEqual(res.returncode, 0)
            self.assertRegex(res.stdout, r"^FAIL\tlanding\t")
            self.assertIn("browser", res.stdout.lower())

    def test_find_browser_prefers_env_override(self) -> None:
        mod = _load_walk_module()
        with tempfile.TemporaryDirectory(prefix="ward-test-walk-") as td:
            tmp = pathlib.Path(td)
            browser = _make_mock_browser(tmp, "pass")
            old = os.environ.get("WARD_WALK_BROWSER")
            try:
                os.environ["WARD_WALK_BROWSER"] = str(browser)
                self.assertEqual(mod.find_browser(), str(browser))
            finally:
                if old is None:
                    os.environ.pop("WARD_WALK_BROWSER", None)
                else:
                    os.environ["WARD_WALK_BROWSER"] = old


if __name__ == "__main__":
    unittest.main(verbosity=2)
