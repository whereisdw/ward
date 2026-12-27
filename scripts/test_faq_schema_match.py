#!/usr/bin/env python3
"""Offline regression test ensuring FAQPage JSON-LD matches visible #faq text across all docs guides."""

from __future__ import annotations

import html as html_lib
import json
import pathlib
import re
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
DOCS_DIR = ROOT / "docs"

_JSON_LD_RE = re.compile(
    r'<script\s+type=["\']application/ld\+json["\']\s*>(.*?)</script>',
    flags=re.DOTALL | re.IGNORECASE,
)
_FAQ_SECTION_RE = re.compile(
    r'<section\b[^>]*\bid=["\']faq["\'][^>]*>(.*?)</section>',
    flags=re.DOTALL | re.IGNORECASE,
)


def normalize_html_text(raw_html: str) -> str:
    """Strip HTML tags, unescape HTML entities, and collapse whitespace."""
    return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", "", raw_html))).strip()


def normalize_schema_text(raw_text: str) -> str:
    """Collapse whitespace in plain-text JSON-LD strings without stripping literal angle brackets."""
    return re.sub(r"\s+", " ", raw_text).strip()


def extract_faq_page_blocks(doc_html: str) -> list[dict]:
    """Return all FAQPage JSON-LD objects declared in a guide HTML document."""
    faq_blocks: list[dict] = []
    for raw_block in _JSON_LD_RE.findall(doc_html):
        data = json.loads(raw_block)
        if isinstance(data, dict) and data.get("@type") == "FAQPage":
            faq_blocks.append(data)
    return faq_blocks


def check_page_faq_schema_match(doc_html: str, page_label: str) -> tuple[bool, list[str]]:
    """Verify every FAQPage JSON-LD question and answer appears verbatim in #faq.

    Returns (has_faq_page, violations).
    """
    faq_blocks = extract_faq_page_blocks(doc_html)
    if not faq_blocks:
        return False, []

    violations: list[str] = []
    m_sec = _FAQ_SECTION_RE.search(doc_html)
    if m_sec is None:
        return True, [f"{page_label}: has FAQPage JSON-LD but is missing <section id=\"faq\">"]

    faq_plain = normalize_html_text(m_sec.group(1))
    for block_idx, faq_block in enumerate(faq_blocks, 1):
        entities = faq_block.get("mainEntity")
        if not isinstance(entities, list) or not entities:
            violations.append(f"{page_label}: FAQPage block #{block_idx} has empty mainEntity")
            continue
        for qa_idx, entry in enumerate(entities, 1):
            if not isinstance(entry, dict):
                violations.append(f"{page_label}: FAQPage Q#{qa_idx} is not an object")
                continue
            q_text = normalize_schema_text(str(entry.get("name", "")))
            ans_obj = entry.get("acceptedAnswer")
            a_text = normalize_schema_text(
                str(ans_obj.get("text", "")) if isinstance(ans_obj, dict) else ""
            )
            if not q_text:
                violations.append(f"{page_label}: FAQPage Q#{qa_idx} has empty name")
            elif q_text not in faq_plain:
                violations.append(
                    f"{page_label}: FAQPage Q#{qa_idx} missing from #faq: {q_text!r}"
                )
            if not a_text:
                violations.append(f"{page_label}: FAQPage A#{qa_idx} has empty acceptedAnswer.text")
            elif a_text not in faq_plain:
                violations.append(
                    f"{page_label}: FAQPage A#{qa_idx} missing from #faq: {a_text!r}"
                )
    return True, violations


def check_docs_faq_schema_match(docs_dir: pathlib.Path) -> tuple[int, list[str]]:
    """Scan docs/*/index.html and verify all FAQPage schemas match their visible #faq text."""
    faq_page_count = 0
    violations: list[str] = []
    for path in sorted(docs_dir.glob("*/index.html")):
        label = f"{path.parent.name}/{path.name}"
        has_faq, page_violations = check_page_faq_schema_match(
            path.read_text(encoding="utf-8"),
            label,
        )
        if has_faq:
            faq_page_count += 1
            violations.extend(page_violations)
    if faq_page_count == 0:
        violations.append(f"{docs_dir}: found 0 FAQPage guides under */index.html")
    return faq_page_count, violations


