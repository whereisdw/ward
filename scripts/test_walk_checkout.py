#!/usr/bin/env python3
"""Offline tests verifying price consistency, currency, and payment methods in scripts/walk."""
import json
import os
import pathlib
import stat
import subprocess
import sys
import tempfile
import unittest

SCRIPTS_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from unittest import mock

from walk_test_helpers import WALK_SCRIPT, assert_subprocess_uses_test_timeout, load_walk_module, test_timeout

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


def _make_fake_ward(tmp: pathlib.Path, target_url: str) -> pathlib.Path:
    return _make_exec(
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
    print("Running long sessions? Keep your Mac awake while agents work: {target_url}")
""",
    )


def _extract_step_lines(stdout: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in stdout.strip().splitlines():
        parts = line.split("\t", 4)
        if len(parts) >= 2:
            out[parts[1]] = line
    return out


class WalkCheckoutTrustTests(unittest.TestCase):
    def _run_walk(self, tmp: pathlib.Path, target_url: str) -> subprocess.CompletedProcess[str]:
        landing_page = tmp / "landing.html"
        landing_page.write_text(LANDING_HTML, encoding="utf-8")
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
        fake_ward = _make_fake_ward(tmp, target_url)

        env = dict(os.environ)
        env["WARD_WALK_REPO_URL"] = landing_page.as_uri()
        env["WARD_WALK_BROWSER"] = str(browser)
        env["WARD_WALK_SHOT_DIR"] = str(shot_dir)
        env["WARD_WALK_ALLOW_LOCAL_URLS"] = "1"
        env["WARD_WALK_SESSION_HOME"] = str(tmp / "no-real-sessions")
        env["WARD_BIN"] = str(fake_ward)
        env.pop("WARD_WALK_LANDING_ONLY", None)

        return subprocess.run(
            [sys.executable, str(WALK_SCRIPT)],
            env=env,
            capture_output=True,
            text=True,
            timeout=test_timeout(),
        )

    def test_non_direct_matching_prices_pass_and_record_currency_and_payments(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-checkout-") as td:
            tmp = pathlib.Path(td)
            buy_dir = tmp / "buy"
            buy_dir.mkdir()
            buy_page = buy_dir / "index.html"
            buy_page.write_text(
                "<!doctype html><html><body><h1>Buy Lidnight</h1>"
                "<p>Personal $14.99 · Team $19.99</p>"
                "<p>Accepted: Card (Visa, Mastercard), Apple Pay</p>"
                "</body></html>",
                encoding="utf-8",
            )
            pricing_page = tmp / "pricing.html"
            pricing_page.write_text(
                "<!doctype html><html><body><h1>Pricing</h1>"
                "<p>Personal $14.99 · Team $19.99</p>"
                f"<a href='{buy_page.as_uri()}'>Buy now</a>"
                "</body></html>",
                encoding="utf-8",
            )
            res = self._run_walk(tmp, pricing_page.as_uri())
            self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout!r} stderr={res.stderr!r}")
            lines = _extract_step_lines(res.stdout)
            pre = lines["pre-checkout"]
            self.assertTrue(pre.startswith("OK\tpre-checkout\t"))
            self.assertIn("currency=USD", pre)
            self.assertIn("payments=", pre)
            self.assertIn("Apple Pay", pre)
            self.assertIn("Card", pre)

    def test_non_direct_mismatched_prices_fail_pre_checkout(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-checkout-") as td:
            tmp = pathlib.Path(td)
            buy_dir = tmp / "buy"
            buy_dir.mkdir()
            buy_page = buy_dir / "index.html"
            buy_page.write_text(
                "<!doctype html><html><body><h1>Buy Lidnight</h1>"
                "<p>$10.99 · $14.99 · $16.49</p>"
                "<p>Pay with Card or Apple Pay</p>"
                "</body></html>",
                encoding="utf-8",
            )
            pricing_page = tmp / "pricing.html"
            pricing_page.write_text(
                "<!doctype html><html><body><h1>Pricing</h1>"
                "<p>$14.99 · $19.99 · $5</p>"
                f"<a href='{buy_page.as_uri()}'>Buy now</a>"
                "</body></html>",
                encoding="utf-8",
            )
            res = self._run_walk(tmp, pricing_page.as_uri())
            self.assertNotEqual(res.returncode, 0)
            lines = _extract_step_lines(res.stdout)
            self.assertIn("pre-checkout", lines, msg=f"stdout={res.stdout!r}")
            self.assertTrue(lines["pre-checkout"].startswith("FAIL\tpre-checkout\t"))
            self.assertIn("price mismatch", lines["pre-checkout"].lower())

    def test_pre_checkout_detects_local_currency_krw_and_payment_methods(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-checkout-") as td:
            tmp = pathlib.Path(td)
            buy_dir = tmp / "buy"
            buy_dir.mkdir()
            buy_page = buy_dir / "index.html"
            buy_page.write_text(
                "<!doctype html><html><body><h1>Lidnight 구매</h1>"
                "<p>가격: ₩12,900</p>"
                "<p>결제 수단: KakaoPay, 신용카드</p>"
                "</body></html>",
                encoding="utf-8",
            )
            res = self._run_walk(tmp, buy_page.as_uri())
            self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout!r} stderr={res.stderr!r}")
            lines = _extract_step_lines(res.stdout)
            pre = lines["pre-checkout"]
            self.assertTrue(pre.startswith("OK\tpre-checkout\t"))
            self.assertIn("currency=KRW", pre)
            self.assertIn("KakaoPay", pre)
            self.assertIn("Card", pre)

    def test_pre_checkout_fails_when_payment_methods_missing(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-checkout-") as td:
            tmp = pathlib.Path(td)
            buy_dir = tmp / "buy"
            buy_dir.mkdir()
            buy_page = buy_dir / "index.html"
            buy_page.write_text(
                "<!doctype html><html><body><h1>Buy Lidnight</h1>"
                "<p>One-time price: $9</p>"
                "<button>Continue</button>"
                "</body></html>",
                encoding="utf-8",
            )
            res = self._run_walk(tmp, buy_page.as_uri())
            self.assertNotEqual(res.returncode, 0)
            lines = _extract_step_lines(res.stdout)
            self.assertIn("pre-checkout", lines, msg=f"stdout={res.stdout!r}")
            self.assertTrue(lines["pre-checkout"].startswith("FAIL\tpre-checkout\t"))
            self.assertIn("payment", lines["pre-checkout"].lower())


    def test_pre_checkout_sorts_prices_numerically_and_ignores_scripts(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-test-checkout-") as td:
            tmp = pathlib.Path(td)
            buy_dir = tmp / "buy"
            buy_dir.mkdir()
            buy_page = buy_dir / "index.html"
            buy_page.write_text(
                "<!doctype html><html><body><h1>Buy Lidnight</h1>"
                "<script>const ignored = '$999.00';</script>"
                "<p>1 Mac $9.99 · 3 Macs $14.99 · Team $16.49</p>"
                "<p>Pay with Card</p>"
                "</body></html>",
                encoding="utf-8",
            )
            res = self._run_walk(tmp, buy_page.as_uri())
            self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout!r} stderr={res.stderr!r}")
            lines = _extract_step_lines(res.stdout)
            pre = lines["pre-checkout"]
            self.assertIn("prices=$9.99,$14.99,$16.49", pre)
            self.assertNotIn("$999.00", pre)

    def test_pre_checkout_rejects_upcoming_ward_pro_pitch(self) -> None:
        cases = (
            ("upcoming-before", "<p>Includes Lidnight Pro + upcoming <strong>ward Pro</strong>.</p>"),
            ("upcoming-after", "<p>Includes Lidnight Pro and ward Pro (upcoming).</p>"),
            ("coming-soon-after", "<p>Bundle includes ward Pro — coming soon.</p>"),
            ("coming-soon-before", "<p>Coming soon: ward Pro included in family wallet.</p>"),
        )
        for label, pitch_html in cases:
            with self.subTest(case=label):
                with tempfile.TemporaryDirectory(prefix="ward-test-upcoming-") as td:
                    tmp = pathlib.Path(td)
                    buy_dir = tmp / "buy"
                    buy_dir.mkdir()
                    buy_page = buy_dir / "index.html"
                    buy_page.write_text(
                        "<!doctype html><html><body><h1>Buy Lidnight Pro</h1>"
                        f"{pitch_html}"
                        "<p>One-time $14.99 · Pay with Card or Apple Pay</p>"
                        "</body></html>",
                        encoding="utf-8",
                    )
                    res = self._run_walk(tmp, buy_page.as_uri())
                    self.assertNotEqual(res.returncode, 0, msg=f"expected failure for {label}: stdout={res.stdout!r}")
                    lines = _extract_step_lines(res.stdout)
                    self.assertIn("pre-checkout", lines, msg=f"stdout={res.stdout!r}")
                    self.assertTrue(lines["pre-checkout"].startswith("FAIL\tpre-checkout\t"))
                    self.assertIn("ward pro", lines["pre-checkout"].lower())

    def test_pre_checkout_rejects_usd_billed_krw_estimate_and_unexplained_seller(self) -> None:
        cases = (
            (
                "krw-approx-estimate",
                "<h1>Buy Lidnight Pro</h1><p>₩14,500 (약 ₩14,500)</p><p>Pay with KakaoPay or Card</p>",
                False,
                "krw estimate",
            ),
            (
                "krw-est-marker",
                "<h1>Buy Lidnight Pro</h1><p>$9.99 (est. ₩14,500)</p><p>Pay with Card or Apple Pay</p>",
                False,
                "krw estimate",
            ),
            (
                "krw-est-suffix",
                "<h1>Buy Lidnight Pro</h1><p>₩14,500 (est.)</p><p>Pay with Card or Apple Pay</p>",
                False,
                "krw estimate",
            ),
            (
                "billed-in-usd",
                "<h1>Buy Lidnight Pro</h1><p>₩14,500 · Billed in USD</p><p>Pay with Card or Apple Pay</p>",
                False,
                "usd billing",
            ),
            (
                "usd-cheonggu-ko",
                "<h1>Lidnight Pro 구매</h1><p>₩14,500 (USD 청구)</p><p>결제 수단: 신용카드</p>",
                False,
                "usd billing",
            ),
            (
                "unexplained-seller-header",
                "<header>The Late Edition</header><h1>Buy Lidnight Pro</h1><p>₩14,500</p><p>Pay with KakaoPay or Card</p>",
                False,
                "the late edition",
            ),
            (
                "unexplained-seller-inline-dot",
                "<p>The Late Edition · Lidnight Pro</p><p>₩14,500</p><p>Pay with Card</p>",
                False,
                "the late edition",
            ),
            (
                "unexplained-seller-no-lidnight",
                "<h1>The Late Edition</h1><p>₩14,500</p><p>Pay with Card</p>",
                False,
                "the late edition",
            ),
            (
                "explained-seller-en",
                "<p>Lidnight Pro by The Late Edition</p><p>₩14,500</p><p>Pay with Card</p>",
                True,
                "currency=KRW",
            ),
            (
                "explained-seller-ko",
                "<p>The Late Edition (Lidnight 운영사)</p><p>₩14,500</p><p>결제 수단: KakaoPay, 신용카드</p>",
                True,
                "currency=KRW",
            ),
            (
                "direct-krw-lidnight-only",
                "<h1>Lidnight Pro</h1><p>₩14,500</p><p>결제 수단: KakaoPay, 신용카드</p>",
                True,
                "currency=KRW",
            ),
        )
        for label, body_html, expect_ok, expected_substr in cases:
            with self.subTest(case=label):
                with tempfile.TemporaryDirectory(prefix=f"ward-test-trust-{label}-") as td:
                    tmp = pathlib.Path(td)
                    buy_dir = tmp / "buy"
                    buy_dir.mkdir()
                    buy_page = buy_dir / "index.html"
                    buy_page.write_text(
                        f"<!doctype html><html><body>{body_html}</body></html>",
                        encoding="utf-8",
                    )
                    res = self._run_walk(tmp, buy_page.as_uri())
                    lines = _extract_step_lines(res.stdout)
                    self.assertIn("pre-checkout", lines, msg=f"stdout={res.stdout!r} stderr={res.stderr!r}")
                    pre = lines["pre-checkout"]
                    if expect_ok:
                        self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout!r} stderr={res.stderr!r}")
                        self.assertTrue(pre.startswith("OK\tpre-checkout\t"), msg=pre)
                        self.assertIn(expected_substr, pre)
                    else:
                        self.assertNotEqual(res.returncode, 0, msg=f"expected failure for {label}: stdout={res.stdout!r}")
                        self.assertTrue(pre.startswith("FAIL\tpre-checkout\t"), msg=pre)
                        self.assertIn(expected_substr, pre.lower())

    def test_ward_audit_buy_link_requires_single_price(self) -> None:
        cases = (
            (
                "single-price-ward-audit",
                "?from=ward-audit",
                "<p>Lidnight Pro one-time: $9.99</p><p>Pay with Card or Apple Pay</p>",
                True,
                "prices=$9.99",
            ),
            (
                "three-prices-ward-audit",
                "?from=ward-audit",
                "<p>Basic $5.00 · Pro $9.99 · Team $14.99</p><p>Pay with Card or Apple Pay</p>",
                False,
                "single price",
            ),
            (
                "non-ward-audit-multi-price",
                "?from=landing",
                "<p>Basic $5.00 · Pro $9.99 · Team $14.99</p><p>Pay with Card or Apple Pay</p>",
                True,
                "prices=$5.00,$9.99,$14.99",
            ),
        )
        for label, query, body_html, expect_ok, expected_substr in cases:
            with self.subTest(case=label):
                with tempfile.TemporaryDirectory(prefix=f"ward-test-single-price-{label}-") as td:
                    tmp = pathlib.Path(td)
                    buy_dir = tmp / "buy"
                    buy_dir.mkdir()
                    buy_page = buy_dir / "index.html"
                    buy_page.write_text(
                        f"<!doctype html><html><body><h1>Buy Lidnight Pro</h1>{body_html}</body></html>",
                        encoding="utf-8",
                    )
                    res = self._run_walk(tmp, f"{buy_page.as_uri()}{query}")
                    lines = _extract_step_lines(res.stdout)
                    self.assertIn("pre-checkout", lines, msg=f"stdout={res.stdout!r} stderr={res.stderr!r}")
                    pre = lines["pre-checkout"]
                    if expect_ok:
                        self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout!r} stderr={res.stderr!r}")
                        self.assertTrue(pre.startswith("OK\tpre-checkout\t"), msg=pre)
                        self.assertIn(expected_substr, pre)
                    else:
                        self.assertNotEqual(res.returncode, 0, msg=f"stdout={res.stdout!r}")
                        self.assertTrue(pre.startswith("FAIL\tpre-checkout\t"), msg=pre)
                        self.assertIn(expected_substr, pre.lower())

    def test_ward_audit_single_price_local_currency_conversion_table(self) -> None:
        mod = load_walk_module()
        cases = (
            (
                "usd-plus-krw-direct",
                "<p>Lidnight Pro one-time: $9.99 · ₩14,500</p><p>Pay with Card or Apple Pay</p>",
                {"USD": ["$9.99"], "KRW": ["₩14,500"]},
                True,
                ("prices=$9.99,₩14,500", "currency=USD,KRW"),
            ),
            (
                "usd-plus-krw-reference",
                "<p>Lidnight Pro one-time: $9.99 (약 ₩14,500)</p><p>Pay with Card or Apple Pay</p>",
                {"USD": ["$9.99"], "KRW": ["₩14,500"]},
                False,
                ("krw estimate",),
            ),
            (
                "usd-two-tiers",
                "<p>Personal $9.99 · Team $14.99</p><p>Pay with Card or Apple Pay</p>",
                {"USD": ["$9.99", "$14.99"]},
                False,
                ("single price",),
            ),
            (
                "krw-two-tiers",
                "<p>개인 ₩14,500 · 팀 ₩21,500</p><p>결제 수단: KakaoPay, 신용카드</p>",
                {"KRW": ["₩14,500", "₩21,500"]},
                False,
                ("single price",),
            ),
            (
                "usd-plus-two-krw",
                "<p>Lidnight Pro $9.99 (₩14,500 / ₩21,500)</p><p>Pay with Card or Apple Pay</p>",
                {"USD": ["$9.99"], "KRW": ["₩14,500", "₩21,500"]},
                False,
                ("single price",),
            ),
            (
                "three-currencies",
                "<p>Lidnight Pro $9.99 · €8.99 · ₩14,500</p><p>Pay with Card or Apple Pay</p>",
                {"USD": ["$9.99"], "KRW": ["₩14,500"], "EUR": ["€8.99"]},
                False,
                ("single price",),
            ),
        )
        for label, body_html, expected_by_currency, expect_ok, expected_tokens in cases:
            with self.subTest(case=label):
                page_html = f"<!doctype html><html><body><h1>Buy Lidnight Pro</h1>{body_html}</body></html>"
                self.assertEqual(mod.extract_prices_by_currency(page_html), expected_by_currency)
                with tempfile.TemporaryDirectory(prefix=f"ward-test-fx-single-{label}-") as td:
                    tmp = pathlib.Path(td)
                    buy_dir = tmp / "buy"
                    buy_dir.mkdir()
                    buy_page = buy_dir / "index.html"
                    buy_page.write_text(page_html, encoding="utf-8")
                    res = self._run_walk(tmp, f"{buy_page.as_uri()}?from=ward-audit")
                    lines = _extract_step_lines(res.stdout)
                    self.assertIn("pre-checkout", lines, msg=f"stdout={res.stdout!r} stderr={res.stderr!r}")
                    pre = lines["pre-checkout"]
                    if expect_ok:
                        self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout!r} stderr={res.stderr!r}")
                        self.assertTrue(pre.startswith("OK\tpre-checkout\t"), msg=pre)
                        for token in expected_tokens:
                            self.assertIn(token, pre)
                    else:
                        self.assertNotEqual(res.returncode, 0, msg=f"stdout={res.stdout!r}")
                        self.assertTrue(pre.startswith("FAIL\tpre-checkout\t"), msg=pre)
                        for token in expected_tokens:
                            self.assertIn(token, pre.lower())

    def _run_walk_with_cdp_dom(
        self,
        tmp: pathlib.Path,
        target_url: str,
        *,
        visible_text: str = "",
        cdp_mode: str = "ok",
    ) -> tuple[subprocess.CompletedProcess[str], pathlib.Path]:
        landing_page = tmp / "landing.html"
        landing_page.write_text(LANDING_HTML, encoding="utf-8")
        shot_dir = tmp / "shots"
        nav_log = tmp / "cdp-nav.jsonl"
        browser = _make_exec(
            tmp / "mock-cdp-browser.py",
            f"""#!{sys.executable}
import json, os, pathlib, sys
args = sys.argv[1:]
if "--remote-debugging-pipe" not in args:
    for a in args:
        if a.startswith("--screenshot="):
            pathlib.Path(a.split("=", 1)[1]).write_bytes({VALID_PNG!r})
    sys.exit(0)

mode = {cdp_mode!r}
if mode == "crash":
    sys.stderr.write("cdp dom crash\\n")
    sys.exit(2)

def send(obj):
    os.write(4, json.dumps(obj, separators=(",", ":")).encode("utf-8") + b"\\x00")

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
        if method == "Target.createTarget":
            send({{"id": mid, "result": {{"targetId": "t-1"}}}})
        elif method == "Target.attachToTarget":
            send({{"id": mid, "result": {{"sessionId": "s-1"}}}})
        elif method == "Page.enable":
            send({{"id": mid, "sessionId": sid, "result": {{}}}})
        elif method == "Page.navigate":
            with pathlib.Path({str(nav_log)!r}).open("a", encoding="utf-8") as f:
                f.write(json.dumps({{"url": (msg.get("params") or {{}}).get("url")}}) + "\\n")
            send({{"id": mid, "sessionId": sid, "result": {{"frameId": "f-1"}}}})
            send({{"method": "Page.loadEventFired", "sessionId": sid, "params": {{"timestamp": 1.0}}}})
        elif method == "Runtime.evaluate":
            if mode == "cdp_error":
                send({{"id": mid, "sessionId": sid, "error": {{"code": -32000, "message": "eval failed"}}}})
                sys.exit(0)
            send({{"id": mid, "sessionId": sid, "result": {{"result": {{"type": "string", "value": {visible_text!r}}}}}}})
        elif method == "Browser.close":
            send({{"id": mid, "result": {{}}}})
            sys.exit(0)
""",
        )
        fake_ward = _make_fake_ward(tmp, target_url)

        env = dict(os.environ)
        env["WARD_WALK_REPO_URL"] = landing_page.as_uri()
        env["WARD_WALK_BROWSER"] = str(browser)
        env["WARD_WALK_SHOT_DIR"] = str(shot_dir)
        env["WARD_WALK_ALLOW_LOCAL_URLS"] = "1"
        env["WARD_WALK_CDP_DOM"] = "1"
        env["WARD_WALK_SESSION_HOME"] = str(tmp / "no-real-sessions")
        env["WARD_BIN"] = str(fake_ward)
        env.pop("WARD_WALK_LANDING_ONLY", None)

        res = subprocess.run(
            [sys.executable, str(WALK_SCRIPT)],
            env=env,
            capture_output=True,
            text=True,
            timeout=test_timeout(),
        )
        return res, nav_log

    def test_pre_checkout_rendered_dom_hides_js_prices_and_pro_pass_table(self) -> None:
        raw_html_with_js_hidden_sections = (
            "<!doctype html><html><body><h1>Buy Lidnight Pro</h1>"
            "<div id='single'>1 Mac $14.99 one-time</div>"
            "<div id='bundle-3mac'>3 Macs $19.99 · Team $29.99</div>"
            "<section id='pro-pass'>Includes upcoming <strong>ward Pro</strong>.</section>"
            "<p>Pay with Card or Apple Pay</p>"
            "</body></html>"
        )
        raw_html_clean_single = (
            "<!doctype html><html><body><h1>Buy Lidnight Pro</h1>"
            "<p>1 Mac $14.99 one-time</p>"
            "<p>Pay with Card or Apple Pay</p>"
            "</body></html>"
        )
        cases = (
            (
                "js-hides-3mac-and-pro-pass",
                raw_html_with_js_hidden_sections,
                "Buy Lidnight Pro\n1 Mac $14.99 one-time\nPay with Card or Apple Pay",
                "ok",
                True,
                ("dom=rendered", "prices=$14.99"),
            ),
            (
                "visible-3-prices-fails",
                raw_html_with_js_hidden_sections,
                "Buy Lidnight Pro\n1 Mac $14.99 · 3 Macs $19.99 · Team $29.99\nPay with Card or Apple Pay",
                "ok",
                False,
                ("single price",),
            ),
            (
                "visible-ward-pro-fails",
                raw_html_with_js_hidden_sections,
                "Buy Lidnight Pro\n1 Mac $14.99 one-time\nIncludes upcoming ward Pro.\nPay with Card or Apple Pay",
                "ok",
                False,
                ("ward pro",),
            ),
            (
                "visible-3-prices-and-ward-pro-fails",
                raw_html_with_js_hidden_sections,
                "Buy Lidnight Pro\n1 Mac $14.99 · 3 Macs $19.99 · Team $29.99\nIncludes upcoming ward Pro.\nPay with Card",
                "ok",
                False,
                ("single price",),
            ),
            (
                "cdp-crash-fallback-clean-raw-html-passes",
                raw_html_clean_single,
                "",
                "crash",
                True,
                ("dom=raw-html", "prices=$14.99"),
            ),
            (
                "cdp-error-fallback-raw-html-catches-3-prices",
                raw_html_with_js_hidden_sections,
                "",
                "cdp_error",
                False,
                ("single price",),
            ),
            (
                "cdp-empty-fallback-raw-html-catches-ward-pro",
                "<!doctype html><html><body><h1>Buy Lidnight Pro</h1>"
                "<p>1 Mac $14.99</p><p>Includes upcoming ward Pro.</p><p>Pay with Card</p></body></html>",
                "   ",
                "ok",
                False,
                ("ward pro",),
            ),
        )
        for label, raw_html, visible_text, cdp_mode, expect_ok, expected_tokens in cases:
            with self.subTest(case=label):
                with tempfile.TemporaryDirectory(prefix=f"ward-test-dom-{label}-") as td:
                    tmp = pathlib.Path(td)
                    buy_dir = tmp / "buy"
                    buy_dir.mkdir()
                    buy_page = buy_dir / "index.html"
                    buy_page.write_text(raw_html, encoding="utf-8")
                    target_url = f"{buy_page.as_uri()}?from=ward-audit"
                    res, nav_log = self._run_walk_with_cdp_dom(
                        tmp,
                        target_url,
                        visible_text=visible_text,
                        cdp_mode=cdp_mode,
                    )
                    lines = _extract_step_lines(res.stdout)
                    self.assertIn("pre-checkout", lines, msg=f"stdout={res.stdout!r} stderr={res.stderr!r}")
                    pre = lines["pre-checkout"]
                    if expect_ok:
                        self.assertEqual(res.returncode, 0, msg=f"stdout={res.stdout!r} stderr={res.stderr!r}")
                        self.assertTrue(pre.startswith("OK\tpre-checkout\t"), msg=pre)
                        for token in expected_tokens:
                            self.assertIn(token, pre)
                    else:
                        self.assertNotEqual(res.returncode, 0, msg=f"stdout={res.stdout!r}")
                        self.assertTrue(pre.startswith("FAIL\tpre-checkout\t"), msg=pre)
                        for token in expected_tokens:
                            self.assertIn(token, pre.lower())
                    if cdp_mode == "ok":
                        navs = [
                            json.loads(row)["url"]
                            for row in nav_log.read_text(encoding="utf-8").splitlines()
                            if row.strip()
                        ]
                        self.assertEqual(navs, [target_url])

    def test_use_cdp_for_dom_decision_and_no_browser_fallback_table(self) -> None:
        mod = load_walk_module()
        cases = (
            ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", None, True),
            ("/usr/bin/chromium", None, True),
            ("/tmp/mock-browser.py", None, False),
            ("/tmp/mock-browser.py", "1", True),
            ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "0", False),
        )
        old = os.environ.get("WARD_WALK_CDP_DOM")
        try:
            for browser, override, expected in cases:
                with self.subTest(browser=browser, override=override):
                    if override is None:
                        os.environ.pop("WARD_WALK_CDP_DOM", None)
                    else:
                        os.environ["WARD_WALK_CDP_DOM"] = override
                    self.assertEqual(mod._use_cdp_for_dom(browser), expected)
        finally:
            if old is None:
                os.environ.pop("WARD_WALK_CDP_DOM", None)
            else:
                os.environ["WARD_WALK_CDP_DOM"] = old

        with mock.patch.object(mod, "find_browser", return_value=None):
            self.assertIsNone(mod.extract_rendered_visible_text("https://lidnight.app/en/buy/?from=ward-audit"))

    def test_checkout_subprocess_receives_env_timeout_table(self) -> None:
        def invoke() -> None:
            with tempfile.TemporaryDirectory(prefix="ward-test-checkout-to-") as td:
                self._run_walk(pathlib.Path(td), "file:///tmp/buy.html")

        assert_subprocess_uses_test_timeout(self, invoke)


if __name__ == "__main__":
    unittest.main(verbosity=2)
