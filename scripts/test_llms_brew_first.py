#!/usr/bin/env python3
"""Offline regression test verifying Homebrew-first install, L2 links, and sitemap guide coverage in docs/llms.txt and docs/llms-full.txt."""

from __future__ import annotations

import pathlib
import re
import tempfile
import unittest
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parent.parent
DOCS_DIR = ROOT / "docs"
LLMS_TXT = DOCS_DIR / "llms.txt"
LLMS_FULL_TXT = DOCS_DIR / "llms-full.txt"
SITEMAP_XML = DOCS_DIR / "sitemap.xml"

SCHEME = "https" + "://"
SITEMAP_NS = "http" + "://www.sitemaps.org/schemas/sitemap/0.9"
PAGES_URL = f"{SCHEME}whereisdw.github.io/ward/"
REPO_URL = f"{SCHEME}github.com/whereisdw/ward"
RAYCAST_STORE_URL = f"{SCHEME}raycast.com/dawon_lee/ward-audit"
RAYCAST_REPO_URL = f"{SCHEME}github.com/whereisdw/raycast-ward"
RAYCAST_DEV_CMD = "gh repo clone whereisdw/raycast-ward && cd raycast-ward && npm install && npm run dev"
LIDNIGHT_URL = f"{SCHEME}lidnight.app/en/buy/?from=ward-audit"
BREW_CMD = "brew install whereisdw/ward/ward"
BREW_TWO_LINE = f"{BREW_CMD}\nward audit"
CURL_CMD = f"curl -fsSL {REPO_URL}/releases/latest/download/install.sh | sh"
INSPECT_URL = f"{REPO_URL}/blob/main/install.sh"
MISE_CMD = "mise use -g aqua:whereisdw/ward"
CARGO_CMD = f"cargo install --git {REPO_URL}"

FORBIDDEN_WARD_PRO_RE = re.compile(r"\bward[\s-]+pro\b", re.IGNORECASE)

L2_REQUIRED_TOKENS = (
    ("free (MIT)", "factual 'free (MIT)' disclosure for ward"),
    ("separate Mac app", "factual 'separate Mac app' separation for Lidnight Pro"),
    ("Lidnight Pro", "Lidnight Pro companion name"),
    ("one-time purchase", "factual 'one-time purchase' pricing disclosure"),
    ("lid closed", "lid-closed overnight context"),
    ("ward audit --since-last", "morning delta command 'ward audit --since-last'"),
)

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


def _sitemap_guide_urls(sitemap_path: pathlib.Path = SITEMAP_XML) -> tuple[str, ...]:
    root = ET.fromstring(sitemap_path.read_text(encoding="utf-8"))
    if root.tag != f"{{{SITEMAP_NS}}}urlset":
        raise AssertionError(f"unexpected sitemap root tag: {root.tag}")

    urls: list[str] = []
    for url_node in root.findall(f"{{{SITEMAP_NS}}}url"):
        loc_node = url_node.find(f"{{{SITEMAP_NS}}}loc")
        if loc_node is None or not loc_node.text:
            continue
        loc = loc_node.text.strip()
        if not loc.startswith(PAGES_URL):
            continue
        rel = loc[len(PAGES_URL) :]
        if rel and rel.endswith("/") and rel.count("/") == 1:
            urls.append(loc)
    return tuple(sorted(urls))


def _find_llms_links_l2_violations(doc_text: str) -> list[str]:
    violations: list[str] = []

    if FORBIDDEN_WARD_PRO_RE.search(doc_text):
        violations.append("forbidden unreleased 'ward Pro' wording present")

    try:
        links_sec = _extract_section(doc_text, "Links")
    except AssertionError as exc:
        return violations + [str(exc)]

    matching_lines = [line.strip() for line in links_sec.splitlines() if LIDNIGHT_URL in line]
    if not matching_lines:
        violations.append(f"missing L2 Lidnight Pro link ({LIDNIGHT_URL}) in ## Links")
        return violations

    joined = " ".join(matching_lines)
    joined_lower = joined.lower()
    for token, label in L2_REQUIRED_TOKENS:
        if token.lower() not in joined_lower:
            violations.append(f"missing {label} on L2 line in ## Links")

    return violations


