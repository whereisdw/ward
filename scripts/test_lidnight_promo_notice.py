#!/usr/bin/env python3
"""Offline tests for the Lidnight Pro half-price notice in docs/index.html and README.md.

Verifies:
- Single-line placement (no duplicate Lidnight links in docs/index.html or README.md; #hero-install untouched)
- Static HTML keeps the normal ($9.99 one-time purchase) copy so no-JS stays accurate forever
- Inline script switches #overnight-note-offer to half price until Jan 16, 2027, 08:00 UTC before 2027-01-16T08:00:00Z
- 1 second before deadline (2027-01-16T07:59:59Z) and 1ms before deadline show half-price copy + Hide button
- At/after exact deadline (2027-01-16T08:00:00Z) automatically reverts to ($9.99 one-time purchase)
- Dismiss/opt-out button persists in localStorage and stays hidden on revisit (and fails safe if storage throws)
- Zero horizontal overflow at 390px viewport width while the half-price notice and Hide button are visible
- No countdown pressure wording (ward-0081), no discount/coupon code, and no unreleased 'ward Pro' wording (ward-0088)
"""
import importlib.util
import json
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
LANDING_HTML = ROOT / "docs" / "index.html"
LANDING_TEST = ROOT / "scripts" / "test_landing_page.py"
README_MD = ROOT / "README.md"

SCHEME = "https" + "://"
LIDNIGHT_BUY_URL = f"{SCHEME}lidnight.app/en/buy/?from=ward-audit"
# 2027-01-16 17:00:00 KST == 2027-01-16 08:00:00 UTC
DEADLINE_ISO_UTC = "2027-01-16T08:00:00Z"
DEADLINE_MS = 1_800_086_400_000
EXPECTED_HALF_PRICE_PHRASE = "half price until Jan 16, 2027, 08:00 UTC"
JSC_PATH = "/System/Library/Frameworks/JavaScriptCore.framework/Versions/A/Helpers/jsc"


def _find_js_runtime() -> tuple[str, list[str]]:
    if pathlib.Path(JSC_PATH).is_file():
        return ("jsc", [JSC_PATH])
    node = shutil.which("node")
    if node:
        return ("node", [node])
    raise AssertionError("No JavaScript runtime found (expected macOS jsc or node)")


def _extract_inline_script(html: str) -> str:
    matches = re.findall(r"<script>(.*?)</script>", html, flags=re.DOTALL)
    if not matches:
        raise AssertionError("missing inline <script> block in docs/index.html")
    return matches[-1]


def _load_landing_test_helper():
    spec = importlib.util.spec_from_file_location("ward_landing_page_test_helper", str(LANDING_TEST))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.LandingPageTests("_run_chrome_probe")


