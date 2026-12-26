#!/usr/bin/env python3
"""Offline regression gate for docs/ai-agent-secret-leak-check/index.html.

Verifies that the AI Agent Secret & .env Leak Check SEO guide stays aligned with
ward's 4 install paths (curl, Homebrew, mise via aqua-registry v4.611.0, Cargo),
7-day default scan with --days 30 hint, and truthful local-write disclosures
(including ~/.config/mise/config.toml).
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
SECRET_LEAK_GUIDE = ROOT / "docs" / "ai-agent-secret-leak-check" / "index.html"
MAIN_RS = ROOT / "src" / "main.rs"
README_MD = ROOT / "README.md"


def _section_html(html: str, section_id: str) -> str:
    m = re.search(
        rf'<section\b[^>]*\bid="{re.escape(section_id)}"[^>]*>(.*?)</section>',
        html,
        flags=re.DOTALL,
    )
    if m is None:
        raise AssertionError(
            f"missing <section id={section_id!r}> in {SECRET_LEAK_GUIDE.relative_to(ROOT)}"
        )
    return m.group(1)


class SecretLeakGuideTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = SECRET_LEAK_GUIDE.read_text(encoding="utf-8")
        cls.plain = _plain_text(SECRET_LEAK_GUIDE)
        cls.main_rs = MAIN_RS.read_text(encoding="utf-8")
        cls.readme = README_MD.read_text(encoding="utf-8")

    def test_four_install_paths_including_mise_aqua_registry(self) -> None:
        section = _section_html(self.html, "install-and-daily")
        for token in (
            "curl -fsSL https://github.com/whereisdw/ward/releases/latest/download/install.sh | sh",
            "brew install whereisdw/ward/ward",
            "mise use -g aqua:whereisdw/ward",
            "mise 2026.12.18",
            "aqua-registry v4.611.0",
            "~/.config/mise/config.toml",
            "Apple Silicon macOS",
            "cargo install --git https://github.com/whereisdw/ward",
        ):
            with self.subTest(token=token):
                self.assertIn(token, section)

        self.assertIn("mise use -g aqua:whereisdw/ward", self.readme)

    def test_seven_day_default_and_days_30_hint(self) -> None:
        section = _section_html(self.html, "install-and-daily")
        for token in (
            "7-day default",
            "last 7 days",
            "Older history? Try: ward audit --days 30",
            "ward audit --days 30",
            "ward audit --since-last",
        ):
            with self.subTest(token=token):
                self.assertIn(token, section)

        self.assertIn("const DEFAULT_DAYS: u64 = 7;", self.main_rs)
        self.assertIn("const WIDER_HISTORY_DAYS: u64 = 30;", self.main_rs)

        violations: list[str] = []
        for lineno, line in enumerate(self.html.splitlines(), 1):
            for label in _find_line_violations(line):
                violations.append(f"line {lineno} ({label}): {line.strip()}")
        self.assertEqual(violations, [], msg="stale default-window wording:\n" + "\n".join(violations))

    def test_truthful_local_write_disclosure_includes_mise_config(self) -> None:
        for pattern, reason in FORBIDDEN_WRITE_PATTERNS:
            with self.subTest(reason=reason):
                m = pattern.search(self.plain)
                if m is not None:
                    self.fail(
                        f"all-0010 violation in {SECRET_LEAK_GUIDE.relative_to(ROOT)}: "
                        f"{reason} (matched {m.group(0)!r})"
                    )

        log_paths = _section_html(self.html, "log-paths")
        note_match = re.search(r'<p\s+class="note">(.*?)</p>', log_paths, flags=re.DOTALL)
        self.assertIsNotNone(note_match, msg="missing .note read-only guarantee in #log-paths")
        assert note_match is not None
        note_html = note_match.group(1)
        for token in (
            "~/.zshrc",
            "~/.config/mise/config.toml",
            "mise use -g",
            "~/.local/state/ward/last-audit.json",
            "ward audit --since-last",
            "zero network calls",
            "zero telemetry",
        ):
            with self.subTest(disclosed=token):
                self.assertIn(token, note_html)

    def test_scan_targets_and_static_scope_documented(self) -> None:
        log_paths = _section_html(self.html, "log-paths")
        for token in (
            "~/.claude/projects/**/*.jsonl",
            "~/.codex/sessions/**/*.jsonl",
            "~/.claude/history.jsonl",
            "~/.codex/history.jsonl",
            ".claude/settings.local.json",
            "~/.codex/rules/default.rules",
            "rules_findings",
        ):
            with self.subTest(token=token):
                self.assertIn(token, log_paths)

        shell_scope = _section_html(self.html, "shell-scope")
        for token in ("Static log analysis only", "heredoc", "eval"):
            with self.subTest(token=token):
                self.assertIn(token, shell_scope)


if __name__ == "__main__":
    unittest.main(verbosity=2)
