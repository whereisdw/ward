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
MAIN_RS = ROOT / "src" / "main.rs"
CODEX_PLUGIN_JSON = ROOT / ".codex-plugin" / "plugin.json"
PLUGIN_WINDOW_DOCS = (
    ROOT / "skills" / "ward-audit" / "SKILL.md",
    ROOT / "plugins" / "ward-audit" / "README.md",
    ROOT / "plugins" / "ward-audit" / "skills" / "ward-audit" / "SKILL.md",
)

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
    "composerIcon",
    "defaultPrompt",
)
LOCAL_PATH_FIELDS = ("skills", "hooks", "mcpServers", "apps")
INTERFACE_PATH_FIELDS = ("composerIcon", "logo", "screenshots")
MAX_DEFAULT_PROMPT_ITEMS = 3
MAX_DEFAULT_PROMPT_LEN = 128
UNRELEASED_PRO_RE = re.compile(r"\bward\s+pro\b", re.IGNORECASE)
FORBIDDEN_WRITE_CLAIMS = (
    re.compile(r"\b(?:zero|0)\s+writes?\b", re.IGNORECASE),
    re.compile(r"\bno\s+writes?\b(?!\s+during\s+audit\b)", re.IGNORECASE),
)
STALE_DEFAULT_30_DAY_RE = re.compile(
    r"\b(?:default|standard)\s+30-day\b|\b30-day\s+(?:ward\s+)?audit\b",
    re.IGNORECASE,
)
REDUNDANT_DAYS_7_RE = re.compile(r"\bward\s+audit\s+--days(?:=|\s+)7\b", re.IGNORECASE)
CODEX_SKILL_MD = ROOT / "skills" / "ward-audit" / "SKILL.md"
PIPE_TO_SHELL_RE = re.compile(r"\|\s*(?:ba|z|da|k)?sh\b", re.IGNORECASE)
MUTABLE_LATEST_RE = re.compile(r"releases/latest\b", re.IGNORECASE)
NO_AUTO_INSTALL_RE = re.compile(
    r"\b(?:do\s+not|never)\s+(?:auto[- ]?)?install(?:\s+it)?\s+automatically\b|\bnever\s+auto[- ]?install\b",
    re.IGNORECASE,
)
USER_CONFIRMATION_RE = re.compile(r"\buser\s+confirmation\b", re.IGNORECASE)
FALSE_ALL_PINNED_RE = re.compile(
    r"\b(?:all|every)\s+install(?:ation)?\s+(?:paths?|methods?|options?)\b[^.;:\n]*\bpinned\b",
    re.IGNORECASE,
)
HOMEBREW_PINNED_RE = re.compile(
    r"(?:homebrew|brew\s+install)[^\n]*\bpinned\b|\bpinned\b[^\n]*(?:homebrew|brew\s+install)",
    re.IGNORECASE,
)
LOCAL_BIN_PATH_EXPORT = 'export PATH="$HOME/.local/bin:$PATH"'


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
        prompt_items: list[object] = [default_prompt]
    elif isinstance(default_prompt, list):
        if not default_prompt:
            raise AssertionError("interface.defaultPrompt must be non-empty")
        if len(default_prompt) > MAX_DEFAULT_PROMPT_ITEMS:
            raise AssertionError(
                f"interface.defaultPrompt has {len(default_prompt)} items (max {MAX_DEFAULT_PROMPT_ITEMS})"
            )
        prompt_items = default_prompt
    else:
        raise AssertionError(f"interface.defaultPrompt must be string or list[str]: {default_prompt!r}")

    for idx, prompt in enumerate(prompt_items):
        if not isinstance(prompt, str) or not prompt.strip():
            raise AssertionError(f"interface.defaultPrompt[{idx}] must be a non-empty string: {prompt!r}")
        if len(prompt) > MAX_DEFAULT_PROMPT_LEN:
            raise AssertionError(
                f"interface.defaultPrompt[{idx}] length {len(prompt)} exceeds {MAX_DEFAULT_PROMPT_LEN} chars"
            )

    composer_icon = interface["composerIcon"]
    if not isinstance(composer_icon, str) or not composer_icon.startswith("./"):
        raise AssertionError(
            f"interface.composerIcon must be a relative './' path: {composer_icon!r}"
        )
    repo_root_resolved = repo_root.resolve()
    composer_icon_resolved = (repo_root / composer_icon).resolve()
    try:
        composer_icon_resolved.relative_to(repo_root_resolved)
    except ValueError as exc:
        raise AssertionError(
            f"interface.composerIcon escapes repository root: {composer_icon!r}"
        ) from exc
    if not composer_icon_resolved.is_file():
        raise AssertionError(
            f"interface.composerIcon path does not exist or is not a file: {composer_icon!r}"
        )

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


