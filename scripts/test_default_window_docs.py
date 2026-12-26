#!/usr/bin/env python3
"""Offline regression tests ensuring public docs describe the 7-day default ward audit window."""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
DOCS_DIR = ROOT / "docs"
README = ROOT / "README.md"

DOC_SUFFIXES = {".html", ".txt", ".svg", ".md"}

FORBIDDEN_DEFAULT_30_PATTERNS = (
    ("last 30 days", re.compile(r"\blast\s+30\s+days\b", re.IGNORECASE)),
    ("30-day", re.compile(r"\b30-day\b", re.IGNORECASE)),
    ("default 30", re.compile(r"\bdefaults?\s+(?:to\s+)?(?:the\s+last\s+)?(?:<code>)?30\b", re.IGNORECASE)),
    ('"days": 30', re.compile(r'"days"\s*:\s*30\b')),
)


def _public_doc_files() -> list[pathlib.Path]:
    files = [README]
    files.extend(
        sorted(p for p in DOCS_DIR.rglob("*") if p.is_file() and p.suffix.lower() in DOC_SUFFIXES)
    )
    return files


class DefaultWindowDocsTests(unittest.TestCase):
    def test_no_default_30_day_claims_in_readme_or_docs(self) -> None:
        violations: list[str] = []
        for path in _public_doc_files():
            rel = path.relative_to(ROOT)
            for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                # Explicit --days 30 examples are allowed.
                if "--days 30" in line or "--days=30" in line:
                    continue
                for label, pattern in FORBIDDEN_DEFAULT_30_PATTERNS:
                    if pattern.search(line):
                        violations.append(f"{rel}:{lineno} ({label}): {line.strip()}")
        self.assertEqual(
            violations,
            [],
            msg="Found stale default 30-day wording in public docs:\n" + "\n".join(violations),
        )

    def test_core_docs_state_7_day_default_window(self) -> None:
        expected_pairs = (
            (README, "last 7 days"),
            (DOCS_DIR / "index.html", "last 7 days"),
            (DOCS_DIR / "llms.txt", "last 7 days"),
            (DOCS_DIR / "llms-full.txt", "last 7 days"),
            (DOCS_DIR / "og-card.svg", "last 7 days"),
            (DOCS_DIR / "homebrew-cli-json-audit" / "index.html", 'default <code>7</code>'),
            (DOCS_DIR / "homebrew-cli-json-audit" / "index.html", '"days": 7'),
        )
        for path, needle in expected_pairs:
            with self.subTest(path=str(path.relative_to(ROOT)), needle=needle):
                self.assertTrue(path.is_file(), msg=f"missing doc file: {path}")
                self.assertIn(needle, path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
