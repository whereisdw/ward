#!/usr/bin/env python3
"""Offline tests validating static SEO/GEO guide pages, sitemap registration, and llms.txt sync."""
import json
import pathlib
import re
import unittest
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parent.parent
GUIDE_HTML = ROOT / "docs" / "claude-code-audit" / "index.html"
SITEMAP_XML = ROOT / "docs" / "sitemap.xml"
LLMS_TXT = ROOT / "docs" / "llms.txt"
SCHEME = "https" + "://"
REPO_URL = f"{SCHEME}github.com/whereisdw/ward"
PAGES_URL = f"{SCHEME}whereisdw.github.io/ward/"
GUIDE_URL = f"{PAGES_URL}claude-code-audit/"
OG_IMAGE_URL = f"{PAGES_URL}og-card.png"
ONE_LINE_INSTALL = f"curl -fsSL {REPO_URL}/releases/latest/download/install.sh | sh"
BREW_INSTALL = "brew install whereisdw/ward/ward"
CARGO_GIT_INSTALL = f"cargo install --git {REPO_URL}"


class SeoGuideTests(unittest.TestCase):
    def test_claude_code_audit_guide_exists_with_canonical_og_and_json_ld(self) -> None:
        self.assertTrue(GUIDE_HTML.is_file(), msg=f"missing guide page: {GUIDE_HTML}")
        html = GUIDE_HTML.read_text(encoding="utf-8")

        self.assertTrue(html.lstrip().lower().startswith("<!doctype html>"))
        self.assertNotRegex(html, r'<script[^>]+src=["\']https?://', msg="external script not allowed")
        self.assertNotRegex(
            html,
            r'<link[^>]+rel=["\']stylesheet["\'][^>]+href=["\']https?://',
            msg="external stylesheet not allowed",
        )

        self.assertIn(f'<link rel="canonical" href="{GUIDE_URL}">', html)
        self.assertIn(f'<meta property="og:url" content="{GUIDE_URL}">', html)
        self.assertIn(f'<meta property="og:image" content="{OG_IMAGE_URL}">', html)
        self.assertIn(f'<meta name="twitter:image" content="{OG_IMAGE_URL}">', html)

        blocks = re.findall(
            r'<script\s+type=["\']application/ld\+json["\']\s*>(.*?)</script>',
            html,
            flags=re.DOTALL | re.IGNORECASE,
        )
        self.assertGreaterEqual(len(blocks), 1, msg="guide page missing application/ld+json")
        parsed = [json.loads(b) for b in blocks]
        articles = [d for d in parsed if isinstance(d, dict) and d.get("@type") == "TechArticle"]
        self.assertEqual(len(articles), 1, msg=f"expected 1 TechArticle JSON-LD block, found {len(articles)}")
        article = articles[0]
        self.assertEqual(article.get("@context"), f"{SCHEME}schema.org")
        self.assertEqual(article.get("url"), GUIDE_URL)
        self.assertEqual(article.get("mainEntityOfPage"), GUIDE_URL)
        self.assertIn("Claude Code", article.get("headline", ""))

    def test_claude_code_audit_guide_covers_paths_categories_scope_and_rules(self) -> None:
        self.assertTrue(GUIDE_HTML.is_file(), msg=f"missing guide page: {GUIDE_HTML}")
        html = GUIDE_HTML.read_text(encoding="utf-8")

        for expected in (
            "~/.claude/projects/**/*.jsonl",
            "~/.codex/sessions/**/*.jsonl",
            "~/.ssh",
            ".env",
            "[masked]",
            "rm -rf",
            "git reset --hard",
            "DROP TABLE",
            "curl",
            "&amp;&amp;",
            "||",
            ";",
            "|",
            "bash -c",
            "redirections",
            "Static log analysis only",
            "without executing",
            "external scripts",
            "eval",
            ONE_LINE_INSTALL,
            BREW_INSTALL,
            CARGO_GIT_INSTALL,
            "ward audit --since-last",
            "~/.local/state/ward/last-audit.json",
            "~/.zshrc",
            "zero network calls",
            "zero telemetry",
        ):
            self.assertIn(expected, html, msg=f"guide page missing expected content: {expected!r}")

        # Policy guards: ward-0082, ward-0084, ward-0085, ward-0088, write disclosure
        for forbidden in (
            "cargo install ward-audit",
            "whereisdw/homebrew-tap",
            "ward Pro",
            "zero writes",
            "no writes",
            "sk-ant-",
            "AKIA",
            "ghp_",
        ):
            self.assertNotIn(forbidden, html, msg=f"guide page contains forbidden string: {forbidden!r}")

    def test_claude_code_audit_guide_registered_in_sitemap_and_llms_txt(self) -> None:
        self.assertTrue(SITEMAP_XML.is_file(), msg=f"missing sitemap: {SITEMAP_XML}")
        self.assertTrue(LLMS_TXT.is_file(), msg=f"missing llms.txt: {LLMS_TXT}")

        root = ET.fromstring(SITEMAP_XML.read_text(encoding="utf-8"))
        locs = [el.text.strip() for el in root.iter() if el.tag.endswith("loc") and el.text]
        self.assertIn(PAGES_URL, locs)
        self.assertIn(f"{PAGES_URL}llms.txt", locs)
        self.assertIn(GUIDE_URL, locs, msg=f"sitemap.xml missing {GUIDE_URL}")
        self.assertGreaterEqual(len(locs), 3, msg=f"expected >= 3 sitemap URLs, got {locs}")

        llms = LLMS_TXT.read_text(encoding="utf-8")
        self.assertIn("## Links", llms)
        links_section = llms.split("## Links", 1)[1]
        self.assertIn(GUIDE_URL, links_section, msg=f"llms.txt ## Links missing {GUIDE_URL}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
