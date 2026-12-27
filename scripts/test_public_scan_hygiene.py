#!/usr/bin/env python3
"""Public registry scan hygiene regression tests for ward."""

from pathlib import Path
import re
import subprocess
import unittest


REPO_ROOT = Path(__file__).resolve().parent.parent
SECURITY_MD = REPO_ROOT / "SECURITY.md"
REPORTING_URL = "https://github.com/whereisdw/ward/security/advisories/new"

# Assemble PEM header/footer patterns at runtime so this test file itself
# never contains a literal private key marker.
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

        # Must not contain email addresses or unkeepable SLA/bounty/certification promises.
        self.assertNotIn("@", text)
        for forbidden in ("bounty", "reward", "sla", "within 24", "within 48", "business days", "soc 2", "iso 27001"):
            self.assertNotIn(forbidden, lower)


if __name__ == "__main__":
    unittest.main()