class FaqSchemaMatchTests(unittest.TestCase):
    def test_all_docs_guides_faq_page_matches_visible_faq_section(self) -> None:
        faq_page_count, violations = check_docs_faq_schema_match(DOCS_DIR)
        self.assertGreater(faq_page_count, 0, msg="expected at least 1 guide with FAQPage JSON-LD")
        self.assertEqual(violations, [], msg="\n".join(violations))

    def test_mismatched_answer_and_zero_faq_pages_fail(self) -> None:
        matching_html = """<!doctype html>
<html>
<head>
  <script type="application/ld+json">
  {
    "@context": "https://schema.org",
    "@type": "FAQPage",
    "mainEntity": [
      {
        "@type": "Question",
        "name": "How do I run ward audit?",
        "acceptedAnswer": {
          "@type": "Answer",
          "text": "Run ward audit --days <7|30|90> for a read-only local scan."
        }
      }
    ]
  }
  </script>
</head>
<body>
  <section id="faq">
    <h2>Frequently asked questions</h2>
    <p><strong>How do I run <code>ward audit</code>?</strong><br>
    Run <code>ward audit --days &lt;7|30|90&gt;</code> for a <strong>read-only</strong> local scan.</p>
  </section>
</body>
</html>
"""
        mismatched_answer_html = matching_html.replace(
            "Run ward audit --days <7|30|90> for a read-only local scan.",
            "Run ward audit --days <7|30|90> for an altered summary.",
        )
        mismatched_question_html = matching_html.replace(
            '"name": "How do I run ward audit?"',
            '"name": "How do I install ward?"',
        )
        no_faq_schema_html = """<!doctype html>
<html>
<head><title>Guide without FAQPage</title></head>
<body><section id="faq"><p>Visible only</p></section></body>
</html>
"""

        with tempfile.TemporaryDirectory(prefix="ward-faq-match-") as td:
            base = pathlib.Path(td)

            # 1. Valid guide with tags, entities, and whitespace differences passes
            ok_dir = base / "ok"
            (ok_dir / "demo").mkdir(parents=True)
            (ok_dir / "demo" / "index.html").write_text(matching_html, encoding="utf-8")
            count, violations = check_docs_faq_schema_match(ok_dir)
            self.assertEqual(count, 1)
            self.assertEqual(violations, [])

            # 2. Synthetic guide with one intentionally different answer fails
            bad_ans_dir = base / "bad-answer"
            (bad_ans_dir / "demo").mkdir(parents=True)
            (bad_ans_dir / "demo" / "index.html").write_text(mismatched_answer_html, encoding="utf-8")
            count, violations = check_docs_faq_schema_match(bad_ans_dir)
            self.assertEqual(count, 1)
            self.assertEqual(len(violations), 1, msg=f"expected 1 answer violation, got {violations}")
            self.assertIn("A#1", violations[0])

            # 3. Synthetic guide with one intentionally different question fails
            bad_q_dir = base / "bad-question"
            (bad_q_dir / "demo").mkdir(parents=True)
            (bad_q_dir / "demo" / "index.html").write_text(mismatched_question_html, encoding="utf-8")
            count, violations = check_docs_faq_schema_match(bad_q_dir)
            self.assertEqual(count, 1)
            self.assertEqual(len(violations), 1, msg=f"expected 1 question violation, got {violations}")
            self.assertIn("Q#1", violations[0])

            # 4. Directory with 0 FAQPage guides fails
            zero_dir = base / "zero"
            (zero_dir / "demo").mkdir(parents=True)
            (zero_dir / "demo" / "index.html").write_text(no_faq_schema_html, encoding="utf-8")
            count, violations = check_docs_faq_schema_match(zero_dir)
            self.assertEqual(count, 0)
            self.assertTrue(violations, msg="expected failure when 0 FAQPage guides are found")


if __name__ == "__main__":
    unittest.main(verbosity=2)
