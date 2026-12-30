#!/usr/bin/env python3
"""Offline all-0010 tests for landing-page hero write-disclosure surfaces.

Complements scripts/test_truthful_write_claims.py (which enforces the 3-doc
forbidden-phrase regexes and FAQ/README/llms.txt disclosures) without
duplicating its checks, focusing solely on the above-the-fold landing card
surfaces: header .badge, #hero-benefits, and SoftwareApplication.featureList.
"""
import json
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
LANDING_HTML = ROOT / "docs" / "index.html"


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
        self.assertIn("Read-only · nothing leaves your Mac.", benefits_text, msg="#hero-benefits missing concise read-only line")
        for dup_token in ("~/.zshrc", "~/.config/mise/config.toml", "last-audit.json"):
            self.assertNotIn(dup_token, benefits_text, msg=f"#hero-benefits should not duplicate FAQ write disclosure {dup_token!r}")

        faq_match = re.search(r'<section\b[^>]*\bid="faq"[^>]*>(.*?)</section>', html, flags=re.DOTALL)
        self.assertIsNotNone(faq_match, msg="docs/index.html missing #faq section")
        assert faq_match is not None
        faq_text = " ".join(re.sub(r"<[^>]+>", " ", faq_match.group(1)).split())
        for token in ("ward audit", "read-only", "PATH", "~/.zshrc", "~/.config/mise/config.toml", "--since-last", "last-audit.json"):
            self.assertIn(token, faq_text, msg=f"#faq missing write disclosure token {token!r}")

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


if __name__ == "__main__":
    unittest.main(verbosity=2)
