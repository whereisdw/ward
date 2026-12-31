#!/usr/bin/env python3
"""Offline tests validating Claude Code and Antigravity plugin manifests match Cargo.toml and GitHub Pages."""
import json
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
CARGO_TOML = ROOT / "Cargo.toml"
PLUGIN_JSON = ROOT / ".claude-plugin" / "plugin.json"
MARKETPLACE_JSON = ROOT / ".claude-plugin" / "marketplace.json"
ANTIGRAVITY_PLUGIN_JSON = ROOT / ".antigravity-plugin" / "plugin.json"
SCHEME = "https" + "://"
REPO_URL = f"{SCHEME}github.com/whereisdw/ward"
PAGES_URL = f"{SCHEME}whereisdw.github.io/ward/"


def _read_cargo_version() -> str:
    text = CARGO_TOML.read_text(encoding="utf-8")
    m = re.search(r'^version\s*=\s*"([^"]+)"', text, flags=re.M)
    if not m:
        raise AssertionError("version not found in Cargo.toml")
    return m.group(1)


def _version_tuple(version: str) -> tuple[int, int, int]:
    m = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", version)
    if not m:
        raise AssertionError(f"not a MAJOR.MINOR.PATCH version: {version!r}")
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)))


def _check_manifest_versions(
    plugin: str,
    marketplace: str,
    antigravity: str,
    cargo: str,
) -> None:
    """Manifests may lag Cargo (directory review) but must agree and never lead it."""
    if _version_tuple(plugin) != _version_tuple(marketplace):
        raise AssertionError(f"plugin.json {plugin} != marketplace.json {marketplace}")
    if _version_tuple(plugin) != _version_tuple(antigravity):
        raise AssertionError(
            f"plugin.json {plugin} != .antigravity-plugin/plugin.json {antigravity}"
        )
    if _version_tuple(plugin) > _version_tuple(cargo):
        raise AssertionError(f"manifest {plugin} is ahead of Cargo {cargo}")


class PluginManifestTests(unittest.TestCase):
    def test_manifest_versions_agree_and_do_not_lead_cargo(self) -> None:
        plugin = json.loads(PLUGIN_JSON.read_text(encoding="utf-8"))["version"]
        plugins = json.loads(MARKETPLACE_JSON.read_text(encoding="utf-8"))["plugins"]
        marketplace = next(p for p in plugins if p.get("name") == "ward")["version"]
        antigravity = json.loads(ANTIGRAVITY_PLUGIN_JSON.read_text(encoding="utf-8"))["version"]
        _check_manifest_versions(plugin, marketplace, antigravity, _read_cargo_version())

    def test_version_check_rejects_lead_and_mismatch(self) -> None:
        _check_manifest_versions("0.1.9", "0.1.9", "0.1.9", "0.1.10")
        _check_manifest_versions("0.1.10", "0.1.10", "0.1.10", "0.1.10")
        for bad in (
            ("0.1.11", "0.1.11", "0.1.11", "0.1.10"),
            ("0.2.0", "0.2.0", "0.2.0", "0.1.99"),
            ("0.1.9", "0.1.10", "0.1.9", "0.1.10"),
            ("0.1.10", "0.1.10", "0.1.9", "0.1.10"),
            ("0.1.10", "0.1.10", "0.1.11", "0.1.10"),
        ):
            with self.subTest(bad=bad), self.assertRaises(AssertionError):
                _check_manifest_versions(*bad)

    def test_plugin_json_identity_and_pages_homepage(self) -> None:
        data = json.loads(PLUGIN_JSON.read_text(encoding="utf-8"))

        self.assertEqual(data.get("name"), "ward")
        self.assertEqual(data.get("homepage"), PAGES_URL)
        self.assertEqual(data.get("repository"), REPO_URL)
        self.assertEqual(data.get("license"), "MIT")

    def test_antigravity_plugin_json_identity_and_pages_homepage(self) -> None:
        data = json.loads(ANTIGRAVITY_PLUGIN_JSON.read_text(encoding="utf-8"))

        self.assertEqual(data.get("name"), "ward")
        self.assertEqual(data.get("displayName"), "ward")
        self.assertEqual(data.get("homepage"), PAGES_URL)
        self.assertEqual(data.get("repository"), REPO_URL)
        self.assertEqual(data.get("license"), "MIT")

    def test_marketplace_json_entry_and_pages_homepage(self) -> None:
        data = json.loads(MARKETPLACE_JSON.read_text(encoding="utf-8"))

        self.assertEqual(data.get("name"), "ward")
        plugins = data.get("plugins")
        self.assertIsInstance(plugins, list)
        ward_entry = next((p for p in plugins if p.get("name") == "ward"), None)
        self.assertIsNotNone(ward_entry, msg="ward entry missing in marketplace.json")
        assert ward_entry is not None
        self.assertEqual(ward_entry.get("source"), "./")
        self.assertEqual(ward_entry.get("homepage"), PAGES_URL)


if __name__ == "__main__":
    unittest.main(verbosity=2)
