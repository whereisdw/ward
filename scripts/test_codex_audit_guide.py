#!/usr/bin/env python3
"""Offline regression gate for docs/codex-audit/index.html.

Verifies that the OpenAI Codex CLI Session Log Audit SEO guide stays aligned with
ward's 4 install paths (curl, Homebrew, mise via aqua-registry v4.611.0+, Cargo),
7-day default scan window with --days 30 hint, and truthful local write disclosures
(~/.zshrc, ~/.config/mise/config.toml, ~/.local/state/ward/last-audit.json).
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

from test_default_window_docs import _find_line_violations
from test_truthful_write_claims import FORBIDDEN_WRITE_PATTERNS, _plain_text

ROOT = SCRIPTS_DIR.parent
CODEX_GUIDE = ROOT / "docs" / "codex-audit" / "index.html"
README_MD = ROOT / "README.md"

ONE_LINE_INSTALL = "curl -fsSL https://github.com/whereisdw/ward/releases/latest/download/install.sh | sh"
BREW_INSTALL = "brew install whereisdw/ward/ward"
MISE_INSTALL = "mise use -g aqua:whereisdw/ward"
CARGO_GIT_INSTALL = "cargo install --git https://github.com/whereisdw/ward"
SCHEME = "https" + "://"
RAYCAST_STORE_URL = f"{SCHEME}raycast.com/dawon_lee/ward-audit"


def _section_html(html: str, section_id: str) -> str:
    m = re.search(
        rf'<section\b[^>]*\bid="{re.escape(section_id)}"[^>]*>(.*?)</section>',
        html,
        flags=re.DOTALL,
    )
    if m is None:
        raise AssertionError(f"missing <section id={section_id!r}> in {CODEX_GUIDE.relative_to(ROOT)}")
    return m.group(1)


class CodexAuditGuideTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = re.sub(r'<span class="flag">([^<]*)</span>', r"\1", CODEX_GUIDE.read_text(encoding="utf-8"))
        cls.plain = _plain_text(CODEX_GUIDE)
        cls.readme = README_MD.read_text(encoding="utf-8")

    def test_four_install_paths_and_mise_details(self) -> None:
        section = _section_html(self.html, "install-and-daily")
        for token in (
            ONE_LINE_INSTALL,
            BREW_INSTALL,
            MISE_INSTALL,
            CARGO_GIT_INSTALL,
            f'href="{RAYCAST_STORE_URL}"',
            "Raycast Store",
            "1-click install",
            "Audit AI Agents",
            'href="../raycast-ai-agent-audit/"',
            "mise 2026.12.18",
            "aqua-registry v4.611.0",
            "Apple Silicon macOS",
            "~/.config/mise/config.toml",
            "Intel Mac",
            "Linux",
        ):
            with self.subTest(token=token):
                self.assertIn(token, section)

        # Heading should reflect mise alongside Apple Silicon, Homebrew, Intel Mac, Linux
        h2_match = re.search(r"<h2>(.*?)</h2>", section, flags=re.DOTALL)
        self.assertIsNotNone(h2_match, msg="missing <h2> in #install-and-daily")
        assert h2_match is not None
        for heading_token in ("Apple Silicon", "Homebrew", "mise", "Intel Mac", "Linux"):
            with self.subTest(heading_token=heading_token):
                self.assertIn(heading_token, h2_match.group(1))

        # Align with README.md mise command
        self.assertIn(MISE_INSTALL, self.readme)

    def test_seven_day_default_and_days_30_hint(self) -> None:
        log_paths = _section_html(self.html, "log-paths")
        install_daily = _section_html(self.html, "install-and-daily")

        for token in ("7-day default", "--days 30"):
            with self.subTest(section="log-paths", token=token):
                self.assertIn(token, log_paths)

        for token in (
            "7-day default",
            "last 7 days by default",
            "ward audit --days 30",
            "--days 7",
            "ward audit --since-last",
        ):
            with self.subTest(section="install-and-daily", token=token):
                self.assertIn(token, install_daily)

        # Must not contain stale 30-day default claims or redundant --days 7 comments
        violations: list[str] = []
        for lineno, line in enumerate(self.html.splitlines(), 1):
            for label in _find_line_violations(line):
                violations.append(f"docs/codex-audit/index.html:{lineno} ({label}): {line.strip()}")
        self.assertEqual(violations, [], msg="Default window doc violations:\n" + "\n".join(violations))

    def test_truthful_local_write_disclosures(self) -> None:
        for pattern, reason in FORBIDDEN_WRITE_PATTERNS:
            with self.subTest(reason=reason):
                m = pattern.search(self.plain)
                if m is not None:
                    self.fail(
                        f"all-0010 violation in {CODEX_GUIDE.relative_to(ROOT)}: "
                        f"{reason} (matched {m.group(0)!r})"
                    )

        log_paths = _section_html(self.html, "log-paths")
        note_match = re.search(r'<p\s+class="note">(.*?)</p>', log_paths, flags=re.DOTALL)
        self.assertIsNotNone(note_match, msg="missing .note read-only guarantee in #log-paths")
        assert note_match is not None
        note_html = note_match.group(1)

        for token in (
            "zero network calls",
            "zero telemetry",
            "~/.zshrc",
            "~/.config/mise/config.toml",
            "mise use -g",
            "~/.local/state/ward/last-audit.json",
            "ward audit --since-last",
        ):
            with self.subTest(disclosed_write=token):
                self.assertIn(token, note_html)

    def test_meta_and_json_ld_reflect_mise_and_seven_day_default(self) -> None:
        meta_desc = re.search(r'<meta\s+name="description"\s+content="([^"]+)"', self.html)
        self.assertIsNotNone(meta_desc, msg="missing meta description")
        assert meta_desc is not None
        for token in ("mise", "7-day default"):
            with self.subTest(surface="meta-description", token=token):
                self.assertIn(token, meta_desc.group(1))

        blocks = re.findall(
            r'<script\s+type=["\']application/ld\+json["\']\s*>(.*?)</script>',
            self.html,
            flags=re.DOTALL | re.IGNORECASE,
        )
        parsed = [json.loads(b) for b in blocks]
        articles = [d for d in parsed if isinstance(d, dict) and d.get("@type") == "TechArticle"]
        self.assertEqual(len(articles), 1, msg="expected 1 TechArticle JSON-LD block")
        article_desc = articles[0].get("description", "")
        for token in ("mise", "7-day default"):
            with self.subTest(surface="json-ld-description", token=token):
                self.assertIn(token, article_desc)

    def test_faq_page_json_ld_and_visible_faq_section(self) -> None:
        blocks = re.findall(
            r'<script\s+type=["\']application/ld\+json["\']\s*>(.*?)</script>',
            self.html,
            flags=re.DOTALL | re.IGNORECASE,
        )
        parsed = [json.loads(b) for b in blocks]
        faq_blocks = [d for d in parsed if isinstance(d, dict) and d.get("@type") == "FAQPage"]
        self.assertEqual(len(faq_blocks), 1, msg="expected exactly 1 FAQPage JSON-LD block")
        faq_ld = faq_blocks[0]
        self.assertEqual(faq_ld.get("@context"), "https://schema.org")

        entities = faq_ld.get("mainEntity", [])
        self.assertIsInstance(entities, list)
        self.assertGreaterEqual(len(entities), 3, msg="expected at least 3 FAQPage Question entries")

        faq_html = _section_html(self.html, "faq")
        self.assertLess(
            self.html.index('<section id="faq">'),
            self.html.index("<footer>"),
            msg="<section id=\"faq\"> must appear before <footer>",
        )
        faq_plain = re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", "", faq_html))).strip()

        ld_texts: list[str] = []
        for entry in entities:
            self.assertEqual(entry.get("@type"), "Question")
            q_name = re.sub(r"\s+", " ", entry.get("name", "")).strip()
            ans = entry.get("acceptedAnswer", {})
            self.assertEqual(ans.get("@type"), "Answer")
            a_text = re.sub(r"\s+", " ", ans.get("text", "")).strip()
            self.assertTrue(q_name, msg="FAQPage question must not be empty")
            self.assertTrue(a_text, msg="FAQPage answer must not be empty")
            self.assertIn(q_name, faq_plain, msg=f"FAQPage question missing from #faq: {q_name!r}")
            self.assertIn(a_text, faq_plain, msg=f"FAQPage answer missing from #faq: {a_text!r}")
            ld_texts.append(f"{q_name} {a_text}")

        combined_ld = " ".join(ld_texts)
        for surface_name, text in (("FAQPage JSON-LD", combined_ld), ("#faq", faq_plain)):
            for token in (
                "~/.codex/sessions/**/*.jsonl",
                "~/.codex/rules/default.rules",
                "last 7 days",
                "--days 30",
                "--since-last",
                "[masked]",
                "zero network calls",
                "zero telemetry",
                "~/.zshrc",
                "~/.config/mise/config.toml",
                "~/.local/state/ward/last-audit.json",
            ):
                with self.subTest(surface=surface_name, token=token):
                    self.assertIn(token, text)
            for forbidden in ("ward Pro", "cargo install ward-audit", "whereisdw/homebrew-tap", "zero writes", "no writes"):
                with self.subTest(surface=surface_name, forbidden=forbidden):
                    self.assertNotIn(forbidden.lower(), text.lower())


    def test_codex_plugin_manifest_guidance_in_install_section(self) -> None:
        manifest_path = ROOT / ".codex-plugin" / "plugin.json"
        self.assertTrue(manifest_path.is_file(), msg=f"missing {manifest_path}")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(manifest.get("name"), "ward-audit")
        self.assertEqual(manifest.get("skills"), "./skills/")
        self.assertEqual(manifest.get("interface", {}).get("capabilities"), ["Read"])

        section = _section_html(self.html, "install-and-daily")
        section_plain = re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", "", section))).strip()
        for token in (
            ".codex-plugin/plugin.json",
            "ward-audit",
            "./skills/",
            'capabilities: ["Read"]',
            "after installing the local ward CLI",
            "read-only",
            "zero network calls",
            "zero telemetry",
            "[masked]",
        ):
            with self.subTest(token=token):
                self.assertIn(token, section_plain)

        codex_para_match = re.search(
            r"<p><strong>Codex plugin manifest.*?</strong>(.*?)</p>",
            section,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(codex_para_match, msg="missing Codex plugin manifest paragraph in #install-and-daily")
        assert codex_para_match is not None
        codex_para_plain = re.sub(
            r"\s+",
            " ",
            html_lib.unescape(re.sub(r"<[^>]+>", "", codex_para_match.group(0))),
        ).strip()
        for forbidden in (
            "Write",
            "ward Pro",
            "no writes",
            "zero writes",
            "cargo install ward-audit",
            "whereisdw/homebrew-tap",
            "sk-ant-",
            "AKIA",
            "ghp_",
        ):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden.lower(), codex_para_plain.lower())


if __name__ == "__main__":
    unittest.main(verbosity=2)
