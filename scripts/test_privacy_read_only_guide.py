#!/usr/bin/env python3
"""Offline regression tests for docs/ai-agent-privacy-read-only-audit/index.html.

Verifies that the Privacy & Read-Only Audit SEO guide stays aligned with
ward's 4 install paths (curl, Homebrew, mise, Cargo), truthful local write
disclosures (~/.zshrc, ~/.config/mise/config.toml, last-audit.json), and
7-day default scan window with --days 30 hint.
"""
import html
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
GUIDE = ROOT / "docs" / "ai-agent-privacy-read-only-audit" / "index.html"
MAIN_RS = ROOT / "src" / "main.rs"
README_MD = ROOT / "README.md"


def _section_html(html: str, section_id: str) -> str:
    m = re.search(
        rf'<section\b[^>]*\bid="{re.escape(section_id)}"[^>]*>(.*?)</section>',
        html,
        flags=re.DOTALL,
    )
    if m is None:
        raise AssertionError(f"missing <section id={section_id!r}> in {GUIDE.relative_to(ROOT)}")
    return m.group(1)


class PrivacyReadOnlyGuideTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = re.sub(r'<span class="flag">([^<]*)</span>', r"\1", GUIDE.read_text(encoding="utf-8"))
        cls.plain = _plain_text(GUIDE)
        cls.main_rs = MAIN_RS.read_text(encoding="utf-8")
        cls.readme = README_MD.read_text(encoding="utf-8")

    def test_four_install_paths_including_mise_and_aqua_registry(self) -> None:
        section = _section_html(self.html, "verify-offline")
        for token in (
            "curl -fsSL https://github.com/whereisdw/ward/releases/latest/download/install.sh | sh",
            "brew install whereisdw/ward/ward",
            "mise use -g aqua:whereisdw/ward",
            "mise 2026.12.18+",
            "aqua-registry v4.611.0",
            "~/.config/mise/config.toml",
            "cargo install --git https://github.com/whereisdw/ward",
            "Apple Silicon macOS",
            "Intel Mac, Linux",
        ):
            with self.subTest(token=token):
                self.assertIn(token, section)

        # Keep mise install command synced with README.md
        self.assertIn("mise use -g aqua:whereisdw/ward", self.readme)

    def test_verify_offline_raycast_store_requires_local_ward_cli_first(self) -> None:
        section = _section_html(self.html, "verify-offline")
        cargo_cmd = "cargo install --git https://github.com/whereisdw/ward"
        store_url = "https" + "://raycast.com/dawon_lee/ward-audit"
        store_href = f'href="{store_url}"'
        guide_href = 'href="../raycast-ai-agent-audit/"'
        prereq = "after installing the local ward CLI"

        self.assertIn(cargo_cmd, section, msg="#verify-offline missing cargo install command")
        self.assertIn(store_href, section, msg="#verify-offline missing official Raycast Store link")
        self.assertLess(
            section.index(cargo_cmd),
            section.index(store_href),
            msg="Raycast Store link must appear right below cargo install --git in #verify-offline",
        )

        paragraphs = re.findall(r"<p\b[^>]*>.*?</p>", section, flags=re.DOTALL | re.IGNORECASE)
        raycast_ps = [p for p in paragraphs if store_href in p]
        self.assertEqual(len(raycast_ps), 1, msg="expected 1 Raycast Store paragraph in #verify-offline")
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

    def test_truthful_local_write_disclosures_include_mise_config(self) -> None:
        for pattern, reason in FORBIDDEN_WRITE_PATTERNS:
            with self.subTest(reason=reason):
                m = pattern.search(self.plain)
                if m is not None:
                    self.fail(
                        f"all-0010 violation in {GUIDE.relative_to(ROOT)}: "
                        f"{reason} (matched {m.group(0)!r})"
                    )

        # Meta description should also list all three local write locations
        meta_match = re.search(r'<meta\s+name="description"\s+content="([^"]+)"', self.html)
        self.assertIsNotNone(meta_match, msg="missing meta description")
        assert meta_match is not None
        meta_desc = meta_match.group(1)
        for token in ("~/.zshrc", "~/.config/mise/config.toml", "~/.local/state/ward/last-audit.json"):
            with self.subTest(meta_token=token):
                self.assertIn(token, meta_desc)

        note_match = re.search(
            r'<p\s+class="note">(.*?)</p>',
            _section_html(self.html, "privacy-guarantees"),
            flags=re.DOTALL,
        )
        self.assertIsNotNone(note_match, msg="missing local write disclosure note in #privacy-guarantees")
        assert note_match is not None
        note = note_match.group(1)
        for token in (
            "~/.local/bin/ward",
            "~/.zshrc",
            "~/.config/mise/config.toml",
            "mise use -g",
            "~/.local/state/ward/last-audit.json",
        ):
            with self.subTest(disclosed_write=token):
                self.assertIn(token, note)

    def test_seven_day_default_window_and_days_30_hint(self) -> None:
        privacy_sec = _section_html(self.html, "privacy-guarantees")
        verify_sec = _section_html(self.html, "verify-offline")

        self.assertIn("defaults to the last 7 days", privacy_sec)
        self.assertIn("--days 30", privacy_sec)
        self.assertIn("7-day default", verify_sec)
        self.assertIn("defaults to the last 7 days", verify_sec)
        self.assertIn("ward audit --days 30", verify_sec)
        self.assertIn("days &lt; 30", verify_sec)

        # Ensure no stale 30-day default claims or redundant --days 7 comments
        violations = []
        for lineno, line in enumerate(self.html.splitlines(), 1):
            for label in _find_line_violations(line):
                violations.append(f"{GUIDE.relative_to(ROOT)}:{lineno} ({label}): {line.strip()}")
        self.assertEqual(violations, [], msg="\n".join(violations))

        # Confirm src/main.rs matches the 7-day default and --days 30 hint
        self.assertIn("Older history? Try: ward audit --days 30", self.main_rs)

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

        match = re.search(r'<section\s+id="faq">(.*?)</section>', self.html, re.DOTALL)
        self.assertIsNotNone(match, 'Could not extract <section id="faq">')
        faq_plain = re.sub(
            r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", match.group(1)))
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
            "Anthropic",
            "Wi-Fi",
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
        ):
            self.assertNotIn(forbidden, faq_lower, f"#faq contains forbidden {forbidden!r}")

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
            r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", note_html))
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

    def test_verify_offline_raycast_guided_setup_view_and_symlink_table(self) -> None:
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
            if re.search(
                r"\bmise\s+or\s+cargo\b|\bcargo\b[^;.)]*\bsymlink\b|\bsymlink(?:ing)?\s+~/\.cargo/bin/ward\b|\bln\s+-sf\s+~/\.cargo/bin/ward\b",
                lower,
            ):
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

        section = _section_html(self.html, "verify-offline")
        store_url = "https" + "://raycast.com/dawon_lee/ward-audit"
        store_href = f'href="{store_url}"'
        paragraphs = re.findall(r"<p\b[^>]*>.*?</p>", section, flags=re.DOTALL | re.IGNORECASE)
        raycast_ps = [p for p in paragraphs if store_href in p]
        self.assertEqual(len(raycast_ps), 1, msg="expected 1 Raycast Store paragraph in #verify-offline")
        raycast_plain = " ".join(html.unescape(re.sub(r"<[^>]+>", "", raycast_ps[0])).split())

        self.assertEqual(
            find_guided_setup_view_violations(raycast_plain),
            [],
            msg=f"#verify-offline Raycast paragraph failed guided setup view check: {raycast_plain!r}",
        )
        self.assertIsNone(
            re.search(
                r"\bmise\s+or\s+cargo\b[^.]*\bsymlink\b|\bcargo\b[^;.)]*\bsymlink\b|\bsymlink(?:ing)?\s+~/\.cargo/bin/ward\b|\bln\s+-sf\s+~/\.cargo/bin/ward\b",
                self.plain,
                flags=re.IGNORECASE,
            ),
            msg="guide must not require a symlink for Cargo installs (~/.cargo/bin/ward is auto-detected)",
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


    def test_src_main_rs_lidnight_tip_compile_time_read_only_and_opt_out(self) -> None:
        for token in (
            "const LIDNIGHT_BUY_URL: &str",
            "--no-promo",
            "WARD_NO_PROMO",
            "WARD_NO_TIPS",
            "fn emit_lidnight_tip_if_eligible(",
            "fn maybe_lidnight_tip_with(",
            "fn tip_disabled_by_opt_out(",
            "fn is_ci_env_with<",
        ):
            with self.subTest(src_token=token):
                self.assertIn(token, self.main_rs)

    def test_privacy_guide_documents_lidnight_tip_read_only_opt_out_and_auto_hide(self) -> None:
        self.assertEqual(
            _validate_privacy_lidnight_tip_sync(self.html),
            [],
            msg="docs/ai-agent-privacy-read-only-audit/index.html must document v0.1.75 Lidnight tip compile-time constant read-only guarantee, opt-out, and auto-hide in body and FAQ",
        )

    def test_lidnight_tip_privacy_validator_table(self) -> None:
        valid_doc = (
            '<script type="application/ld+json">'
            '{"@context":"https://schema.org","@type":"FAQPage","mainEntity":['
            '{"@type":"Question","name":"Does the interactive Lidnight tip make network calls or write local files?",'
            '"acceptedAnswer":{"@type":"Answer","text":"No. The trailing Lidnight Pro (one-time purchase) tip is printed from a compile-time constant on interactive TTY runs with zero network calls, zero telemetry, and zero extra file writes. Hide it with --no-promo, WARD_NO_PROMO=1, or WARD_NO_TIPS=1; it is automatically hidden when stdout is piped, with --json or --share, or in CI."}}'
            "]}</script>"
            '<section id="privacy-guarantees">'
            "<ul><li>The interactive TTY Lidnight tip is a compile-time constant with zero network calls, zero telemetry, and zero extra file writes. "
            "Hide it with --no-promo, WARD_NO_PROMO=1, or WARD_NO_TIPS=1; auto-hidden when piped, with --json or --share, or in CI.</li></ul>"
            "</section>"
            '<section id="verify-offline">'
            "<pre><code>ward audit --no-promo</code></pre>"
            "</section>"
            '<section id="faq">'
            "<p><strong>Does the interactive Lidnight tip make network calls or write local files?</strong><br>"
            "No. The trailing Lidnight Pro (one-time purchase) tip is printed from a compile-time constant on interactive TTY runs with zero network calls, zero telemetry, and zero extra file writes. "
            "Hide it with --no-promo, WARD_NO_PROMO=1, or WARD_NO_TIPS=1; it is automatically hidden when stdout is piped, with --json or --share, or in CI.</p>"
            "</section>"
        )
        cases = (
            ("valid", valid_doc, []),
            ("expiring_half_price", valid_doc + "<p>half-price launch</p>", ["forbidden-expiring-promo:half-price"]),
            ("expiring_50_percent", valid_doc + "<p>50% off</p>", ["forbidden-expiring-promo:50%"]),
            ("missing_compile_time_constant", valid_doc.replace("compile-time constant", "static text"), ["body-missing:compile-time constant", "faq-ld-missing:compile-time constant", "faq-visible-missing:compile-time constant"]),
            ("missing_verify_no_promo_cmd", valid_doc.replace("ward audit --no-promo", "ward audit"), ["verify-offline-missing:ward audit --no-promo"]),
            ("missing_ward_no_tips", valid_doc.replace("WARD_NO_TIPS=1", "WARD_NO_PROMO=1"), ["body-missing:WARD_NO_TIPS=1", "faq-ld-missing:WARD_NO_TIPS=1", "faq-visible-missing:WARD_NO_TIPS=1"]),
            ("missing_ci_auto_hide", valid_doc.replace("or in CI.", "or in scripts."), ["body-missing-ci-auto-hide", "faq-ld-missing-ci-auto-hide", "faq-visible-missing-ci-auto-hide"]),
        )
        for label, sample, expected in cases:
            with self.subTest(case=label):
                self.assertEqual(_validate_privacy_lidnight_tip_sync(sample), expected)


def _validate_privacy_lidnight_tip_sync(doc_html: str) -> list[str]:
    normalized = re.sub(r'<span class="flag">([^<]*)</span>', r"\1", doc_html)
    issues: list[str] = []

    lower_doc = normalized.lower()
    for forbidden in ("half price", "half-price", "50%"):
        if forbidden in lower_doc:
            issues.append(f"forbidden-expiring-promo:{forbidden}")

    privacy_sec = _section_html(normalized, "privacy-guarantees")
    privacy_plain = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", privacy_sec)).split())
    for token in (
        "Lidnight",
        "compile-time constant",
        "TTY",
        "zero network calls",
        "zero telemetry",
        "zero extra file writes",
        "--no-promo",
        "WARD_NO_PROMO=1",
        "WARD_NO_TIPS=1",
        "piped",
        "--json",
        "--share",
    ):
        if token not in privacy_plain:
            issues.append(f"body-missing:{token}")
    if re.search(r"\bCI\b", privacy_plain) is None:
        issues.append("body-missing-ci-auto-hide")

    verify_sec = _section_html(normalized, "verify-offline")
    verify_plain = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", verify_sec)).split())
    if "ward audit --no-promo" not in verify_plain:
        issues.append("verify-offline-missing:ward audit --no-promo")

    ld_blocks = [
        json.loads(block)
        for block in re.findall(
            r'<script\s+type="application/ld\+json">(.*?)</script>',
            normalized,
            flags=re.DOTALL,
        )
    ]
    faq_blocks = [b for b in ld_blocks if b.get("@type") == "FAQPage"]
    if len(faq_blocks) != 1:
        return issues + ["faq-ld-count"]

    faq_ld_text = " ".join(
        f"{item.get('name', '')} {item.get('acceptedAnswer', {}).get('text', '')}"
        for item in faq_blocks[0].get("mainEntity", [])
    )
    faq_visible = " ".join(
        html.unescape(re.sub(r"<[^>]+>", " ", _section_html(normalized, "faq"))).split()
    )

    for scope, text in (("faq-ld", faq_ld_text), ("faq-visible", faq_visible)):
        for token in (
            "Lidnight",
            "one-time purchase",
            "compile-time constant",
            "TTY",
            "zero network calls",
            "zero telemetry",
            "zero extra file writes",
            "--no-promo",
            "WARD_NO_PROMO=1",
            "WARD_NO_TIPS=1",
            "piped",
            "--json",
            "--share",
        ):
            if token not in text:
                issues.append(f"{scope}-missing:{token}")
        if re.search(r"\bCI\b", text) is None:
            issues.append(f"{scope}-missing-ci-auto-hide")

    return issues


if __name__ == "__main__":
    unittest.main(verbosity=2)
