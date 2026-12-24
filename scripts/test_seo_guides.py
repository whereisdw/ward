#!/usr/bin/env python3
"""Offline tests validating static SEO/GEO guide pages, sitemap registration, cross-links, and llms.txt sync."""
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
        html = path.read_text(encoding="utf-8")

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
            RAYCAST_URL,
            "Apple Silicon",
            "Intel Mac",
            "Linux",
        ):
            self.assertIn(expected, html, msg=f"{DAILY_GUIDE_HTML} missing daily audit detail: {expected!r}")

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
                raw = path.read_text(encoding="utf-8")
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

if __name__ == "__main__":
    unittest.main(verbosity=2)
