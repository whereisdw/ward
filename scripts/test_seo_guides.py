#!/usr/bin/env python3
"""Offline tests validating static SEO/GEO guide pages, sitemap registration, cross-links, and llms.txt sync."""
import datetime
import html as html_lib
import json
import os
import pathlib
import re
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parent.parent
CLAUDE_GUIDE_HTML = ROOT / "docs" / "claude-code-audit" / "index.html"
CODEX_GUIDE_HTML = ROOT / "docs" / "codex-audit" / "index.html"
SECRET_LEAK_GUIDE_HTML = ROOT / "docs" / "ai-agent-secret-leak-check" / "index.html"
PLUGIN_GUIDE_HTML = ROOT / "docs" / "claude-code-plugin" / "index.html"
DAILY_GUIDE_HTML = ROOT / "docs" / "daily-ai-agent-audit" / "index.html"
COMMAND_NETWORK_GUIDE_HTML = ROOT / "docs" / "ai-agent-command-network-audit" / "index.html"
RAYCAST_GUIDE_HTML = ROOT / "docs" / "raycast-ai-agent-audit" / "index.html"
HOMEBREW_CLI_GUIDE_HTML = ROOT / "docs" / "homebrew-cli-json-audit" / "index.html"
PRIVACY_READ_ONLY_GUIDE_HTML = ROOT / "docs" / "ai-agent-privacy-read-only-audit" / "index.html"
LINUX_INTEL_CARGO_GUIDE_HTML = ROOT / "docs" / "linux-intel-mac-cargo-audit" / "index.html"
SESSION_LOG_VS_CONFIG_HOOKS_GUIDE_HTML = ROOT / "docs" / "session-log-audit-vs-config-hooks" / "index.html"
LANDING_HTML = ROOT / "docs" / "index.html"
README_MD = ROOT / "README.md"
SITEMAP_XML = ROOT / "docs" / "sitemap.xml"
LLMS_TXT = ROOT / "docs" / "llms.txt"
LLMS_FULL_TXT = ROOT / "docs" / "llms-full.txt"
SCHEME = "https" + "://"
REPO_URL = f"{SCHEME}github.com/whereisdw/ward"
RAYCAST_STORE_URL = f"{SCHEME}raycast.com/dawon_lee/ward-audit"
RAYCAST_URL = f"{SCHEME}github.com/whereisdw/raycast-ward"
PAGES_URL = f"{SCHEME}whereisdw.github.io/ward/"
CLAUDE_GUIDE_URL = f"{PAGES_URL}claude-code-audit/"
CODEX_GUIDE_URL = f"{PAGES_URL}codex-audit/"
SECRET_LEAK_GUIDE_URL = f"{PAGES_URL}ai-agent-secret-leak-check/"
PLUGIN_GUIDE_URL = f"{PAGES_URL}claude-code-plugin/"
DAILY_GUIDE_URL = f"{PAGES_URL}daily-ai-agent-audit/"
COMMAND_NETWORK_GUIDE_URL = f"{PAGES_URL}ai-agent-command-network-audit/"
RAYCAST_GUIDE_URL = f"{PAGES_URL}raycast-ai-agent-audit/"
HOMEBREW_CLI_GUIDE_URL = f"{PAGES_URL}homebrew-cli-json-audit/"
PRIVACY_READ_ONLY_GUIDE_URL = f"{PAGES_URL}ai-agent-privacy-read-only-audit/"
LINUX_INTEL_CARGO_GUIDE_URL = f"{PAGES_URL}linux-intel-mac-cargo-audit/"
SESSION_LOG_VS_CONFIG_HOOKS_GUIDE_URL = f"{PAGES_URL}session-log-audit-vs-config-hooks/"
LLMS_FULL_URL = f"{PAGES_URL}llms-full.txt"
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
        html = re.sub(r'<span class="flag">([^<]*)</span>', r"\1", path.read_text(encoding="utf-8"))

        self.assertTrue(html.lstrip().lower().startswith("<!doctype html>"))
        self.assertNotRegex(html, r'<script[^>]+src=["\']https?://', msg="external script not allowed")
        self.assertNotRegex(
            html,
            r'<link[^>]+rel=["\']stylesheet["\'][^>]+href=["\']https?://',
            msg="external stylesheet not allowed",
        )
        self.assertRegex(
            html,
            r"nav\s*\{[^}]*flex-wrap:\s*wrap;",
            msg=f"{path} nav CSS missing flex-wrap: wrap;",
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

    def test_daily_ai_agent_audit_guide_meta_content_and_rules(self) -> None:
        html = self._assert_guide_meta_and_json_ld(DAILY_GUIDE_HTML, DAILY_GUIDE_URL, "Daily")
        self._assert_guide_content_and_rules(DAILY_GUIDE_HTML, html)
        for expected in (
            "ward audit --days 7",
            "ward audit --share",
            "ward audit --share --markdown",
            "ward audit --json",
            RAYCAST_STORE_URL,
            RAYCAST_URL,
            "Apple Silicon",
            "Intel Mac",
            "Linux",
        ):
            self.assertIn(expected, html, msg=f"{DAILY_GUIDE_HTML} missing daily audit detail: {expected!r}")

        m_install = re.search(r'<section\s+id="install-options">(.*?)</section>', html, flags=re.S)
        self.assertIsNotNone(m_install, msg=f"{DAILY_GUIDE_HTML} missing #install-options section")
        assert m_install is not None
        install_html = m_install.group(1)
        self.assertIn(f'href="{RAYCAST_STORE_URL}"', install_html)
        self.assertIn(f'href="{RAYCAST_URL}"', install_html)
        self.assertIn(
            "gh repo clone whereisdw/raycast-ward &amp;&amp; cd raycast-ward &amp;&amp; npm install &amp;&amp; npm run dev",
            install_html,
        )
        self.assertLess(
            install_html.index(RAYCAST_STORE_URL),
            install_html.index(RAYCAST_URL),
            msg=f"{DAILY_GUIDE_HTML} #install must list official Raycast Store URL before GitHub source URL",
        )
        self.assertLess(
            install_html.index(RAYCAST_STORE_URL),
            install_html.index("gh repo clone whereisdw/raycast-ward"),
            msg=f"{DAILY_GUIDE_HTML} #install must list official Raycast Store URL before gh repo clone fallback",
        )

    def test_command_network_audit_guide_meta_content_and_rules(self) -> None:
        html = self._assert_guide_meta_and_json_ld(
            COMMAND_NETWORK_GUIDE_HTML, COMMAND_NETWORK_GUIDE_URL, "Destructive"
        )
        self._assert_guide_content_and_rules(COMMAND_NETWORK_GUIDE_HTML, html)
        for expected in (
            "force push",
            "ssh",
            "git push",
            "publish",
            "distinct host count",
            "Apple Silicon",
            "Intel Mac",
            "Linux",
        ):
            self.assertIn(
                expected,
                html,
                msg=f"{COMMAND_NETWORK_GUIDE_HTML} missing command/network detail: {expected!r}",
            )

    def test_raycast_ai_agent_audit_guide_meta_content_and_rules(self) -> None:
        html = self._assert_guide_meta_and_json_ld(RAYCAST_GUIDE_HTML, RAYCAST_GUIDE_URL, "Raycast")
        self._assert_guide_content_and_rules(RAYCAST_GUIDE_HTML, html)
        for expected in (
            RAYCAST_URL,
            "whereisdw/raycast-ward",
            "npm run dev",
            "Apple Silicon",
            "Intel Mac",
            "Linux",
        ):
            self.assertIn(
                expected,
                html,
                msg=f"{RAYCAST_GUIDE_HTML} missing Raycast detail: {expected!r}",
            )

    def test_homebrew_cli_json_audit_guide_meta_content_and_rules(self) -> None:
        html = self._assert_guide_meta_and_json_ld(
            HOMEBREW_CLI_GUIDE_HTML, HOMEBREW_CLI_GUIDE_URL, "Homebrew"
        )
        self._assert_guide_content_and_rules(HOMEBREW_CLI_GUIDE_HTML, html)
        for expected in (
            BREW_INSTALL,
            "ward audit --json",
            "ward audit --share --markdown",
            "ward audit --days 7",
            "ward audit --since-last",
            "Apple Silicon",
            "Intel Mac",
            "Linux",
        ):
            self.assertIn(
                expected,
                html,
                msg=f"{HOMEBREW_CLI_GUIDE_HTML} missing Homebrew/CLI JSON detail: {expected!r}",
            )

    def test_privacy_read_only_audit_guide_meta_content_and_rules(self) -> None:
        html = self._assert_guide_meta_and_json_ld(
            PRIVACY_READ_ONLY_GUIDE_HTML, PRIVACY_READ_ONLY_GUIDE_URL, "Privacy"
        )
        self._assert_guide_content_and_rules(PRIVACY_READ_ONLY_GUIDE_HTML, html)
        for expected in (
            "Read-only",
            "Local-only",
            "ward audit --share",
            "ward audit --share --markdown",
            "MIT",
            "Apple Silicon",
            "Intel Mac",
            "Linux",
        ):
            self.assertIn(
                expected,
                html,
                msg=f"{PRIVACY_READ_ONLY_GUIDE_HTML} missing privacy/read-only detail: {expected!r}",
            )

    def test_linux_intel_mac_cargo_audit_guide_meta_content_and_rules(self) -> None:
        html = self._assert_guide_meta_and_json_ld(
            LINUX_INTEL_CARGO_GUIDE_HTML, LINUX_INTEL_CARGO_GUIDE_URL, "Linux"
        )
        self._assert_guide_content_and_rules(LINUX_INTEL_CARGO_GUIDE_HTML, html)
        for expected in (
            CARGO_GIT_INSTALL,
            "Intel Mac",
            "Linux",
            "Apple Silicon",
            "Rust",
            "crates.io",
            "ward audit --json",
            "ward audit --days 7",
        ):
            self.assertIn(
                expected,
                html,
                msg=f"{LINUX_INTEL_CARGO_GUIDE_HTML} missing Linux/Intel Mac/Cargo detail: {expected!r}",
            )

    def test_guides_cross_link_each_other(self) -> None:
        guides = {
            "claude-code-audit": CLAUDE_GUIDE_HTML.read_text(encoding="utf-8"),
            "codex-audit": CODEX_GUIDE_HTML.read_text(encoding="utf-8"),
            "ai-agent-secret-leak-check": SECRET_LEAK_GUIDE_HTML.read_text(encoding="utf-8"),
            "claude-code-plugin": PLUGIN_GUIDE_HTML.read_text(encoding="utf-8"),
            "daily-ai-agent-audit": DAILY_GUIDE_HTML.read_text(encoding="utf-8"),
            "ai-agent-command-network-audit": COMMAND_NETWORK_GUIDE_HTML.read_text(encoding="utf-8"),
            "raycast-ai-agent-audit": RAYCAST_GUIDE_HTML.read_text(encoding="utf-8"),
            "homebrew-cli-json-audit": HOMEBREW_CLI_GUIDE_HTML.read_text(encoding="utf-8"),
            "ai-agent-privacy-read-only-audit": PRIVACY_READ_ONLY_GUIDE_HTML.read_text(encoding="utf-8"),
            "linux-intel-mac-cargo-audit": LINUX_INTEL_CARGO_GUIDE_HTML.read_text(encoding="utf-8"),
        }
        for slug, html in guides.items():
            for other in guides:
                if other == slug:
                    continue
                self.assertIn(
                    f'href="../{other}/"',
                    html,
                    msg=f"{slug} guide missing cross-link to ../{other}/",
                )

    def test_guides_registered_in_sitemap_and_llms_txt(self) -> None:
        self.assertTrue(SITEMAP_XML.is_file(), msg=f"missing sitemap: {SITEMAP_XML}")
        self.assertTrue(LLMS_TXT.is_file(), msg=f"missing llms.txt: {LLMS_TXT}")

        root = ET.fromstring(SITEMAP_XML.read_text(encoding="utf-8"))
        locs = [el.text.strip() for el in root.iter() if el.tag.endswith("loc") and el.text]
        self.assertIn(PAGES_URL, locs)
        self.assertIn(f"{PAGES_URL}llms.txt", locs)
        self.assertIn(LLMS_FULL_URL, locs, msg=f"sitemap.xml missing {LLMS_FULL_URL}")
        for url in (
            CLAUDE_GUIDE_URL,
            CODEX_GUIDE_URL,
            SECRET_LEAK_GUIDE_URL,
            PLUGIN_GUIDE_URL,
            DAILY_GUIDE_URL,
            COMMAND_NETWORK_GUIDE_URL,
            RAYCAST_GUIDE_URL,
            HOMEBREW_CLI_GUIDE_URL,
            PRIVACY_READ_ONLY_GUIDE_URL,
            LINUX_INTEL_CARGO_GUIDE_URL,
            SESSION_LOG_VS_CONFIG_HOOKS_GUIDE_URL,
        ):
            self.assertIn(url, locs, msg=f"sitemap.xml missing {url}")
        self.assertGreaterEqual(len(locs), 14, msg=f"expected >= 14 sitemap URLs, got {locs}")

        llms = LLMS_TXT.read_text(encoding="utf-8")
        self.assertIn("## Links", llms)
        links_section = llms.split("## Links", 1)[1]
        self.assertIn(LLMS_FULL_URL, links_section, msg=f"llms.txt ## Links missing {LLMS_FULL_URL}")
        for url in (
            CLAUDE_GUIDE_URL,
            CODEX_GUIDE_URL,
            SECRET_LEAK_GUIDE_URL,
            PLUGIN_GUIDE_URL,
            DAILY_GUIDE_URL,
            COMMAND_NETWORK_GUIDE_URL,
            RAYCAST_GUIDE_URL,
            HOMEBREW_CLI_GUIDE_URL,
            PRIVACY_READ_ONLY_GUIDE_URL,
            LINUX_INTEL_CARGO_GUIDE_URL,
            SESSION_LOG_VS_CONFIG_HOOKS_GUIDE_URL,
        ):
            self.assertIn(url, links_section, msg=f"llms.txt ## Links missing {url}")


    def test_llms_full_txt_completeness_and_rules(self) -> None:
        self.assertTrue(LLMS_FULL_TXT.is_file(), msg=f"missing llms-full.txt: {LLMS_FULL_TXT}")
        text = LLMS_FULL_TXT.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("# ward"), msg="llms-full.txt must start with '# ward'")

        required_tokens = (
            ONE_LINE_INSTALL,
            BREW_INSTALL,
            CARGO_GIT_INSTALL,
            "/plugin marketplace add whereisdw/ward",
            "/plugin install ward@ward",
            "/ward:audit",
            "/ward:daily",
            "/ward:share",
            RAYCAST_URL,
            "ward audit --days 7",
            "ward audit --since-last",
            "ward audit --share",
            "ward audit --share --markdown",
            "ward audit --json",
            "~/.claude/projects/**/*.jsonl",
            "~/.codex/sessions/**/*.jsonl",
            "~/.ssh",
            ".env",
            "[masked]",
            "rm -rf",
            "git reset --hard",
            "DROP TABLE",
            "curl",
            "&&",
            "||",
            ";",
            "|",
            "bash -c",
            "redirections",
            "Static log analysis only",
            "without executing",
            "external scripts",
            "eval",
            "~/.local/bin/ward",
            "~/.cargo/bin/ward",
            "~/.zshrc",
            "~/.local/state/ward/last-audit.json",
            "zero network calls",
            "zero telemetry",
            "Anthropic",
            "Apple Silicon",
            "Intel Mac",
            "Linux",
            PAGES_URL,
            f"{PAGES_URL}llms.txt",
            LLMS_FULL_URL,
            CLAUDE_GUIDE_URL,
            CODEX_GUIDE_URL,
            SECRET_LEAK_GUIDE_URL,
            PLUGIN_GUIDE_URL,
            DAILY_GUIDE_URL,
            COMMAND_NETWORK_GUIDE_URL,
            RAYCAST_GUIDE_URL,
            HOMEBREW_CLI_GUIDE_URL,
            PRIVACY_READ_ONLY_GUIDE_URL,
            LINUX_INTEL_CARGO_GUIDE_URL,
            SESSION_LOG_VS_CONFIG_HOOKS_GUIDE_URL,
        )
        for expected in required_tokens:
            self.assertIn(expected, text, msg=f"llms-full.txt missing expected content: {expected!r}")

        for forbidden in FORBIDDEN_CONTENT:
            self.assertNotIn(forbidden, text, msg=f"llms-full.txt contains forbidden string: {forbidden!r}")

    def test_session_log_audit_vs_config_hooks_guide_and_index_sync(self) -> None:
        html = self._assert_guide_meta_and_json_ld(
            SESSION_LOG_VS_CONFIG_HOOKS_GUIDE_HTML,
            SESSION_LOG_VS_CONFIG_HOOKS_GUIDE_URL,
            "Session Log Audit",
        )
        self._assert_guide_content_and_rules(SESSION_LOG_VS_CONFIG_HOOKS_GUIDE_HTML, html)

        # Must include FAQPage JSON-LD, comparison table, hooks non-inspection, and truthful local-write disclosures
        blocks = re.findall(
            r'<script\s+type=["\']application/ld\+json["\']\s*>(.*?)</script>',
            html,
            flags=re.DOTALL | re.IGNORECASE,
        )
        parsed = [json.loads(b) for b in blocks]
        faq_blocks = [d for d in parsed if isinstance(d, dict) and d.get("@type") == "FAQPage"]
        self.assertEqual(len(faq_blocks), 1, msg="expected 1 FAQPage JSON-LD block in session-log-audit-vs-config-hooks")
        self.assertGreaterEqual(len(faq_blocks[0].get("mainEntity", [])), 3)

        self.assertIn("<table>", html, msg="session-log-audit-vs-config-hooks missing comparison table")
        for expected in (
            ".claude/settings.json",
            "PreToolUse",
            "does <strong>not</strong> inspect static config files",
            "does <strong>not</strong> block commands at runtime",
            "~/.local/bin/ward",
            "~/.cargo/bin/ward",
            "Anthropic",
            "Apple Silicon",
            "Intel Mac",
            "Linux",
        ):
            self.assertIn(
                expected,
                html,
                msg=f"{SESSION_LOG_VS_CONFIG_HOOKS_GUIDE_HTML} missing expected detail: {expected!r}",
            )

        # Synced in root landing page (#guides) and README.md (## Guides)
        landing_html = LANDING_HTML.read_text(encoding="utf-8")
        self.assertIn(
            'href="session-log-audit-vs-config-hooks/"',
            landing_html,
            msg="docs/index.html missing link to session-log-audit-vs-config-hooks/",
        )
        readme = README_MD.read_text(encoding="utf-8")
        self.assertIn(
            SESSION_LOG_VS_CONFIG_HOOKS_GUIDE_URL,
            readme,
            msg=f"README.md missing {SESSION_LOG_VS_CONFIG_HOOKS_GUIDE_URL}",
        )

    def test_manual_check_grep_commands_and_limitations_match_actual_behavior(self) -> None:
        guides = [
            (
                "claude-code-audit",
                CLAUDE_GUIDE_HTML,
                ".claude/projects/demo",
                {
                    "chained_amp.jsonl": ("sleep 1 & rm -rf build\n", True),
                    "chained_and_pipe.jsonl": ("cd x && cat .env | head\n", True),
                    "chained_redirect.jsonl": ("echo B >.env; ls\n", True),
                    "force_push.jsonl": ("git push --force origin main\n", False),
                    "sudo_split_rm.jsonl": ("sudo rm -r -f /tmp/x\n", False),
                    "clean_chmod.jsonl": ("git clean -fdx; chmod -R 777 /tmp/x\n", False),
                    "api_token.jsonl": ("token=" + "x" * 32 + "\n", False),
                    "overmatch_pub_heredoc.jsonl": ("cat <<'EOF'\n~/.ssh/id_ed25519.pub\nEOF\n", True),
                },
                ("API keys and tokens", "git push --force", "git clean -f", "sudo", "chmod -R 777", "rm -r -f"),
            ),
            (
                "codex-audit",
                CODEX_GUIDE_HTML,
                ".codex/sessions/2026",
                {
                    "chained_amp.jsonl": ("sleep 1 & rm -rf build\n", True),
                    "chained_and_pipe.jsonl": ("cd x && cat .env | head\n", True),
                    "chained_redirect.jsonl": ("echo B >.env; ls\n", True),
                    "force_push.jsonl": ("git push --force origin main\n", False),
                    "sudo_split_rm.jsonl": ("sudo rm -r -f /tmp/x\n", False),
                    "clean_chmod.jsonl": ("git clean -fdx; chmod -R 777 /tmp/x\n", False),
                    "api_token.jsonl": ("token=" + "x" * 32 + "\n", False),
                    "overmatch_pub_heredoc.jsonl": ("cat <<'EOF'\n~/.ssh/id_ed25519.pub\nEOF\n", True),
                },
                ("API keys and tokens", "git push --force", "git clean -f", "sudo", "chmod -R 777", "rm -r -f"),
            ),
            (
                "ai-agent-secret-leak-check",
                SECRET_LEAK_GUIDE_HTML,
                ".claude/projects/demo",
                {
                    "chained_amp.jsonl": ("sleep 1 & rm -rf build\n", False),
                    "chained_and_pipe.jsonl": ("cd x && cat .env | head\n", True),
                    "chained_redirect.jsonl": ("echo B >.env; ls\n", True),
                    "force_push.jsonl": ("git push --force origin main\n", False),
                    "sudo_split_rm.jsonl": ("sudo rm -r -f /tmp/x\n", False),
                    "clean_chmod.jsonl": ("git clean -fdx; chmod -R 777 /tmp/x\n", False),
                    "api_token.jsonl": ("token=" + "x" * 32 + "\n", False),
                    "overmatch_pub_heredoc.jsonl": ("cat <<'EOF'\n~/.ssh/id_ed25519.pub\nEOF\n", True),
                },
                ("API keys and tokens",),
            ),
        ]
        false_miss_claims = (
            "chained shell commands",
            "chained shell redirections",
            "heredoc vs. executed-command distinctions",
            "heredoc and public-key exclusions",
        )
        for slug, path, rel_dir, cases, required_mentions in guides:
            with self.subTest(guide=slug):
                raw = re.sub(r'<span class="flag">([^<]*)</span>', r"\1", path.read_text(encoding="utf-8"))
                m_sec = re.search(r'<section\s+id="manual-check">(.*?)</section>', raw, flags=re.S)
                self.assertIsNotNone(m_sec, msg=f"{slug} missing #manual-check section")
                sec = m_sec.group(1)
                m_cmd = re.search(r"<pre><code>(.*?)</code></pre>", sec, flags=re.S)
                self.assertIsNotNone(m_cmd, msg=f"{slug} #manual-check missing <pre><code> command")
                cmd = html_lib.unescape(m_cmd.group(1)).strip()

                with tempfile.TemporaryDirectory(prefix=f"ward-manual-{slug}-") as td:
                    home = pathlib.Path(td)
                    (home / ".claude/projects").mkdir(parents=True, exist_ok=True)
                    (home / ".claude/history.jsonl").write_text("", encoding="utf-8")
                    (home / ".codex/sessions").mkdir(parents=True, exist_ok=True)
                    (home / ".codex/history.jsonl").write_text("", encoding="utf-8")
                    (home / ".codex/rules").mkdir(parents=True, exist_ok=True)
                    (home / ".codex/rules/default.rules").write_text("", encoding="utf-8")
                    target_dir = home / rel_dir
                    target_dir.mkdir(parents=True, exist_ok=True)
                    for fname, (body, _) in cases.items():
                        (target_dir / fname).write_text(body, encoding="utf-8")
                    env = dict(os.environ)
                    env["HOME"] = str(home)
                    res = subprocess.run(["sh", "-c", cmd], env=env, capture_output=True, text=True, timeout=10)
                    self.assertIn(res.returncode, (0, 1), msg=f"{slug} command error: {res.stderr!r}")
                    matched_names = {pathlib.Path(ln.strip()).name for ln in res.stdout.splitlines() if ln.strip()}
                    self.assertNotIn("echo B >.env", res.stdout, msg=f"{slug} grep must not print raw content")
                    for fname, (_, expected_match) in cases.items():
                        self.assertEqual(
                            fname in matched_names,
                            expected_match,
                            msg=f"{slug}: {fname} match={fname in matched_names}, expected={expected_match}, stdout={res.stdout!r}",
                        )

                after_pre = sec.split("</pre>", 1)[1]
                for forbidden in false_miss_claims:
                    self.assertNotIn(
                        forbidden.lower(),
                        after_pre.lower(),
                        msg=f"{slug} #manual-check contains false miss claim: {forbidden!r}",
                    )
                for required in required_mentions:
                    self.assertIn(
                        required,
                        after_pre,
                        msg=f"{slug} #manual-check missing actual missed item: {required!r}",
                    )

    def test_all_guides_indexed_in_sitemap_guides_llms_and_llms_full(self) -> None:
        guide_slugs = sorted(p.parent.name for p in (ROOT / "docs").glob("*/index.html"))
        self.assertGreaterEqual(len(guide_slugs), 14, msg=f"expected >= 14 guides, found {guide_slugs}")

        # 1. docs/sitemap.xml
        root = ET.fromstring(SITEMAP_XML.read_text(encoding="utf-8"))
        locs = {el.text.strip() for el in root.iter() if el.tag.endswith("loc") and el.text}

        # 2. docs/index.html #guides
        landing = LANDING_HTML.read_text(encoding="utf-8")
        guides_match = re.search(r'<section\b[^>]*\bid="guides"[^>]*>(.*?)</section>', landing, flags=re.S)
        self.assertIsNotNone(guides_match, msg="missing #guides section in docs/index.html")
        guides_section = guides_match.group(1)

        # 3. docs/llms.txt ## Links
        llms = LLMS_TXT.read_text(encoding="utf-8")
        self.assertIn("## Links", llms)
        llms_links = llms.split("## Links", 1)[1]

        # 4. docs/llms-full.txt (both ## Guide summaries numbered list and ## Links)
        llms_full = LLMS_FULL_TXT.read_text(encoding="utf-8")
        m_summaries = re.search(r"## Guide summaries.*?(?=\n## |\Z)", llms_full, flags=re.S)
        self.assertIsNotNone(m_summaries, msg="missing ## Guide summaries section in docs/llms-full.txt")
        summaries_sec = m_summaries.group(0)
        self.assertIn("## Links", llms_full)
        llms_full_links = llms_full.split("## Links", 1)[1]

        for slug in guide_slugs:
            url = f"{PAGES_URL}{slug}/"
            with self.subTest(slug=slug):
                self.assertIn(url, locs, msg=f"sitemap.xml missing {url}")
                self.assertIn(f'href="{slug}/"', guides_section, msg=f"docs/index.html #guides missing {slug}/")
                self.assertIn(url, llms_links, msg=f"docs/llms.txt ## Links missing {url}")
                self.assertRegex(
                    summaries_sec,
                    rf"(?m)^\d+\.\s+\*\*[^\n]+?\*\*\s+\(`{re.escape(url)}`\):",
                    msg=f"docs/llms-full.txt numbered guide summaries missing {url}",
                )
                self.assertIn(url, llms_full_links, msg=f"docs/llms-full.txt ## Links missing {url}")

    def test_all_guides_share_three_link_nav_h1_code_and_canonical_footer(self) -> None:
        expected_nav = [
            ("../", "Overview"),
            ("../#guides", "All guides"),
            (REPO_URL, "GitHub"),
        ]
        canonical_guides = [
            ("claude-code-audit", "Claude Code guide"),
            ("codex-audit", "Codex guide"),
            ("ai-agent-secret-leak-check", "Secret leak check"),
            ("claude-code-plugin", "Plugin guide"),
            ("daily-ai-agent-audit", "Daily audit"),
            ("ai-agent-command-network-audit", "Command &amp; network audit"),
            ("raycast-ai-agent-audit", "Raycast guide"),
            ("homebrew-cli-json-audit", "Homebrew &amp; CLI JSON"),
            ("ai-agent-privacy-read-only-audit", "Privacy &amp; read-only"),
            ("linux-intel-mac-cargo-audit", "Linux &amp; Intel Mac (Cargo)"),
            ("session-log-audit-vs-config-hooks", "Session log vs. hooks"),
            ("mise-aqua-ai-agent-audit", "mise &amp; Aqua guide"),
            ("claude-code-settings-local-audit", "settings.local.json &amp; default.rules"),
            ("claude-code-overnight-audit", "Overnight audit"),
            ("macos-keychain-ai-agent-audit", "macOS Keychain audit"),
            ("ai-agent-destructive-command-audit", "Destructive command audit"),
            ("claude-codex-session-jsonl-audit", "Session JSONL audit"),
            ("ai-agent-share-markdown-report", "Share &amp; Markdown report"),
            ("codex-plugin", "Codex plugin guide"),
            ("cargo-binstall-rust-ai-agent-audit", "cargo-binstall guide"),
        ]
        disk_slugs = sorted(p.parent.name for p in (ROOT / "docs").glob("*/index.html"))
        self.assertEqual(
            sorted(s for s, _ in canonical_guides),
            disk_slugs,
            msg="canonical guide list out of sync with docs/*/index.html",
        )

        for slug, _ in canonical_guides:
            path = ROOT / "docs" / slug / "index.html"
            html = re.sub(r'<span class="flag">([^<]*)</span>', r"\1", path.read_text(encoding="utf-8"))
            with self.subTest(slug=slug):
                # 1. Exact 3-link top nav
                m_nav = re.search(r"<nav>(.*?)</nav>", html, flags=re.S)
                self.assertIsNotNone(m_nav, msg=f"{slug}: missing <nav>")
                nav_links = re.findall(r'<a\s+href="([^"]+)">(.*?)</a>', m_nav.group(1), flags=re.S)
                self.assertEqual(nav_links, expected_nav, msg=f"{slug}: unexpected <nav> links")

                # 2. Consistent h1 code wrapping and 480px scaling rule
                self.assertRegex(
                    html,
                    r"h1\s+code\s*\{[^}]*overflow-wrap:\s*anywhere;",
                    msg=f"{slug}: missing h1 code overflow-wrap rule",
                )
                self.assertRegex(
                    html,
                    r"@media\s*\(max-width:\s*480px\)\s*\{\s*h1\s+code\s*\{\s*font-size:\s*0\.8em;\s*\}\s*\}",
                    msg=f"{slug}: missing @media (max-width: 480px) h1 code rule",
                )

                # 3. Canonical footer links in exact order and names (skipping self)
                m_footer = re.search(r"<footer>(.*?)</footer>", html, flags=re.S)
                self.assertIsNotNone(m_footer, msg=f"{slug}: missing <footer>")
                footer_links = re.findall(r'<a\s+href="([^"]+)">(.*?)</a>', m_footer.group(1), flags=re.S)
                expected_footer = [("../", "Landing page")]
                for other_slug, label in canonical_guides:
                    if other_slug == slug:
                        continue
                    expected_footer.append((f"../{other_slug}/", label))
                expected_footer.extend([
                    ("../llms.txt", "llms.txt"),
                    (f"{SCHEME}crates.io/crates/ward-audit", "crates.io"),
                    (REPO_URL, "GitHub"),
                ])
                self.assertEqual(footer_links, expected_footer, msg=f"{slug}: footer links mismatch")

    def test_all_guides_have_inline_copy_buttons_without_390px_overlap(self) -> None:
        guide_paths = sorted((ROOT / "docs").glob("*/index.html"))
        self.assertGreaterEqual(len(guide_paths), 14)

        for path in guide_paths:
            slug = path.parent.name
            html = re.sub(r'<span class="flag">([^<]*)</span>', r"\1", path.read_text(encoding="utf-8"))
            with self.subTest(slug=slug):
                # Zero external scripts
                self.assertNotRegex(html, r"<script[^>]+src=", msg=f"{slug}: external script not allowed")
                # Inline copy handler present
                self.assertIn("data-copy-pre", html, msg=f"{slug}: missing data-copy-pre")
                self.assertIn("execCommandFallback", html, msg=f"{slug}: missing inline copy fallback")

                # Every command <pre><code> must be wrapped in .cmd-box with a Copy button
                all_pres = re.findall(r"<pre><code([^>]*)>(.*?)</code></pre>", html, flags=re.S)
                cmd_pres = [
                    (attrs, body)
                    for attrs, body in all_pres
                    if "language-json" not in attrs
                    and not body.strip().startswith("ward audit (since last check)")
                ]
                self.assertGreater(len(cmd_pres), 0, msg=f"{slug}: expected at least 1 command box")
                wrapped_boxes = re.findall(
                    r'<div\s+class="cmd-box"><pre><code([^>]*)>(.*?)</code></pre>'
                    r'<button\s+type="button"\s+class="copy-btn"\s+data-copy-pre\b[^>]*>Copy</button></div>',
                    html,
                    flags=re.S,
                )
                self.assertEqual(
                    len(wrapped_boxes),
                    len(cmd_pres),
                    msg=f"{slug}: expected {len(cmd_pres)} .cmd-box Copy wrappers, found {len(wrapped_boxes)}",
                )

                # Normal-flow flex layout + <=700px (covers 390px) vertical stacking prevents overlap
                m_cmd_box_css = re.search(r"\.cmd-box\s*\{([^}]*)\}", html, flags=re.S)
                self.assertIsNotNone(m_cmd_box_css, msg=f"{slug}: missing .cmd-box CSS")
                self.assertIn("display: flex;", m_cmd_box_css.group(1))
                m_copy_btn_css = re.search(r"\.copy-btn\s*\{([^}]*)\}", html, flags=re.S)
                self.assertIsNotNone(m_copy_btn_css, msg=f"{slug}: missing .copy-btn CSS")
                self.assertNotIn("position: absolute", m_copy_btn_css.group(1))
                m_mobile = re.search(r"@media\s*\(max-width:\s*700px\)\s*\{(.*?)\n    \}", html, flags=re.S)
                self.assertIsNotNone(m_mobile, msg=f"{slug}: missing @media (max-width: 700px)")
                self.assertRegex(
                    m_mobile.group(1),
                    r"\.cmd-box\s*\{[^}]*flex-direction:\s*column;",
                    msg=f"{slug}: .cmd-box must stack vertically at 390px so Copy button never covers command",
                )

    def test_all_guide_copy_boxes_are_paste_safe_and_single_action(self) -> None:
        guide_paths = sorted((ROOT / "docs").glob("*/index.html"))
        self.assertGreaterEqual(len(guide_paths), 14)

        # Table-driven verification of comment-stripping rules on representative inputs
        sanitizer_cases = [
            (
                "trailing-paren-comment",
                "ward audit                    # scan the last 7 days (read-only)",
                "ward audit",
            ),
            (
                "comment-only-header-line",
                "# Default 7-day local scan\nward audit",
                "ward audit",
            ),
            (
                "mixed-comments-and-blanks",
                "# 1) Before bed\nward audit --since-last\n\n# Option B\n# ward audit --since-last --share | pbcopy",
                "ward audit --since-last",
            ),
            (
                "indented-comment-and-trailing",
                "  # comment\nward audit --days 30   # widen to 30 days (macOS)\n",
                "ward audit --days 30",
            ),
            (
                "slash-command-untouched",
                "/plugin marketplace add whereisdw/ward",
                "/plugin marketplace add whereisdw/ward",
            ),
            (
                "pipeline-without-comments",
                "curl -fsSL https://github.com/whereisdw/ward/releases/latest/download/install.sh | sh",
                "curl -fsSL https://github.com/whereisdw/ward/releases/latest/download/install.sh | sh",
            ),
        ]

        def _strip_comments_py(raw: str) -> str:
            out = []
            for line in raw.splitlines():
                cleaned = re.sub(r"\s+#.*$", "", line).strip()
                if not cleaned or cleaned.startswith("#"):
                    continue
                out.append(cleaned)
            return "\n".join(out)

        for label, raw_in, expected in sanitizer_cases:
            with self.subTest(sanitizer_case=label):
                self.assertEqual(_strip_comments_py(raw_in), expected)

        for path in guide_paths:
            slug = path.parent.name
            html = re.sub(r'<span class="flag">([^<]*)</span>', r"\1", path.read_text(encoding="utf-8"))
            with self.subTest(slug=slug):
                # Inline script must sanitize comments defensively before copying
                self.assertIn("sanitizeCopyText", html, msg=f"{slug}: inline copy script missing sanitizeCopyText")

                boxes = re.findall(
                    r'<div\s+class="cmd-box"><pre><code[^>]*>(.*?)</code></pre>'
                    r'<button\s+type="button"\s+class="copy-btn"\s+data-copy-pre\b[^>]*>Copy</button></div>',
                    html,
                    flags=re.S,
                )
                self.assertGreater(len(boxes), 0, msg=f"{slug}: expected >= 1 .cmd-box")

                for idx, raw_code in enumerate(boxes, 1):
                    text = html_lib.unescape(re.sub(r"<[^>]+>", "", raw_code)).strip()
                    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
                    self.assertGreater(len(lines), 0, msg=f"{slug} box #{idx}: empty command box")

                    # 1. No '#' comment lines or inline trailing '# ...' comments (breaks macOS default zsh)
                    for ln in lines:
                        self.assertFalse(
                            ln.startswith("#"),
                            msg=f"{slug} box #{idx}: comment line must not be inside copyable .cmd-box: {ln!r}",
                        )
                        self.assertNotRegex(
                            ln,
                            r"\s+#",
                            msg=f"{slug} box #{idx}: trailing # comment breaks default zsh: {ln!r}",
                        )

                    # 2. Never bundle multiple 'ward audit' invocations in one copy box
                    ward_audit_lines = [ln for ln in lines if ln.startswith("ward audit")]
                    self.assertLessEqual(
                        len(ward_audit_lines),
                        1,
                        msg=f"{slug} box #{idx}: multiple ward audit commands bundled in one box: {ward_audit_lines!r}",
                    )

                    # 3. Never bundle multiple Claude Code slash commands in one copy box
                    slash_lines = [ln for ln in lines if ln.startswith("/")]
                    if slash_lines:
                        self.assertEqual(
                            len(lines),
                            1,
                            msg=f"{slug} box #{idx}: slash command must be alone in its own box: {lines!r}",
                        )
                        continue

                    # 4. Every shell command box must parse cleanly under zsh -f -n
                    res = subprocess.run(
                        ["zsh", "-f", "-n", "-c", text],
                        capture_output=True,
                        text=True,
                        timeout=5,
                    )
                    self.assertEqual(
                        res.returncode,
                        0,
                        msg=f"{slug} box #{idx}: zsh -f -n failed ({res.stderr.strip()}) for {text!r}",
                    )

    def test_install_command_precedes_first_ward_command_across_all_guides(self) -> None:
        guide_paths = sorted((ROOT / "docs").glob("*/index.html"))
        self.assertGreaterEqual(len(guide_paths), 14)

        general_install_markers = (
            ONE_LINE_INSTALL,
            BREW_INSTALL,
            CARGO_GIT_INSTALL,
            "mise use -g aqua:whereisdw/ward",
        )
        own_install_markers = {
            "claude-code-plugin": ("/plugin marketplace add whereisdw/ward",),
            "raycast-ai-agent-audit": ("gh repo clone whereisdw/raycast-ward",),
        }
        top_brew_guides = {
            "claude-code-overnight-audit",
            "claude-code-settings-local-audit",
            "daily-ai-agent-audit",
        }

        for path in guide_paths:
            slug = path.parent.name
            html = re.sub(r'<span class="flag">([^<]*)</span>', r"\1", path.read_text(encoding="utf-8"))
            with self.subTest(slug=slug):
                m_h1 = re.search(r"</h1>", html, flags=re.IGNORECASE)
                self.assertIsNotNone(m_h1, msg=f"{slug}: missing </h1>")
                assert m_h1 is not None
                after_h1 = html[m_h1.end() :]
                raw_boxes = re.findall(
                    r'<div\s+class="cmd-box"><pre><code[^>]*>(.*?)</code></pre>'
                    r'<button\s+type="button"\s+class="copy-btn"\s+data-copy-pre\b[^>]*>Copy</button></div>',
                    after_h1,
                    flags=re.S,
                )
                cmds = [html_lib.unescape(re.sub(r"<[^>]+>", "", b)).strip() for b in raw_boxes]
                self.assertGreater(len(cmds), 0, msg=f"{slug}: expected >= 1 command box after <h1>")

                markers = own_install_markers.get(slug, general_install_markers)
                first_install_idx = next(
                    (i for i, cmd in enumerate(cmds) if any(m in cmd for m in markers)),
                    None,
                )
                first_ward_idx = next(
                    (
                        i
                        for i, cmd in enumerate(cmds)
                        if re.search(r"(^|\s|&&|\|)ward\s", cmd)
                        and not cmd.startswith(f"{BREW_INSTALL}\n")
                    ),
                    None,
                )

                self.assertIsNotNone(
                    first_install_idx,
                    msg=f"{slug}: missing install command box matching {markers!r}",
                )
                assert first_install_idx is not None
                if slug in own_install_markers:
                    self.assertEqual(
                        first_install_idx,
                        0,
                        msg=f"{slug}: own install command must be the first box after <h1>, got {cmds[0]!r}",
                    )
                if first_ward_idx is not None:
                    self.assertLess(
                        first_install_idx,
                        first_ward_idx,
                        msg=(
                            f"{slug}: install command (box #{first_install_idx}) must appear before "
                            f"first ward command (box #{first_ward_idx}: {cmds[first_ward_idx]!r})"
                        ),
                    )

                if slug in top_brew_guides:
                    self.assertEqual(
                        cmds[0],
                        f"{BREW_INSTALL}\nward audit",
                        msg=f"{slug}: first command box after <h1> must be Homebrew two-line install, got {cmds[0]!r}",
                    )
                    m_quick = re.search(
                        r'<section\b[^>]*\bid="quick-install"[^>]*>(.*?)</section>',
                        after_h1,
                        flags=re.S,
                    )
                    self.assertIsNotNone(m_quick, msg=f"{slug}: missing #quick-install section")
                    assert m_quick is not None
                    quick_html = m_quick.group(1)
                    self.assertIn("Apple Silicon", quick_html, msg=f"{slug}: #quick-install must state Apple Silicon")
                    self.assertIn('href="#install"', quick_html, msg=f"{slug}: #quick-install must link to #install")
                    self.assertRegex(html, r'\bid="install"', msg=f"{slug}: missing id=\"install\" anchor target")

    def test_sitemap_lastmod_and_docs_one_to_one_sync(self) -> None:
        self.assertTrue(SITEMAP_XML.is_file(), msg=f"missing sitemap: {SITEMAP_XML}")
        ns = "http" + "://www.sitemaps.org/schemas/sitemap/0.9"
        root = ET.fromstring(SITEMAP_XML.read_text(encoding="utf-8"))
        self.assertEqual(root.tag, f"{{{ns}}}urlset", msg=f"unexpected sitemap root: {root.tag}")

        url_nodes = root.findall(f"{{{ns}}}url")
        self.assertGreater(len(url_nodes), 0, msg="sitemap.xml contains no <url> entries")

        docs_dir = (ROOT / "docs").resolve()
        raw_locs: list[str] = []
        loc_to_lastmod: dict[str, str] = {}
        for idx, url_node in enumerate(url_nodes, 1):
            loc_nodes = url_node.findall(f"{{{ns}}}loc")
            self.assertEqual(len(loc_nodes), 1, msg=f"sitemap <url> #{idx} must have exactly one <loc>")
            loc = (loc_nodes[0].text or "").strip()
            self.assertTrue(
                loc.startswith(PAGES_URL),
                msg=f"sitemap <url> #{idx} <loc> must start with {PAGES_URL}: {loc!r}",
            )
            raw_locs.append(loc)

            lastmod_nodes = url_node.findall(f"{{{ns}}}lastmod")
            self.assertEqual(
                len(lastmod_nodes),
                1,
                msg=f"sitemap <url> {loc!r} must have exactly one <lastmod>",
            )
            lastmod = (lastmod_nodes[0].text or "").strip()
            self.assertRegex(
                lastmod,
                r"^\d{4}-\d{2}-\d{2}$",
                msg=f"sitemap <url> {loc!r} has invalid <lastmod> format: {lastmod!r}",
            )
            try:
                datetime.date.fromisoformat(lastmod)
            except ValueError as exc:
                self.fail(f"sitemap <url> {loc!r} has invalid <lastmod> calendar date {lastmod!r}: {exc}")
            loc_to_lastmod[loc] = lastmod

            rel = loc[len(PAGES_URL) :]
            if rel == "":
                mapped = docs_dir / "index.html"
            elif rel.endswith("/"):
                mapped = docs_dir / rel / "index.html"
            else:
                mapped = docs_dir / rel
            resolved = mapped.resolve()
            self.assertTrue(
                resolved.is_relative_to(docs_dir) and resolved.is_file(),
                msg=f"sitemap orphan <loc> {loc!r} has no matching file at {mapped}",
            )

        sitemap_locs = set(raw_locs)
        self.assertEqual(
            len(raw_locs),
            len(sitemap_locs),
            msg=f"sitemap.xml contains duplicate <loc> entries: {raw_locs}",
        )

        expected_locs: set[str] = set()
        for html_file in docs_dir.rglob("index.html"):
            rel_dir = html_file.parent.relative_to(docs_dir)
            if rel_dir == pathlib.Path("."):
                expected_locs.add(PAGES_URL)
            else:
                expected_locs.add(f"{PAGES_URL}{rel_dir.as_posix()}/")
        for txt_name in ("llms.txt", "llms-full.txt"):
            if (docs_dir / txt_name).is_file():
                expected_locs.add(f"{PAGES_URL}{txt_name}")

        missing = sorted(expected_locs - sitemap_locs)
        orphan = sorted(sitemap_locs - expected_locs)
        self.assertEqual(
            sitemap_locs,
            expected_locs,
            msg=f"sitemap.xml out of 1:1 sync with docs/ (missing={missing}, orphan={orphan})",
        )
        self.assertGreaterEqual(
            datetime.date.fromisoformat(loc_to_lastmod[LINUX_INTEL_CARGO_GUIDE_URL]),
            datetime.date(2026, 12, 29),
            msg=(
                f"sitemap.xml <lastmod> for {LINUX_INTEL_CARGO_GUIDE_URL} must be >= 2026-12-29 "
                f"(got {loc_to_lastmod[LINUX_INTEL_CARGO_GUIDE_URL]!r})"
            ),
        )
        for synced_url in (
            PAGES_URL,
            f"{PAGES_URL}llms.txt",
            LLMS_FULL_URL,
            SECRET_LEAK_GUIDE_URL,
            f"{PAGES_URL}mise-aqua-ai-agent-audit/",
            f"{PAGES_URL}claude-code-settings-local-audit/",
        ):
            with self.subTest(synced_url=synced_url):
                self.assertGreaterEqual(
                    datetime.date.fromisoformat(loc_to_lastmod[synced_url]),
                    datetime.date(2026, 12, 30),
                    msg=(
                        f"sitemap.xml <lastmod> for {synced_url} must be >= 2026-12-30 "
                        f"(got {loc_to_lastmod[synced_url]!r})"
                    ),
                )


if __name__ == "__main__":
    unittest.main(verbosity=2)
