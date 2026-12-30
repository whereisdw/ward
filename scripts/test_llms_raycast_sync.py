#!/usr/bin/env python3
"""Verify docs/llms.txt and docs/llms-full.txt Raycast Store & mise/Cargo symlink sync."""

from __future__ import annotations

import pathlib
import re
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
LLMS_TXT_PATH = REPO_ROOT / "docs" / "llms.txt"
LLMS_FULL_PATH = REPO_ROOT / "docs" / "llms-full.txt"

SCHEME = "https://"
RAYCAST_STORE_URL = f"{SCHEME}raycast.com/dawon_lee/ward-audit"
RAYCAST_GUIDE_URL = f"{SCHEME}whereisdw.github.io/ward/raycast-ai-agent-audit/"


def _find_raycast_install_violations(line: str) -> list[str]:
    violations: list[str] = []
    if RAYCAST_STORE_URL not in line:
        return ["missing_store_url"]
    before_store = line.split(RAYCAST_STORE_URL, 1)[0]
    before_lower = before_store.lower()
    if not ("ward cli" in before_lower and "first" in before_lower):
        violations.append("missing_or_late_cli_prereq")
    if "one click" not in line.lower():
        violations.append("missing_one_click_phrase")
    if not (
        "mise" in before_lower
        and "symlink" in before_lower
        and "~/.local/bin/ward" in before_store
    ):
        violations.append("missing_or_late_mise_symlink_prereq")
    if re.search(r"\bmise\s+or\s+cargo\b|\bcargo\b[^;.)]*\bsymlink\b|symlink[^;.)]*~/\.cargo/bin/ward", before_lower):
        violations.append("false_cargo_symlink_prereq")
    if "~/.cargo/bin/ward" not in before_store:
        violations.append("missing_cargo_auto_detect_path")
    elif not re.search(r"~/\.cargo/bin/ward[^;.)]*(?:detected automatically|auto-detected)", before_lower) or re.search(
        r"~/\.cargo/bin/ward[^;.)]*\b(?:not|never|aren't|isn't)\s+(?:detected automatically|auto-detected)",
        before_lower,
    ):
        violations.append("missing_cargo_auto_detect")
    return violations


def _find_guide7_violations(line: str) -> list[str]:
    violations: list[str] = []
    if RAYCAST_GUIDE_URL not in line:
        violations.append("missing_guide_url")
    if "npm run dev" in line.lower():
        violations.append("stale_npm_run_dev_only")
    if RAYCAST_STORE_URL not in line:
        violations.append("missing_store_url")
        return violations
    before_store = line.split(RAYCAST_STORE_URL, 1)[0]
    before_lower = before_store.lower()
    if not ("local `ward` cli" in before_lower or "local ward cli" in before_lower):
        violations.append("missing_or_late_local_cli_prereq")
    if "one click" not in line.lower():
        violations.append("missing_one_click_phrase")
    if not (
        "mise" in before_lower
        and "symlink" in before_lower
        and "~/.local/bin/ward" in before_store
    ):
        violations.append("missing_or_late_mise_symlink_prereq")
    if re.search(r"\bmise\s+or\s+cargo\b|\bcargo\b[^;.)]*\bsymlink\b|symlink[^;.)]*~/\.cargo/bin/ward", before_lower):
        violations.append("false_cargo_symlink_prereq")
    if "~/.cargo/bin/ward" not in before_store:
        violations.append("missing_cargo_auto_detect_path")
    elif not re.search(r"~/\.cargo/bin/ward[^;.)]*(?:detected automatically|auto-detected)", before_lower) or re.search(
        r"~/\.cargo/bin/ward[^;.)]*\b(?:not|never|aren't|isn't)\s+(?:detected automatically|auto-detected)",
        before_lower,
    ):
        violations.append("missing_cargo_auto_detect")
    return violations