def _find_missing_sitemap_guide_urls(doc_text: str, guide_urls: tuple[str, ...]) -> list[str]:
    links_sec = _extract_section(doc_text, "Links")
    return [url for url in guide_urls if url not in links_sec]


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

    def test_llms_and_llms_full_links_include_l2_line_and_all_sitemap_guides(self) -> None:
        self.assertTrue(SITEMAP_XML.is_file(), msg=f"missing sitemap: {SITEMAP_XML}")
        guide_urls = _sitemap_guide_urls()
        self.assertGreaterEqual(
            len(guide_urls),
            14,
            msg=f"expected >= 14 guide URLs in docs/sitemap.xml, found {len(guide_urls)}: {guide_urls}",
        )
        self.assertEqual(
            len(guide_urls),
            len(set(guide_urls)),
            msg=f"duplicate guide URLs in docs/sitemap.xml: {guide_urls}",
        )

        for path in (LLMS_TXT, LLMS_FULL_TXT):
            text = path.read_text(encoding="utf-8")
            with self.subTest(doc=path.name):
                l2_violations = _find_llms_links_l2_violations(text)
                self.assertEqual(l2_violations, [], msg=f"{path.name}: {l2_violations}")

                missing_urls = _find_missing_sitemap_guide_urls(text, guide_urls)
                self.assertEqual(
                    missing_urls,
                    [],
                    msg=f"{path.name} ## Links missing sitemap guide URLs: {missing_urls}",
                )

    def test_llms_and_llms_full_install_and_links_prioritize_raycast_store(self) -> None:
        for path in (LLMS_TXT, LLMS_FULL_TXT):
            text = path.read_text(encoding="utf-8")
            install_sec = _extract_section(text, "Install")
            links_sec = _extract_section(text, "Links")
            with self.subTest(doc=path.name):
                self.assertIn(RAYCAST_STORE_URL, install_sec, msg=f"{path.name} ## Install missing Raycast Store URL")
                self.assertIn(RAYCAST_REPO_URL, install_sec, msg=f"{path.name} ## Install missing Raycast source repo URL")
                self.assertIn(RAYCAST_DEV_CMD, install_sec, msg=f"{path.name} ## Install missing Raycast local dev command")
                self.assertLess(
                    install_sec.index(RAYCAST_STORE_URL),
                    install_sec.index(RAYCAST_REPO_URL),
                    msg=f"{path.name} ## Install must list Raycast Store before source repo",
                )
                self.assertLess(
                    install_sec.index(RAYCAST_STORE_URL),
                    install_sec.index(RAYCAST_DEV_CMD),
                    msg=f"{path.name} ## Install must list Raycast Store before gh repo clone",
                )
                self.assertIn(RAYCAST_STORE_URL, links_sec, msg=f"{path.name} ## Links missing Raycast Store URL")
                self.assertIn(RAYCAST_REPO_URL, links_sec, msg=f"{path.name} ## Links missing Raycast source repo URL")
                self.assertLess(
                    links_sec.index(RAYCAST_STORE_URL),
                    links_sec.index(RAYCAST_REPO_URL),
                    msg=f"{path.name} ## Links must list Raycast Store before source repo",
                )

    def test_llms_and_llms_full_raycast_install_states_ward_cli_prerequisite_before_store_link(self) -> None:
        for path in (LLMS_TXT, LLMS_FULL_TXT):
            text = path.read_text(encoding="utf-8")
            install_sec = _extract_section(text, "Install")
            with self.subTest(doc=path.name):
                self.assertIn("Raycast extension", install_sec, msg=f"{path.name} ## Install missing Raycast extension")
                raycast_sec = install_sec[install_sec.index("Raycast extension") :]
                self.assertIn("ward CLI", raycast_sec, msg=f"{path.name} Raycast install must mention ward CLI")
                self.assertIn(BREW_CMD, raycast_sec, msg=f"{path.name} Raycast install must include {BREW_CMD}")
                self.assertIn(RAYCAST_STORE_URL, raycast_sec, msg=f"{path.name} Raycast install missing Store URL")
                self.assertLess(
                    raycast_sec.index("ward CLI"),
                    raycast_sec.index(RAYCAST_STORE_URL),
                    msg=f"{path.name} Raycast install must mention ward CLI before the Raycast Store link",
                )
                self.assertLess(
                    raycast_sec.index(BREW_CMD),
                    raycast_sec.index(RAYCAST_STORE_URL),
                    msg=f"{path.name} Raycast install must show {BREW_CMD} before the Raycast Store link",
                )

    def test_llms_links_l2_validator_table(self) -> None:
        valid_doc = (
            "## Links\n\n"
            "- Overnight lid-closed runs (optional companion): `ward` is free (MIT) for read-only "
            f"local audits; our separate Mac app Lidnight Pro (one-time purchase, {LIDNIGHT_URL}) "
            "keeps a MacBook awake with the lid closed during overnight runs, and "
            "`ward audit --since-last` checks what happened the next morning.\n"
        )
        cases = (
            ("valid_l2_line_without_apple_silicon", valid_doc, False),
            ("forbidden_ward_pro", valid_doc + "\nBundle with ward Pro.\n", True),
            ("forbidden_ward_pro_hyphen", valid_doc + "\nBundle with ward-pro.\n", True),
            ("missing_links_section", valid_doc.replace("## Links", "## Other"), True),
            ("missing_from_param", valid_doc.replace("?from=ward-audit", ""), True),
            ("missing_free_mit", valid_doc.replace("free (MIT)", "open source"), True),
            ("missing_separate_mac_app", valid_doc.replace("separate Mac app", "companion tool"), True),
            ("missing_lidnight_pro", valid_doc.replace("Lidnight Pro", "the app"), True),
            ("missing_one_time_purchase", valid_doc.replace("one-time purchase", "paid"), True),
            ("missing_lid_closed", valid_doc.replace("lid closed", "display off"), True),
            ("missing_since_last", valid_doc.replace("ward audit --since-last", "ward audit"), True),
        )
        for label, snippet, expect_violation in cases:
            with self.subTest(case=label):
                violations = _find_llms_links_l2_violations(snippet)
                if expect_violation:
                    self.assertTrue(violations, msg=f"expected violation for {label}")
                else:
                    self.assertEqual(violations, [], msg=f"unexpected violations for {label}: {violations}")

    def test_sitemap_guide_urls_and_missing_url_validator(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-llms-sitemap-") as tmp:
            sitemap_path = pathlib.Path(tmp) / "sitemap.xml"
            sitemap_path.write_text(
                f'<?xml version="1.0" encoding="UTF-8"?>\n'
                f'<urlset xmlns="{SITEMAP_NS}">\n'
                f"  <url><loc>{PAGES_URL}</loc></url>\n"
                f"  <url><loc>{PAGES_URL}llms.txt</loc></url>\n"
                f"  <url><loc>{PAGES_URL}llms-full.txt</loc></url>\n"
                f"  <url><loc>{PAGES_URL}beta-guide/</loc></url>\n"
                f"  <url><loc>{PAGES_URL}alpha-guide/</loc></url>\n"
                f"</urlset>\n",
                encoding="utf-8",
            )
            guide_urls = _sitemap_guide_urls(sitemap_path)
            self.assertEqual(guide_urls, (f"{PAGES_URL}alpha-guide/", f"{PAGES_URL}beta-guide/"))

            complete_doc = f"## Links\n- A: {PAGES_URL}alpha-guide/\n- B: {PAGES_URL}beta-guide/\n"
            self.assertEqual(_find_missing_sitemap_guide_urls(complete_doc, guide_urls), [])

            incomplete_doc = f"## Links\n- A: {PAGES_URL}alpha-guide/\n"
            self.assertEqual(
                _find_missing_sitemap_guide_urls(incomplete_doc, guide_urls),
                [f"{PAGES_URL}beta-guide/"],
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
