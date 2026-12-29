#!/usr/bin/env python3
"""Offline regression gate for docs/daily-ai-agent-audit/index.html.

Verifies that the Daily AI Agent Audit SEO guide stays aligned with ward 0.1.68+
behavior in src/main.rs, README.md, and test_truthful_write_claims.py:
- scan targets (.claude/settings.local.json in session working folders,
  ~/.codex/rules/default.rules, session JSONLs, and prompt history)
- --since-last checkpoint write disclosure and --share --since-last checked N/7 days
- mise install command and Apple Silicon macOS / mise 2026.12.18+ scope
- truthful write claims matching test_truthful_write_claims.py
"""
import html as html_lib
import json
import pathlib
import re
import sys
import unittest

SCRIPTS_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from test_truthful_write_claims import FORBIDDEN_WRITE_PATTERNS, _plain_text

ROOT = SCRIPTS_DIR.parent
DAILY_GUIDE = ROOT / "docs" / "daily-ai-agent-audit" / "index.html"
MAIN_RS = ROOT / "src" / "main.rs"
README_MD = ROOT / "README.md"


def _section_html(html: str, section_id: str) -> str:
    m = re.search(
        rf'<section\b[^>]*\bid="{re.escape(section_id)}"[^>]*>(.*?)</section>',
        html,
        flags=re.DOTALL,
    )
    if m is None:
        raise AssertionError(f"missing <section id={section_id!r}> in {DAILY_GUIDE.relative_to(ROOT)}")
    return m.group(1)


class DailyGuideTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = re.sub(r'<span class="flag">([^<]*)</span>', r"\1", DAILY_GUIDE.read_text(encoding="utf-8"))
        cls.plain = _plain_text(DAILY_GUIDE)
        cls.main_rs = MAIN_RS.read_text(encoding="utf-8")
        cls.readme = README_MD.read_text(encoding="utf-8")

    def test_scan_targets_match_codebase(self) -> None:
        section = _section_html(self.html, "what-daily-checks-cover")
        for token in (
            "~/.claude/projects/**/*.jsonl",
            "~/.codex/sessions/**/*.jsonl",
            "~/.claude/history.jsonl",
            "~/.codex/history.jsonl",
            ".claude/settings.local.json",
            "working folder",
            "~/.codex/rules/default.rules",
            "separately from executed agent action counts",
        ):
            with self.subTest(token=token):
                self.assertIn(token, section)

        # Confirm src/main.rs actually implements these extra scan targets
        self.assertIn("settings.local.json", self.main_rs)
        self.assertIn("default.rules", self.main_rs)

    def test_daily_guide_accuracy_invariants_table(self) -> None:
        section = _section_html(self.html, "what-daily-checks-cover")
        ul_match = re.search(r"<ul>(.*?)</ul>", section, flags=re.DOTALL)
        self.assertIsNotNone(ul_match, msg="missing <ul> in #what-daily-checks-cover")
        assert ul_match is not None
        ul_html = ul_match.group(1)
        after_ul = section[ul_match.end() :]
        after_ul_plain = " ".join(re.sub(r"<[^>]+>", " ", after_ul).split())
        li_items = re.findall(r"<li\b[^>]*>.*?</li>", ul_html, flags=re.DOTALL)

        cases = [
            (
                "four-risk-categories-list-has-4-items",
                len(li_items) == 4,
                f"expected 4 <li> items under 'four risk categories', got {len(li_items)}",
            ),
            (
                "approval-rules-described-outside-four-category-list",
                "Approval-rule" not in ul_html and "default.rules" in after_ul and "settings.local.json" in after_ul,
                "approval-rule files must be described in a separate <p> after </ul>",
            ),
            (
                "default-rules-modified-within-scan-window",
                re.search(
                    r"default\.rules[^.]*modified[^.]*(?:scan window|last check)",
                    after_ul_plain,
                    re.IGNORECASE,
                )
                is not None,
                "default.rules must state it is only scanned when modified within the scan window",
            ),
            (
                "settings-local-scoped-to-session-working-folders",
                re.search(
                    r"settings\.local\.json[^.]*working folder",
                    after_ul_plain,
                    re.IGNORECASE,
                )
                is not None,
                "settings.local.json must state it applies to working folders with Claude Code sessions in the window",
            ),
            (
                "no-false-still-surfaced-promise-for-unchanged-default-rules",
                "still surfaced when logs have no new risks" not in section,
                "must not promise unchanged default.rules are still surfaced when logs have no new risks",
            ),
        ]
        for label, ok, msg in cases:
            with self.subTest(case=label):
                self.assertTrue(ok, msg=msg)

    def test_since_last_checkpoint_and_share_checked_days(self) -> None:
        section = _section_html(self.html, "daily-commands")
        for token in (
            "ward audit --since-last",
            "ward audit --share --since-last",
            "--share --markdown --since-last",
            "checked N/7 days",
            "~/.local/state/ward/last-audit.json",
            "timestamp, counts, and recent check dates",
            "no file paths or secrets",
        ):
            with self.subTest(token=token):
                self.assertIn(token, section)

        # Confirm src/main.rs matches checkpoint & checked N/7 days behavior
        self.assertIn("last-audit.json", self.main_rs)
        self.assertIn("checked {checked}/7 days", self.main_rs)
        self.assertIn("checked {checked_days}/7 days", self.main_rs)

    def test_mise_install_option_and_scope(self) -> None:
        section = _section_html(self.html, "install-options")
        for token in (
            "mise use -g aqua:whereisdw/ward",
            "mise 2026.12.18+",
            "Apple Silicon macOS",
            "brew install whereisdw/ward/ward",
            "cargo install --git https://github.com/whereisdw/ward",
        ):
            with self.subTest(token=token):
                self.assertIn(token, section)

        # Align with README.md mise command
        self.assertIn("mise use -g aqua:whereisdw/ward", self.readme)

        # Raycast extension runs 7/30/90-day audits via "Audit AI Agents", not --since-last daily checks
        self.assertNotIn("run your daily check from Raycast", section)
        self.assertIn("Audit AI Agents", section)
        self.assertIn("7/30/90-day", section)

    def test_install_section_raycast_sentence_requires_ward_cli_before_store_link(self) -> None:
        section = _section_html(self.html, "install-options")
        store_url = "https" + "://raycast.com/dawon_lee/ward-audit"
        store_href = f'href="{store_url}"'
        paragraphs = re.findall(r"<p\b[^>]*>.*?</p>", section, flags=re.DOTALL | re.IGNORECASE)
        raycast_ps = [p for p in paragraphs if "Raycast extension on macOS" in p]
        self.assertEqual(len(raycast_ps), 1, msg="expected 1 Raycast extension paragraph in #install-options")
        raycast_p = raycast_ps[0]
        self.assertIn(
            "after installing the ward cli",
            raycast_p.lower(),
            msg="daily guide Raycast sentence must start with 'after installing the ward CLI'",
        )
        self.assertIn("ward CLI", raycast_p, msg="daily guide Raycast sentence missing 'ward CLI'")
        self.assertIn(store_href, raycast_p, msg="daily guide Raycast sentence missing Raycast Store link")
        self.assertLess(
            raycast_p.index("ward CLI"),
            raycast_p.index(store_href),
            msg="daily guide Raycast sentence must mention ward CLI before the Raycast Store link",
        )

    def test_install_section_raycast_guided_setup_view_and_symlink_table(self) -> None:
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

        section = _section_html(self.html, "install-options")
        store_href = 'href="' + "https" + '://raycast.com/dawon_lee/ward-audit"'
        paragraphs = re.findall(r"<p\b[^>]*>.*?</p>", section, flags=re.DOTALL | re.IGNORECASE)
        raycast_ps = [p for p in paragraphs if store_href in p]
        self.assertEqual(len(raycast_ps), 1, msg="expected 1 Raycast Store paragraph in #install-options")
        raycast_plain = " ".join(html_lib.unescape(re.sub(r"<[^>]+>", "", raycast_ps[0])).split())

        self.assertEqual(
            find_guided_setup_view_violations(raycast_plain),
            [],
            msg=f"#install-options Raycast paragraph failed guided setup view check: {raycast_plain!r}",
        )

        valid_sample = (
            "Raycast extension on macOS — after installing the ward CLI above (if you installed via "
            "mise, first symlink ward to ~/.local/bin/ward so Raycast detects it; Homebrew, curl, and "
            "Cargo at ~/.cargo/bin/ward are detected automatically), install in one click from the "
            'Raycast Store to run 7/30/90-day audits via the "Audit AI Agents" command in Raycast. '
            "If the ward CLI is missing on first run, the extension opens a guided setup view instead "
            "of a raw ENOENT error, with copyable Homebrew (Apple Silicon) and Cargo (Intel Mac) "
            "install commands and a re-check action once installed."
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

    def test_truthful_write_claims_alignment(self) -> None:
        for pattern, reason in FORBIDDEN_WRITE_PATTERNS:
            with self.subTest(reason=reason):
                m = pattern.search(self.plain)
                if m is not None:
                    self.fail(
                        f"all-0010 violation in {DAILY_GUIDE.relative_to(ROOT)}: "
                        f"{reason} (matched {m.group(0)!r})"
                    )

        section = _section_html(self.html, "daily-commands")
        for token in ("~/.zshrc", "~/.local/state/ward/last-audit.json"):
            with self.subTest(disclosed_write=token):
                self.assertIn(token, section)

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
        self.assertIn("https://github.com/whereisdw/ward/blob/main/install.sh", quick_sec)
        self.assertIn('href="#install"', quick_sec)
        self.assertRegex(self.html, r'\bid="install"')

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

        faq_section = _section_html(self.html, "faq")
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
            "ward audit --since-last",
            "checked N/7 days",
            "last 7 days",
            "--days 30",
            "[masked]",
            "zero network calls",
            "zero telemetry",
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
