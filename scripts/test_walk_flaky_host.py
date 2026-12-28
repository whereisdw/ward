#!/usr/bin/env python3
"""Offline tests for flaky-host resilience in scripts/walk (audit timeout & nonzero browser exit)."""
import importlib.machinery
import importlib.util
import math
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
DEFAULT_TEST_TIMEOUT = 60.0
DEFAULT_WAIT_TIMEOUT = 30.0


def _parse_positive_timeout(env_name: str, default: float) -> float:
    raw = os.environ.get(env_name, "").strip()
    if not raw:
        return default
    try:
        val = float(raw)
    except ValueError:
        return default
    if not math.isfinite(val) or val <= 0:
        return default
    return val


def _test_timeout() -> float:
    return _parse_positive_timeout("WARD_WALK_TEST_TIMEOUT", DEFAULT_TEST_TIMEOUT)


def _wait_timeout() -> float:
    return _parse_positive_timeout("WARD_WALK_WAIT_TIMEOUT", DEFAULT_WAIT_TIMEOUT)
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
        loader = importlib.machinery.SourceFileLoader("ward_walk_flaky_host_mod", str(WALK_SCRIPT))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        assert spec is not None
        mod = importlib.util.module_from_spec(spec)
        loader.exec_module(mod)
        return mod
    finally:
        sys.dont_write_bytecode = prev


def _make_exec(path: pathlib.Path, content: str) -> pathlib.Path:
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def _make_sh(path: pathlib.Path, body: str) -> pathlib.Path:
    return _make_exec(path, f"#!/bin/sh\nset -eu\n{body}\n")


