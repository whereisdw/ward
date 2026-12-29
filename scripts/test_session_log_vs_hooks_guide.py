#!/usr/bin/env python3
"""Offline regression tests for docs/session-log-audit-vs-config-hooks/index.html.

Verifies that the Session Log Audit vs. Static Config & Hooks SEO guide stays
aligned with ward's 4 install paths (curl, Homebrew, mise, Cargo), truthful
local write disclosures across the page and FAQPage JSON-LD (~/.zshrc,
~/.config/mise/config.toml, last-audit.json), and 7-day default scan window
with --days 30 hint.
"""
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
GUIDE = ROOT / "docs" / "session-log-audit-vs-config-hooks" / "index.html"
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


class SessionLogVsHooksGuideTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = re.sub(r'<span class="flag">([^<]*)</span>', r"\1", GUIDE.read_text(encoding="utf-8"))
        cls.plain = _plain_text(GUIDE)
        cls.main_rs = MAIN_RS.read_text(encoding="utf-8")
        cls.readme = README_MD.read_text(encoding="utf-8")

    def test_four_install_paths_including_mise_and_aqua_registry(self) -> None:
        section = _section_html(self.html, "install-and-run")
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

        self.assertIn("mise use -g aqua:whereisdw/ward", self.readme)

    def test_truthful_local_write_disclosures_synced_across_note_faq_and_json_ld(self) -> None:
        for pattern, reason in FORBIDDEN_WRITE_PATTERNS:
            with self.subTest(reason=reason):
                m = pattern.search(self.plain)
                if m is not None:
                    self.fail(
                        f"all-0010 violation in {GUIDE.relative_to(ROOT)}: "
                        f"{reason} (matched {m.group(0)!r})"
                    )

        install_sec = _section_html(self.html, "install-and-run")
        note_match = re.search(r'<p\s+class="note">(.*?)</p>', install_sec, flags=re.DOTALL)
        self.assertIsNotNone(note_match, msg="missing local write disclosure note in #install-and-run")
        assert note_match is not None
        faq_sec = _section_html(self.html, "faq")

        blocks = re.findall(
            r'<script\s+type=["\']application/ld\+json["\']\s*>(.*?)</script>',
            self.html,
            flags=re.DOTALL | re.IGNORECASE,
        )
        faq_ld = next(
            (d for d in (json.loads(b) for b in blocks) if isinstance(d, dict) and d.get("@type") == "FAQPage"),
            None,
        )
        self.assertIsNotNone(faq_ld, msg="missing FAQPage JSON-LD block")
        assert faq_ld is not None
        faq_ld_text = " ".join(e["acceptedAnswer"]["text"] for e in faq_ld.get("mainEntity", []))

        for surface_name, text in (
            ("#install-and-run .note", note_match.group(1)),
            ("#faq", faq_sec),
            ("FAQPage JSON-LD", faq_ld_text),
        ):
            for token in (
                "~/.zshrc",
                "~/.config/mise/config.toml",
                "mise use -g",
                "~/.local/state/ward/last-audit.json",
                "zero network calls",
                "zero telemetry",
            ):
                with self.subTest(surface=surface_name, token=token):
                    self.assertIn(token, text)

    def test_seven_day_default_window_and_days_30_hint(self) -> None:
        combine_sec = _section_html(self.html, "combine-both")
        install_sec = _section_html(self.html, "install-and-run")

        for section_name, section in (("#combine-both", combine_sec), ("#install-and-run", install_sec)):
            with self.subTest(section=section_name):
                self.assertIn("v0.1.69", section)
                self.assertIn("v0.1.68", section)
                self.assertIn("30 days", section)
                self.assertIn("--days 30", section)

        self.assertIn("defaults to the last 7 days", combine_sec)
        self.assertIn("default 7-day audit", install_sec)
        self.assertIn("v0.1.69+", install_sec)
        self.assertIn("normal <code>ward audit</code> output with sessions found", install_sec)
        self.assertIn("--since-last</code> deltas omit it", install_sec)
        self.assertIn("--days 365", install_sec)
        self.assertNotIn("(hinted when scanning <code>days &lt; 30</code>)", install_sec)

        violations = []
        for lineno, line in enumerate(self.html.splitlines(), 1):
            for label in _find_line_violations(line):
                violations.append(f"{GUIDE.relative_to(ROOT)}:{lineno} ({label}): {line.strip()}")
        self.assertEqual(violations, [], msg="\n".join(violations))

        prod_rs = self.main_rs.split("\n#[cfg(test)]\nmod tests {", 1)[0]
        for prod_token in (
            "const DEFAULT_DAYS: u64 = 7;",
            "const WIDER_HISTORY_DAYS: u64 = 30;",
            "if !is_since_last_delta && days < WIDER_HISTORY_DAYS",
            "Older history? Try: ward audit --days {WIDER_HISTORY_DAYS}",
            "Older history? Try: ward audit --days 365",
        ):
            with self.subTest(prod_token=prod_token):
                self.assertIn(prod_token, prod_rs)

    def test_version_and_hint_scope_claim_guard_table(self) -> None:
        """Table-driven guard over the defect class: unqualified 7-day defaults or overly broad --days 30 hints."""

        def check_claims(snippet: str) -> list[str]:
            errors: list[str] = []
            text = re.sub(r"<[^>]+>", "", snippet).replace("&lt;", "<")
            if re.search(r"\b(?:defaults?\s+to\s+(?:the\s+last\s+)?7\s+days|default\s+7-day|7\s+days\s+by\s+default)\b", text, re.I):
                if "v0.1.69" not in text:
                    errors.append("missing_v0_1_69_qualification")
                if not re.search(r"(?:earlier\s+releases|v0\.1\.68).*?30\s+days|30\s+days\s+in\s+earlier\s+releases", text, re.I):
                    errors.append("missing_earlier_release_30d_note")
            if re.search(r"hinted\s+when\s+scanning\s+days\s*<\s*30", text, re.I):
                errors.append("overly_broad_hint_condition")
            if "--days 30" in text and "hint" in text.lower():
                if not re.search(r"normal\s+ward\s+audit\s+output\s+with\s+sessions\s+found", text, re.I):
                    errors.append("unscoped_days_30_hint")
            return errors

        cases = [
            (
                "unqualified_7d_default",
                "ward audit defaults to the last 7 days of history.",
                ["missing_v0_1_69_qualification", "missing_earlier_release_30d_note"],
            ),
            (
                "qualified_7d_missing_earlier_30d",
                "Starting in v0.1.69, ward audit defaults to the last 7 days.",
                ["missing_earlier_release_30d_note"],
            ),
            (
                "overly_broad_hint_phrase",
                "Starting in v0.1.69, run a default 7-day audit (earlier releases scan 30 days) with --days 30 (hinted when scanning days < 30).",
                ["overly_broad_hint_condition", "unscoped_days_30_hint"],
            ),
            (
                "unscoped_hint_without_normal_sessions_guard",
                "Starting in v0.1.69, ward audit defaults to the last 7 days (v0.1.68 defaults to 30 days) and prints a --days 30 hint.",
                ["unscoped_days_30_hint"],
            ),
            (
                "valid_cli_comment_line",
                "ward audit # scan the last 7 days by default in v0.1.69+ (30 days in earlier releases; --days 30 to widen)",
                [],
            ),
            (
                "valid_combine_both_section",
                _section_html(self.html, "combine-both"),
                [],
            ),
            (
                "valid_install_and_run_section",
                _section_html(self.html, "install-and-run"),
                [],
            ),
        ]

        for name, snippet, expected in cases:
            with self.subTest(case=name):
                self.assertEqual(check_claims(snippet), expected)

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

    def test_install_and_run_raycast_store_requires_local_ward_cli_first(self) -> None:
        section = _section_html(self.html, "install-and-run")
        cargo_cmd = "cargo install --git https://github.com/whereisdw/ward"
        store_url = "https" + "://raycast.com/dawon_lee/ward-audit"
        store_href = f'href="{store_url}"'
        guide_href = 'href="../raycast-ai-agent-audit/"'
        prereq = "after installing the local ward CLI"

        self.assertIn(cargo_cmd, section, msg="#install-and-run missing cargo install command")
        self.assertIn(store_href, section, msg="#install-and-run missing official Raycast Store link")
        self.assertLess(
            section.index(cargo_cmd),
            section.index(store_href),
            msg="Raycast Store link must appear right below cargo install --git in #install-and-run",
        )

        paragraphs = re.findall(r"<p\b[^>]*>.*?</p>", section, flags=re.DOTALL | re.IGNORECASE)
        raycast_ps = [p for p in paragraphs if store_href in p]
        self.assertEqual(len(raycast_ps), 1, msg="expected 1 Raycast Store paragraph in #install-and-run")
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

    def test_install_and_run_raycast_guided_setup_view_and_symlink_table(self) -> None:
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

        section = _section_html(self.html, "install-and-run")
        store_url = "https" + "://raycast.com/dawon_lee/ward-audit"
        store_href = f'href="{store_url}"'
        paragraphs = re.findall(r"<p\b[^>]*>.*?</p>", section, flags=re.DOTALL | re.IGNORECASE)
        raycast_ps = [p for p in paragraphs if store_href in p]
        self.assertEqual(len(raycast_ps), 1, msg="expected 1 Raycast Store paragraph in #install-and-run")
        raycast_plain = " ".join(re.sub(r"<[^>]+>", "", raycast_ps[0]).split())

        self.assertEqual(
            find_guided_setup_view_violations(raycast_plain),
            [],
            msg=f"#install-and-run Raycast paragraph failed guided setup view check: {raycast_plain!r}",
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
            ("missing_guided_setup_view", valid_sample.replace("guided setup view", "setup screen"), ["missing-guided-setup-view"]),
            ("missing_enoent", valid_sample.replace("ENOENT", "missing binary"), ["missing-enoent"]),
            ("missing_copyable_brew_cargo", valid_sample.replace("copyable Homebrew (Apple Silicon) and Cargo (Intel Mac)", "install"), ["missing-copyable-brew-cargo"]),
            ("false_copyable_curl", valid_sample.replace("Cargo (Intel Mac)", "Cargo (Intel Mac), and curl"), ["false-copyable-curl"]),
            ("missing_recheck", valid_sample.replace("re-check", "retry"), ["missing-recheck"]),
            ("missing_mise_symlink", valid_sample.replace("if you installed via mise, first symlink ward to ~/.local/bin/ward so Raycast detects it; ", ""), ["missing-mise-symlink"]),
            ("false_cargo_symlink", valid_sample.replace("if you installed via mise, first symlink", "if you installed via mise or Cargo, first symlink"), ["false-cargo-symlink"]),
            ("missing_cargo_auto_detect_path", valid_sample.replace(" at ~/.cargo/bin/ward", ""), ["missing-cargo-auto-detect-path"]),
        )
        for label, sample, expected in cases:
            with self.subTest(case=label):
                self.assertEqual(find_guided_setup_view_violations(sample), expected)


if __name__ == "__main__":
    unittest.main(verbosity=2)
