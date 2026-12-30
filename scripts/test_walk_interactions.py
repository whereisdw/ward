#!/usr/bin/env python3
"""Offline tests for scripts/walk CDP Copy (#copy-btn) and Buy button interactions."""
import base64
import http.server
import json
import os
import pathlib
import re
import stat
import subprocess
import sys
import tempfile
import threading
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

HTTP_SCHEME = "http" + "://"
LOOPBACK_HOST = "127.0.0.1"
VALID_PNG = (
    b"\x89PNG\r\n\x1a\n"
    b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
    b"\x00\x00\x00\x00IEND\xaeB`\x82"
)
VALID_PNG_B64 = base64.b64encode(VALID_PNG).decode("ascii")

LANDING_OK_HTML = (
    "<!doctype html><html><head><title>ward</title></head><body>"
    "<h1>ward</h1>"
    "<p>See what your AI coding agents already did on your Mac.</p>"
    "<code id='install-cmd'>brew install whereisdw/ward/ward\nward audit</code>"
    "<button type='button' id='copy-btn' data-copy-target='install-cmd'>Copy</button>"
    "</body></html>"
)
LANDING_BROKEN_COPY_HTML = (
    "<!doctype html><html><head><title>ward</title></head><body>"
    "<h1>ward</h1>"
    "<p>See what your AI coding agents already did on your Mac.</p>"
    "<code id='install-cmd'>brew install whereisdw/ward/ward\nward audit</code>"
    "<button type='button' id='copy-btn' data-broken-copy='1'>Copy</button>"
    "</body></html>"
)
BUY_MODAL_HTML = (
    "<!doctype html><html><head><title>Buy Lidnight Pro</title></head><body>"
    "<h1>Buy Lidnight Pro</h1>"
    "<p>One-time purchase: $9.99</p>"
    "<p>Pay with Card or Apple Pay</p>"
    "<button type='button' id='buy-btn' data-checkout-mode='modal'>Buy Lidnight Pro</button>"
    "</body></html>"
)
BUY_REDIRECT_HTML = (
    "<!doctype html><html><head><title>Buy Lidnight Pro</title></head><body>"
    "<h1>Buy Lidnight Pro</h1>"
    "<p>One-time purchase: $9.99</p>"
    "<p>Pay with Card or Apple Pay</p>"
    "<a id='buy-btn' href='/checkout' data-checkout-mode='redirect'>Buy Lidnight Pro</a>"
    "</body></html>"
)
BUY_BROKEN_HTML = (
    "<!doctype html><html><head><title>Buy Lidnight Pro</title></head><body>"
    "<h1>Buy Lidnight Pro</h1>"
    "<p>One-time purchase: $9.99</p>"
    "<p>Pay with Card or Apple Pay</p>"
    "<button type='button' id='buy-btn' data-broken-buy='1'>Buy Lidnight Pro</button>"
    "</body></html>"
)
CHECKOUT_DEST_HTML = (
    "<!doctype html><html><head><title>Checkout — Lidnight Pro</title></head><body>"
    "<h1>Complete your purchase</h1>"
    "<p>Lidnight Pro · $9.99</p>"
    "<p>Pay with Card or Apple Pay</p>"
    "<form><input type='email' name='email'><input name='card' placeholder='Card number'></form>"
    "</body></html>"
)
BUY_DELAYED_REDIRECT_HTML = (
    "<!doctype html><html><head><title>Buy Lidnight Pro</title></head><body>"
    "<h1>Buy Lidnight Pro</h1>"
    "<p>One-time purchase: $9.99</p>"
    "<p>Pay with Card or Apple Pay</p>"
    "<a id='buy-btn' href='/checkout-delayed' data-checkout-mode='redirect'>Buy Lidnight Pro</a>"
    "</body></html>"
)
CHECKOUT_DELAYED_HTML = (
    "<!doctype html><html><head><title>Checkout — Lidnight Pro</title></head>"
    "<body data-skeleton-polls='3'>"
    "<h1>Complete your purchase</h1>"
    "<p>Lidnight Pro · $9.99</p>"
    "<p>Pay with Card or Apple Pay</p>"
    "<form><input type='email' name='email'><input name='card' placeholder='Card number'></form>"
    "</body></html>"
)
BUY_SKELETON_REDIRECT_HTML = (
    "<!doctype html><html><head><title>Buy Lidnight Pro</title></head><body>"
    "<h1>Buy Lidnight Pro</h1>"
    "<p>One-time purchase: $9.99</p>"
    "<p>Pay with Card or Apple Pay</p>"
    "<a id='buy-btn' href='/checkout-skeleton' data-checkout-mode='redirect'>Buy Lidnight Pro</a>"
    "</body></html>"
)
CHECKOUT_SKELETON_HTML = (
    "<!doctype html><html><head><title>Checkout — Lidnight Pro</title></head>"
    "<body data-stay-skeleton='1'>"
    "<h1>Loading checkout...</h1>"
    "<div class='skeleton'></div>"
    "</body></html>"
)
BUY_DELAYED_MODAL_HTML = (
    "<!doctype html><html><head><title>Buy Lidnight Pro</title></head><body>"
    "<h1>Buy Lidnight Pro</h1>"
    "<p>One-time purchase: $9.99</p>"
    "<p>Pay with Card or Apple Pay</p>"
    "<button type='button' id='buy-btn' data-checkout-mode='modal' data-modal-skeleton-polls='3'>Buy Lidnight Pro</button>"
    "</body></html>"
)
BUY_FEEDBACK_DELAYED_INPUTS_HTML = (
    "<!doctype html><html><head><title>Buy Lidnight Pro</title></head><body>"
    "<h1>Buy Lidnight Pro</h1>"
    "<p>One-time purchase: $9.99</p>"
    "<p>Pay with Card or Apple Pay</p>"
    "<a id='buy-btn' href='/checkout-delayed-inputs' data-checkout-mode='redirect' data-buy-feedback='1' data-buy-react-ms='18'>Buy Lidnight Pro</a>"
    "</body></html>"
)
CHECKOUT_DELAYED_INPUTS_HTML = (
    "<!doctype html><html><head><title>Checkout — Lidnight Pro</title></head>"
    "<body data-input-polls='3'>"
    "<h1>Complete your purchase</h1>"
    "<p>Lidnight Pro · $9.99</p>"
    "<p>Pay with Card or Apple Pay</p>"
    "<form><input type='email' name='email'><input name='card' placeholder='Card number'></form>"
    "</body></html>"
)
BUY_NO_INPUTS_REDIRECT_HTML = (
    "<!doctype html><html><head><title>Buy Lidnight Pro</title></head><body>"
    "<h1>Buy Lidnight Pro</h1>"
    "<p>One-time purchase: $9.99</p>"
    "<p>Pay with Card or Apple Pay</p>"
    "<a id='buy-btn' href='/checkout-no-inputs' data-checkout-mode='redirect' data-buy-feedback='1' data-buy-react-ms='12'>Buy Lidnight Pro</a>"
    "</body></html>"
)
CHECKOUT_NO_INPUTS_HTML = (
    "<!doctype html><html><head><title>Checkout — Lidnight Pro</title></head>"
    "<body data-no-inputs='1'>"
    "<h1>Complete your purchase</h1>"
    "<p>Lidnight Pro · $9.99</p>"
    "<p>Pay with Card or Apple Pay</p>"
    "<div class='skeleton-inputs'></div>"
    "</body></html>"
)
BUY_SLOW_NO_FEEDBACK_HTML = (
    "<!doctype html><html><head><title>Buy Lidnight Pro</title></head><body>"
    "<h1>Buy Lidnight Pro</h1>"
    "<p>One-time purchase: $9.99</p>"
    "<p>Pay with Card or Apple Pay</p>"
    "<a id='buy-btn' href='/checkout' data-checkout-mode='redirect' data-buy-react-ms='180'>Buy Lidnight Pro</a>"
    "</body></html>"
)


