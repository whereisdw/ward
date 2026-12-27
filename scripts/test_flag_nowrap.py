#!/usr/bin/env python3
"""Offline regression test ensuring all CLI flags outside pre/script/style are nowrap-protected."""

from __future__ import annotations

from html.parser import HTMLParser
import json
import pathlib
import re
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
DOCS_DIR = REPO_ROOT / "docs"

MAX_FLAG_LEN = 24

_STYLE_RE = re.compile(r"<style\b[^>]*>(.*?)</style>", flags=re.DOTALL | re.IGNORECASE)
_FLAG_CSS_RE = re.compile(
    r"code\.flag\s*,\s*\.flag\s*\{[^}]*"
    r"white-space:\s*nowrap;[^}]*"
    r"overflow-wrap:\s*normal;[^}]*"
    r"word-break:\s*normal;",
    flags=re.DOTALL,
)
_FLAG_TOKEN_RE = re.compile(
    r'(?:(?<=^)|(?<=[\s(\["\'`/]))'
    r"(--[A-Za-z][A-Za-z0-9-]*|--|-[A-Za-z][A-Za-z0-9]*)"
    r'(?=$|[\s)\]"\'`.,;:?!/=])'
)
_JSON_LD_RE = re.compile(
    r'<script\s+type=["\']application/ld\+json["\']\s*>(.*?)</script>',
    flags=re.DOTALL | re.IGNORECASE,
)
_FLAG_SPAN_RE = re.compile(r'<span\s+class="[^"]*\bflag\b[^"]*">([^<]*)</span>')


def strip_flag_spans(doc_html: str) -> str:
    """Unwrap <span class="flag">...</span> wrappers without altering any other markup or text."""
    return _FLAG_SPAN_RE.sub(r"\1", doc_html)

_SKIP_TAGS = {"head", "script", "style", "pre"}
_BOUNDARY_TAGS = {
    "address", "article", "aside", "blockquote", "br", "button", "dd", "details",
    "div", "dl", "dt", "fieldset", "figcaption", "figure", "footer", "form",
    "h1", "h2", "h3", "h4", "h5", "h6", "header", "hr", "input", "li", "main",
    "nav", "ol", "p", "pre", "section", "select", "summary", "table", "tbody",
    "td", "textarea", "tfoot", "th", "thead", "tr", "ul",
}
_VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
    "param", "source", "track", "wbr",
}


