#!/usr/bin/env python3
"""Offline regression tests for docs/claude-code-audit/index.html.

Verifies that the Claude Code Session Log Audit SEO guide stays aligned with
ward's 4 install paths (curl, Homebrew, mise, Cargo), truthful local write
disclosures (~/.zshrc, ~/.config/mise/config.toml, last-audit.json), and
7-day default scan window with --days 30 hint.
"""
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
GUIDE = ROOT / "docs" / "claude-code-audit" / "index.html"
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


class ClaudeCodeAuditGuideTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = GUIDE.read_text(encoding="utf-8")
        cls.plain = _plain_text(GUIDE)
        cls.main_rs = MAIN_RS.read_text(encoding="utf-8")
        cls.readme = README_MD.read_text(encoding="utf-8")

    def test_four_install_paths_including_mise_and_aqua_registry(self) -> None:
        section = _section_html(self.html, "install-and-daily")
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

    def test_truthful_local_write_disclosures_include_mise_config(self) -> None:
        for pattern, reason in FORBIDDEN_WRITE_PATTERNS:
            with self.subTest(reason=reason):
                m = pattern.search(self.plain)
                if m is not None:
                    self.fail(
                        f"all-0010 violation in {GUIDE.relative_to(ROOT)}: "
                        f"{reason} (matched {m.group(0)!r})"
                    )

        note_match = re.search(r'<p\s+class="note">(.*?)</p>', _section_html(self.html, "log-paths"), flags=re.DOTALL)
        self.assertIsNotNone(note_match, msg="missing read-only guarantee note in #log-paths")
        assert note_match is not None
        note = note_match.group(1)
        for token in (
            "~/.zshrc",
            "~/.config/mise/config.toml",
            "mise use -g",
            "~/.local/state/ward/last-audit.json",
            "zero network calls",
            "zero telemetry",
        ):
            with self.subTest(disclosed_write=token):
                self.assertIn(token, note)

    def test_seven_day_default_window_and_days_30_hint(self) -> None:
        log_paths = _section_html(self.html, "log-paths")
        install_sec = _section_html(self.html, "install-and-daily")

        self.assertIn("defaults to the last 7 days", log_paths)
        self.assertIn("--days 30", log_paths)
        self.assertIn("defaults to the last 7 days", install_sec)
        self.assertIn("ward audit --days 30", install_sec)
        self.assertIn("days &lt; 30", install_sec)

        # Ensure no stale 30-day default claims or redundant --days 7 comments
        violations = []
        for lineno, line in enumerate(self.html.splitlines(), 1):
            for label in _find_line_violations(line):
                violations.append(f"{GUIDE.relative_to(ROOT)}:{lineno} ({label}): {line.strip()}")
        self.assertEqual(violations, [], msg="\n".join(violations))

        # Confirm src/main.rs matches the 7-day default and --days 30 hint
        self.assertIn("Older history? Try: ward audit --days 30", self.main_rs)


if __name__ == "__main__":
    unittest.main(verbosity=2)