def _find_guided_setup_view_violations(line: str) -> list[str]:
    violations: list[str] = []
    lower = line.lower()
    if "guided setup view" not in lower:
        violations.append("missing_guided_setup_view")
    if "enoent" not in lower:
        violations.append("missing_enoent")
    if not re.search(r"copyable\s+homebrew\b[^.]*\bcargo\b", lower):
        violations.append("missing_copyable_brew_cargo")
    if re.search(r"(?:guided setup view|copyable)[^.]*\bcurl\b", lower):
        violations.append("false_copyable_curl")
    if "re-check" not in lower:
        violations.append("missing_recheck")
    return violations


class LlmsRaycastSyncTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.llms_txt = LLMS_TXT_PATH.read_text(encoding="utf-8")
        cls.llms_full = LLMS_FULL_PATH.read_text(encoding="utf-8")

    def _extract_line(self, text: str, prefix: str, label: str) -> str:
        matches = [line for line in text.splitlines() if line.startswith(prefix)]
        self.assertEqual(len(matches), 1, msg=f"Expected 1 line starting with {prefix!r} in {label}")
        return matches[0]

    def test_llms_txt_raycast_install_includes_cli_and_symlink_prereqs(self) -> None:
        section_match = re.search(
            r"Raycast extension \(macOS\):(.*?)(?=\n## |\Z)",
            self.llms_txt,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(section_match, msg="Missing Raycast extension (macOS) block in docs/llms.txt")
        assert section_match is not None
        block = section_match.group(1)

        store_lines = [line for line in block.splitlines() if RAYCAST_STORE_URL in line]
        self.assertEqual(len(store_lines), 1, msg="Expected 1 Raycast Store install line in docs/llms.txt")
        store_line = store_lines[0]
        self.assertEqual(
            _find_raycast_install_violations(store_line),
            [],
            msg=f"docs/llms.txt Raycast install line failed sync check: {store_line!r}",
        )

    def test_llms_full_raycast_install_includes_cli_and_symlink_prereqs(self) -> None:
        install_line = self._extract_line(
            self.llms_full,
            "- **Raycast extension (macOS)**",
            "docs/llms-full.txt",
        )
        self.assertEqual(
            _find_raycast_install_violations(install_line),
            [],
            msg=f"docs/llms-full.txt Raycast install line failed sync check: {install_line!r}",
        )

    def test_llms_full_guide_7_uses_raycast_store_and_drops_npm_run_dev(self) -> None:
        guide7_line = self._extract_line(
            self.llms_full,
            "7. **Raycast extension AI agent audit guide**",
            "docs/llms-full.txt",
        )
        self.assertEqual(
            _find_guide7_violations(guide7_line),
            [],
            msg=f"docs/llms-full.txt guide 7 failed sync check: {guide7_line!r}",
        )

    def test_regression_detectors_fail_when_required_phrases_removed(self) -> None:
        install_cases = (
            (
                "missing_symlink_guidance",
                f"- Install the ward CLI first (`brew install whereisdw/ward/ward`; Cargo at `~/.cargo/bin/ward` detected automatically), then install in one click from the official Raycast Store: {RAYCAST_STORE_URL}",
                ["missing_or_late_mise_symlink_prereq"],
            ),
            (
                "symlink_after_store_url",
                f"- Install the ward CLI first, then install in one click from {RAYCAST_STORE_URL} (symlink mise to ~/.local/bin/ward; ~/.cargo/bin/ward detected automatically).",
                ["missing_or_late_mise_symlink_prereq", "missing_cargo_auto_detect_path"],
            ),
            (
                "false_cargo_symlink",
                f"- Install the ward CLI first (Cargo at `~/.cargo/bin/ward` detected automatically; if installed via mise or Cargo, symlink to ~/.local/bin/ward), then install in one click from {RAYCAST_STORE_URL}",
                ["false_cargo_symlink_prereq"],
            ),
            (
                "missing_cargo_auto_detect_path",
                f"- Install the ward CLI first (if installed via mise, symlink to ~/.local/bin/ward), then install in one click from {RAYCAST_STORE_URL}",
                ["missing_cargo_auto_detect_path"],
            ),
            (
                "missing_cargo_auto_detect_phrase",
                f"- Install the ward CLI first (`~/.cargo/bin/ward`; if installed via mise, symlink to ~/.local/bin/ward), then install in one click from {RAYCAST_STORE_URL}",
                ["missing_cargo_auto_detect"],
            ),
            (
                "missing_cli_prereq",
                f"- Cargo at `~/.cargo/bin/ward` is detected automatically; symlink mise to ~/.local/bin/ward, then install in one click from {RAYCAST_STORE_URL}",
                ["missing_or_late_cli_prereq"],
            ),
            (
                "missing_store_url",
                "- Install the ward CLI first (symlink mise to ~/.local/bin/ward).",
                ["missing_store_url"],
            ),
        )
        for name, sample, expected in install_cases:
            with self.subTest(install_case=name):
                self.assertEqual(_find_raycast_install_violations(sample), expected)

        guide7_cases = (
            (
                "stale_npm_run_dev_only",
                f"7. **Raycast extension AI agent audit guide** (`{RAYCAST_GUIDE_URL}`): Setting up `whereisdw/raycast-ward` (`npm run dev`) on macOS.",
                ["stale_npm_run_dev_only", "missing_store_url"],
            ),
            (
                "npm_run_dev_left_alongside_store_url",
                f"7. **Raycast extension AI agent audit guide** (`{RAYCAST_GUIDE_URL}`): Install local `ward` CLI first (`~/.cargo/bin/ward` detected automatically; mise symlink `~/.local/bin/ward`), then one click from {RAYCAST_STORE_URL} (`npm run dev`).",
                ["stale_npm_run_dev_only"],
            ),
            (
                "missing_local_cli_prereq",
                f"7. **Raycast extension AI agent audit guide** (`{RAYCAST_GUIDE_URL}`): `~/.cargo/bin/ward` detected automatically; symlink mise to `~/.local/bin/ward` and install in one click from {RAYCAST_STORE_URL}.",
                ["missing_or_late_local_cli_prereq"],
            ),
            (
                "missing_symlink_in_guide7",
                f"7. **Raycast extension AI agent audit guide** (`{RAYCAST_GUIDE_URL}`): Installing the local `ward` CLI first (`~/.cargo/bin/ward` detected automatically) and then installing in one click from {RAYCAST_STORE_URL}.",
                ["missing_or_late_mise_symlink_prereq"],
            ),
            (
                "false_cargo_symlink_in_guide7",
                f"7. **Raycast extension AI agent audit guide** (`{RAYCAST_GUIDE_URL}`): Installing the local `ward` CLI first (`~/.cargo/bin/ward` detected automatically; symlink if installed via mise or Cargo to `~/.local/bin/ward`) and then installing in one click from {RAYCAST_STORE_URL}.",
                ["false_cargo_symlink_prereq"],
            ),
        )
        for name, sample, expected in guide7_cases:
            with self.subTest(guide7_case=name):
                self.assertEqual(_find_guide7_violations(sample), expected)

    def test_llms_files_sync_codex_plugin_manifest_and_intel_mac_raycast_boundary(self) -> None:
        codex_guide_url = f"{SCHEME}whereisdw.github.io/ward/codex-audit/"
        for label, text in (("docs/llms.txt", self.llms_txt), ("docs/llms-full.txt", self.llms_full)):
            with self.subTest(file=label):
                for token in (
                    ".codex-plugin/plugin.json",
                    "ward-audit",
                    "./skills/",
                    'capabilities=["Read"]',
                    "local `ward` CLI",
                    "Codex conversation",
                    "Intel Mac",
                    "~/.cargo/bin/ward",
                    "~/.local/bin/ward",
                    RAYCAST_STORE_URL,
                    "the ward Raycast extension is macOS-only; Linux users remain CLI-only",
                ):
                    self.assertIn(token, text, msg=f"{label} missing synced token: {token!r}")

                self.assertNotIn(
                    "raycast is macos-only",
                    text.lower(),
                    msg=f"{label} must not falsely claim 'Raycast is macOS-only'",
                )

                links_section = text.split("## Links", 1)[1]
                self.assertIn(
                    ".codex-plugin/plugin.json",
                    links_section,
                    msg=f"{label} ## Links missing .codex-plugin/plugin.json entry",
                )
                self.assertIn(
                    codex_guide_url,
                    links_section,
                    msg=f"{label} ## Links missing Codex guide URL",
                )

        guide2_line = self._extract_line(
            self.llms_full,
            "2. **OpenAI Codex CLI session log audit guide**",
            "docs/llms-full.txt",
        )
        for token in (".codex-plugin/plugin.json", "ward-audit", "./skills/", 'capabilities=["Read"]'):
            self.assertIn(token, guide2_line, msg=f"docs/llms-full.txt guide 2 missing {token!r}")

        guide10_line = self._extract_line(
            self.llms_full,
            "10. **Linux & Intel Mac (Rust Cargo) AI agent audit guide**",
            "docs/llms-full.txt",
        )
        for token in (
            "Intel Mac",
            "~/.cargo/bin/ward",
            "detected automatically",
            RAYCAST_STORE_URL,
            "the ward Raycast extension is macOS-only; Linux users remain CLI-only",
        ):
            self.assertIn(token, guide10_line, msg=f"docs/llms-full.txt guide 10 missing {token!r}")
        self.assertNotRegex(
            guide10_line,
            r"symlinking\s+`?~/\.cargo/bin/ward|~/\.local/bin/ward",
            msg=f"docs/llms-full.txt guide 10 must not require symlinking Cargo: {guide10_line!r}",
        )

    def test_llms_raycast_guided_setup_view_sync_and_regression_table(self) -> None:
        section_match = re.search(
            r"Raycast extension \(macOS\):(.*?)(?=\n## |\Z)",
            self.llms_txt,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(section_match, msg="Missing Raycast extension (macOS) block in docs/llms.txt")
        assert section_match is not None
        llms_txt_line = [
            line for line in section_match.group(1).splitlines() if RAYCAST_STORE_URL in line
        ][0]
        llms_full_line = self._extract_line(
            self.llms_full,
            "- **Raycast extension (macOS)**",
            "docs/llms-full.txt",
        )

        for label, line in (
            ("docs/llms.txt", llms_txt_line),
            ("docs/llms-full.txt", llms_full_line),
        ):
            with self.subTest(file=label):
                self.assertEqual(
                    _find_guided_setup_view_violations(line),
                    [],
                    msg=f"{label} Raycast line failed guided setup view sync check: {line!r}",
                )

        valid_line = (
            "Install the ward CLI first (`brew install whereisdw/ward/ward`; `cargo install --git`), "
            f"then install in one click from {RAYCAST_STORE_URL} — the ward Raycast extension is macOS-only; "
            "Linux users remain CLI-only. If the `ward` CLI is missing on first run, the extension opens a "
            "guided setup view instead of a raw `ENOENT` error, with copyable Homebrew (Apple Silicon) and "
            "Cargo (Intel Mac) install commands and a re-check action once installed."
        )
        cases = (
            ("valid", valid_line, []),
            (
                "missing_guided_setup_view",
                valid_line.replace("guided setup view", "setup prompt"),
                ["missing_guided_setup_view"],
            ),
            (
                "missing_enoent",
                valid_line.replace("ENOENT", "missing binary"),
                ["missing_enoent"],
            ),
            (
                "missing_copyable_brew_cargo",
                valid_line.replace(
                    "copyable Homebrew (Apple Silicon) and Cargo (Intel Mac)",
                    "install",
                ),
                ["missing_copyable_brew_cargo"],
            ),
            (
                "false_copyable_curl",
                valid_line.replace(
                    "Homebrew (Apple Silicon) and Cargo (Intel Mac)",
                    "Homebrew and curl",
                ),
                ["missing_copyable_brew_cargo", "false_copyable_curl"],
            ),
            (
                "false_copyable_curl_alongside_cargo",
                valid_line.replace(
                    "Cargo (Intel Mac)",
                    "Cargo (Intel Mac), and curl",
                ),
                ["false_copyable_curl"],
            ),
            (
                "missing_recheck",
                valid_line.replace("re-check", "reload"),
                ["missing_recheck"],
            ),
        )
        for name, sample, expected in cases:
            with self.subTest(guided_case=name):
                self.assertEqual(_find_guided_setup_view_violations(sample), expected)


if __name__ == "__main__":
    unittest.main()
