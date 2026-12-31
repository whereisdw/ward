#!/usr/bin/env python3
"""Verify docs/index.html leads with the simplified two-line Homebrew install box
(single Copy button + 'Apple Silicon Macs only.' note), folds curl + Inspect install.sh
and secondary integrations into #other-install-methods, moves copy-share-btn into
.below-fold Anonymous sharing, and exposes 4 featured guides + #more-guides."""

import html as html_lib
from html.parser import HTMLParser
import json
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

    def test_hero_install_exposes_homebrew_box_and_apple_silicon_note_only(self) -> None:
        details_html = self._extract_other_install_details()
        exposed_hero = self.hero_install.replace(details_html, "")

        for required in (
            'id="install-cmd"',
            "brew install whereisdw/ward/ward\nward audit",
            'id="copy-btn"',
            "Apple Silicon Macs only.",
        ):
            self.assertIn(
                required,
                exposed_hero,
                f"Primary Homebrew box content {required!r} must stay exposed in #hero-install",
            )

        exposed_buttons = re.findall(r"<button\b[^>]*>", exposed_hero)
        self.assertEqual(
            len(exposed_buttons),
            1,
            f"#hero-install exposed area must have exactly 1 Copy button, found: {exposed_buttons}",
        )
        self.assertIn('id="copy-btn"', exposed_buttons[0])

        alt_match = re.search(r'<div\b[^>]*class="install-alt"[^>]*>(.*?)</div>', exposed_hero, flags=re.DOTALL)
        self.assertIsNotNone(alt_match, "#hero-install missing .install-alt")
        assert alt_match is not None
        alt_plain = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", alt_match.group(1))).strip()
        self.assertEqual(
            alt_plain,
            "Apple Silicon Macs only.",
            f"#hero-install .install-alt must be a single 'Apple Silicon Macs only.' line, got: {alt_plain!r}",
        )

        for folded_only in (
            "copy-share-btn",
            "Copy share line",
            "Copy link blurb",
            "curl -fsSL",
            "releases/latest/download/install.sh",
            "inspect-install-link",
            "Inspect install.sh",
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
                f"Secondary install/share element {folded_only!r} must not be exposed outside #other-install-methods",
            )

    def test_other_install_methods_contains_all_five_secondary_options(self) -> None:
        details_html = self._extract_other_install_details()
        expected_tokens = (
            'id="curl-cmd"',
            'id="copy-curl-btn"',
            "curl -fsSL https://github.com/whereisdw/ward/releases/latest/download/install.sh | sh",
            "Runs your first <code>ward audit</code> automatically",
            'id="inspect-install-link"',
            "Inspect install.sh",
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
            'id="copy-share-btn"',
            "Copy link blurb",
            'id="detection-scope"',
        ):
            self.assertIn(
                kept,
                self.below_fold,
                f".below-fold must still contain {kept!r}",
            )

        anon_card_match = re.search(
            r"<div>\s*<strong>Anonymous sharing</strong>.*?</div>",
            self.below_fold,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(anon_card_match, ".below-fold missing Anonymous sharing card")
        assert anon_card_match is not None
        self.assertIn(
            'id="copy-share-btn"',
            anon_card_match.group(0),
            "copy-share-btn must live inside .below-fold Anonymous sharing card",
        )

    def test_guides_exposes_four_featured_and_folds_remaining_in_more_guides(self) -> None:
        featured = [
            "claude-code-audit/",
            "codex-audit/",
            "ai-agent-secret-leak-check/",
            "daily-ai-agent-audit/",
        ]

        def validate_guides_partition(
            disk_hrefs: set[str],
            exposed_hrefs: list[str],
            folded_hrefs: list[str],
            summary_text: str,
        ) -> list[str]:
            errors: list[str] = []
            if exposed_hrefs != featured:
                errors.append(f"featured-mismatch:{exposed_hrefs}")
            if len(folded_hrefs) != len(set(folded_hrefs)):
                errors.append("duplicate-folded")
            overlap = set(exposed_hrefs) & set(folded_hrefs)
            if overlap:
                errors.append(f"overlap:{sorted(overlap)}")
            expected_remaining = disk_hrefs - set(featured)
            if set(folded_hrefs) != expected_remaining:
                errors.append(
                    f"remaining-mismatch:missing={sorted(expected_remaining - set(folded_hrefs))},"
                    f"extra={sorted(set(folded_hrefs) - expected_remaining)}"
                )
            m_count = re.search(r"More guides \((\d+)\)", summary_text)
            if m_count is None or int(m_count.group(1)) != len(folded_hrefs):
                errors.append(f"summary-count-mismatch:{summary_text!r}")
            return errors

        guides_section = _extract_block(
            self.html,
            r'<section\b[^>]*\bid="guides"[^>]*>.*?</section>',
            "#guides section",
        )
        more_details = _extract_block(
            guides_section,
            r'<details\b[^>]*\bid="more-guides"[^>]*>.*?</details>',
            '<details id="more-guides"> inside #guides',
        )
        open_tag_match = re.match(r"<details\b[^>]*>", more_details)
        self.assertIsNotNone(open_tag_match)
        assert open_tag_match is not None
        parser = _TagAttrParser()
        parser.feed(open_tag_match.group(0))
        self.assertNotIn("open", parser.attrs, "#more-guides must be collapsed by default (no open attribute)")

        summary_match = re.search(r"<summary\b[^>]*>(.*?)</summary>", more_details, re.DOTALL)
        self.assertIsNotNone(summary_match, "#more-guides must have a <summary>")
        assert summary_match is not None
        summary_text = summary_match.group(1).strip()
        self.assertTrue(summary_text, "#more-guides <summary> must not be empty")

        exposed_guides = guides_section.replace(more_details, "")
        exposed_hrefs = re.findall(r'href="([^"]+/)"', exposed_guides)
        folded_hrefs = re.findall(r'href="([^"]+/)"', more_details)
        disk_hrefs = {f"{p.parent.name}/" for p in (REPO_ROOT / "docs").glob("*/index.html")}

        self.assertEqual(
            validate_guides_partition(disk_hrefs, exposed_hrefs, folded_hrefs, summary_text),
            [],
            f"#guides partition out of sync with docs/*/index.html (disk={len(disk_hrefs)}, folded={len(folded_hrefs)})",
        )

        # Table-driven verification across 7 synthetic partition cases
        sample_disk = set(featured) | {"g1/", "g2/", "g3/"}
        cases = (
            ("valid_partition", sample_disk, featured, ["g1/", "g2/", "g3/"], "More guides (3) — more", False),
            ("missing_disk_guide", sample_disk, featured, ["g1/", "g2/"], "More guides (2) — more", True),
            ("orphan_folded_guide", sample_disk, featured, ["g1/", "g2/", "g3/", "ghost/"], "More guides (4) — more", True),
            ("stale_summary_count", sample_disk, featured, ["g1/", "g2/", "g3/"], "More guides (2) — more", True),
            ("duplicate_in_folded", sample_disk, featured, ["g1/", "g2/", "g3/", "g3/"], "More guides (4) — more", True),
            ("overlap_with_featured", sample_disk, featured, ["g1/", "g2/", "g3/", "codex-audit/"], "More guides (4) — more", True),
            ("extra_featured_guide", sample_disk, featured + ["g1/"], ["g2/", "g3/"], "More guides (2) — more", True),
        )
        for label, d_hrefs, e_hrefs, f_hrefs, s_text, expect_err in cases:
            with self.subTest(case=label):
                errs = validate_guides_partition(d_hrefs, e_hrefs, f_hrefs, s_text)
                self.assertEqual(bool(errs), expect_err, msg=f"{label}: {errs}")

    def test_faq_and_json_ld_put_homebrew_before_curl_and_match_verbatim(self) -> None:
        raw_html = LANDING_HTML.read_text(encoding="utf-8")
        brew_cmd = "brew install whereisdw/ward/ward"
        curl_cmd = "curl -fsSL https://github.com/whereisdw/ward/releases/latest/download/install.sh | sh"
        install_q = "How do I install ward on Apple Silicon macOS vs. Intel Mac or Linux?"

        ld_blocks = [
            json.loads(block)
            for block in re.findall(
                r'<script\s+type=["\']application/ld\+json["\']\s*>(.*?)</script>',
                raw_html,
                flags=re.DOTALL | re.IGNORECASE,
            )
        ]
        faq_blocks = [b for b in ld_blocks if isinstance(b, dict) and b.get("@type") == "FAQPage"]
        self.assertEqual(len(faq_blocks), 1, "docs/index.html must contain exactly 1 FAQPage JSON-LD block")

        faq_section = _extract_block(
            raw_html,
            r'<section\b[^>]*\bid="faq"[^>]*>.*?</section>',
            '#faq section',
        )
        visible_qa: dict[str, str] = {}
        for item_html in re.findall(r'<div\s+class="faq-item">(.*?)</div>', faq_section, flags=re.DOTALL):
            dt_match = re.search(r"<dt>(.*?)</dt>", item_html, flags=re.DOTALL)
            dd_match = re.search(r"<dd>(.*?)</dd>", item_html, flags=re.DOTALL)
            self.assertIsNotNone(dt_match, "faq-item missing <dt>")
            self.assertIsNotNone(dd_match, "faq-item missing <dd>")
            q_plain = re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", "", dt_match.group(1)))).strip()
            a_plain = re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", "", dd_match.group(1)))).strip()
            visible_qa[q_plain] = a_plain

        ld_install_answer = None
        for entry in faq_blocks[0].get("mainEntity", []):
            q_name = re.sub(r"\s+", " ", str(entry.get("name", ""))).strip()
            a_text = re.sub(r"\s+", " ", str(entry.get("acceptedAnswer", {}).get("text", ""))).strip()
            self.assertIn(q_name, visible_qa, f"FAQPage question missing from #faq: {q_name!r}")
            self.assertEqual(
                visible_qa[q_name],
                a_text,
                f"Visible #faq answer must match FAQPage JSON-LD verbatim for {q_name!r}",
            )
            if q_name == install_q:
                ld_install_answer = a_text

        self.assertIsNotNone(ld_install_answer, f"Missing install FAQ question {install_q!r} in FAQPage JSON-LD")
        assert ld_install_answer is not None
        visible_install_answer = visible_qa[install_q]
        for surface, text in (("FAQPage JSON-LD", ld_install_answer), ("#faq", visible_install_answer)):
            self.assertIn(brew_cmd, text, f"{surface} install FAQ missing {brew_cmd!r}")
            self.assertIn(curl_cmd, text, f"{surface} install FAQ missing {curl_cmd!r}")
            self.assertLess(
                text.index(brew_cmd),
                text.index(curl_cmd),
                f"{surface} install FAQ must put {brew_cmd!r} before {curl_cmd!r}",
            )


if __name__ == "__main__":
    unittest.main()
