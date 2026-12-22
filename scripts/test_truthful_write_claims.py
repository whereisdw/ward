#!/usr/bin/env python3
"""Offline all-0010 regression gate for truthful write-behavior claims in public docs.

Ensures public docs (docs/index.html, docs/llms.txt, README.md) never make
blanket "zero writes", unqualified "no writes", or "Only --since-last writes"
claims that contradict actual behavior (install.sh appends one PATH line to
~/.zshrc / shell profile, and --since-last writes ~/.local/state/ward/last-audit.json).
"""
import json
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
LANDING_HTML = ROOT / "docs" / "index.html"
LLMS_TXT = ROOT / "docs" / "llms.txt"
LLMS_FULL_TXT = ROOT / "docs" / "llms-full.txt"
README_MD = ROOT / "README.md"
INSTALL_SH = ROOT / "install.sh"
MAIN_RS = ROOT / "src" / "main.rs"

PUBLIC_DOCS = (LANDING_HTML, LLMS_TXT, LLMS_FULL_TXT, README_MD)

FORBIDDEN_WRITE_PATTERNS = (
    (re.compile(r"\b(?:zero|0)\s+writes?\b", re.IGNORECASE), "blanket 'zero writes' claim"),
    (
        re.compile(r"\bno\s+writes?\b(?!\s+during\s+audit\b)", re.IGNORECASE),
        "unqualified 'no writes' claim (must be scoped to 'during audit' or omitted)",
    ),
    (
        re.compile(r"\bonly\s+(?:ward\s+audit\s+)?--since-last\s+writes\b", re.IGNORECASE),
        "'Only --since-last writes' claim omits install PATH update in ~/.zshrc",
    ),
)


def _plain_text(path: pathlib.Path) -> str:
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".html":
        text = re.sub(r"<[^>]+>", " ", text)
    text = text.replace("`", "")
    return " ".join(text.split())


