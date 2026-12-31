#!/usr/bin/env python3
"""Offline tests for scripts/walk Homebrew (`brew install whereisdw/ward/ward && ward audit`) path."""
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

from walk_test_helpers import (
    WALK_SCRIPT,
    assert_subprocess_uses_test_timeout,
    load_walk_module,
    test_timeout,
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
    "<pre>brew install whereisdw/ward/ward\nward audit</pre>"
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


def _make_exec(path: pathlib.Path, content: str) -> pathlib.Path:
    path.parent.mkdir(parents=True, exist_ok=True)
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


def _make_mock_ward_script(buy_uri: str, *, audit_fail: bool = False) -> str:
    if audit_fail:
        audit_block = (
            '    echo "audit exploded" >&2\n'
            "    exit 1\n"
        )
    else:
        audit_block = (
            '    echo "ward audit · last 7 days · 3 sessions · 12 agent actions · 0.4s"\n'
            '    echo "Read-only. Nothing left this Mac."\n'
            '    echo "  x 1 agent actions that read or wrote a secret file"\n'
            '    echo "  ! 1 destructive commands"\n'
            f'    echo "Overnight MacBook runs (\\$9.99 one-time purchase): {buy_uri}"\n'
        )
    return f"""#!/bin/sh
set -eu
case "$*" in
  *--version*)
    echo "ward 0.1.70-test"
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
      prev='"2026-12-30T01:00:00Z"'
      iso="2026-12-30T01:00:05Z"
    else
      prev="null"
      iso="2026-12-30T01:00:00Z"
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
{audit_block}    ;;
esac
"""


class WalkBrewTests(unittest.TestCase):
    def _setup_fixture(
        self,
        tmp: pathlib.Path,
        *,
        install_method: str | None = "brew",
        brew_fail: bool = False,
        omit_ward_bin: bool = False,
        audit_fail: bool = False,
        include_curl: bool = False,
    ) -> tuple[subprocess.CompletedProcess[str], pathlib.Path, pathlib.Path, pathlib.Path]:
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
        real_sess = real_home / ".claude/projects/brew-proj/session.jsonl"
        real_sess.parent.mkdir(parents=True)
        real_sess.write_text(
            '{"type":"assistant","timestamp":"2026-12-30T00:00:00Z"}\n',
            encoding="utf-8",
        )

        brew_prefix = tmp / "homebrew"
        brew_prefix.mkdir()
        brew_log = tmp / "brew-calls.txt"
        curl_log = tmp / "curl-calls.txt"
        captured_html = tmp / "captured-value.html"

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

        ward_payload = _make_exec(
            tmp / "payload-ward.sh",
            _make_mock_ward_script(buy_page.as_uri(), audit_fail=audit_fail),
        )

        if brew_fail:
            install_action = (
                '    echo "Error: formula whereisdw/ward/ward failed" >&2\n'
                "    exit 1\n"
            )
        elif omit_ward_bin:
            install_action = '    echo "==> Pretending to install without placing ward binary"\n'
        else:
            install_action = (
                f'    mkdir -p "{brew_prefix}/bin"\n'
                f'    cp "{ward_payload}" "{brew_prefix}/bin/ward"\n'
                f'    chmod +x "{brew_prefix}/bin/ward"\n'
                '    echo "==> Pouring ward--0.1.70.arm64.bottle.tar.gz"\n'
            )

        bin_dir = tmp / "bin"
        bin_dir.mkdir()
        _make_exec(
            bin_dir / "brew",
            f"""#!/bin/sh
set -eu
printf '%s\\n' "$*" >> "{brew_log}"
case "${{1:-}}" in
  install)
{install_action}    ;;
  --prefix)
    printf '%s\\n' "{brew_prefix}"
    ;;
  *)
    echo "unexpected brew subcommand: $*" >&2
    exit 2
    ;;
esac
""",
        )

        if include_curl:
            fake_install_sh = tmp / "fake-install.sh"
            fake_install_sh.write_text(
                f"""#!/bin/sh
set -eu
mkdir -p "$HOME/.local/bin"
cp "{ward_payload}" "$HOME/.local/bin/ward"
chmod +x "$HOME/.local/bin/ward"
echo "ward installed: $HOME/.local/bin/ward"
if [ "${{WARD_SKIP_AUDIT:-0}}" != "1" ]; then
  "$HOME/.local/bin/ward" audit
fi
""",
                encoding="utf-8",
            )
            _make_exec(
                bin_dir / "curl",
                f'#!/bin/sh\nset -eu\nprintf "%s\\n" "$*" >> "{curl_log}"\ncat "{fake_install_sh}"\n',
            )

        env = dict(os.environ)
        env["HOME"] = str(caller_home)
        # Keep system /usr/bin:/bin so sh, cp, mkdir work, without picking up host /opt/homebrew/bin/ward.
        env["PATH"] = f"{bin_dir}:/usr/bin:/bin"
        env["WARD_WALK_REPO_URL"] = landing_page.as_uri()
        env["WARD_WALK_BROWSER"] = str(browser)
        env["WARD_WALK_SHOT_DIR"] = str(shot_dir)
        env["WARD_WALK_ALLOW_LOCAL_URLS"] = "1"
        env["WARD_WALK_SESSION_HOME"] = str(real_home)
        if install_method is None:
            env.pop("WARD_WALK_INSTALL_METHOD", None)
        else:
            env["WARD_WALK_INSTALL_METHOD"] = install_method
        env["WARD_WALK_MAX_INSTALL_FIRST_OUTPUT_MS"] = "5000"
        env["WARD_WALK_MAX_AUDIT_FIRST_OUTPUT_MS"] = "5000"
        env.pop("WARD_BIN", None)
        env.pop("WARD_WALK_LANDING_ONLY", None)
        env.pop("WARD_WALK_BREW_WARD_BIN", None)

        res = subprocess.run(
            [sys.executable, str(WALK_SCRIPT)],
            env=env,
            capture_output=True,
            text=True,
            timeout=test_timeout(),
        )
        return res, brew_log, curl_log, captured_html

    def test_brew_constants_use_ward_tap_and_never_shared_homebrew_tap(self) -> None:
        mod = load_walk_module()
        self.assertEqual(mod.BREW_FORMULA, "whereisdw/ward/ward")
        self.assertEqual(mod.BREW_INSTALL_CMD, ("brew", "install", "whereisdw/ward/ward"))
        src = WALK_SCRIPT.read_text(encoding="utf-8")
        self.assertNotIn("whereisdw/homebrew-tap", src)

    def test_default_install_method_walks_brew_without_env_override(self) -> None:
        mod = load_walk_module()
        self.assertEqual(mod.resolve_install_method({}), "brew")
        self.assertEqual(mod.resolve_install_method({"WARD_WALK_INSTALL_METHOD": "  "}), "brew")
        self.assertEqual(mod.resolve_install_method({"WARD_WALK_INSTALL_METHOD": "curl"}), "curl")
        self.assertEqual(mod.resolve_install_method({"WARD_WALK_INSTALL_METHOD": "both"}), "both")

        with tempfile.TemporaryDirectory(prefix="ward-test-brew-default-") as td:
            res, brew_log, curl_log, captured_html = self._setup_fixture(
                pathlib.Path(td),
                install_method=None,
                include_curl=True,
            )
            self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout!r} stderr={res.stderr!r}")
            lines = _extract_step_lines(res.stdout)
            self.assertIn("value", lines, msg=f"stdout={res.stdout!r}")
            self.assertRegex(lines["value"], r"^OK\tvalue\t\d+ms\ttouches=2\t")
            self.assertIn("install=brew", lines["value"])
            self.assertIn("ward 0.1.70-test", lines["value"])
            self.assertNotIn("brew-install", lines)

            calls = brew_log.read_text(encoding="utf-8").splitlines()
            self.assertIn("install whereisdw/ward/ward", calls)
            self.assertFalse(curl_log.is_file(), msg="default walk should use brew, not curl")
            html_body = captured_html.read_text(encoding="utf-8")
            self.assertIn("$ brew install whereisdw/ward/ward", html_body)
            self.assertIn("$ ward audit", html_body)

    def test_brew_install_method_walks_install_version_and_audit_successfully(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-brew-ok-") as td:
            res, brew_log, _, captured_html = self._setup_fixture(
                pathlib.Path(td),
                install_method="brew",
            )
            self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout!r} stderr={res.stderr!r}")
            lines = _extract_step_lines(res.stdout)
            self.assertIn("value", lines, msg=f"stdout={res.stdout!r}")
            self.assertRegex(lines["value"], r"^OK\tvalue\t\d+ms\ttouches=2\t")
            self.assertIn("install=brew", lines["value"])
            self.assertIn("ward 0.1.70-test", lines["value"])

            calls = brew_log.read_text(encoding="utf-8").splitlines()
            self.assertIn("install whereisdw/ward/ward", calls)
            html_body = captured_html.read_text(encoding="utf-8")
            self.assertIn("$ brew install whereisdw/ward/ward", html_body)
            self.assertIn("$ ward audit", html_body)

    def test_both_install_method_walks_brew_and_curl_paths(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-brew-both-") as td:
            res, brew_log, curl_log, _ = self._setup_fixture(
                pathlib.Path(td),
                install_method="both",
                include_curl=True,
            )
            self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout!r} stderr={res.stderr!r}")
            lines = _extract_step_lines(res.stdout)
            self.assertIn("brew-install", lines, msg=f"stdout={res.stdout!r}")
            self.assertRegex(lines["brew-install"], r"^OK\tbrew-install\t\d+ms\ttouches=2\t")
            self.assertIn("ward 0.1.70-test", lines["brew-install"])
            self.assertIn("value", lines, msg=f"stdout={res.stdout!r}")
            self.assertRegex(lines["value"], r"^OK\tvalue\t\d+ms\ttouches=1\t")

            brew_calls = brew_log.read_text(encoding="utf-8").splitlines()
            self.assertIn("install whereisdw/ward/ward", brew_calls)
            self.assertTrue(curl_log.is_file(), msg="expected curl to run in both mode")

    def test_brew_install_failure_emits_fail_and_exits_nonzero(self) -> None:
        for method, expected_step in (("brew", "value"), ("both", "brew-install")):
            with self.subTest(install_method=method):
                with tempfile.TemporaryDirectory(prefix="ward-test-brew-fail-") as td:
                    res, _, _, _ = self._setup_fixture(
                        pathlib.Path(td),
                        install_method=method,
                        brew_fail=True,
                        include_curl=(method == "both"),
                    )
                    self.assertEqual(res.returncode, 1, msg=f"stdout={res.stdout!r}")
                    lines = _extract_step_lines(res.stdout)
                    self.assertIn(expected_step, lines, msg=f"stdout={res.stdout!r}")
                    self.assertTrue(lines[expected_step].startswith(f"FAIL\t{expected_step}\t"))
                    self.assertIn("brew install", lines[expected_step])

    def test_brew_missing_ward_binary_after_install_fails(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-brew-nobin-") as td:
            res, _, _, _ = self._setup_fixture(
                pathlib.Path(td),
                install_method="brew",
                omit_ward_bin=True,
            )
            self.assertEqual(res.returncode, 1, msg=f"stdout={res.stdout!r}")
            lines = _extract_step_lines(res.stdout)
            self.assertIn("value", lines, msg=f"stdout={res.stdout!r}")
            self.assertTrue(lines["value"].startswith("FAIL\tvalue\t"))
            self.assertIn("ward binary not found after brew install whereisdw/ward/ward", lines["value"])

    def test_brew_audit_failure_emits_fail_and_exits_nonzero(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-brew-auditfail-") as td:
            res, _, _, _ = self._setup_fixture(
                pathlib.Path(td),
                install_method="brew",
                audit_fail=True,
            )
            self.assertEqual(res.returncode, 1, msg=f"stdout={res.stdout!r}")
            lines = _extract_step_lines(res.stdout)
            self.assertIn("value", lines, msg=f"stdout={res.stdout!r}")
            self.assertTrue(lines["value"].startswith("FAIL\tvalue\t"))
            self.assertIn("ward audit exited 1", lines["value"])
            self.assertIn("audit exploded", lines["value"])

    def test_invalid_install_method_fails(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-brew-invalid-") as td:
            res, _, _, _ = self._setup_fixture(
                pathlib.Path(td),
                install_method="pip",
            )
            self.assertEqual(res.returncode, 1, msg=f"stdout={res.stdout!r}")
            lines = _extract_step_lines(res.stdout)
            self.assertIn("value", lines, msg=f"stdout={res.stdout!r}")
            self.assertTrue(lines["value"].startswith("FAIL\tvalue\t"))
            self.assertIn("WARD_WALK_INSTALL_METHOD", lines["value"])

    def test_brew_install_first_output_budget_allows_homebrew_startup(self) -> None:
        mod = load_walk_module()
        self.assertEqual(mod.DEFAULT_MAX_INSTALL_FIRST_OUTPUT_MS, 2000)
        self.assertEqual(mod.DEFAULT_MAX_BREW_INSTALL_FIRST_OUTPUT_MS, 10000)

        # Brew path allows Homebrew Ruby startup (e.g. 2746ms) up to 10000ms.
        self.assertIsNone(mod.evaluate_first_output_budgets(2746, 50, install_method="brew", env={}))
        self.assertIsNone(mod.evaluate_first_output_budgets(10000, 50, install_method="brew", env={}))
        self.assertEqual(
            mod.evaluate_first_output_budgets(10001, 50, install_method="brew", env={}),
            "install_first_output_ms=10001ms exceeded budget 10000ms",
        )

        # Curl and default callers retain the strict 2000ms budget.
        self.assertEqual(
            mod.evaluate_first_output_budgets(2001, 50, install_method="curl", env={}),
            "install_first_output_ms=2001ms exceeded budget 2000ms",
        )
        self.assertEqual(
            mod.evaluate_first_output_budgets(2001, 50, env={}),
            "install_first_output_ms=2001ms exceeded budget 2000ms",
        )

        # Env overrides: brew-specific takes precedence, generic falls back, 0 disables.
        self.assertEqual(
            mod.evaluate_first_output_budgets(
                3501,
                50,
                install_method="brew",
                env={
                    "WARD_WALK_MAX_BREW_INSTALL_FIRST_OUTPUT_MS": "3500",
                    "WARD_WALK_MAX_INSTALL_FIRST_OUTPUT_MS": "8000",
                },
            ),
            "install_first_output_ms=3501ms exceeded budget 3500ms",
        )
        self.assertIsNone(
            mod.evaluate_first_output_budgets(
                3500,
                50,
                install_method="brew",
                env={"WARD_WALK_MAX_BREW_INSTALL_FIRST_OUTPUT_MS": "3500"},
            )
        )
        self.assertEqual(
            mod.evaluate_first_output_budgets(
                4001,
                50,
                install_method="brew",
                env={"WARD_WALK_MAX_INSTALL_FIRST_OUTPUT_MS": "4000"},
            ),
            "install_first_output_ms=4001ms exceeded budget 4000ms",
        )
        self.assertIsNone(
            mod.evaluate_first_output_budgets(
                20000,
                50,
                install_method="brew",
                env={"WARD_WALK_MAX_BREW_INSTALL_FIRST_OUTPUT_MS": "0"},
            )
        )

        # run_brew_path must attach stderr_pty=True so Homebrew flushes progress like a real terminal.
        src = WALK_SCRIPT.read_text(encoding="utf-8")
        brew_call = re.search(
            r"run_with_first_output\(\s*\[brew_bin,\s*\"install\",\s*BREW_FORMULA\],\s*env,\s*120,\s*stderr_pty=True,",
            src,
        )
        self.assertIsNotNone(brew_call, "run_brew_path must pass stderr_pty=True to run_with_first_output")

    def test_self_download_logs_channel_column_for_brew_curl_and_both(self) -> None:
        cases = (
            (None, ["brew"]),
            ("brew", ["brew"]),
            ("curl", ["install.sh"]),
            ("both", ["brew", "install.sh"]),
        )
        for method, expected_channels in cases:
            with self.subTest(install_method=method):
                with tempfile.TemporaryDirectory(prefix="ward-test-self-tsv-") as td:
                    tmp = pathlib.Path(td)
                    res, _, _, _ = self._setup_fixture(
                        tmp,
                        install_method=method,
                        include_curl=True,
                    )
                    self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout!r} stderr={res.stderr!r}")
                    self_tsv = tmp / "caller-home/.local/state/ward/self.tsv"
                    self.assertTrue(self_tsv.is_file(), msg=f"expected self.tsv at {self_tsv}")
                    rows = [line.split("\t") for line in self_tsv.read_text(encoding="utf-8").splitlines() if line]
                    self.assertEqual(len(rows), len(expected_channels), msg=f"rows={rows!r}")
                    for row, expected in zip(rows, expected_channels):
                        self.assertEqual(len(row), 3, msg=f"expected 3 columns in self.tsv row: {row!r}")
                        self.assertEqual(row[1], "1")
                        self.assertEqual(row[2], expected)

    def test_brew_subprocess_receives_env_timeout(self) -> None:
        def invoke() -> None:
            with tempfile.TemporaryDirectory(prefix="ward-test-brew-to-") as td:
                self._setup_fixture(pathlib.Path(td), install_method="brew")

        assert_subprocess_uses_test_timeout(self, invoke)


if __name__ == "__main__":
    unittest.main(verbosity=2)