class _LocalWalkServer:
    def __init__(self, routes: dict[str, str]) -> None:
        self._routes = dict(routes)
        self._server: http.server.ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    def __enter__(self) -> "_LocalWalkServer":
        routes = self._routes

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                path = self.path.split("?", 1)[0]
                body = routes.get(path)
                if body is None:
                    self.send_response(404)
                    self.end_headers()
                    self.wfile.write(b"not found")
                    return
                encoded = body.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(encoded)))
                self.end_headers()
                self.wfile.write(encoded)

            def log_message(self, format: str, *args: object) -> None:  # noqa: A002
                return

        self._server = http.server.ThreadingHTTPServer((LOOPBACK_HOST, 0), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    @property
    def base_url(self) -> str:
        assert self._server is not None
        host, port = self._server.server_address[:2]
        return f"{HTTP_SCHEME}{host}:{port}"

    def __exit__(self, *exc: object) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=5)


def _make_exec(path: pathlib.Path, content: str) -> pathlib.Path:
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def _make_fake_ward(tmp: pathlib.Path, buy_url: str) -> pathlib.Path:
    return _make_exec(
        tmp / "fake-ward.py",
        f"""#!{sys.executable}
import json, os, pathlib, sys
args = sys.argv[1:]
if "--version" in args:
    print("ward 0.1.70-test")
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
        iso = "2026-12-30T01:00:00Z" if prev is None else "2026-12-30T01:00:05Z"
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
    files = [p for rel in (".claude/projects", ".codex/sessions") if (home / rel).is_dir() for p in (home / rel).rglob("*.jsonl")]
    if not files:
        print("no Claude Code or Codex sessions found")
        sys.exit(0)
    malformed = 0
    valid = 0
    for p in files:
        for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
            if not line.strip():
                continue
            try:
                json.loads(line)
                valid += 1
            except Exception:
                malformed += 1
    if malformed and not valid:
        print("ward audit · last 7 days · no Claude Code or Codex sessions found")
        print(f"Note: skipped {{malformed}} malformed JSONL line while reading session logs.")
        sys.exit(0)
    print("ward audit · last 7 days · 1 sessions · 2 agent actions")
    print("Read-only. Nothing left this Mac.")
    print("  x 1 agent actions that named a secret file")
    print("  ! 1 destructive commands")
    print("Overnight MacBook runs? {buy_url}")
""",
    )


