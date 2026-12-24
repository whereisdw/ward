#!/usr/bin/env python3
"""Offline tests verifying README.md FAQ is synced with docs/index.html and docs/llms.txt."""
import json
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
README_MD = ROOT / "README.md"
LANDING_HTML = ROOT / "docs" / "index.html"
LLMS_TXT = ROOT / "docs" / "llms.txt"
OG_CARD_PNG = ROOT / "docs" / "og-card.png"
SCHEME = "https" + "://"
REPO_URL = f"{SCHEME}github.com/whereisdw/ward"
CRATES_URL = f"{SCHEME}crates.io/crates/ward-audit"
ONE_LINE_INSTALL = f"curl -fsSL {REPO_URL}/releases/latest/download/install.sh | sh"
BREW_INSTALL = "brew install whereisdw/ward/ward"
CARGO_GIT_INSTALL = f"cargo install --git {REPO_URL}"


def _extract_markdown_section(text: str, heading: str) -> str:
    pattern = rf"^## {re.escape(heading)}\s*\n(.*?)(?=^## |\Z)"
    m = re.search(pattern, text, flags=re.MULTILINE | re.DOTALL)
    return m.group(1).strip() if m else ""


def _parse_markdown_faq(section: str) -> dict[str, str]:
    pairs: dict[str, str] = {}
    chunks = re.split(r"^### ", section, flags=re.MULTILINE)
    for chunk in chunks[1:]:
        lines = chunk.strip().splitlines()
        if not lines:
            continue
        question = lines[0].strip()
        answer = " ".join(line.strip() for line in lines[1:] if line.strip())
        pairs[question] = answer
    return pairs


def _normalize_text(text: str) -> str:
    return " ".join(text.replace("`", "").split())


class ReadmeSyncTests(unittest.TestCase):
    def test_readme_faq_synced_with_landing_and_llms_txt(self) -> None:
        for path in (README_MD, LANDING_HTML, LLMS_TXT):
            self.assertTrue(path.is_file(), msg=f"missing file: {path}")

        readme = README_MD.read_text(encoding="utf-8")
        html = LANDING_HTML.read_text(encoding="utf-8")
        llms = LLMS_TXT.read_text(encoding="utf-8")

        readme_faq_sec = _extract_markdown_section(readme, "FAQ")
        llms_faq_sec = _extract_markdown_section(llms, "FAQ")
        self.assertTrue(readme_faq_sec, msg="README.md missing ## FAQ section")
        self.assertTrue(llms_faq_sec, msg="docs/llms.txt missing ## FAQ section")

        readme_faq = _parse_markdown_faq(readme_faq_sec)
        llms_faq = _parse_markdown_faq(llms_faq_sec)

        blocks = re.findall(
            r'<script\s+type=["\']application/ld\+json["\']\s*>(.*?)</script>',
            html,
            flags=re.DOTALL | re.IGNORECASE,
        )
        faq_blocks = [d for d in (json.loads(b) for b in blocks) if isinstance(d, dict) and d.get("@type") == "FAQPage"]
        self.assertEqual(len(faq_blocks), 1, msg="expected exactly 1 FAQPage JSON-LD block in docs/index.html")
        entities = faq_blocks[0].get("mainEntity", [])
        self.assertEqual(len(entities), 3, msg="expected 3 FAQ entries in docs/index.html")
        self.assertEqual(len(readme_faq), 3, msg=f"expected 3 FAQ entries in README.md, found {len(readme_faq)}")

        for entry in entities:
            question = entry["name"]
            expected_answer = _normalize_text(entry["acceptedAnswer"]["text"])
            self.assertIn(question, readme_faq, msg=f"README.md ## FAQ missing question: {question!r}")
            self.assertIn(question, llms_faq, msg=f"docs/llms.txt ## FAQ missing question: {question!r}")
            self.assertEqual(
                _normalize_text(readme_faq[question]),
                expected_answer,
                msg=f"README.md FAQ answer drifted from docs/index.html for {question!r}",
            )
            self.assertEqual(
                _normalize_text(readme_faq[question]),
                _normalize_text(llms_faq[question]),
                msg=f"README.md FAQ answer drifted from docs/llms.txt for {question!r}",
            )

        for expected in (
            "read-only",
            "~/.zshrc",
            "zero network calls",
            "zero telemetry",
            "[masked]",
            "~/.local/state/ward/last-audit.json",
            "Claude Code",
            "Codex",
            "~/.claude/projects/**/*.jsonl",
            "~/.claude/history.jsonl",
            "~/.codex/sessions/**/*.jsonl",
            "~/.codex/history.jsonl",
            "~/.codex/rules/default.rules",
            "Apple Silicon macOS",
            "Intel Mac",
            "Linux",
            ONE_LINE_INSTALL,
            BREW_INSTALL,
            CARGO_GIT_INSTALL,
        ):
            self.assertIn(expected, readme_faq_sec, msg=f"README.md ## FAQ missing {expected!r}")

        for forbidden in ("cargo install ward-audit", "whereisdw/homebrew-tap", "sk-ant-", "AKIA", "ghp_"):
            self.assertNotIn(forbidden, readme, msg=f"README.md contains forbidden string: {forbidden!r}")

    def test_readme_top_has_visual_preview_and_crates_io_link(self) -> None:
        self.assertTrue(README_MD.is_file(), msg=f"missing README: {README_MD}")
        self.assertTrue(OG_CARD_PNG.is_file(), msg=f"missing preview image: {OG_CARD_PNG}")

        readme = README_MD.read_text(encoding="utf-8")
        top = "\n".join(readme.splitlines()[:15])

        self.assertRegex(
            top,
            r"!\[[^\]]+\]\(docs/og-card\.png\)",
            msg="README.md top must embed docs/og-card.png visual preview",
        )
        self.assertIn(f"({CRATES_URL})", top, msg=f"README.md top missing crates.io link: {CRATES_URL}")
        self.assertIn(CARGO_GIT_INSTALL, readme, msg=f"README.md missing {CARGO_GIT_INSTALL!r}")
        self.assertNotIn(
            "cargo install ward-audit",
            readme,
            msg="ward-0084: README.md must keep cargo install --git, not cargo install ward-audit",
        )

    def test_chained_shell_parsing_and_static_scope_synced_across_docs(self) -> None:
        for path in (README_MD, LLMS_TXT, LANDING_HTML):
            self.assertTrue(path.is_file(), msg=f"missing file: {path}")

        readme = README_MD.read_text(encoding="utf-8")
        llms = LLMS_TXT.read_text(encoding="utf-8")
        html = LANDING_HTML.read_text(encoding="utf-8")

        md_expected = (
            "&&",
            "||",
            ";",
            "|",
            "bash -c",
            "redirections",
            "`>`",
            "`>>`",
            "`<`",
            "Static log analysis",
            "without executing",
            "external scripts",
            "eval",
        )
        for label, content in (("README.md", readme), ("docs/llms.txt", llms)):
            for token in md_expected:
                self.assertIn(token, content, msg=f"{label} missing chained-command / static-scope detail: {token!r}")

        for token in (
            "&amp;&amp;",
            "||",
            ";",
            "|",
            "bash -c",
            "redirections",
            "&gt;",
            "&gt;&gt;",
            "&lt;",
            "Static log analysis",
            "without executing",
            "external scripts",
            "eval",
        ):
            self.assertIn(token, html, msg=f"docs/index.html missing chained-command / static-scope detail: {token!r}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
