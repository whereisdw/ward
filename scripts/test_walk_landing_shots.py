#!/usr/bin/env python3
"""Offline tests for landing multi-viewport screenshots (1280x900, 1280x2200, 390x844) in scripts/walk."""
import json
import os
import pathlib
import re
import stat
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

SCRIPTS_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from walk_test_helpers import (
    WALK_SCRIPT,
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


def _make_exec(path: pathlib.Path, content: str) -> pathlib.Path:
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def _fake_png(width: int, height: int) -> bytes:
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", len(ihdr)) + b"IHDR" + ihdr + b"\x00\x00\x00\x00" + b"\x00\x00\x00\x00IEND\xaeB`\x82"


MOCK_CDP_CHROME_TEMPLATE = r"""
import base64, json, os, pathlib, sys
args = sys.argv[1:]
cli_log = pathlib.Path({cli_log!r})
cdp_log = pathlib.Path({cdp_log!r})
mode = {mode!r}
if "--remote-debugging-pipe" not in args:
    win = None
    shot = None
    for a in args:
        if a.startswith("--window-size="):
            win = a.split("=", 1)[1]
        elif a.startswith("--screenshot="):
            shot = pathlib.Path(a.split("=", 1)[1])
    if shot is None:
        sys.exit(2)
    shot.write_bytes({valid_png!r})
    with cli_log.open("a", encoding="utf-8") as f:
        f.write(json.dumps({{"window_size": win, "name": shot.name}}) + "\n")
    sys.exit(0)

with cli_log.open("a", encoding="utf-8") as f:
    f.write(json.dumps({{"cdp_args": args}}) + "\n")

if mode == "crash":
    sys.stderr.write("cdp chrome boom\n")
    sys.exit(2)

def send(obj):
    os.write(4, json.dumps(obj, separators=(",", ":")).encode("utf-8") + b"\x00")

buf = bytearray()
while True:
    chunk = os.read(3, 65536)
    if not chunk:
        break
    buf.extend(chunk)
    while b"\x00" in buf:
        idx = buf.index(0)
        raw = bytes(buf[:idx])
        del buf[:idx + 1]
        if not raw:
            continue
        msg = json.loads(raw.decode("utf-8"))
        with cdp_log.open("a", encoding="utf-8") as f:
            f.write(json.dumps(msg) + "\n")
        mid = msg["id"]
        method = msg["method"]
        sid = msg.get("sessionId")
        if method == "Target.createTarget":
            send({{"id": mid, "result": {{"targetId": "t-1"}}}})
        elif method == "Target.attachToTarget":
            send({{"id": mid, "result": {{"sessionId": "s-1"}}}})
        elif method == "Page.enable":
            send({{"id": mid, "sessionId": sid, "result": {{}}}})
        elif method == "Emulation.setDeviceMetricsOverride":
            if mode == "cdp_error":
                send({{"id": mid, "sessionId": sid, "error": {{"code": -32000, "message": "emulation rejected"}}}})
                sys.exit(0)
            send({{"id": mid, "sessionId": sid, "result": {{}}}})
        elif method == "Page.navigate":
            send({{"id": mid, "sessionId": sid, "result": {{"frameId": "f-1"}}}})
            send({{"method": "Page.loadEventFired", "sessionId": sid, "params": {{"timestamp": 1.0}}}})
        elif method == "Page.captureScreenshot":
            if mode == "empty":
                data = ""
            elif mode == "non_png":
                data = base64.b64encode(b"not-a-png").decode("ascii")
            else:
                data = base64.b64encode({mobile_png!r}).decode("ascii")
            send({{"id": mid, "sessionId": sid, "result": {{"data": data}}}})
        elif method == "Browser.close":
            send({{"id": mid, "result": {{}}}})
            sys.exit(0)
"""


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
            timeout=test_timeout(),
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

    def _run_landing_with_chrome_mock(
        self, tmp: pathlib.Path, mode: str = "ok"
    ) -> tuple[subprocess.CompletedProcess[str], pathlib.Path, pathlib.Path, pathlib.Path, str]:
        landing_page = tmp / "landing.html"
        landing_page.write_text(LANDING_HTML, encoding="utf-8")
        shot_dir = tmp / "shots"
        cli_log = tmp / "cli.jsonl"
        cdp_log = tmp / "cdp.jsonl"
        body = MOCK_CDP_CHROME_TEMPLATE.format(
            cli_log=str(cli_log),
            cdp_log=str(cdp_log),
            mode=mode,
            valid_png=VALID_PNG,
            mobile_png=_fake_png(390, 844),
        )
        browser = _make_exec(tmp / "mock-chrome.py", f"#!{sys.executable}\n{body}\n")

        env = dict(os.environ)
        env["WARD_WALK_REPO_URL"] = landing_page.as_uri()
        env["WARD_WALK_BROWSER"] = str(browser)
        env["WARD_WALK_SHOT_DIR"] = str(shot_dir)
        env["WARD_WALK_ALLOW_LOCAL_URLS"] = "1"
        env["WARD_WALK_LANDING_ONLY"] = "1"
        env["WARD_WALK_CDP_MOBILE"] = "1"

        res = subprocess.run(
            [sys.executable, str(WALK_SCRIPT)],
            env=env,
            capture_output=True,
            text=True,
            timeout=test_timeout(),
        )
        return res, shot_dir, cli_log, cdp_log, landing_page.as_uri()

    def test_landing_mobile_uses_cdp_emulation_for_chrome_browsers(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-landing-cdp-") as td:
            tmp = pathlib.Path(td)
            res, shot_dir, cli_log, cdp_log, landing_url = self._run_landing_with_chrome_mock(tmp, mode="ok")
            self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout!r} stderr={res.stderr!r}")
            line = res.stdout.strip()
            self.assertRegex(line, r"^OK\tlanding\t\d+ms\ttouches=1\t")

            m_mobile = re.search(r"(?<![a-z_])mobile_shot=([^\s,)]+)", line)
            self.assertIsNotNone(m_mobile, msg=f"missing mobile_shot: {line!r}")
            mobile_path = pathlib.Path(m_mobile.group(1))
            self.assertEqual(mobile_path.parent.resolve(), shot_dir.resolve())
            data = mobile_path.read_bytes()
            self.assertTrue(data.startswith(b"\x89PNG\r\n\x1a\n"))
            w, h = struct.unpack(">II", data[16:24])
            self.assertEqual((w, h), (390, 844))

            cli_entries = [
                json.loads(row) for row in cli_log.read_text(encoding="utf-8").splitlines() if row.strip()
            ]
            desktop_windows = [e["window_size"] for e in cli_entries if "window_size" in e]
            self.assertEqual(desktop_windows, ["1280,900", "1280,2200"])
            cdp_launches = [e["cdp_args"] for e in cli_entries if "cdp_args" in e]
            self.assertEqual(len(cdp_launches), 1)
            cdp_args = cdp_launches[0]
            self.assertIn("--remote-debugging-pipe", cdp_args)
            self.assertIn("--window-size=500,844", cdp_args)
            self.assertFalse(any(a.startswith("--screenshot=") for a in cdp_args))

            cdp_msgs = [
                json.loads(row) for row in cdp_log.read_text(encoding="utf-8").splitlines() if row.strip()
            ]
            methods = [m["method"] for m in cdp_msgs]
            self.assertIn("Emulation.setDeviceMetricsOverride", methods)
            self.assertIn("Page.navigate", methods)
            self.assertIn("Page.captureScreenshot", methods)
            self.assertLess(
                methods.index("Emulation.setDeviceMetricsOverride"),
                methods.index("Page.navigate"),
                msg=f"emulation must be set before navigation: {methods}",
            )
            emul_msg = next(m for m in cdp_msgs if m["method"] == "Emulation.setDeviceMetricsOverride")
            self.assertEqual(
                emul_msg["params"],
                {"width": 390, "height": 844, "deviceScaleFactor": 1, "mobile": True},
            )
            nav_msg = next(m for m in cdp_msgs if m["method"] == "Page.navigate")
            self.assertEqual(nav_msg["params"], {"url": landing_url})

    def test_landing_mobile_cdp_failure_modes(self) -> None:
        cases = (
            ("cdp_error", "emulation rejected"),
            ("empty", "empty"),
            ("non_png", "png"),
            ("crash", "cdp chrome boom"),
        )
        for mode, expected in cases:
            with self.subTest(mode=mode):
                with tempfile.TemporaryDirectory(prefix=f"ward-test-cdp-fail-{mode}-") as td:
                    res, _, _, _, _ = self._run_landing_with_chrome_mock(pathlib.Path(td), mode=mode)
                    self.assertNotEqual(res.returncode, 0, msg=f"stdout={res.stdout!r}")
                    self.assertRegex(res.stdout, r"^FAIL\tlanding\t\d+ms\ttouches=1\t")
                    self.assertIn(expected, res.stdout.lower())

    def test_use_cdp_for_viewport_decision_table(self) -> None:
        mod = load_walk_module()
        cases = (
            ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", 390, None, True),
            ("/Applications/Chromium.app/Contents/MacOS/Chromium", 390, None, True),
            ("/Applications/Brave Browser.app/Contents/MacOS/Brave Browser", 390, None, True),
            ("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge", 390, None, True),
            ("/usr/bin/google-chrome", 390, None, True),
            ("/usr/bin/google-chrome-stable", 390, None, True),
            ("/usr/bin/chromium", 390, None, True),
            ("/usr/bin/chromium-browser", 390, None, True),
            ("/usr/bin/brave-browser", 390, None, True),
            ("/usr/bin/microsoft-edge", 390, None, True),
            ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", 500, None, False),
            ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", 1280, None, False),
            ("/tmp/fake-chrome", 390, None, False),
            ("/tmp/mock-chrome.py", 390, None, False),
            ("/tmp/stub-chromium.sh", 390, None, False),
            ("/tmp/test-brave", 390, None, False),
            ("/tmp/my-edge-mock.py", 390, None, False),
            ("/tmp/fake-google-chrome", 390, None, False),
            ("/tmp/mock-browser.py", 390, None, False),
            ("/tmp/mock-browser.py", 390, "1", True),
            ("/tmp/mock-browser.py", 1280, "1", False),
            ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", 390, "0", False),
        )
        old = os.environ.get("WARD_WALK_CDP_MOBILE")
        try:
            for browser, width, override, expected in cases:
                with self.subTest(browser=browser, width=width, override=override):
                    if override is None:
                        os.environ.pop("WARD_WALK_CDP_MOBILE", None)
                    else:
                        os.environ["WARD_WALK_CDP_MOBILE"] = override
                    self.assertEqual(mod._use_cdp_for_viewport(browser, width), expected)
        finally:
            if old is None:
                os.environ.pop("WARD_WALK_CDP_MOBILE", None)
            else:
                os.environ["WARD_WALK_CDP_MOBILE"] = old

    def test_landing_cli_only_lookalike_mocks_do_not_trigger_cdp(self) -> None:
        lookalike_names = (
            "fake-chrome",
            "mock-chrome.py",
            "stub-chromium.sh",
            "test-brave",
            "my-edge-mock.py",
            "fake-google-chrome",
        )
        for mock_name in lookalike_names:
            with self.subTest(mock_name=mock_name):
                with tempfile.TemporaryDirectory(prefix="ward-test-lookalike-") as td:
                    tmp = pathlib.Path(td)
                    landing_page = tmp / "landing.html"
                    landing_page.write_text(LANDING_HTML, encoding="utf-8")
                    shot_dir = tmp / "shots"
                    browser = _make_exec(
                        tmp / mock_name,
                        f"#!{sys.executable}\n"
                        "import pathlib, sys\n"
                        "for a in sys.argv[1:]:\n"
                        "    if a.startswith('--screenshot='):\n"
                        f"        pathlib.Path(a.split('=', 1)[1]).write_bytes({VALID_PNG!r})\n",
                    )
                    env = dict(os.environ)
                    env["WARD_WALK_REPO_URL"] = landing_page.as_uri()
                    env["WARD_WALK_BROWSER"] = str(browser)
                    env["WARD_WALK_SHOT_DIR"] = str(shot_dir)
                    env["WARD_WALK_ALLOW_LOCAL_URLS"] = "1"
                    env["WARD_WALK_LANDING_ONLY"] = "1"
                    env.pop("WARD_WALK_CDP_MOBILE", None)

                    res = subprocess.run(
                        [sys.executable, str(WALK_SCRIPT)],
                        env=env,
                        capture_output=True,
                        text=True,
                        timeout=test_timeout(),
                    )
                    self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout!r} stderr={res.stderr!r}")
                    self.assertRegex(res.stdout, r"^OK\tlanding\t\d+ms\ttouches=1\t")

    def test_spawn_cdp_process_fd34_pipe_communication_when_parent_fds_3_4_closed(self) -> None:
        harness = f"""
import errno, importlib.machinery, importlib.util, os, sys

loader = importlib.machinery.SourceFileLoader("ward_walk_fd34_test", {str(WALK_SCRIPT)!r})
spec = importlib.util.spec_from_loader(loader.name, loader)
mod = importlib.util.module_from_spec(spec)
loader.exec_module(mod)

def close_if_open(fd):
    try:
        os.close(fd)
    except OSError as exc:
        if exc.errno != errno.EBADF:
            raise

def assert_closed(fd):
    try:
        os.fstat(fd)
    except OSError as exc:
        assert exc.errno == errno.EBADF, f"expected EBADF for fd {{fd}}, got {{exc}}"
    else:
        raise AssertionError(f"expected fd {{fd}} to be closed in parent")

child_cmd = [
    sys.executable,
    "-c",
    "import os; data = os.read(3, 64); os.write(4, b'ack:' + data)",
]

def run_exchange(p2c_r, p2c_w, c2p_r, c2p_w, payload):
    proc = mod._spawn_cdp_process(child_cmd, p2c_r, p2c_w, c2p_r, c2p_w)
    os.close(p2c_r)
    os.close(c2p_w)
    os.write(p2c_w, payload)
    os.close(p2c_w)
    reply = os.read(c2p_r, 64)
    os.close(c2p_r)
    err = proc.stderr.read() if proc.stderr is not None else b""
    if proc.stderr is not None:
        proc.stderr.close()
    rc = proc.wait(timeout={wait_timeout()!r})
    assert rc == 0, f"child exited {{rc}}: {{err!r}}"
    assert reply == b"ack:" + payload, f"unexpected reply {{reply!r}} for {{payload!r}}"

# Case 1: parent fd 3 and 4 explicitly closed while pipe fds are >= 5
close_if_open(3)
close_if_open(4)
d1, d2 = os.pipe()
assert (d1, d2) == (3, 4), f"expected dummy fds (3, 4), got {{(d1, d2)}}"
p2c_r, p2c_w = os.pipe()
c2p_r, c2p_w = os.pipe()
os.close(d1)
os.close(d2)
assert_closed(3)
assert_closed(4)
assert min(p2c_r, p2c_w, c2p_r, c2p_w) >= 5
run_exchange(p2c_r, p2c_w, c2p_r, c2p_w, b"closed-34")

# Case 2: swap case (c2p_w == 3, p2c_r == 4)
close_if_open(3)
close_if_open(4)
c2p_r_raw, c2p_w_raw = os.pipe()
p2c_r_raw, p2c_w_raw = os.pipe()
c2p_r_hi = os.dup(c2p_r_raw)
os.close(c2p_r_raw)
c2p_w_3 = os.dup(c2p_w_raw)
os.close(c2p_w_raw)
p2c_r_4 = os.dup(p2c_r_raw)
os.close(p2c_r_raw)
assert (c2p_w_3, p2c_r_4) == (3, 4), (c2p_w_3, p2c_r_4)
run_exchange(p2c_r_4, p2c_w_raw, c2p_r_hi, c2p_w_3, b"swap-34")

# Case 3: already in place (p2c_r == 3, c2p_w == 4)
close_if_open(3)
close_if_open(4)
p2c_r_3, p2c_w_raw = os.pipe()
c2p_r_raw, c2p_w_raw = os.pipe()
p2c_w_hi = os.dup(p2c_w_raw)
os.close(p2c_w_raw)
c2p_w_4 = os.dup(c2p_w_raw)
os.close(c2p_w_raw)
assert (p2c_r_3, c2p_w_4) == (3, 4), (p2c_r_3, c2p_w_4)
run_exchange(p2c_r_3, p2c_w_hi, c2p_r_raw, c2p_w_4, b"inplace-34")

print("FD34_OK")
"""
        res = subprocess.run(
            [sys.executable, "-c", harness],
            capture_output=True,
            text=True,
            timeout=test_timeout(),
        )
        self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout!r} stderr={res.stderr!r}")
        self.assertIn("FD34_OK", res.stdout)

    def test_capture_screenshot_cdp_succeeds_when_parent_fds_3_4_closed(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-cdp-closed34-") as td:
            tmp = pathlib.Path(td)
            landing_page = tmp / "landing.html"
            landing_page.write_text(LANDING_HTML, encoding="utf-8")
            cli_log = tmp / "cli.jsonl"
            cdp_log = tmp / "cdp.jsonl"
            shot_path = tmp / "mobile.png"
            body = MOCK_CDP_CHROME_TEMPLATE.format(
                cli_log=str(cli_log),
                cdp_log=str(cdp_log),
                mode="ok",
                valid_png=VALID_PNG,
                mobile_png=_fake_png(390, 844),
            )
            browser = _make_exec(tmp / "mock-chrome.py", f"#!{sys.executable}\n{body}\n")
            harness = f"""
import errno, importlib.machinery, importlib.util, os, pathlib

for fd in (3, 4):
    try:
        os.close(fd)
    except OSError as exc:
        if exc.errno != errno.EBADF:
            raise
for fd in (3, 4):
    try:
        os.fstat(fd)
    except OSError as exc:
        assert exc.errno == errno.EBADF, f"expected EBADF for fd {{fd}}, got {{exc}}"
    else:
        raise AssertionError(f"expected fd {{fd}} to be closed in parent")

loader = importlib.machinery.SourceFileLoader("ward_walk_cdp_closed34", {str(WALK_SCRIPT)!r})
spec = importlib.util.spec_from_loader(loader.name, loader)
mod = importlib.util.module_from_spec(spec)
loader.exec_module(mod)

out = mod._capture_screenshot_cdp(
    {str(browser)!r},
    {landing_page.as_uri()!r},
    pathlib.Path({str(shot_path)!r}),
    390,
    844,
    {wait_timeout()!r},
)
print(out)
"""
            res = subprocess.run(
                [sys.executable, "-c", harness],
                capture_output=True,
                text=True,
                timeout=test_timeout(),
            )
            self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout!r} stderr={res.stderr!r}")
            self.assertTrue(shot_path.is_file(), msg=f"missing screenshot: {shot_path}")
            data = shot_path.read_bytes()
            self.assertTrue(data.startswith(b"\x89PNG\r\n\x1a\n"))
            w, h = struct.unpack(">II", data[16:24])
            self.assertEqual((w, h), (390, 844))

    def test_landing_subprocess_receives_env_timeout_table(self) -> None:
        """Verify landing helpers forward WARD_WALK_TEST_TIMEOUT and WARD_WALK_WAIT_TIMEOUT into subprocess calls."""
        test_cases = (
            (None, 60.0),
            ("", 60.0),
            ("   ", 60.0),
            ("0", 60.0),
            ("-1", 60.0),
            ("-10.5", 60.0),
            ("not-a-number", 60.0),
            ("nan", 60.0),
            ("inf", 60.0),
            ("-inf", 60.0),
            ("0.5", 0.5),
            (" 45 ", 45.0),
            ("90.5", 90.5),
        )
        old_test = os.environ.get("WARD_WALK_TEST_TIMEOUT")
        old_wait = os.environ.get("WARD_WALK_WAIT_TIMEOUT")
        try:
            with tempfile.TemporaryDirectory(prefix="ward-test-landing-to-") as td:
                tmp = pathlib.Path(td)
                for raw, expected in test_cases:
                    if raw is None:
                        os.environ.pop("WARD_WALK_TEST_TIMEOUT", None)
                    else:
                        os.environ["WARD_WALK_TEST_TIMEOUT"] = raw
                    for runner_name, invoke in (
                        ("_run_landing", lambda: self._run_landing(tmp, "pass")),
                        ("_run_landing_with_chrome_mock", lambda: self._run_landing_with_chrome_mock(tmp, mode="ok")),
                    ):
                        with self.subTest(runner=runner_name, raw=raw):
                            fake_proc = subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")
                            with mock.patch.object(subprocess, "run", return_value=fake_proc) as mocked_run:
                                invoke()
                            self.assertEqual(mocked_run.call_count, 1)
                            self.assertEqual(mocked_run.call_args.kwargs.get("timeout"), expected)

            os.environ.pop("WARD_WALK_TEST_TIMEOUT", None)
            wait_cases = (
                (None, 30.0),
                ("", 30.0),
                ("0", 30.0),
                ("-5", 30.0),
                ("not-a-number", 30.0),
                ("45", 45.0),
            )
            for raw, expected_wait in wait_cases:
                with self.subTest(harness="fd34_wait", raw=raw):
                    if raw is None:
                        os.environ.pop("WARD_WALK_WAIT_TIMEOUT", None)
                    else:
                        os.environ["WARD_WALK_WAIT_TIMEOUT"] = raw
                    fake_proc = subprocess.CompletedProcess(args=[], returncode=0, stdout="FD34_OK\n", stderr="")
                    with mock.patch.object(subprocess, "run", return_value=fake_proc) as mocked_run:
                        self.test_spawn_cdp_process_fd34_pipe_communication_when_parent_fds_3_4_closed()
                    self.assertEqual(mocked_run.call_count, 1)
                    self.assertEqual(mocked_run.call_args.kwargs.get("timeout"), 60.0)
                    harness_src = mocked_run.call_args.args[0][2]
                    self.assertIn(f"proc.wait(timeout={expected_wait!r})", harness_src)
        finally:
            if old_test is None:
                os.environ.pop("WARD_WALK_TEST_TIMEOUT", None)
            else:
                os.environ["WARD_WALK_TEST_TIMEOUT"] = old_test
            if old_wait is None:
                os.environ.pop("WARD_WALK_WAIT_TIMEOUT", None)
            else:
                os.environ["WARD_WALK_WAIT_TIMEOUT"] = old_wait


if __name__ == "__main__":
    unittest.main(verbosity=2)
