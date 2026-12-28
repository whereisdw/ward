#!/usr/bin/env python3
"""Offline regression tests for L2 ward -> Lidnight Pro guide links (ward-0262, ward-0264, ward-0275).

Verifies across all dynamically discovered `docs/*/index.html` guide pages
(cross-checked 1:1 against `docs/sitemap.xml`):
- Every guide includes the L2 link `lidnight.app/en/buy/?from=ward-audit`
  inside `<article>`.
- Each guide states factually that `ward` is `free (MIT)` and `Lidnight Pro`
  is a `separate Mac app` (`one-time purchase`) for keeping a MacBook awake
  with the `lid closed` during overnight runs, and wraps `--since-last` inside
  that note in `<span class="flag">`.
- Zero occurrences of unreleased `ward Pro` wording appear anywhere in any
  guide (ward-0088).
- Install box, `#faq`, and `FAQPage` JSON-LD remain intact and synced:
  `homebrew-cli-json-audit`, `linux-intel-mac-cargo-audit`, and
  `mise-aqua-ai-agent-audit` allow their single-line `brew`/`cargo`/`mise`
  install boxes; all remaining guides keep the two-line `brew` install box.
"""

from __future__ import annotations

import html as html_lib
import json
import pathlib
import re
import tempfile
import unittest
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parent.parent
DOCS_DIR = ROOT / "docs"
SITEMAP_XML = DOCS_DIR / "sitemap.xml"

SCHEME = "https" + "://"
SITEMAP_NS = "http" + "://www.sitemaps.org/schemas/sitemap/0.9"
PAGES_URL = f"{SCHEME}whereisdw.github.io/ward/"
REPO_URL = f"{SCHEME}github.com/whereisdw/ward"
LIDNIGHT_URL = f"{SCHEME}lidnight.app/en/buy/?from=ward-audit"
LIDNIGHT_ANCHOR_RE = re.compile(
    rf'<a\s+href="{re.escape(LIDNIGHT_URL)}"[^>]*>Lidnight Pro</a>'
)
FORBIDDEN_WARD_PRO_RE = re.compile(r"\bward[\s-]+pro\b", re.IGNORECASE)

BREW_ONE_LINE = "brew install whereisdw/ward/ward"
BREW_TWO_LINE = f"{BREW_ONE_LINE}\nward audit"
CARGO_ONE_LINE = f"cargo install --git {REPO_URL}"
MISE_ONE_LINE = "mise use -g aqua:whereisdw/ward"

SINGLE_LINE_INSTALL_BY_SLUG: dict[str, str] = {
    "homebrew-cli-json-audit": BREW_ONE_LINE,
    "linux-intel-mac-cargo-audit": CARGO_ONE_LINE,
    "mise-aqua-ai-agent-audit": MISE_ONE_LINE,
}


def _discover_guide_slugs(docs_dir: pathlib.Path = DOCS_DIR) -> tuple[str, ...]:
    return tuple(sorted(p.parent.name for p in docs_dir.glob("*/index.html") if p.is_file()))


def _sitemap_guide_slugs(sitemap_path: pathlib.Path = SITEMAP_XML) -> tuple[str, ...]:
    root = ET.fromstring(sitemap_path.read_text(encoding="utf-8"))
    if root.tag != f"{{{SITEMAP_NS}}}urlset":
        raise AssertionError(f"unexpected sitemap root tag: {root.tag}")

    slugs: list[str] = []
    for url_node in root.findall(f"{{{SITEMAP_NS}}}url"):
        loc_node = url_node.find(f"{{{SITEMAP_NS}}}loc")
        if loc_node is None or not loc_node.text:
            continue
        loc = loc_node.text.strip()
        if not loc.startswith(PAGES_URL):
            continue
        rel = loc[len(PAGES_URL) :]
        if rel and rel.endswith("/") and rel.count("/") == 1:
            slugs.append(rel[:-1])
    return tuple(sorted(slugs))