def validate_plugin_skill_default_window(text: str, *, label: str) -> None:
    """Validate that plugin/skill docs describe the 7-day default and --days 30 lookback."""
    if not re.search(r"\b7-day\s+(?:ward\s+)?audit\b", text, re.IGNORECASE):
        raise AssertionError(f"{label}: missing '7-day ward audit' default window description")
    if "ward audit --days 30" not in text:
        raise AssertionError(f"{label}: missing 'ward audit --days 30' 30-day lookback command")
    for lineno, line in enumerate(text.splitlines(), 1):
        if "--days 30" in line or "--days=30" in line:
            continue
        m = STALE_DEFAULT_30_DAY_RE.search(line)
        if m:
            raise AssertionError(f"{label}:{lineno}: stale 30-day default phrasing {m.group(0)!r}: {line.strip()}")
        m7 = REDUNDANT_DAYS_7_RE.search(line)
        if m7:
            raise AssertionError(f"{label}:{lineno}: redundant --days 7 command {m7.group(0)!r}: {line.strip()}")


def validate_codex_skill_install_safety(
    text: str,
    *,
    cargo_version: str,
    label: str = "skills/ward-audit/SKILL.md",
) -> None:
    """Validate that Codex SKILL.md bans mutable latest/|sh installs, requires confirmation, and pins+verifies Cargo.toml version."""
    m_latest = MUTABLE_LATEST_RE.search(text)
    if m_latest:
        raise AssertionError(f"{label}: mutable release URL forbidden: {m_latest.group(0)!r}")
    m_pipe = PIPE_TO_SHELL_RE.search(text)
    if m_pipe:
        raise AssertionError(f"{label}: shell pipe execution forbidden: {m_pipe.group(0)!r}")
    if "install.sh" in text:
        raise AssertionError(f"{label}: unpinned install.sh installer reference forbidden")
    if "cargo install ward-audit" in text:
        raise AssertionError(f"{label}: ward-0084 forbids 'cargo install ward-audit'")
    if "whereisdw/homebrew-tap" in text:
        raise AssertionError(f"{label}: ward-0085 forbids shared Lidnight tap 'whereisdw/homebrew-tap'")
    m_all_pinned = FALSE_ALL_PINNED_RE.search(text)
    if m_all_pinned:
        raise AssertionError(
            f"{label}: must not claim all install paths are pinned (Homebrew formula tracks latest release): "
            f"{m_all_pinned.group(0)!r}"
        )
    m_brew_pinned = HOMEBREW_PINNED_RE.search(text)
    if m_brew_pinned:
        raise AssertionError(
            f"{label}: Homebrew formula tracks latest release and must not be described as pinned: "
            f"{m_brew_pinned.group(0)!r}"
        )

    if not NO_AUTO_INSTALL_RE.search(text):
        raise AssertionError(f"{label}: must explicitly prohibit automatic installation when ward is missing")
    if not USER_CONFIRMATION_RE.search(text):
        raise AssertionError(f"{label}: must require explicit user confirmation before installing ward")

    tag = f"v{cargo_version}"
    tarball_rel = f"releases/download/{tag}/ward-darwin-arm64.tar.gz"
    sha_rel = f"releases/download/{tag}/ward-darwin-arm64.tar.gz.sha256"
    pinned_cargo = f"cargo install --git {REPO_URL} --tag {tag} --locked"

    for required in (
        "brew install whereisdw/ward/ward",
        "SHA-256",
        tarball_rel,
        sha_rel,
        "shasum -a 256 -c ward-darwin-arm64.tar.gz.sha256",
        "tar -xzf ward-darwin-arm64.tar.gz",
        "install -m 0755 ward",
        LOCAL_BIN_PATH_EXPORT,
        pinned_cargo,
    ):
        if required not in text:
            raise AssertionError(f"{label}: missing required pinned/verified install detail: {required!r}")

    if text.index("shasum -a 256 -c ward-darwin-arm64.tar.gz.sha256") > text.index("tar -xzf ward-darwin-arm64.tar.gz"):
        raise AssertionError(f"{label}: SHA-256 verification must run before tar extraction")
    if text.index("tar -xzf ward-darwin-arm64.tar.gz") > text.index("install -m 0755 ward"):
        raise AssertionError(f"{label}: tar extraction must run before install -m 0755 ward")
    if text.index("install -m 0755 ward") > text.index(LOCAL_BIN_PATH_EXPORT):
        raise AssertionError(f"{label}: {LOCAL_BIN_PATH_EXPORT} guidance must appear after install -m 0755 ward")


