#!/usr/bin/env python3
"""Offline tests for scripts/walk landing screenshot capture and validation."""
import contextlib
import importlib.machinery
import importlib.util
import io
import os
import pathlib
import re
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

SCRIPTS_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from walk_test_helpers import ROOT, WALK_SCRIPT, assert_subprocess_uses_test_timeout, test_timeout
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
            timeout=test_timeout(),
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
with pathlib.Path({str(args_log)!r}).open("a", encoding="utf-8") as f:
    f.write("\\n".join(args) + "\\n")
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
            m = re.search(r"(?<![a-z_])shot=([^\s,)]+)", res.stdout)
            self.assertIsNotNone(m, msg=f"missing shot=<path> in stdout: {res.stdout!r}")
            shot_path = pathlib.Path(m.group(1))
            self.assertEqual(shot_path.parent.resolve(), shot_dir.resolve())
            self.assertTrue(shot_path.is_file(), msg=f"screenshot not found: {shot_path}")
            self.assertTrue(shot_path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))

            recorded = args_log.read_text(encoding="utf-8").splitlines()
            self.assertIn("--headless=new", recorded)
            self.assertIn("--window-size=1280,900", recorded)
            self.assertTrue(
                any(arg.startswith("--user-data-dir=") for arg in recorded),
                msg=f"expected isolated --user-data-dir in browser args: {recorded}",
            )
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

    def test_default_shot_dir_is_inside_repo_root(self) -> None:
        mod = _load_walk_module()
        self.assertEqual(mod.DEFAULT_SHOT_DIR.resolve(), (ROOT / ".walk-shots").resolve())

    def test_landing_ms_excludes_screenshot_capture_overhead(self) -> None:
        mod = _load_walk_module()
        now = [100.0]

        def fake_monotonic() -> float:
            return now[0]

        def fake_fetch(url: str) -> tuple[int, str, str]:
            now[0] += 0.125
            return 200, url, LANDING_HTML

        def fake_capture(url: str) -> tuple[pathlib.Path, pathlib.Path, pathlib.Path]:
            now[0] += 0.5
            return (
                pathlib.Path("/tmp/fake-landing.png"),
                pathlib.Path("/tmp/fake-landing-full.png"),
                pathlib.Path("/tmp/fake-landing-mobile.png"),
            )

        buf = io.StringIO()
        env_patch = {
            "WARD_WALK_REPO_URL": "file:///tmp/landing.html",
            "WARD_WALK_LANDING_ONLY": "1",
        }
        with (
            mock.patch.dict(os.environ, env_patch),
            mock.patch.object(mod.time, "monotonic", side_effect=fake_monotonic),
            mock.patch.object(mod, "fetch", side_effect=fake_fetch),
            mock.patch.object(mod, "capture_landing_screenshots", side_effect=fake_capture),
            contextlib.redirect_stdout(buf),
        ):
            mod.main()

        out = buf.getvalue().strip()
        m = re.match(r"^OK\tlanding\t(\d+)ms\ttouches=1\t.*shot_ms=(\d+)ms", out)
        self.assertIsNotNone(m, msg=f"unexpected landing line: {out!r}")
        fetch_ms = int(m.group(1))
        shot_ms = int(m.group(2))
        self.assertEqual(fetch_ms, 125, msg=f"fetch_ms should equal fetch duration only: {out!r}")
        self.assertEqual(shot_ms, 500, msg=f"shot_ms should equal capture duration: {out!r}")
        self.assertIn("shot=/tmp/fake-landing.png", out)

    def test_landing_subprocess_receives_env_timeout_table(self) -> None:
        assert_subprocess_uses_test_timeout(
            self,
            lambda: self._run_landing("file:///tmp/landing.html", {}),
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


class WalkValueTests(unittest.TestCase):
    def _run_walk(
        self,
        tmp: pathlib.Path,
        session_home: pathlib.Path,
        browser_body: str,
    ) -> tuple[subprocess.CompletedProcess[str], pathlib.Path, pathlib.Path]:
        landing_page = tmp / "landing.html"
        landing_page.write_text(LANDING_HTML, encoding="utf-8")
        buy_dir = tmp / "buy"
        buy_dir.mkdir()
        buy_page = buy_dir / "index.html"
        buy_page.write_text(BUY_HTML, encoding="utf-8")
        shot_dir = tmp / "shots"
        audit_log = tmp / "audit-home.txt"

        browser = _make_exec(tmp / "mock-browser.py", f"#!{sys.executable}\n{browser_body}\n")
        fake_ward = _make_exec(
            tmp / "fake-ward.py",
            f"""#!{sys.executable}
import json, os, pathlib, sys
args = sys.argv[1:]
if "--version" in args:
    print("ward 0.1.9-test")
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
    print(json.dumps({{
        "sessions": 1,
        "counts": {{"secret_files": 1, "destructive": 1}},
        "since_last": "--since-last" in args,
        "previous_check": prev,
        "new_risks": 2,
        "days_checked_7d": 1,
    }}))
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
    has_sample = (home / ".claude/projects/walk/session.jsonl").is_file()
    pathlib.Path({str(audit_log)!r}).write_text(f"{{home.resolve()}}\\n{{has_sample}}\\n", encoding="utf-8")
    print("ward audit · last 30 days · 1 sessions · 2 agent actions")
    print("Read-only. Nothing left this Mac.")
    print("  x 1 agent actions that named a secret file")
    print("  ! 1 destructive commands")
    print("Running long sessions? Keep your Mac awake while agents work: {buy_page.as_uri()}")
""",
        )

        env = dict(os.environ)
        env["WARD_WALK_REPO_URL"] = landing_page.as_uri()
        env["WARD_WALK_BROWSER"] = str(browser)
        env["WARD_WALK_SHOT_DIR"] = str(shot_dir)
        env["WARD_WALK_ALLOW_LOCAL_URLS"] = "1"
        env["WARD_WALK_SESSION_HOME"] = str(session_home)
        env["WARD_BIN"] = str(fake_ward)
        env.pop("WARD_WALK_LANDING_ONLY", None)

        res = subprocess.run(
            [sys.executable, str(WALK_SCRIPT)],
            env=env,
            capture_output=True,
            text=True,
            timeout=test_timeout(),
        )
        return res, shot_dir, audit_log

    def _assert_valid_value_shot(self, value_line: str, shot_dir: pathlib.Path) -> pathlib.Path:
        self.assertRegex(value_line, r"^OK\tvalue\t\d+ms\ttouches=\d+\t")
        m = re.search(r"shot=([^\s,)]+)", value_line)
        self.assertIsNotNone(m, msg=f"missing shot=<path> in value line: {value_line!r}")
        shot_path = pathlib.Path(m.group(1))
        self.assertEqual(shot_path.parent.resolve(), shot_dir.resolve())
        self.assertTrue(
            shot_path.name.startswith("value-") and shot_path.name.endswith(".png"),
            msg=f"unexpected value screenshot name: {shot_path.name}",
        )
        self.assertTrue(shot_path.is_file(), msg=f"value screenshot missing: {shot_path}")
        self.assertTrue(shot_path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))
        return shot_path

    def test_value_prefers_real_local_session_read_only_and_captures_png(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-val-real-") as td:
            tmp = pathlib.Path(td)
            real_home = tmp / "real-home"
            real_sess = real_home / ".claude/projects/proj/session.jsonl"
            real_sess.parent.mkdir(parents=True)
            original_content = '{"type":"assistant","timestamp":"2026-12-20T00:00:00Z"}\n'
            real_sess.write_text(original_content, encoding="utf-8")

            browser_body = f"""
import pathlib, sys
for a in sys.argv[1:]:
    if a.startswith("--screenshot="):
        pathlib.Path(a.split("=", 1)[1]).write_bytes({VALID_PNG!r})
"""
            res, shot_dir, audit_log = self._run_walk(tmp, real_home, browser_body)
            self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout!r} stderr={res.stderr!r}")
            lines = _extract_step_lines(res.stdout)
            val = lines["value"]
            self._assert_valid_value_shot(val, shot_dir)
            self.assertIn("real", val.lower())

            recorded_home, has_sample = audit_log.read_text(encoding="utf-8").splitlines()
            self.assertEqual(pathlib.Path(recorded_home), real_home.resolve())
            self.assertEqual(has_sample, "False")
            self.assertEqual(real_sess.read_text(encoding="utf-8"), original_content)
            all_files = sorted(str(p.relative_to(real_home)) for p in real_home.rglob("*") if p.is_file())
            self.assertEqual(all_files, [".claude/projects/proj/session.jsonl"])

    def test_value_falls_back_to_sample_when_no_local_session(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-val-sample-") as td:
            tmp = pathlib.Path(td)
            empty_home = tmp / "empty-home"
            empty_home.mkdir()

            browser_body = f"""
import pathlib, sys
for a in sys.argv[1:]:
    if a.startswith("--screenshot="):
        pathlib.Path(a.split("=", 1)[1]).write_bytes({VALID_PNG!r})
"""
            res, shot_dir, audit_log = self._run_walk(tmp, empty_home, browser_body)
            self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout!r} stderr={res.stderr!r}")
            lines = _extract_step_lines(res.stdout)
            val = lines["value"]
            self._assert_valid_value_shot(val, shot_dir)
            self.assertIn("sample", val.lower())

            recorded_home, has_sample = audit_log.read_text(encoding="utf-8").splitlines()
            self.assertNotEqual(pathlib.Path(recorded_home), empty_home.resolve())
            self.assertEqual(has_sample, "True")

    def test_value_fails_when_screenshot_is_empty(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-val-empty-") as td:
            tmp = pathlib.Path(td)
            empty_home = tmp / "empty-home"
            empty_home.mkdir()
            browser_body = f"""
import pathlib, sys
for a in sys.argv[1:]:
    if a.startswith("--screenshot="):
        p = pathlib.Path(a.split("=", 1)[1])
        p.write_bytes(b"" if p.name.startswith("value-") else {VALID_PNG!r})
"""
            res, _, _ = self._run_walk(tmp, empty_home, browser_body)
            self.assertNotEqual(res.returncode, 0)
            lines = _extract_step_lines(res.stdout)
            self.assertIn("value", lines, msg=f"stdout={res.stdout!r}")
            self.assertTrue(lines["value"].startswith("FAIL\tvalue\t"))
            self.assertIn("empty", lines["value"].lower())

    def test_value_fails_when_screenshot_is_not_png(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-val-nonpng-") as td:
            tmp = pathlib.Path(td)
            empty_home = tmp / "empty-home"
            empty_home.mkdir()
            browser_body = f"""
import pathlib, sys
for a in sys.argv[1:]:
    if a.startswith("--screenshot="):
        p = pathlib.Path(a.split("=", 1)[1])
        p.write_bytes(b"not-a-png" if p.name.startswith("value-") else {VALID_PNG!r})
"""
            res, _, _ = self._run_walk(tmp, empty_home, browser_body)
            self.assertNotEqual(res.returncode, 0)
            lines = _extract_step_lines(res.stdout)
            self.assertIn("value", lines, msg=f"stdout={res.stdout!r}")
            self.assertTrue(lines["value"].startswith("FAIL\tvalue\t"))
            self.assertIn("png", lines["value"].lower())

    def test_value_fails_when_browser_exits_nonzero(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-val-err-") as td:
            tmp = pathlib.Path(td)
            empty_home = tmp / "empty-home"
            empty_home.mkdir()
            browser_body = f"""
import pathlib, sys
for a in sys.argv[1:]:
    if a.startswith("--screenshot="):
        p = pathlib.Path(a.split("=", 1)[1])
        if p.name.startswith("value-"):
            sys.stderr.write("value browser crashed\\n")
            sys.exit(1)
        p.write_bytes({VALID_PNG!r})
"""
            res, _, _ = self._run_walk(tmp, empty_home, browser_body)
            self.assertNotEqual(res.returncode, 0)
            lines = _extract_step_lines(res.stdout)
            self.assertIn("value", lines, msg=f"stdout={res.stdout!r}")
            self.assertTrue(lines["value"].startswith("FAIL\tvalue\t"))
            self.assertIn("value browser crashed", lines["value"])

    def _run_real_session_install_walk(
        self, tmp: pathlib.Path
    ) -> tuple[subprocess.CompletedProcess[str], pathlib.Path, pathlib.Path]:
            landing_page = tmp / "landing.html"
            landing_page.write_text(LANDING_HTML, encoding="utf-8")
            buy_dir = tmp / "buy"
            buy_dir.mkdir()
            buy_page = buy_dir / "index.html"
            buy_page.write_text(BUY_HTML, encoding="utf-8")
            shot_dir = tmp / "shots"
            caller_home = tmp / "caller-home"
            caller_home.mkdir()
            real_home = tmp / "real-home"
            real_sess = real_home / ".claude/projects/real/session.jsonl"
            real_sess.parent.mkdir(parents=True)
            real_sess.write_text('{"type":"assistant","timestamp":"2026-12-20T00:00:00Z"}\n', encoding="utf-8")

            captured_html = tmp / "captured-value.html"
            skip_log = tmp / "skip-audit.txt"

            browser = _make_exec(
                tmp / "mock-browser.py",
                f"""#!{sys.executable}
import pathlib, sys, urllib.parse
url = sys.argv[-1]
shot = None
for a in sys.argv[1:]:
    if a.startswith("--screenshot="):
        shot = pathlib.Path(a.split("=", 1)[1])
if shot is not None:
    if shot.name.startswith("value-") and not shot.name.startswith("value-wait-") and url.startswith("file://"):
        src = pathlib.Path(urllib.parse.unquote(urllib.parse.urlparse(url).path))
        pathlib.Path({str(captured_html)!r}).write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
    shot.write_bytes({VALID_PNG!r})
""",
            )

            installed_ward = _make_exec(
                tmp / "payload-ward.sh",
                f"""#!/bin/sh
set -eu
case "$*" in
  *--version*)
    echo "ward 0.1.20-test"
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
    if [ -f "$HOME/.claude/projects/walk/session.jsonl" ]; then
      echo "ward audit · last 30 days · 1 sessions · 1 agent actions"
      echo "Read-only. Nothing left this Mac."
      echo "  x 1 agent actions that read or wrote a secret file"
      echo "    2026-12-20  Claude Code  cat .env && rm -rf build"
      echo "  ! 1 destructive commands"
      echo "Overnight MacBook runs? {buy_page.as_uri()}"
    else
      echo "ward audit · last 30 days · 7 sessions · 42 agent actions"
      echo "Read-only. Nothing left this Mac."
      echo "  x 1 agent actions that read or wrote a secret file"
      echo "    2026-12-20  Claude Code  cat ~/.env.real"
      echo "  ! 1 destructive commands"
      echo "Overnight MacBook runs? {buy_page.as_uri()}"
    fi
    ;;
esac
""",
            )

            fake_install_sh = tmp / "fake-install.sh"
            fake_install_sh.write_text(
                f"""#!/bin/sh
set -eu
mkdir -p "$HOME/.local/bin"
cp "{installed_ward}" "$HOME/.local/bin/ward"
chmod +x "$HOME/.local/bin/ward"
printf '%s\\n' "${{WARD_SKIP_AUDIT:-0}}" > "{skip_log}"
echo "ward installed: $HOME/.local/bin/ward"
if [ "${{WARD_SKIP_AUDIT:-0}}" != "1" ]; then
  "$HOME/.local/bin/ward" audit
fi
""",
                encoding="utf-8",
            )

            bin_dir = tmp / "bin"
            bin_dir.mkdir()
            _make_exec(bin_dir / "curl", f'#!/bin/sh\nset -eu\ncat "{fake_install_sh}"\n')

            env = dict(os.environ)
            env["HOME"] = str(caller_home)
            env["PATH"] = f"{bin_dir}:{env.get('PATH', '/usr/bin:/bin')}"
            env["WARD_WALK_REPO_URL"] = landing_page.as_uri()
            env["WARD_WALK_BROWSER"] = str(browser)
            env["WARD_WALK_SHOT_DIR"] = str(shot_dir)
            env["WARD_WALK_ALLOW_LOCAL_URLS"] = "1"
            env["WARD_WALK_SESSION_HOME"] = str(real_home)
            env["WARD_WALK_INSTALL_METHOD"] = "curl"
            env["WARD_WALK_MAX_AUDIT_FIRST_OUTPUT_MS"] = "5000"
            env.pop("WARD_BIN", None)
            env.pop("WARD_WALK_LANDING_ONLY", None)

            res = subprocess.run(
                [sys.executable, str(WALK_SCRIPT)],
                env=env,
                capture_output=True,
                text=True,
                timeout=test_timeout(),
            )
            return res, skip_log, captured_html

    def test_value_real_session_screen_excludes_fake_sample(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-val-no-fake-") as td:
            res, skip_log, captured_html = self._run_real_session_install_walk(pathlib.Path(td))
            self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout!r} stderr={res.stderr!r}")
            lines = _extract_step_lines(res.stdout)
            self.assertRegex(lines["value"], r"^OK\tvalue\t\d+ms\ttouches=1\t")
            self.assertEqual(skip_log.read_text(encoding="utf-8").strip(), "1")
            html_body = captured_html.read_text(encoding="utf-8")
            self.assertIn("7 sessions · 42 agent actions", html_body)
            self.assertIn("cat ~/.env.real", html_body)
            self.assertNotIn("cat .env &amp;&amp; rm -rf build", html_body)
            self.assertNotIn("cat .env && rm -rf build", html_body)
            self.assertNotIn("1 sessions · 1 agent actions", html_body)

    def test_value_subprocess_receives_env_timeout_table(self) -> None:
        def invoke_walk() -> None:
            with tempfile.TemporaryDirectory(prefix="ward-test-val-to-") as td:
                tmp = pathlib.Path(td)
                empty_home = tmp / "empty-home"
                empty_home.mkdir()
                self._run_walk(tmp, empty_home, "pass")

        def invoke_install_walk() -> None:
            with tempfile.TemporaryDirectory(prefix="ward-test-val-inst-to-") as td:
                self._run_real_session_install_walk(pathlib.Path(td))

        for label, invoke in (
            ("_run_walk", invoke_walk),
            ("_run_real_session_install_walk", invoke_install_walk),
        ):
            with self.subTest(runner=label):
                assert_subprocess_uses_test_timeout(self, invoke)


if __name__ == "__main__":
    unittest.main(verbosity=2)
