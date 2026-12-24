#!/usr/bin/env python3
"""Guard against advertising unreleased scan targets in public docs during release freeze.

While Cargo.toml is at or below 0.1.65 (the latest published release), merging
public docs or skills that claim ward scans ``history.jsonl`` or
``default.rules`` would immediately publish untrue claims on GitHub Pages and
README before those binaries are released (ward-0161 / ward-0165).

Once Cargo.toml is bumped past 0.1.65, this guard lifts automatically.
"""

from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CARGO_TOML = ROOT / "Cargo.toml"

RELEASE_FREEZE_MAX_VERSION = (0, 1, 65)
UNRELEASED_SCAN_TARGETS = (
    "history.jsonl",
    "default.rules",
)
STATIC_PUBLIC_DOC_PATHS = (
    "README.md",
    "docs/index.html",
    "docs/llms.txt",
    "docs/llms-full.txt",
    "skills/ward-audit/SKILL.md",
    "plugins/ward-audit/README.md",
    "plugins/ward-audit/skills/ward-audit/SKILL.md",
)
PUBLIC_DOC_GLOBS = ("docs/*/index.html",)

_SECTION_RE = re.compile(r"^\s*\[([^\]]+)\]\s*$")
_VERSION_RE = re.compile(
    r'^\s*version\s*=\s*"(\d+)\.(\d+)\.(\d+)(?:[-+][^"]*)?"\s*(?:#.*)?$'
)


def parse_cargo_version(cargo_toml_text: str) -> tuple[int, int, int]:
    """Extract the (major, minor, patch) version from the [package] section."""
    in_package = False
    for line in cargo_toml_text.splitlines():
        section_match = _SECTION_RE.match(line)
        if section_match:
            in_package = section_match.group(1).strip() == "package"
            continue
        if in_package:
            version_match = _VERSION_RE.match(line)
            if version_match:
                return (
                    int(version_match.group(1)),
                    int(version_match.group(2)),
                    int(version_match.group(3)),
                )
    raise ValueError("Could not find [package] version in Cargo.toml")


def is_release_frozen(
    version: tuple[int, int, int],
    max_frozen_version: tuple[int, int, int] = RELEASE_FREEZE_MAX_VERSION,
) -> bool:
    """Return True while Cargo.toml version is at or below the freeze ceiling."""
    return version <= max_frozen_version


def collect_public_doc_paths(root: Path = ROOT) -> list[Path]:
    """Return all public doc and skill paths guarded during release freeze."""
    seen: set[Path] = set()
    paths: list[Path] = []

    for rel in STATIC_PUBLIC_DOC_PATHS:
        path = root / rel
        if path not in seen:
            seen.add(path)
            paths.append(path)

    for pattern in PUBLIC_DOC_GLOBS:
        for path in sorted(root.glob(pattern)):
            if path.is_file() and path not in seen:
                seen.add(path)
                paths.append(path)

    return paths


def find_unreleased_claims(
    paths: list[Path],
    forbidden_tokens: tuple[str, ...] = UNRELEASED_SCAN_TARGETS,
    root: Path = ROOT,
) -> list[str]:
    """Return human-readable violation strings for any forbidden token matches."""
    patterns = [
        (token, re.compile(re.escape(token), re.IGNORECASE))
        for token in forbidden_tokens
    ]
    violations: list[str] = []

    for path in paths:
        try:
            display = path.relative_to(root).as_posix()
        except ValueError:
            display = str(path)
        text = path.read_text(encoding="utf-8")
        for line_no, line in enumerate(text.splitlines(), start=1):
            for token, pattern in patterns:
                if pattern.search(line):
                    violations.append(
                        f"{display}:{line_no}: mentions unreleased scan target '{token}'"
                    )

    return violations


def check_unreleased_doc_claims(
    cargo_toml_text: str,
    doc_paths: list[Path],
    forbidden_tokens: tuple[str, ...] = UNRELEASED_SCAN_TARGETS,
    max_frozen_version: tuple[int, int, int] = RELEASE_FREEZE_MAX_VERSION,
    root: Path = ROOT,
) -> list[str]:
    """Check docs for unreleased scan target claims only while release-frozen."""
    version = parse_cargo_version(cargo_toml_text)
    if not is_release_frozen(version, max_frozen_version=max_frozen_version):
        return []
    return find_unreleased_claims(
        doc_paths,
        forbidden_tokens=forbidden_tokens,
        root=root,
    )


