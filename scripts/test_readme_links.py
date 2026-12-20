#!/usr/bin/env python3
"""Offline tests verifying README.md install commands and key links."""
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
README_MD = ROOT / "README.md"
SCHEME = "https" + "://"
REPO_URL = f"{SCHEME}github.com/whereisdw/ward"
PAGES_URL = f"{SCHEME}whereisdw.github.io/ward/"
RAYCAST_URL = f"{SCHEME}github.com/whereisdw/raycast-ward"
LIDNIGHT_BUY_URL = f"{SCHEME}lidnight.app/en/buy/?from=ward"


class ReadmeLinksTests(unittest.TestCase):
    def test_readme_has_cargo_git_install_and_key_links(self) -> None:
        self.assertTrue(README_MD.is_file(), msg=f"missing README: {README_MD}")
        text = README_MD.read_text(encoding="utf-8")
        self.assertIn(f"cargo install --git {REPO_URL}", text)
        self.assertIn("brew install whereisdw/ward/ward", text)
        self.assertIn(f"curl -fsSL {REPO_URL}/releases/latest/download/install.sh | sh", text)
        self.assertIn(PAGES_URL, text)
        self.assertIn("/plugin marketplace add whereisdw/ward", text)
        self.assertIn("/plugin install ward@ward", text)
        self.assertIn(RAYCAST_URL, text)
        self.assertIn(LIDNIGHT_BUY_URL, text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