def _make_mock_cdp_interaction_browser(
    tmp: pathlib.Path,
    *,
    trace_path: pathlib.Path | None = None,
) -> pathlib.Path:
    trace_literal = repr(str(trace_path)) if trace_path is not None else "None"
    return _make_exec(
        tmp / "mock-cdp-interactions.py",
        f"""#!{sys.executable}
import json, os, pathlib, re, sys, urllib.parse, urllib.request

TRACE_PATH = {trace_literal}
def log_trace(event):
    if TRACE_PATH:
        with open(TRACE_PATH, "a", encoding="utf-8") as f:
            f.write(event + "\\n")

args = sys.argv[1:]
if "--remote-debugging-pipe" not in args:
    for a in args:
        if a.startswith("--screenshot="):
            pathlib.Path(a.split("=", 1)[1]).write_bytes({VALID_PNG!r})
    sys.exit(0)

def send(obj):
    os.write(4, json.dumps(obj, separators=(",", ":")).encode("utf-8") + b"\\x00")

current_url = "about:blank"
current_html = ""
checkout_polls = 0
skeleton_polls_needed = 0
input_polls_needed = 0
modal_open = False
buf = bytearray()

while True:
    chunk = os.read(3, 65536)
    if not chunk:
        break
    buf.extend(chunk)
    while b"\\x00" in buf:
        idx = buf.index(0)
        raw = bytes(buf[:idx])
        del buf[:idx + 1]
        if not raw:
            continue
        msg = json.loads(raw.decode("utf-8"))
        mid = msg["id"]
        method = msg["method"]
        sid = msg.get("sessionId")
        params = msg.get("params") or {{}}

        if method == "Target.createTarget":
            send({{"id": mid, "result": {{"targetId": "t-1"}}}})
        elif method == "Target.attachToTarget":
            send({{"id": mid, "result": {{"sessionId": "s-1"}}}})
        elif method in ("Page.enable", "Emulation.setDeviceMetricsOverride", "Browser.grantPermissions"):
            send({{"id": mid, "sessionId": sid, "result": {{}}}})
        elif method == "Page.navigate":
            current_url = params.get("url") or ""
            checkout_polls = 0
            skeleton_polls_needed = 0
            input_polls_needed = 0
            modal_open = False
            try:
                with urllib.request.urlopen(current_url, timeout=5) as resp:
                    current_html = resp.read().decode("utf-8", errors="replace")
            except Exception:
                current_html = ""
            send({{"id": mid, "sessionId": sid, "result": {{"frameId": "f-1"}}}})
            send({{"method": "Page.loadEventFired", "sessionId": sid, "params": {{"timestamp": 1.0}}}})
        elif method == "Runtime.evaluate":
            expr = params.get("expression") or ""
            if "copy-btn" in expr:
                if "data-broken-copy" in current_html:
                    val = {{"ok": False, "before": "Copy", "after": "Copy", "react_ms": 42, "error": "#copy-btn did not change state after click"}}
                elif "id='copy-btn'" in current_html or 'id="copy-btn"' in current_html:
                    val = {{"ok": True, "before": "Copy", "after": "Copied", "react_ms": 14}}
                else:
                    val = {{"ok": False, "error": "missing #copy-btn element"}}
                send({{"id": mid, "sessionId": sid, "result": {{"result": {{"type": "object", "value": val}}}}}})
            elif "WARD_BUY_CLICK" in expr:
                if "data-broken-buy" in current_html:
                    val = {{"ok": False, "button": "Buy Lidnight Pro", "react_ms": 45, "error": "Buy button click produced no checkout transition"}}
                    send({{"id": mid, "sessionId": sid, "result": {{"result": {{"type": "object", "value": val}}}}}})
                elif "data-checkout-mode='redirect'" in current_html:
                    react_m = re.search(r"data-buy-react-ms='(\\d+)'", current_html)
                    has_feedback = "data-buy-feedback='1'" in current_html
                    href_m = re.search(r"id='buy-btn'[^>]*href='([^']+)'", current_html)
                    dest_path = href_m.group(1) if href_m else "/checkout"
                    dest_url = urllib.parse.urljoin(current_url, dest_path)
                    current_url = dest_url
                    checkout_polls = 0
                    modal_open = False
                    try:
                        with urllib.request.urlopen(current_url, timeout=5) as resp:
                            current_html = resp.read().decode("utf-8", errors="replace")
                    except Exception:
                        current_html = ""
                    polls_m = re.search(r"data-skeleton-polls='(\\d+)'", current_html)
                    skeleton_polls_needed = int(polls_m.group(1)) if polls_m else 0
                    in_polls_m = re.search(r"data-input-polls='(\\d+)'", current_html)
                    input_polls_needed = int(in_polls_m.group(1)) if in_polls_m else 0
                    if has_feedback or react_m:
                        react_val = int(react_m.group(1)) if react_m else 15
                        val = {{
                            "ok": True,
                            "button": "Buy Lidnight Pro",
                            "mode": "feedback" if has_feedback else "redirect",
                            "feedback_changed": has_feedback,
                            "feedback_after": "Redirecting..." if has_feedback else "Buy Lidnight Pro",
                            "url": dest_url,
                            "react_ms": react_val,
                        }}
                        send({{"id": mid, "sessionId": sid, "result": {{"result": {{"type": "object", "value": val}}}}}})
                    else:
                        send({{"id": mid, "sessionId": sid, "error": {{"code": -32000, "message": "Execution context was destroyed."}}}})
                        send({{"method": "Page.loadEventFired", "sessionId": sid, "params": {{"timestamp": 2.0}}}})
                elif "data-checkout-mode='modal'" in current_html:
                    checkout_polls = 0
                    modal_open = True
                    polls_m = re.search(r"data-modal-skeleton-polls='(\\d+)'", current_html)
                    skeleton_polls_needed = int(polls_m.group(1)) if polls_m else 0
                    input_polls_needed = 0
                    val = {{"ok": True, "button": "Buy Lidnight Pro", "mode": "modal", "feedback_changed": True, "url": current_url, "react_ms": 19}}
                    send({{"id": mid, "sessionId": sid, "result": {{"result": {{"type": "object", "value": val}}}}}})
                else:
                    val = {{"ok": False, "error": "missing Buy button on pre-checkout page"}}
                    send({{"id": mid, "sessionId": sid, "result": {{"result": {{"type": "object", "value": val}}}}}})
            elif "location.href" in expr and "document.title" in expr:
                checkout_polls += 1
                log_trace(f"poll:{{checkout_polls}}")
                title_m = re.search(r"<title>(.*?)</title>", current_html, re.I | re.S)
                if "data-stay-skeleton='1'" in current_html or (skeleton_polls_needed > 0 and checkout_polls < skeleton_polls_needed):
                    text = "Loading checkout..."
                    payment_inputs = 0
                    payment_iframes = 0
                else:
                    text = " ".join(re.sub(r"<[^>]+>", " ", current_html).split())
                    if "data-no-inputs='1'" in current_html or (input_polls_needed > 0 and checkout_polls < input_polls_needed):
                        payment_inputs = 0
                        payment_iframes = 0
                    else:
                        payment_inputs = 2 if ("<input" in current_html or modal_open) else 0
                        payment_iframes = 1 if "<iframe" in current_html else 0
                val = {{
                    "url": current_url,
                    "title": title_m.group(1) if title_m else "",
                    "text": text,
                    "payment_inputs": payment_inputs,
                    "payment_iframes": payment_iframes,
                    "has_payment_inputs": (payment_inputs > 0 or payment_iframes > 0),
                }}
                send({{"id": mid, "sessionId": sid, "result": {{"result": {{"type": "object", "value": val}}}}}})
            else:
                text = " ".join(re.sub(r"<[^>]+>", " ", current_html).split())
                send({{"id": mid, "sessionId": sid, "result": {{"result": {{"type": "string", "value": text}}}}}})
        elif method == "Page.captureScreenshot":
            log_trace(f"screenshot:polls={{checkout_polls}}")
            send({{"id": mid, "sessionId": sid, "result": {{"data": {VALID_PNG_B64!r}}}}})
        elif method == "Browser.close":
            send({{"id": mid, "result": {{}}}})
            sys.exit(0)
        else:
            send({{"id": mid, "sessionId": sid, "result": {{}}}})
""",
    )


