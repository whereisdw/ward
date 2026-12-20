#!/usr/bin/env python3
"""Offline tests validating README.md top-level reach and install links."""
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
README_MD = ROOT / "README.md"
SCHEME = "https" + "://"
PAGES_URL = f"{SCHEME}whereisdw.github.io/ward/"
RAYCAST_URL = f"{SCHEME}github.com/whereisdw/raycast-ward"
ONE_LINE_INSTALL = f"curl -fsSL {SCHEME}github.com/whereisdw/ward/releases/latest/download/install.sh | sh"


class ReadmeReachTests(unittest.TestCase):
    def test_readme_top_contains_landing_install_plugin_and_raycast_links(self) -> None:
        text = README_MD.read_text(encoding="utf-8")
        top = "\n".join(text.splitlines()[:15])

        self.assertIn(f"({PAGES_URL})", top)
        self.assertIn("(#install-apple-silicon-macos)", top)
        self.assertIn("(#claude-code-plugin)", top)
        self.assertIn(f"({RAYCAST_URL})", top)
        self.assertIn(ONE_LINE_INSTALL, top)

    def test_readme_anchor_targets_and_channel_sections_exist(self) -> None:
        text = README_MD.read_text(encoding="utf-8")

        self.assertIn("## Install (Apple Silicon macOS)", text)
        self.assertIn("### Claude Code plugin", text)
        self.assertIn("/plugin install ward@ward", text)
        self.assertIn(RAYCAST_URL, text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
