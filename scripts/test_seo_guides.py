#!/usr/bin/env python3
"""Offline tests validating static SEO/GEO guide pages, sitemap registration, cross-links, and llms.txt sync."""
import json
import pathlib
import re
import unittest
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parent.parent
CLAUDE_GUIDE_HTML = ROOT / "docs" / "claude-code-audit" / "index.html"
CODEX_GUIDE_HTML = ROOT / "docs" / "codex-audit" / "index.html"
SECRET_LEAK_GUIDE_HTML = ROOT / "docs" / "ai-agent-secret-leak-check" / "index.html"
PLUGIN_GUIDE_HTML = ROOT / "docs" / "claude-code-plugin" / "index.html"
SITEMAP_XML = ROOT / "docs" / "sitemap.xml"
LLMS_TXT = ROOT / "docs" / "llms.txt"
SCHEME = "https" + "://"
REPO_URL = f"{SCHEME}github.com/whereisdw/ward"
PAGES_URL = f"{SCHEME}whereisdw.github.io/ward/"
CLAUDE_GUIDE_URL = f"{PAGES_URL}claude-code-audit/"
CODEX_GUIDE_URL = f"{PAGES_URL}codex-audit/"
SECRET_LEAK_GUIDE_URL = f"{PAGES_URL}ai-agent-secret-leak-check/"
PLUGIN_GUIDE_URL = f"{PAGES_URL}claude-code-plugin/"
OG_IMAGE_URL = f"{PAGES_URL}og-card.png"
ONE_LINE_INSTALL = f"curl -fsSL {REPO_URL}/releases/latest/download/install.sh | sh"
BREW_INSTALL = "brew install whereisdw/ward/ward"
CARGO_GIT_INSTALL = f"cargo install --git {REPO_URL}"

COMMON_REQUIRED_CONTENT = (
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
)

FORBIDDEN_CONTENT = (
    "cargo install ward-audit",
    "whereisdw/homebrew-tap",
    "ward Pro",
    "zero writes",
    "no writes",
    "sk-ant-",
    "AKIA",
    "ghp_",
)