class UnreleasedDocClaimsTest(unittest.TestCase):
    def test_public_docs_do_not_advertise_unreleased_scan_targets_during_freeze(
        self,
    ) -> None:
        cargo_text = CARGO_TOML.read_text(encoding="utf-8")
        version = parse_cargo_version(cargo_text)

        for rel in STATIC_PUBLIC_DOC_PATHS:
            path = ROOT / rel
            self.assertTrue(
                path.is_file(),
                f"Expected public doc file to exist: {rel}",
            )

        guide_pages = sorted(ROOT.glob("docs/*/index.html"))
        self.assertGreater(
            len(guide_pages),
            0,
            "Expected at least one docs/*/index.html guide page",
        )

        if not is_release_frozen(version):
            return

        doc_paths = collect_public_doc_paths(ROOT)
        violations = find_unreleased_claims(doc_paths, root=ROOT)
        max_ver = ".".join(str(part) for part in RELEASE_FREEZE_MAX_VERSION)
        cur_ver = ".".join(str(part) for part in version)
        self.assertEqual(
            violations,
            [],
            (
                f"Cargo.toml version is {cur_ver} (<= {max_ver}, release freeze), "
                "so public docs must not advertise unreleased scan targets "
                f"{', '.join(UNRELEASED_SCAN_TARGETS)}:\n  "
                + "\n  ".join(violations)
            ),
        )

    def test_parse_cargo_version_reads_package_section_only(self) -> None:
        sample = (
            "[workspace]\n"
            'version = "9.9.9"\n\n'
            "[package]\n"
            'name = "ward-audit"\n'
            'version = "0.1.65"\n\n'
            "[dependencies]\n"
            'version = "1.2.3"\n'
        )
        self.assertEqual(parse_cargo_version(sample), (0, 1, 65))
        self.assertEqual(
            parse_cargo_version('[package]\nversion = "0.1.66-rc.1"\n'),
            (0, 1, 66),
        )
        with self.assertRaises(ValueError):
            parse_cargo_version('[dependencies]\nversion = "0.1.65"\n')

    def test_freeze_lifts_automatically_above_0_1_65(self) -> None:
        self.assertTrue(is_release_frozen((0, 1, 64)))
        self.assertTrue(is_release_frozen((0, 1, 65)))
        self.assertFalse(is_release_frozen((0, 1, 66)))
        self.assertFalse(is_release_frozen((0, 2, 0)))
        self.assertFalse(is_release_frozen((1, 0, 0)))

    def test_detector_catches_unreleased_targets_when_frozen_and_allows_after_bump(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            readme = tmp_root / "README.md"
            guide = tmp_root / "docs" / "sample" / "index.html"
            guide.parent.mkdir(parents=True, exist_ok=True)
            readme.write_text(
                "Reads ~/.claude/projects and ~/.claude/history.jsonl.\n",
                encoding="utf-8",
            )
            guide.write_text(
                "<p>Checks ~/.codex/rules/DEFAULT.RULES too.</p>\n",
                encoding="utf-8",
            )

            frozen_cargo = '[package]\nname = "ward-audit"\nversion = "0.1.65"\n'
            released_cargo = '[package]\nname = "ward-audit"\nversion = "0.1.66"\n'

            violations = check_unreleased_doc_claims(
                frozen_cargo,
                [readme, guide],
                root=tmp_root,
            )
            self.assertEqual(len(violations), 2)
            self.assertIn("README.md:1", violations[0])
            self.assertIn("history.jsonl", violations[0])
            self.assertIn("docs/sample/index.html:1", violations[1])
            self.assertIn("default.rules", violations[1])

            self.assertEqual(
                check_unreleased_doc_claims(
                    released_cargo,
                    [readme, guide],
                    root=tmp_root,
                ),
                [],
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
