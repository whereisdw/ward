#!/usr/bin/env python3
"""Offline regression gate for docs/raycast-ai-agent-audit/index.html.

Verifies that the Raycast AI Agent Audit SEO guide stays aligned with ward 0.1.70+
behavior in src/main.rs, README.md, and test_truthful_write_claims.py:
- v0.1.69+ 7-day default scan (last 7 days), --days 30 expansion guidance, and
  the default-text Older history? Try: ward audit --days 30 hint
- v0.1.70 parallel scan facts (Rayon parallel directory walk, 8 MiB chunked
  multi-core .jsonl scan, per-worker scratch buffers, SIMD byte prefilter)
- mise install command (mise use -g aqua:whereisdw/ward), Apple Silicon macOS /
  mise 2026.12.18+ scope, and ~/.config/mise/config.toml write disclosure
- scan targets (.claude/settings.local.json in session working folders,
  ~/.codex/rules/default.rules modified within the scan window, session JSONLs,
  prompt history) and separate rules_findings reporting
- ward-0084 (prebuilt Apple Silicon only, cargo install --git for others),
  ward-0085 (no whereisdw/homebrew-tap), ward-0088 (no unlaunched ward Pro),
  truthful write claims (all-0010), and no raw secret-key prefixes
"""
import html as html_lib
import json
import pathlib
import re
import sys
import unittest

SCRIPTS_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from test_truthful_write_claims import FORBIDDEN_WRITE_PATTERNS, _plain_text

ROOT = SCRIPTS_DIR.parent
RAYCAST_GUIDE = ROOT / "docs" / "raycast-ai-agent-audit" / "index.html"
MAIN_RS = ROOT / "src" / "main.rs"
README_MD = ROOT / "README.md"
SCHEME = "https" + "://"
RAYCAST_STORE_URL = f"{SCHEME}raycast.com/dawon_lee/ward-audit"
RAYCAST_REPO_URL = f"{SCHEME}github.com/whereisdw/raycast-ward"


def _section_html(html: str, section_id: str) -> str:
    m = re.search(
        rf'<section\b[^>]*\bid="{re.escape(section_id)}"[^>]*>(.*?)</section>',
        html,
        flags=re.DOTALL,
    )
    if m is None:
        raise AssertionError(
            f"missing <section id={section_id!r}> in {RAYCAST_GUIDE.relative_to(ROOT)}"
        )
    return m.group(1)


class RaycastGuideTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = RAYCAST_GUIDE.read_text(encoding="utf-8")
        cls.plain = _plain_text(RAYCAST_GUIDE)
        cls.main_rs = MAIN_RS.read_text(encoding="utf-8")
        cls.readme = README_MD.read_text(encoding="utf-8")

    def test_raycast_store_one_click_install_and_source_fallback(self) -> None:
        section = _section_html(self.html, "raycast-install")
        store_href = f'href="{RAYCAST_STORE_URL}"'
        repo_href = f'href="{RAYCAST_REPO_URL}"'
        clone_cmd = (
            "gh repo clone whereisdw/raycast-ward &amp;&amp; cd raycast-ward "
            "&amp;&amp; npm install &amp;&amp; npm run dev"
        )
        self.assertIn(store_href, section, msg="#raycast-install missing official Raycast Store link")
        self.assertIn(repo_href, section, msg="#raycast-install missing whereisdw/raycast-ward source link")
        self.assertIn(clone_cmd, section, msg="#raycast-install missing local dev clone command")
        self.assertLess(
            section.index(store_href),
            section.index(repo_href),
            msg="#raycast-install must present the official Raycast Store install before the source repo",
        )
        self.assertLess(
            section.index(store_href),
            section.index(clone_cmd),
            msg="#raycast-install must present the official Raycast Store install before gh repo clone",
        )

    def test_meta_and_tech_article_descriptions_feature_raycast_store(self) -> None:
        meta_patterns = {
            "meta_description": r'<meta\s+name="description"\s+content="([^"]+)"',
            "og_description": r'<meta\s+property="og:description"\s+content="([^"]+)"',
            "twitter_description": r'<meta\s+name="twitter:description"\s+content="([^"]+)"',
        }
        descriptions: dict[str, str] = {}
        for label, pattern in meta_patterns.items():
            m = re.search(pattern, self.html)
            self.assertIsNotNone(m, msg=f"missing {label} in {RAYCAST_GUIDE.relative_to(ROOT)}")
            assert m is not None
            descriptions[label] = html_lib.unescape(m.group(1))

        ld_blocks = [
            json.loads(block)
            for block in re.findall(
                r'<script\s+type="application/ld\+json">(.*?)</script>',
                self.html,
                flags=re.DOTALL,
            )
        ]
        tech_articles = [b for b in ld_blocks if b.get("@type") == "TechArticle"]
        self.assertEqual(len(tech_articles), 1, msg="expected exactly 1 TechArticle JSON-LD block")
        tech_desc = tech_articles[0].get("description", "")
        self.assertTrue(tech_desc, msg="TechArticle JSON-LD description must be non-empty")
        descriptions["tech_article_description"] = tech_desc

        required_tokens = (
            "Raycast Store",
            "1-click install",
            "Claude Code",
            "Codex",
            "read-only",
            "[masked]",
        )
        for label, desc in descriptions.items():
            for token in required_tokens:
                with self.subTest(field=label, token=token):
                    self.assertIn(
                        token.lower(),
                        desc.lower(),
                        msg=f"{label} missing required CTR/keyword token {token!r}: {desc!r}",
                    )

    def test_descriptions_and_install_order_require_ward_cli_first(self) -> None:
        meta_patterns = {
            "meta_description": r'<meta\s+name="description"\s+content="([^"]+)"',
            "og_description": r'<meta\s+property="og:description"\s+content="([^"]+)"',
            "twitter_description": r'<meta\s+name="twitter:description"\s+content="([^"]+)"',
        }
        descriptions: dict[str, str] = {}
        for label, pattern in meta_patterns.items():
            m = re.search(pattern, self.html)
            self.assertIsNotNone(m, msg=f"missing {label}")
            assert m is not None
            descriptions[label] = html_lib.unescape(m.group(1))

        ld_blocks = [
            json.loads(block)
            for block in re.findall(
                r'<script\s+type="application/ld\+json">(.*?)</script>',
                self.html,
                flags=re.DOTALL,
            )
        ]
        tech_articles = [b for b in ld_blocks if b.get("@type") == "TechArticle"]
        self.assertEqual(len(tech_articles), 1, msg="expected exactly 1 TechArticle JSON-LD block")
        descriptions["tech_article_description"] = tech_articles[0].get("description", "")

        self.assertLessEqual(
            len(descriptions["meta_description"]),
            160,
            msg=f"meta description exceeds 160 chars ({len(descriptions['meta_description'])}): {descriptions['meta_description']!r}",
        )
        for label, desc in descriptions.items():
            with self.subTest(field=label):
                self.assertIn(
                    "needs the free ward cli",
                    desc.lower(),
                    msg=f"{label} must state that the extension needs the free ward CLI: {desc!r}",
                )

        section = _section_html(self.html, "raycast-install")
        brew_cmd = "brew install whereisdw/ward/ward"
        store_href = f'href="{RAYCAST_STORE_URL}"'
        self.assertIn(brew_cmd, section, msg="#raycast-install missing step-1 brew install whereisdw/ward/ward")
        self.assertIn(store_href, section, msg="#raycast-install missing step-2 Raycast Store link")
        self.assertLess(
            section.index(brew_cmd),
            section.index(store_href),
            msg="#raycast-install must place brew install whereisdw/ward/ward before the Raycast Store link",
        )

    def test_cli_install_mise_and_platform_scope(self) -> None:
        section = _section_html(self.html, "cli-install")
        for token in (
            "curl -fsSL https://github.com/whereisdw/ward/releases/latest/download/install.sh | sh",
            "brew install whereisdw/ward/ward",
            "mise use -g aqua:whereisdw/ward",
            "mise 2026.12.18+",
            "~/.config/mise/config.toml",
            "Apple Silicon macOS",
            "Intel Mac, Linux",
            "cargo install --git https://github.com/whereisdw/ward",
        ):
            with self.subTest(token=token):
                self.assertIn(token, section)

        # Align with README.md mise command
        self.assertIn("mise use -g aqua:whereisdw/ward", self.readme)

    def test_scan_targets_and_rules_findings_match_codebase(self) -> None:
        section = _section_html(self.html, "what-raycast-audits")
        for token in (
            "~/.claude/projects/**/*.jsonl",
            "~/.codex/sessions/**/*.jsonl",
            "~/.claude/history.jsonl",
            "~/.codex/history.jsonl",
            ".claude/settings.local.json",
            "~/.codex/rules/default.rules",
            "rules_findings",
            "ward audit --json",
        ):
            with self.subTest(token=token):
                self.assertIn(token, section)

        # Confirm src/main.rs actually implements these scan targets & JSON field
        for token in ("settings.local.json", "default.rules", "rules_findings"):
            with self.subTest(main_rs_token=token):
                self.assertIn(token, self.main_rs)

    def test_raycast_guide_accuracy_invariants_table(self) -> None:
        section = _section_html(self.html, "what-raycast-audits")
        ul_match = re.search(r"<ul>(.*?)</ul>", section, flags=re.DOTALL)
        self.assertIsNotNone(ul_match, msg="missing <ul> in #what-raycast-audits")
        assert ul_match is not None
        ul_html = ul_match.group(1)
        after_ul = section[ul_match.end() :]
        after_ul_plain = " ".join(re.sub(r"<[^>]+>", " ", after_ul).split())
        li_items = re.findall(r"<li\b[^>]*>.*?</li>", ul_html, flags=re.DOTALL)

        cli_section = _section_html(self.html, "cli-install")
        note_match = re.search(
            r'<p class="note">(.*?)</p>', cli_section, flags=re.DOTALL
        )
        self.assertIsNotNone(note_match, msg="missing <p class='note'> in #cli-install")
        assert note_match is not None
        note_html = note_match.group(1)

        cases = [
            (
                "four-risk-categories-list-has-4-items",
                len(li_items) == 4,
                f"expected 4 <li> items for executed agent actions, got {len(li_items)}",
            ),
            (
                "approval-rules-described-outside-four-category-list",
                "settings.local.json" not in ul_html
                and "default.rules" not in ul_html
                and "settings.local.json" in after_ul
                and "default.rules" in after_ul
                and "rules_findings" in after_ul,
                "approval-rule files and rules_findings must be described in a separate <p> after </ul>",
            ),
            (
                "settings-local-scoped-to-session-working-folders",
                re.search(
                    r"settings\.local\.json[^.]*working folder",
                    after_ul_plain,
                    re.IGNORECASE,
                )
                is not None,
                "settings.local.json must state it applies to working folders with Claude Code sessions in the window",
            ),
            (
                "default-rules-modified-within-scan-window",
                re.search(
                    r"default\.rules[^.]*modified[^.]*(?:scan window|last check)",
                    after_ul_plain,
                    re.IGNORECASE,
                )
                is not None,
                "default.rules must state it is only scanned when modified within the scan window",
            ),
            (
                "rules-findings-separate-from-executed-action-counts",
                re.search(
                    r"reported separately from the four executed agent action counts",
                    after_ul_plain,
                    re.IGNORECASE,
                )
                is not None,
                "rules_findings must be clearly described as separate from executed agent action counts",
            ),
            (
                "note-discloses-all-three-local-writes",
                all(
                    token in note_html
                    for token in (
                        "~/.zshrc",
                        "~/.config/mise/config.toml",
                        "~/.local/state/ward/last-audit.json",
                    )
                ),
                ".note write disclosure must list ~/.zshrc, ~/.config/mise/config.toml, and ~/.local/state/ward/last-audit.json",
            ),
        ]
        for label, ok, msg in cases:
            with self.subTest(case=label):
                self.assertTrue(ok, msg=msg)

    def test_seven_day_default_and_days_30_expansion(self) -> None:
        section = _section_html(self.html, "raycast-install")
        section_plain = " ".join(
            html_lib.unescape(re.sub(r"<[^>]+>", "", section)).split()
        )
        for token in (
            "v0.1.69+",
            "7-day default scan",
            "last 7 days",
            "ward audit --days 30",
            "Older history? Try: ward audit --days 30",
            "--json",
            "--share",
            "--since-last",
        ):
            with self.subTest(token=token):
                self.assertIn(token, section_plain)

        # Confirm src/main.rs matches the 7-day default and 30-day wider-history hint
        for main_rs_token in (
            "const DEFAULT_DAYS: u64 = 7;",
            "const WIDER_HISTORY_DAYS: u64 = 30;",
            "Older history? Try: ward audit --days",
        ):
            with self.subTest(main_rs_token=main_rs_token):
                self.assertIn(main_rs_token, self.main_rs)

    def test_v0_1_70_parallel_scan_facts(self) -> None:
        section = _section_html(self.html, "what-raycast-audits")
        for token in (
            "v0.1.70",
            "Rayon",
            "subdirectories in parallel",
            "metadata()",
            "8 MiB chunks",
            "CPU cores",
            "per-worker scratch buffers",
            "SIMD byte prefilter",
        ):
            with self.subTest(token=token):
                self.assertIn(token, section)

        # Confirm src/main.rs implements parallel walk, 8 MiB chunk scan, and prefilter
        for main_rs_token in (
            "use rayon::prelude::*;",
            "par_iter()",
            "const CHUNK: u64 = 8 << 20;",
            "ScanScratch",
            "regex::bytes::Regex",
        ):
            with self.subTest(main_rs_token=main_rs_token):
                self.assertIn(main_rs_token, self.main_rs)

    def test_forbidden_claims_and_truthful_writes(self) -> None:
        # ward-0084 / ward-0085 / ward-0088 + secret-prefix guard (ward-0082)
        secret_prefixes = ("sk-" + "ant-", "AK" + "IA", "gh" + "p_")
        for forbidden in (
            "cargo install ward-audit",
            "whereisdw/homebrew-tap",
            "ward Pro",
            *secret_prefixes,
        ):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, self.html)

        lower_plain = self.plain.lower()
        for forbidden_write in ("zero writes", "no writes"):
            with self.subTest(forbidden_write=forbidden_write):
                self.assertNotIn(forbidden_write, lower_plain)

        # all-0010 truthful write claims
        for pattern, reason in FORBIDDEN_WRITE_PATTERNS:
            with self.subTest(reason=reason):
                m = pattern.search(self.plain)
                if m is not None:
                    self.fail(
                        f"all-0010 violation in {RAYCAST_GUIDE.relative_to(ROOT)}: "
                        f"{reason} (matched {m.group(0)!r})"
                    )

    def test_faq_page_json_ld_and_visible_faq_section(self) -> None:
        ld_blocks = [
            json.loads(block)
            for block in re.findall(
                r'<script\s+type="application/ld\+json">(.*?)</script>',
                self.html,
                flags=re.DOTALL,
            )
        ]
        faq_blocks = [b for b in ld_blocks if b.get("@type") == "FAQPage"]
        self.assertEqual(len(faq_blocks), 1, "Expected exactly 1 FAQPage JSON-LD block")
        faq_ld = faq_blocks[0]
        self.assertEqual(faq_ld.get("@context"), "https://schema.org")
        entities = faq_ld.get("mainEntity", [])
        self.assertGreaterEqual(len(entities), 3, "Expected at least 3 FAQPage Q&As")

        faq_section = _section_html(self.html, "faq")
        self.assertLess(
            self.html.index('<section id="faq">'),
            self.html.index("<footer>"),
            "<section id='faq'> must appear before <footer>",
        )
        faq_plain = re.sub(
            r"\s+",
            " ",
            html_lib.unescape(re.sub(r"<[^>]+>", "", faq_section)),
        ).strip()

        combined_ld_parts: list[str] = []
        for item in entities:
            self.assertEqual(item.get("@type"), "Question")
            q = item.get("name", "")
            ans = item.get("acceptedAnswer", {})
            self.assertEqual(ans.get("@type"), "Answer")
            a = ans.get("text", "")
            self.assertTrue(q and a, "Each FAQPage entry must have non-empty question and answer")
            self.assertIn(q, faq_plain, f"FAQPage question missing from visible #faq: {q!r}")
            self.assertIn(a, faq_plain, f"FAQPage answer missing from visible #faq: {a!r}")
            combined_ld_parts.extend([q, a])

        combined_ld = " ".join(combined_ld_parts)
        for token in (
            RAYCAST_STORE_URL,
            "whereisdw/raycast-ward",
            "npm run dev",
            "Audit AI Agents",
            "~/.local/bin/ward",
            "/opt/homebrew/bin/ward",
            "/usr/local/bin/ward",
            "ward audit --days <7|30|90> --json",
            "dropdown",
            "30 or 90 days",
            "last 7 days",
            "--days 30",
            "[masked]",
            "zero network calls",
            "zero telemetry",
            "~/.zshrc",
            "~/.config/mise/config.toml",
            "~/.local/state/ward/last-audit.json",
        ):
            with self.subTest(faq_token=token):
                self.assertIn(token, combined_ld)
                self.assertIn(token, faq_plain)
        self.assertLess(
            combined_ld.index(RAYCAST_STORE_URL),
            combined_ld.index("whereisdw/raycast-ward"),
            msg="FAQPage JSON-LD must list the official Raycast Store URL before whereisdw/raycast-ward",
        )
        self.assertLess(
            faq_plain.index(RAYCAST_STORE_URL),
            faq_plain.index("whereisdw/raycast-ward"),
            msg="Visible #faq must list the official Raycast Store URL before whereisdw/raycast-ward",
        )

        lower_all = (combined_ld + " " + faq_plain).lower()
        for forbidden in (
            "ward pro",
            "cargo install ward-audit",
            "whereisdw/homebrew-tap",
            "zero writes",
            "no writes",
            "azure",
            "how fast",
        ):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, lower_all)

    def test_raycast_extension_capability_and_binary_path_guard_table(self) -> None:
        def find_raycast_copy_violations(
            install_plain: str,
            install_cmds: list[str],
            cli_plain: str,
            faq_questions: list[str],
            faq_plain: str,
        ) -> list[str]:
            violations: list[str] = []
            if any("how fast" in q.lower() for q in faq_questions):
                violations.append("faq-asks-how-fast-without-benchmark")
            if re.search(
                r"launch the ward audit command to inspect recent sessions or run a delta check",
                install_plain,
                re.IGNORECASE,
            ):
                violations.append("install-claims-extension-runs-since-last")
            if re.search(
                r"copy an anonymous summary.*clipboard",
                install_plain,
                re.IGNORECASE,
            ):
                violations.append("install-claims-extension-copies-anonymous-summary")
            if (
                re.search(r"launch the ward(?:\s+audit)? command", install_plain, re.IGNORECASE)
                or "Audit AI Agents" not in install_plain
            ):
                violations.append("install-uses-wrong-raycast-command-name")
            if (
                re.search(r"launch the ward(?:\s+audit)? command", faq_plain, re.IGNORECASE)
                or "Audit AI Agents" not in faq_plain
            ):
                violations.append("faq-uses-wrong-raycast-command-name")
            if (
                "--share" in install_plain
                and "below" in install_plain.lower()
                and not any("ward audit --share" in cmd for cmd in install_cmds)
            ):
                violations.append("install-mentions-share-below-without-cmd-box")
            if (
                ("mise" in faq_plain or "cargo" in faq_plain)
                and "~/.local/bin/ward" not in faq_plain
            ):
                violations.append("faq-mentions-mise-or-cargo-without-local-bin-link")
            if (
                ("mise" in cli_plain or "cargo" in cli_plain)
                and "~/.local/bin/ward" not in cli_plain
            ):
                violations.append("cli-install-mentions-mise-or-cargo-without-local-bin-link")
            if not (
                "dropdown" in faq_plain.lower()
                and "30" in faq_plain
                and "90" in faq_plain
            ):
                violations.append("faq-missing-dropdown-30-90-window")
            return violations

        # 1) Verify the live page passes all guards
        install_html = _section_html(self.html, "raycast-install")
        install_plain = " ".join(
            html_lib.unescape(re.sub(r"<[^>]+>", "", install_html)).split()
        )
        install_cmds = [
            html_lib.unescape(re.sub(r"<[^>]+>", "", code)).strip()
            for code in re.findall(
                r'<div\s+class="cmd-box"><pre><code[^>]*>(.*?)</code></pre>',
                install_html,
                flags=re.DOTALL,
            )
        ]
        cli_plain = " ".join(
            html_lib.unescape(re.sub(r"<[^>]+>", "", _section_html(self.html, "cli-install"))).split()
        )
        faq_plain = " ".join(
            html_lib.unescape(re.sub(r"<[^>]+>", "", _section_html(self.html, "faq"))).split()
        )
        ld_blocks = [
            json.loads(block)
            for block in re.findall(
                r'<script\s+type="application/ld\+json">(.*?)</script>',
                self.html,
                flags=re.DOTALL,
            )
        ]
        faq_ld = [b for b in ld_blocks if b.get("@type") == "FAQPage"][0]
        faq_questions = [item.get("name", "") for item in faq_ld.get("mainEntity", [])]

        self.assertEqual(
            find_raycast_copy_violations(
                install_plain, install_cmds, cli_plain, faq_questions, faq_plain
            ),
            [],
            "Live Raycast guide violated extension capability or binary path guards",
        )

        # 2) Table-driven detector verification across 10 synthetic cases (9 failure modes + 1 valid)
        valid_install = (
            'Open Raycast and launch the "Audit AI Agents" command. '
            "The extension runs ward audit --days <7|30|90> --json, defaulting to the last 7 days "
            "with a dropdown to switch to 30 or 90 days. For --since-last or --share, run the commands below."
        )
        valid_cmds = ["ward audit", "ward audit --days 30", "ward audit --since-last", "ward audit --share"]
        valid_cli = (
            "Install via curl (~/.local/bin/ward), Homebrew, or symlink mise/cargo to ~/.local/bin/ward."
        )
        valid_qs = [
            "How do I set up the ward Raycast extension on macOS?",
            "What time window does the Raycast extension scan, and how does it handle large log directories?",
        ]
        valid_faq = (
            'Symlink mise or cargo binaries to ~/.local/bin/ward and launch the "Audit AI Agents" command. '
            "The extension uses a dropdown for 7, 30, or 90 days."
        )

        cases = [
            (
                "faq_asks_how_fast_without_benchmark",
                valid_install,
                valid_cmds,
                valid_cli,
                ["What time window does it scan, and how fast is it on large log directories?"],
                valid_faq,
                "faq-asks-how-fast-without-benchmark",
            ),
            (
                "install_claims_extension_runs_since_last",
                "Open Raycast and launch the ward audit command to inspect recent sessions or run a delta check (ward audit --since-last).",
                valid_cmds,
                valid_cli,
                valid_qs,
                valid_faq,
                "install-claims-extension-runs-since-last",
            ),
            (
                "install_claims_extension_copies_anonymous_summary",
                "You can also copy an anonymous summary straight to your clipboard.",
                valid_cmds,
                valid_cli,
                valid_qs,
                valid_faq,
                "install-claims-extension-copies-anonymous-summary",
            ),
            (
                "install_uses_wrong_raycast_command_name",
                "Open Raycast and launch the ward audit command to inspect recent sessions.",
                valid_cmds,
                valid_cli,
                valid_qs,
                valid_faq,
                "install-uses-wrong-raycast-command-name",
            ),
            (
                "faq_uses_wrong_raycast_command_name",
                valid_install,
                valid_cmds,
                valid_cli,
                valid_qs,
                "Symlink mise to ~/.local/bin/ward and launch the ward command. Uses a dropdown for 7, 30, or 90 days.",
                "faq-uses-wrong-raycast-command-name",
            ),
            (
                "install_mentions_share_below_without_cmd_box",
                valid_install,
                ["ward audit", "ward audit --days 30", "ward audit --since-last"],
                valid_cli,
                valid_qs,
                valid_faq,
                "install-mentions-share-below-without-cmd-box",
            ),
            (
                "faq_lists_mise_cargo_without_local_bin_link",
                valid_install,
                valid_cmds,
                valid_cli,
                valid_qs,
                'Install with mise use -g or cargo install --git and launch "Audit AI Agents". Uses a dropdown for 7, 30, or 90 days.',
                "faq-mentions-mise-or-cargo-without-local-bin-link",
            ),
            (
                "cli_install_lists_mise_cargo_without_local_bin_link",
                valid_install,
                valid_cmds,
                "Install via mise use -g or cargo install --git.",
                valid_qs,
                valid_faq,
                "cli-install-mentions-mise-or-cargo-without-local-bin-link",
            ),
            (
                "faq_missing_dropdown_30_90_window",
                valid_install,
                valid_cmds,
                valid_cli,
                valid_qs,
                'Symlink mise to ~/.local/bin/ward and launch "Audit AI Agents". Pass --days 30 or --since-last.',
                "faq-missing-dropdown-30-90-window",
            ),
            (
                "valid_truthful_copy_passes",
                valid_install,
                valid_cmds,
                valid_cli,
                valid_qs,
                valid_faq,
                None,
            ),
        ]
        for label, inst, cmds, cli, qs, faq, expected_violation in cases:
            with self.subTest(case=label):
                hits = find_raycast_copy_violations(inst, cmds, cli, qs, faq)
                if expected_violation is None:
                    self.assertEqual(hits, [])
                else:
                    self.assertIn(expected_violation, hits)

    def test_lidnight_pro_l2_note_and_ward_pro_guard(self) -> None:
        raw_html = RAYCAST_GUIDE.read_text(encoding="utf-8")
        self.assertIsNone(
            re.search(r"\bward[\s-]+pro\b", raw_html, flags=re.IGNORECASE),
            msg="forbidden unreleased 'ward Pro' wording present (ward-0088)",
        )
        article_match = re.search(
            r"<article\b[^>]*>(.*?)</article>", raw_html, flags=re.DOTALL | re.IGNORECASE
        )
        self.assertIsNotNone(article_match, msg="missing <article> element")
        assert article_match is not None
        article_html = article_match.group(1)

        faq_match = re.search(
            r'<section\b[^>]*\bid=["\']faq["\']', article_html, flags=re.IGNORECASE
        )
        self.assertIsNotNone(faq_match, msg="missing #faq section inside <article>")
        assert faq_match is not None
        before_faq = article_html[: faq_match.start()]

        lidnight_url = "https" + "://lidnight.app/en/buy/?from=ward-audit"
        anchor_re = re.compile(
            rf'<a\s+href="{re.escape(lidnight_url)}"[^>]*>Lidnight Pro</a>'
        )
        matching_paragraphs = [
            p
            for p in re.findall(r"<p\b[^>]*>.*?</p>", before_faq, flags=re.DOTALL | re.IGNORECASE)
            if anchor_re.search(p)
        ]
        self.assertEqual(
            len(matching_paragraphs),
            1,
            msg="expected 1 <p> with Lidnight Pro L2 link inside <article> before #faq",
        )
        note_html = matching_paragraphs[0]
        note_plain = re.sub(
            r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", "", note_html))
        ).strip()
        for token in (
            "free (MIT)",
            "separate Mac app",
            "one-time purchase",
            "lid closed",
        ):
            with self.subTest(l2_token=token):
                self.assertIn(token.lower(), note_plain.lower())
        self.assertIn(
            'ward audit <span class="flag">--since-last</span>',
            note_html,
            msg="--since-last inside Lidnight Pro note must use <span class=\"flag\">",
        )

    def test_guided_setup_view_first_run_guidance_table(self) -> None:
        def find_guided_setup_view_violations(
            install_plain: str,
            faq_ld_answer: str,
            faq_plain: str,
        ) -> list[str]:
            violations: list[str] = []
            surfaces = (
                ("install", install_plain),
                ("faq-ld", faq_ld_answer),
                ("faq", faq_plain),
            )
            for name, text in surfaces:
                lower = text.lower()
                if "guided setup view" not in lower:
                    violations.append(f"{name}-missing-guided-setup-view")
                if "enoent" not in lower:
                    violations.append(f"{name}-missing-enoent")
                if not re.search(
                    r"copyable\s+homebrew\b[^.]*\bcargo\b", lower
                ):
                    violations.append(f"{name}-missing-copyable-brew-cargo")
                if re.search(
                    r"(?:guided setup view|copyable)[^.]*\bcurl\b", lower
                ):
                    violations.append(f"{name}-false-copyable-curl")
                if "re-check" not in lower:
                    violations.append(f"{name}-missing-recheck")
            if faq_ld_answer not in faq_plain:
                violations.append("faq-ld-not-in-visible-faq")
            return violations

        # 1) Verify the live page documents the first-run guided setup view consistently
        install_plain = " ".join(
            html_lib.unescape(
                re.sub(r"<[^>]+>", "", _section_html(self.html, "raycast-install"))
            ).split()
        )
        faq_plain = " ".join(
            html_lib.unescape(
                re.sub(r"<[^>]+>", "", _section_html(self.html, "faq"))
            ).split()
        )
        ld_blocks = [
            json.loads(block)
            for block in re.findall(
                r'<script\s+type="application/ld\+json">(.*?)</script>',
                self.html,
                flags=re.DOTALL,
            )
        ]
        faq_ld = [b for b in ld_blocks if b.get("@type") == "FAQPage"][0]
        setup_answers = [
            item.get("acceptedAnswer", {}).get("text", "")
            for item in faq_ld.get("mainEntity", [])
            if "set up" in item.get("name", "").lower()
        ]
        self.assertEqual(
            len(setup_answers),
            1,
            msg="expected exactly 1 setup question in FAQPage JSON-LD",
        )
        setup_ld_answer = setup_answers[0]

        self.assertEqual(
            find_guided_setup_view_violations(install_plain, setup_ld_answer, faq_plain),
            [],
            msg="Live Raycast guide missing consistent first-run guided setup view guidance",
        )

        # 2) Table-driven verification that removing any guided setup view detail
        #    or claiming a nonexistent copyable curl command fails across all surfaces
        faq_prefix = (
            "Install via /opt/homebrew/bin/ward, the curl installer, or cargo install --git. "
        )
        valid_sentence = (
            "If the ward CLI is missing when you first run it, the extension opens a "
            "guided setup view instead of a raw ENOENT error, with copyable Homebrew "
            "(Apple Silicon) and Cargo (Intel Mac) install commands and a re-check "
            "action once installed."
        )
        valid_faq = faq_prefix + valid_sentence
        cases = [
            (
                "valid_all_surfaces_pass",
                valid_sentence,
                valid_faq,
                valid_faq,
                None,
            ),
            (
                "install_missing_guided_setup_view",
                valid_sentence.replace("guided setup view", "screen"),
                valid_faq,
                valid_faq,
                "install-missing-guided-setup-view",
            ),
            (
                "install_missing_enoent",
                valid_sentence.replace("ENOENT", "spawn"),
                valid_faq,
                valid_faq,
                "install-missing-enoent",
            ),
            (
                "install_missing_copyable_brew_cargo",
                valid_sentence.replace(
                    "copyable Homebrew (Apple Silicon) and Cargo (Intel Mac)",
                    "install",
                ),
                valid_faq,
                valid_faq,
                "install-missing-copyable-brew-cargo",
            ),
            (
                "install_false_copyable_curl",
                valid_sentence.replace(
                    "Homebrew (Apple Silicon) and Cargo (Intel Mac)",
                    "Homebrew and curl",
                ),
                valid_faq,
                valid_faq,
                "install-false-copyable-curl",
            ),
            (
                "faq_ld_false_copyable_curl",
                valid_sentence,
                valid_faq.replace(
                    "Homebrew (Apple Silicon) and Cargo (Intel Mac)",
                    "Homebrew and curl",
                ),
                valid_faq,
                "faq-ld-false-copyable-curl",
            ),
            (
                "faq_false_copyable_curl_alongside_cargo",
                valid_sentence,
                valid_faq,
                valid_faq.replace(
                    "Cargo (Intel Mac)",
                    "Cargo (Intel Mac), and curl",
                ),
                "faq-false-copyable-curl",
            ),
            (
                "faq_ld_missing_cargo_in_setup_sentence_despite_prefix_cargo",
                valid_sentence,
                valid_faq.replace(" and Cargo (Intel Mac)", ""),
                valid_faq,
                "faq-ld-missing-copyable-brew-cargo",
            ),
            (
                "install_missing_recheck",
                valid_sentence.replace("re-check", "retry"),
                valid_faq,
                valid_faq,
                "install-missing-recheck",
            ),
            (
                "faq_ld_missing_guided_setup_view",
                valid_sentence,
                valid_faq.replace("guided setup view", "prompt"),
                valid_faq,
                "faq-ld-missing-guided-setup-view",
            ),
            (
                "faq_missing_recheck",
                valid_sentence,
                valid_faq,
                valid_faq.replace("re-check", "reload"),
                "faq-missing-recheck",
            ),
            (
                "faq_ld_visible_mismatch",
                valid_sentence,
                valid_faq + " Extra.",
                valid_faq,
                "faq-ld-not-in-visible-faq",
            ),
        ]
        for label, inst, ld_ans, faq_vis, expected in cases:
            with self.subTest(case=label):
                hits = find_guided_setup_view_violations(inst, ld_ans, faq_vis)
                if expected is None:
                    self.assertEqual(hits, [])
                else:
                    self.assertIn(expected, hits)


    def test_v0_1_75_lidnight_tip_auto_hide_and_tty_opt_out(self) -> None:
        for rust_symbol in (
            "--no-promo",
            "WARD_NO_PROMO",
            "WARD_NO_TIPS",
            "stdout_is_tty",
            "is_ci_env_with",
            "maybe_lidnight_tip_with",
            "tip_disabled_by_opt_out",
            "emit_lidnight_tip_if_eligible",
            "GITHUB_ACTIONS",
        ):
            with self.subTest(main_rs_symbol=rust_symbol):
                self.assertIn(rust_symbol, self.main_rs)

        def find_lidnight_tip_v0175_violations(text: str) -> list[str]:
            violations: list[str] = []
            for required in (
                "v0.1.75",
                "--no-promo",
                "WARD_NO_PROMO=1",
                "WARD_NO_TIPS=1",
                "non-TTY",
                "piped",
                "--json",
                "--share",
                "CI",
                "automatically hidden",
                "one-time purchase",
            ):
                if required not in text:
                    violations.append(f"missing:{required}")
            lower = text.lower()
            if "raycast" not in lower or "json" not in lower:
                violations.append("missing:raycast-json-context")
            for expiring in ("half price", "half-price", "50%", "jan 16, 2027"):
                if expiring in lower:
                    violations.append(f"expiring:{expiring}")
            return violations

        body_sec = _section_html(self.html, "what-raycast-audits")
        body_plain = " ".join(html_lib.unescape(re.sub(r"<[^>]+>", "", body_sec)).split())
        faq_sec = _section_html(self.html, "faq")
        faq_plain = " ".join(html_lib.unescape(re.sub(r"<[^>]+>", "", faq_sec)).split())
        ld_blocks = [
            json.loads(block)
            for block in re.findall(
                r'<script\s+type="application/ld\+json">(.*?)</script>',
                self.html,
                flags=re.DOTALL,
            )
        ]
        faq_ld = next(b for b in ld_blocks if b.get("@type") == "FAQPage")
        faq_ld_text = " ".join(
            e.get("acceptedAnswer", {}).get("text", "") for e in faq_ld.get("mainEntity", [])
        )

        for surface_name, text in (
            ("#what-raycast-audits", body_plain),
            ("#faq", faq_plain),
            ("FAQPage JSON-LD", faq_ld_text),
        ):
            with self.subTest(surface=surface_name):
                self.assertEqual(
                    find_lidnight_tip_v0175_violations(text),
                    [],
                    msg=f"{surface_name} failed v0.1.75 Lidnight tip auto-hide and TTY opt-out contract",
                )

        for expiring in ("half price", "half-price", "50%", "jan 16, 2027"):
            with self.subTest(page_expiring=expiring):
                self.assertNotIn(
                    expiring,
                    self.plain.lower(),
                    msg=f"static guide must not include expiring promo wording: {expiring!r}",
                )

        valid_sample = (
            "In v0.1.75+, the read-only Lidnight Pro (one-time purchase) tip line is automatically hidden "
            "for non-TTY execution (including Raycast's JSON invocation), piped or redirected stdout, "
            "--json, --share, and CI environments so Raycast JSON parsing stays clean; in interactive TTY "
            "runs, pass --no-promo or set WARD_NO_PROMO=1 or WARD_NO_TIPS=1 to hide it."
        )
        for label, sample, expected in (
            ("valid", valid_sample, []),
            ("missing_v0175", valid_sample.replace("v0.1.75+", "v0.1.74+"), ["missing:v0.1.75"]),
            ("missing_no_promo", valid_sample.replace("--no-promo", ""), ["missing:--no-promo"]),
            ("missing_ward_no_promo", valid_sample.replace("WARD_NO_PROMO=1", ""), ["missing:WARD_NO_PROMO=1"]),
            ("missing_ward_no_tips", valid_sample.replace("WARD_NO_TIPS=1", ""), ["missing:WARD_NO_TIPS=1"]),
            ("missing_non_tty", valid_sample.replace("non-TTY", "background"), ["missing:non-TTY"]),
            ("missing_piped", valid_sample.replace("piped", "redirected"), ["missing:piped"]),
            ("missing_json", valid_sample.replace("--json", "--text"), ["missing:--json"]),
            ("missing_share", valid_sample.replace("--share", "--summary"), ["missing:--share"]),
            ("missing_ci", valid_sample.replace("CI", "automation"), ["missing:CI"]),
            ("missing_one_time_purchase", valid_sample.replace("one-time purchase", "paid app"), ["missing:one-time purchase"]),
            (
                "expiring_half_price",
                valid_sample + " Half price until Jan 16, 2027 (50% off).",
                ["expiring:half price", "expiring:50%", "expiring:jan 16, 2027"],
            ),
        ):
            with self.subTest(lidnight_tip_case=label):
                self.assertEqual(find_lidnight_tip_v0175_violations(sample), expected)


if __name__ == "__main__":
    unittest.main(verbosity=2)
