#!/usr/bin/env python3
"""Offline regression tests for docs/claude-code-settings-local-audit/index.html.

Verifies inline styling, nav flex-wrap: wrap, TechArticle/BreadcrumbList/FAQPage
JSON-LD, canonical/og:url/og:image metadata, cross-links to all 12 existing
guides, accurate .claude/settings.local.json & ~/.codex/rules/default.rules &
rules_findings behavior grounded in src/main.rs, 7-day default scan + --days 30
expansion guidance, install channels (curl/Homebrew/mise/Cargo), truthful local
write disclosures, and zero forbidden strings or external scripts/stylesheets.
"""

from __future__ import annotations

import json
import pathlib
import re
import sys
import unittest

SCRIPTS_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from test_default_window_docs import _find_line_violations
from test_truthful_write_claims import FORBIDDEN_WRITE_PATTERNS, _plain_text

ROOT = SCRIPTS_DIR.parent
GUIDE = ROOT / "docs" / "claude-code-settings-local-audit" / "index.html"
REFERENCE_GUIDE = ROOT / "docs" / "homebrew-cli-json-audit" / "index.html"
MAIN_RS = ROOT / "src" / "main.rs"

SCHEME = "https" + "://"
PAGES_URL = f"{SCHEME}whereisdw.github.io/ward/"
GUIDE_URL = f"{PAGES_URL}claude-code-settings-local-audit/"
OG_IMAGE_URL = f"{PAGES_URL}og-card.png"
REPO_URL = f"{SCHEME}github.com/whereisdw/ward"

EXISTING_GUIDE_SLUGS = (
    "claude-code-audit",
    "codex-audit",
    "ai-agent-secret-leak-check",
    "claude-code-plugin",
    "daily-ai-agent-audit",
    "ai-agent-command-network-audit",
    "raycast-ai-agent-audit",
    "homebrew-cli-json-audit",
    "ai-agent-privacy-read-only-audit",
    "linux-intel-mac-cargo-audit",
    "session-log-audit-vs-config-hooks",
    "mise-aqua-ai-agent-audit",
)

# Assemble key-prefix literals at runtime per ward-0082
FORBIDDEN_STRINGS = (
    "cargo install ward-audit",
    "whereisdw/homebrew-tap",
    "ward Pro",
    "zero writes",
    "no writes",
    "".join(("sk", "-ant-")),
    "".join(("AK", "IA")),
    "".join(("gh", "p_")),
)

_MISE_VIOLATION_RULES = (
    (
        re.compile(
            r"\b(?:bundles?|bundled[^.]{0,40}\bincludes?|ships?|contains?)\s+(?:aqua-registry\s+)?v4\.611\.0\b",
            re.IGNORECASE,
        ),
        "false claim that mise bundles/includes aqua-registry v4.611.0",
    ),
    (
        re.compile(r"\bmise\s+use\s+aqua:whereisdw/ward\b", re.IGNORECASE),
        "project-pin command `mise use aqua:whereisdw/ward` fails on older mise and writes mise.toml",
    ),
    (
        re.compile(r"\bmise\.toml\b", re.IGNORECASE),
        "undisclosed project `mise.toml` write path",
    ),
)


def _section_html(doc_html: str, section_id: str) -> str:
    match = re.search(
        rf'<section\b[^>]*\bid="{re.escape(section_id)}"[^>]*>(.*?)</section>',
        doc_html,
        flags=re.DOTALL,
    )
    if match is None:
        raise AssertionError(f"missing <section id={section_id!r}> in {GUIDE.relative_to(ROOT)}")
    return match.group(1)


def _extract_json_ld(doc_html: str) -> list[dict]:
    blocks = re.findall(
        r'<script\s+type=["\']application/ld\+json["\']\s*>(.*?)</script>',
        doc_html,
        flags=re.DOTALL | re.IGNORECASE,
    )
    return [json.loads(block) for block in blocks]


class SettingsLocalGuideTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not GUIDE.is_file():
            raise AssertionError(f"missing guide page: {GUIDE}")
        cls.html = re.sub(r'<span class="flag">([^<]*)</span>', r"\1", GUIDE.read_text(encoding="utf-8"))
        cls.plain = _plain_text(GUIDE)
        cls.ref_html = REFERENCE_GUIDE.read_text(encoding="utf-8")
        cls.main_rs = MAIN_RS.read_text(encoding="utf-8")
        cls.json_ld = _extract_json_ld(cls.html)

    def test_inline_style_matches_reference_and_no_external_assets(self) -> None:
        self.assertTrue(self.html.lstrip().lower().startswith("<!doctype html>"))
        self.assertNotRegex(
            self.html,
            r'<script[^>]+src=["\']https?://',
            msg="external script not allowed",
        )
        self.assertNotRegex(
            self.html,
            r'<link[^>]+rel=["\']stylesheet["\'][^>]+href=["\']https?://',
            msg="external stylesheet not allowed",
        )
        self.assertRegex(
            self.html,
            r"nav\s*\{[^}]*flex-wrap:\s*wrap;",
            msg="nav CSS missing flex-wrap: wrap;",
        )

        ref_root = re.search(r":root\s*\{(.*?)\}", self.ref_html, flags=re.DOTALL)
        guide_root = re.search(r":root\s*\{(.*?)\}", self.html, flags=re.DOTALL)
        self.assertIsNotNone(ref_root)
        self.assertIsNotNone(guide_root)
        assert ref_root is not None and guide_root is not None
        self.assertEqual(guide_root.group(1).strip(), ref_root.group(1).strip())

    def test_meta_canonical_og_and_json_ld_schemas(self) -> None:
        self.assertIn(f'<link rel="canonical" href="{GUIDE_URL}">', self.html)
        self.assertIn(f'<meta property="og:url" content="{GUIDE_URL}">', self.html)
        self.assertIn(f'<meta property="og:image" content="{OG_IMAGE_URL}">', self.html)
        self.assertIn(f'<meta name="twitter:image" content="{OG_IMAGE_URL}">', self.html)

        articles = [d for d in self.json_ld if isinstance(d, dict) and d.get("@type") == "TechArticle"]
        self.assertEqual(len(articles), 1, msg="expected exactly 1 TechArticle JSON-LD block")
        article = articles[0]
        self.assertEqual(article.get("@context"), f"{SCHEME}schema.org")
        self.assertEqual(article.get("url"), GUIDE_URL)
        self.assertEqual(article.get("mainEntityOfPage"), GUIDE_URL)
        self.assertEqual(article.get("image"), OG_IMAGE_URL)
        self.assertIn("settings.local.json", article.get("headline", ""))

        breadcrumbs = [d for d in self.json_ld if isinstance(d, dict) and d.get("@type") == "BreadcrumbList"]
        self.assertEqual(len(breadcrumbs), 1, msg="expected exactly 1 BreadcrumbList JSON-LD block")
        items = breadcrumbs[0].get("itemListElement", [])
        self.assertTrue(any(item.get("item") == PAGES_URL for item in items if isinstance(item, dict)))
        self.assertTrue(any(item.get("item") == GUIDE_URL for item in items if isinstance(item, dict)))

        faq_blocks = [d for d in self.json_ld if isinstance(d, dict) and d.get("@type") == "FAQPage"]
        self.assertEqual(len(faq_blocks), 1, msg="expected exactly 1 FAQPage JSON-LD block")
        self.assertGreaterEqual(len(faq_blocks[0].get("mainEntity", [])), 3)

    def test_cross_links_to_all_twelve_existing_guides(self) -> None:
        self.assertIn('href="../"', self.html)
        self.assertIn('href="../llms.txt"', self.html)
        self.assertIn(f'href="{REPO_URL}"', self.html)
        for slug in EXISTING_GUIDE_SLUGS:
            with self.subTest(slug=slug):
                self.assertIn(
                    f'href="../{slug}/"',
                    self.html,
                    msg=f"missing cross-link to ../{slug}/",
                )

    def test_settings_local_default_rules_and_rules_findings_grounded_in_main_rs(self) -> None:
        for rust_symbol in (
            "fn scan_claude_settings_local_files",
            "fn scan_claude_settings_local_text",
            "fn scan_codex_rules_file",
            "fn scan_codex_rules_text",
            '"rules_findings"',
            "approval-rule finding",
            "Approval-rule findings",
        ):
            with self.subTest(main_rs_symbol=rust_symbol):
                self.assertIn(rust_symbol, self.main_rs)

        claude_sec = _section_html(self.html, "claude-settings-local")
        for token in (
            ".claude/settings.local.json",
            "cwd",
            "~/.claude/projects/**/*.jsonl",
            "regardless of file",
            "mtime",
            "permissions.allow",
            "deny",
            "ask",
            "Bash(*)",
            "Bash(rm -rf:*)",
            "Read(...)",
            "Edit(...)",
            "Write(...)",
            "~/.ssh",
            ".env",
            "[masked]",
        ):
            with self.subTest(claude_token=token):
                self.assertIn(token, claude_sec)

        codex_sec = _section_html(self.html, "codex-default-rules")
        for token in (
            "~/.codex/rules/default.rules",
            "prefix_rule(...)",
            '"forbidden"',
            '"deny"',
            '"prompt"',
            "default.rules allows:",
            "mtime",
            "--days N",
            "--since-last",
            "skipped",
            "[masked]",
        ):
            with self.subTest(codex_token=token):
                self.assertIn(token, codex_sec)

        output_sec = _section_html(self.html, "rules-findings-output")
        for token in (
            "rules_findings",
            "separate from agent action counts",
            "counts.secret_files",
            "counts.secrets_in_context",
            "counts.destructive",
            "counts.network",
            "ward audit --json",
            "ward audit --share",
            "--share --markdown",
            "approval-rule finding(s)",
            "| Approval-rule findings | N |",
            "ward audit --since-last",
            "new_risks == 0",
            "[masked]",
        ):
            with self.subTest(output_token=token):
                self.assertIn(token, output_sec)

    def test_install_channels_and_truthful_local_write_disclosures(self) -> None:
        install_sec = _section_html(self.html, "install-and-privacy")
        for token in (
            f"curl -fsSL {REPO_URL}/releases/latest/download/install.sh | sh",
            "brew install whereisdw/ward/ward",
            "mise use -g aqua:whereisdw/ward",
            "mise 2026.12.18+",
            "aqua-registry v4.611.0",
            f"cargo install --git {REPO_URL}",
            "Apple Silicon macOS",
            "Intel Mac",
            "Linux",
        ):
            with self.subTest(install_token=token):
                self.assertIn(token, install_sec)

        for pattern, reason in _MISE_VIOLATION_RULES:
            with self.subTest(mise_rule=reason):
                self.assertIsNone(
                    pattern.search(self.plain),
                    msg=f"mise claim violation: {reason}",
                )

        note_match = re.search(r'<p\s+class="note">(.*?)</p>', install_sec, flags=re.DOTALL)
        self.assertIsNotNone(note_match, msg="missing .note disclosure in #install-and-privacy")
        assert note_match is not None
        faq_sec = _section_html(self.html, "faq")
        faq_ld = next(d for d in self.json_ld if isinstance(d, dict) and d.get("@type") == "FAQPage")
        faq_ld_text = " ".join(e["acceptedAnswer"]["text"] for e in faq_ld.get("mainEntity", []))

        for surface_name, text in (
            ("#install-and-privacy .note", note_match.group(1)),
            ("#faq", faq_sec),
            ("FAQPage JSON-LD", faq_ld_text),
        ):
            for token in (
                "~/.config/mise/config.toml",
                "~/.zshrc",
                "~/.local/state/ward/last-audit.json",
                "zero network calls",
                "zero telemetry",
                "[masked]",
            ):
                with self.subTest(surface=surface_name, token=token):
                    self.assertIn(token, text)

    def test_seven_day_default_scan_and_days_30_expansion(self) -> None:
        scan_sec = _section_html(self.html, "default-7-day-scan")
        self.assertIn("const DEFAULT_DAYS: u64 = 7;", self.main_rs)
        self.assertIn("const WIDER_HISTORY_DAYS: u64 = 30;", self.main_rs)

        for token in (
            "last 7 days",
            "ward audit",
            "ward audit --days 30",
            "Older history? Try: ward audit --days 30",
            "ward audit --since-last",
            "ward audit --json",
            "ward audit --share --markdown",
            "~/.claude/projects/**/*.jsonl",
            "~/.codex/sessions/**/*.jsonl",
            "~/.claude/history.jsonl",
            "~/.codex/history.jsonl",
            "&amp;&amp;",
            "||",
            ";",
            "|",
            "bash -c",
            "redirections",
            "Static log analysis only",
            "without executing",
            "external scripts",
            "eval",
        ):
            with self.subTest(scan_token=token):
                self.assertIn(token, scan_sec)

        violations = []
        for lineno, line in enumerate(self.html.splitlines(), 1):
            for label in _find_line_violations(line):
                violations.append(f"{GUIDE.relative_to(ROOT)}:{lineno} ({label}): {line.strip()}")
        self.assertEqual(violations, [], msg="\n".join(violations))

    def test_no_forbidden_strings_or_false_write_claims(self) -> None:
        for forbidden in FORBIDDEN_STRINGS:
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(
                    forbidden.lower(),
                    self.html.lower(),
                    msg=f"guide contains forbidden string: {forbidden!r}",
                )

        for pattern, reason in FORBIDDEN_WRITE_PATTERNS:
            with self.subTest(write_rule=reason):
                match = pattern.search(self.plain)
                if match is not None:
                    self.fail(f"all-0010 violation: {reason} (matched {match.group(0)!r})")

    def test_quick_install_box_precedes_first_ward_command(self) -> None:
        after_h1 = self.html.split("</h1>", 1)[1]
        boxes = [
            re.sub(r"<[^>]+>", "", b).strip()
            for b in re.findall(
                r'<div\s+class="cmd-box"><pre><code[^>]*>(.*?)</code></pre>'
                r'<button\s+type="button"\s+class="copy-btn"\s+data-copy-pre\b[^>]*>Copy</button></div>',
                after_h1,
                flags=re.S,
            )
        ]
        self.assertGreater(len(boxes), 0)
        self.assertEqual(
            boxes[0],
            "brew install whereisdw/ward/ward\nward audit",
        )
        quick_sec = _section_html(self.html, "quick-install")
        self.assertIn("Apple Silicon Macs only", quick_sec)
        self.assertIn("<code>brew</code> does not run an audit for you", quick_sec)
        self.assertIn(f"{REPO_URL}/blob/main/install.sh", quick_sec)
        self.assertIn('href="#install"', quick_sec)
        self.assertRegex(self.html, r'\bid="install"')

    def test_lidnight_pro_l2_note_and_ward_pro_guard(self) -> None:
        raw_html = GUIDE.read_text(encoding="utf-8")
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

        lidnight_url = f"{SCHEME}lidnight.app/en/buy/?from=ward-audit"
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
        note_plain = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", note_html)).strip()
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

    def test_install_and_privacy_raycast_store_requires_local_ward_cli_first(self) -> None:
        install_sec = _section_html(self.html, "install-and-privacy")
        cargo_cmd = f"cargo install --git {REPO_URL}"
        store_url = f"{SCHEME}raycast.com/dawon_lee/ward-audit"
        store_href = f'href="{store_url}"'
        guide_href = 'href="../raycast-ai-agent-audit/"'
        prereq = "after installing the local ward CLI"
        note_marker = '<p class="note">'

        self.assertIn(cargo_cmd, install_sec, msg="#install-and-privacy missing cargo install command")
        self.assertIn(store_href, install_sec, msg="#install-and-privacy missing official Raycast Store link")
        self.assertIn(note_marker, install_sec, msg="#install-and-privacy missing .note disclosure")
        self.assertLess(
            install_sec.index(cargo_cmd),
            install_sec.index(store_href),
            msg="Raycast Store link must appear right below cargo install --git in #install-and-privacy",
        )
        self.assertLess(
            install_sec.index(store_href),
            install_sec.index(note_marker),
            msg="Raycast Store link must appear before the .note disclosure in #install-and-privacy",
        )

        paragraphs = re.findall(r"<p\b[^>]*>.*?</p>", install_sec, flags=re.DOTALL | re.IGNORECASE)
        raycast_ps = [p for p in paragraphs if store_href in p]
        self.assertEqual(len(raycast_ps), 1, msg="expected 1 Raycast Store paragraph in #install-and-privacy")
        raycast_p = raycast_ps[0]
        self.assertIn(
            prereq,
            raycast_p,
            msg=f"Raycast Store paragraph must contain {prereq!r}",
        )
        self.assertIn(
            guide_href,
            raycast_p,
            msg="Raycast Store paragraph must link to ../raycast-ai-agent-audit/",
        )
        self.assertLess(
            raycast_p.index(prereq),
            raycast_p.index(store_href),
            msg="Raycast Store paragraph must state 'after installing the local ward CLI' before the Store link",
        )

    def test_install_and_privacy_raycast_guided_setup_view_and_symlink(self) -> None:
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
            elif not re.search(
                r"~/\.cargo/bin/ward[^;.)]*(?:detected automatically|auto-detected)",
                lower,
            ) or re.search(
                r"~/\.cargo/bin/ward[^;.)]*\b(?:not|never|aren't|isn't)\s+(?:detected automatically|auto-detected)",
                lower,
            ):
                violations.append("missing-cargo-auto-detect")
            return violations

        section = _section_html(self.html, "install-and-privacy")
        store_url = f"{SCHEME}raycast.com/dawon_lee/ward-audit"
        store_href = f'href="{store_url}"'
        paragraphs = re.findall(r"<p\b[^>]*>.*?</p>", section, flags=re.DOTALL | re.IGNORECASE)
        raycast_ps = [p for p in paragraphs if store_href in p]
        self.assertEqual(
            len(raycast_ps), 1, msg="expected 1 Raycast Store paragraph in #install-and-privacy"
        )
        raycast_plain = " ".join(re.sub(r"<[^>]+>", "", raycast_ps[0]).split())

        self.assertEqual(
            find_guided_setup_view_violations(raycast_plain),
            [],
            msg=f"#install-and-privacy Raycast paragraph failed guided setup view check: {raycast_plain!r}",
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
                "valid_auto_detected_synonym",
                valid_sample.replace("are detected automatically", "are auto-detected"),
                [],
            ),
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
                    "copyable Homebrew (Apple Silicon) and Cargo (Intel Mac)", "install"
                ),
                ["missing-copyable-brew-cargo"],
            ),
            (
                "false_copyable_curl",
                valid_sample.replace("Cargo (Intel Mac)", "Cargo (Intel Mac), and curl"),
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
            (
                "missing_cargo_auto_detect_work_wording",
                valid_sample.replace(" are detected automatically", " work"),
                ["missing-cargo-auto-detect"],
            ),
            (
                "missing_cargo_auto_detect_omitted",
                valid_sample.replace(" are detected automatically", ""),
                ["missing-cargo-auto-detect"],
            ),
            (
                "missing_cargo_auto_detect_other_clause",
                valid_sample.replace(
                    " are detected automatically),", "); detected automatically),"
                ),
                ["missing-cargo-auto-detect"],
            ),
            (
                "missing_cargo_auto_detect_negated",
                valid_sample.replace(
                    "are detected automatically", "are not detected automatically"
                ),
                ["missing-cargo-auto-detect"],
            ),
        )
        for label, sample, expected in cases:
            with self.subTest(case=label):
                self.assertEqual(find_guided_setup_view_violations(sample), expected)

    def test_json_example_version_matches_cargo_toml(self) -> None:
        cargo_toml = (ROOT / "Cargo.toml").read_text(encoding="utf-8")
        m = re.search(r'^version\s*=\s*"([^"]+)"', cargo_toml, flags=re.MULTILINE)
        self.assertIsNotNone(m, msg="missing version in Cargo.toml")
        assert m is not None
        expected_version = m.group(1)
        output_sec = _section_html(self.html, "rules-findings-output")
        self.assertIn(
            f'"version": "{expected_version}"',
            output_sec,
            msg=f"JSON example version in #rules-findings-output must match Cargo.toml ({expected_version})",
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
