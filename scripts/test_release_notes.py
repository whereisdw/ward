#!/usr/bin/env python3
"""Offline tests validating GitHub Release notes template in scripts/release."""
import pathlib
import re
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
RELEASE_SCRIPT = ROOT / "scripts" / "release"
SCHEME = "https" + "://"
INSTALL_URL = f"{SCHEME}github.com/whereisdw/ward/releases/latest/download/install.sh"
PAGES_URL = f"{SCHEME}whereisdw.github.io/ward/"


class ReleaseNotesTests(unittest.TestCase):
    def _extract_notes(self) -> str:
        self.assertTrue(RELEASE_SCRIPT.is_file(), msg=f"missing release script: {RELEASE_SCRIPT}")
        text = RELEASE_SCRIPT.read_text(encoding="utf-8")
        match = re.search(r"<<NOTES\n(.*?)\nNOTES(?:\n|$)", text, flags=re.DOTALL)
        self.assertIsNotNone(match, msg="missing <<NOTES ... NOTES heredoc in scripts/release")
        assert match is not None
        return match.group(1)

    def test_release_script_is_valid_posix_shell(self) -> None:
        res = subprocess.run(["sh", "-n", str(RELEASE_SCRIPT)], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, msg=f"sh -n failed:\n{res.stderr}")

    def test_release_notes_include_all_three_install_methods_and_landing_link(self) -> None:
        notes = self._extract_notes()
        self.assertIn(f"curl -fsSL {INSTALL_URL} | sh", notes)
        self.assertIn("ward audit", notes)
        self.assertIn("brew install whereisdw/ward/ward", notes)
        self.assertIn("/plugin marketplace add whereisdw/ward", notes)
        self.assertIn("/plugin install ward@ward", notes)
        self.assertIn(PAGES_URL, notes)
        # Unquoted heredoc must escape markdown backticks so sh does not evaluate them.
        self.assertNotRegex(notes, r"(?<!\\)```")


if __name__ == "__main__":
    unittest.main(verbosity=2)
