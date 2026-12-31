#!/usr/bin/env python3
"""Offline tests for screenshot timeout recovery and Chrome isolation flags in scripts/walk."""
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

from unittest import mock

SCRIPTS_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from walk_test_helpers import (
    TEST_TIMEOUT_ENV_CASES,
    WALK_SCRIPT,
    assert_subprocess_uses_test_timeout,
    test_timeout,
)

MIN_LANDING_TIMEOUT = 45.0
INTENTIONAL_SHOT_TIMEOUT = "2.0"
MOCK_HANG_SECONDS = 10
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
        loader = importlib.machinery.SourceFileLoader("ward_walk_timeout_mod", str(WALK_SCRIPT))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        assert spec is not None
        mod = importlib.util.module_from_spec(spec)
        loader.exec_module(mod)
        return mod
    finally:
        sys.dont_write_bytecode = prev


def _make_sh_browser(tmp: pathlib.Path, body: str) -> pathlib.Path:
    """Use POSIX /bin/sh (~3ms startup) so tight timeout tests never race interpreter startup."""
    script = tmp / "mock-browser.sh"
    script.write_text(f"#!/bin/sh\nset -eu\n{body}\n", encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return script


class WalkScreenshotTimeoutTests(unittest.TestCase):
    def _run_landing(
        self,
        tmp: pathlib.Path,
        sh_body: str,
        timeout_env: str | None = None,
    ) -> tuple[subprocess.CompletedProcess[str], pathlib.Path]:
        page = tmp / "landing.html"
        page.write_text(LANDING_HTML, encoding="utf-8")
        shot_dir = tmp / "shots"
        browser = _make_sh_browser(tmp, sh_body)
        env = dict(os.environ)
        env["WARD_WALK_REPO_URL"] = page.as_uri()
        env["WARD_WALK_LANDING_ONLY"] = "1"
        env["WARD_WALK_BROWSER"] = str(browser)
        env["WARD_WALK_SHOT_DIR"] = str(shot_dir)
        if timeout_env is None:
            env.pop("WARD_WALK_SHOT_TIMEOUT", None)
        else:
            env["WARD_WALK_SHOT_TIMEOUT"] = timeout_env
        res = subprocess.run(
            [sys.executable, str(WALK_SCRIPT)],
            env=env,
            capture_output=True,
            text=True,
            timeout=max(MIN_LANDING_TIMEOUT, test_timeout()),
        )
        return res, shot_dir

    def test_run_landing_shot_timeout_env_table(self) -> None:
        self.assertGreaterEqual(float(INTENTIONAL_SHOT_TIMEOUT), 2.0)
        self.assertLess(float(INTENTIONAL_SHOT_TIMEOUT), MOCK_HANG_SECONDS)
        cases = (
            ("default_no_parent", None, None, None),
            ("default_strips_tight_parent_0_1", None, "0.1", None),
            ("default_strips_tight_parent_1_0", None, "1.0", None),
            ("explicit_intentional_budget", INTENTIONAL_SHOT_TIMEOUT, None, "2.0"),
            ("explicit_overrides_parent", "5.0", "0.5", "5.0"),
            ("explicit_large_budget", "15.0", None, "15.0"),
        )
        old = os.environ.get("WARD_WALK_SHOT_TIMEOUT")
        try:
            for label, timeout_env, parent_env, expected in cases:
                with self.subTest(case=label):
                    if parent_env is None:
                        os.environ.pop("WARD_WALK_SHOT_TIMEOUT", None)
                    else:
                        os.environ["WARD_WALK_SHOT_TIMEOUT"] = parent_env
                    fake_proc = subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")
                    with tempfile.TemporaryDirectory(prefix="ward-test-shot-env-") as td:
                        with mock.patch.object(subprocess, "run", return_value=fake_proc) as mocked_run:
                            self._run_landing(pathlib.Path(td), "exit 0", timeout_env=timeout_env)
                    self.assertEqual(mocked_run.call_count, 1)
                    passed_env = mocked_run.call_args.kwargs.get("env") or {}
                    self.assertEqual(passed_env.get("WARD_WALK_SHOT_TIMEOUT"), expected)
        finally:
            if old is None:
                os.environ.pop("WARD_WALK_SHOT_TIMEOUT", None)
            else:
                os.environ["WARD_WALK_SHOT_TIMEOUT"] = old

    def test_screenshot_timeout_env_parsing_table(self) -> None:
        mod = _load_walk_module()
        cases = (
            (None, mod.DEFAULT_SHOT_TIMEOUT),
            ("", mod.DEFAULT_SHOT_TIMEOUT),
            ("   ", mod.DEFAULT_SHOT_TIMEOUT),
            ("not-a-number", mod.DEFAULT_SHOT_TIMEOUT),
            ("0", mod.DEFAULT_SHOT_TIMEOUT),
            ("-5", mod.DEFAULT_SHOT_TIMEOUT),
            ("nan", mod.DEFAULT_SHOT_TIMEOUT),
            ("inf", mod.DEFAULT_SHOT_TIMEOUT),
            ("1.5", 1.5),
            ("45", 45.0),
        )
        old = os.environ.get("WARD_WALK_SHOT_TIMEOUT")
        try:
            for raw, expected in cases:
                with self.subTest(raw=raw):
                    if raw is None:
                        os.environ.pop("WARD_WALK_SHOT_TIMEOUT", None)
                    else:
                        os.environ["WARD_WALK_SHOT_TIMEOUT"] = raw
                    self.assertEqual(mod._screenshot_timeout(), expected)
        finally:
            if old is None:
                os.environ.pop("WARD_WALK_SHOT_TIMEOUT", None)
            else:
                os.environ["WARD_WALK_SHOT_TIMEOUT"] = old

    def test_passes_background_and_keychain_isolation_flags(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-flags-") as td:
            tmp = pathlib.Path(td)
            png_src = tmp / "valid.png"
            png_src.write_bytes(VALID_PNG)
            args_log = tmp / "args.txt"
            sh_body = f"""
printf '%s\\n' "$@" > "{args_log}"
shot=""
for a in "$@"; do
  case "$a" in
    --screenshot=*) shot="${{a#--screenshot=}}" ;;
  esac
done
cp "{png_src}" "$shot"
"""
            res, _ = self._run_landing(tmp, sh_body)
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
cp "{png_src}" "$shot.tmp" && mv "$shot.tmp" "$shot"
exec sleep {MOCK_HANG_SECONDS}
"""
            res, shot_dir = self._run_landing(tmp, sh_body, timeout_env=INTENTIONAL_SHOT_TIMEOUT)
            self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout!r} stderr={res.stderr!r}")
            self.assertRegex(res.stdout, r"^OK\tlanding\t\d+ms\ttouches=1\t")
            m = re.search(r"(?<![a-z_])shot=([^\s,)]+)", res.stdout)
            self.assertIsNotNone(m, msg=f"missing shot path: {res.stdout!r}")
            shot_path = pathlib.Path(m.group(1))
            self.assertEqual(shot_path.parent.resolve(), shot_dir.resolve())
            self.assertTrue(shot_path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertEqual(len(calls_log.read_text(encoding="utf-8").splitlines()), 3)

    def test_retries_without_virtual_time_budget_after_timeout_table(self) -> None:
        cases = (
            ("no_file", None),
            ("empty_file", b""),
            ("corrupt_file", b"not-a-png"),
        )
        for label, partial_bytes in cases:
            with self.subTest(case=label):
                with tempfile.TemporaryDirectory(prefix=f"ward-test-retry-{label}-") as td:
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
{write_partial}  exec sleep {MOCK_HANG_SECONDS}
fi
cp "{png_src}" "$shot.tmp" && mv "$shot.tmp" "$shot"
"""
                    res, shot_dir = self._run_landing(tmp, sh_body, timeout_env=INTENTIONAL_SHOT_TIMEOUT)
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

    def test_fails_when_both_attempts_time_out_without_png(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-fail-") as td:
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
exec sleep {MOCK_HANG_SECONDS}
"""
            res, _ = self._run_landing(tmp, sh_body, timeout_env=INTENTIONAL_SHOT_TIMEOUT)
            self.assertNotEqual(res.returncode, 0)
            self.assertRegex(res.stdout, r"^FAIL\tlanding\t")
            self.assertIn("timed out", res.stdout.lower())
            self.assertEqual(
                calls_log.read_text(encoding="utf-8").splitlines(),
                ["vtb=True", "vtb=False"],
            )

    def test_landing_subprocess_receives_env_timeout_table(self) -> None:
        def invoke() -> None:
            with tempfile.TemporaryDirectory(prefix="ward-test-timeout-env-") as td:
                self._run_landing(pathlib.Path(td), "exit 0")

        cases = tuple(
            (raw, max(MIN_LANDING_TIMEOUT, expected))
            for raw, expected in TEST_TIMEOUT_ENV_CASES
        )
        assert_subprocess_uses_test_timeout(self, invoke, cases=cases)


if __name__ == "__main__":
    unittest.main(verbosity=2)
