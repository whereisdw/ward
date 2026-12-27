#!/usr/bin/env python3
"""Offline regression tests ensuring public docs describe the 7-day default ward audit window."""
import pathlib
import re
import struct
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
DOCS_DIR = ROOT / "docs"
README = ROOT / "README.md"
OG_CARD_SVG = DOCS_DIR / "og-card.svg"
OG_CARD_PNG = DOCS_DIR / "og-card.png"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"

DOC_SUFFIXES = {".html", ".txt", ".svg", ".md"}

FORBIDDEN_DEFAULT_30_PATTERNS = (
    ("last 30 days", re.compile(r"\blast\s+30\s+days\b", re.IGNORECASE)),
    ("30-day", re.compile(r"\b30-day\b", re.IGNORECASE)),
    ("default 30", re.compile(r"\bdefaults?\s+(?:to\s+)?(?:the\s+last\s+)?(?:<code>)?30\b", re.IGNORECASE)),
    ('"days": 30', re.compile(r'"days"\s*:\s*30\b')),
)

REDUNDANT_7_DAY_COMMENT_RE = re.compile(
    r"ward\s+audit\s+--days\s+7\b[^\n]*#\s*(?:scan|review)\s+the\s+(?:last|past)\s+7\s+days\b",
    re.IGNORECASE,
)


def _public_doc_files() -> list[pathlib.Path]:
    files = [README]
    files.extend(
        sorted(p for p in DOCS_DIR.rglob("*") if p.is_file() and p.suffix.lower() in DOC_SUFFIXES)
    )
    return files


_FLAG_SPAN_RE = re.compile(r'<span\s+class="[^"]*\bflag\b[^"]*">([^<]*)</span>')


def _find_line_violations(line: str) -> list[str]:
    plain = _FLAG_SPAN_RE.sub(r"\1", line)
    if "--days 30" in plain or "--days=30" in plain:
        return []
    hits = [label for label, pattern in FORBIDDEN_DEFAULT_30_PATTERNS if pattern.search(plain)]
    if REDUNDANT_7_DAY_COMMENT_RE.search(plain):
        hits.append("redundant --days 7 comment")
    return hits


class DefaultWindowDocsTests(unittest.TestCase):
    def test_violation_detector_table(self) -> None:
        cases = (
            ("default_last_30_days", "ward audit  # last 30 days (read-only)", True),
            ("default_30_day_scan", "# Read-only 30-day local scan", True),
            ("default_30_json", '  "days": 30,', True),
            ("default_30_prose", "defaults to the last 30 days", True),
            ("default_30_code_tag", "default <code>30</code>", True),
            ("redundant_days_7_scan", "ward audit --days 7  # scan the last 7 days", True),
            ("redundant_days_7_review", "ward audit --days 7  # review the past 7 days", True),
            ("explicit_days_30_allowed", "ward audit --days 30  # scan the last 30 days", False),
            ("explicit_days_7_with_30_hint", "ward audit --days 7  # explicit window (or --days 30 for 30 days)", False),
            ("default_7_days_clean", "ward audit  # scan the last 7 days (read-only)", False),
        )
        for name, sample, expect_violation in cases:
            with self.subTest(case=name):
                hits = _find_line_violations(sample)
                self.assertEqual(bool(hits), expect_violation, msg=f"{sample!r} -> {hits}")

    def test_no_default_30_day_claims_or_redundant_days_7_comments(self) -> None:
        violations: list[str] = []
        for path in _public_doc_files():
            rel = path.relative_to(ROOT)
            for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                for label in _find_line_violations(line):
                    violations.append(f"{rel}:{lineno} ({label}): {line.strip()}")
        self.assertEqual(
            violations,
            [],
            msg="Found stale default 30-day wording or redundant --days 7 comment in public docs:\n"
            + "\n".join(violations),
        )

    def test_core_docs_state_7_day_default_window_and_og_card_valid(self) -> None:
        expected_pairs = (
            (README, "last 7 days"),
            (DOCS_DIR / "index.html", "last 7 days"),
            (DOCS_DIR / "llms.txt", "last 7 days"),
            (DOCS_DIR / "llms-full.txt", "last 7 days"),
            (OG_CARD_SVG, "last 7 days"),
            (DOCS_DIR / "homebrew-cli-json-audit" / "index.html", "default <code>7</code>"),
            (DOCS_DIR / "homebrew-cli-json-audit" / "index.html", '"days": 7'),
        )
        for path, needle in expected_pairs:
            with self.subTest(path=str(path.relative_to(ROOT)), needle=needle):
                self.assertTrue(path.is_file(), msg=f"missing doc file: {path}")
                self.assertIn(needle, path.read_text(encoding="utf-8"))

        svg_text = OG_CARD_SVG.read_text(encoding="utf-8")
        self.assertEqual(svg_text.count("last 7 days"), 2, msg="og-card.svg must show last 7 days in header and output")
        self.assertNotIn("last 30 days", svg_text)

        self.assertTrue(OG_CARD_PNG.is_file(), msg=f"missing OG PNG: {OG_CARD_PNG}")
        png_bytes = OG_CARD_PNG.read_bytes()
        self.assertTrue(png_bytes.startswith(PNG_MAGIC), msg="docs/og-card.png is not a valid PNG")
        self.assertGreaterEqual(len(png_bytes), 5000, msg="docs/og-card.png unexpectedly small")
        width, height = struct.unpack(">II", png_bytes[16:24])
        self.assertEqual((width, height), (1200, 630), msg=f"unexpected docs/og-card.png size: {width}x{height}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
