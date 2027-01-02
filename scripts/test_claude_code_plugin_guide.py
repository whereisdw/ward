#!/usr/bin/env python3
"""Verify docs/claude-code-plugin/index.html install paths, 7-day default, and write disclosures."""

from __future__ import annotations

import html as html_lib
import json
import pathlib
import re
import unittest

from scripts.test_default_window_docs import _find_line_violations
from scripts.test_truthful_write_claims import FORBIDDEN_WRITE_PATTERNS, _plain_text

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
GUIDE_PATH = REPO_ROOT / "docs" / "claude-code-plugin" / "index.html"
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


class ClaudeCodePluginGuideTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = re.sub(r'<span class="flag">([^<]*)</span>', r"\1", GUIDE_PATH.read_text(encoding="utf-8"))
        cls.plain_text = _plain_text(GUIDE_PATH)
        cls.readme = README_PATH.read_text(encoding="utf-8")
        cls.main_rs = MAIN_RS_PATH.read_text(encoding="utf-8")
        cls.plugin_section = _extract_section(cls.html, "plugin-install")
        cls.cli_section = _extract_section(cls.html, "cli-install")
        cls.scan_section = _extract_section(cls.html, "what-it-scans")

    def test_four_cli_install_paths_including_mise_match_readme(self) -> None:
        install_commands = [
            "brew install whereisdw/ward/ward\nward audit",
            "curl -fsSL https://github.com/whereisdw/ward/releases/latest/download/install.sh | sh",
            "mise use -g aqua:whereisdw/ward",
            "cargo install --git https://github.com/whereisdw/ward",
        ]
        for cmd in install_commands:
            self.assertIn(
                f"<pre><code>{cmd}</code></pre>",
                self.cli_section,
                f"Expected install command block `{cmd}` in #cli-install",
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
                self.cli_section,
                f"Missing mise install detail `{token}` in #cli-install",
            )

    def test_plugin_commands_7_day_default_and_hint_scope_match_main_rs(self) -> None:
        self.assertIn("const DEFAULT_DAYS: u64 = 7;", self.main_rs)
        self.assertIn("const WIDER_HISTORY_DAYS: u64 = 30;", self.main_rs)
        self.assertIn("Older history? Try: ward audit --days 30", self.main_rs)

        for token in (
            "/plugin marketplace add whereisdw/ward",
            "/plugin install ward@ward",
            "/ward:audit",
            "/ward:daily",
            "/ward:share",
            "7-day default",
            "last 7 days",
            "--days 30",
            "Older history? Try: ward audit --days 30",
            "default text output",
            "under 30 days",
            "<code>--json</code>",
            "<code>--share</code>",
            "<code>--since-last</code>",
        ):
            self.assertIn(
                token,
                self.plugin_section,
                f"Missing plugin / 7-day default / hint token `{token}` in #plugin-install",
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

        note_match = re.search(r'<p class="note">(.*?)</p>', self.cli_section, re.DOTALL)
        self.assertIsNotNone(note_match, "Expected .note disclosure paragraph in #cli-install")
        note = note_match.group(1)

        for token in (
            "zero network calls",
            "zero telemetry",
            "~/.zshrc",
            "mise use -g",
            "~/.config/mise/config.toml",
            "~/.cargo/bin/ward",
            "~/.local/state/ward/last-audit.json",
            "ward audit --since-last",
        ):
            self.assertIn(
                token,
                note,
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
                self.scan_section,
                f"Missing scan scope detail `{token}` in #what-it-scans",
            )

    def test_faq_page_json_ld_and_visible_faq_section(self) -> None:
        ld_blocks = [
            json.loads(block)
            for block in re.findall(
                r'<script\s+type="application/ld\+json">(.*?)</script>',
                self.html,
                flags=re.DOTALL,
            )
        ]
        faq_blocks = [b for b in ld_blocks if b.get("@type") == "FAQPage"]
        self.assertEqual(len(faq_blocks), 1, "Expected exactly 1 FAQPage JSON-LD block")
        faq_ld = faq_blocks[0]
        self.assertEqual(faq_ld.get("@context"), "https://schema.org")
        entities = faq_ld.get("mainEntity", [])
        self.assertGreaterEqual(len(entities), 3, "Expected at least 3 FAQPage Q&As")

        faq_section = _extract_section(self.html, "faq")
        self.assertLess(
            self.html.index('<section id="faq">'),
            self.html.index("<footer>"),
            "<section id='faq'> must appear before <footer>",
        )
        faq_plain = re.sub(
            r"\s+",
            " ",
            html_lib.unescape(re.sub(r"<[^>]+>", "", faq_section)),
        ).strip()

        combined_ld_parts: list[str] = []
        for item in entities:
            self.assertEqual(item.get("@type"), "Question")
            q = item.get("name", "")
            ans = item.get("acceptedAnswer", {})
            self.assertEqual(ans.get("@type"), "Answer")
            a = ans.get("text", "")
            self.assertTrue(q and a, "Each FAQPage entry must have non-empty question and answer")
            self.assertIn(q, faq_plain, f"FAQPage question missing from visible #faq: {q!r}")
            self.assertIn(a, faq_plain, f"FAQPage answer missing from visible #faq: {a!r}")
            combined_ld_parts.extend([q, a])

        combined_ld = " ".join(combined_ld_parts)
        for token in (
            "/plugin marketplace add whereisdw/ward",
            "/plugin install ward@ward",
            "/ward:audit",
            "/ward:daily",
            "/ward:share",
            "last 7 days",
            "--days 30",
            "[masked]",
            "zero network calls",
            "zero telemetry",
            "Anthropic",
            "terminal",
            "~/.zshrc",
            "~/.config/mise/config.toml",
            "~/.local/state/ward/last-audit.json",
        ):
            with self.subTest(faq_token=token):
                self.assertIn(token, combined_ld)
                self.assertIn(token, faq_plain)

        lower_all = (combined_ld + " " + faq_plain).lower()
        for forbidden in (
            "ward pro",
            "cargo install ward-audit",
            "whereisdw/homebrew-tap",
            "zero writes",
            "no writes",
            "azure",
        ):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, lower_all)

    def test_plugin_faq_discloses_anthropic_conversation_transmission_table(self) -> None:
        def find_plugin_privacy_violations(answer_text: str) -> list[str]:
            violations: list[str] = []
            lower = answer_text.lower()
            if re.match(r"^\s*no\b", answer_text, re.IGNORECASE):
                violations.append("starts-with-flat-no")
            if "anthropic" not in lower:
                violations.append("missing-anthropic-disclosure")
            if "conversation" not in lower:
                violations.append("missing-conversation-disclosure")
            if not ("ward audit" in lower and "terminal" in lower):
                violations.append("missing-terminal-offline-guidance")
            if "[masked]" not in answer_text:
                violations.append("missing-masked-output-detail")
            return violations

        # 1) Verify the live JSON-LD FAQ 2 answer passes all privacy disclosure guards
        ld_blocks = [
            json.loads(block)
            for block in re.findall(
                r'<script\s+type="application/ld\+json">(.*?)</script>',
                self.html,
                flags=re.DOTALL,
            )
        ]
        faq_ld = [b for b in ld_blocks if b.get("@type") == "FAQPage"][0]
        network_answers = [
            item["acceptedAnswer"]["text"]
            for item in faq_ld.get("mainEntity", [])
            if "network" in item.get("name", "").lower()
        ]
        self.assertEqual(len(network_answers), 1, "Expected 1 network privacy FAQ entry")
        self.assertEqual(
            find_plugin_privacy_violations(network_answers[0]),
            [],
            f"Live plugin FAQ 2 violated Anthropic transmission disclosure: {network_answers[0]!r}",
        )

        # 2) Table-driven detector verification across 6 synthetic cases (5 failure modes + 1 valid)
        cases = (
            (
                "flat_no_omitting_anthropic",
                "No. The plugin invokes your local ward CLI with zero network calls and [masked] secrets.",
                "starts-with-flat-no",
            ),
            (
                "missing_anthropic_provider_name",
                "The ward audit scan runs locally with [masked] output, enters your Claude conversation, or run ward audit in your terminal.",
                "missing-anthropic-disclosure",
            ),
            (
                "missing_conversation_context",
                "The ward audit scan runs locally with [masked] output and is sent to Anthropic; run ward audit in your terminal for offline checks.",
                "missing-conversation-disclosure",
            ),
            (
                "missing_terminal_offline_alternative",
                "The scan runs locally with [masked] output, while plugin output enters your Claude conversation and is sent to Anthropic.",
                "missing-terminal-offline-guidance",
            ),
            (
                "missing_masked_output_detail",
                "The ward audit scan runs locally, while plugin output enters your Claude conversation and is sent to Anthropic; run ward audit in your terminal.",
                "missing-masked-output-detail",
            ),
            (
                "valid_full_disclosure_passes",
                "The ward audit CLI scan itself is read-only with zero network calls, zero telemetry, and [masked] output, while running via the plugin returns counts and masked example lines into your Claude conversation sent to Anthropic; run ward audit directly in your terminal for strictly offline checks.",
                None,
            ),
        )
        for label, sample, expected in cases:
            with self.subTest(case=label):
                hits = find_plugin_privacy_violations(sample)
                if expected is None:
                    self.assertEqual(hits, [])
                else:
                    self.assertIn(expected, hits)

    def test_lidnight_pro_l2_note_and_ward_pro_guard(self) -> None:
        raw_html = GUIDE_PATH.read_text(encoding="utf-8")
        self.assertIsNone(
            re.search(r"\bward[\s-]+pro\b", raw_html, flags=re.IGNORECASE),
            msg="forbidden unreleased 'ward Pro' wording present (ward-0088)",
        )
        article_match = re.search(
            r"<article\b[^>]*>(.*?)</article>", raw_html, flags=re.DOTALL | re.IGNORECASE
        )
        self.assertIsNotNone(article_match, msg="missing <article> element")
        assert article_match is not None
        article_html = article_match.group(1)

        faq_match = re.search(
            r'<section\b[^>]*\bid=["\']faq["\']', article_html, flags=re.IGNORECASE
        )
        self.assertIsNotNone(faq_match, msg="missing #faq section inside <article>")
        assert faq_match is not None
        before_faq = article_html[: faq_match.start()]

        lidnight_url = "https" + "://lidnight.app/en/buy/?from=ward-audit"
        anchor_re = re.compile(
            rf'<a\s+href="{re.escape(lidnight_url)}"[^>]*>Lidnight Pro</a>'
        )
        matching_paragraphs = [
            p
            for p in re.findall(r"<p\b[^>]*>.*?</p>", before_faq, flags=re.DOTALL | re.IGNORECASE)
            if anchor_re.search(p)
        ]
        self.assertEqual(
            len(matching_paragraphs),
            1,
            msg="expected 1 <p> with Lidnight Pro L2 link inside <article> before #faq",
        )
        note_html = matching_paragraphs[0]
        note_plain = re.sub(
            r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", "", note_html))
        ).strip()
        for token in (
            "free (MIT)",
            "separate Mac app",
            "one-time purchase",
            "lid closed",
        ):
            with self.subTest(l2_token=token):
                self.assertIn(token.lower(), note_plain.lower())
        self.assertIn(
            'ward audit <span class="flag">--since-last</span>',
            note_html,
            msg="--since-last inside Lidnight Pro note must use <span class=\"flag\">",
        )

    def test_cli_install_raycast_store_requires_local_ward_cli_first(self) -> None:
        cargo_cmd = "cargo install --git https://github.com/whereisdw/ward"
        store_url = "https" + "://raycast.com/dawon_lee/ward-audit"
        store_href = f'href="{store_url}"'
        guide_href = 'href="../raycast-ai-agent-audit/"'
        prereq = "after installing the local ward CLI"
        symlink_note = (
            "if you installed via mise, first symlink ward to ~/.local/bin/ward so Raycast detects it; "
            "Homebrew, curl, and Cargo at ~/.cargo/bin/ward are detected automatically"
        )
        note_marker = '<p class="note">'

        def find_raycast_prereq_violations(paragraph_html: str) -> list[str]:
            violations: list[str] = []
            if store_href not in paragraph_html:
                return ["missing_store_href"]
            if guide_href not in paragraph_html:
                violations.append("missing_guide_href")
            before_store_html = paragraph_html.split(store_href, 1)[0]
            before_store_plain = " ".join(
                html_lib.unescape(re.sub(r"<[^>]+>", "", before_store_html)).split()
            )
            if prereq not in before_store_plain:
                violations.append("missing_or_late_cli_prereq")
            before_lower = before_store_plain.lower()
            if not (
                "mise" in before_lower
                and "symlink" in before_lower
                and "~/.local/bin/ward" in before_store_plain
            ):
                violations.append("missing_or_late_mise_symlink_prereq")
            if re.search(r"\bmise\s+or\s+cargo\b|\bcargo\b[^;.)]*\bsymlink\b", before_lower):
                violations.append("false_cargo_symlink_prereq")
            if "~/.cargo/bin/ward" not in before_store_plain:
                violations.append("missing_cargo_auto_detect_path")
            return violations

        self.assertIn(cargo_cmd, self.cli_section, msg="#cli-install missing cargo install command")
        self.assertIn(store_href, self.cli_section, msg="#cli-install missing official Raycast Store link")
        self.assertIn(note_marker, self.cli_section, msg="#cli-install missing .note disclosure")
        self.assertLess(
            self.cli_section.index(cargo_cmd),
            self.cli_section.index(store_href),
            msg="Raycast Store link must appear right below cargo install --git in #cli-install",
        )
        self.assertLess(
            self.cli_section.index(store_href),
            self.cli_section.index(note_marker),
            msg="Raycast Store link must appear before the .note disclosure in #cli-install",
        )

        paragraphs = re.findall(r"<p\b[^>]*>.*?</p>", self.cli_section, flags=re.DOTALL | re.IGNORECASE)
        raycast_ps = [p for p in paragraphs if store_href in p]
        self.assertEqual(len(raycast_ps), 1, msg="expected 1 Raycast Store paragraph in #cli-install")
        raycast_p = raycast_ps[0]
        raycast_plain = " ".join(html_lib.unescape(re.sub(r"<[^>]+>", "", raycast_p)).split())

        self.assertIn(prereq, raycast_p, msg=f"Raycast Store paragraph must contain {prereq!r}")
        self.assertIn(guide_href, raycast_p, msg="Raycast Store paragraph must link to ../raycast-ai-agent-audit/")
        self.assertIn(
            symlink_note,
            raycast_plain,
            msg=f"Raycast Store paragraph must contain {symlink_note!r}",
        )
        self.assertLess(
            raycast_p.index(prereq),
            raycast_p.index(store_href),
            msg="Raycast Store paragraph must state 'after installing the local ward CLI' before the Store link",
        )
        self.assertLess(
            raycast_p.index("~/.local/bin/ward"),
            raycast_p.index(store_href),
            msg="Raycast Store paragraph must state the ~/.local/bin/ward symlink step before the Store link",
        )

        cases = (
            (
                "missing_cli_prereq",
                f'<p>Install from the <a {store_href}>Raycast Store</a> (see <a {guide_href}>Raycast guide</a>).</p>',
                ["missing_or_late_cli_prereq", "missing_or_late_mise_symlink_prereq", "missing_cargo_auto_detect_path"],
            ),
            (
                "cli_prereq_after_store_link",
                f'<p>Install from the <a {store_href}>Raycast Store</a> after installing the local ward CLI (symlink mise to ~/.local/bin/ward; Cargo at ~/.cargo/bin/ward is detected automatically; <a {guide_href}>guide</a>).</p>',
                ["missing_or_late_cli_prereq", "missing_or_late_mise_symlink_prereq", "missing_cargo_auto_detect_path"],
            ),
            (
                "missing_symlink_guidance",
                f'<p>after installing the local ward CLI above (Cargo at ~/.cargo/bin/ward is detected automatically), install from the <a {store_href}>Raycast Store</a> (<a {guide_href}>guide</a>).</p>',
                ["missing_or_late_mise_symlink_prereq"],
            ),
            (
                "false_cargo_in_symlink",
                f'<p>after installing the local ward CLI (if you installed via mise or Cargo, symlink ward to ~/.local/bin/ward; ~/.cargo/bin/ward), install from <a {store_href}>Raycast Store</a> (<a {guide_href}>guide</a>).</p>',
                ["false_cargo_symlink_prereq"],
            ),
            (
                "missing_mise_in_symlink",
                f'<p>after installing the local ward CLI (if you installed via Cargo, symlink ward to ~/.local/bin/ward; ~/.cargo/bin/ward), install from <a {store_href}>Raycast Store</a> (<a {guide_href}>guide</a>).</p>',
                ["missing_or_late_mise_symlink_prereq", "false_cargo_symlink_prereq"],
            ),
            (
                "wrong_symlink_target_path",
                f'<p>after installing the local ward CLI (if you installed via mise, symlink ward to /tmp/ward; Cargo at ~/.cargo/bin/ward is auto-detected), install from <a {store_href}>Raycast Store</a> (<a {guide_href}>guide</a>).</p>',
                ["missing_or_late_mise_symlink_prereq"],
            ),
            (
                "missing_cargo_auto_detect_path",
                f'<p>after installing the local ward CLI (if you installed via mise, symlink ward to ~/.local/bin/ward), install from <a {store_href}>Raycast Store</a> (<a {guide_href}>guide</a>).</p>',
                ["missing_cargo_auto_detect_path"],
            ),
            (
                "symlink_guidance_after_store_link",
                f'<p>after installing the local ward CLI, install from <a {store_href}>Raycast Store</a> (mise: symlink to ~/.local/bin/ward; ~/.cargo/bin/ward; <a {guide_href}>guide</a>).</p>',
                ["missing_or_late_mise_symlink_prereq", "missing_cargo_auto_detect_path"],
            ),
            (
                "valid_actual_paragraph",
                raycast_p,
                [],
            ),
        )
        for case_name, sample, expected in cases:
            with self.subTest(raycast_prereq_case=case_name):
                self.assertEqual(find_raycast_prereq_violations(sample), expected)

    def test_cli_install_raycast_guided_setup_view_and_symlink_table(self) -> None:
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
            if not re.search(r"\bmise\b[^;.)]*symlink[^;.)]*~/\.local/bin/ward", lower):
                violations.append("missing-mise-symlink")
            if re.search(r"\bmise\s+or\s+cargo\b|\bcargo\b[^;.)]*\bsymlink\b", lower):
                violations.append("false-cargo-symlink")
            if "~/.cargo/bin/ward" not in lower:
                violations.append("missing-cargo-auto-detect-path")
            return violations

        store_url = "https" + "://raycast.com/dawon_lee/ward-audit"
        store_href = f'href="{store_url}"'
        paragraphs = re.findall(r"<p\b[^>]*>.*?</p>", self.cli_section, flags=re.DOTALL | re.IGNORECASE)
        raycast_ps = [p for p in paragraphs if store_href in p]
        self.assertEqual(len(raycast_ps), 1, msg="expected 1 Raycast Store paragraph in #cli-install")
        raycast_plain = " ".join(html_lib.unescape(re.sub(r"<[^>]+>", "", raycast_ps[0])).split())

        self.assertEqual(
            find_guided_setup_view_violations(raycast_plain),
            [],
            msg=f"#cli-install Raycast paragraph failed guided setup view check: {raycast_plain!r}",
        )

        valid_sample = (
            "Raycast extension on macOS — after installing the local ward CLI above "
            "(if you installed via mise, first symlink ward to ~/.local/bin/ward so Raycast "
            "detects it; Homebrew, curl, and Cargo at ~/.cargo/bin/ward are detected automatically), "
            "install the official extension in one click from the Raycast Store "
            "(see the Raycast guide for setup details). If the ward CLI is missing on first run, "
            "the extension opens a guided setup view instead of a raw ENOENT error, with copyable "
            "Homebrew (Apple Silicon) and Cargo (Intel Mac) install commands and a re-check action "
            "once installed."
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
                "missing_mise_symlink",
                valid_sample.replace(
                    "if you installed via mise, first symlink ward to ~/.local/bin/ward so Raycast detects it; ",
                    "",
                ),
                ["missing-mise-symlink"],
            ),
            (
                "false_cargo_symlink",
                valid_sample.replace(
                    "if you installed via mise, first symlink",
                    "if you installed via mise or Cargo, first symlink",
                ),
                ["false-cargo-symlink"],
            ),
            (
                "missing_cargo_auto_detect_path",
                valid_sample.replace(" at ~/.cargo/bin/ward", ""),
                ["missing-cargo-auto-detect-path"],
            ),
        )
        for label, sample, expected in cases:
            with self.subTest(case=label):
                self.assertEqual(find_guided_setup_view_violations(sample), expected)

    def test_v0_1_75_lidnight_tip_auto_hide_and_tty_opt_out(self) -> None:
        for rust_symbol in (
            "--no-promo",
            "WARD_NO_PROMO",
            "WARD_NO_TIPS",
            "stdout_is_tty",
            "is_ci_env_with",
            "maybe_lidnight_tip_with",
            "tip_disabled_by_opt_out",
            "emit_lidnight_tip_if_eligible",
            "GITHUB_ACTIONS",
        ):
            with self.subTest(main_rs_symbol=rust_symbol):
                self.assertIn(rust_symbol, self.main_rs)

        def find_lidnight_tip_v0175_violations(text: str) -> list[str]:
            violations: list[str] = []
            for required in (
                "v0.1.75",
                "read-only",
                "non-TTY",
                "plugin",
                "--no-promo",
                "WARD_NO_PROMO=1",
                "WARD_NO_TIPS=1",
                "piped",
                "redirected",
                "--json",
                "--share",
                "CI",
                "automatically hidden",
                "one-time purchase",
            ):
                if required not in text:
                    violations.append(f"missing:{required}")
            lower = text.lower()
            for expiring in ("half price", "half-price", "50%", "jan 16, 2027"):
                if expiring in lower:
                    violations.append(f"expiring:{expiring}")
            return violations

        scan_plain = " ".join(html_lib.unescape(re.sub(r"<[^>]+>", "", self.scan_section)).split())
        faq_sec = _extract_section(self.html, "faq")
        faq_plain = " ".join(html_lib.unescape(re.sub(r"<[^>]+>", "", faq_sec)).split())
        blocks = re.findall(
            r'<script\s+type=["\']application/ld\+json["\']\s*>(.*?)</script>',
            self.html,
            flags=re.DOTALL | re.IGNORECASE,
        )
        faq_ld = next(
            d for d in (json.loads(b) for b in blocks) if isinstance(d, dict) and d.get("@type") == "FAQPage"
        )
        faq_ld_text = " ".join(
            e.get("acceptedAnswer", {}).get("text", "") for e in faq_ld.get("mainEntity", [])
        )

        for surface_name, text in (
            ("#what-it-scans", scan_plain),
            ("#faq", faq_plain),
            ("FAQPage JSON-LD", faq_ld_text),
        ):
            with self.subTest(surface=surface_name):
                self.assertEqual(
                    find_lidnight_tip_v0175_violations(text),
                    [],
                    msg=f"{surface_name} failed v0.1.75 Lidnight tip auto-hide and TTY opt-out contract",
                )

        for expiring in ("half price", "half-price", "50%", "jan 16, 2027"):
            with self.subTest(page_expiring=expiring):
                self.assertNotIn(
                    expiring,
                    self.plain_text.lower(),
                    msg=f"static guide must not include expiring promo wording: {expiring!r}",
                )

        valid_sample = (
            "In v0.1.75+, the read-only Lidnight Pro (one-time purchase) tip line is automatically hidden "
            "for non-TTY execution (including Claude Code plugin invocations), piped or redirected stdout, "
            "--json, --share, and CI environments; in interactive TTY terminal runs, pass --no-promo or "
            "set WARD_NO_PROMO=1 or WARD_NO_TIPS=1 to hide it."
        )
        for label, sample, expected in (
            ("valid", valid_sample, []),
            ("missing_v0175", valid_sample.replace("v0.1.75+", "v0.1.74+"), ["missing:v0.1.75"]),
            ("missing_non_tty", valid_sample.replace("non-TTY", "headless"), ["missing:non-TTY"]),
            ("missing_plugin", valid_sample.replace("plugin", "extension"), ["missing:plugin"]),
            ("missing_no_promo", valid_sample.replace("--no-promo", ""), ["missing:--no-promo"]),
            ("missing_ward_no_promo", valid_sample.replace("WARD_NO_PROMO=1", ""), ["missing:WARD_NO_PROMO=1"]),
            ("missing_ward_no_tips", valid_sample.replace("WARD_NO_TIPS=1", ""), ["missing:WARD_NO_TIPS=1"]),
            ("missing_piped", valid_sample.replace("piped", "streamed"), ["missing:piped"]),
            ("missing_redirected", valid_sample.replace("redirected", "saved"), ["missing:redirected"]),
            ("missing_json", valid_sample.replace("--json", "--text"), ["missing:--json"]),
            ("missing_share", valid_sample.replace("--share", "--summary"), ["missing:--share"]),
            ("missing_ci", valid_sample.replace("CI", "automation"), ["missing:CI"]),
            ("missing_one_time_purchase", valid_sample.replace("one-time purchase", "paid app"), ["missing:one-time purchase"]),
            (
                "expiring_half_price",
                valid_sample + " Half price until Jan 16, 2027 (50% off).",
                ["expiring:half price", "expiring:50%", "expiring:jan 16, 2027"],
            ),
        ):
            with self.subTest(lidnight_tip_case=label):
                self.assertEqual(find_lidnight_tip_v0175_violations(sample), expected)


if __name__ == "__main__":
    unittest.main()
