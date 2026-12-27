#!/usr/bin/env python3
"""Public registry scan hygiene regression tests for ward."""

from pathlib import Path
import re
import subprocess
import unittest


REPO_ROOT = Path(__file__).resolve().parent.parent
SECURITY_MD = REPO_ROOT / "SECURITY.md"
REPORTING_URL = "https://github.com/whereisdw/ward/security/advisories/new"

# Assemble PEM header/footer and token assignment patterns at runtime so this
# test file itself never contains a literal scanner-matching fixture.
LITERAL_PEM_RE = re.compile(
    "".join(
        (
            "-----",
            "(?:BEGIN|END) ",
            r"(?:[A-Z0-9]+ )*",
            "PRIVATE KEY",
            "-----",
        )
    )
)

HARDCODED_TOKEN_RE = re.compile(
    "".join(
        (
            "tok",
            "en",
            r"\s*[=:]\s*",
            r"""["']([^\s"']{8,})""",
        )
    ),
    re.IGNORECASE,
)


def tracked_source_files() -> list[Path]:
    out = subprocess.check_output(
        ["git", "ls-files", "--", "*.rs", "*.py"],
        cwd=REPO_ROOT,
        text=True,
    )
    return [REPO_ROOT / rel for rel in out.splitlines() if rel.strip()]


class PublicScanHygieneTests(unittest.TestCase):
    def test_literal_pem_detector_cases(self) -> None:
        cases = [
            ("generic", "".join(("-----BEGIN ", "PRIVATE KEY-----")), True),
            ("rsa", "".join(("-----BEGIN ", "RSA PRIVATE KEY-----")), True),
            ("ec", "".join(("-----BEGIN ", "EC PRIVATE KEY-----")), True),
            ("openssh", "".join(("-----BEGIN ", "OPENSSH PRIVATE KEY-----")), True),
            ("encrypted", "".join(("-----BEGIN ", "ENCRYPTED PRIVATE KEY-----")), True),
            ("footer", "".join(("-----END ", "RSA PRIVATE KEY-----")), True),
            ("runtime_concat", '["-----BEGIN ", "RSA PRIVATE KEY-----"].concat()', False),
            ("regex_class", 'r"-----BEGIN [A-Z ]*PRIVATE KEY-----"', False),
        ]
        for label, sample, expected in cases:
            with self.subTest(case=label):
                self.assertEqual(bool(LITERAL_PEM_RE.search(sample)), expected)

    def test_hardcoded_token_detector_cases(self) -> None:
        tok = "tok" + "en"
        cases = [
            ("long_label_eq", f'message_{tok}="ward_sandbox_label_1"', True),
            ("exact_8_eq", f'api_{tok}="abcdefgh"', True),
            ("upper_colon_single", f"{tok.upper()}: '12345678'", True),
            ("spaced_eq", f'{tok} = "longvalue9"', True),
            ("short_lbl_1", f'message_{tok}="lbl_1"', False),
            ("short_7_chars", f'{tok}="1234567"', False),
            ("contains_space", f'{tok}="two words here"', False),
        ]
        for label, sample, expected in cases:
            with self.subTest(case=label):
                self.assertEqual(bool(HARDCODED_TOKEN_RE.search(sample)), expected)

    def test_no_literal_private_key_headers_in_tracked_rs_and_py(self) -> None:
        files = tracked_source_files()
        self.assertGreater(len(files), 0)
        findings: list[str] = []
        for path in files:
            text = path.read_text(encoding="utf-8", errors="replace")
            for lineno, line in enumerate(text.splitlines(), start=1):
                if LITERAL_PEM_RE.search(line):
                    rel = path.relative_to(REPO_ROOT)
                    findings.append(f"{rel}:{lineno}")
        self.assertEqual(
            findings,
            [],
            f"Found literal private key header/footer in tracked source files: {findings}",
        )

    def test_no_hardcoded_token_assignments_in_tracked_rs_and_py(self) -> None:
        files = tracked_source_files()
        self.assertGreater(len(files), 0)
        findings: list[str] = []
        for path in files:
            text = path.read_text(encoding="utf-8", errors="replace")
            for lineno, line in enumerate(text.splitlines(), start=1):
                if HARDCODED_TOKEN_RE.search(line):
                    rel = path.relative_to(REPO_ROOT)
                    findings.append(f"{rel}:{lineno}")
        self.assertEqual(
            findings,
            [],
            f"Found hardcoded token-like assignment in tracked source files: {findings}",
        )

    def test_security_md_present_and_hygienic(self) -> None:
        self.assertTrue(SECURITY_MD.is_file(), "SECURITY.md must exist at repo root")
        text = SECURITY_MD.read_text(encoding="utf-8")
        lines = text.splitlines()
        self.assertLessEqual(len(lines), 40, f"SECURITY.md too long: {len(lines)} lines")
        self.assertIn(REPORTING_URL, text)

        lower = text.lower()
        self.assertIn("latest release", lower)
        self.assertIn("session logs", lower)
        self.assertIn("real secrets", lower)
        self.assertIn("ward audit", lower)
        self.assertIn("read-only", lower)

        # Must not contain email addresses, unkeepable promises, or non-existent guard claims.
        self.assertNotIn("@", text)
        for forbidden in (
            "bounty",
            "reward",
            "sla",
            "within 24",
            "within 48",
            "business days",
            "soc 2",
            "iso 27001",
            "static guard",
            "path/command guards",
        ):
            self.assertNotIn(forbidden, lower)


if __name__ == "__main__":
    unittest.main()
