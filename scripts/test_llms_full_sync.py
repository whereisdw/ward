#!/usr/bin/env python3
"""Offline regression test verifying 100% sync between docs/llms-full.txt, src/main.rs, Cargo.toml, and docs/sitemap.xml."""

from __future__ import annotations

import pathlib
import re
import unittest
import xml.etree.ElementTree as ET

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
CARGO_TOML = REPO_ROOT / "Cargo.toml"
MAIN_RS = REPO_ROOT / "src" / "main.rs"
DOCS_DIR = REPO_ROOT / "docs"
LLMS_FULL = DOCS_DIR / "llms-full.txt"
SITEMAP_XML = DOCS_DIR / "sitemap.xml"

SCHEME = "https" + "://"
SITEMAP_NS = "http" + "://www.sitemaps.org/schemas/sitemap/0.9"
PAGES_URL = f"{SCHEME}whereisdw.github.io/ward/"
REPO_URL = f"{SCHEME}github.com/whereisdw/ward"
RAYCAST_STORE_URL = f"{SCHEME}raycast.com/dawon_lee/ward-audit"

FORBIDDEN_STRINGS = (
    "cargo install ward-audit",
    "whereisdw/homebrew-tap",
    "ward Pro",
    "zero writes",
    "no writes",
    "".join(("sk", "-ant-")),
    "".join(("AK", "IA")),
    "".join(("gh", "p_")),
)

JSON_BASE_FIELDS = (
    "version",
    "days",
    "sessions",
    "actions",
    "counts",
    "hosts",
    "rules_findings",
    "skipped_lines",
)

JSON_SINCE_LAST_FIELDS = (
    "since_last",
    "previous_check",
    "checked_at",
    "new_risks",
    "days_checked_7d",
    "checkpoint_saved",
)

KEYCHAIN_WRAPPED_TOKENS = (
    "security find-generic-password",
    "dump-generic-password",
    "find-internet-password",
    "dump-internet-password",
    "dump-keychain",
    "Library/Keychains",
    "bash -c",
    "sh -c",
    "zsh -c",
    "find -exec",
    "ssh",
    "$(...)",
    "backticks",
    "python3 -c",
    "subprocess",
    "os.system",
)

KEYCHAIN_INERT_SUPPRESSION_TOKENS = (
    "echo",
    "printf",
    "grep",
    "rg",
    "git",
    "--help",
    "-h",
    ">/dev/null",
    "1>/dev/null",
    "&>/dev/null",
    "2>/dev/null",
)


def _extract_section(text: str, heading_prefix: str) -> str:
    m = re.search(
        rf"^## {re.escape(heading_prefix)}[^\n]*\n(.*?)(?=^## |\Z)",
        text,
        flags=re.MULTILINE | re.DOTALL,
    )
    if m is None:
        raise AssertionError(f"missing section starting with '## {heading_prefix}'")
    return m.group(1)