class _VisibleFlagParser(HTMLParser):
    """Parse visible HTML outside head/pre/script/style, tracking .flag protection."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_stack: list[str] = []
        self._open_stack: list[tuple[str, bool]] = []
        self._unprotected_buf: list[str] = []
        self._unprotected_line: int = 1
        self.unprotected_segments: list[tuple[int, str]] = []
        self._flag_buf: list[str] | None = None
        self._flag_line: int = 1
        self.flag_texts: list[tuple[int, str]] = []

    def _flush_unprotected(self) -> None:
        if self._unprotected_buf:
            self.unprotected_segments.append(
                (self._unprotected_line, "".join(self._unprotected_buf))
            )
            self._unprotected_buf = []

    def _in_flag(self) -> bool:
        return any(is_flag for _, is_flag in self._open_stack)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag in _SKIP_TAGS:
            self._flush_unprotected()
            self._skip_stack.append(tag)
            return
        if self._skip_stack:
            return
        if tag in _BOUNDARY_TAGS:
            self._flush_unprotected()
        if tag in _VOID_TAGS:
            return
        attr_map = dict(attrs)
        classes = (attr_map.get("class") or "").split()
        is_flag = "flag" in classes
        if is_flag:
            if not self._in_flag():
                self._unprotected_buf.append(" ")
                self._flag_buf = []
                self._flag_line = self.getpos()[0]
        self._open_stack.append((tag, is_flag))

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if self._skip_stack:
            if self._skip_stack[-1] == tag:
                self._skip_stack.pop()
            return
        if tag in _BOUNDARY_TAGS:
            self._flush_unprotected()
        for i in range(len(self._open_stack) - 1, -1, -1):
            if self._open_stack[i][0] == tag:
                _, was_flag = self._open_stack.pop(i)
                if was_flag and not self._in_flag():
                    if self._flag_buf is not None:
                        self.flag_texts.append((self._flag_line, "".join(self._flag_buf)))
                        self._flag_buf = None
                    self._unprotected_buf.append(" ")
                break

    def handle_data(self, data: str) -> None:
        if self._skip_stack:
            return
        if self._in_flag():
            if self._flag_buf is not None:
                self._flag_buf.append(data)
            return
        if not self._unprotected_buf:
            self._unprotected_line = self.getpos()[0]
        self._unprotected_buf.append(data)

    def close(self) -> None:
        super().close()
        self._flush_unprotected()


class _ContentSnapshotParser(HTMLParser):
    """Extract visible text, links, and pre/copy-target text to verify zero content drift."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_stack: list[str] = []
        self._in_pre = False
        self._in_copy_target_depth = 0
        self._pre_buf: list[str] = []
        self._copy_buf: list[str] = []
        self.visible_text: list[str] = []
        self.links: list[str] = []
        self.pre_blocks: list[str] = []
        self.copy_targets: dict[str, str] = {}
        self._current_copy_id: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        attr_map = dict(attrs)
        if tag in {"head", "script", "style"}:
            self._skip_stack.append(tag)
            return
        if self._skip_stack:
            return
        if tag == "a" and attr_map.get("href") is not None:
            self.links.append(attr_map["href"] or "")
        if tag == "pre":
            self._in_pre = True
            self._pre_buf = []
        if attr_map.get("id") and (attr_map["id"] or "").endswith("-cmd"):
            self._current_copy_id = attr_map["id"]
            self._in_copy_target_depth = 1
            self._copy_buf = []
        elif self._in_copy_target_depth > 0 and tag not in _VOID_TAGS:
            self._in_copy_target_depth += 1

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if self._skip_stack:
            if self._skip_stack[-1] == tag:
                self._skip_stack.pop()
            return
        if tag == "pre" and self._in_pre:
            self.pre_blocks.append("".join(self._pre_buf))
            self._in_pre = False
            self._pre_buf = []
        if self._in_copy_target_depth > 0:
            self._in_copy_target_depth -= 1
            if self._in_copy_target_depth == 0 and self._current_copy_id is not None:
                self.copy_targets[self._current_copy_id] = "".join(self._copy_buf).strip()
                self._current_copy_id = None
                self._copy_buf = []

    def handle_data(self, data: str) -> None:
        if self._skip_stack:
            return
        self.visible_text.append(data)
        if self._in_pre:
            self._pre_buf.append(data)
        if self._in_copy_target_depth > 0:
            self._copy_buf.append(data)


def snapshot_page_invariants(doc_html: str) -> dict[str, object]:
    """Capture visible text, JSON-LD, links, and copyable commands independent of .flag spans."""
    parser = _ContentSnapshotParser()
    parser.feed(doc_html)
    parser.close()
    json_ld = [json.loads(block) for block in _JSON_LD_RE.findall(doc_html)]
    return {
        "visible_text": "".join(parser.visible_text),
        "json_ld": json_ld,
        "links": parser.links,
        "pre_blocks": parser.pre_blocks,
        "copy_targets": parser.copy_targets,
    }


def has_flag_nowrap_css(doc_html: str) -> bool:
    """Return True if <style> defines code.flag, .flag nowrap rule."""
    return any(_FLAG_CSS_RE.search(css) for css in _STYLE_RE.findall(doc_html))