def _extract_step_lines(stdout: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in stdout.strip().splitlines():
        parts = line.split("\t", 4)
        if len(parts) >= 2:
            out[parts[1]] = line
    return out


class WalkFlakyHostTests(unittest.TestCase):
    def _run_landing(
        self,
        tmp: pathlib.Path,
        sh_body: str,
    ) -> tuple[subprocess.CompletedProcess[str], pathlib.Path]:
        page = tmp / "landing.html"
        page.write_text(LANDING_HTML, encoding="utf-8")
        shot_dir = tmp / "shots"
        browser = _make_sh(tmp / "mock-browser.sh", sh_body)
        env = dict(os.environ)
        env["WARD_WALK_REPO_URL"] = page.as_uri()
        env["WARD_WALK_LANDING_ONLY"] = "1"
        env["WARD_WALK_BROWSER"] = str(browser)
        env["WARD_WALK_SHOT_DIR"] = str(shot_dir)
        res = subprocess.run(
            [sys.executable, str(WALK_SCRIPT)],
            env=env,
            capture_output=True,
            text=True,
            timeout=_test_timeout(),
        )
        return res, shot_dir

    def _make_ok_browser(self, tmp: pathlib.Path) -> pathlib.Path:
        png_src = tmp / "valid.png"
        png_src.write_bytes(VALID_PNG)
        return _make_sh(
            tmp / "ok-browser.sh",
            f"""
shot=""
for a in "$@"; do
  case "$a" in
    --screenshot=*) shot="${{a#--screenshot=}}" ;;
  esac
done
cp "{png_src}" "$shot"
""",
        )

    def test_audit_timeout_env_parsing_table(self) -> None:
        mod = _load_walk_module()
        self.assertEqual(mod.DEFAULT_AUDIT_TIMEOUT, 120.0)
        cases = (
            (None, 120.0),
            ("", 120.0),
            ("   ", 120.0),
            ("not-a-number", 120.0),
            ("0", 120.0),
            ("-10", 120.0),
            ("nan", 120.0),
            ("inf", 120.0),
            ("0.5", 0.5),
            ("90", 90.0),
            ("180.5", 180.5),
        )
        old = os.environ.get("WARD_WALK_AUDIT_TIMEOUT")
        try:
            for raw, expected in cases:
                with self.subTest(raw=raw):
                    if raw is None:
                        os.environ.pop("WARD_WALK_AUDIT_TIMEOUT", None)
                    else:
                        os.environ["WARD_WALK_AUDIT_TIMEOUT"] = raw
                    self.assertEqual(mod._audit_timeout(), expected)
        finally:
            if old is None:
                os.environ.pop("WARD_WALK_AUDIT_TIMEOUT", None)
            else:
                os.environ["WARD_WALK_AUDIT_TIMEOUT"] = old

    def test_audit_timeout_via_ward_bin_emits_fail_value_without_traceback(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-audit-to-bin-") as td:
            tmp = pathlib.Path(td)
            landing = tmp / "landing.html"
            landing.write_text(LANDING_HTML, encoding="utf-8")
            browser = self._make_ok_browser(tmp)
            slow_ward = _make_sh(tmp / "slow-ward.sh", "sleep 5")
            empty_home = tmp / "empty-home"
            empty_home.mkdir()

            env = dict(os.environ)
            env["WARD_WALK_REPO_URL"] = landing.as_uri()
            env["WARD_WALK_BROWSER"] = str(browser)
            env["WARD_WALK_SHOT_DIR"] = str(tmp / "shots")
            env["WARD_WALK_SESSION_HOME"] = str(empty_home)
            env["WARD_WALK_AUDIT_TIMEOUT"] = "0.4"
            env["WARD_BIN"] = str(slow_ward)
            env.pop("WARD_WALK_LANDING_ONLY", None)

            res = subprocess.run(
                [sys.executable, str(WALK_SCRIPT)],
                env=env,
                capture_output=True,
                text=True,
                timeout=_test_timeout(),
            )
            self.assertNotEqual(res.returncode, 0)
            self.assertNotIn("Traceback", res.stderr)
            self.assertNotIn("Traceback", res.stdout)
            lines = _extract_step_lines(res.stdout)
            self.assertIn("value", lines, msg=f"stdout={res.stdout!r} stderr={res.stderr!r}")
            self.assertRegex(lines["value"], r"^FAIL\tvalue\t\d+ms\ttouches=1\t")
            self.assertIn("0.4s", lines["value"])

    def test_audit_timeout_on_install_paths_emits_fail_value_without_traceback(self) -> None:
        cases = (
            ("real_session", True, 1),
            ("sample_fallback_audit", False, 2),
        )
        for label, has_real, expected_touches in cases:
            with self.subTest(path=label):
                with tempfile.TemporaryDirectory(prefix=f"ward-test-audit-to-{label}-") as td:
                    tmp = pathlib.Path(td)
                    landing = tmp / "landing.html"
                    landing.write_text(LANDING_HTML, encoding="utf-8")
                    browser = self._make_ok_browser(tmp)
                    caller_home = tmp / "caller-home"
                    caller_home.mkdir()
                    session_home = tmp / "session-home"
                    session_home.mkdir()
                    if has_real:
                        sess = session_home / ".claude/projects/real/session.jsonl"
                        sess.parent.mkdir(parents=True)
                        sess.write_text('{"type":"assistant","timestamp":"2026-12-20T00:00:00Z"}\n', encoding="utf-8")

                    installed_ward = _make_sh(
                        tmp / "payload-ward.sh",
                        """
case "$*" in
  *--version*) echo "ward 0.1.68-test" ;;
  *) sleep 5 ;;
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
echo "ward installed: $HOME/.local/bin/ward"
""",
                        encoding="utf-8",
                    )
                    bin_dir = tmp / "bin"
                    bin_dir.mkdir()
                    _make_sh(bin_dir / "curl", f'cat "{fake_install_sh}"')

                    env = dict(os.environ)
                    env["HOME"] = str(caller_home)
                    env["PATH"] = f"{bin_dir}:{env.get('PATH', '/usr/bin:/bin')}"
                    env["WARD_WALK_REPO_URL"] = landing.as_uri()
                    env["WARD_WALK_BROWSER"] = str(browser)
                    env["WARD_WALK_SHOT_DIR"] = str(tmp / "shots")
                    env["WARD_WALK_SESSION_HOME"] = str(session_home)
                    env["WARD_WALK_AUDIT_TIMEOUT"] = "0.4"
                    env.pop("WARD_BIN", None)
                    env.pop("WARD_WALK_LANDING_ONLY", None)

                    res = subprocess.run(
                        [sys.executable, str(WALK_SCRIPT)],
                        env=env,
                        capture_output=True,
                        text=True,
                        timeout=_test_timeout(),
                    )
                    self.assertNotEqual(res.returncode, 0)
                    self.assertNotIn("Traceback", res.stderr)
                    self.assertNotIn("Traceback", res.stdout)
                    lines = _extract_step_lines(res.stdout)
                    self.assertIn("value", lines, msg=f"stdout={res.stdout!r} stderr={res.stderr!r}")
                    self.assertRegex(lines["value"], rf"^FAIL\tvalue\t\d+ms\ttouches={expected_touches}\t")
                    self.assertIn("0.4s", lines["value"])

    def test_capture_screenshot_reuses_valid_png_on_nonzero_browser_exit(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-nz-reuse-") as td:
            tmp = pathlib.Path(td)
            png_src = tmp / "valid.png"
            png_src.write_bytes(VALID_PNG)
            calls_log = tmp / "calls.txt"
            sh_body = f"""
printf 'call\\n' >> "{calls_log}"
shot=""
for a in "$@"; do
  case "$a" in
    --screenshot=*) shot="${{a#--screenshot=}}" ;;
  esac
done
cp "{png_src}" "$shot"
echo "CVDisplayLinkCreateWithCGDisplay failed" >&2
exit 2
"""
            res, shot_dir = self._run_landing(tmp, sh_body)
            self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout!r} stderr={res.stderr!r}")
            self.assertRegex(res.stdout, r"^OK\tlanding\t\d+ms\ttouches=1\t")
            m = re.search(r"(?<![a-z_])shot=([^\s,)]+)", res.stdout)
            self.assertIsNotNone(m, msg=f"missing shot path: {res.stdout!r}")
            shot_path = pathlib.Path(m.group(1))
            self.assertEqual(shot_path.parent.resolve(), shot_dir.resolve())
            self.assertTrue(shot_path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertEqual(len(calls_log.read_text(encoding="utf-8").splitlines()), 3)

    def test_capture_screenshot_retries_once_on_nonzero_exit_without_valid_png_table(self) -> None:
        cases = (
            ("no_file", None),
            ("empty_file", b""),
            ("corrupt_file", b"not-a-png"),
        )
        for label, partial_bytes in cases:
            with self.subTest(case=label):
                with tempfile.TemporaryDirectory(prefix=f"ward-test-nz-retry-{label}-") as td:
                    tmp = pathlib.Path(td)
                    png_src = tmp / "valid.png"
                    png_src.write_bytes(VALID_PNG)
                    calls_log = tmp / "calls.txt"
                    write_partial = ""
                    if partial_bytes is not None:
                        bad_src = tmp / "bad.bin"
                        bad_src.write_bytes(partial_bytes)
                        write_partial = f'  cp "{bad_src}" "$shot"\n'
                    sh_body = f"""
has_vtb="False"
shot=""
for a in "$@"; do
  case "$a" in
    --virtual-time-budget=*) has_vtb="True" ;;
    --screenshot=*) shot="${{a#--screenshot=}}" ;;
  esac
done
printf 'vtb=%s\\n' "$has_vtb" >> "{calls_log}"
if [ "$has_vtb" = "True" ]; then
{write_partial}  echo "CVDisplayLinkCreateWithCGDisplay failed" >&2
  exit 2
fi
cp "{png_src}" "$shot"
"""
                    res, shot_dir = self._run_landing(tmp, sh_body)
                    self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout!r} stderr={res.stderr!r}")
                    self.assertRegex(res.stdout, r"^OK\tlanding\t\d+ms\ttouches=1\t")
                    m = re.search(r"(?<![a-z_])shot=([^\s,)]+)", res.stdout)
                    self.assertIsNotNone(m, msg=f"missing shot path: {res.stdout!r}")
                    shot_path = pathlib.Path(m.group(1))
                    self.assertEqual(shot_path.parent.resolve(), shot_dir.resolve())
                    self.assertTrue(shot_path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))
                    self.assertEqual(
                        calls_log.read_text(encoding="utf-8").splitlines(),
                        ["vtb=True", "vtb=False"] * 3,
                    )

    def test_capture_screenshot_fails_with_browser_exited_when_both_attempts_exit_nonzero(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-nz-fail-") as td:
            tmp = pathlib.Path(td)
            calls_log = tmp / "calls.txt"
            sh_body = f"""
has_vtb="False"
for a in "$@"; do
  case "$a" in
    --virtual-time-budget=*) has_vtb="True" ;;
  esac
done
printf 'vtb=%s\\n' "$has_vtb" >> "{calls_log}"
echo "CVDisplayLinkCreateWithCGDisplay failed" >&2
exit 2
"""
            res, _ = self._run_landing(tmp, sh_body)
            self.assertNotEqual(res.returncode, 0)
            self.assertRegex(res.stdout, r"^FAIL\tlanding\t")
            self.assertIn("browser exited 2", res.stdout)
            self.assertIn("CVDisplayLinkCreateWithCGDisplay failed", res.stdout)
            self.assertEqual(
                calls_log.read_text(encoding="utf-8").splitlines(),
                ["vtb=True", "vtb=False"],
            )

    def test_walk_test_timeout_env_parsing_table(self) -> None:
        self.assertEqual(DEFAULT_TEST_TIMEOUT, 60.0)
        self.assertEqual(DEFAULT_WAIT_TIMEOUT, 30.0)
        env_specs = (
            ("WARD_WALK_TEST_TIMEOUT", _test_timeout, 60.0),
            ("WARD_WALK_WAIT_TIMEOUT", _wait_timeout, 30.0),
        )
        for env_name, fn, default in env_specs:
            cases = (
                (None, default),
                ("", default),
                ("   ", default),
                ("not-a-number", default),
                ("0", default),
                ("-1", default),
                ("-10.5", default),
                ("nan", default),
                ("inf", default),
                ("-inf", default),
                ("0.5", 0.5),
                ("45", 45.0),
                ("90.5", 90.5),
            )
            old = os.environ.get(env_name)
            try:
                for raw, expected in cases:
                    with self.subTest(env=env_name, raw=raw):
                        if raw is None:
                            os.environ.pop(env_name, None)
                        else:
                            os.environ[env_name] = raw
                        self.assertEqual(fn(), expected)
            finally:
                if old is None:
                    os.environ.pop(env_name, None)
                else:
                    os.environ[env_name] = old


if __name__ == "__main__":
    unittest.main(verbosity=2)