def _parse_cargo_metadata(cargo_text: str) -> dict[str, str]:
    pkg_m = re.search(r"^\[package\]\s*\n(.*?)(?=^\[|\Z)", cargo_text, flags=re.MULTILINE | re.DOTALL)
    if pkg_m is None:
        raise AssertionError("missing [package] section in Cargo.toml")
    pkg_body = pkg_m.group(1)

    name_m = re.search(r'^name\s*=\s*"([^"]+)"', pkg_body, flags=re.MULTILINE)
    ver_m = re.search(r'^version\s*=\s*"([^"]+)"', pkg_body, flags=re.MULTILINE)
    if name_m is None or ver_m is None:
        raise AssertionError("missing name or version in Cargo.toml [package]")

    binstall_m = re.search(
        r"^\[package\.metadata\.binstall\]\s*\n(.*?)(?=^\[|\Z)",
        cargo_text,
        flags=re.MULTILINE | re.DOTALL,
    )
    if binstall_m is None:
        raise AssertionError("missing [package.metadata.binstall] in Cargo.toml")
    binstall_body = binstall_m.group(1)

    override_m = re.search(
        r"^\[package\.metadata\.binstall\.overrides\.aarch64-apple-darwin\]\s*\n(.*?)(?=^\[|\Z)",
        cargo_text,
        flags=re.MULTILINE | re.DOTALL,
    )
    if override_m is None:
        raise AssertionError("missing [package.metadata.binstall.overrides.aarch64-apple-darwin] in Cargo.toml")
    override_body = override_m.group(1)

    pkg_url_m = re.search(r'^pkg-url\s*=\s*"([^"]+)"', override_body, flags=re.MULTILINE)
    pkg_fmt_m = re.search(r'^pkg-fmt\s*=\s*"([^"]+)"', override_body, flags=re.MULTILINE)
    disabled_m = re.search(r'^disabled-strategies\s*=\s*\[([^\]]+)\]', binstall_body, flags=re.MULTILINE)
    if pkg_url_m is None or pkg_fmt_m is None or disabled_m is None:
        raise AssertionError("incomplete binstall metadata in Cargo.toml")

    return {
        "name": name_m.group(1),
        "version": ver_m.group(1),
        "pkg_url": pkg_url_m.group(1),
        "pkg_fmt": pkg_fmt_m.group(1),
        "disabled_strategies": disabled_m.group(1).strip(),
    }


def _parse_sitemap(sitemap_path: pathlib.Path = SITEMAP_XML) -> tuple[tuple[str, ...], tuple[str, ...]]:
    root = ET.fromstring(sitemap_path.read_text(encoding="utf-8"))
    if root.tag != f"{{{SITEMAP_NS}}}urlset":
        raise AssertionError(f"unexpected sitemap root tag: {root.tag}")

    all_locs: list[str] = []
    guide_locs: list[str] = []
    for url_node in root.findall(f"{{{SITEMAP_NS}}}url"):
        loc_node = url_node.find(f"{{{SITEMAP_NS}}}loc")
        if loc_node is None or not loc_node.text:
            continue
        loc = loc_node.text.strip()
        all_locs.append(loc)
        if loc.startswith(PAGES_URL):
            rel = loc[len(PAGES_URL) :]
            if rel and rel.endswith("/") and rel.count("/") == 1:
                guide_locs.append(loc)
    return tuple(all_locs), tuple(sorted(guide_locs))