def _extract_step_lines(stdout: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in stdout.strip().splitlines():
        parts = line.split("\t", 4)
        if len(parts) >= 2:
            out[parts[1]] = line
    return out


class WalkInteractionsTests(unittest.TestCase):
    def _run_walk(
        self,
        tmp: pathlib.Path,
        landing_url: str,
        *,
        buy_url: str | None = None,
        landing_only: bool = False,
        extra_env: dict[str, str] | None = None,
        trace_path: pathlib.Path | None = None,
    ) -> tuple[subprocess.CompletedProcess[str], pathlib.Path]:
        shot_dir = tmp / "shots"
        browser = _make_mock_cdp_interaction_browser(tmp, trace_path=trace_path)
        env = dict(os.environ)
        env["WARD_WALK_REPO_URL"] = landing_url
        env["WARD_WALK_BROWSER"] = str(browser)
        env["WARD_WALK_SHOT_DIR"] = str(shot_dir)
        env["WARD_WALK_ALLOW_LOCAL_URLS"] = "1"
        env["WARD_WALK_CDP_DOM"] = "1"
        env["WARD_WALK_CDP_INTERACTIONS"] = "1"
        env["WARD_WALK_SESSION_HOME"] = str(tmp / "no-real-sessions")
        if landing_only:
            env["WARD_WALK_LANDING_ONLY"] = "1"
            env.pop("WARD_BIN", None)
        else:
            assert buy_url is not None
            fake_ward = _make_fake_ward(tmp, buy_url)
            env["WARD_BIN"] = str(fake_ward)
            env.pop("WARD_WALK_LANDING_ONLY", None)
        if extra_env:
            env.update(extra_env)
        res = subprocess.run(
            [sys.executable, str(WALK_SCRIPT)],
            env=env,
            capture_output=True,
            text=True,
            timeout=test_timeout(),
        )
        return res, shot_dir

    def _assert_shot(self, line: str, shot_dir: pathlib.Path, prefix: str) -> pathlib.Path:
        m = re.search(r"(?<![a-z_])shot=([^\s,)]+)", line)
        self.assertIsNotNone(m, msg=f"missing shot=<path> in line: {line!r}")
        assert m is not None
        shot_path = pathlib.Path(m.group(1))
        self.assertEqual(shot_path.parent.resolve(), shot_dir.resolve())
        self.assertTrue(
            shot_path.name.startswith(prefix) and shot_path.name.endswith(".png"),
            msg=f"unexpected screenshot filename: {shot_path.name}",
        )
        self.assertTrue(shot_path.is_file(), msg=f"screenshot missing: {shot_path}")
        self.assertTrue(shot_path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))
        return shot_path

    def test_landing_copy_interaction_succeeds_and_captures_png(self) -> None:
        routes = {"/": LANDING_OK_HTML}
        with _LocalWalkServer(routes) as srv, tempfile.TemporaryDirectory(prefix="ward-int-copy-ok-") as td:
            res, shot_dir = self._run_walk(pathlib.Path(td), f"{srv.base_url}/", landing_only=True)
            self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout!r}\nstderr={res.stderr!r}")
            lines = _extract_step_lines(res.stdout)
            self.assertIn("landing", lines, msg=f"stdout={res.stdout!r}")
            self.assertIn("landing-copy", lines, msg=f"stdout={res.stdout!r}")
            copy_line = lines["landing-copy"]
            self.assertRegex(copy_line, r"^OK\tlanding-copy\t\d+ms\ttouches=1\t")
            self.assertIn("Copy", copy_line)
            self.assertIn("Copied", copy_line)
            self.assertRegex(copy_line, r"react_ms=\d+ms")
            self._assert_shot(copy_line, shot_dir, "landing-copy-")

    def test_landing_copy_interaction_failure_emits_fail_and_exits_1(self) -> None:
        routes = {"/broken-copy": LANDING_BROKEN_COPY_HTML}
        with _LocalWalkServer(routes) as srv, tempfile.TemporaryDirectory(prefix="ward-int-copy-fail-") as td:
            res, _ = self._run_walk(pathlib.Path(td), f"{srv.base_url}/broken-copy", landing_only=True)
            self.assertEqual(res.returncode, 1, msg=f"stdout={res.stdout!r}\nstderr={res.stderr!r}")
            lines = _extract_step_lines(res.stdout)
            self.assertIn("landing-copy", lines, msg=f"stdout={res.stdout!r}")
            self.assertTrue(lines["landing-copy"].startswith("FAIL\tlanding-copy\t"), msg=lines["landing-copy"])
            self.assertIn("#copy-btn", lines["landing-copy"])

    def test_pre_checkout_buy_interaction_modal_and_redirect_succeed_and_save_png(self) -> None:
        routes = {
            "/": LANDING_OK_HTML,
            "/en/buy/": BUY_MODAL_HTML,
            "/en/buy-redirect/": BUY_REDIRECT_HTML,
            "/checkout": CHECKOUT_DEST_HTML,
        }
        cases = (
            ("modal", "/en/buy/?from=ward-audit", "modal"),
            ("redirect", "/en/buy-redirect/?from=ward-audit", "redirect"),
        )
        with _LocalWalkServer(routes) as srv:
            for label, buy_path, expected_mode in cases:
                with self.subTest(case=label):
                    with tempfile.TemporaryDirectory(prefix=f"ward-int-buy-{label}-") as td:
                        res, shot_dir = self._run_walk(
                            pathlib.Path(td),
                            f"{srv.base_url}/",
                            buy_url=f"{srv.base_url}{buy_path}",
                        )
                        self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout!r}\nstderr={res.stderr!r}")
                        lines = _extract_step_lines(res.stdout)
                        for step in (
                            "landing",
                            "landing-copy",
                            "value",
                            "pricing",
                            "pre-checkout",
                            "pre-checkout-buy",
                            "return",
                            "empty-state",
                            "error-state",
                        ):
                            self.assertIn(step, lines, msg=f"missing step {step!r} in stdout={res.stdout!r}")
                            self.assertTrue(lines[step].startswith(f"OK\t{step}\t"), msg=lines[step])
                        buy_line = lines["pre-checkout-buy"]
                        self.assertRegex(buy_line, r"^OK\tpre-checkout-buy\t\d+ms\ttouches=1\t")
                        self.assertRegex(buy_line, r"react_ms=\d+ms")
                        self.assertIn(f"mode={expected_mode}", buy_line)
                        self.assertIn("stopped before payment", buy_line)
                        self._assert_shot(buy_line, shot_dir, "pre-checkout-buy-")

    def test_pre_checkout_buy_interaction_failure_emits_fail_and_exits_1(self) -> None:
        routes = {
            "/": LANDING_OK_HTML,
            "/en/buy-broken/": BUY_BROKEN_HTML,
        }
        with _LocalWalkServer(routes) as srv, tempfile.TemporaryDirectory(prefix="ward-int-buy-fail-") as td:
            res, _ = self._run_walk(
                pathlib.Path(td),
                f"{srv.base_url}/",
                buy_url=f"{srv.base_url}/en/buy-broken/?from=ward-audit",
            )
            self.assertEqual(res.returncode, 1, msg=f"stdout={res.stdout!r}\nstderr={res.stderr!r}")
            lines = _extract_step_lines(res.stdout)
            self.assertIn("pre-checkout-buy", lines, msg=f"stdout={res.stdout!r}")
            self.assertTrue(lines["pre-checkout-buy"].startswith("FAIL\tpre-checkout-buy\t"), msg=lines["pre-checkout-buy"])
            self.assertIn("Buy", lines["pre-checkout-buy"])

    def test_use_cdp_for_interactions_decision_table(self) -> None:
        mod = load_walk_module()
        cases = (
            ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", None, True),
            ("/usr/bin/chromium", None, True),
            ("/tmp/mock-browser.py", None, False),
            ("/tmp/mock-browser.py", "1", True),
            ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "0", False),
        )
        old = os.environ.get("WARD_WALK_CDP_INTERACTIONS")
        try:
            for browser, override, expected in cases:
                with self.subTest(browser=browser, override=override):
                    if override is None:
                        os.environ.pop("WARD_WALK_CDP_INTERACTIONS", None)
                    else:
                        os.environ["WARD_WALK_CDP_INTERACTIONS"] = override
                    self.assertEqual(mod._use_cdp_for_interactions(browser), expected)
        finally:
            if old is None:
                os.environ.pop("WARD_WALK_CDP_INTERACTIONS", None)
            else:
                os.environ["WARD_WALK_CDP_INTERACTIONS"] = old

    def test_pre_checkout_buy_waits_for_delayed_checkout_render_before_screenshot(self) -> None:
        routes = {
            "/": LANDING_OK_HTML,
            "/en/buy-delayed/": BUY_DELAYED_REDIRECT_HTML,
            "/checkout-delayed": CHECKOUT_DELAYED_HTML,
            "/en/buy-delayed-modal/": BUY_DELAYED_MODAL_HTML,
        }
        cases = (
            ("redirect", "/en/buy-delayed/?from=ward-audit"),
            ("modal", "/en/buy-delayed-modal/?from=ward-audit"),
        )
        with _LocalWalkServer(routes) as srv:
            for label, buy_path in cases:
                with self.subTest(case=label):
                    with tempfile.TemporaryDirectory(prefix=f"ward-int-buy-wait-{label}-") as td:
                        tmp = pathlib.Path(td)
                        trace_path = tmp / "cdp-trace.log"
                        res, shot_dir = self._run_walk(
                            tmp,
                            f"{srv.base_url}/",
                            buy_url=f"{srv.base_url}{buy_path}",
                            extra_env={"WARD_WALK_BUY_RENDER_TIMEOUT": "2.0"},
                            trace_path=trace_path,
                        )
                        self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout!r}\nstderr={res.stderr!r}")
                        lines = _extract_step_lines(res.stdout)
                        self.assertTrue(lines["pre-checkout-buy"].startswith("OK\tpre-checkout-buy\t"), msg=lines["pre-checkout-buy"])
                        self._assert_shot(lines["pre-checkout-buy"], shot_dir, "pre-checkout-buy-")
                        events = trace_path.read_text(encoding="utf-8").splitlines()
                        self.assertIn("poll:3", events, msg=f"expected polling until checkout rendered, trace={events!r}")
                        self.assertIn("screenshot:polls=3", events, msg=f"expected screenshot after render, trace={events!r}")

    def test_pre_checkout_buy_fails_when_checkout_stays_skeleton_past_render_timeout(self) -> None:
        routes = {
            "/": LANDING_OK_HTML,
            "/en/buy-skeleton/": BUY_SKELETON_REDIRECT_HTML,
            "/checkout-skeleton": CHECKOUT_SKELETON_HTML,
        }
        with _LocalWalkServer(routes) as srv, tempfile.TemporaryDirectory(prefix="ward-int-buy-skel-") as td:
            res, shot_dir = self._run_walk(
                pathlib.Path(td),
                f"{srv.base_url}/",
                buy_url=f"{srv.base_url}/en/buy-skeleton/?from=ward-audit",
                extra_env={"WARD_WALK_BUY_RENDER_TIMEOUT": "0.25"},
            )
            self.assertEqual(res.returncode, 1, msg=f"stdout={res.stdout!r}\nstderr={res.stderr!r}")
            lines = _extract_step_lines(res.stdout)
            self.assertIn("pre-checkout-buy", lines, msg=f"stdout={res.stdout!r}")
            self.assertTrue(lines["pre-checkout-buy"].startswith("FAIL\tpre-checkout-buy\t"), msg=lines["pre-checkout-buy"])
            self.assertFalse(list(shot_dir.glob("pre-checkout-buy-*.png")), msg="skeleton screenshot should not be saved")

    def test_buy_render_timeout_default_and_env_override(self) -> None:
        mod = load_walk_module()
        self.assertEqual(mod.DEFAULT_BUY_RENDER_TIMEOUT, 8.0)
        old = os.environ.get("WARD_WALK_BUY_RENDER_TIMEOUT")
        try:
            os.environ.pop("WARD_WALK_BUY_RENDER_TIMEOUT", None)
            self.assertEqual(mod._buy_render_timeout(), 8.0)
            os.environ["WARD_WALK_BUY_RENDER_TIMEOUT"] = "1.5"
            self.assertEqual(mod._buy_render_timeout(), 1.5)
            os.environ["WARD_WALK_BUY_RENDER_TIMEOUT"] = "0"
            self.assertEqual(mod._buy_render_timeout(), 8.0)
            os.environ["WARD_WALK_BUY_RENDER_TIMEOUT"] = "bad"
            self.assertEqual(mod._buy_render_timeout(), 8.0)
        finally:
            if old is None:
                os.environ.pop("WARD_WALK_BUY_RENDER_TIMEOUT", None)
            else:
                os.environ["WARD_WALK_BUY_RENDER_TIMEOUT"] = old

    def test_pre_checkout_buy_ready_and_100ms_feedback(self) -> None:
        mod = load_walk_module()
        self.assertEqual(mod.DEFAULT_MAX_BUY_REACT_MS, 100)
        self.assertIn("aria-busy", mod.BUY_CLICK_INTERACTION_JS)
        self.assertIn("disabled", mod.BUY_CLICK_INTERACTION_JS)
        self.assertIn("has_payment_inputs", mod.CHECKOUT_RENDER_STATE_JS)
        self.assertIn("creem", mod.CHECKOUT_RENDER_STATE_JS)

        routes = {
            "/": LANDING_OK_HTML,
            "/checkout": CHECKOUT_DEST_HTML,
            "/en/buy-feedback-delayed-inputs/": BUY_FEEDBACK_DELAYED_INPUTS_HTML,
            "/checkout-delayed-inputs": CHECKOUT_DELAYED_INPUTS_HTML,
            "/en/buy-no-inputs/": BUY_NO_INPUTS_REDIRECT_HTML,
            "/checkout-no-inputs": CHECKOUT_NO_INPUTS_HTML,
            "/en/buy-slow/": BUY_SLOW_NO_FEEDBACK_HTML,
        }
        with _LocalWalkServer(routes) as srv:
            with self.subTest(case="waits-for-payment-inputs-after-immediate-feedback"):
                with tempfile.TemporaryDirectory(prefix="ward-int-buy-inputs-") as td:
                    tmp = pathlib.Path(td)
                    trace_path = tmp / "cdp-trace.log"
                    res, shot_dir = self._run_walk(
                        tmp,
                        f"{srv.base_url}/",
                        buy_url=f"{srv.base_url}/en/buy-feedback-delayed-inputs/?from=ward-audit",
                        extra_env={"WARD_WALK_BUY_RENDER_TIMEOUT": "2.0"},
                        trace_path=trace_path,
                    )
                    self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout!r}\nstderr={res.stderr!r}")
                    lines = _extract_step_lines(res.stdout)
                    buy_line = lines["pre-checkout-buy"]
                    self.assertTrue(buy_line.startswith("OK\tpre-checkout-buy\t"), msg=buy_line)
                    self.assertIn("react_ms=18ms", buy_line)
                    self._assert_shot(buy_line, shot_dir, "pre-checkout-buy-")
                    events = trace_path.read_text(encoding="utf-8").splitlines()
                    self.assertIn("poll:3", events, msg=f"expected polling until payment inputs rendered, trace={events!r}")
                    self.assertIn("screenshot:polls=3", events, msg=f"expected screenshot after payment inputs rendered, trace={events!r}")

            with self.subTest(case="fails-when-payment-inputs-never-render"):
                with tempfile.TemporaryDirectory(prefix="ward-int-buy-no-inputs-") as td:
                    res, shot_dir = self._run_walk(
                        pathlib.Path(td),
                        f"{srv.base_url}/",
                        buy_url=f"{srv.base_url}/en/buy-no-inputs/?from=ward-audit",
                        extra_env={"WARD_WALK_BUY_RENDER_TIMEOUT": "0.25"},
                    )
                    self.assertEqual(res.returncode, 1, msg=f"stdout={res.stdout!r}\nstderr={res.stderr!r}")
                    lines = _extract_step_lines(res.stdout)
                    self.assertTrue(lines["pre-checkout-buy"].startswith("FAIL\tpre-checkout-buy\t"), msg=lines["pre-checkout-buy"])
                    self.assertIn("payment inputs", lines["pre-checkout-buy"])
                    self.assertFalse(list(shot_dir.glob("pre-checkout-buy-*.png")), msg="screenshot must not be saved without payment inputs")

            with self.subTest(case="fails-when-buy-reaction-exceeds-100ms-budget"):
                with tempfile.TemporaryDirectory(prefix="ward-int-buy-slow-") as td:
                    res, shot_dir = self._run_walk(
                        pathlib.Path(td),
                        f"{srv.base_url}/",
                        buy_url=f"{srv.base_url}/en/buy-slow/?from=ward-audit",
                    )
                    self.assertEqual(res.returncode, 1, msg=f"stdout={res.stdout!r}\nstderr={res.stderr!r}")
                    lines = _extract_step_lines(res.stdout)
                    self.assertTrue(lines["pre-checkout-buy"].startswith("FAIL\tpre-checkout-buy\t"), msg=lines["pre-checkout-buy"])
                    self.assertIn("100ms", lines["pre-checkout-buy"])
                    self.assertFalse(list(shot_dir.glob("pre-checkout-buy-*.png")), msg="screenshot must not be saved on slow Buy reaction")

        old = os.environ.get("WARD_WALK_MAX_BUY_REACT_MS")
        try:
            os.environ.pop("WARD_WALK_MAX_BUY_REACT_MS", None)
            self.assertEqual(mod._max_buy_react_ms(), 100)
            os.environ["WARD_WALK_MAX_BUY_REACT_MS"] = "250"
            self.assertEqual(mod._max_buy_react_ms(), 250)
            os.environ["WARD_WALK_MAX_BUY_REACT_MS"] = "0"
            self.assertEqual(mod._max_buy_react_ms(), 0)
            os.environ["WARD_WALK_MAX_BUY_REACT_MS"] = "bad"
            self.assertEqual(mod._max_buy_react_ms(), 100)
        finally:
            if old is None:
                os.environ.pop("WARD_WALK_MAX_BUY_REACT_MS", None)
            else:
                os.environ["WARD_WALK_MAX_BUY_REACT_MS"] = old

    def test_interactions_subprocess_receives_env_timeout(self) -> None:
        def invoke() -> None:
            with tempfile.TemporaryDirectory(prefix="ward-int-to-") as td:
                self._run_walk(pathlib.Path(td), f"{HTTP_SCHEME}{LOOPBACK_HOST}:1/", landing_only=True)

        assert_subprocess_uses_test_timeout(self, invoke)


if __name__ == "__main__":
    unittest.main(verbosity=2)
