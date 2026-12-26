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
        cls.html = GUIDE.read_text(encoding="utf-8")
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

        self.assertIn("defaults to the last 7 days", combine_sec)
        self.assertIn("--days 30", combine_sec)
        self.assertIn("default 7-day audit", install_sec)
        self.assertIn("ward audit --days 30", install_sec)
        self.assertIn("days &lt; 30", install_sec)

        violations = []
        for lineno, line in enumerate(self.html.splitlines(), 1):
            for label in _find_line_violations(line):
                violations.append(f"{GUIDE.relative_to(ROOT)}:{lineno} ({label}): {line.strip()}")
        self.assertEqual(violations, [], msg="\n".join(violations))

        self.assertIn("Older history? Try: ward audit --days 30", self.main_rs)


if __name__ == "__main__":
    unittest.main(verbosity=2)
