#!/usr/bin/env python3
"""Offline regression tests for .codex-plugin/plugin.json."""
from __future__ import annotations

import copy
import json
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
CARGO_TOML = ROOT / "Cargo.toml"
CODEX_PLUGIN_JSON = ROOT / ".codex-plugin" / "plugin.json"

REPO_URL = "https://github.com/whereisdw/ward"
PAGES_URL = "https://whereisdw.github.io/ward/"
PRIVACY_URL = f"{REPO_URL}/blob/main/SECURITY.md"
TERMS_URL = f"{REPO_URL}/blob/main/LICENSE"

REQUIRED_TOP_FIELDS = (
    "name",
    "version",
    "description",
    "author",
    "homepage",
    "repository",
    "license",
    "keywords",
    "skills",
    "interface",
)
REQUIRED_INTERFACE_FIELDS = (
    "displayName",
    "shortDescription",
    "longDescription",
    "developerName",
    "category",
    "capabilities",
    "websiteURL",
    "privacyPolicyURL",
    "termsOfServiceURL",
    "defaultPrompt",
)
LOCAL_PATH_FIELDS = ("skills", "hooks", "mcpServers", "apps")
INTERFACE_PATH_FIELDS = ("composerIcon", "logo", "screenshots")
UNRELEASED_PRO_RE = re.compile(r"\bward\s+pro\b", re.IGNORECASE)
FORBIDDEN_WRITE_CLAIMS = (
    re.compile(r"\b(?:zero|0)\s+writes?\b", re.IGNORECASE),
    re.compile(r"\bno\s+writes?\b(?!\s+during\s+audit\b)", re.IGNORECASE),
)


def _read_cargo_version(cargo_toml: pathlib.Path = CARGO_TOML) -> str:
    text = cargo_toml.read_text(encoding="utf-8")
    in_package = False
    for line in text.splitlines():
        sec = re.match(r"^\s*\[([^\]]+)\]\s*$", line)
        if sec:
            in_package = sec.group(1).strip() == "package"
            continue
        if in_package:
            m = re.match(r'^\s*version\s*=\s*"([^"]+)"', line)
            if m:
                return m.group(1)
    raise AssertionError("version not found in [package] of Cargo.toml")


def _collect_strings(obj: object) -> list[str]:
    if isinstance(obj, str):
        return [obj]
    if isinstance(obj, list):
        out: list[str] = []
        for item in obj:
            out.extend(_collect_strings(item))
        return out
    if isinstance(obj, dict):
        out = []
        for val in obj.values():
            out.extend(_collect_strings(val))
        return out
    return []


def validate_codex_plugin_manifest(
    data: dict[str, object],
    *,
    repo_root: pathlib.Path = ROOT,
    cargo_version: str | None = None,
) -> None:
    """Validate .codex-plugin/plugin.json fields, paths, version sync, and read-only claims."""
    if not isinstance(data, dict):
        raise AssertionError("manifest root must be a JSON object")

    for field in REQUIRED_TOP_FIELDS:
        if field not in data or data[field] in (None, "", [], {}):
            raise AssertionError(f"missing or empty required top-level field: {field}")

    expected_version = cargo_version if cargo_version is not None else _read_cargo_version(repo_root / "Cargo.toml")
    if data["name"] != "ward-audit":
        raise AssertionError(f"expected name='ward-audit', got {data['name']!r}")
    if data["version"] != expected_version:
        raise AssertionError(f"manifest version {data['version']!r} != Cargo.toml version {expected_version!r}")
    if data["license"] != "MIT":
        raise AssertionError(f"expected license='MIT', got {data['license']!r}")
    if data["homepage"] != PAGES_URL:
        raise AssertionError(f"expected homepage={PAGES_URL!r}, got {data['homepage']!r}")
    if data["repository"] != REPO_URL:
        raise AssertionError(f"expected repository={REPO_URL!r}, got {data['repository']!r}")

    author = data["author"]
    if not isinstance(author, dict) or not author.get("name") or not author.get("url"):
        raise AssertionError(f"author must be an object with name and url: {author!r}")

    keywords = data["keywords"]
    if not isinstance(keywords, list) or not keywords or not all(isinstance(k, str) and k.strip() for k in keywords):
        raise AssertionError(f"keywords must be a non-empty list of strings: {keywords!r}")

    if data["skills"] != "./skills/":
        raise AssertionError(f"expected skills='./skills/', got {data['skills']!r}")

    for path_field in LOCAL_PATH_FIELDS:
        raw_path = data.get(path_field)
        if raw_path is None:
            continue
        if not isinstance(raw_path, str) or not raw_path.startswith("./"):
            raise AssertionError(f"{path_field} must be a relative './' path: {raw_path!r}")
        resolved = (repo_root / raw_path).resolve()
        if not resolved.exists():
            raise AssertionError(f"{path_field} path does not exist: {raw_path!r}")

    skill_md = repo_root / "skills" / "ward-audit" / "SKILL.md"
    if not skill_md.is_file():
        raise AssertionError(f"expected skill file to exist: {skill_md}")

    interface = data["interface"]
    if not isinstance(interface, dict):
        raise AssertionError("interface must be a JSON object")

    for field in REQUIRED_INTERFACE_FIELDS:
        if field not in interface or interface[field] in (None, "", [], {}):
            raise AssertionError(f"missing or empty required interface field: interface.{field}")

    capabilities = interface["capabilities"]
    if capabilities != ["Read"]:
        raise AssertionError(f"expected interface.capabilities == ['Read'], got {capabilities!r}")

    if interface["websiteURL"] != PAGES_URL:
        raise AssertionError(f"expected interface.websiteURL={PAGES_URL!r}, got {interface['websiteURL']!r}")
    if interface["privacyPolicyURL"] != PRIVACY_URL:
        raise AssertionError(
            f"expected interface.privacyPolicyURL={PRIVACY_URL!r}, got {interface['privacyPolicyURL']!r}"
        )
    if interface["termsOfServiceURL"] != TERMS_URL:
        raise AssertionError(
            f"expected interface.termsOfServiceURL={TERMS_URL!r}, got {interface['termsOfServiceURL']!r}"
        )

    for doc_name in ("SECURITY.md", "LICENSE"):
        if not (repo_root / doc_name).is_file():
            raise AssertionError(f"referenced repository file missing: {doc_name}")

    default_prompt = interface["defaultPrompt"]
    if isinstance(default_prompt, str):
        if not default_prompt.strip():
            raise AssertionError("interface.defaultPrompt must be non-empty")
    elif isinstance(default_prompt, list):
        if not default_prompt or not all(isinstance(p, str) and p.strip() for p in default_prompt):
            raise AssertionError(f"interface.defaultPrompt list must contain non-empty strings: {default_prompt!r}")
    else:
        raise AssertionError(f"interface.defaultPrompt must be string or list[str]: {default_prompt!r}")

    for path_field in INTERFACE_PATH_FIELDS:
        val = interface.get(path_field)
        if val is None:
            continue
        paths = [val] if isinstance(val, str) else val if isinstance(val, list) else []
        for p in paths:
            if isinstance(p, str) and p.startswith("./") and not (repo_root / p).resolve().exists():
                raise AssertionError(f"interface.{path_field} references nonexistent path: {p!r}")

    all_text = " ".join(_collect_strings(data))
    lower_text = all_text.lower()
    if "read-only" not in lower_text:
        raise AssertionError("manifest must state read-only behavior")
    if "zero network" not in lower_text and "no network" not in lower_text:
        raise AssertionError("manifest must state zero/no network behavior")
    if "[masked]" not in all_text:
        raise AssertionError("manifest must state [masked] secret handling")
    if UNRELEASED_PRO_RE.search(all_text):
        raise AssertionError("manifest must not mention unreleased ward Pro")
    for pat in FORBIDDEN_WRITE_CLAIMS:
        m = pat.search(all_text)
        if m:
            raise AssertionError(f"manifest contains disallowed blanket write claim: {m.group(0)!r}")