class TruthfulWriteClaimsTests(unittest.TestCase):
    def test_codebase_actually_performs_both_disclosed_writes(self) -> None:
        install_text = INSTALL_SH.read_text(encoding="utf-8")
        main_rs_text = MAIN_RS.read_text(encoding="utf-8")
        self.assertIn(".zshrc", install_text, msg="install.sh should still reference .zshrc")
        self.assertIn("last-audit.json", main_rs_text, msg="src/main.rs should still reference last-audit.json")

    def test_public_docs_have_no_false_write_claims(self) -> None:
        for path in PUBLIC_DOCS:
            self.assertTrue(path.is_file(), msg=f"missing public doc: {path}")
            plain = _plain_text(path)
            for pattern, reason in FORBIDDEN_WRITE_PATTERNS:
                with self.subTest(doc=path.name, reason=reason):
                    m = pattern.search(plain)
                    if m is not None:
                        self.fail(
                            f"all-0010 violation in {path.relative_to(ROOT)}: {reason} (matched {m.group(0)!r})"
                        )

    def test_public_docs_disclose_both_install_zshrc_and_checkpoint_writes(self) -> None:
        html = LANDING_HTML.read_text(encoding="utf-8")
        llms = LLMS_TXT.read_text(encoding="utf-8")
        readme = README_MD.read_text(encoding="utf-8")

        # 1. docs/index.html: hero benefits, FAQPage JSON-LD, and visible #faq
        faq_match = re.search(r'<section\b[^>]*\bid="faq"[^>]*>(.*?)</section>', html, flags=re.DOTALL)
        self.assertIsNotNone(faq_match, msg="docs/index.html missing #faq section")
        assert faq_match is not None
        faq_html = faq_match.group(1)
        self.assertIn("~/.zshrc", faq_html, msg="docs/index.html #faq must disclose ~/.zshrc install write")
        self.assertIn(
            "~/.local/state/ward/last-audit.json",
            faq_html,
            msg="docs/index.html #faq must disclose ~/.local/state/ward/last-audit.json checkpoint write",
        )

        blocks = re.findall(
            r'<script\s+type=["\']application/ld\+json["\']\s*>(.*?)</script>',
            html,
            flags=re.DOTALL | re.IGNORECASE,
        )
        faq_blocks = [d for d in (json.loads(b) for b in blocks) if isinstance(d, dict) and d.get("@type") == "FAQPage"]
        self.assertEqual(len(faq_blocks), 1)
        faq_ld_text = " ".join(e["acceptedAnswer"]["text"] for e in faq_blocks[0]["mainEntity"])
        self.assertIn("~/.zshrc", faq_ld_text, msg="docs/index.html FAQPage JSON-LD must disclose ~/.zshrc")
        self.assertIn(
            "~/.local/state/ward/last-audit.json",
            faq_ld_text,
            msg="docs/index.html FAQPage JSON-LD must disclose ~/.local/state/ward/last-audit.json",
        )

        # 2. docs/llms.txt: ## Read-only guarantee and ## FAQ
        ro_match = re.search(r"^## Read-only guarantee\s*\n(.*?)(?=^## |\Z)", llms, flags=re.MULTILINE | re.DOTALL)
        self.assertIsNotNone(ro_match, msg="docs/llms.txt missing ## Read-only guarantee section")
        assert ro_match is not None
        for token in ("~/.zshrc", "~/.local/state/ward/last-audit.json"):
            self.assertIn(token, ro_match.group(1), msg=f"docs/llms.txt ## Read-only guarantee missing {token}")

        llms_faq_match = re.search(r"^## FAQ\s*\n(.*?)(?=^## |\Z)", llms, flags=re.MULTILINE | re.DOTALL)
        self.assertIsNotNone(llms_faq_match, msg="docs/llms.txt missing ## FAQ section")
        assert llms_faq_match is not None
        for token in ("~/.zshrc", "~/.local/state/ward/last-audit.json"):
            self.assertIn(token, llms_faq_match.group(1), msg=f"docs/llms.txt ## FAQ missing {token}")

        # 3. README.md: top intro, Install section, and ## FAQ
        intro = readme.split("## Install", 1)[0]
        for token in ("~/.zshrc", "~/.local/state/ward/last-audit.json"):
            self.assertIn(token, intro, msg=f"README.md intro missing {token}")

        install_sec = re.search(r"^## Install.*?\n(.*?)(?=^## |\Z)", readme, flags=re.MULTILINE | re.DOTALL)
        self.assertIsNotNone(install_sec, msg="README.md missing ## Install section")
        assert install_sec is not None
        for token in ("~/.zshrc", "~/.local/state/ward/last-audit.json"):
            self.assertIn(token, install_sec.group(1), msg=f"README.md ## Install missing {token}")

        readme_faq = re.search(r"^## FAQ\s*\n(.*?)(?=^## |\Z)", readme, flags=re.MULTILINE | re.DOTALL)
        self.assertIsNotNone(readme_faq, msg="README.md missing ## FAQ section")
        assert readme_faq is not None
        for token in ("~/.zshrc", "~/.local/state/ward/last-audit.json"):
            self.assertIn(token, readme_faq.group(1), msg=f"README.md ## FAQ missing {token}")


        # 4. docs/llms-full.txt: read-only/local-write disclosure, plugin Anthropic notice, and ## FAQ
        self.assertTrue(LLMS_FULL_TXT.is_file(), msg=f"missing public doc: {LLMS_FULL_TXT}")
        llms_full = LLMS_FULL_TXT.read_text(encoding="utf-8")
        full_ro = re.search(
            r"^## Read-only guarantee[^\n]*\n(.*?)(?=^## |\Z)", llms_full, flags=re.MULTILINE | re.DOTALL
        )
        self.assertIsNotNone(full_ro, msg="docs/llms-full.txt missing ## Read-only guarantee section")
        assert full_ro is not None
        for token in ("~/.local/bin/ward", "~/.cargo/bin/ward", "~/.zshrc", "~/.local/state/ward/last-audit.json", "Anthropic"):
            self.assertIn(token, full_ro.group(1), msg=f"docs/llms-full.txt ## Read-only guarantee missing {token}")

        full_faq = re.search(r"^## FAQ\s*\n(.*?)(?=^## |\Z)", llms_full, flags=re.MULTILINE | re.DOTALL)
        self.assertIsNotNone(full_faq, msg="docs/llms-full.txt missing ## FAQ section")
        assert full_faq is not None
        for token in ("~/.zshrc", "~/.local/state/ward/last-audit.json", "Anthropic"):
            self.assertIn(token, full_faq.group(1), msg=f"docs/llms-full.txt ## FAQ missing {token}")

if __name__ == "__main__":
    unittest.main(verbosity=2)