class SeoGuideTests(unittest.TestCase):
    def _assert_guide_meta_and_json_ld(self, path: pathlib.Path, url: str, headline_keyword: str) -> str:
        self.assertTrue(path.is_file(), msg=f"missing guide page: {path}")
        html = path.read_text(encoding="utf-8")

        self.assertTrue(html.lstrip().lower().startswith("<!doctype html>"))
        self.assertNotRegex(html, r'<script[^>]+src=["\']https?://', msg="external script not allowed")
        self.assertNotRegex(
            html,
            r'<link[^>]+rel=["\']stylesheet["\'][^>]+href=["\']https?://',
            msg="external stylesheet not allowed",
        )

        self.assertIn(f'<link rel="canonical" href="{url}">', html)
        self.assertIn(f'<meta property="og:url" content="{url}">', html)
        self.assertIn(f'<meta property="og:image" content="{OG_IMAGE_URL}">', html)
        self.assertIn(f'<meta name="twitter:image" content="{OG_IMAGE_URL}">', html)

        blocks = re.findall(
            r'<script\s+type=["\']application/ld\+json["\']\s*>(.*?)</script>',
            html,
            flags=re.DOTALL | re.IGNORECASE,
        )
        self.assertGreaterEqual(len(blocks), 2, msg=f"{path.name} missing TechArticle/BreadcrumbList JSON-LD")
        parsed = [json.loads(b) for b in blocks]
        articles = [d for d in parsed if isinstance(d, dict) and d.get("@type") == "TechArticle"]
        self.assertEqual(len(articles), 1, msg=f"expected 1 TechArticle JSON-LD block in {path}, found {len(articles)}")
        article = articles[0]
        self.assertEqual(article.get("@context"), f"{SCHEME}schema.org")
        self.assertEqual(article.get("url"), url)
        self.assertEqual(article.get("mainEntityOfPage"), url)
        self.assertIn(headline_keyword, article.get("headline", ""))

        breadcrumbs = [d for d in parsed if isinstance(d, dict) and d.get("@type") == "BreadcrumbList"]
        self.assertEqual(len(breadcrumbs), 1, msg=f"expected 1 BreadcrumbList JSON-LD block in {path}")
        items = breadcrumbs[0].get("itemListElement", [])
        self.assertTrue(any(item.get("item") == url for item in items if isinstance(item, dict)))
        return html

    def _assert_guide_content_and_rules(self, path: pathlib.Path, html: str) -> None:
        for expected in COMMON_REQUIRED_CONTENT:
            self.assertIn(expected, html, msg=f"{path} missing expected content: {expected!r}")
        for forbidden in FORBIDDEN_CONTENT:
            self.assertNotIn(forbidden, html, msg=f"{path} contains forbidden string: {forbidden!r}")

    def test_claude_code_audit_guide_meta_content_and_rules(self) -> None:
        html = self._assert_guide_meta_and_json_ld(CLAUDE_GUIDE_HTML, CLAUDE_GUIDE_URL, "Claude Code")
        self._assert_guide_content_and_rules(CLAUDE_GUIDE_HTML, html)

    def test_codex_audit_guide_meta_content_and_rules(self) -> None:
        html = self._assert_guide_meta_and_json_ld(CODEX_GUIDE_HTML, CODEX_GUIDE_URL, "Codex")
        self._assert_guide_content_and_rules(CODEX_GUIDE_HTML, html)
        self.assertIn("OpenAI Codex CLI", html)
        self.assertIn("~/.codex/sessions", html)
        self.assertIn("Apple Silicon", html)
        self.assertIn("Intel Mac", html)
        self.assertIn("Linux", html)

    def test_secret_leak_check_guide_meta_content_and_rules(self) -> None:
        html = self._assert_guide_meta_and_json_ld(SECRET_LEAK_GUIDE_HTML, SECRET_LEAK_GUIDE_URL, "Secret")
        self._assert_guide_content_and_rules(SECRET_LEAK_GUIDE_HTML, html)
        self.assertIn("cloud credentials", html)
        self.assertIn("Apple Silicon", html)
        self.assertIn("Intel Mac", html)
        self.assertIn("Linux", html)

    def test_claude_code_plugin_guide_meta_content_and_rules(self) -> None:
        html = self._assert_guide_meta_and_json_ld(PLUGIN_GUIDE_HTML, PLUGIN_GUIDE_URL, "Claude Code Plugin")
        self._assert_guide_content_and_rules(PLUGIN_GUIDE_HTML, html)
        for expected in (
            "/plugin marketplace add whereisdw/ward",
            "/plugin install ward@ward",
            "/ward:audit",
            "/ward:daily",
            "/ward:share",
            "Apple Silicon",
            "Intel Mac",
            "Linux",
        ):
            self.assertIn(expected, html, msg=f"{PLUGIN_GUIDE_HTML} missing plugin detail: {expected!r}")

    def test_guides_cross_link_each_other(self) -> None:
        claude_html = CLAUDE_GUIDE_HTML.read_text(encoding="utf-8")
        codex_html = CODEX_GUIDE_HTML.read_text(encoding="utf-8")
        secret_html = SECRET_LEAK_GUIDE_HTML.read_text(encoding="utf-8")
        plugin_html = PLUGIN_GUIDE_HTML.read_text(encoding="utf-8")

        self.assertIn('href="../codex-audit/"', claude_html)
        self.assertIn('href="../ai-agent-secret-leak-check/"', claude_html)
        self.assertIn('href="../claude-code-plugin/"', claude_html)

        self.assertIn('href="../claude-code-audit/"', codex_html)
        self.assertIn('href="../ai-agent-secret-leak-check/"', codex_html)
        self.assertIn('href="../claude-code-plugin/"', codex_html)

        self.assertIn('href="../claude-code-audit/"', secret_html)
        self.assertIn('href="../codex-audit/"', secret_html)
        self.assertIn('href="../claude-code-plugin/"', secret_html)

        self.assertIn('href="../claude-code-audit/"', plugin_html)
        self.assertIn('href="../codex-audit/"', plugin_html)
        self.assertIn('href="../ai-agent-secret-leak-check/"', plugin_html)

    def test_guides_registered_in_sitemap_and_llms_txt(self) -> None:
        self.assertTrue(SITEMAP_XML.is_file(), msg=f"missing sitemap: {SITEMAP_XML}")
        self.assertTrue(LLMS_TXT.is_file(), msg=f"missing llms.txt: {LLMS_TXT}")

        root = ET.fromstring(SITEMAP_XML.read_text(encoding="utf-8"))
        locs = [el.text.strip() for el in root.iter() if el.tag.endswith("loc") and el.text]
        self.assertIn(PAGES_URL, locs)
        self.assertIn(f"{PAGES_URL}llms.txt", locs)
        self.assertIn(CLAUDE_GUIDE_URL, locs, msg=f"sitemap.xml missing {CLAUDE_GUIDE_URL}")
        self.assertIn(CODEX_GUIDE_URL, locs, msg=f"sitemap.xml missing {CODEX_GUIDE_URL}")
        self.assertIn(SECRET_LEAK_GUIDE_URL, locs, msg=f"sitemap.xml missing {SECRET_LEAK_GUIDE_URL}")
        self.assertIn(PLUGIN_GUIDE_URL, locs, msg=f"sitemap.xml missing {PLUGIN_GUIDE_URL}")
        self.assertGreaterEqual(len(locs), 6, msg=f"expected >= 6 sitemap URLs, got {locs}")

        llms = LLMS_TXT.read_text(encoding="utf-8")
        self.assertIn("## Links", llms)
        links_section = llms.split("## Links", 1)[1]
        self.assertIn(CLAUDE_GUIDE_URL, links_section, msg=f"llms.txt ## Links missing {CLAUDE_GUIDE_URL}")
        self.assertIn(CODEX_GUIDE_URL, links_section, msg=f"llms.txt ## Links missing {CODEX_GUIDE_URL}")
        self.assertIn(SECRET_LEAK_GUIDE_URL, links_section, msg=f"llms.txt ## Links missing {SECRET_LEAK_GUIDE_URL}")
        self.assertIn(PLUGIN_GUIDE_URL, links_section, msg=f"llms.txt ## Links missing {PLUGIN_GUIDE_URL}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
