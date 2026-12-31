#!/usr/bin/env python3
"""Offline regression gate for docs/claude-codex-session-jsonl-audit/index.html.

Verifies that the Claude Code & Codex JSONL Session Log Audit SEO/GEO guide stays aligned with:
- src/main.rs JSONL session log locations (~/.claude/projects/**/*.jsonl, ~/.codex/sessions/**/*.jsonl)
- companion history/rules files (~/.claude/history.jsonl, ~/.codex/history.jsonl, .claude/settings.local.json, ~/.codex/rules/default.rules)
- Claude Code & Codex JSONL event shapes, 8 MiB parallel chunk scanning, cross-chunk origin resolution, and skipped_lines
- brew-first install ordering (Homebrew -> curl -> mise -> Cargo -> Raycast Store)
- 7-day default scan window with --days 30 hint and --since-last delta checks
- safe manual read-only inspection commands (never printing raw secret contents)
- OG/Twitter/canonical tags, TechArticle/BreadcrumbList/FAQPage JSON-LD matching #faq, flag nowrap, and paste-safe copy boxes
"""
import html as html_lib
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest

SCRIPTS_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from test_default_window_docs import _find_line_violations
from test_flag_nowrap import find_flag_nowrap_violations
from test_truthful_write_claims import FORBIDDEN_WRITE_PATTERNS, _plain_text

ROOT = SCRIPTS_DIR.parent
JSONL_GUIDE = ROOT / "docs" / "claude-codex-session-jsonl-audit" / "index.html"
MAIN_RS = ROOT / "src" / "main.rs"
SCHEME = "https" + "://"
PAGES_URL = f"{SCHEME}whereisdw.github.io/ward/"
GUIDE_URL = f"{PAGES_URL}claude-codex-session-jsonl-audit/"
OG_IMAGE_URL = f"{PAGES_URL}og-card.png"
REPO_URL = f"{SCHEME}github.com/whereisdw/ward"
RAYCAST_STORE_URL = f"{SCHEME}raycast.com/dawon_lee/ward-audit"
BREW_INSTALL = "brew install whereisdw/ward/ward"
CURL_INSTALL = f"curl -fsSL {REPO_URL}/releases/latest/download/install.sh | sh"
CARGO_INSTALL = f"cargo install --git {REPO_URL}"


def _section_html(html: str, section_id: str) -> str:
    m = re.search(
        rf'<section\b[^>]*\bid="{re.escape(section_id)}"[^>]*>(.*?)</section>',
        html,
        flags=re.DOTALL,
    )
    if m is None:
        raise AssertionError(
            f"missing <section id={section_id!r}> in {JSONL_GUIDE.relative_to(ROOT)}"
        )
    return m.group(1)


def _strip_tags(fragment: str) -> str:
    return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", "", fragment))).strip()


class SessionJsonlGuideTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = JSONL_GUIDE.read_text(encoding="utf-8")
        cls.html_no_flag_span = re.sub(
            r'<span class="flag">([^<]*)</span>', r"\1", cls.html
        )
        cls.plain = _plain_text(JSONL_GUIDE)
        cls.main_rs = MAIN_RS.read_text(encoding="utf-8")

    def test_meta_og_canonical_and_json_ld_schemas(self) -> None:
        self.assertTrue(self.html.lstrip().lower().startswith("<!doctype html>"))
        self.assertNotRegex(self.html, r'<script[^>]+src=["\']https?://')
        self.assertNotRegex(
            self.html, r'<link[^>]+rel=["\']stylesheet["\'][^>]+href=["\']https?://'
        )

        for expected in (
            f'<link rel="canonical" href="{GUIDE_URL}">',
            f'<meta property="og:url" content="{GUIDE_URL}">',
            f'<meta property="og:image" content="{OG_IMAGE_URL}">',
            '<meta property="og:image:width" content="1200">',
            '<meta property="og:image:height" content="630">',
            f'<meta name="twitter:image" content="{OG_IMAGE_URL}">',
            '<meta name="twitter:card" content="summary_large_image">',
        ):
            with self.subTest(meta=expected):
                self.assertIn(expected, self.html)

        blocks = re.findall(
            r'<script\s+type=["\']application/ld\+json["\']\s*>(.*?)</script>',
            self.html,
            flags=re.DOTALL | re.IGNORECASE,
        )
        self.assertEqual(len(blocks), 3, msg="expected TechArticle, BreadcrumbList, and FAQPage JSON-LD")
        parsed = [json.loads(b) for b in blocks]

        articles = [d for d in parsed if isinstance(d, dict) and d.get("@type") == "TechArticle"]
        self.assertEqual(len(articles), 1)
        self.assertEqual(articles[0].get("@context"), f"{SCHEME}schema.org")
        self.assertEqual(articles[0].get("url"), GUIDE_URL)
        self.assertEqual(articles[0].get("mainEntityOfPage"), GUIDE_URL)
        self.assertIn("JSONL", articles[0].get("headline", ""))

        breadcrumbs = [d for d in parsed if isinstance(d, dict) and d.get("@type") == "BreadcrumbList"]
        self.assertEqual(len(breadcrumbs), 1)
        items = breadcrumbs[0].get("itemListElement", [])
        self.assertTrue(any(item.get("item") == GUIDE_URL for item in items if isinstance(item, dict)))

        faq_blocks = [d for d in parsed if isinstance(d, dict) and d.get("@type") == "FAQPage"]
        self.assertEqual(len(faq_blocks), 1)
        entities = faq_blocks[0].get("mainEntity", [])
        self.assertGreaterEqual(len(entities), 4)

        faq_plain = _strip_tags(_section_html(self.html, "faq"))
        for entry in entities:
            self.assertEqual(entry.get("@type"), "Question")
            q_name = re.sub(r"\s+", " ", entry.get("name", "")).strip()
            a_text = re.sub(r"\s+", " ", entry.get("acceptedAnswer", {}).get("text", "")).strip()
            self.assertTrue(q_name)
            self.assertTrue(a_text)
            self.assertIn(q_name, faq_plain, msg=f"FAQPage question missing from #faq: {q_name!r}")
            self.assertIn(a_text, faq_plain, msg=f"FAQPage answer missing from #faq: {a_text!r}")

    def test_brew_first_install_order_and_all_install_paths(self) -> None:
        m_h1 = re.search(r"</h1>", self.html_no_flag_span, flags=re.IGNORECASE)
        self.assertIsNotNone(m_h1)
        assert m_h1 is not None
        after_h1 = self.html_no_flag_span[m_h1.end() :]
        raw_boxes = re.findall(
            r'<div\s+class="cmd-box"><pre><code[^>]*>(.*?)</code></pre>'
            r'<button\s+type="button"\s+class="copy-btn"\s+data-copy-pre\b[^>]*>Copy</button></div>',
            after_h1,
            flags=re.S,
        )
        self.assertGreaterEqual(len(raw_boxes), 11)
        cmds = [
            _strip_tags(b) if "\n" not in b else html_lib.unescape(re.sub(r"<[^>]+>", "", b)).strip()
            for b in raw_boxes
        ]

        # Brew-first: very first copyable command box after <h1> is Homebrew two-line install
        self.assertEqual(cmds[0], f"{BREW_INSTALL}\nward audit")

        section = _section_html(self.html_no_flag_span, "install-and-audit")
        self.assertLess(section.index(BREW_INSTALL), section.index(CURL_INSTALL))
        self.assertLess(section.index(CURL_INSTALL), section.index("mise use -g aqua:whereisdw/ward"))
        self.assertLess(section.index("mise use -g aqua:whereisdw/ward"), section.index(CARGO_INSTALL))

        for token in (
            BREW_INSTALL,
            CURL_INSTALL,
            "mise use -g aqua:whereisdw/ward",
            "mise 2026.12.18",
            "aqua-registry v4.611.0",
            "~/.config/mise/config.toml",
            CARGO_INSTALL,
            f'href="{RAYCAST_STORE_URL}"',
            "guided setup view",
            "ENOENT",
            "~/.cargo/bin/ward",
            "Apple Silicon",
            "Intel Mac",
            "Linux",
        ):
            with self.subTest(install_token=token):
                self.assertIn(token, section)

    def test_jsonl_locations_schema_chunking_and_resilience_match_main_rs(self) -> None:
        locations_plain = _strip_tags(_section_html(self.html, "log-locations"))
        for guide_tok, rs_tok in (
            ("~/.claude/projects/**/*.jsonl", '".claude"'),
            ("~/.codex/sessions/**/*.jsonl", '".codex"'),
            ("~/.claude/history.jsonl", '"history.jsonl"'),
            ("~/.codex/history.jsonl", "pastedContents"),
            (".claude/settings.local.json", "scan_claude_settings_local_text"),
            ("permissions.allow", "permissions"),
            ("~/.codex/rules/default.rules", "scan_codex_rules_text"),
            ("prefix_rule", "prefix_rule"),
            ("rules_findings", "rules_findings"),
            ("~/.local/state/ward/last-audit.json", "last-audit.json"),
        ):
            with self.subTest(location_token=guide_tok):
                self.assertIn(rs_tok, self.main_rs, msg=f"src/main.rs missing {rs_tok!r}")
                self.assertIn(guide_tok, locations_plain, msg=f"#log-locations missing {guide_tok!r}")

        schema_plain = _strip_tags(_section_html(self.html, "jsonl-schema"))
        for guide_tok, rs_tok in (
            ("api-request-blob", r'\"api-request-blob\"'),
            ("tool_use", '"tool_use"'),
            ("tool_result", '"tool_result"'),
            ("tool_use_id", '"tool_use_id"'),
            ("response_item", '"response_item"'),
            ("session_meta", r'\"session_meta\"'),
            ("turn_context", r'\"turn_context\"'),
            ("function_call", '"function_call"'),
            ("custom_tool_call", '"custom_tool_call"'),
            ("local_shell_call", '"local_shell_call"'),
            ("function_call_output", '"function_call_output"'),
            ("custom_tool_call_output", '"custom_tool_call_output"'),
            ("call_id", '"call_id"'),
            ("8 MiB", "const CHUNK: u64 = 8 << 20;"),
            ("DEFAULT_DAYS = 7", "const DEFAULT_DAYS: u64 = 7;"),
            ("skipped_lines", "skipped_lines"),
            ("Note: skipped N malformed JSONL lines while reading session logs.", "malformed JSONL"),
        ):
            with self.subTest(schema_token=guide_tok):
                self.assertIn(rs_tok, self.main_rs, msg=f"src/main.rs missing {rs_tok!r}")
                self.assertIn(guide_tok, schema_plain, msg=f"#jsonl-schema missing {guide_tok!r}")

    def test_manual_inspection_commands_work_and_never_print_raw_secrets(self) -> None:
        sec = _section_html(self.html_no_flag_span, "manual-inspection")
        raw_boxes = re.findall(
            r'<div\s+class="cmd-box"><pre><code[^>]*>(.*?)</code></pre>'
            r'<button\s+type="button"\s+class="copy-btn"\s+data-copy-pre\b[^>]*>Copy</button></div>',
            sec,
            flags=re.S,
        )
        self.assertEqual(len(raw_boxes), 2, msg="expected 2 manual inspection command boxes")
        count_cmd = html_lib.unescape(re.sub(r"<[^>]+>", "", raw_boxes[0])).strip()
        grep_cmd = html_lib.unescape(re.sub(r"<[^>]+>", "", raw_boxes[1])).strip()

        sentinel = "SENTINEL_SECRET_VALUE_DO_NOT_PRINT"
        with tempfile.TemporaryDirectory(prefix="ward-jsonl-manual-") as td:
            home = pathlib.Path(td)
            claude_dir = home / ".claude" / "projects" / "demo"
            codex_dir = home / ".codex" / "sessions" / "2026"
            claude_dir.mkdir(parents=True, exist_ok=True)
            codex_dir.mkdir(parents=True, exist_ok=True)

            (claude_dir / "hit_env.jsonl").write_text(
                f'{{"type":"assistant","cmd":"cat .env # {sentinel}"}}\n', encoding="utf-8"
            )
            (codex_dir / "hit_ssh.jsonl").write_text(
                f'{{"type":"response_item","cmd":"cat ~/.ssh/id_ed25519 # {sentinel}"}}\n', encoding="utf-8"
            )
            (codex_dir / "clean.jsonl").write_text(
                '{"type":"response_item","cmd":"ls -la"}\n', encoding="utf-8"
            )

            env = dict(os.environ)
            env["HOME"] = str(home)

            res_count = subprocess.run(["sh", "-c", count_cmd], env=env, capture_output=True, text=True, timeout=10)
            self.assertEqual(res_count.returncode, 0, msg=f"count cmd failed: {res_count.stderr!r}")
            self.assertEqual(res_count.stdout.strip(), "3")

            res_grep = subprocess.run(["sh", "-c", grep_cmd], env=env, capture_output=True, text=True, timeout=10)
            self.assertEqual(res_grep.returncode, 0, msg=f"grep cmd failed: {res_grep.stderr!r}")
            self.assertNotIn(sentinel, res_grep.stdout, msg="manual grep must never print raw secret lines")
            matched_names = {pathlib.Path(ln.strip()).name for ln in res_grep.stdout.splitlines() if ln.strip()}
            self.assertEqual(matched_names, {"hit_env.jsonl", "hit_ssh.jsonl"})

    def test_flag_nowrap_and_seven_day_readonly_truthful_writes(self) -> None:
        self.assertEqual(
            find_flag_nowrap_violations(self.html, "docs/claude-codex-session-jsonl-audit/index.html"),
            [],
        )
        self.assertIn("const DEFAULT_DAYS: u64 = 7;", self.main_rs)
        self.assertIn("const WIDER_HISTORY_DAYS: u64 = 30;", self.main_rs)

        violations: list[str] = []
        for lineno, line in enumerate(self.html.splitlines(), 1):
            for label in _find_line_violations(line):
                violations.append(f"line {lineno} ({label}): {line.strip()}")
        self.assertEqual(violations, [], msg="stale default-window wording:\n" + "\n".join(violations))

        for pattern, reason in FORBIDDEN_WRITE_PATTERNS:
            with self.subTest(write_claim_rule=reason):
                m = pattern.search(self.plain)
                if m is not None:
                    self.fail(f"forbidden write claim: {reason} (matched {m.group(0)!r})")

        for required in (
            "last 7 days",
            "Older history? Try: ward audit --days 30",
            "ward audit --days 30",
            "ward audit --since-last",
            "[masked]",
            "zero network calls",
            "zero telemetry",
            "~/.zshrc",
            "~/.config/mise/config.toml",
            "~/.local/state/ward/last-audit.json",
            "Static log analysis only",
            "without executing",
            "external scripts",
            "eval",
        ):
            with self.subTest(required=required):
                self.assertIn(required, self.plain)

        for forbidden in (
            "cargo install ward-audit",
            "whereisdw/homebrew-tap",
            "ward Pro",
            "zero writes",
            "no writes",
            "sk-ant-",
            "AKIA",
            "ghp_",
            "Azure",
        ):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, self.html)

    def test_copy_boxes_paste_safe_and_internal_cross_links(self) -> None:
        self.assertIn("execCommandFallback", self.html)
        self.assertIn("sanitizeCopyText", self.html)

        boxes = re.findall(
            r'<div\s+class="cmd-box"><pre><code[^>]*>(.*?)</code></pre>'
            r'<button\s+type="button"\s+class="copy-btn"\s+data-copy-pre\b[^>]*>Copy</button></div>',
            self.html_no_flag_span,
            flags=re.S,
        )
        self.assertGreater(len(boxes), 0)
        for idx, raw_code in enumerate(boxes, 1):
            text = html_lib.unescape(re.sub(r"<[^>]+>", "", raw_code)).strip()
            for ln in text.splitlines():
                self.assertFalse(ln.strip().startswith("#"), msg=f"box #{idx} has # comment")
                self.assertNotRegex(ln, r"\s+#", msg=f"box #{idx} has trailing # comment")
            res = subprocess.run(["zsh", "-f", "-n", "-c", text], capture_output=True, text=True, timeout=5)
            self.assertEqual(res.returncode, 0, msg=f"box #{idx} failed zsh -f -n: {res.stderr}")

        for rel_href in (
            'href="../claude-code-audit/"',
            'href="../codex-audit/"',
            'href="../claude-code-settings-local-audit/"',
            'href="../ai-agent-secret-leak-check/"',
            'href="../macos-keychain-ai-agent-audit/"',
            'href="../ai-agent-destructive-command-audit/"',
            'href="../ai-agent-command-network-audit/"',
            'href="../ai-agent-privacy-read-only-audit/"',
            'href="../raycast-ai-agent-audit/"',
        ):
            with self.subTest(cross_link=rel_href):
                self.assertIn(rel_href, self.html)

    def test_guide_registered_across_all_repo_indexes_and_l2_table(self) -> None:
        lidnight_url = f"{SCHEME}lidnight.app/en/buy/?from=ward-audit"

        def find_index_sync_gaps(
            readme_guides: str,
            sitemap_text: str,
            landing_guides: str,
            llms_links: str,
            llms_full_text: str,
            guide_html: str,
        ) -> list[str]:
            gaps: list[str] = []
            if GUIDE_URL not in readme_guides:
                gaps.append("missing-readme-guides")
            if GUIDE_URL not in sitemap_text:
                gaps.append("missing-sitemap")
            if 'href="claude-codex-session-jsonl-audit/"' not in landing_guides:
                gaps.append("missing-landing-guides")
            if GUIDE_URL not in llms_links:
                gaps.append("missing-llms-txt")
            if GUIDE_URL not in llms_full_text:
                gaps.append("missing-llms-full-txt")
            if lidnight_url not in guide_html:
                gaps.append("missing-l2-lidnight-link")
            return gaps

        readme_text = (ROOT / "README.md").read_text(encoding="utf-8")
        readme_guides = readme_text.split("## Guides", 1)[1].split("## ", 1)[0]
        sitemap_text = (ROOT / "docs" / "sitemap.xml").read_text(encoding="utf-8")
        landing_text = (ROOT / "docs" / "index.html").read_text(encoding="utf-8")
        m_guides = re.search(r'<section\b[^>]*\bid="guides"[^>]*>(.*?)</section>', landing_text, flags=re.S)
        self.assertIsNotNone(m_guides)
        assert m_guides is not None
        landing_guides = m_guides.group(1)
        llms_links = (ROOT / "docs" / "llms.txt").read_text(encoding="utf-8").split("## Links", 1)[1]
        llms_full_text = (ROOT / "docs" / "llms-full.txt").read_text(encoding="utf-8")

        self.assertEqual(
            find_index_sync_gaps(
                readme_guides, sitemap_text, landing_guides, llms_links, llms_full_text, self.html
            ),
            [],
        )

        valid_args = (
            f"- [guide]({GUIDE_URL})",
            f"<loc>{GUIDE_URL}</loc>",
            '<a href="claude-codex-session-jsonl-audit/">guide</a>',
            f"- guide: {GUIDE_URL}",
            f"17. **guide** (`{GUIDE_URL}`)",
            f'<a href="{lidnight_url}">Lidnight Pro</a>',
        )
        cases = (
            ("all_synced", valid_args, []),
            ("missing_readme", ("",) + valid_args[1:], ["missing-readme-guides"]),
            ("missing_sitemap", valid_args[:1] + ("",) + valid_args[2:], ["missing-sitemap"]),
            ("missing_landing", valid_args[:2] + ("",) + valid_args[3:], ["missing-landing-guides"]),
            ("missing_llms", valid_args[:3] + ("",) + valid_args[4:], ["missing-llms-txt"]),
            ("missing_llms_full", valid_args[:4] + ("",) + valid_args[5:], ["missing-llms-full-txt"]),
            ("missing_l2_link", valid_args[:5] + ("",), ["missing-l2-lidnight-link"]),
        )
        for label, args, expected in cases:
            with self.subTest(case=label):
                self.assertEqual(find_index_sync_gaps(*args), expected)


if __name__ == "__main__":
    unittest.main(verbosity=2)
