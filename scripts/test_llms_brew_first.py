#!/usr/bin/env python3
"""Offline regression test verifying Homebrew precedes curl in docs/llms.txt and docs/llms-full.txt."""

from __future__ import annotations

import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
LLMS_TXT = ROOT / "docs" / "llms.txt"
LLMS_FULL_TXT = ROOT / "docs" / "llms-full.txt"

SCHEME = "https" + "://"
REPO_URL = f"{SCHEME}github.com/whereisdw/ward"
BREW_CMD = "brew install whereisdw/ward/ward"
BREW_TWO_LINE = f"{BREW_CMD}\nward audit"
CURL_CMD = f"curl -fsSL {REPO_URL}/releases/latest/download/install.sh | sh"
INSPECT_URL = f"{REPO_URL}/blob/main/install.sh"
MISE_CMD = "mise use -g aqua:whereisdw/ward"
CARGO_CMD = f"cargo install --git {REPO_URL}"

FORBIDDEN_STRINGS = (
    "cargo install ward-audit",
    "whereisdw/homebrew-tap",
    "ward Pro",
    "zero writes",
    "no writes",
    "".join(("sk", "-ant-")),
    "".join(("AK", "IA")),
    "".join(("gh", "p_")),
)


def _extract_section(text: str, heading_prefix: str) -> str:
    m = re.search(
        rf"^## {re.escape(heading_prefix)}[^\n]*\n(.*?)(?=^## |\Z)",
        text,
        flags=re.MULTILINE | re.DOTALL,
    )
    if m is None:
        raise AssertionError(f"missing section starting with '## {heading_prefix}'")
    return m.group(1)


class LlmsBrewFirstTests(unittest.TestCase):
    def test_llms_and_llms_full_install_sections_put_brew_first(self) -> None:
        for path in (LLMS_TXT, LLMS_FULL_TXT):
            text = path.read_text(encoding="utf-8")
            install_sec = _extract_section(text, "Install")
            with self.subTest(doc=path.name):
                self.assertIn(BREW_TWO_LINE, install_sec, msg=f"{path.name} ## Install missing two-line brew + ward audit")
                self.assertIn(CURL_CMD, install_sec, msg=f"{path.name} ## Install missing curl fallback")
                self.assertIn(MISE_CMD, install_sec, msg=f"{path.name} ## Install missing mise command")
                self.assertIn(CARGO_CMD, install_sec, msg=f"{path.name} ## Install missing cargo command")
                self.assertIn(INSPECT_URL, install_sec, msg=f"{path.name} ## Install missing install.sh inspect URL")
                self.assertIn("Apple Silicon Macs only", install_sec, msg=f"{path.name} ## Install missing Apple Silicon Macs only")
                self.assertIn(
                    "`brew` does not run an audit for you, so run `ward audit` next",
                    install_sec,
                    msg=f"{path.name} ## Install missing manual ward audit guidance for brew",
                )
                self.assertIn(
                    "runs your first `ward audit` automatically",
                    install_sec,
                    msg=f"{path.name} ## Install missing curl auto-audit note",
                )
                self.assertLess(
                    install_sec.index(BREW_CMD),
                    install_sec.index(CURL_CMD),
                    msg=f"{path.name} ## Install must place brew before curl",
                )

    def test_llms_and_llms_full_faq_sections_put_brew_first_and_stay_synced(self) -> None:
        install_q = "### How do I install ward on Apple Silicon macOS vs. Intel Mac or Linux?"
        answers: dict[str, str] = {}

        for path in (LLMS_TXT, LLMS_FULL_TXT):
            text = path.read_text(encoding="utf-8")
            faq_sec = _extract_section(text, "FAQ")
            with self.subTest(doc=path.name):
                self.assertIn(install_q, faq_sec, msg=f"{path.name} ## FAQ missing install question")
                after_q = faq_sec.split(install_q, 1)[1].split("### ", 1)[0].strip()
                answers[path.name] = " ".join(after_q.split())

                self.assertIn("Apple Silicon macOS only", after_q)
                self.assertIn(BREW_CMD, after_q)
                self.assertIn("does not run an audit automatically, so run `ward audit` next", after_q)
                self.assertIn(CURL_CMD, after_q)
                self.assertIn("runs your first `ward audit` automatically", after_q)
                self.assertIn(MISE_CMD, after_q)
                self.assertIn(CARGO_CMD, after_q)
                self.assertLess(
                    after_q.index(BREW_CMD),
                    after_q.index(CURL_CMD),
                    msg=f"{path.name} ## FAQ must place brew before curl",
                )

        self.assertEqual(
            answers[LLMS_TXT.name],
            answers[LLMS_FULL_TXT.name],
            msg="docs/llms.txt and docs/llms-full.txt install FAQ answers must stay in sync",
        )

    def test_llms_and_llms_full_preserve_write_disclosures_and_no_forbidden_strings(self) -> None:
        for path in (LLMS_TXT, LLMS_FULL_TXT):
            text = path.read_text(encoding="utf-8")
            with self.subTest(doc=path.name):
                for token in (
                    "zero network calls",
                    "zero telemetry",
                    "[masked]",
                    "~/.zshrc",
                    "~/.config/mise/config.toml",
                    "~/.local/state/ward/last-audit.json",
                ):
                    self.assertIn(token, text, msg=f"{path.name} missing required disclosure {token!r}")
                lower_text = text.lower()
                for forbidden in FORBIDDEN_STRINGS:
                    self.assertNotIn(
                        forbidden.lower(),
                        lower_text,
                        msg=f"{path.name} contains forbidden string {forbidden!r}",
                    )


if __name__ == "__main__":
    unittest.main(verbosity=2)
