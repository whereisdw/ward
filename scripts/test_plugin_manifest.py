#!/usr/bin/env python3
"""Offline tests validating Claude Code plugin manifests match Cargo.toml and GitHub Pages."""
import json
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
CARGO_TOML = ROOT / "Cargo.toml"
PLUGIN_JSON = ROOT / ".claude-plugin" / "plugin.json"
MARKETPLACE_JSON = ROOT / ".claude-plugin" / "marketplace.json"
SCHEME = "https" + "://"
REPO_URL = f"{SCHEME}github.com/whereisdw/ward"
PAGES_URL = f"{SCHEME}whereisdw.github.io/ward/"


def _read_cargo_version() -> str:
    text = CARGO_TOML.read_text(encoding="utf-8")
    m = re.search(r'^version\s*=\s*"([^"]+)"', text, flags=re.M)
    if not m:
        raise AssertionError("version not found in Cargo.toml")
    return m.group(1)


class PluginManifestTests(unittest.TestCase):
    def test_plugin_json_matches_cargo_version_and_pages_homepage(self) -> None:
        cargo_version = _read_cargo_version()
        data = json.loads(PLUGIN_JSON.read_text(encoding="utf-8"))

        self.assertEqual(data.get("name"), "ward")
        self.assertEqual(data.get("version"), cargo_version)
        self.assertEqual(data.get("homepage"), PAGES_URL)
        self.assertEqual(data.get("repository"), REPO_URL)
        self.assertEqual(data.get("license"), "MIT")

    def test_marketplace_json_matches_cargo_version_and_pages_homepage(self) -> None:
        cargo_version = _read_cargo_version()
        data = json.loads(MARKETPLACE_JSON.read_text(encoding="utf-8"))

        self.assertEqual(data.get("name"), "ward")
        plugins = data.get("plugins")
        self.assertIsInstance(plugins, list)
        ward_entry = next((p for p in plugins if p.get("name") == "ward"), None)
        self.assertIsNotNone(ward_entry, msg="ward entry missing in marketplace.json")
        assert ward_entry is not None
        self.assertEqual(ward_entry.get("source"), "./")
        self.assertEqual(ward_entry.get("version"), cargo_version)
        self.assertEqual(ward_entry.get("homepage"), PAGES_URL)


if __name__ == "__main__":
    unittest.main(verbosity=2)
