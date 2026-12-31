#!/usr/bin/env python3
"""Offline regression tests for root .gitattributes Linguist rules (ward-0440, ward-0441)."""

from __future__ import annotations

import fnmatch
import pathlib
import subprocess
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
GITATTRIBUTES = REPO_ROOT / ".gitattributes"

REQUIRED_RULES = (
    ("scripts/**", "linguist-detectable=false"),
    ("scripts/*", "linguist-vendored"),
    ("scripts/**", "linguist-vendored"),
    ("docs/**", "linguist-documentation"),
)

LINGUIST_EXCLUSION_ATTRS = frozenset(
    {
        "linguist-detectable=false",
        "-linguist-detectable",
        "linguist-documentation",
        "linguist-documentation=true",
        "linguist-vendored",
        "linguist-vendored=true",
        "linguist-generated",
        "linguist-generated=true",
    }
)


def parse_gitattributes(path: pathlib.Path) -> list[tuple[str, tuple[str, ...]]]:
    """Return active (pattern, attributes) entries from a .gitattributes file."""
    entries: list[tuple[str, tuple[str, ...]]] = []
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        entries.append((parts[0], tuple(parts[1:])))
    return entries


def pattern_matches(pattern: str, rel_path: str) -> bool:
    """Match a relative POSIX path against a .gitattributes glob pattern."""
    normalized_path = rel_path.lstrip("/")
    normalized_pattern = pattern.lstrip("/")

    if "/" not in normalized_pattern:
        basename = normalized_path.rsplit("/", 1)[-1]
        return fnmatch.fnmatchcase(basename, normalized_pattern)

    if normalized_pattern.endswith("/**"):
        prefix = normalized_pattern[:-3].rstrip("/")
        return normalized_path == prefix or normalized_path.startswith(f"{prefix}/")

    return fnmatch.fnmatchcase(normalized_path, normalized_pattern)


def effective_attrs(
    entries: list[tuple[str, tuple[str, ...]]], rel_path: str
) -> set[str]:
    """Collect effective attributes applied to rel_path in order."""
    applied: dict[str, str] = {}
    for pattern, attrs in entries:
        if not pattern_matches(pattern, rel_path):
            continue
        for attr in attrs:
            if attr.startswith("-"):
                applied[attr[1:]] = attr
            elif "=" in attr:
                key, _ = attr.split("=", 1)
                applied[key] = attr
            else:
                applied[attr] = attr
    return set(applied.values())


def git_check_attr(attr: str, rel_path: str) -> str:
    """Query git check-attr for a single attribute on rel_path."""
    proc = subprocess.run(
        ["git", "check-attr", attr, "--", rel_path],
        cwd=REPO_ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    line = proc.stdout.strip().splitlines()[-1]
    return line.rsplit(": ", 1)[-1]


class GitattributesLinguistTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.assert_exists = GITATTRIBUTES.is_file()
        cls.entries = parse_gitattributes(GITATTRIBUTES) if cls.assert_exists else []

    def test_gitattributes_exists(self) -> None:
        self.assertTrue(
            GITATTRIBUTES.is_file(),
            msg=f"missing root .gitattributes at {GITATTRIBUTES}",
        )
        self.assertTrue(
            self.entries,
            msg=".gitattributes must contain at least one active attribute rule",
        )

    def test_required_linguist_rules_present(self) -> None:
        normalized_lines = [
            f"{pattern} {' '.join(attrs)}" for pattern, attrs in self.entries
        ]
        for pattern, attr in REQUIRED_RULES:
            expected = f"{pattern} {attr}"
            self.assertIn(
                expected,
                normalized_lines,
                msg=f".gitattributes missing required rule: {expected!r}",
            )

        script_attrs = effective_attrs(self.entries, "scripts/test_gitattributes.py")
        self.assertIn(
            "linguist-detectable=false",
            script_attrs,
            msg="scripts/ files must receive linguist-detectable=false",
        )
        self.assertIn(
            "linguist-vendored",
            script_attrs,
            msg="scripts/ files must receive linguist-vendored",
        )
        self.assertIn(
            "linguist-documentation",
            effective_attrs(self.entries, "docs/index.html"),
            msg="docs/ files must receive linguist-documentation",
        )

    def test_git_check_attr_linguist_vendored(self) -> None:
        self.assertEqual(
            git_check_attr("linguist-vendored", "scripts/test_gitattributes.py"),
            "set",
            msg="git check-attr must report linguist-vendored=set for scripts/test_gitattributes.py",
        )
        for rel_path in ("src/main.rs", "Cargo.toml"):
            self.assertEqual(
                git_check_attr("linguist-vendored", rel_path),
                "unspecified",
                msg=f"git check-attr must report linguist-vendored=unspecified for {rel_path}",
            )

    def test_rust_source_and_cargo_toml_not_excluded(self) -> None:
        self.assertTrue(
            (REPO_ROOT / "Cargo.toml").is_file(),
            msg="expected Cargo.toml at repository root",
        )
        src_files = sorted(
            p.relative_to(REPO_ROOT).as_posix()
            for p in (REPO_ROOT / "src").rglob("*.rs")
        )
        self.assertTrue(src_files, msg="expected Rust source files under src/")

        protected_paths = ["Cargo.toml", "src/main.rs", *src_files]
        for rel_path in protected_paths:
            attrs = effective_attrs(self.entries, rel_path)
            excluded = attrs & LINGUIST_EXCLUSION_ATTRS
            self.assertFalse(
                excluded,
                msg=f"{rel_path} must not be excluded from Linguist (matched {sorted(excluded)})",
            )


if __name__ == "__main__":
    unittest.main()