class CodexPluginManifestTests(unittest.TestCase):
    def _load_manifest(self) -> dict[str, object]:
        self.assertTrue(CODEX_PLUGIN_JSON.is_file(), msg=f"missing {CODEX_PLUGIN_JSON}")
        data = json.loads(CODEX_PLUGIN_JSON.read_text(encoding="utf-8"))
        self.assertIsInstance(data, dict)
        return data

    def test_codex_plugin_manifest_is_valid_and_matches_repo_facts(self) -> None:
        data = self._load_manifest()
        validate_codex_plugin_manifest(data, repo_root=ROOT, cargo_version=_read_cargo_version())

    def test_removing_any_required_top_level_field_fails(self) -> None:
        base = self._load_manifest()
        for field in REQUIRED_TOP_FIELDS:
            with self.subTest(removed=field):
                mutated = copy.deepcopy(base)
                del mutated[field]
                with self.assertRaises(AssertionError):
                    validate_codex_plugin_manifest(mutated, repo_root=ROOT, cargo_version=_read_cargo_version())

    def test_removing_any_required_interface_field_fails(self) -> None:
        base = self._load_manifest()
        for field in REQUIRED_INTERFACE_FIELDS:
            with self.subTest(removed=f"interface.{field}"):
                mutated = copy.deepcopy(base)
                iface = mutated["interface"]
                assert isinstance(iface, dict)
                del iface[field]
                with self.assertRaises(AssertionError):
                    validate_codex_plugin_manifest(mutated, repo_root=ROOT, cargo_version=_read_cargo_version())

    def test_rejects_version_mismatch_write_capability_missing_path_and_unreleased_pro(self) -> None:
        base = self._load_manifest()
        cargo_ver = _read_cargo_version()

        with self.subTest(case="version_mismatch"):
            mutated = copy.deepcopy(base)
            mutated["version"] = "0.0.1"
            with self.assertRaises(AssertionError):
                validate_codex_plugin_manifest(mutated, repo_root=ROOT, cargo_version=cargo_ver)

        with self.subTest(case="write_capability"):
            mutated = copy.deepcopy(base)
            iface = mutated["interface"]
            assert isinstance(iface, dict)
            iface["capabilities"] = ["Read", "Write"]
            with self.assertRaises(AssertionError):
                validate_codex_plugin_manifest(mutated, repo_root=ROOT, cargo_version=cargo_ver)

        with self.subTest(case="nonexistent_local_path"):
            mutated = copy.deepcopy(base)
            mutated["mcpServers"] = "./does-not-exist.json"
            with self.assertRaises(AssertionError):
                validate_codex_plugin_manifest(mutated, repo_root=ROOT, cargo_version=cargo_ver)

        with self.subTest(case="unreleased_ward_pro"):
            mutated = copy.deepcopy(base)
            mutated["description"] = f"{mutated['description']} Upgrade to ward Pro."
            with self.assertRaises(AssertionError):
                validate_codex_plugin_manifest(mutated, repo_root=ROOT, cargo_version=cargo_ver)


if __name__ == "__main__":
    unittest.main(verbosity=2)
