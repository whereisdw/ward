#!/usr/bin/env python3
"""Offline tests verifying <= 3 touches from landing to pre-checkout."""
import hashlib
import os
import pathlib
import re
import stat
import subprocess
import sys
import tarfile
import tempfile
import unittest

SCRIPTS_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from walk_test_helpers import ROOT, WALK_SCRIPT, assert_subprocess_uses_test_timeout, test_timeout

INSTALL_SCRIPT = ROOT / "install.sh"
MAIN_RS = ROOT / "src" / "main.rs"
README_MD = ROOT / "README.md"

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


class WalkTouchesTests(unittest.TestCase):
    def _run_install_sh(self, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["sh", str(INSTALL_SCRIPT)],
            env=env,
            capture_output=True,
            text=True,
            timeout=test_timeout(),
        )

    def _run_walk(self, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(WALK_SCRIPT)],
            env=env,
            capture_output=True,
            text=True,
            timeout=test_timeout(),
        )

    def test_install_sh_runs_ward_audit_in_one_touch(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-install-") as td:
            tmp = pathlib.Path(td)
            fake_home = tmp / "home"
            fake_home.mkdir()
            pkg_dir = tmp / "pkg"
            pkg_dir.mkdir()
            bin_dir = tmp / "bin"
            bin_dir.mkdir()

            fake_ward = _make_exec(
                pkg_dir / "ward",
                "#!/bin/sh\necho \"FAKE_WARD_AUDIT_RAN:$*\"\n",
            )
            archive = pkg_dir / "ward-darwin-arm64.tar.gz"
            with tarfile.open(archive, "w:gz") as tf:
                tf.add(fake_ward, arcname="ward")
            digest = hashlib.sha256(archive.read_bytes()).hexdigest()
            checksum = pkg_dir / "ward-darwin-arm64.tar.gz.sha256"
            checksum.write_text(f"{digest}  ward-darwin-arm64.tar.gz\n", encoding="utf-8")

            _make_exec(
                bin_dir / "curl",
                f"""#!{sys.executable}
import pathlib, shutil, sys
args = sys.argv[1:]
url = next(a for a in args if not a.startswith("-") and a != args[args.index("-o") + 1])
out = args[args.index("-o") + 1]
src = pathlib.Path({str(pkg_dir)!r}) / pathlib.Path(url).name
shutil.copyfile(src, out)
""",
            )
            _make_exec(
                bin_dir / "uname",
                "#!/bin/sh\ncase \"$1\" in -s) echo Darwin ;; -m) echo arm64 ;; *) /usr/bin/uname \"$@\" ;; esac\n",
            )

            env = dict(os.environ)
            env["HOME"] = str(fake_home)
            env["PATH"] = f"{bin_dir}:{env.get('PATH', '/usr/bin:/bin')}"

            res = self._run_install_sh(env)
            self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout!r} stderr={res.stderr!r}")
            self.assertIn("FAKE_WARD_AUDIT_RAN:audit", res.stdout)

            env_skip = dict(env)
            env_skip["WARD_SKIP_AUDIT"] = "1"
            res_skip = self._run_install_sh(env_skip)
            self.assertEqual(res_skip.returncode, 0, msg=f"stdout={res_skip.stdout!r} stderr={res_skip.stderr!r}")
            self.assertNotIn("FAKE_WARD_AUDIT_RAN:audit", res_skip.stdout)

    def test_main_rs_and_readme_point_directly_to_buy_url(self) -> None:
        main_text = MAIN_RS.read_text(encoding="utf-8")
        readme_text = README_MD.read_text(encoding="utf-8")
        self.assertIn("https://lidnight.app/en/buy/?from=ward-audit", main_text)
        self.assertNotIn("lidnight.app/en/?from=ward", main_text)
        self.assertNotRegex(main_text, r"\?from=ward(?!-audit)")
        self.assertIn("https://lidnight.app/en/buy/?from=ward-audit", readme_text)
        self.assertNotIn("lidnight.app/en/?from=ward", readme_text)
        self.assertNotRegex(readme_text, r"\?from=ward(?!-audit)")

    def test_walk_landing_to_pre_checkout_touches_at_most_3(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-touches-") as td:
            tmp = pathlib.Path(td)
            landing_page = tmp / "landing.html"
            landing_page.write_text(LANDING_HTML, encoding="utf-8")
            buy_dir = tmp / "buy"
            buy_dir.mkdir()
            buy_page = buy_dir / "index.html"
            buy_page.write_text(BUY_HTML, encoding="utf-8")
            buy_uri = buy_page.as_uri()

            shot_dir = tmp / "shots"
            browser = _make_exec(
                tmp / "mock-browser.py",
                f"""#!{sys.executable}
import pathlib, sys
for a in sys.argv[1:]:
    if a.startswith("--screenshot="):
        pathlib.Path(a.split("=", 1)[1]).write_bytes({VALID_PNG!r})
""",
            )
            fake_ward = _make_exec(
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
    print("Running long sessions? Keep your Mac awake while agents work: {buy_uri}")
""",
            )

            env = dict(os.environ)
            env["WARD_WALK_REPO_URL"] = landing_page.as_uri()
            env["WARD_WALK_BROWSER"] = str(browser)
            env["WARD_WALK_SHOT_DIR"] = str(shot_dir)
            env["WARD_WALK_ALLOW_LOCAL_URLS"] = "1"
            env["WARD_WALK_SESSION_HOME"] = str(tmp / "no-real-sessions")
            env["WARD_BIN"] = str(fake_ward)

            res = self._run_walk(env)
            self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout!r} stderr={res.stderr!r}")

            touches: dict[str, int] = {}
            for line in res.stdout.strip().splitlines():
                m = re.match(r"^OK\t([^\t]+)\t\d+ms\ttouches=(\d+)\t", line)
                self.assertIsNotNone(m, msg=f"unexpected walk output line: {line!r}")
                touches[m.group(1)] = int(m.group(2))

            self.assertEqual(touches.get("landing"), 1)
            self.assertEqual(touches.get("value"), 1)
            self.assertIn("pre-checkout", touches)
            self.assertIn("return", touches)
            total_to_checkout = sum(
                touches.get(step, 0) for step in ("landing", "value", "pricing", "pre-checkout")
            )
            self.assertLessEqual(
                total_to_checkout,
                3,
                msg=f"expected <= 3 touches from landing to pre-checkout, got {total_to_checkout}: {touches}",
            )

    def test_subprocesses_receive_env_timeout_table(self) -> None:
        env = dict(os.environ)
        assert_subprocess_uses_test_timeout(self, lambda: self._run_install_sh(env))
        assert_subprocess_uses_test_timeout(self, lambda: self._run_walk(env))


if __name__ == "__main__":
    unittest.main(verbosity=2)