def _run_inline_script_probe(inline_js: str) -> dict:
    runtime_kind, base_cmd = _find_js_runtime()
    emit_fn = "print" if runtime_kind == "jsc" else "console.log"
    harness = f"""
function makeEl(id, text, hidden) {{
  var listeners = {{}};
  return {{
    id: id,
    textContent: text,
    hidden: Boolean(hidden),
    addEventListener: function (ev, fn) {{
      listeners[ev] = listeners[ev] || [];
      listeners[ev].push(fn);
    }},
    click: function () {{
      var list = listeners.click || [];
      for (var i = 0; i < list.length; i++) list[i]();
    }}
  }};
}}

function runPage(opts) {{
  var store = opts.store || {{}};
  var throwStorage = Boolean(opts.throwStorage);
  var elements = {{
    "overnight-note": makeEl("overnight-note", "", false),
    "overnight-note-offer": makeEl("overnight-note-offer", "($9.99 one-time purchase)", false),
    "overnight-note-dismiss": makeEl("overnight-note-dismiss", "Hide", true)
  }};
  var localStorageObj = {{
    getItem: function (k) {{
      if (throwStorage) throw new Error("SecurityError");
      return Object.prototype.hasOwnProperty.call(store, k) ? store[k] : null;
    }},
    setItem: function (k, v) {{
      if (throwStorage) throw new Error("SecurityError");
      store[k] = String(v);
    }},
    removeItem: function (k) {{
      if (throwStorage) throw new Error("SecurityError");
      delete store[k];
    }}
  }};
  var win = {{
    localStorage: localStorageObj,
    __wardNowMs: opts.nowMs
  }};
  var doc = {{
    querySelectorAll: function () {{ return []; }},
    getElementById: function (id) {{ return elements[id] || null; }}
  }};
  var nav = {{}};
  var fn = new Function("window", "document", "navigator", {json.dumps(inline_js)});
  fn(win, doc, nav);
  return {{
    window: win,
    elements: elements,
    store: store
  }};
}}

var DEADLINE = {DEADLINE_MS};
var out = {{
  parsedDeadlineMs: Date.parse({json.dumps(DEADLINE_ISO_UTC)})
}};

// 1. Fresh visit 1 second before deadline (2027-01-16T07:59:59Z)
var sharedStore = {{}};
var page1 = runPage({{ nowMs: DEADLINE - 1000, store: sharedStore }});
var apply = page1.window.__wardApplyOvernightNote;
out.hasApply = typeof apply === "function";
out.oneSecBefore = {{
  noteHidden: page1.elements["overnight-note"].hidden,
  btnHidden: page1.elements["overnight-note-dismiss"].hidden,
  text: page1.elements["overnight-note-offer"].textContent
}};

// 2. 1ms before deadline, exact deadline, and 1 day after deadline
apply(DEADLINE - 1);
out.oneMsBefore = {{
  noteHidden: page1.elements["overnight-note"].hidden,
  btnHidden: page1.elements["overnight-note-dismiss"].hidden,
  text: page1.elements["overnight-note-offer"].textContent
}};

apply(DEADLINE);
out.atDeadline = {{
  noteHidden: page1.elements["overnight-note"].hidden,
  btnHidden: page1.elements["overnight-note-dismiss"].hidden,
  text: page1.elements["overnight-note-offer"].textContent
}};

apply(DEADLINE + 86400000);
out.afterDeadline = {{
  noteHidden: page1.elements["overnight-note"].hidden,
  btnHidden: page1.elements["overnight-note-dismiss"].hidden,
  text: page1.elements["overnight-note-offer"].textContent
}};

// 3. Dismiss via Hide button
apply(DEADLINE - 1000);
page1.elements["overnight-note-dismiss"].click();
out.afterClick = {{
  noteHidden: page1.elements["overnight-note"].hidden,
  stored: sharedStore["ward.overnightNote.dismissed.v1"] || null
}};

// 4. Simulated page reload with persisted localStorage before and after deadline
var reloadBefore = runPage({{ nowMs: DEADLINE - 1000, store: sharedStore }});
out.revisitBefore = {{
  noteHidden: reloadBefore.elements["overnight-note"].hidden
}};
var reloadAfter = runPage({{ nowMs: DEADLINE + 1000, store: sharedStore }});
out.revisitAfter = {{
  noteHidden: reloadAfter.elements["overnight-note"].hidden
}};

// 5. Restricted storage (localStorage throws) fails safe
var blocked = runPage({{ nowMs: DEADLINE - 1000, throwStorage: true }});
out.storageBlockedBefore = {{
  noteHidden: blocked.elements["overnight-note"].hidden,
  btnHidden: blocked.elements["overnight-note-dismiss"].hidden,
  text: blocked.elements["overnight-note-offer"].textContent
}};
blocked.elements["overnight-note-dismiss"].click();
out.storageBlockedAfterClick = {{
  noteHidden: blocked.elements["overnight-note"].hidden
}};

{emit_fn}(JSON.stringify(out));
"""
    with tempfile.TemporaryDirectory(prefix="ward-promo-js-") as tmp:
        script_path = pathlib.Path(tmp) / "probe.js"
        script_path.write_text(harness, encoding="utf-8")
        proc = subprocess.run(
            [*base_cmd, str(script_path)],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if proc.returncode != 0:
            raise AssertionError(
                f"JS probe failed (rc={proc.returncode}):\nstdout={proc.stdout}\nstderr={proc.stderr}"
            )
        return json.loads(proc.stdout.strip())


class LidnightPromoNoticeTests(unittest.TestCase):
    def test_landing_overnight_note_static_structure_single_line_and_guards(self) -> None:
        html = LANDING_HTML.read_text(encoding="utf-8")

        # Exactly one Lidnight link on the entire landing page, never in #hero-install
        all_links = re.findall(r"https://lidnight\.app/[^\s\"'<>]+", html)
        self.assertEqual(
            all_links,
            [LIDNIGHT_BUY_URL],
            msg=f"docs/index.html must contain exactly 1 Lidnight link, found: {all_links!r}",
        )
        hero_match = re.search(
            r'<section\b[^>]*\bid="hero-install"[^>]*>(.*?)</section>',
            html,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(hero_match)
        assert hero_match is not None
        self.assertNotIn("lidnight.app", hero_match.group(1))

        # #overnight-note section structure: 1 <p>, offer span with normal fallback (no promo in static HTML), dismiss button
        note_match = re.search(
            r'<section\b[^>]*\bid="overnight-note"[^>]*>(.*?)</section>',
            html,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(note_match, msg="missing #overnight-note section in docs/index.html")
        assert note_match is not None
        note_html = note_match.group(1)

        paragraphs = re.findall(r"<p\b[^>]*>.*?</p>", note_html, flags=re.DOTALL)
        self.assertEqual(len(paragraphs), 1, msg="#overnight-note must stay a single <p> line")
        self.assertIn('id="overnight-note-offer"', note_html)
        self.assertIn("($9.99 one-time purchase)", note_html)
        self.assertNotIn("half price", note_html.lower(), msg="static HTML must keep normal fallback copy")
        self.assertNotIn("50% off", note_html.lower(), msg="static HTML must keep normal fallback copy")
        self.assertIn('id="overnight-note-dismiss"', note_html)
        self.assertIn(f'href="{LIDNIGHT_BUY_URL}"', note_html)
        self.assertNotIn("white-space:nowrap", note_html.replace(" ", "").lower())

        # Inline script uses exact UTC deadline, requested half-price wording, localStorage opt-out,
        # and zero countdown pressure or discount codes
        self.assertIn(DEADLINE_ISO_UTC, html, msg=f"missing deadline {DEADLINE_ISO_UTC} in docs/index.html")
        self.assertIn(
            EXPECTED_HALF_PRICE_PHRASE,
            html,
            msg=f"missing required half-price phrase {EXPECTED_HALF_PRICE_PHRASE!r} in docs/index.html",
        )
        self.assertIn("localStorage", html, msg="missing localStorage persistence for dismiss button")
        self.assertNotRegex(
            html.lower(),
            r"\bsetinterval\b|\bcountdown\b|\bdays?\s+left\b|\bhours?\s+left\b",
            msg="ward-0081: countdown pressure UI is forbidden",
        )
        self.assertNotRegex(
            html.lower(),
            r"\b(?:promo|discount|coupon)\s+code\b",
            msg="discount/coupon code wording is forbidden in #overnight-note",
        )
        self.assertNotRegex(
            html,
            r"\bward[\s-]+pro\b",
            msg="ward-0088: unreleased 'ward Pro' wording is forbidden",
        )

    def test_landing_overnight_note_js_before_after_deadline_and_dismiss(self) -> None:
        html = LANDING_HTML.read_text(encoding="utf-8")
        inline_js = _extract_inline_script(html)
        res = _run_inline_script_probe(inline_js)

        self.assertEqual(res["parsedDeadlineMs"], DEADLINE_MS)
        self.assertTrue(res["hasApply"], msg=f"missing __wardApplyOvernightNote helper: {res}")

        # 1 second before deadline (2027-01-16T07:59:59Z) and 1ms before deadline:
        # half-price copy with exact required UTC phrasing + visible Hide button
        for key in ("oneSecBefore", "oneMsBefore"):
            before = res[key]
            with self.subTest(phase=key):
                self.assertFalse(before["noteHidden"], msg=f"note should be visible at {key}: {before}")
                self.assertFalse(before["btnHidden"], msg=f"Hide button should be visible at {key}: {before}")
                self.assertIn(EXPECTED_HALF_PRICE_PHRASE, before["text"])
                self.assertIn("one-time purchase", before["text"])
                self.assertNotIn("50% off", before["text"].lower())
                self.assertNotIn("17:00 KST", before["text"])

        # Exact deadline (2027-01-16T08:00:00Z) and 1 day after: automatically reverts to normal wording
        for key in ("atDeadline", "afterDeadline"):
            state = res[key]
            with self.subTest(phase=key):
                self.assertFalse(state["noteHidden"], msg=f"note should remain visible at {key}: {state}")
                self.assertEqual(state["text"], "($9.99 one-time purchase)")
                self.assertNotIn("50% off", state["text"].lower())
                self.assertNotIn("half price", state["text"].lower())

        # Clicking Hide hides immediately, persists in localStorage, and stays hidden on revisit
        self.assertTrue(res["afterClick"]["noteHidden"], msg=f"Hide click did not hide note: {res['afterClick']}")
        self.assertEqual(
            res["afterClick"]["stored"],
            "1",
            msg=f"Hide click did not persist to localStorage: {res['afterClick']}",
        )
        self.assertTrue(res["revisitBefore"]["noteHidden"], msg="note reappeared before deadline after dismiss")
        self.assertTrue(res["revisitAfter"]["noteHidden"], msg="note reappeared after deadline after dismiss")

        # Restricted storage fails safe without crashing
        blocked_before = res["storageBlockedBefore"]
        self.assertFalse(blocked_before["noteHidden"])
        self.assertFalse(blocked_before["btnHidden"])
        self.assertIn(EXPECTED_HALF_PRICE_PHRASE, blocked_before["text"])
        self.assertTrue(res["storageBlockedAfterClick"]["noteHidden"])

    def test_overnight_note_390px_no_horizontal_overflow(self) -> None:
        html = LANDING_HTML.read_text(encoding="utf-8")
        probe_script = (
            "<script>"
            "(function () {"
            f"  if (typeof window.__wardApplyOvernightNote === 'function') {{"
            f"    window.__wardApplyOvernightNote({DEADLINE_MS - 1000});"
            "  }"
            "  var note = document.getElementById('overnight-note');"
            "  var offer = document.getElementById('overnight-note-offer');"
            "  var btn = document.getElementById('overnight-note-dismiss');"
            "  var nr = note ? note.getBoundingClientRect() : null;"
            "  var br = btn ? btn.getBoundingClientRect() : null;"
            "  var out = {"
            "    overflowX: document.documentElement.scrollWidth > window.innerWidth,"
            "    scrollWidth: document.documentElement.scrollWidth,"
            "    innerWidth: window.innerWidth,"
            "    noteHidden: note ? note.hidden : null,"
            "    noteScrollWidth: note ? Math.ceil(note.scrollWidth) : null,"
            "    noteClientWidth: note ? Math.floor(note.clientWidth) : null,"
            "    noteRight: nr ? Math.round(nr.right) : null,"
            "    offerText: offer ? offer.textContent : null,"
            "    btnHidden: btn ? btn.hidden : null,"
            "    btnRight: br ? Math.round(br.right) : null"
            "  };"
            "  var pre = document.createElement('pre');"
            "  pre.id = 'ward-overnight-390-probe';"
            "  pre.textContent = JSON.stringify(out);"
            "  document.body.appendChild(pre);"
            "})();"
            "</script>"
        )
        helper = _load_landing_test_helper()
        metrics = helper._run_chrome_probe(html, probe_script, "ward-overnight-390-probe", "390,844")
        if metrics is None:
            self.skipTest("no usable headless Chrome/Chromium available for 390px viewport geometry check")
        self.assertFalse(metrics["overflowX"], msg=f"horizontal overflow at 390x844: {metrics}")
        self.assertLessEqual(
            metrics["scrollWidth"],
            metrics["innerWidth"],
            msg=f"document horizontal overflow at 390x844: {metrics}",
        )
        self.assertFalse(metrics["noteHidden"], msg=f"#overnight-note unexpectedly hidden at 390x844: {metrics}")
        self.assertIn(EXPECTED_HALF_PRICE_PHRASE, metrics["offerText"] or "")
        self.assertLessEqual(
            metrics["noteScrollWidth"],
            metrics["noteClientWidth"],
            msg=f"#overnight-note clipped horizontally at 390x844: {metrics}",
        )
        self.assertLessEqual(
            metrics["noteRight"],
            metrics["innerWidth"],
            msg=f"#overnight-note overflows 390px width: {metrics}",
        )
        self.assertFalse(metrics["btnHidden"], msg=f"#overnight-note-dismiss hidden at 390x844: {metrics}")
        self.assertLessEqual(
            metrics["btnRight"],
            metrics["innerWidth"],
            msg=f"#overnight-note-dismiss overflows 390px width: {metrics}",
        )

    def test_readme_single_line_lidnight_half_price_and_opt_out(self) -> None:
        text = README_MD.read_text(encoding="utf-8")
        matching_lines = [
            (idx + 1, line)
            for idx, line in enumerate(text.splitlines())
            if "lidnight.app" in line.lower()
        ]
        self.assertEqual(
            len(matching_lines),
            1,
            msg=f"README.md must contain exactly 1 Lidnight line, found: {matching_lines!r}",
        )
        lineno, line = matching_lines[0]
        self.assertIn(LIDNIGHT_BUY_URL, line, msg=f"README.md:{lineno} missing buy URL")
        self.assertIn("free (MIT)", line)
        self.assertIn("separate Mac app", line)
        self.assertRegex(
            line.lower(),
            r"50%\s+off|half\s+price",
            msg=f"README.md:{lineno} missing half-price wording: {line!r}",
        )
        self.assertIn("17:00 KST", line, msg=f"README.md:{lineno} missing 17:00 KST deadline: {line!r}")
        self.assertIn("WARD_NO_PROMO=1", line, msg=f"README.md:{lineno} missing WARD_NO_PROMO=1 opt-out: {line!r}")
        self.assertIn("--no-promo", line, msg=f"README.md:{lineno} missing --no-promo opt-out: {line!r}")
        self.assertNotIn("ward pro", line.lower(), msg="ward-0088: README must not mention ward Pro")


if __name__ == "__main__":
    unittest.main(verbosity=2)
