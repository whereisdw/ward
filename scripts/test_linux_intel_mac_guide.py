#!/usr/bin/env python3
"""Verify docs/linux-intel-mac-cargo-audit/index.html install paths, 7-day default, and write disclosures."""

from __future__ import annotations

import pathlib
import re
import unittest

from scripts.test_default_window_docs import _find_line_violations
from scripts.test_truthful_write_claims import FORBIDDEN_WRITE_PATTERNS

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
        raise AssertionError(f"Missing <section id=\"{section_id}\"> in {GUIDE_PATH.name}")
    return match.group(1)


class LinuxIntelMacGuideTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = GUIDE_PATH.read_text(encoding="utf-8")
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

    def test_default_7_day_window_and_wider_history_hint_match_main_rs(self) -> None:
        self.assertIn("const DEFAULT_DAYS: u64 = 7;", self.main_rs)
        self.assertIn("const WIDER_HISTORY_DAYS: u64 = 30;", self.main_rs)
        self.assertIn("Older history? Try: ward audit --days 30", self.main_rs)

        for token in (
            "7-day default",
            "last 7 days",
            "ward audit --days 7",
            "ward audit --days 30",
            "Older history? Try: ward audit --days 30",
            "default text output",
            "under 30 days",
            "<code>--json</code>",
            "<code>--share</code>",
            "<code>--since-last</code>",
        ):
            self.assertIn(
                token,
                self.commands_section,
                f"Missing 7-day default / --days 30 hint token `{token}` in #linux-intel-commands",
            )

        violations = _find_line_violations(self.html)
        self.assertEqual(
            violations,
            [],
            f"Found stale 30-day default or redundant --days 7 phrasing: {violations}",
        )

    def test_truthful_local_write_disclosure_includes_mise_config(self) -> None:
        for pattern, reason in FORBIDDEN_WRITE_PATTERNS:
            self.assertIsNone(
                pattern.search(self.html),
                f"Forbidden write claim matched ({reason})",
            )

        note_match = re.search(r'<p class="note">(.*?)</p>', self.install_section, re.DOTALL)
        self.assertIsNotNone(note_match, "Expected .note disclosure paragraph in #cargo-install")
        note = note_match.group(1)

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
                note,
                f"Read-only guarantee note must disclose `{token}`",
            )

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


if __name__ == "__main__":
    unittest.main()
