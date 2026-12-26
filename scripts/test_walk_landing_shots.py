#!/usr/bin/env python3
"""Offline tests for landing multi-viewport screenshots (1280x900, 1280x2200, 390x844) in scripts/walk."""
import json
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


def _make_exec(path: pathlib.Path, content: str) -> pathlib.Path:
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


class WalkLandingShotsTests(unittest.TestCase):
    def _run_landing(
        self, tmp: pathlib.Path, browser_body: str
    ) -> tuple[subprocess.CompletedProcess[str], pathlib.Path]:
        landing_page = tmp / "landing.html"
        landing_page.write_text(LANDING_HTML, encoding="utf-8")
        shot_dir = tmp / "shots"
        browser = _make_exec(tmp / "mock-browser.py", f"#!{sys.executable}\n{browser_body}\n")

        env = dict(os.environ)
        env["WARD_WALK_REPO_URL"] = landing_page.as_uri()
        env["WARD_WALK_BROWSER"] = str(browser)
        env["WARD_WALK_SHOT_DIR"] = str(shot_dir)
        env["WARD_WALK_ALLOW_LOCAL_URLS"] = "1"
        env["WARD_WALK_LANDING_ONLY"] = "1"

        res = subprocess.run(
            [sys.executable, str(WALK_SCRIPT)],
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
        )
        return res, shot_dir

    def test_landing_captures_first_full_and_mobile_pngs(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-landing-shots-") as td:
            tmp = pathlib.Path(td)
            calls_log = tmp / "calls.jsonl"
            browser_body = f"""
import json, pathlib, sys
args = sys.argv[1:]
win = None
shot = None
for a in args:
    if a.startswith("--window-size="):
        win = a.split("=", 1)[1]
    elif a.startswith("--screenshot="):
        shot = pathlib.Path(a.split("=", 1)[1])
if shot is None:
    sys.exit(2)
shot.write_bytes({VALID_PNG!r})
with pathlib.Path({str(calls_log)!r}).open("a", encoding="utf-8") as f:
    f.write(json.dumps({{"window_size": win, "name": shot.name}}) + "\\n")
"""
            res, shot_dir = self._run_landing(tmp, browser_body)
            self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout!r} stderr={res.stderr!r}")
            line = res.stdout.strip()
            self.assertRegex(line, r"^OK\tlanding\t\d+ms\ttouches=1\t")

            m_shot = re.search(r"(?<![a-z_])shot=([^\s,)]+)", line)
            m_full = re.search(r"(?<![a-z_])full_shot=([^\s,)]+)", line)
            m_mobile = re.search(r"(?<![a-z_])mobile_shot=([^\s,)]+)", line)
            self.assertIsNotNone(m_shot, msg=f"missing shot=<path>: {line!r}")
            self.assertIsNotNone(m_full, msg=f"missing full_shot=<path>: {line!r}")
            self.assertIsNotNone(m_mobile, msg=f"missing mobile_shot=<path>: {line!r}")

            for label, match, prefix in (
                ("shot", m_shot, "landing-"),
                ("full_shot", m_full, "landing-full-"),
                ("mobile_shot", m_mobile, "landing-mobile-"),
            ):
                p = pathlib.Path(match.group(1))
                self.assertEqual(p.parent.resolve(), shot_dir.resolve(), msg=label)
                self.assertTrue(
                    p.name.startswith(prefix) and p.name.endswith(".png"),
                    msg=f"unexpected {label} filename: {p.name}",
                )
                if label == "shot":
                    self.assertFalse(p.name.startswith("landing-full-"))
                    self.assertFalse(p.name.startswith("landing-mobile-"))
                self.assertTrue(p.is_file(), msg=f"missing file for {label}: {p}")
                self.assertTrue(
                    p.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"),
                    msg=f"invalid PNG for {label}: {p}",
                )

            calls = [
                json.loads(row)
                for row in calls_log.read_text(encoding="utf-8").splitlines()
                if row.strip()
            ]
            by_kind: dict[str, str] = {}
            for c in calls:
                name = c["name"]
                if name.startswith("landing-full-"):
                    by_kind["full"] = c["window_size"]
                elif name.startswith("landing-mobile-"):
                    by_kind["mobile"] = c["window_size"]
                elif name.startswith("landing-"):
                    by_kind["first"] = c["window_size"]
            self.assertEqual(
                by_kind,
                {"first": "1280,900", "full": "1280,2200", "mobile": "390,844"},
                msg=f"unexpected browser viewport calls: {calls}",
            )

    def test_landing_fails_when_full_or_mobile_screenshot_exits_nonzero(self) -> None:
        for prefix in ("landing-full-", "landing-mobile-"):
            with self.subTest(prefix=prefix):
                with tempfile.TemporaryDirectory(prefix="ward-test-landing-fail-") as td:
                    tmp = pathlib.Path(td)
                    browser_body = f"""
import pathlib, sys
for a in sys.argv[1:]:
    if a.startswith("--screenshot="):
        p = pathlib.Path(a.split("=", 1)[1])
        if p.name.startswith({prefix!r}):
            sys.stderr.write("{prefix} capture boom\\n")
            sys.exit(1)
        p.write_bytes({VALID_PNG!r})
"""
                    res, _ = self._run_landing(tmp, browser_body)
                    self.assertNotEqual(res.returncode, 0, msg=f"stdout={res.stdout!r}")
                    self.assertRegex(res.stdout, r"^FAIL\tlanding\t\d+ms\ttouches=1\t")
                    self.assertIn(f"{prefix} capture boom", res.stdout)

    def test_landing_fails_when_full_or_mobile_screenshot_empty_or_non_png(self) -> None:
        cases = (
            ("landing-full-", "empty", b"", "empty"),
            ("landing-full-", "non-png", b"not-a-png", "png"),
            ("landing-mobile-", "empty", b"", "empty"),
            ("landing-mobile-", "non-png", b"not-a-png", "png"),
        )
        for prefix, label, payload, expected in cases:
            with self.subTest(prefix=prefix, case=label):
                with tempfile.TemporaryDirectory(prefix="ward-test-landing-bad-") as td:
                    tmp = pathlib.Path(td)
                    browser_body = f"""
import pathlib, sys
for a in sys.argv[1:]:
    if a.startswith("--screenshot="):
        p = pathlib.Path(a.split("=", 1)[1])
        p.write_bytes({payload!r} if p.name.startswith({prefix!r}) else {VALID_PNG!r})
"""
                    res, _ = self._run_landing(tmp, browser_body)
                    self.assertNotEqual(res.returncode, 0, msg=f"stdout={res.stdout!r}")
                    self.assertRegex(res.stdout, r"^FAIL\tlanding\t\d+ms\ttouches=1\t")
                    self.assertIn(expected, res.stdout.lower())


if __name__ == "__main__":
    unittest.main(verbosity=2)
