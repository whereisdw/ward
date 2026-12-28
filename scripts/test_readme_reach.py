#!/usr/bin/env python3
"""Offline tests validating README.md top-level reach and install links."""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
README_MD = ROOT / "README.md"
SCHEME = "https" + "://"
REPO_URL = f"{SCHEME}github.com/whereisdw/ward"
PAGES_URL = f"{SCHEME}whereisdw.github.io/ward/"
RAYCAST_STORE_URL = f"{SCHEME}raycast.com/dawon_lee/ward-audit"
RAYCAST_URL = f"{SCHEME}github.com/whereisdw/raycast-ward"
BREW_INSTALL = "brew install whereisdw/ward/ward"
ONE_LINE_INSTALL = f"curl -fsSL {REPO_URL}/releases/latest/download/install.sh | sh"
INSPECT_INSTALL_LINK = f"[Inspect install.sh]({REPO_URL}/blob/main/install.sh)"


class ReadmeReachTests(unittest.TestCase):
    def test_readme_top_contains_landing_install_plugin_and_raycast_links(self) -> None:
        text = README_MD.read_text(encoding="utf-8")
        top = "\n".join(text.splitlines()[:15])

        self.assertIn(f"({PAGES_URL})", top)
        self.assertIn("(#install-apple-silicon-macos)", top)
        self.assertIn("(#claude-code-plugin)", top)
        self.assertIn(f"({RAYCAST_STORE_URL})", top)
        self.assertNotIn(
            f"({RAYCAST_URL})",
            top,
            msg="README.md top link should point to the official Raycast Store, not the source repo",
        )
        self.assertIn(BREW_INSTALL, top)
        self.assertIn(ONE_LINE_INSTALL, top)
        self.assertIn(INSPECT_INSTALL_LINK, top)
        self.assertLess(
            top.index(BREW_INSTALL),
            top.index(ONE_LINE_INSTALL),
            msg="README.md top must show Homebrew before curl install",
        )

    def test_readme_first_code_box_is_homebrew_two_lines_with_truthful_note(self) -> None:
        text = README_MD.read_text(encoding="utf-8")
        m = re.search(r"```sh\n(.*?)\n```\n\n([^\n]+)", text, flags=re.DOTALL)
        self.assertIsNotNone(m, msg="README.md missing top sh code block and follow-up line")
        assert m is not None
        code_lines = [line.strip() for line in m.group(1).strip().splitlines()]
        self.assertEqual(
            code_lines,
            [BREW_INSTALL, "ward audit"],
            msg="README.md first code block must be the two copy-pasteable Homebrew lines",
        )
        note = m.group(2)
        self.assertIn("Apple Silicon Macs only.", note)
        self.assertIn("`brew` does not run an audit for you", note)
        self.assertNotIn("`brew` installs only", note)
        self.assertIn(ONE_LINE_INSTALL, note)
        self.assertIn("runs your first audit right away", note)
        self.assertIn(INSPECT_INSTALL_LINK, note)

        install_sec = text.split("## Install (Apple Silicon macOS)", 1)[1].split("## ", 1)[0]
        self.assertIn(
            f"```sh\n{ONE_LINE_INSTALL}\n```",
            install_sec,
            msg="## Install must keep curl in a fenced sh block for GitHub copy button",
        )
        self.assertLessEqual(
            len(text.splitlines()),
            162,
            msg="README.md line count must not grow beyond baseline (162 lines)",
        )

    def test_readme_anchor_targets_and_channel_sections_exist(self) -> None:
        text = README_MD.read_text(encoding="utf-8")

        self.assertIn("## Install (Apple Silicon macOS)", text)
        self.assertIn("### Claude Code plugin", text)
        self.assertIn("/plugin install ward@ward", text)
        self.assertIn("### Raycast extension", text)
        raycast_sec = text.split("### Raycast extension", 1)[1].split("## ", 1)[0]
        self.assertIn(RAYCAST_STORE_URL, raycast_sec)
        self.assertIn(RAYCAST_URL, raycast_sec)
        self.assertLess(
            raycast_sec.index(RAYCAST_STORE_URL),
            raycast_sec.index(RAYCAST_URL),
            msg="### Raycast extension must list the official Raycast Store install before the source repo",
        )
        self.assertIn(
            "gh repo clone whereisdw/raycast-ward && cd raycast-ward && npm install && npm run dev",
            raycast_sec,
        )

    def test_readme_raycast_extension_states_ward_cli_prerequisite_before_store_link(self) -> None:
        text = README_MD.read_text(encoding="utf-8")
        raycast_sec = text.split("### Raycast extension", 1)[1].split("## ", 1)[0]
        self.assertIn("ward CLI", raycast_sec, msg="### Raycast extension must state ward CLI prerequisite")
        self.assertIn(BREW_INSTALL, raycast_sec, msg="### Raycast extension must include brew install whereisdw/ward/ward")
        self.assertIn(RAYCAST_STORE_URL, raycast_sec, msg="### Raycast extension missing Raycast Store URL")
        self.assertLess(
            raycast_sec.index("ward CLI"),
            raycast_sec.index(RAYCAST_STORE_URL),
            msg="### Raycast extension must mention ward CLI before the Raycast Store link",
        )
        self.assertLess(
            raycast_sec.index(BREW_INSTALL),
            raycast_sec.index(RAYCAST_STORE_URL),
            msg="### Raycast extension must show brew install whereisdw/ward/ward before the Raycast Store link",
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
