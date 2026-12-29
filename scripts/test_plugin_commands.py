#!/usr/bin/env python3
"""Offline tests validating shared plugin skills under skills/ (Claude Code, Antigravity, Hermes, skills.sh)."""
import json
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
CARGO_TOML = ROOT / "Cargo.toml"
SKILLS_DIR = ROOT / "skills"
ONE_LINE_INSTALL = "curl -fsSL https://github.com/whereisdw/ward/releases/latest/download/install.sh | sh"
BREW_INSTALL = "brew install whereisdw/ward/ward"
CARGO_GIT_INSTALL = "cargo install --git https://github.com/whereisdw/ward"
UNIFIED_INSTALL_GUIDANCE = (
    f": on Apple Silicon macOS, run `{ONE_LINE_INSTALL}` (or `{BREW_INSTALL}`); "
    f"on other platforms (Intel Mac, Linux), run `{CARGO_GIT_INSTALL}`."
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


def _validate_ward_audit_skill(text: str, *, cargo_version: str) -> None:
    lower = text.lower()
    if "read-only" not in lower:
        raise AssertionError("ward-audit/SKILL.md missing 'read-only'")
    if "zero network" not in lower:
        raise AssertionError("ward-audit/SKILL.md missing 'zero network'")
    if "[masked]" not in text:
        raise AssertionError("ward-audit/SKILL.md missing '[masked]'")
    if "user confirmation" not in lower:
        raise AssertionError("ward-audit/SKILL.md must require explicit user confirmation")
    if ONE_LINE_INSTALL in text or re.search(r"releases/latest\b", text, re.IGNORECASE):
        raise AssertionError("ward-audit/SKILL.md must not use mutable releases/latest installer")
    if re.search(r"\|\s*(?:ba|z|da|k)?sh\b", text, re.IGNORECASE):
        raise AssertionError("ward-audit/SKILL.md must not pipe remote scripts to a shell")
    tag = f"v{cargo_version}"
    for required in (
        BREW_INSTALL,
        f"releases/download/{tag}/ward-darwin-arm64.tar.gz",
        f"releases/download/{tag}/ward-darwin-arm64.tar.gz.sha256",
        "shasum -a 256 -c",
        f"{CARGO_GIT_INSTALL} --tag {tag} --locked",
    ):
        if required not in text:
            raise AssertionError(f"ward-audit/SKILL.md missing required pinned/verified token: {required!r}")
    for forbidden in ("whereisdw/homebrew-tap", "cargo install ward-audit"):
        if forbidden in text:
            raise AssertionError(f"ward-audit/SKILL.md contains forbidden reference: {forbidden!r}")


class PluginCommandsTests(unittest.TestCase):
    def test_audit_daily_share_and_ward_audit_skills_have_frontmatter(self) -> None:
        for name in ("audit", "daily", "share", "ward-audit"):
            path = SKILLS_DIR / name / "SKILL.md"
            self.assertTrue(path.is_file(), msg=f"missing skill file: {path}")
            text = path.read_text(encoding="utf-8")
            self.assertTrue(text.startswith("---\n"), msg=f"{name}/SKILL.md missing YAML frontmatter start")
            parts = text.split("---\n", 2)
            self.assertGreaterEqual(len(parts), 3, msg=f"{name}/SKILL.md missing YAML frontmatter end")
            fm = parts[1]
            self.assertIn(f"name: {name}", fm)
            self.assertIn("description:", fm)
            if name in ("audit", "daily", "share"):
                self.assertIn("argument-hint:", fm)

    def test_antigravity_plugin_manifest_valid_json_and_logo(self) -> None:
        manifest_path = ROOT / ".antigravity-plugin" / "plugin.json"
        self.assertTrue(manifest_path.is_file(), msg=f"missing manifest: {manifest_path}")
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(data.get("name"), "ward")
        self.assertEqual(data.get("displayName"), "ward")
        self.assertTrue(data.get("version"))
        self.assertTrue(data.get("description"))
        prompts = data.get("suggestedPrompts")
        self.assertIsInstance(prompts, list)
        self.assertTrue(1 <= len(prompts) <= 3)
        logo = data.get("logo")
        self.assertTrue(logo and (ROOT / logo).is_file(), msg=f"missing logo asset: {logo}")

    def test_share_command_documents_markdown_option_and_one_line_install(self) -> None:
        share_path = SKILLS_DIR / "share" / "SKILL.md"
        text = share_path.read_text(encoding="utf-8")
        fm = text.split("---\n", 2)[1]

        self.assertIn("--markdown", fm)
        self.assertIn("--since-last", fm)
        self.assertIn("ward audit --share $ARGUMENTS", text)
        self.assertIn("ward audit --share --markdown", text)
        self.assertIn("/ward:share --since-last", text)
        self.assertIn("ward audit --share --since-last", text)
        self.assertIn("checked N/7 days", text)
        self.assertIn(ONE_LINE_INSTALL, text)
        self.assertIn("no file paths", text.lower())
        self.assertIn("raw secret", text.lower())

    def test_daily_command_documents_since_last_and_readme_mentions_it(self) -> None:
        daily_path = SKILLS_DIR / "daily" / "SKILL.md"
        text = daily_path.read_text(encoding="utf-8")
        fm = text.split("---\n", 2)[1]

        self.assertIn("--since-last", fm)
        self.assertIn("--share", fm)
        self.assertIn("ward audit --since-last $ARGUMENTS", text)
        self.assertIn("/ward:daily --share", text)
        self.assertIn("ward audit --share --since-last", text)
        self.assertIn("checked N/7 days", text)
        self.assertIn("last-audit.json", text)
        self.assertIn(ONE_LINE_INSTALL, text)
        self.assertIn("raw secret", text.lower())

        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("/ward:daily", readme)
        self.assertIn("/ward:share", readme)

    def test_audit_command_documents_since_last_and_share_options(self) -> None:
        audit_path = SKILLS_DIR / "audit" / "SKILL.md"
        text = audit_path.read_text(encoding="utf-8")
        fm = text.split("---\n", 2)[1]

        self.assertIn("--since-last", fm)
        self.assertIn("--share", fm)
        self.assertIn("--markdown", fm)
        self.assertIn("ward audit $ARGUMENTS", text)
        self.assertIn("ward audit --since-last", text)
        self.assertIn("ward audit --share", text)
        self.assertIn("--markdown", text)
        self.assertIn("checked N/7 days", text)
        self.assertIn(ONE_LINE_INSTALL, text)
        self.assertIn("no file paths", text.lower())
        self.assertIn("raw secret", text.lower())

    def test_all_commands_provide_unified_platform_install_guidance(self) -> None:
        expected_rerun = {
            "audit": "ward audit $ARGUMENTS",
            "daily": "ward audit --since-last $ARGUMENTS",
            "share": "ward audit --share $ARGUMENTS",
        }
        for name, rerun_cmd in expected_rerun.items():
            text = (SKILLS_DIR / name / "SKILL.md").read_text(encoding="utf-8")
            expected_line = (
                f"- If `ward` is not installed yet, install it by platform and then "
                f"re-run `{rerun_cmd}`{UNIFIED_INSTALL_GUIDANCE}"
            )
            self.assertIn(expected_line, text, msg=f"{name}/SKILL.md missing unified platform install guidance")
            self.assertIn("Apple Silicon macOS", text, msg=f"{name}/SKILL.md missing Apple Silicon macOS label")
            self.assertIn(ONE_LINE_INSTALL, text, msg=f"{name}/SKILL.md missing curl installer")
            self.assertIn(BREW_INSTALL, text, msg=f"{name}/SKILL.md missing Homebrew installer")
            self.assertIn(CARGO_GIT_INSTALL, text, msg=f"{name}/SKILL.md missing cargo install --git fallback (ward-0084)")
            self.assertNotIn(
                "cargo install ward-audit",
                text,
                msg=f"ward-0084: {name}/SKILL.md must guide non-Apple Silicon platforms to cargo install --git",
            )
            self.assertNotIn(
                "whereisdw/homebrew-tap",
                text,
                msg=f"ward-0085: {name}/SKILL.md must not reference shared Lidnight homebrew tap",
            )

    def test_ward_audit_skill_covers_read_only_offline_and_install(self) -> None:
        text = (SKILLS_DIR / "ward-audit" / "SKILL.md").read_text(encoding="utf-8")
        _validate_ward_audit_skill(text, cargo_version=_read_cargo_version())

    def test_ward_audit_skill_validator_table(self) -> None:
        ver = _read_cargo_version()
        tag = f"v{ver}"
        valid = (
            "Read-only local scan with zero network calls and [masked] secrets.\n"
            "If `ward` is not installed, do not install it automatically — ask for explicit user confirmation.\n"
            f"- Homebrew (SHA-256 verified): `{BREW_INSTALL}`\n"
            f"- Archive: `releases/download/{tag}/ward-darwin-arm64.tar.gz` + "
            f"`releases/download/{tag}/ward-darwin-arm64.tar.gz.sha256` + `shasum -a 256 -c`\n"
            f"- Source: `{CARGO_GIT_INSTALL} --tag {tag} --locked`\n"
        )
        cases = (
            ("valid_pinned_confirmed", valid, True),
            ("legacy_curl_pipe_sh", valid + f"{ONE_LINE_INSTALL}\n", False),
            ("mutable_latest_url", valid + "releases/latest/download/ward-darwin-arm64.tar.gz\n", False),
            ("missing_user_confirmation", valid.replace("user confirmation", "ok"), False),
            ("stale_version_tag", valid.replace(tag, "v0.0.1"), False),
            ("missing_sha256_verify", valid.replace("shasum -a 256 -c", "true"), False),
            ("lidnight_homebrew_tap", valid + "whereisdw/homebrew-tap\n", False),
        )
        for label, sample, should_pass in cases:
            with self.subTest(case=label):
                if should_pass:
                    _validate_ward_audit_skill(sample, cargo_version=ver)
                else:
                    with self.assertRaises(AssertionError):
                        _validate_ward_audit_skill(sample, cargo_version=ver)


if __name__ == "__main__":
    unittest.main(verbosity=2)