def find_flag_nowrap_violations(doc_html: str, page_label: str) -> list[str]:
    """Return all CSS, unprotected-flag, and overwide-.flag violations for one HTML page."""
    violations: list[str] = []
    if not has_flag_nowrap_css(doc_html):
        violations.append(
            f"{page_label}: missing CSS rule `code.flag, .flag {{ white-space: nowrap; overflow-wrap: normal; word-break: normal; }}`"
        )

    parser = _VisibleFlagParser()
    parser.feed(doc_html)
    parser.close()

    for lineno, segment in parser.unprotected_segments:
        hits = _FLAG_TOKEN_RE.findall(segment)
        if hits:
            preview = " ".join(segment.split())[:100]
            violations.append(
                f"{page_label}:{lineno}: unprotected CLI flag(s) {hits} in {preview!r}"
            )

    if not parser.flag_texts:
        violations.append(f"{page_label}: expected at least one .flag element")

    for lineno, flag_text in parser.flag_texts:
        stripped = flag_text.strip()
        if len(stripped) > MAX_FLAG_LEN:
            violations.append(
                f"{page_label}:{lineno}: .flag too wide for 390px ({len(stripped)} > {MAX_FLAG_LEN} chars): {stripped!r}"
            )

    return violations


def collect_all_docs_pages(docs_dir: pathlib.Path = DOCS_DIR) -> list[pathlib.Path]:
    """Return docs/index.html followed by all docs/*/index.html in sorted order."""
    pages: list[pathlib.Path] = []
    landing = docs_dir / "index.html"
    if landing.is_file():
        pages.append(landing)
    pages.extend(sorted(docs_dir.glob("*/index.html")))
    return pages


