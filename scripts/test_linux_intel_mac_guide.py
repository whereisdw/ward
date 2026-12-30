#!/usr/bin/env python3
"""Verify docs/linux-intel-mac-cargo-audit/index.html install paths, 7-day default, and write disclosures."""

from __future__ import annotations

import html
import json
import pathlib
import re
import unittest

from scripts.test_default_window_docs import _find_line_violations
from scripts.test_truthful_write_claims import FORBIDDEN_WRITE_PATTERNS, _plain_text

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
GUIDE_PATH = REPO_ROOT / "docs" / "linux-intel-mac-cargo-audit" / "index.html"
README_PATH = REPO_ROOT / "README.md"
MAIN_RS_PATH = REPO_ROOT / "src" / "main.rs"


def _extract_section(doc_html: str, section_id: str) -> str:
    match = re.search(
        rf'<section\s+id="{re.escape(section_id)}">(.*?)</section>',
        doc_html,
        re.DOTALL,
    )
    if not match:
        raise AssertionError(f'Missing <section id="{section_id}"> in {GUIDE_PATH.name}')
    return match.group(1)


def _collect_default_window_violations(doc_html: str) -> list[str]:
    violations: list[str] = []
    for lineno, line in enumerate(doc_html.splitlines(), 1):
        for label in _find_line_violations(line):
            violations.append(f"line {lineno} ({label}): {line.strip()}")
    return violations


def _html_to_plain_text(doc_html: str) -> str:
    text = re.sub(r"<[^>]+>", " ", doc_html)
    text = text.replace("`", "")
    return " ".join(text.split())


def _find_forbidden_write_claims(plain_text: str) -> list[str]:
    hits: list[str] = []
    for pattern, reason in FORBIDDEN_WRITE_PATTERNS:
        match = pattern.search(plain_text)
        if match is not None:
            hits.append(f"{reason} (matched {match.group(0)!r})")
    return hits


class LinuxIntelMacGuideTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = GUIDE_PATH.read_text(encoding="utf-8")
        cls.plain_text = _plain_text(GUIDE_PATH)
        cls.readme = README_PATH.read_text(encoding="utf-8")
        cls.main_rs = MAIN_RS_PATH.read_text(encoding="utf-8")
        cls.install_section = _extract_section(cls.html, "cargo-install")
        cls.commands_section = _extract_section(cls.html, "linux-intel-commands")
        cls.inspect_section = _extract_section(cls.html, "what-ward-inspects")

    def test_four_install_paths_including_mise_match_readme(self) -> None:
        install_commands = [
            "cargo install --git https://github.com/whereisdw/ward",
            "curl -fsSL https://github.com/whereisdw/ward/releases/latest/download/install.sh | sh",
            "brew install whereisdw/ward/ward",
            "mise use -g aqua:whereisdw/ward",
        ]
        for cmd in install_commands:
            self.assertIn(
                f"<pre><code>{cmd}</code></pre>",
                self.install_section,
                f"Expected install command block `{cmd}` in #cargo-install",
            )
            self.assertIn(
                cmd,
                self.readme,
                f"Expected install command `{cmd}` to stay aligned with README.md",
            )

        for token in (
            "Apple Silicon macOS",
            "mise 2026.12.18+",
            "aqua-registry v4.611.0",
            "~/.config/mise/config.toml",
        ):
            self.assertIn(
                token,
                self.install_section,
                f"Missing mise install detail `{token}` in #cargo-install",
            )

    def test_cargo_first_and_apple_silicon_brew_before_curl_in_install_and_faq(self) -> None:
        cargo_cmd = "cargo install --git https://github.com/whereisdw/ward"
        brew_cmd = "brew install whereisdw/ward/ward"
        curl_cmd = "curl -fsSL https://github.com/whereisdw/ward/releases/latest/download/install.sh | sh"
        mise_cmd = "mise use -g aqua:whereisdw/ward"

        # 1. #cargo-install keeps cargo install --git first, then Apple Silicon Homebrew before curl
        cargo_pos = self.install_section.index(f"<pre><code>{cargo_cmd}</code></pre>")
        brew_pos = self.install_section.index(f"<pre><code>{brew_cmd}</code></pre>")
        curl_pos = self.install_section.index(f"<pre><code>{curl_cmd}</code></pre>")
        mise_pos = self.install_section.index(f"<pre><code>{mise_cmd}</code></pre>")
        self.assertLess(cargo_pos, brew_pos, "#cargo-install must lead with cargo install --git")
        self.assertLess(brew_pos, curl_pos, "#cargo-install must list Apple Silicon Homebrew before curl")
        self.assertLess(curl_pos, mise_pos, "#cargo-install must list curl fallback before mise")

        install_plain = " ".join(
            html.unescape(re.sub(r"<[^>]+>", "", self.install_section)).split()
        )
        for token in (
            "Apple Silicon Macs only.",
            "brew does not run an audit for you, so run ward audit next",
            "Without Homebrew",
            "runs your first ward audit automatically",
            "inspect install.sh",
        ):
            self.assertIn(token, install_plain, f"#cargo-install missing {token!r}")

        # 2. Both JSON-LD FAQPage Q1 and visible #faq Q1 match and put brew before curl
        scripts = re.findall(
            r'<script\s+type="application/ld\+json">\s*(.*?)\s*</script>',
            self.html,
            re.DOTALL,
        )
        faq_blocks = [
            data for s in scripts if (data := json.loads(s)).get("@type") == "FAQPage"
        ]
        self.assertEqual(len(faq_blocks), 1)
        first_ld_answer = faq_blocks[0]["mainEntity"][0]["acceptedAnswer"]["text"]
        self.assertIn(brew_cmd, first_ld_answer)
        self.assertIn(curl_cmd, first_ld_answer)
        self.assertLess(
            first_ld_answer.index(brew_cmd),
            first_ld_answer.index(curl_cmd),
            "FAQPage JSON-LD Q1 must put brew before curl",
        )
        for token in (
            "does not run an audit automatically, so run ward audit next",
            "Without Homebrew",
            "runs your first ward audit automatically",
        ):
            self.assertIn(token, first_ld_answer, f"FAQPage JSON-LD Q1 missing {token!r}")

        faq_sec = _extract_section(self.html, "faq")
        first_p_match = re.search(r"<p>(.*?)</p>", faq_sec, re.DOTALL)
        self.assertIsNotNone(first_p_match, "Expected first <p> in #faq")
        first_visible_faq = " ".join(
            html.unescape(re.sub(r"<[^>]+>", "", first_p_match.group(1))).split()
        )
        self.assertIn(first_ld_answer, first_visible_faq)
        self.assertLess(
            first_visible_faq.index(brew_cmd),
            first_visible_faq.index(curl_cmd),
            "Visible #faq Q1 must put brew before curl",
        )

    def test_default_7_day_window_and_wider_history_hint_match_main_rs(self) -> None:
        self.assertIn("const DEFAULT_DAYS: u64 = 7;", self.main_rs)
        self.assertIn("const WIDER_HISTORY_DAYS: u64 = 30;", self.main_rs)
        self.assertIn("Older history? Try: ward audit --days 30", self.main_rs)

        commands_plain = " ".join(
            html.unescape(re.sub(r"<[^>]+>", "", self.commands_section)).split()
        )
        for token in (
            "7-day default",
            "last 7 days",
            "ward audit --days 7",
            "ward audit --days 30",
            "Older history? Try: ward audit --days 30",
            "default text output",
            "under 30 days",
        ):
            self.assertIn(
                token,
                commands_plain,
                f"Missing 7-day default / --days 30 hint token `{token}` in #linux-intel-commands",
            )
        for html_token in (
            '<code class="flag">--json</code>',
            '<code class="flag">--share</code>',
            '<code class="flag">--since-last</code>',
        ):
            self.assertIn(
                html_token,
                self.commands_section,
                f"Missing flag-protected token `{html_token}` in #linux-intel-commands",
            )

        violations = _collect_default_window_violations(self.html)
        self.assertEqual(
            violations,
            [],
            f"Found stale 30-day default or redundant --days 7 phrasing: {violations}",
        )

    def test_truthful_local_write_disclosure_includes_mise_config(self) -> None:
        write_violations = _find_forbidden_write_claims(self.plain_text)
        self.assertEqual(
            write_violations,
            [],
            f"Forbidden write claims found in plain text of {GUIDE_PATH.name}: {write_violations}",
        )

        note_match = re.search(r'<p class="note">(.*?)</p>', self.install_section, re.DOTALL)
        self.assertIsNotNone(note_match, "Expected .note disclosure paragraph in #cargo-install")
        note = note_match.group(1)
        note_plain = " ".join(html.unescape(re.sub(r"<[^>]+>", "", note)).split())

        for token in (
            "zero network calls",
            "zero telemetry",
            "~/.cargo/bin/ward",
            "~/.zshrc",
            "mise use -g",
            "~/.config/mise/config.toml",
            "~/.local/state/ward/last-audit.json",
            "ward audit --since-last",
        ):
            self.assertIn(
                token,
                note_plain,
                f"Read-only guarantee note must disclose `{token}`",
            )

    def test_regression_detectors_catch_multiline_and_tag_wrapped_violations(self) -> None:
        window_cases = (
            (
                "stale_last_30_days_alongside_days_30_line",
                "<p>Try <code>ward audit --days 30</code>.</p>\n<p>Scans the last 30 days by default.</p>",
                True,
            ),
            (
                "stale_30_day_alongside_days_30_line",
                "ward audit --days 30\n<p>Read-only 30-day audit.</p>",
                True,
            ),
            (
                "stale_default_code_30_alongside_days_30_line",
                "ward audit --days 30\n<p>Uses default <code>30</code> window.</p>",
                True,
            ),
            (
                "redundant_days_7_comment_alongside_days_30_line",
                "ward audit --days 30\nward audit --days 7 # scan the last 7 days",
                True,
            ),
            (
                "explicit_days_30_same_line_allowed",
                "ward audit --days 30 # widen the scan to the last 30 days\nward audit # last 7 days",
                False,
            ),
        )
        for name, sample, expect_violation in window_cases:
            with self.subTest(window_case=name):
                hits = _collect_default_window_violations(sample)
                self.assertEqual(bool(hits), expect_violation, msg=f"{sample!r} -> {hits}")

        write_cases = (
            (
                "tag_wrapped_only_since_last_writes",
                "<p>Only <code>--since-last</code> writes to disk.</p>",
                True,
            ),
            (
                "tag_wrapped_only_ward_audit_since_last_writes",
                "<p>Only <code>ward audit --since-last</code> writes a file.</p>",
                True,
            ),
            (
                "tag_wrapped_zero_writes",
                "<p>Guaranteed <strong>zero</strong> writes on your machine.</p>",
                True,
            ),
            (
                "tag_wrapped_unqualified_no_writes",
                "<p>Performs <em>no</em> writes at all.</p>",
                True,
            ),
            (
                "scoped_no_writes_during_audit_allowed",
                "<p>Performs <em>no</em> writes during audit; install updates <code>~/.zshrc</code>.</p>",
                False,
            ),
        )
        for name, sample, expect_violation in write_cases:
            with self.subTest(write_case=name):
                hits = _find_forbidden_write_claims(_html_to_plain_text(sample))
                self.assertEqual(bool(hits), expect_violation, msg=f"{sample!r} -> {hits}")

    def test_scan_targets_and_static_scope_preserved(self) -> None:
        for token in (
            "~/.claude/projects/**/*.jsonl",
            "~/.codex/sessions/**/*.jsonl",
            "[masked]",
            "Static log analysis only",
        ):
            self.assertIn(
                token,
                self.inspect_section,
                f"Missing scan scope detail `{token}` in #what-ward-inspects",
            )

    def test_faq_page_json_ld_and_visible_faq_section(self) -> None:
        scripts = re.findall(
            r'<script\s+type="application/ld\+json">\s*(.*?)\s*</script>',
            self.html,
            re.DOTALL,
        )
        faq_blocks = [
            data for s in scripts if (data := json.loads(s)).get("@type") == "FAQPage"
        ]
        self.assertEqual(len(faq_blocks), 1, "Expected exactly 1 FAQPage JSON-LD block")
        faq_ld = faq_blocks[0]
        self.assertEqual(faq_ld.get("@context"), "https://schema.org")
        entities = faq_ld.get("mainEntity", [])
        self.assertGreaterEqual(len(entities), 3, "FAQPage must have at least 3 Q&As")

        faq_pos = self.html.find('<section id="faq">')
        footer_pos = self.html.find("<footer>")
        self.assertNotEqual(faq_pos, -1, 'Missing <section id="faq">')
        self.assertLess(faq_pos, footer_pos, "#faq section must appear before <footer>")

        faq_sec = _extract_section(self.html, "faq")
        faq_plain = re.sub(
            r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", faq_sec))
        ).strip()

        for item in entities:
            self.assertEqual(item.get("@type"), "Question")
            q = item.get("name", "").strip()
            ans = item.get("acceptedAnswer", {})
            self.assertEqual(ans.get("@type"), "Answer")
            a = ans.get("text", "").strip()
            self.assertTrue(q and a)
            self.assertIn(q, faq_plain, f"FAQPage question missing from #faq: {q!r}")
            self.assertIn(a, faq_plain, f"FAQPage answer missing from #faq: {a!r}")

        for token in (
            "last 7 days",
            "--days 30",
            "[masked]",
            "zero network calls",
            "zero telemetry",
            "cargo install --git https://github.com/whereisdw/ward",
            "when sessions are found",
            "--since-last delta runs",
            "Apart from installing the ward binary itself",
            "~/.cargo/bin/ward and Cargo's own build cache",
            "~/.zshrc (or your shell profile)",
            "or your shell profile",
            "~/.config/mise/config.toml",
            "~/.local/state/ward/last-audit.json",
        ):
            self.assertIn(token, faq_plain, f"#faq missing required token {token!r}")

        faq_lower = faq_plain.lower()
        for forbidden in (
            "ward pro",
            "cargo install ward-audit",
            "whereisdw/homebrew-tap",
            "zero writes",
            "no writes",
            "pip install",
            "azure",
            "limited to ~/.cargo/bin/ward",
            "or --since-last)",
        ):
            self.assertNotIn(forbidden, faq_lower, f"#faq contains forbidden {forbidden!r}")

    def test_short_flags_nowrap_and_long_commands_wrap_across_updated_faq_guides(self) -> None:
        flag_token_re = re.compile(
            r"(?:(?<=^)|(?<=[\s(]))(--[A-Za-z][A-Za-z0-9-]*|-[A-Za-z]+)(?=$|[\s),.;:])"
        )

        def find_unprotected_inline_flags(doc_html: str) -> list[tuple[str, list[str]]]:
            no_pre = re.sub(r"<pre\b[^>]*>.*?</pre>", "", doc_html, flags=re.DOTALL)
            violations: list[tuple[str, list[str]]] = []
            for m in re.finditer(
                r"<code(?P<attrs>[^>]*)>(?P<body>.*?)</code>", no_pre, flags=re.DOTALL
            ):
                attrs = m.group("attrs")
                body = m.group("body")
                if re.search(r'\bclass="[^"]*\bflag\b[^"]*"', attrs):
                    continue
                unprotected = re.sub(
                    r'<span\s+class="[^"]*\bflag\b[^"]*">.*?</span>',
                    " ",
                    body,
                    flags=re.DOTALL,
                )
                plain = html.unescape(re.sub(r"<[^>]+>", "", unprotected))
                hits = flag_token_re.findall(plain)
                if hits:
                    violations.append((body, hits))
            return violations

        # Table-driven detector checks covering inline flags in short & long commands
        detector_cases = (
            ("unwrapped_mise_use_g", "<p><code>mise use -g</code></p>", ["-g"]),
            (
                "unwrapped_hint_days_flag",
                "<p><code>Older history? Try: ward audit --days 30</code></p>",
                ["--days"],
            ),
            (
                "unwrapped_raycast_days_and_json",
                "<p><code>ward audit --days &lt;7|30|90&gt; --json</code></p>",
                ["--days", "--json"],
            ),
            (
                "unwrapped_cargo_git_url",
                "<p><code>cargo install --git https://github.com/whereisdw/ward</code></p>",
                ["--git"],
            ),
            (
                "unwrapped_share_markdown",
                "<p><code>ward audit --share --markdown</code></p>",
                ["--share", "--markdown"],
            ),
            (
                "partially_wrapped_second_flag_exposed",
                '<p><code>ward audit <span class="flag">--share</span> --markdown</code></p>',
                ["--markdown"],
            ),
            (
                "wrapped_flags_and_hyphenated_paths_clean",
                '<p><code>mise use <span class="flag">-g</span> aqua:whereisdw/ward</code> '
                '<code>~/.local/state/ward/last-audit.json</code> '
                '<code class="flag">--since-last</code></p>',
                [],
            ),
            (
                "pre_code_block_ignored",
                "<pre><code>cargo install --git https://github.com/whereisdw/ward</code></pre>",
                [],
            ),
        )
        for case_name, sample, expected_flags in detector_cases:
            with self.subTest(detector_case=case_name):
                found = [f for _, flags in find_unprotected_inline_flags(sample) for f in flags]
                self.assertEqual(found, expected_flags, msg=f"{case_name}: {sample!r}")

        guides = (
            REPO_ROOT / "docs" / "linux-intel-mac-cargo-audit" / "index.html",
            REPO_ROOT / "docs" / "raycast-ai-agent-audit" / "index.html",
            REPO_ROOT / "docs" / "ai-agent-secret-leak-check" / "index.html",
        )
        for path in guides:
            doc = path.read_text(encoding="utf-8")
            with self.subTest(guide=path.parent.name):
                # Base inline code keeps anywhere/break-word wrapping for long commands
                self.assertRegex(
                    doc,
                    r"\n\s*code\s*\{[^}]*overflow-wrap:\s*anywhere;[^}]*word-break:\s*break-word;",
                )
                # Both code.flag and .flag disable hyphen/line splitting
                self.assertRegex(
                    doc,
                    r"code\.flag,\s*\.flag\s*\{[^}]*white-space:\s*nowrap;[^}]*overflow-wrap:\s*normal;[^}]*word-break:\s*normal;",
                )
                # Zero unprotected -x / --xxx flag tokens in any <pre>-outside <code>
                unprotected = find_unprotected_inline_flags(doc)
                self.assertEqual(
                    unprotected,
                    [],
                    msg=f"{path.parent.name}: unprotected CLI flags in inline <code>: {unprotected}",
                )
                no_pre = re.sub(r"<pre\b[^>]*>.*?</pre>", "", doc, flags=re.DOTALL)
                # Every .flag element (code.flag or span.flag) must stay short enough for 360-390px
                flag_elems = re.findall(
                    r'<(?:code|span)\s+class="flag">([^<]+)</(?:code|span)>', no_pre
                )
                self.assertGreater(len(flag_elems), 0)
                for flag_text in flag_elems:
                    self.assertLessEqual(
                        len(html.unescape(flag_text)),
                        24,
                        msg=f"{path.parent.name}: .flag too wide for 390px: {flag_text!r}",
                    )
                # Long commands/paths must remain plain <code> (without class=flag) so they wrap at 390px
                self.assertIn("<code>~/.local/state/ward/last-audit.json</code>", no_pre)
                self.assertIn(
                    '<code>Older history? Try: ward audit <span class="flag">--days</span> 30</code>',
                    no_pre,
                )

    def test_lidnight_pro_l2_note_and_ward_pro_guard(self) -> None:
        def find_compatibility_violations(note_text: str) -> list[str]:
            lowered = note_text.lower()
            violations: list[str] = []
            if not re.search(r"\bapple\s+silicon\s+macbooks?\s+only\b", lowered):
                violations.append("missing 'Apple Silicon MacBooks only' restriction")
            if "macos 13+" not in lowered:
                violations.append("missing 'macOS 13+' requirement")
            if not re.search(
                r"\bintel\s+macs?\s+(?:are\s+)?not\s+supported\b|\bno\s+intel\b",
                lowered,
            ):
                violations.append("missing explicit Intel Mac non-support disclosure")
            if re.search(
                r"\b(?:on|for)\s+macos\b|\ball\s+macbooks?\b|\bany\s+mac\b|\bintel\s+and\s+apple\s+silicon\b|\bapple\s+silicon\s+and\s+intel\b",
                lowered,
            ):
                violations.append("contains unqualified macOS or Intel-inclusive claim")
            return violations

        compat_cases = (
            (
                "unqualified_on_macos",
                "Running agents overnight on macOS with the lid closed? Lidnight Pro (one-time purchase) keeps your MacBook awake.",
                True,
            ),
            (
                "apple_silicon_without_intel_exclusion",
                "Lidnight Pro (one-time purchase; Apple Silicon MacBooks only, macOS 13+) keeps your MacBook awake.",
                True,
            ),
            (
                "intel_exclusion_without_apple_silicon",
                "Lidnight Pro (one-time purchase; macOS 13+, Intel Macs not supported) keeps your MacBook awake.",
                True,
            ),
            (
                "missing_macos_13_plus",
                "Lidnight Pro (one-time purchase; Apple Silicon MacBooks only, Intel Macs not supported) keeps your MacBook awake.",
                True,
            ),
            (
                "claims_intel_and_apple_silicon",
                "Lidnight Pro (one-time purchase; Apple Silicon and Intel Macs, macOS 13+, Intel Macs not supported) keeps your MacBook awake.",
                True,
            ),
            (
                "valid_comma_disclosure",
                "Running agents overnight on an Apple Silicon MacBook with the lid closed? Lidnight Pro (one-time purchase; Apple Silicon MacBooks only, macOS 13+, Intel Macs not supported) keeps your MacBook awake.",
                False,
            ),
            (
                "valid_parenthetical_disclosure",
                "Lidnight Pro (one-time purchase; Apple Silicon MacBooks only (macOS 13+; Intel Macs are not supported)) keeps your MacBook awake.",
                False,
            ),
        )
        for case_name, sample, expect_violation in compat_cases:
            with self.subTest(compat_case=case_name):
                hits = find_compatibility_violations(sample)
                self.assertEqual(bool(hits), expect_violation, msg=f"{case_name}: {hits}")

        raw_html = GUIDE_PATH.read_text(encoding="utf-8")
        self.assertIsNone(
            re.search(r"\bward[\s-]+pro\b", raw_html, flags=re.IGNORECASE),
            "Guide must never contain unreleased ward Pro wording",
        )
        article_match = re.search(
            r"<article\b[^>]*>(.*?)</article>", raw_html, flags=re.DOTALL | re.IGNORECASE
        )
        self.assertIsNotNone(article_match, "Expected <article> block")
        assert article_match is not None
        article_html = article_match.group(1)

        faq_match = re.search(
            r'<section\b[^>]*\bid="faq"[^>]*>', article_html, flags=re.IGNORECASE
        )
        self.assertIsNotNone(faq_match, 'Expected <section id="faq"> inside <article>')
        assert faq_match is not None
        before_faq = article_html[: faq_match.start()]

        l2_url = "https://lidnight.app/en/buy/?from=ward-audit"
        link_re = re.compile(
            rf'<a\s+href="{re.escape(l2_url)}"[^>]*>Lidnight Pro</a>'
        )
        matching_ps = [
            p_html
            for p_html in re.findall(r"<p\b[^>]*>(.*?)</p>", before_faq, flags=re.DOTALL)
            if link_re.search(p_html)
        ]
        self.assertEqual(
            len(matching_ps),
            1,
            "Expected exactly one Lidnight Pro L2 <p> note inside <article> before #faq",
        )
        note_html = matching_ps[0]
        note_plain = " ".join(html.unescape(re.sub(r"<[^>]+>", "", note_html)).split())
        for token in (
            "free (MIT)",
            "separate Mac app",
            "one-time purchase",
            "Apple Silicon MacBooks only",
            "macOS 13+",
            "Intel Macs not supported",
            "lid closed",
        ):
            self.assertIn(
                token.lower(),
                note_plain.lower(),
                f"Lidnight Pro L2 note missing factual separation token {token!r}",
            )
        self.assertEqual(
            find_compatibility_violations(note_plain),
            [],
            f"Lidnight Pro L2 note failed compatibility disclosure rule: {note_plain!r}",
        )
        self.assertIn(
            'ward audit <span class="flag">--since-last</span>',
            note_html,
            'Lidnight Pro L2 note must wrap --since-last in <span class="flag">',
        )

    def test_intel_mac_raycast_store_guidance_and_linux_cli_only_boundary(self) -> None:
        false_raycast_app_patterns = (
            re.compile(
                r"\braycast(?:\s+itself|\s+app)?\s+is\s+macos[\s-]+only\b",
                re.IGNORECASE,
            ),
            re.compile(
                r"\braycast(?:\s+itself|\s+app)?\s+(?:only\s+(?:runs|works)|(?:runs|works)\s+only)\s+on\s+macos\b",
                re.IGNORECASE,
            ),
            re.compile(
                r"\braycast(?:\s+itself|\s+app)?\s+is\s+(?:only\s+available|available\s+only)\s+on\s+macos\b",
                re.IGNORECASE,
            ),
        )

        def find_false_raycast_app_macos_only_claims(text: str) -> list[str]:
            return [
                match.group(0)
                for pat in false_raycast_app_patterns
                for match in pat.finditer(text)
            ]

        detector_cases = (
            ("false_raycast_is_macos_only_hyphen", "Raycast is macOS-only; Linux users remain CLI-only.", True),
            ("false_raycast_is_macos_only_space", "Raycast is macOS only.", True),
            ("false_raycast_app_is_macos_only", "Raycast app is macOS-only.", True),
            ("false_raycast_only_runs_on_macos", "Raycast only runs on macOS.", True),
            ("false_raycast_available_only_on_macos", "Raycast is available only on macOS.", True),
            ("false_raycast_works_only_on_macos", "Raycast works only on macOS.", True),
            ("valid_ward_extension_is_macos_only", "The ward Raycast extension is macOS-only; Linux users remain CLI-only.", False),
            ("valid_extension_heading_macos_only", "Raycast extension on Intel Mac (macOS only):", False),
        )
        for case_name, sample, expect_violation in detector_cases:
            with self.subTest(raycast_claim_case=case_name):
                hits = find_false_raycast_app_macos_only_claims(sample)
                self.assertEqual(bool(hits), expect_violation, msg=f"{sample!r} -> {hits}")

        store_url = "https://raycast.com/dawon_lee/ward-audit"
        raycast_guide_href = "../raycast-ai-agent-audit/"

        matching_ps = [
            p_html
            for p_html in re.findall(
                r"<p\b[^>]*>(.*?)</p>", self.install_section, flags=re.DOTALL
            )
            if store_url in p_html
        ]
        self.assertEqual(
            len(matching_ps),
            1,
            "Expected exactly one Raycast Store guidance paragraph in #cargo-install",
        )
        raycast_p_html = matching_ps[0]
        self.assertIn(
            f'<a href="{store_url}">Raycast Store</a>',
            raycast_p_html,
            "#cargo-install must link to the official Raycast Store URL",
        )
        self.assertIn(
            f'<a href="{raycast_guide_href}">',
            raycast_p_html,
            "#cargo-install Raycast note must link to ../raycast-ai-agent-audit/",
        )

        raycast_p_plain = " ".join(
            html.unescape(re.sub(r"<[^>]+>", "", raycast_p_html)).split()
        )
        for token in (
            "Intel Mac",
            "cargo install --git",
            "~/.cargo/bin/ward",
            "~/.local/bin/ward",
            "one click",
            "Raycast Store",
            "The ward Raycast extension is macOS-only; Linux users remain CLI-only.",
        ):
            self.assertIn(
                token,
                raycast_p_plain,
                f"#cargo-install Raycast guidance missing {token!r}",
            )

        self.assertNotIn(
            "raycast is macos-only",
            self.plain_text.lower(),
            "Guide must not falsely claim 'Raycast is macOS-only' (Raycast has a Windows app; only the ward extension is macOS-only)",
        )
        self.assertEqual(
            find_false_raycast_app_macos_only_claims(self.plain_text),
            [],
            "Guide must not claim Raycast itself is macOS-only",
        )

        self.assertLess(
            raycast_p_plain.index("~/.local/bin/ward"),
            raycast_p_plain.index("Raycast Store"),
            "~/.local/bin/ward symlink prerequisite must appear before the Raycast Store install link",
        )

    def test_cargo_install_raycast_guided_setup_view_and_symlink_table(self) -> None:
        def find_guided_setup_view_violations(text: str) -> list[str]:
            violations: list[str] = []
            lower = text.lower()
            if "guided setup view" not in lower:
                violations.append("missing-guided-setup-view")
            if "enoent" not in lower:
                violations.append("missing-enoent")
            if not re.search(r"copyable\s+homebrew\b[^.]*\bcargo\b", lower):
                violations.append("missing-copyable-brew-cargo")
            if re.search(r"(?:guided setup view|copyable)[^.]*\bcurl\b", lower):
                violations.append("false-copyable-curl")
            if "re-check" not in lower:
                violations.append("missing-recheck")
            sentences = re.split(r"\.\s+", lower)
            if not any(
                re.search(
                    r"(?<!not\s)(?<!never\s)(?:detects?\s+~/\.cargo/bin/ward\s+automatically"
                    r"|~/\.cargo/bin/ward[^;()]*\b(?<!not\s)(?:detected\s+automatically|auto-?detected)\b)",
                    sentence,
                )
                for sentence in sentences
            ):
                violations.append("missing-cargo-auto-detect")
            if not any(
                re.search(
                    r"\bmise\b[^;)]*\bsymlink(?:ing)?\b[^;)]*~/\.local/bin/ward",
                    sentence,
                )
                for sentence in sentences
            ):
                violations.append("missing-mise-symlink")
            if any(
                re.search(
                    r"\bmise\s+or\s+cargo\b"
                    r"|\bcargo\s+or\s+mise\b"
                    r"|\bsymlink(?:ing)?\s+~/\.cargo/bin/ward\b"
                    r"|\bln\s+-sf\s+~/\.cargo/bin/ward\b"
                    r"|\bcargo\b[^;()]*\b(?<!no\s)symlink(?:ing)?\b[^;()]*~/\.local/bin/ward",
                    sentence,
                )
                for sentence in sentences
            ):
                violations.append("false-cargo-symlink")
            return violations

        store_url = "https" + "://raycast.com/dawon_lee/ward-audit"
        store_href = f'href="{store_url}"'
        paragraphs = re.findall(r"<p\b[^>]*>.*?</p>", self.install_section, flags=re.DOTALL | re.IGNORECASE)
        raycast_ps = [p for p in paragraphs if store_href in p]
        self.assertEqual(len(raycast_ps), 1, msg="expected 1 Raycast Store paragraph in #cargo-install")
        raycast_plain = " ".join(html.unescape(re.sub(r"<[^>]+>", "", raycast_ps[0])).split())

        self.assertEqual(
            find_guided_setup_view_violations(raycast_plain),
            [],
            msg=f"#cargo-install Raycast paragraph failed guided setup view check: {raycast_plain!r}",
        )

        valid_sample = (
            "Raycast extension on Intel Mac (macOS only): After building with cargo install --git "
            "above, the Raycast extension detects ~/.cargo/bin/ward automatically (only mise installs "
            'need to symlink ward to ~/.local/bin/ward via mkdir -p ~/.local/bin && ln -sf "$(mise which ward)" '
            "~/.local/bin/ward), so you can install the official extension in one click from the "
            "Raycast Store (see the Raycast guide). If the ward CLI is missing on first run, "
            "the extension opens a guided setup view instead of a raw ENOENT error, with copyable "
            "Homebrew (Apple Silicon) and Cargo (Intel Mac) install commands and a re-check action "
            "once installed. The ward Raycast extension is macOS-only; Linux users remain CLI-only."
        )
        cases = (
            ("valid", valid_sample, []),
            (
                "missing_guided_setup_view",
                valid_sample.replace("guided setup view", "setup screen"),
                ["missing-guided-setup-view"],
            ),
            (
                "missing_enoent",
                valid_sample.replace("ENOENT", "missing binary"),
                ["missing-enoent"],
            ),
            (
                "missing_copyable_brew_cargo",
                valid_sample.replace(
                    "copyable Homebrew (Apple Silicon) and Cargo (Intel Mac)",
                    "install",
                ),
                ["missing-copyable-brew-cargo"],
            ),
            (
                "false_copyable_curl",
                valid_sample.replace(
                    "Homebrew (Apple Silicon) and Cargo (Intel Mac)",
                    "Homebrew and curl",
                ),
                ["missing-copyable-brew-cargo", "false-copyable-curl"],
            ),
            (
                "false_copyable_curl_alongside_cargo",
                valid_sample.replace(
                    "Cargo (Intel Mac)",
                    "Cargo (Intel Mac), and curl",
                ),
                ["false-copyable-curl"],
            ),
            (
                "missing_recheck",
                valid_sample.replace("re-check", "retry"),
                ["missing-recheck"],
            ),
            (
                "missing_cargo_auto_detect",
                valid_sample.replace(
                    "detects ~/.cargo/bin/ward automatically",
                    "reads ~/.cargo/bin/ward after setup",
                ),
                ["missing-cargo-auto-detect"],
            ),
            (
                "negated_cargo_auto_detect",
                valid_sample.replace(
                    "detects ~/.cargo/bin/ward automatically",
                    "does not detect ~/.cargo/bin/ward automatically",
                ),
                ["missing-cargo-auto-detect"],
            ),
            (
                "missing_mise_symlink",
                valid_sample.replace(
                    ' (only mise installs need to symlink ward to ~/.local/bin/ward via mkdir -p ~/.local/bin && ln -sf "$(mise which ward)" ~/.local/bin/ward)',
                    "",
                ),
                ["missing-mise-symlink"],
            ),
            (
                "false_cargo_symlink_mise_or_cargo",
                valid_sample.replace("only mise installs", "mise or cargo installs"),
                ["false-cargo-symlink"],
            ),
            (
                "false_cargo_symlink_path",
                valid_sample.replace(
                    'ln -sf "$(mise which ward)" ~/.local/bin/ward',
                    "ln -sf ~/.cargo/bin/ward ~/.local/bin/ward",
                ),
                ["false-cargo-symlink"],
            ),
            (
                "false_cargo_symlink_verb",
                valid_sample.replace(
                    "symlink ward to ~/.local/bin/ward",
                    "symlink ~/.cargo/bin/ward to ~/.local/bin/ward",
                ),
                ["false-cargo-symlink"],
            ),
        )
        for label, sample, expected in cases:
            with self.subTest(case=label):
                self.assertEqual(find_guided_setup_view_violations(sample), expected)


if __name__ == "__main__":
    unittest.main()
