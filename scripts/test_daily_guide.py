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
        cls.html = DAILY_GUIDE.read_text(encoding="utf-8")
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
            "curl -fsSL https://github.com/whereisdw/ward/releases/latest/download/install.sh | sh",
        )
        quick_sec = _section_html(self.html, "quick-install")
        self.assertIn("Apple Silicon", quick_sec)
        self.assertIn('href="#install"', quick_sec)
        self.assertRegex(self.html, r'\bid="install"')


if __name__ == "__main__":
    unittest.main(verbosity=2)