def _validate_llms_full_sync(
    doc_text: str,
    *,
    cargo_meta: dict[str, str],
    all_sitemap_urls: tuple[str, ...],
    guide_urls: tuple[str, ...],
    default_days: int,
    wider_days: int,
) -> list[str]:
    violations: list[str] = []
    tag = f"v{cargo_meta['version']}"
    crate_name = cargo_meta["name"]

    # 1. Version & Cargo binstall metadata sync
    for token, label in (
        (tag, f"release version {tag}"),
        (crate_name, f"crate name {crate_name}"),
        ("[package.metadata.binstall]", "Cargo.toml binstall section"),
        ("quick-install", "disabled quick-install strategy"),
        ("aarch64-apple-darwin", "Apple Silicon binstall override target"),
        ("ward-darwin-arm64.tar.gz", "Apple Silicon prebuilt archive name"),
        (f"cargo binstall {crate_name}", f"cargo binstall {crate_name} command"),
        (f"cargo install --git {REPO_URL}", "cargo install --git source build command"),
    ):
        if token not in doc_text:
            violations.append(f"missing_cargo_or_binstall:{label}")

    # 2. CLI options, default windows, and --json schema (including skipped_lines & rules_findings)
    try:
        cli_sec = _extract_section(doc_text, "CLI options")
    except AssertionError as exc:
        violations.append(str(exc))
        cli_sec = ""

    if f"last {default_days} days" not in cli_sec:
        violations.append(f"missing_default_window:{default_days}d")
    if f"--days {wider_days}" not in cli_sec:
        violations.append(f"missing_wider_window:--days {wider_days}")

    for field in JSON_BASE_FIELDS + JSON_SINCE_LAST_FIELDS:
        if f"`{field}`" not in cli_sec:
            violations.append(f"missing_json_field:{field}")

    if "Note: skipped N malformed JSONL lines while reading session logs." not in doc_text:
        violations.append("missing_skipped_lines_terminal_notice")

    # 3. Wrapped/nested macOS Keychain detection & inert wrapper suppression
    try:
        scope_sec = _extract_section(doc_text, "Detection scope")
    except AssertionError as exc:
        violations.append(str(exc))
        scope_sec = ""

    for token in KEYCHAIN_WRAPPED_TOKENS:
        if token not in scope_sec:
            violations.append(f"missing_keychain_wrapped:{token}")

    for token in KEYCHAIN_INERT_SUPPRESSION_TOKENS:
        if token not in scope_sec:
            violations.append(f"missing_keychain_suppression:{token}")

    # 4. Raycast Store one-click install & guided setup view
    for token in (
        RAYCAST_STORE_URL,
        "one click",
        "guided setup view",
        "ENOENT",
        "~/.cargo/bin/ward",
        "~/.local/bin/ward",
    ):
        if token not in doc_text:
            violations.append(f"missing_raycast:{token}")

    # 5. Full sitemap guide sync (count header + 1:1 guide summaries + ## Links)
    header_m = re.search(r"^## Guide summaries \((\d+) specialized guides\)$", doc_text, flags=re.MULTILINE)
    if header_m is None:
        violations.append("missing_guide_summaries_count_header")
    else:
        declared_count = int(header_m.group(1))
        if declared_count != len(guide_urls):
            violations.append(f"guide_count_mismatch:declared={declared_count},sitemap={len(guide_urls)}")

    try:
        summaries_sec = _extract_section(doc_text, "Guide summaries")
    except AssertionError as exc:
        violations.append(str(exc))
        summaries_sec = ""

    summary_urls = sorted(set(re.findall(rf"{re.escape(PAGES_URL)}[a-z0-9-]+/", summaries_sec)))
    if tuple(summary_urls) != guide_urls:
        missing_s = sorted(set(guide_urls) - set(summary_urls))
        extra_s = sorted(set(summary_urls) - set(guide_urls))
        if missing_s:
            violations.append(f"missing_summary_guides:{missing_s}")
        if extra_s:
            violations.append(f"extra_summary_guides:{extra_s}")

    try:
        links_sec = _extract_section(doc_text, "Links")
    except AssertionError as exc:
        violations.append(str(exc))
        links_sec = ""

    for loc in all_sitemap_urls:
        if loc not in links_sec:
            violations.append(f"missing_links_url:{loc}")

    # 6. Truthful disclosures & forbidden strings
    for token in ("[masked]", "zero network calls", "zero telemetry"):
        if token not in doc_text:
            violations.append(f"missing_truthful_disclosure:{token}")

    lower_doc = doc_text.lower()
    for forbidden in FORBIDDEN_STRINGS:
        if forbidden.lower() in lower_doc:
            violations.append(f"forbidden_string:{forbidden}")

    return violations


class LlmsFullSyncTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.cargo_text = CARGO_TOML.read_text(encoding="utf-8")
        cls.cargo_meta = _parse_cargo_metadata(cls.cargo_text)
        cls.main_rs = MAIN_RS.read_text(encoding="utf-8")
        cls.llms_full = LLMS_FULL.read_text(encoding="utf-8")
        cls.all_sitemap_urls, cls.guide_urls = _parse_sitemap()

        default_m = re.search(r"const\s+DEFAULT_DAYS\s*:\s*u64\s*=\s*(\d+);", cls.main_rs)
        wider_m = re.search(r"const\s+WIDER_HISTORY_DAYS\s*:\s*u64\s*=\s*(\d+);", cls.main_rs)
        if default_m is None or wider_m is None:
            raise AssertionError("could not extract DEFAULT_DAYS / WIDER_HISTORY_DAYS from src/main.rs")
        cls.default_days = int(default_m.group(1))
        cls.wider_days = int(wider_m.group(1))

    def test_src_main_rs_implements_documented_v0173_features(self) -> None:
        # Verify src/main.rs still contains the exact functions and JSON keys documented in docs/llms-full.txt
        for symbol in (
            "fn build_audit_json(",
            "fn add_since_last_json_fields(",
            "fn skipped_lines_notice(",
            "fn python_script_has_keychain_read(",
            "fn is_inert_keychain_wrapper(",
            "fn subcommand_discards_stdout_to_dev_null(",
            "fn subcommand_has_secret_print_subst(",
            '"skipped_lines":',
            '"rules_findings":',
            "malformed JSONL line",
        ):
            self.assertIn(symbol, self.main_rs, msg=f"src/main.rs missing expected implementation token: {symbol!r}")

        for field in JSON_BASE_FIELDS + JSON_SINCE_LAST_FIELDS:
            self.assertIn(f'"{field}"', self.main_rs, msg=f"src/main.rs missing JSON field {field!r}")

    def test_cargo_toml_binstall_metadata_is_present_and_consistent(self) -> None:
        self.assertEqual(self.cargo_meta["name"], "ward-audit")
        self.assertIn("quick-install", self.cargo_meta["disabled_strategies"])
        self.assertIn("ward-darwin-arm64.tar.gz", self.cargo_meta["pkg_url"])
        self.assertEqual(self.cargo_meta["pkg_fmt"], "tgz")

    def test_docs_llms_full_is_100_percent_synced(self) -> None:
        violations = _validate_llms_full_sync(
            self.llms_full,
            cargo_meta=self.cargo_meta,
            all_sitemap_urls=self.all_sitemap_urls,
            guide_urls=self.guide_urls,
            default_days=self.default_days,
            wider_days=self.wider_days,
        )
        self.assertEqual(violations, [], msg=f"docs/llms-full.txt drift detected: {violations}")

    def test_validator_regression_table_catches_drift(self) -> None:
        base = self.llms_full
        tag = f"v{self.cargo_meta['version']}"
        sample_guide = self.guide_urls[-1]

        cases: tuple[tuple[str, str, str], ...] = (
            (
                "stale_version",
                base.replace(tag, "v0.0.1"),
                f"missing_cargo_or_binstall:release version {tag}",
            ),
            (
                "missing_binstall_metadata",
                base.replace("[package.metadata.binstall]", "[package.metadata]"),
                "missing_cargo_or_binstall:Cargo.toml binstall section",
            ),
            (
                "missing_skipped_lines_field",
                base.replace("`skipped_lines`", "`other_field`"),
                "missing_json_field:skipped_lines",
            ),
            (
                "missing_keychain_python_wrapper",
                base.replace("python3 -c", "ruby -e"),
                "missing_keychain_wrapped:python3 -c",
            ),
            (
                "missing_inert_dev_null_suppression",
                base.replace("1>/dev/null", "1>/tmp/null"),
                "missing_keychain_suppression:1>/dev/null",
            ),
            (
                "guide_count_header_drift",
                base.replace(
                    f"## Guide summaries ({len(self.guide_urls)} specialized guides)",
                    "## Guide summaries (14 specialized guides)",
                ),
                f"guide_count_mismatch:declared=14,sitemap={len(self.guide_urls)}",
            ),
            (
                "missing_sitemap_guide_in_links",
                re.sub(rf"^- [^\n]*{re.escape(sample_guide)}[^\n]*\n?", "", base, flags=re.MULTILINE),
                f"missing_links_url:{sample_guide}",
            ),
            (
                "forbidden_cargo_install_ward_audit",
                base + "\nRun cargo install ward-audit.\n",
                "forbidden_string:cargo install ward-audit",
            ),
        )
        for label, mutated, expected_violation in cases:
            with self.subTest(case=label):
                violations = _validate_llms_full_sync(
                    mutated,
                    cargo_meta=self.cargo_meta,
                    all_sitemap_urls=self.all_sitemap_urls,
                    guide_urls=self.guide_urls,
                    default_days=self.default_days,
                    wider_days=self.wider_days,
                )
                self.assertIn(
                    expected_violation,
                    violations,
                    msg=f"case {label} did not report {expected_violation!r}; got {violations}",
                )


if __name__ == "__main__":
    unittest.main(verbosity=2)
