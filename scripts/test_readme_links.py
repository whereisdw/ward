#!/usr/bin/env python3
"""Offline tests verifying README.md install commands and key links."""
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
README_MD = ROOT / "README.md"
SCHEME = "https" + "://"
REPO_URL = f"{SCHEME}github.com/whereisdw/ward"
PAGES_URL = f"{SCHEME}whereisdw.github.io/ward/"
RAYCAST_STORE_URL = f"{SCHEME}raycast.com/dawon_lee/ward-audit"
RAYCAST_URL = f"{SCHEME}github.com/whereisdw/raycast-ward"
LIDNIGHT_BUY_URL = f"{SCHEME}lidnight.app/en/buy/?from=ward-audit"


class ReadmeLinksTests(unittest.TestCase):
    def test_readme_has_cargo_git_install_and_key_links(self) -> None:
        self.assertTrue(README_MD.is_file(), msg=f"missing README: {README_MD}")
        text = README_MD.read_text(encoding="utf-8")
        self.assertIn(f"cargo install --git {REPO_URL}", text)
        self.assertIn("brew install whereisdw/ward/ward", text)
        self.assertIn(f"curl -fsSL {REPO_URL}/releases/latest/download/install.sh | sh", text)
        self.assertIn(f"{REPO_URL}/blob/main/install.sh", text)
        self.assertIn(PAGES_URL, text)
        self.assertIn("/plugin marketplace add whereisdw/ward", text)
        self.assertIn("/plugin install ward@ward", text)
        self.assertIn(RAYCAST_STORE_URL, text)
        self.assertIn(RAYCAST_URL, text)
        self.assertLess(
            text.index(RAYCAST_STORE_URL),
            text.index(RAYCAST_URL),
            msg="README.md must list the official Raycast Store URL before the GitHub source repo",
        )
        self.assertIn(LIDNIGHT_BUY_URL, text)

    def test_no_unreleased_ward_pro_claim_and_separate_app_clarity(self) -> None:
        main_rs = (ROOT / "src" / "main.rs").read_text(encoding="utf-8")
        readme = README_MD.read_text(encoding="utf-8")

        for label, content in (("src/main.rs", main_rs), ("README.md", readme)):
            self.assertIn(LIDNIGHT_BUY_URL, content, msg=f"{label} missing Lidnight buy URL")
            self.assertNotIn("ward pro", content.lower(), msg=f"ward-0088: {label} must not promise unreleased ward Pro")
            self.assertIn("free (MIT)", content, msg=f"{label} must state ward is free (MIT)")
            self.assertIn("separate Mac app", content, msg=f"{label} must clarify Lidnight Pro is a separate Mac app")


    def test_readme_links_to_all_seo_guides(self) -> None:
        self.assertTrue(README_MD.is_file(), msg=f"missing README: {README_MD}")
        text = README_MD.read_text(encoding="utf-8")
        self.assertIn("## Guides", text, msg="README.md missing ## Guides section")
        guides_section = text.split("## Guides", 1)[1].split("## ", 1)[0]
        guide_slugs = sorted(p.parent.name for p in (ROOT / "docs").glob("*/index.html"))
        self.assertGreaterEqual(
            len(guide_slugs),
            14,
            msg=f"expected at least 14 guide pages under docs/*/index.html, found {len(guide_slugs)}",
        )
        for slug in guide_slugs:
            guide_file = ROOT / "docs" / slug / "index.html"
            self.assertTrue(guide_file.is_file(), msg=f"missing guide page: {guide_file}")
            url = f"{PAGES_URL}{slug}/"
            self.assertIn(url, guides_section, msg=f"README.md ## Guides missing {url}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