class FlagNowrapTests(unittest.TestCase):
    def test_all_docs_pages_protect_every_visible_flag_without_overwide_nowrap(self) -> None:
        pages = collect_all_docs_pages(DOCS_DIR)
        self.assertGreaterEqual(
            len(pages), 15, msg=f"expected landing + 14 guides, found {len(pages)}"
        )
        all_violations: list[str] = []
        for path in pages:
            label = str(path.relative_to(REPO_ROOT))
            doc_html = path.read_text(encoding="utf-8")
            all_violations.extend(find_flag_nowrap_violations(doc_html, label))
        self.assertEqual(all_violations, [], msg="\n".join(all_violations))

    def test_detector_catches_unwrapped_flags_missing_css_and_overwide_nowrap(self) -> None:
        base_css = (
            "<style>"
            "code { overflow-wrap: anywhere; word-break: break-word; } "
            "code.flag, .flag { white-space: nowrap; overflow-wrap: normal; word-break: normal; }"
            "</style>"
        )

        # 1. Clean page with wrapped flags, comments, attributes, pre/script/style, hyphenated prose
        clean_html = f"""<!doctype html>
<html>
<head>
  <title>Guide --since-last</title>
  <meta name="description" content="Use --days 30 and -g safely">
  {base_css}
</head>
<body>
  <!-- comment with --since-last and -f should be ignored -->
  <p title="run --days 30">Read-only <code>!</code>-prefixed checks for <code>last-audit.json</code>.</p>
  <p>Run <code>ward audit <span class="flag">--since-last</span></code>, <code>git checkout <span class="flag">--</span> file</code>, <code>mise use <span class="flag">-g</span></code>, <code>grep <span class="flag">-l</span></code>, and <code>git clean <span class="flag">-f</span></code>.</p>
  <pre><code>cargo install --git https://github.com/whereisdw/ward</code></pre>
  <script>var x = "--since-last -g -l -f --";</script>
</body>
</html>"""
        self.assertEqual(find_flag_nowrap_violations(clean_html, "clean"), [])

        # 2. Missing CSS rule fails
        no_css = clean_html.replace(base_css, "<style>code { overflow-wrap: anywhere; }</style>")
        hits = find_flag_nowrap_violations(no_css, "no-css")
        self.assertTrue(any("missing CSS rule" in h for h in hits), msg=hits)

        # 3. Unwrapped flags in <code> or plain text fail (including --, -g, -l, -f)
        unwrapped_cases = (
            ("double_dash_separator", "<p><code>git checkout -- path</code></p>", "--"),
            ("short_g_in_code", "<p><code>mise use -g aqua:whereisdw/ward</code></p>", "-g"),
            ("short_l_in_code", "<p><code>-l</code> prints filenames</p>", "-l"),
            ("short_f_in_code", "<p><code>git clean -f</code></p>", "-f"),
            ("long_flag_in_heading", "<h2>Run daily --since-last checks</h2>", "--since-last"),
            ("long_flag_in_strong", "<p><strong>Install with cargo install --git?</strong></p>", "--git"),
            ("long_flag_in_label", '<p class="cmd-label">explicit (or --days 30)</p>', "--days"),
        )
        for case_name, snippet, expected_token in unwrapped_cases:
            with self.subTest(unwrapped_case=case_name):
                sample = (
                    f"<html><head>{base_css}</head><body>"
                    f'{snippet}<p><span class="flag">--ok</span></p></body></html>'
                )
                hits = find_flag_nowrap_violations(sample, case_name)
                self.assertTrue(
                    any(expected_token in h for h in hits),
                    msg=f"{case_name}: expected {expected_token!r} violation, got {hits}",
                )

        # 4. Overwide .flag wrapping an entire command fails
        overwide = (
            f"<html><head>{base_css}</head><body>"
            '<p><code class="flag">cargo install --git https://github.com/whereisdw/ward</code></p>'
            "</body></html>"
        )
        hits = find_flag_nowrap_violations(overwide, "overwide")
        self.assertTrue(any("too wide for 390px" in h for h in hits), msg=hits)

    def test_wrapping_flags_with_span_preserves_visible_text_json_ld_links_and_copy(self) -> None:
        before = """<!doctype html>
<html>
<head>
  <script type="application/ld+json">{"@type":"FAQPage","mainEntity":[{"name":"Run --since-last?"}]}</script>
</head>
<body>
  <p><a href="../daily/">Guide</a>: <code id="daily-cmd">ward audit --since-last</code></p>
  <p>Short flags: <code>--</code>, <code>-g</code>, <code>-l</code>, <code>-f</code>.</p>
  <pre><code>ward audit --days 30</code></pre>
</body>
</html>"""
        after = (
            before.replace("--since-last</code>", '<span class="flag">--since-last</span></code>')
            .replace("<code>--</code>", '<code><span class="flag">--</span></code>')
            .replace("<code>-g</code>", '<code><span class="flag">-g</span></code>')
            .replace("<code>-l</code>", '<code><span class="flag">-l</span></code>')
            .replace("<code>-f</code>", '<code><span class="flag">-f</span></code>')
        )
        self.assertEqual(snapshot_page_invariants(before), snapshot_page_invariants(after))

    def test_landing_page_chrome_probes_receive_unmodified_flag_dom(self) -> None:
        import importlib.util
        from unittest import mock

        spec = importlib.util.spec_from_file_location(
            "ward_test_landing_page", REPO_ROOT / "scripts" / "test_landing_page.py"
        )
        assert spec is not None and spec.loader is not None
        test_landing_page = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(test_landing_page)

        raw_landing = (DOCS_DIR / "index.html").read_text(encoding="utf-8")
        self.assertIn('<span class="flag">', raw_landing)

        case = test_landing_page.LandingPageTests()
        probe_callers = (
            ("hero_1280x900", case.test_hero_key_elements_fit_above_1280x900_fold),
            ("copy_failure", case.test_copy_text_does_not_show_copied_on_failure),
            ("mobile_390x844", case.test_mobile_install_command_not_clipped_and_no_overflow),
        )
        for label, method in probe_callers:
            with self.subTest(probe_caller=label):
                captured: list[str] = []

                def fake_probe(html_arg: str, *_args, **_kwargs):
                    captured.append(html_arg)
                    return None

                with mock.patch.object(case, "_run_chrome_probe", side_effect=fake_probe):
                    with self.assertRaises(unittest.SkipTest):
                        method()
                self.assertEqual(len(captured), 1, msg=f"{label}: expected 1 _run_chrome_probe call")
                self.assertEqual(
                    captured[0],
                    raw_landing,
                    msg=f"{label}: _run_chrome_probe must receive unmodified docs/index.html with <span class=\"flag\">",
                )


if __name__ == "__main__":
    unittest.main(verbosity=2)
