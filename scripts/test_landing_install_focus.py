#!/usr/bin/env python3
"""Verify docs/index.html leads with the two-line Homebrew install box,
keeps a one-line curl fallback + Inspect install.sh note directly below it,
and folds secondary install/integration methods (including curl copy button)
into #other-install-methods."""

from html.parser import HTMLParser
from pathlib import Path
import re
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
LANDING_HTML = REPO_ROOT / "docs" / "index.html"


class _TagAttrParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.attrs: dict[str, str | None] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if not self.attrs:
            self.attrs = dict(attrs)


def _extract_block(html: str, pattern: str, label: str) -> str:
    match = re.search(pattern, html, re.DOTALL)
    if not match:
        raise AssertionError(f"Could not find {label} in docs/index.html")
    return match.group(0)


class LandingInstallFocusTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = re.sub(r'<span class="flag">([^<]*)</span>', r"\1", LANDING_HTML.read_text(encoding="utf-8"))
        cls.hero_install = _extract_block(
            cls.html,
            r'<section\b[^>]*\bid="hero-install"[^>]*>.*?</section>',
            '#hero-install section',
        )
        cls.below_fold = _extract_block(
            cls.html,
            r'<section\b[^>]*\bclass="[^"]*\bbelow-fold\b[^"]*"[^>]*>.*?</section>',
            '.below-fold section',
        )

    def _extract_other_install_details(self) -> str:
        return _extract_block(
            self.hero_install,
            r'<details\b[^>]*\bid="other-install-methods"[^>]*>.*?</details>',
            '<details id="other-install-methods"> inside #hero-install',
        )

    def test_hero_install_has_collapsed_other_install_methods_details(self) -> None:
        details_html = self._extract_other_install_details()
        open_tag_match = re.match(r"<details\b[^>]*>", details_html)
        self.assertIsNotNone(open_tag_match)

        parser = _TagAttrParser()
        parser.feed(open_tag_match.group(0))
        self.assertNotIn(
            "open",
            parser.attrs,
            "#other-install-methods must be collapsed by default (no open attribute)",
        )

        summary_match = re.search(r"<summary\b[^>]*>(.*?)</summary>", details_html, re.DOTALL)
        self.assertIsNotNone(summary_match, "#other-install-methods must have a <summary>")
        self.assertTrue(
            summary_match.group(1).strip(),
            "#other-install-methods <summary> must not be empty",
        )

    def test_hero_install_exposes_homebrew_box_and_curl_note_outside_details(self) -> None:
        details_html = self._extract_other_install_details()
        exposed_hero = self.hero_install.replace(details_html, "")

        for required in (
            'id="install-cmd"',
            "brew install whereisdw/ward/ward\nward audit",
            'id="copy-btn"',
            "Apple Silicon Macs only.",
            "<code>brew</code> does not run an audit for you",
            "curl -fsSL https://github.com/whereisdw/ward/releases/latest/download/install.sh | sh",
            "runs your first <code>ward audit</code> automatically",
            'id="inspect-install-link"',
        ):
            self.assertIn(
                required,
                exposed_hero,
                f"Primary Homebrew box / curl fallback content {required!r} must stay exposed in #hero-install",
            )

        for folded_only in (
            "curl-cmd",
            "copy-curl-btn",
            "brew-cmd",
            "copy-brew-btn",
            "mise-cmd",
            "cargo-cmd",
            "plugin-marketplace-cmd",
            "plugin-cmd",
            "raycast-cmd",
            "mise use",
            "cargo install",
            "/plugin marketplace",
            "/plugin install",
            "raycast-ward",
        ):
            self.assertNotIn(
                folded_only,
                exposed_hero,
                f"Secondary install/integration {folded_only!r} must not be exposed outside #other-install-methods",
            )

    def test_other_install_methods_contains_all_five_secondary_options(self) -> None:
        details_html = self._extract_other_install_details()
        expected_tokens = (
            'id="curl-cmd"',
            'id="copy-curl-btn"',
            "curl -fsSL https://github.com/whereisdw/ward/releases/latest/download/install.sh | sh",
            'id="mise-cmd"',
            'id="copy-mise-btn"',
            "mise use -g aqua:whereisdw/ward",
            "mise 2026.12.18 or newer",
            'id="cargo-cmd"',
            'id="copy-cargo-btn"',
            "cargo install --git https://github.com/whereisdw/ward",
            "Claude Code plugin",
            'id="plugin-marketplace-cmd"',
            'id="copy-plugin-marketplace-btn"',
            "/plugin marketplace add whereisdw/ward",
            'id="plugin-cmd"',
            'id="copy-plugin-btn"',
            "/plugin install ward@ward",
            "Raycast extension",
            'id="raycast-cmd"',
            'id="copy-raycast-btn"',
            "gh repo clone whereisdw/raycast-ward",
            "https://github.com/whereisdw/raycast-ward",
        )
        for token in expected_tokens:
            self.assertIn(
                token,
                details_html,
                f"Expected {token!r} inside #other-install-methods",
            )
        for not_in_details in ('id="brew-cmd"', 'id="copy-brew-btn"'):
            self.assertNotIn(
                not_in_details,
                details_html,
                f"Primary Homebrew command {not_in_details!r} must not be duplicated inside #other-install-methods",
            )

    def test_below_fold_removes_plugin_and_raycast_install_blocks(self) -> None:
        for removed in (
            "Claude Code plugin",
            "Raycast extension",
            "plugin-marketplace-cmd",
            "plugin-cmd",
            "raycast-cmd",
            "raycast-ward",
        ):
            self.assertNotIn(
                removed,
                self.below_fold,
                f".below-fold must no longer contain {removed!r}",
            )

        for kept in (
            "Daily delta check",
            'id="daily-cmd"',
            "Anonymous sharing",
            'id="share-cmd"',
            'id="share-markdown-cmd"',
            'id="detection-scope"',
        ):
            self.assertIn(
                kept,
                self.below_fold,
                f".below-fold must still contain {kept!r}",
            )


if __name__ == "__main__":
    unittest.main()
