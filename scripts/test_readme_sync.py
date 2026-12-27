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
LLMS_FULL_TXT = ROOT / "docs" / "llms-full.txt"
OG_CARD_PNG = ROOT / "docs" / "og-card.png"
SCHEME = "https" + "://"
REPO_URL = f"{SCHEME}github.com/whereisdw/ward"
CRATES_URL = f"{SCHEME}crates.io/crates/ward-audit"
ONE_LINE_INSTALL = f"curl -fsSL {REPO_URL}/releases/latest/download/install.sh | sh"
BREW_INSTALL = "brew install whereisdw/ward/ward"
MISE_INSTALL = "mise use -g aqua:whereisdw/ward"
MISE_MIN_VERSION = "mise 2026.12.18 or newer"
MISE_GLOBAL_CONFIG = "~/.config/mise/config.toml"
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
        html = re.sub(r'<span class="flag">([^<]*)</span>', r"\1", LANDING_HTML.read_text(encoding="utf-8"))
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

        install_q = "How do I install ward on Apple Silicon macOS vs. Intel Mac or Linux?"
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
            if question == install_q:
                llms_ans = _normalize_text(llms_faq[question])
                for token in (
                    "Apple Silicon macOS",
                    BREW_INSTALL,
                    "ward audit",
                    ONE_LINE_INSTALL,
                    MISE_INSTALL,
                    MISE_MIN_VERSION,
                    "Intel Mac",
                    "Linux",
                    CARGO_GIT_INSTALL,
                ):
                    self.assertIn(token, llms_ans, msg=f"docs/llms.txt install FAQ missing {token!r}")
                self.assertLess(
                    llms_ans.index(BREW_INSTALL),
                    llms_ans.index(ONE_LINE_INSTALL),
                    msg="docs/llms.txt install FAQ must place brew before curl",
                )
            else:
                self.assertEqual(
                    _normalize_text(readme_faq[question]),
                    _normalize_text(llms_faq[question]),
                    msg=f"README.md FAQ answer drifted from docs/llms.txt for {question!r}",
                )

        for expected in (
            "read-only",
            "~/.zshrc",
            MISE_GLOBAL_CONFIG,
            "zero network calls",
            "zero telemetry",
            "[masked]",
            "~/.local/state/ward/last-audit.json",
            "Claude Code",
            "Codex",
            "~/.claude/projects/**/*.jsonl",
            "~/.codex/sessions/**/*.jsonl",
            "Apple Silicon macOS",
            "Intel Mac",
            "Linux",
            ONE_LINE_INSTALL,
            BREW_INSTALL,
            MISE_INSTALL,
            MISE_MIN_VERSION,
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
        html = re.sub(r'<span class="flag">([^<]*)</span>', r"\1", LANDING_HTML.read_text(encoding="utf-8"))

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

    def test_mise_install_synced_across_readme_landing_and_llms(self) -> None:
        for path in (README_MD, LANDING_HTML, LLMS_TXT, LLMS_FULL_TXT):
            self.assertTrue(path.is_file(), msg=f"missing file: {path}")

        readme = README_MD.read_text(encoding="utf-8")
        html = re.sub(r'<span class="flag">([^<]*)</span>', r"\1", LANDING_HTML.read_text(encoding="utf-8"))
        llms = LLMS_TXT.read_text(encoding="utf-8")
        llms_full = LLMS_FULL_TXT.read_text(encoding="utf-8")

        # 1. README.md: mise line appears below the curl block and does not repeat Apple Silicon macOS
        readme_install = _extract_markdown_section(readme, "Install (Apple Silicon macOS)")
        self.assertTrue(readme_install, msg="README.md missing ## Install (Apple Silicon macOS) section")
        self.assertIn(ONE_LINE_INSTALL, readme_install)
        self.assertIn(MISE_INSTALL, readme_install)
        self.assertIn(MISE_MIN_VERSION, readme_install)
        self.assertGreater(
            readme_install.index(MISE_INSTALL),
            readme_install.index(ONE_LINE_INSTALL),
            msg="README.md mise install line must appear below the curl block",
        )
        mise_lines = [line for line in readme_install.splitlines() if MISE_INSTALL in line]
        self.assertEqual(len(mise_lines), 1, msg="expected exactly one mise line in README.md install section")
        self.assertNotIn(
            "Apple Silicon macOS",
            mise_lines[0],
            msg="README.md mise line should not duplicate 'Apple Silicon macOS' from the section heading",
        )

        # 2. docs/index.html: #hero-install has mise command + copy button + version note, and FAQ/JSON-LD synced
        hero_install_match = re.search(
            r'<section\b[^>]*\bid="hero-install"[^>]*>(.*?)</section>',
            html,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(hero_install_match, msg="docs/index.html missing #hero-install")
        assert hero_install_match is not None
        hero_install = hero_install_match.group(1)
        self.assertIn(f'<code id="mise-cmd">{MISE_INSTALL}</code>', hero_install)
        self.assertRegex(
            hero_install,
            r'<button\b[^>]*\bid="copy-mise-btn"[^>]*\bdata-copy-target="mise-cmd"[^>]*>Copy</button>',
        )
        self.assertIn(MISE_MIN_VERSION, hero_install)

        faq_match = re.search(r'<section\b[^>]*\bid="faq"[^>]*>(.*?)</section>', html, flags=re.DOTALL)
        self.assertIsNotNone(faq_match, msg="docs/index.html missing #faq")
        assert faq_match is not None
        for token in (MISE_INSTALL, MISE_MIN_VERSION):
            self.assertIn(token, faq_match.group(1), msg=f"docs/index.html #faq missing {token!r}")

        # 3. docs/llms.txt and docs/llms-full.txt: Install and FAQ sections both include mise
        llms_install = _extract_markdown_section(llms, "Install")
        llms_faq = _parse_markdown_faq(_extract_markdown_section(llms, "FAQ"))
        llms_full_install_match = re.search(
            r"^## Install[^\n]*\n(.*?)(?=^## |\Z)",
            llms_full,
            flags=re.MULTILINE | re.DOTALL,
        )
        self.assertIsNotNone(llms_full_install_match, msg="docs/llms-full.txt missing ## Install section")
        assert llms_full_install_match is not None
        llms_full_install = llms_full_install_match.group(1)
        llms_full_faq = _parse_markdown_faq(_extract_markdown_section(llms_full, "FAQ"))

        for label, section in (("docs/llms.txt ## Install", llms_install), ("docs/llms-full.txt ## Install", llms_full_install)):
            for token in (MISE_INSTALL, MISE_MIN_VERSION):
                self.assertIn(token, section, msg=f"{label} missing {token!r}")

        install_q = "How do I install ward on Apple Silicon macOS vs. Intel Mac or Linux?"
        self.assertEqual(
            _normalize_text(llms_full_faq[install_q]),
            _normalize_text(llms_faq[install_q]),
            msg="docs/llms-full.txt install FAQ drifted from docs/llms.txt",
        )
        for label, ans in (("docs/llms.txt", llms_faq[install_q]), ("docs/llms-full.txt", llms_full_faq[install_q])):
            norm = _normalize_text(ans)
            for token in (BREW_INSTALL, "ward audit", ONE_LINE_INSTALL, MISE_INSTALL, MISE_MIN_VERSION, CARGO_GIT_INSTALL):
                self.assertIn(token, norm, msg=f"{label} install FAQ missing {token!r}")
            self.assertLess(
                norm.index(BREW_INSTALL),
                norm.index(ONE_LINE_INSTALL),
                msg=f"{label} install FAQ must place brew before curl",
            )

        # 4. Truthful local write disclosures across all 4 public docs must include ~/.config/mise/config.toml
        ld_blocks = [
            json.loads(b)
            for b in re.findall(
                r'<script\s+type=["\']application/ld\+json["\']\s*>(.*?)</script>',
                html,
                flags=re.DOTALL | re.IGNORECASE,
            )
        ]
        software_ld = next(d for d in ld_blocks if isinstance(d, dict) and d.get("@type") == "SoftwareApplication")
        faq_ld = next(d for d in ld_blocks if isinstance(d, dict) and d.get("@type") == "FAQPage")
        hero_benefits_match = re.search(
            r'<div\b[^>]*\bid="hero-benefits"[^>]*>(.*?)</div>',
            html,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(hero_benefits_match, msg="docs/index.html missing #hero-benefits")
        assert hero_benefits_match is not None
        llms_full_ro_match = re.search(
            r"^## Read-only guarantee[^\n]*\n(.*?)(?=^## |\Z)",
            llms_full,
            flags=re.MULTILINE | re.DOTALL,
        )
        self.assertIsNotNone(llms_full_ro_match, msg="docs/llms-full.txt missing ## Read-only guarantee section")
        assert llms_full_ro_match is not None

        write_disclosure_surfaces = (
            ("README.md intro", readme.split("## Install", 1)[0], ("~/.zshrc", MISE_GLOBAL_CONFIG, "last-audit.json")),
            ("README.md ## Install", readme_install, ("~/.zshrc", MISE_GLOBAL_CONFIG, "last-audit.json")),
            ("README.md ## FAQ", _extract_markdown_section(readme, "FAQ"), ("~/.zshrc", MISE_GLOBAL_CONFIG, "last-audit.json")),
            ("docs/index.html SoftwareApplication JSON-LD", " ".join(software_ld.get("featureList", [])), ("~/.zshrc", MISE_GLOBAL_CONFIG, "--since-last")),
            ("docs/index.html FAQPage JSON-LD", " ".join(e["acceptedAnswer"]["text"] for e in faq_ld["mainEntity"]), ("~/.zshrc", MISE_GLOBAL_CONFIG, "last-audit.json")),
            ("docs/index.html #hero-benefits", hero_benefits_match.group(1), ("~/.zshrc", MISE_GLOBAL_CONFIG, "last-audit.json")),
            ("docs/index.html #faq", faq_match.group(1), ("~/.zshrc", MISE_GLOBAL_CONFIG, "last-audit.json")),
            ("docs/llms.txt ## Read-only guarantee", _extract_markdown_section(llms, "Read-only guarantee"), ("~/.zshrc", MISE_GLOBAL_CONFIG, "last-audit.json")),
            ("docs/llms.txt ## FAQ", _extract_markdown_section(llms, "FAQ"), ("~/.zshrc", MISE_GLOBAL_CONFIG, "last-audit.json")),
            ("docs/llms-full.txt ## Read-only guarantee", llms_full_ro_match.group(1), ("~/.zshrc", MISE_GLOBAL_CONFIG, "last-audit.json")),
            ("docs/llms-full.txt ## FAQ", _extract_markdown_section(llms_full, "FAQ"), ("~/.zshrc", MISE_GLOBAL_CONFIG, "last-audit.json")),
        )
        for surface_name, surface_text, required_tokens in write_disclosure_surfaces:
            for token in required_tokens:
                with self.subTest(surface=surface_name, token=token):
                    self.assertIn(token, surface_text, msg=f"{surface_name} missing write disclosure token {token!r}")

        # 5. Guard against PyPI install claims across all 4 public docs
        for label, content in (
            ("README.md", readme),
            ("docs/index.html", html),
            ("docs/llms.txt", llms),
            ("docs/llms-full.txt", llms_full),
        ):
            for forbidden in ("pip install ward", "uv tool install ward", "pypi.org/project/ward"):
                self.assertNotIn(forbidden, content, msg=f"{label} contains forbidden PyPI text: {forbidden!r}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
