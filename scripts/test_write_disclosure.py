#!/usr/bin/env python3
"""Offline all-0010 regression tests for write-disclosure accuracy on landing card & synced docs."""
import json
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
LANDING_HTML = ROOT / "docs" / "index.html"
LLMS_TXT = ROOT / "docs" / "llms.txt"
README_MD = ROOT / "README.md"

UNQUALIFIED_NO_WRITES_RE = re.compile(r"\bno\s+writes?\b(?!\s+during\s+audit\b)", re.IGNORECASE)
ZERO_WRITES_RE = re.compile(r"\b(?:zero|0)\s+writes?\b", re.IGNORECASE)
ONLY_SINCE_LAST_RE = re.compile(r"\bonly\s+(?:ward\s+audit\s+)?--since-last\s+writes\b", re.IGNORECASE)


def _plain_text(path: pathlib.Path) -> str:
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".html":
        text = re.sub(r"<[^>]+>", " ", text)
    return " ".join(text.replace("`", "").split())


class WriteDisclosureTests(unittest.TestCase):
    def test_landing_hero_badge_card_and_feature_list_disclose_writes(self) -> None:
        html = LANDING_HTML.read_text(encoding="utf-8")

        badge_match = re.search(r'<span\s+class="badge">(.*?)</span>', html, flags=re.DOTALL)
        self.assertIsNotNone(badge_match, msg="docs/index.html missing header .badge")
        assert badge_match is not None
        self.assertIn("Read-only audit", badge_match.group(1), msg="header badge must scope read-only to audit")

        benefits_match = re.search(r'<div\s+id="hero-benefits"[^>]*>(.*?)</div>', html, flags=re.DOTALL)
        self.assertIsNotNone(benefits_match, msg="docs/index.html missing #hero-benefits card")
        assert benefits_match is not None
        benefits_text = " ".join(re.sub(r"<[^>]+>", " ", benefits_match.group(1)).split())
        for token in ("ward audit", "read-only", "PATH", "~/.zshrc", "--since-last", "last-audit.json"):
            self.assertIn(token, benefits_text, msg=f"#hero-benefits card missing {token!r}")

        blocks = re.findall(
            r'<script\s+type=["\']application/ld\+json["\']\s*>(.*?)</script>',
            html,
            flags=re.DOTALL | re.IGNORECASE,
        )
        app_blocks = [
            d for d in (json.loads(b) for b in blocks) if isinstance(d, dict) and d.get("@type") == "SoftwareApplication"
        ]
        self.assertEqual(len(app_blocks), 1, msg="expected 1 SoftwareApplication JSON-LD block")
        features = " ".join(app_blocks[0].get("featureList", []))
        for token in ("no writes during audit", "~/.zshrc", "--since-last"):
            self.assertIn(token, features, msg=f"SoftwareApplication featureList missing {token!r}")

    def test_synced_public_docs_forbid_blanket_zero_writes_and_disclose_both_writes(self) -> None:
        for path in (LANDING_HTML, LLMS_TXT, README_MD):
            self.assertTrue(path.is_file(), msg=f"missing public doc: {path}")
            plain = _plain_text(path)
            with self.subTest(doc=path.name):
                self.assertIsNone(
                    ZERO_WRITES_RE.search(plain),
                    msg=f"{path.name} contains blanket 'zero writes'",
                )
                self.assertIsNone(
                    UNQUALIFIED_NO_WRITES_RE.search(plain),
                    msg=f"{path.name} contains unqualified 'no writes'",
                )
                self.assertIsNone(
                    ONLY_SINCE_LAST_RE.search(plain),
                    msg=f"{path.name} contains 'Only --since-last writes' omitting ~/.zshrc",
                )
                self.assertIn("~/.zshrc", plain, msg=f"{path.name} missing ~/.zshrc install PATH disclosure")
                self.assertIn(
                    "~/.local/state/ward/last-audit.json",
                    plain,
                    msg=f"{path.name} missing ~/.local/state/ward/last-audit.json checkpoint disclosure",
                )


if __name__ == "__main__":
    unittest.main(verbosity=2)