def _extract_article_html(doc_html: str) -> str:
    match = re.search(r"<article\b[^>]*>(.*?)</article>", doc_html, flags=re.DOTALL | re.IGNORECASE)
    if match is None:
        raise AssertionError("missing <article> element")
    return match.group(1)


def _strip_tags(fragment: str) -> str:
    return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", "", fragment))).strip()


def _expected_install_box(slug: str) -> str:
    command = SINGLE_LINE_INSTALL_BY_SLUG.get(slug, BREW_TWO_LINE)
    return f"<pre><code>{command}</code></pre>"


def _find_l2_link_violations(doc_html: str) -> list[str]:
    violations: list[str] = []

    if FORBIDDEN_WARD_PRO_RE.search(doc_html):
        violations.append("forbidden unreleased 'ward Pro' wording present")

    m_article = re.search(r"<article\b[^>]*>(.*?)</article>", doc_html, flags=re.DOTALL | re.IGNORECASE)
    if m_article is None:
        return violations + ["missing <article> element"]
    article_html = m_article.group(1)

    if not LIDNIGHT_ANCHOR_RE.search(article_html):
        violations.append(f"missing Lidnight Pro link ({LIDNIGHT_URL}) inside <article>")
        return violations

    matching_paragraphs = [
        p
        for p in re.findall(r"<p\b[^>]*>.*?</p>", article_html, flags=re.DOTALL | re.IGNORECASE)
        if LIDNIGHT_ANCHOR_RE.search(p)
    ]
    if not matching_paragraphs:
        violations.append("Lidnight Pro link is not inside a <p> element")
        return violations

    joined_plain = " ".join(_strip_tags(p) for p in matching_paragraphs)
    for token, label in (
        ("free (MIT)", "factual 'free (MIT)' disclosure for ward"),
        ("separate Mac app", "factual 'separate Mac app' separation for Lidnight Pro"),
        ("one-time purchase", "factual 'one-time purchase' pricing disclosure"),
        ("lid closed", "lid-closed overnight context"),
    ):
        if token.lower() not in joined_plain.lower():
            violations.append(f"missing {label} alongside Lidnight Pro link")

    for p in matching_paragraphs:
        unwrapped = p.replace('<span class="flag">--since-last</span>', "")
        if "--since-last" in unwrapped:
            violations.append('--since-last inside Lidnight note must use <span class="flag">')
            break

    return violations


def _find_install_box_violations(slug: str, article_html: str) -> list[str]:
    expected = _expected_install_box(slug)
    if expected not in article_html:
        return [f"missing expected install box {expected!r}"]
    return []


