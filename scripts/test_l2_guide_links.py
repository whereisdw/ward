#!/usr/bin/env python3
"""Offline regression tests for L2 ward -> Lidnight Pro guide links (ward-0262, ward-0264).

Verifies that:
- All 6 L2 guide pages (`daily-ai-agent-audit`, `claude-code-audit`,
  `claude-code-overnight-audit`, `codex-audit`, `ai-agent-secret-leak-check`, and
  `ai-agent-command-network-audit`) include the L2 link
  `https://lidnight.app/en/buy/?from=ward-audit` inside `<article>`.
- Each guide states factually that `ward` is free (MIT) and `Lidnight Pro` is a
  separate one-time-purchase Mac app for keeping a MacBook awake with the lid
  closed during overnight runs.
- Zero occurrences of unreleased `ward Pro` wording appear anywhere in the guides
  (ward-0088).
- Existing `brew`-first install box, `#faq`, and `FAQPage` JSON-LD remain intact.
"""

from __future__ import annotations

import html as html_lib
import json
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
DOCS_DIR = ROOT / "docs"

SCHEME = "https" + "://"
LIDNIGHT_URL = f"{SCHEME}lidnight.app/en/buy/?from=ward-audit"
LIDNIGHT_ANCHOR_RE = re.compile(
    rf'<a\s+href="{re.escape(LIDNIGHT_URL)}"[^>]*>Lidnight Pro</a>'
)
FORBIDDEN_WARD_PRO_RE = re.compile(r"\bward[\s-]+pro\b", re.IGNORECASE)
BREW_TWO_LINE = "brew install whereisdw/ward/ward\nward audit"

L2_GUIDE_SLUGS = (
    "daily-ai-agent-audit",
    "claude-code-audit",
    "claude-code-overnight-audit",
    "codex-audit",
    "ai-agent-secret-leak-check",
    "ai-agent-command-network-audit",
)


def _extract_article_html(doc_html: str) -> str:
    match = re.search(r"<article\b[^>]*>(.*?)</article>", doc_html, flags=re.DOTALL | re.IGNORECASE)
    if match is None:
        raise AssertionError("missing <article> element")
    return match.group(1)


def _strip_tags(fragment: str) -> str:
    return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", "", fragment))).strip()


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
        if "--since-last" in p and '<span class="flag">--since-last</span>' not in p:
            violations.append("--since-last inside Lidnight note must use <span class=\"flag\">")

    return violations


class L2GuideLinksTests(unittest.TestCase):
    def test_l2_guides_have_lidnight_link_factual_separation_and_no_ward_pro(self) -> None:
        for slug in L2_GUIDE_SLUGS:
            path = DOCS_DIR / slug / "index.html"
            self.assertTrue(path.is_file(), msg=f"missing guide page: {path}")
            raw_html = path.read_text(encoding="utf-8")
            with self.subTest(slug=slug):
                violations = _find_l2_link_violations(raw_html)
                self.assertEqual(violations, [], msg=f"{slug}: {violations}")

    def test_l2_guides_preserve_brew_first_faq_and_json_ld(self) -> None:
        for slug in L2_GUIDE_SLUGS:
            raw_html = (DOCS_DIR / slug / "index.html").read_text(encoding="utf-8")
            article_html = _extract_article_html(raw_html)
            with self.subTest(slug=slug):
                self.assertIn(f"<pre><code>{BREW_TWO_LINE}</code></pre>", article_html)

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
            ("unwrapped_since_last_flag", valid_doc.replace('<span class="flag">--since-last</span>', "--since-last"), True),
        )
        for label, snippet, expect_violation in cases:
            with self.subTest(case=label):
                violations = _find_l2_link_violations(snippet)
                if expect_violation:
                    self.assertTrue(violations, msg=f"expected violation for {label}")
                else:
                    self.assertEqual(violations, [], msg=f"unexpected violations for {label}: {violations}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