class CodexPluginManifestTests(unittest.TestCase):
    def _load_manifest(self) -> dict[str, object]:
        self.assertTrue(CODEX_PLUGIN_JSON.is_file(), msg=f"missing {CODEX_PLUGIN_JSON}")
        data = json.loads(CODEX_PLUGIN_JSON.read_text(encoding="utf-8"))
        self.assertIsInstance(data, dict)
        return data

    def test_codex_plugin_manifest_is_valid_and_matches_repo_facts(self) -> None:
        data = self._load_manifest()
        validate_codex_plugin_manifest(data, repo_root=ROOT, cargo_version=_read_cargo_version())
        iface = data["interface"]
        assert isinstance(iface, dict)
        self.assertEqual(iface["composerIcon"], "./assets/icon.png")

    def test_composer_icon_validation_table(self) -> None:
        base = self._load_manifest()
        cargo_ver = _read_cargo_version()
        missing_sentinel = object()
        cases: tuple[tuple[str, object, bool], ...] = (
            ("valid_assets_icon", "./assets/icon.png", True),
            ("missing_key_fail", missing_sentinel, False),
            ("none_fail", None, False),
            ("empty_string_fail", "", False),
            ("bare_relative_without_dot_slash_fail", "assets/icon.png", False),
            ("absolute_path_fail", "/assets/icon.png", False),
            ("https_url_fail", f"{PAGES_URL}icon.png", False),
            ("parent_relative_fail", "../icon.png", False),
            ("list_value_fail", ["./assets/icon.png"], False),
            ("non_string_value_fail", 123, False),
            ("repo_root_escape_fail", "./../outside.png", False),
            ("nonexistent_relative_path_fail", "./assets/does-not-exist.png", False),
            ("directory_path_fail", "./assets", False),
            ("repo_root_dir_fail", "./", False),
        )
        for label, icon_value, should_pass in cases:
            with self.subTest(case=label):
                mutated = copy.deepcopy(base)
                iface = mutated["interface"]
                assert isinstance(iface, dict)
                if icon_value is missing_sentinel:
                    del iface["composerIcon"]
                else:
                    iface["composerIcon"] = icon_value
                if should_pass:
                    validate_codex_plugin_manifest(mutated, repo_root=ROOT, cargo_version=cargo_ver)
                else:
                    with self.assertRaises(AssertionError):
                        validate_codex_plugin_manifest(mutated, repo_root=ROOT, cargo_version=cargo_ver)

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

    def test_default_prompt_length_and_count_bounds_table(self) -> None:
        base = self._load_manifest()
        cargo_ver = _read_cargo_version()
        cases: tuple[tuple[str, object, bool], ...] = (
            ("single_string_1_char_ok", "a", True),
            ("single_string_128_chars_ok", "a" * 128, True),
            ("list_1_item_ok", ["Run a read-only ward audit."], True),
            ("list_3_items_128_chars_ok", ["a" * 128, "b" * 128, "c" * 128], True),
            ("single_string_129_chars_fail", "a" * 129, False),
            ("single_string_183_chars_fail", "a" * 183, False),
            ("list_item_129_chars_fail", ["a" * 129], False),
            ("list_third_item_129_chars_fail", ["ok", "ok", "a" * 129], False),
            ("list_4_items_fail", ["p1", "p2", "p3", "p4"], False),
            ("whitespace_string_fail", "   ", False),
            ("list_whitespace_item_fail", ["ok", "   "], False),
            ("empty_list_fail", [], False),
            ("list_non_string_item_fail", ["ok", 123], False),
            ("non_string_or_list_fail", 123, False),
        )
        for label, prompt_value, should_pass in cases:
            with self.subTest(case=label):
                mutated = copy.deepcopy(base)
                iface = mutated["interface"]
                assert isinstance(iface, dict)
                iface["defaultPrompt"] = prompt_value
                if should_pass:
                    validate_codex_plugin_manifest(mutated, repo_root=ROOT, cargo_version=cargo_ver)
                else:
                    with self.assertRaises(AssertionError):
                        validate_codex_plugin_manifest(mutated, repo_root=ROOT, cargo_version=cargo_ver)

    def test_plugin_and_skill_docs_match_7_day_default_and_days_30_lookback(self) -> None:
        main_rs = MAIN_RS.read_text(encoding="utf-8")
        self.assertIn("const DEFAULT_DAYS: u64 = 7;", main_rs)
        self.assertIn("const WIDER_HISTORY_DAYS: u64 = 30;", main_rs)
        for path in PLUGIN_WINDOW_DOCS:
            rel = str(path.relative_to(ROOT))
            with self.subTest(doc=rel):
                self.assertTrue(path.is_file(), msg=f"missing plugin/skill doc: {rel}")
                validate_plugin_skill_default_window(path.read_text(encoding="utf-8"), label=rel)

    def test_plugin_skill_default_window_validator_table(self) -> None:
        cases: tuple[tuple[str, str, bool], ...] = (
            (
                "valid_7_day_and_days_30",
                "- Default 7-day ward audit: `ward audit`\n- Wider 30-day lookback: `ward audit --days 30`\n",
                True,
            ),
            (
                "stale_default_30_day",
                "1. Default 30-day audit:\n```sh\nward audit\n```\n- 30-day: `ward audit --days 30`\n",
                False,
            ),
            (
                "stale_standard_30_day",
                "- Default 7-day ward audit: `ward audit`\n- Standard 30-day audit: `ward audit`\n- `ward audit --days 30`\n",
                False,
            ),
            (
                "missing_days_30_command",
                "- Default 7-day ward audit: `ward audit`\n",
                False,
            ),
            (
                "missing_7_day_default",
                "- Wider 30-day lookback: `ward audit --days 30`\n",
                False,
            ),
            (
                "redundant_days_7_command",
                "- Default 7-day ward audit: `ward audit`\n- Shorter: `ward audit --days 7`\n- `ward audit --days 30`\n",
                False,
            ),
        )
        for label, sample, should_pass in cases:
            with self.subTest(case=label):
                if should_pass:
                    validate_plugin_skill_default_window(sample, label=label)
                else:
                    with self.assertRaises(AssertionError):
                        validate_plugin_skill_default_window(sample, label=label)

    def test_codex_skill_install_section_is_pinned_verified_and_requires_confirmation(self) -> None:
        self.assertTrue(CODEX_SKILL_MD.is_file(), msg=f"missing {CODEX_SKILL_MD}")
        validate_codex_skill_install_safety(
            CODEX_SKILL_MD.read_text(encoding="utf-8"),
            cargo_version=_read_cargo_version(),
            label=str(CODEX_SKILL_MD.relative_to(ROOT)),
        )

    def test_codex_skill_install_safety_validator_table(self) -> None:
        ver = _read_cargo_version()
        tag = f"v{ver}"
        valid_doc = (
            "If `ward` is not installed, do not install it automatically — ask for explicit user confirmation.\n"
            "- Homebrew (latest release, formula verifies SHA-256): `brew install whereisdw/ward/ward`\n"
            f"- Archive (pinned to `{tag}`): `curl -fsSLO \"$base/releases/download/{tag}/ward-darwin-arm64.tar.gz\" && "
            f"curl -fsSLO \"$base/releases/download/{tag}/ward-darwin-arm64.tar.gz.sha256\" && "
            "shasum -a 256 -c ward-darwin-arm64.tar.gz.sha256 && "
            "tar -xzf ward-darwin-arm64.tar.gz && "
            "install -m 0755 ward \"$HOME/.local/bin/ward\"`\n"
            f"Then ensure `~/.local/bin` is on `PATH`: `{LOCAL_BIN_PATH_EXPORT}`\n"
            f"- Source (pinned to `{tag}`): `cargo install --git {REPO_URL} --tag {tag} --locked`\n"
        )
        cases: tuple[tuple[str, str, bool], ...] = (
            ("valid_pinned_verified_confirmed", valid_doc, True),
            ("mutable_latest_url", valid_doc + "releases/latest/download/ward-darwin-arm64.tar.gz\n", False),
            ("pipe_to_sh", valid_doc + "curl -fsSL example | sh\n", False),
            ("pipe_to_bash", valid_doc + "curl -fsSL example | bash\n", False),
            ("install_sh_reference", valid_doc + "install.sh\n", False),
            ("missing_no_auto_install", valid_doc.replace("do not install it automatically", "install it"), False),
            ("missing_user_confirmation", valid_doc.replace("user confirmation", "approval"), False),
            ("stale_version_pin", valid_doc.replace(tag, "v0.0.1"), False),
            ("missing_sha256_download", valid_doc.replace(".tar.gz.sha256", ".tar.gz.sig"), False),
            ("missing_shasum_check", valid_doc.replace("shasum -a 256 -c ward-darwin-arm64.tar.gz.sha256", "true"), False),
            (
                "tar_before_shasum",
                valid_doc.replace(
                    "shasum -a 256 -c ward-darwin-arm64.tar.gz.sha256 && tar -xzf ward-darwin-arm64.tar.gz",
                    "tar -xzf ward-darwin-arm64.tar.gz && shasum -a 256 -c ward-darwin-arm64.tar.gz.sha256",
                ),
                False,
            ),
            ("missing_local_bin_path_export", valid_doc.replace(LOCAL_BIN_PATH_EXPORT, ""), False),
            (
                "path_export_before_install",
                f"{LOCAL_BIN_PATH_EXPORT}\n" + valid_doc.replace(LOCAL_BIN_PATH_EXPORT, ""),
                False,
            ),
            (
                "path_export_clobbers_path",
                valid_doc.replace(LOCAL_BIN_PATH_EXPORT, 'export PATH="$HOME/.local/bin"'),
                False,
            ),
            (
                "path_export_wrong_dir",
                valid_doc.replace(LOCAL_BIN_PATH_EXPORT, 'export PATH="$HOME/bin:$PATH"'),
                False,
            ),
            (
                "path_assignment_without_export",
                valid_doc.replace(LOCAL_BIN_PATH_EXPORT, 'PATH="$HOME/.local/bin:$PATH"'),
                False,
            ),
            ("unpinned_cargo_install", valid_doc.replace(f"--tag {tag} --locked", ""), False),
            ("missing_homebrew_formula", valid_doc.replace("brew install whereisdw/ward/ward", "brew install ward"), False),
            ("forbidden_cargo_install_ward_audit", valid_doc + "cargo install ward-audit\n", False),
            ("forbidden_lidnight_homebrew_tap", valid_doc + "whereisdw/homebrew-tap\n", False),
            (
                "false_all_install_paths_pinned",
                f"All install paths below are pinned to `{tag}`.\n" + valid_doc,
                False,
            ),
            (
                "false_every_install_method_pinned",
                f"Every install method below is pinned to `{tag}`.\n" + valid_doc,
                False,
            ),
            (
                "false_homebrew_pinned_claim",
                valid_doc.replace("latest release, formula verifies SHA-256", f"pinned to `{tag}`, SHA-256 verified"),
                False,
            ),
        )
        for label, sample, should_pass in cases:
            with self.subTest(case=label):
                if should_pass:
                    validate_codex_skill_install_safety(sample, cargo_version=ver, label=label)
                else:
                    with self.assertRaises(AssertionError):
                        validate_codex_skill_install_safety(sample, cargo_version=ver, label=label)


if __name__ == "__main__":
    unittest.main(verbosity=2)
