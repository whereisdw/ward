#!/usr/bin/env python3
"""Offline tests validating GitHub Release notes template in scripts/release."""
import pathlib
import re
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
RELEASE_SCRIPT = ROOT / "scripts" / "release"
SCHEME = "https" + "://"
REPO_URL = f"{SCHEME}github.com/whereisdw/ward"
INSTALL_URL = f"{REPO_URL}/releases/latest/download/install.sh"
PAGES_URL = f"{SCHEME}whereisdw.github.io/ward/"


class ReleaseNotesTests(unittest.TestCase):
    def _extract_notes(self) -> str:
        self.assertTrue(RELEASE_SCRIPT.is_file(), msg=f"missing release script: {RELEASE_SCRIPT}")
        text = RELEASE_SCRIPT.read_text(encoding="utf-8")
        match = re.search(r"<<NOTES\n(.*?)\nNOTES(?:\n|$)", text, flags=re.DOTALL)
        self.assertIsNotNone(match, msg="missing <<NOTES ... NOTES heredoc in scripts/release")
        assert match is not None
        return match.group(1)

    def _render_notes_via_sh(self) -> str:
        raw_notes = self._extract_notes()
        res = subprocess.run(
            ["sh", "-c", f"cat <<NOTES\n{raw_notes}\nNOTES"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(res.returncode, 0, msg=f"heredoc expansion failed:\n{res.stderr}")
        return res.stdout

    def test_release_script_is_valid_posix_shell(self) -> None:
        res = subprocess.run(["sh", "-n", str(RELEASE_SCRIPT)], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, msg=f"sh -n failed:\n{res.stderr}")

    def test_release_notes_include_all_install_methods_and_landing_link(self) -> None:
        notes = self._extract_notes()
        # Unquoted heredoc must escape all markdown backticks so sh does not evaluate them.
        self.assertNotRegex(notes, r"(?<!\\)`")

        rendered = self._render_notes_via_sh()
        self.assertIn(f"curl -fsSL {INSTALL_URL} | sh", rendered)
        self.assertIn("ward audit", rendered)
        self.assertIn("brew install whereisdw/ward/ward", rendered)
        self.assertIn("/plugin marketplace add whereisdw/ward", rendered)
        self.assertIn("/plugin install ward@ward", rendered)
        self.assertIn(f"`cargo install --git {REPO_URL}`", rendered)
        self.assertIn(PAGES_URL, rendered)

    def test_release_notes_include_daily_check_and_anonymous_share_guidance(self) -> None:
        rendered = self._render_notes_via_sh()
        self.assertIn("`ward audit --since-last`", rendered)
        self.assertIn("`ward audit --share`", rendered)
        matching_lines = [
            line for line in rendered.splitlines()
            if "--since-last" in line and "--share" in line
        ]
        self.assertEqual(
            len(matching_lines),
            1,
            msg="expected a single 1-line guidance entry covering both --since-last and --share",
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