class L2GuideLinksTests(unittest.TestCase):
    def test_dynamic_guide_discovery_matches_sitemap_xml(self) -> None:
        self.assertTrue(SITEMAP_XML.is_file(), msg=f"missing sitemap: {SITEMAP_XML}")
        disk_slugs = _discover_guide_slugs()
        sitemap_slugs = _sitemap_guide_slugs()

        self.assertGreaterEqual(
            len(disk_slugs),
            14,
            msg=f"expected >= 14 guide pages under docs/*/index.html, found {len(disk_slugs)}: {disk_slugs}",
        )
        missing_from_sitemap = sorted(set(disk_slugs) - set(sitemap_slugs))
        orphan_in_sitemap = sorted(set(sitemap_slugs) - set(disk_slugs))
        self.assertEqual(
            sitemap_slugs,
            disk_slugs,
            msg=(
                f"docs/*/index.html and sitemap.xml guide slugs out of sync "
                f"(missing_from_sitemap={missing_from_sitemap}, orphan_in_sitemap={orphan_in_sitemap})"
            ),
        )
        self.assertTrue(
            set(SINGLE_LINE_INSTALL_BY_SLUG).issubset(set(disk_slugs)),
            msg=(
                f"single-line allowlist slugs missing from docs/: "
                f"{sorted(set(SINGLE_LINE_INSTALL_BY_SLUG) - set(disk_slugs))}"
            ),
        )
        brew_two_line_slugs = [s for s in disk_slugs if s not in SINGLE_LINE_INSTALL_BY_SLUG]
        self.assertGreaterEqual(
            len(brew_two_line_slugs),
            11,
            msg=f"expected >= 11 two-line brew guides, found {len(brew_two_line_slugs)}: {brew_two_line_slugs}",
        )

    def test_all_l2_guides_have_lidnight_link_factual_separation_and_no_ward_pro(self) -> None:
        guide_slugs = _discover_guide_slugs()
        self.assertGreaterEqual(len(guide_slugs), 14)

        for slug in guide_slugs:
            path = DOCS_DIR / slug / "index.html"
            self.assertTrue(path.is_file(), msg=f"missing guide page: {path}")
            raw_html = path.read_text(encoding="utf-8")
            with self.subTest(slug=slug):
                violations = _find_l2_link_violations(raw_html)
                self.assertEqual(violations, [], msg=f"{slug}: {violations}")

    def test_all_l2_guides_preserve_install_box_faq_and_json_ld(self) -> None:
        guide_slugs = _discover_guide_slugs()
        self.assertGreaterEqual(len(guide_slugs), 14)

        for slug in guide_slugs:
            raw_html = (DOCS_DIR / slug / "index.html").read_text(encoding="utf-8")
            article_html = _extract_article_html(raw_html)
            with self.subTest(slug=slug):
                install_violations = _find_install_box_violations(slug, article_html)
                self.assertEqual(install_violations, [], msg=f"{slug}: {install_violations}")

                faq_match = re.search(
                    r'<section\b[^>]*\bid=["\']faq["\'][^>]*>(.*?)</section>',
                    article_html,
                    flags=re.DOTALL | re.IGNORECASE,
                )
                self.assertIsNotNone(faq_match, msg=f"{slug}: missing #faq section")
                assert faq_match is not None
                faq_plain = _strip_tags(faq_match.group(1))

                ld_blocks = [
                    json.loads(block)
                    for block in re.findall(
                        r'<script\s+type=["\']application/ld\+json["\']\s*>(.*?)</script>',
                        raw_html,
                        flags=re.DOTALL | re.IGNORECASE,
                    )
                ]
                faq_ld = [b for b in ld_blocks if isinstance(b, dict) and b.get("@type") == "FAQPage"]
                self.assertEqual(len(faq_ld), 1, msg=f"{slug}: expected 1 FAQPage JSON-LD block")
                entities = faq_ld[0].get("mainEntity", [])
                self.assertGreaterEqual(len(entities), 3, msg=f"{slug}: expected >= 3 FAQ entries")
                for entry in entities:
                    question = re.sub(r"\s+", " ", entry.get("name", "")).strip()
                    answer = re.sub(r"\s+", " ", entry.get("acceptedAnswer", {}).get("text", "")).strip()
                    self.assertIn(question, faq_plain, msg=f"{slug}: FAQ question out of sync with JSON-LD")
                    self.assertIn(answer, faq_plain, msg=f"{slug}: FAQ answer out of sync with JSON-LD")

    def test_l2_validator_table(self) -> None:
        valid_doc = (
            "<article><p><code>ward</code> is free (MIT) for read-only local audits; "
            f'our separate Mac app <a href="{LIDNIGHT_URL}">Lidnight Pro</a> '
            "(one-time purchase) keeps your MacBook awake with the lid closed during overnight runs, "
            'and <code>ward audit <span class="flag">--since-last</span></code> checks next morning.</p></article>'
        )
        cases = (
            ("valid_note", valid_doc, False),
            ("forbidden_ward_pro", valid_doc + "<p>Bundle with ward Pro.</p>", True),
            ("missing_from_param", valid_doc.replace("?from=ward-audit", ""), True),
            ("missing_separate_mac_app", valid_doc.replace("separate Mac app", "companion tool"), True),
            ("missing_one_time_purchase", valid_doc.replace("one-time purchase", "paid"), True),
            ("missing_free_mit", valid_doc.replace("free (MIT)", "open source"), True),
            ("missing_lid_closed", valid_doc.replace("lid closed", "display off"), True),
            ("unwrapped_since_last_flag", valid_doc.replace('<span class="flag">--since-last</span>', "--since-last"), True),
            (
                "second_unwrapped_since_last_flag",
                valid_doc.replace("next morning.", "next morning via --since-last."),
                True,
            ),
        )
        for label, snippet, expect_violation in cases:
            with self.subTest(case=label):
                violations = _find_l2_link_violations(snippet)
                if expect_violation:
                    self.assertTrue(violations, msg=f"expected violation for {label}")
                else:
                    self.assertEqual(violations, [], msg=f"unexpected violations for {label}: {violations}")

    def test_install_box_validator_table(self) -> None:
        cases = (
            ("general_guide_two_line_brew_ok", "claude-code-audit", f"<pre><code>{BREW_TWO_LINE}</code></pre>", False),
            ("general_guide_one_line_brew_rejected", "claude-code-audit", f"<pre><code>{BREW_ONE_LINE}</code></pre>", True),
            ("homebrew_guide_one_line_brew_ok", "homebrew-cli-json-audit", f"<pre><code>{BREW_ONE_LINE}</code></pre>", False),
            ("homebrew_guide_missing_brew_rejected", "homebrew-cli-json-audit", f"<pre><code>{CARGO_ONE_LINE}</code></pre>", True),
            ("cargo_guide_one_line_cargo_ok", "linux-intel-mac-cargo-audit", f"<pre><code>{CARGO_ONE_LINE}</code></pre>", False),
            ("cargo_guide_wrong_cmd_rejected", "linux-intel-mac-cargo-audit", f"<pre><code>{BREW_ONE_LINE}</code></pre>", True),
            ("mise_guide_one_line_mise_ok", "mise-aqua-ai-agent-audit", f"<pre><code>{MISE_ONE_LINE}</code></pre>", False),
            ("mise_guide_wrong_cmd_rejected", "mise-aqua-ai-agent-audit", f"<pre><code>{BREW_ONE_LINE}</code></pre>", True),
        )
        for label, slug, article_html, expect_violation in cases:
            with self.subTest(case=label):
                violations = _find_install_box_violations(slug, article_html)
                if expect_violation:
                    self.assertTrue(violations, msg=f"expected violation for {label}")
                else:
                    self.assertEqual(violations, [], msg=f"unexpected violations for {label}: {violations}")

    def test_dynamic_discovery_and_sitemap_parser_helpers(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ward-l2-discovery-") as tmp:
            docs_dir = pathlib.Path(tmp)
            (docs_dir / "index.html").write_text("<html></html>", encoding="utf-8")
            (docs_dir / "alpha-guide").mkdir()
            (docs_dir / "alpha-guide" / "index.html").write_text("<html></html>", encoding="utf-8")
            (docs_dir / "beta-guide").mkdir()
            (docs_dir / "beta-guide" / "index.html").write_text("<html></html>", encoding="utf-8")
            (docs_dir / "empty-dir").mkdir()

            self.assertEqual(_discover_guide_slugs(docs_dir), ("alpha-guide", "beta-guide"))

            sitemap_path = docs_dir / "sitemap.xml"
            sitemap_path.write_text(
                f'<?xml version="1.0" encoding="UTF-8"?>\n'
                f'<urlset xmlns="{SITEMAP_NS}">\n'
                f"  <url><loc>{PAGES_URL}</loc></url>\n"
                f"  <url><loc>{PAGES_URL}llms.txt</loc></url>\n"
                f"  <url><loc>{PAGES_URL}beta-guide/</loc></url>\n"
                f"  <url><loc>{PAGES_URL}alpha-guide/</loc></url>\n"
                f"</urlset>\n",
                encoding="utf-8",
            )
            self.assertEqual(_sitemap_guide_slugs(sitemap_path), ("alpha-guide", "beta-guide"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
