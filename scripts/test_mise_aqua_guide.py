#!/usr/bin/env python3
"""Offline regression tests for docs/mise-aqua-ai-agent-audit/index.html.

Verifies inline styling, nav flex-wrap: wrap, TechArticle/BreadcrumbList/FAQPage
JSON-LD, canonical/og:url/og:image metadata, cross-links to existing guides,
mise/aqua-registry/SHA-256 install details, 7-day default scan + --days 30
expansion guidance, truthful local write disclosures, Intel Mac/Linux Cargo
fallback, and zero forbidden strings or external scripts/stylesheets.
"""

from __future__ import annotations

import html as html_lib
import json
import pathlib
import re
import subprocess
import sys
import tarfile
import tempfile
import unittest

SCRIPTS_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from test_default_window_docs import _find_line_violations
from test_truthful_write_claims import FORBIDDEN_WRITE_PATTERNS, _plain_text

ROOT = SCRIPTS_DIR.parent
GUIDE = ROOT / "docs" / "mise-aqua-ai-agent-audit" / "index.html"
REFERENCE_GUIDE = ROOT / "docs" / "homebrew-cli-json-audit" / "index.html"
MAIN_RS = ROOT / "src" / "main.rs"
README_MD = ROOT / "README.md"

SCHEME = "https" + "://"
PAGES_URL = f"{SCHEME}whereisdw.github.io/ward/"
GUIDE_URL = f"{PAGES_URL}mise-aqua-ai-agent-audit/"
OG_IMAGE_URL = f"{PAGES_URL}og-card.png"
REPO_URL = f"{SCHEME}github.com/whereisdw/ward"

EXISTING_GUIDE_SLUGS = (
    "claude-code-audit",
    "codex-audit",
    "ai-agent-secret-leak-check",
    "claude-code-plugin",
    "daily-ai-agent-audit",
    "ai-agent-command-network-audit",
    "raycast-ai-agent-audit",
    "homebrew-cli-json-audit",
    "ai-agent-privacy-read-only-audit",
    "linux-intel-mac-cargo-audit",
    "session-log-audit-vs-config-hooks",
)

# Assemble key-prefix literals at runtime per ward-0082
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


def _section_html(doc_html: str, section_id: str) -> str:
    match = re.search(
        rf'<section\b[^>]*\bid="{re.escape(section_id)}"[^>]*>(.*?)</section>',
        doc_html,
        flags=re.DOTALL,
    )
    if match is None:
        raise AssertionError(f"missing <section id={section_id!r}> in {GUIDE.relative_to(ROOT)}")
    return match.group(1)


def _extract_json_ld(doc_html: str) -> list[dict]:
    blocks = re.findall(
        r'<script\s+type=["\']application/ld\+json["\']\s*>(.*?)</script>',
        doc_html,
        flags=re.DOTALL | re.IGNORECASE,
    )
    return [json.loads(block) for block in blocks]


_HASH_CMD_RE = re.compile(
    r"(?:^|[;&|]\s*)(?:shasum\s+-a\s*256|sha256sum|openssl\s+dgst\s+-sha256)(?P<rest>.*)$"
)
_EXTRACTED_BINARY_RE = re.compile(
    r"(?:mise\s+which\b|\bwhich\s+ward\b|command\s+-v\s+ward\b|(?:^|[\s'\"])/[^\s'\"]*/ward\b|(?:^|[\s'\"])\.?/ward\b|(?:^|[\s'\"])~/[^\s'\"]*/ward\b)"
)


def _find_checksum_command_violations(doc_html: str) -> list[str]:
    """Reject SHA-256 commands that hash an extracted binary instead of the .tar.gz archive."""
    violations: list[str] = []
    for block in re.findall(r"<code\b[^>]*>(.*?)</code>", doc_html, flags=re.DOTALL | re.IGNORECASE):
        text = html_lib.unescape(block)
        for raw_line in text.splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            match = _HASH_CMD_RE.search(line)
            if not match:
                continue
            rest = match.group("rest").strip()
            operands = [tok for tok in rest.split() if not tok.startswith("-")]
            if not operands:
                continue
            if _EXTRACTED_BINARY_RE.search(rest) or not any(".tar.gz" in tok for tok in operands):
                violations.append(
                    f"SHA-256 command hashes non-archive target (release digest covers .tar.gz only): {line}"
                )
    return violations


_MISE_REGISTRY_VIOLATION_RULES = (
    (
        re.compile(
            r"\b(?:bundles?|bundled[^.]{0,40}\bincludes?|ships?|contains?)\s+(?:aqua-registry\s+)?v4\.611\.0\b",
            re.IGNORECASE,
        ),
        "false claim that mise bundles/includes aqua-registry v4.611.0",
    ),
    (
        re.compile(r"\bmise\s+use\s+aqua:whereisdw/ward\b", re.IGNORECASE),
        "project-pin command `mise use aqua:whereisdw/ward` fails on older mise and writes mise.toml",
    ),
    (
        re.compile(r"\bmise\.toml\b", re.IGNORECASE),
        "undisclosed project `mise.toml` write path",
    ),
)


def _find_mise_registry_claim_violations(text: str) -> list[str]:
    """Reject false 'mise bundles aqua-registry v4.611.0' claims and broken project-pin fallbacks."""
    violations: list[str] = []
    for pattern, reason in _MISE_REGISTRY_VIOLATION_RULES:
        for match in pattern.finditer(text):
            violations.append(f"{reason}: {match.group(0)!r}")
    return violations


class MiseAquaGuideTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.assertTrue_file = GUIDE.is_file()
        if not cls.assertTrue_file:
            raise AssertionError(f"missing guide page: {GUIDE}")
        cls.html = re.sub(r'<span class="flag">([^<]*)</span>', r"\1", GUIDE.read_text(encoding="utf-8"))
        cls.plain = _plain_text(GUIDE)
        cls.ref_html = REFERENCE_GUIDE.read_text(encoding="utf-8")
        cls.main_rs = MAIN_RS.read_text(encoding="utf-8")
        cls.readme = README_MD.read_text(encoding="utf-8")
        cls.json_ld = _extract_json_ld(cls.html)

    def test_inline_style_matches_reference_and_no_external_assets(self) -> None:
        self.assertTrue(self.html.lstrip().lower().startswith("<!doctype html>"))
        self.assertNotRegex(
            self.html,
            r'<script[^>]+src=["\']https?://',
            msg="external script not allowed",
        )
        self.assertNotRegex(
            self.html,
            r'<link[^>]+rel=["\']stylesheet["\'][^>]+href=["\']https?://',
            msg="external stylesheet not allowed",
        )
        self.assertRegex(
            self.html,
            r"nav\s*\{[^}]*flex-wrap:\s*wrap;",
            msg="nav CSS missing flex-wrap: wrap;",
        )

        # Verify core design tokens match docs/homebrew-cli-json-audit/index.html
        ref_root = re.search(r":root\s*\{(.*?)\}", self.ref_html, flags=re.DOTALL)
        guide_root = re.search(r":root\s*\{(.*?)\}", self.html, flags=re.DOTALL)
        self.assertIsNotNone(ref_root)
        self.assertIsNotNone(guide_root)
        assert ref_root is not None and guide_root is not None
        self.assertEqual(guide_root.group(1).strip(), ref_root.group(1).strip())

    def test_meta_canonical_og_and_json_ld_schemas(self) -> None:
        self.assertIn(f'<link rel="canonical" href="{GUIDE_URL}">', self.html)
        self.assertIn(f'<meta property="og:url" content="{GUIDE_URL}">', self.html)
        self.assertIn(f'<meta property="og:image" content="{OG_IMAGE_URL}">', self.html)
        self.assertIn(f'<meta name="twitter:image" content="{OG_IMAGE_URL}">', self.html)

        articles = [d for d in self.json_ld if isinstance(d, dict) and d.get("@type") == "TechArticle"]
        self.assertEqual(len(articles), 1, msg="expected exactly 1 TechArticle JSON-LD block")
        article = articles[0]
        self.assertEqual(article.get("@context"), f"{SCHEME}schema.org")
        self.assertEqual(article.get("url"), GUIDE_URL)
        self.assertEqual(article.get("mainEntityOfPage"), GUIDE_URL)
        self.assertEqual(article.get("image"), OG_IMAGE_URL)
        self.assertIn("mise", article.get("headline", "").lower())

        breadcrumbs = [d for d in self.json_ld if isinstance(d, dict) and d.get("@type") == "BreadcrumbList"]
        self.assertEqual(len(breadcrumbs), 1, msg="expected exactly 1 BreadcrumbList JSON-LD block")
        items = breadcrumbs[0].get("itemListElement", [])
        self.assertTrue(any(item.get("item") == PAGES_URL for item in items if isinstance(item, dict)))
        self.assertTrue(any(item.get("item") == GUIDE_URL for item in items if isinstance(item, dict)))

        faq_blocks = [d for d in self.json_ld if isinstance(d, dict) and d.get("@type") == "FAQPage"]
        self.assertEqual(len(faq_blocks), 1, msg="expected exactly 1 FAQPage JSON-LD block")
        self.assertGreaterEqual(len(faq_blocks[0].get("mainEntity", [])), 3)

    def test_cross_links_to_existing_guides(self) -> None:
        self.assertIn('href="../"', self.html)
        self.assertIn('href="../llms.txt"', self.html)
        self.assertIn(f'href="{REPO_URL}"', self.html)
        for slug in EXISTING_GUIDE_SLUGS:
            with self.subTest(slug=slug):
                self.assertIn(
                    f'href="../{slug}/"',
                    self.html,
                    msg=f"missing cross-link to ../{slug}/",
                )

    def test_mise_aqua_sha256_and_cargo_fallback_content(self) -> None:
        install_sec = _section_html(self.html, "mise-aqua-install")
        sha_sec = _section_html(self.html, "sha256-verification")

        for token in (
            "mise use -g aqua:whereisdw/ward",
            "mise 2026.12.18+",
            "aqua-registry v4.611.0",
            "Apple Silicon macOS",
            f"cargo install --git {REPO_URL}",
            "Intel Mac",
            "Linux",
            "brew install whereisdw/ward/ward",
            f"curl -fsSL {REPO_URL}/releases/latest/download/install.sh | sh",
        ):
            with self.subTest(install_token=token):
                self.assertIn(token, install_sec)

        self.assertIn("mise use -g aqua:whereisdw/ward", self.readme)

        for token in (
            "SHA-256",
            "ward-darwin-arm64.tar.gz",
            "ward-darwin-arm64.tar.gz.sha256",
            'curl -fsSLO "$base/ward-darwin-arm64.tar.gz"',
            'curl -fsSLO "$base/ward-darwin-arm64.tar.gz.sha256"',
            "shasum -a 256 -c ward-darwin-arm64.tar.gz.sha256",
            "mise which ward",
        ):
            with self.subTest(sha_token=token):
                self.assertIn(token, sha_sec)

        self.assertEqual(_find_checksum_command_violations(self.html), [])

        faq_ld = next(d for d in self.json_ld if isinstance(d, dict) and d.get("@type") == "FAQPage")
        faq_ld_text = " ".join(e["acceptedAnswer"]["text"] for e in faq_ld.get("mainEntity", []))
        article_ld = next(d for d in self.json_ld if isinstance(d, dict) and d.get("@type") == "TechArticle")
        for surface_name, text in (
            ("guide plain text", self.plain),
            ("FAQPage JSON-LD", faq_ld_text),
            ("TechArticle JSON-LD", article_ld.get("description", "")),
        ):
            with self.subTest(mise_claim_surface=surface_name):
                self.assertEqual(_find_mise_registry_claim_violations(text), [])

        for surface_name, text in (
            ("#mise-aqua-install", install_sec),
            ("#faq", _section_html(self.html, "faq")),
            ("FAQPage JSON-LD", faq_ld_text),
        ):
            with self.subTest(registry_wording=surface_name):
                self.assertIn("aqua-registry v4.611.0", text)
                self.assertIn("2026.12.18", text)

    def test_mise_registry_claim_rule_table(self) -> None:
        cases = (
            ("bundles v4.611.0", "mise 2026.12.18+ (which bundles aqua-registry v4.611.0 or newer).", True),
            ("bundled registry includes v4.611.0", "update mise first so its bundled Aqua registry includes aqua-registry v4.611.0.", True),
            ("ships v4.611.0", "mise 2026.12.18+ ships aqua-registry v4.611.0 by default.", True),
            ("contains v4.611.0", "mise 2026.12.18+ contains v4.611.0.", True),
            ("project pin fallback", "or pin ward in a project mise.toml with mise use aqua:whereisdw/ward.", True),
            ("mise use without -g", "Run mise use aqua:whereisdw/ward on older mise.", True),
            ("undisclosed mise.toml", "This writes ward to mise.toml in your repo.", True),
            ("valid built-in ward + added in v4.611.0", "mise 2026.12.18+ (whose built-in Aqua registry includes ward; ward was added in aqua-registry v4.611.0).", False),
            ("valid upgrade-only advice", "If your local mise installation is older than 2026.12.18, update mise to 2026.12.18+ first so its built-in Aqua registry includes ward (added in aqua-registry v4.611.0).", False),
            ("valid global install", "Run mise use -g aqua:whereisdw/ward on Apple Silicon macOS.", False),
        )
        for label, sample, expect_violation in cases:
            with self.subTest(case=label):
                violations = _find_mise_registry_claim_violations(sample)
                if expect_violation:
                    self.assertTrue(violations, msg=f"expected violation for {label!r}")
                else:
                    self.assertEqual(violations, [], msg=f"unexpected violation for {label!r}: {violations}")

    def test_checksum_command_rule_table_and_archive_roundtrip(self) -> None:
        cases = (
            ("mise which quoted", '<pre><code>shasum -a 256 "$(mise which ward)"</code></pre>', True),
            ("which unquoted", "<pre><code>shasum -a 256 $(which ward)</code></pre>", True),
            ("compact flag local bin", "<pre><code>shasum -a256 ~/.local/bin/ward</code></pre>", True),
            ("sha256sum homebrew bin", "<pre><code>sha256sum /opt/homebrew/bin/ward</code></pre>", True),
            ("cargo bin path", "<pre><code>shasum -a 256 ~/.cargo/bin/ward</code></pre>", True),
            ("openssl command -v", '<pre><code>openssl dgst -sha256 "$(command -v ward)"</code></pre>', True),
            ("extracted local binary", "<pre><code>shasum -a 256 ./ward</code></pre>", True),
            ("inline code binary hash", '<code>shasum -a 256 "$(mise which ward)"</code>', True),
            ("valid shasum -c archive", "<pre><code>shasum -a 256 -c ward-darwin-arm64.tar.gz.sha256</code></pre>", False),
            ("valid shasum tarball", "<pre><code>shasum -a 256 ward-darwin-arm64.tar.gz</code></pre>", False),
            ("valid sha256sum -c archive", "<pre><code>sha256sum -c ward-darwin-arm64.tar.gz.sha256</code></pre>", False),
        )
        for label, snippet, expect_violation in cases:
            with self.subTest(case=label):
                violations = _find_checksum_command_violations(snippet)
                if expect_violation:
                    self.assertTrue(violations, msg=f"expected violation for {label!r}")
                else:
                    self.assertEqual(violations, [], msg=f"unexpected violation for {label!r}: {violations}")

        # Verify scripts/release checksum format passes `shasum -a 256 -c` on the archive
        # and differs from the extracted binary digest.
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = pathlib.Path(tmpdir)
            bin_path = tmp / "ward"
            bin_path.write_bytes(b"#!/bin/sh\necho ward test binary\n")
            archive = tmp / "ward-darwin-arm64.tar.gz"
            with tarfile.open(archive, "w:gz") as tf:
                tf.add(bin_path, arcname="ward")
            gen = subprocess.run(
                ["shasum", "-a", "256", "ward-darwin-arm64.tar.gz"],
                cwd=tmp,
                check=True,
                capture_output=True,
                text=True,
            )
            sha_file = tmp / "ward-darwin-arm64.tar.gz.sha256"
            sha_file.write_text(gen.stdout, encoding="utf-8")

            verify = subprocess.run(
                ["shasum", "-a", "256", "-c", "ward-darwin-arm64.tar.gz.sha256"],
                cwd=tmp,
                capture_output=True,
                text=True,
            )
            self.assertEqual(verify.returncode, 0, msg=verify.stderr)
            self.assertIn("ward-darwin-arm64.tar.gz: OK", verify.stdout)

            bin_hash = subprocess.run(
                ["shasum", "-a", "256", str(bin_path)],
                check=True,
                capture_output=True,
                text=True,
            ).stdout.split()[0]
            archive_hash = gen.stdout.split()[0]
            self.assertNotEqual(bin_hash, archive_hash)

    def test_seven_day_default_scan_and_days_30_expansion(self) -> None:
        scan_sec = _section_html(self.html, "default-7-day-scan")
        self.assertIn("const DEFAULT_DAYS: u64 = 7;", self.main_rs)
        self.assertIn("const WIDER_HISTORY_DAYS: u64 = 30;", self.main_rs)

        for token in (
            "last 7 days",
            "ward audit",
            "ward audit --days 30",
            "Older history? Try: ward audit --days 30",
            "ward audit --since-last",
            "ward audit --json",
            "ward audit --share --markdown",
        ):
            with self.subTest(scan_token=token):
                self.assertIn(token, scan_sec)

        violations = []
        for lineno, line in enumerate(self.html.splitlines(), 1):
            for label in _find_line_violations(line):
                violations.append(f"{GUIDE.relative_to(ROOT)}:{lineno} ({label}): {line.strip()}")
        self.assertEqual(violations, [], msg="\n".join(violations))

    def test_truthful_local_write_disclosure_and_no_forbidden_strings(self) -> None:
        for forbidden in FORBIDDEN_STRINGS:
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(
                    forbidden.lower(),
                    self.html.lower(),
                    msg=f"guide contains forbidden string: {forbidden!r}",
                )

        for pattern, reason in FORBIDDEN_WRITE_PATTERNS:
            with self.subTest(write_rule=reason):
                match = pattern.search(self.plain)
                if match is not None:
                    self.fail(f"all-0010 violation: {reason} (matched {match.group(0)!r})")

        install_sec = _section_html(self.html, "mise-aqua-install")
        note_match = re.search(r'<p\s+class="note">(.*?)</p>', install_sec, flags=re.DOTALL)
        self.assertIsNotNone(note_match, msg="missing .note disclosure in #mise-aqua-install")
        assert note_match is not None
        faq_sec = _section_html(self.html, "faq")
        faq_ld = next(d for d in self.json_ld if isinstance(d, dict) and d.get("@type") == "FAQPage")
        faq_ld_text = " ".join(e["acceptedAnswer"]["text"] for e in faq_ld.get("mainEntity", []))

        for surface_name, text in (
            ("#mise-aqua-install .note", note_match.group(1)),
            ("#faq", faq_sec),
            ("FAQPage JSON-LD", faq_ld_text),
        ):
            for token in (
                "~/.config/mise/config.toml",
                "~/.zshrc",
                "~/.local/state/ward/last-audit.json",
                "zero network calls",
                "zero telemetry",
                "[masked]",
            ):
                with self.subTest(surface=surface_name, token=token):
                    self.assertIn(token, text)

    def test_scan_scope_and_static_analysis_boundaries(self) -> None:
        scope_sec = _section_html(self.html, "what-ward-scans")
        for token in (
            "~/.claude/projects/**/*.jsonl",
            "~/.codex/sessions/**/*.jsonl",
            "~/.claude/history.jsonl",
            "~/.codex/history.jsonl",
            "~/.codex/rules/default.rules",
            ".claude/settings.local.json",
            "~/.ssh",
            ".env",
            "[masked]",
            "rm -rf",
            "git reset --hard",
            "DROP TABLE",
            "curl",
            "&amp;&amp;",
            "||",
            ";",
            "|",
            "bash -c",
            "redirections",
            "Static log analysis only",
            "without executing",
            "external scripts",
            "eval",
        ):
            with self.subTest(scope_token=token):
                self.assertIn(token, scope_sec)

    def test_lidnight_pro_l2_note_and_ward_pro_guard(self) -> None:
        def find_compatibility_violations(note_text: str) -> list[str]:
            lowered = note_text.lower()
            violations: list[str] = []
            if not re.search(r"\bapple\s+silicon\s+macbooks?\s+only\b", lowered):
                violations.append("missing 'Apple Silicon MacBooks only' restriction")
            if "macos 13+" not in lowered:
                violations.append("missing 'macOS 13+' requirement")
            if not re.search(
                r"\bintel\s+macs?\s+(?:are\s+)?not\s+supported\b|\bno\s+intel\b",
                lowered,
            ):
                violations.append("missing explicit Intel Mac non-support disclosure")
            if re.search(
                r"\b(?:on|for)\s+macos\b|\ball\s+macbooks?\b|\bany\s+mac\b|\bintel\s+and\s+apple\s+silicon\b|\bapple\s+silicon\s+and\s+intel\b",
                lowered,
            ):
                violations.append("contains unqualified macOS or Intel-inclusive claim")
            return violations

        compat_cases = (
            (
                "unqualified_on_macos",
                "Running agents overnight on macOS with the lid closed? Lidnight Pro (one-time purchase) keeps your MacBook awake.",
                True,
            ),
            (
                "apple_silicon_without_intel_exclusion",
                "Lidnight Pro (one-time purchase; Apple Silicon MacBooks only, macOS 13+) keeps your MacBook awake.",
                True,
            ),
            (
                "intel_exclusion_without_apple_silicon",
                "Lidnight Pro (one-time purchase; macOS 13+, Intel Macs not supported) keeps your MacBook awake.",
                True,
            ),
            (
                "missing_macos_13_plus",
                "Lidnight Pro (one-time purchase; Apple Silicon MacBooks only, Intel Macs not supported) keeps your MacBook awake.",
                True,
            ),
            (
                "claims_intel_and_apple_silicon",
                "Lidnight Pro (one-time purchase; Apple Silicon and Intel Macs, macOS 13+, Intel Macs not supported) keeps your MacBook awake.",
                True,
            ),
            (
                "valid_comma_disclosure",
                "Running agents overnight on an Apple Silicon MacBook with the lid closed? Lidnight Pro (one-time purchase; Apple Silicon MacBooks only, macOS 13+, Intel Macs not supported) keeps your MacBook awake.",
                False,
            ),
            (
                "valid_parenthetical_disclosure",
                "Lidnight Pro (one-time purchase; Apple Silicon MacBooks only (macOS 13+; Intel Macs are not supported)) keeps your MacBook awake.",
                False,
            ),
        )
        for case_name, sample, expect_violation in compat_cases:
            with self.subTest(compat_case=case_name):
                hits = find_compatibility_violations(sample)
                self.assertEqual(bool(hits), expect_violation, msg=f"{case_name}: {hits}")

        raw_html = GUIDE.read_text(encoding="utf-8")
        self.assertIsNone(
            re.search(r"\bward[\s-]+pro\b", raw_html, flags=re.IGNORECASE),
            "Guide must never contain unreleased ward Pro wording",
        )
        article_match = re.search(
            r"<article\b[^>]*>(.*?)</article>", raw_html, flags=re.DOTALL | re.IGNORECASE
        )
        self.assertIsNotNone(article_match, "Expected <article> block")
        assert article_match is not None
        article_html = article_match.group(1)

        faq_match = re.search(
            r'<section\b[^>]*\bid="faq"[^>]*>', article_html, flags=re.IGNORECASE
        )
        self.assertIsNotNone(faq_match, 'Expected <section id="faq"> inside <article>')
        assert faq_match is not None
        before_faq = article_html[: faq_match.start()]

        l2_url = "https://lidnight.app/en/buy/?from=ward-audit"
        link_re = re.compile(
            rf'<a\s+href="{re.escape(l2_url)}"[^>]*>Lidnight Pro</a>'
        )
        matching_ps = [
            p_html
            for p_html in re.findall(r"<p\b[^>]*>(.*?)</p>", before_faq, flags=re.DOTALL)
            if link_re.search(p_html)
        ]
        self.assertEqual(
            len(matching_ps),
            1,
            "Expected exactly one Lidnight Pro L2 <p> note inside <article> before #faq",
        )
        note_html = matching_ps[0]
        note_plain = " ".join(html_lib.unescape(re.sub(r"<[^>]+>", "", note_html)).split())
        for token in (
            "free (MIT)",
            "separate Mac app",
            "one-time purchase",
            "Apple Silicon MacBooks only",
            "macOS 13+",
            "Intel Macs not supported",
            "lid closed",
        ):
            self.assertIn(
                token.lower(),
                note_plain.lower(),
                f"Lidnight Pro L2 note missing factual separation token {token!r}",
            )
        self.assertEqual(
            find_compatibility_violations(note_plain),
            [],
            f"Lidnight Pro L2 note failed compatibility disclosure rule: {note_plain!r}",
        )
        self.assertIn(
            'ward audit <span class="flag">--since-last</span>',
            note_html,
            'Lidnight Pro L2 note must wrap --since-last in <span class="flag">',
        )

    def test_mise_aqua_install_raycast_store_requires_local_ward_cli_first(self) -> None:
        install_sec = _section_html(self.html, "mise-aqua-install")
        cargo_cmd = f"cargo install --git {REPO_URL}"
        store_url = f"{SCHEME}raycast.com/dawon_lee/ward-audit"
        store_href = f'href="{store_url}"'
        guide_href = 'href="../raycast-ai-agent-audit/"'
        prereq = "after installing the local ward CLI"
        symlink_note = (
            "if you installed via mise, first symlink ward to ~/.local/bin/ward so Raycast detects it; "
            "Homebrew, curl, and Cargo at ~/.cargo/bin/ward are detected automatically"
        )
        note_marker = '<p class="note">'

        def find_raycast_prereq_violations(paragraph_html: str) -> list[str]:
            violations: list[str] = []
            if store_href not in paragraph_html:
                return ["missing_store_href"]
            if guide_href not in paragraph_html:
                violations.append("missing_guide_href")
            before_store_html = paragraph_html.split(store_href, 1)[0]
            before_store_plain = " ".join(
                html_lib.unescape(re.sub(r"<[^>]+>", "", before_store_html)).split()
            )
            if prereq not in before_store_plain:
                violations.append("missing_or_late_cli_prereq")
            before_lower = before_store_plain.lower()
            if not (
                "mise" in before_lower
                and "symlink" in before_lower
                and "~/.local/bin/ward" in before_store_plain
            ):
                violations.append("missing_or_late_mise_symlink_prereq")
            if re.search(r"\bmise\s+or\s+cargo\b|\bcargo\b[^;.)]*\bsymlink\b", before_lower):
                violations.append("false_cargo_symlink_prereq")
            if "~/.cargo/bin/ward" not in before_store_plain:
                violations.append("missing_cargo_auto_detect_path")
            return violations

        self.assertIn(cargo_cmd, install_sec, msg="#mise-aqua-install missing cargo install command")
        self.assertIn(store_href, install_sec, msg="#mise-aqua-install missing official Raycast Store link")
        self.assertIn(note_marker, install_sec, msg="#mise-aqua-install missing .note disclosure")
        self.assertLess(
            install_sec.index(cargo_cmd),
            install_sec.index(store_href),
            msg="Raycast Store link must appear right below cargo install --git in #mise-aqua-install",
        )
        self.assertLess(
            install_sec.index(store_href),
            install_sec.index(note_marker),
            msg="Raycast Store link must appear before the .note disclosure in #mise-aqua-install",
        )

        paragraphs = re.findall(r"<p\b[^>]*>.*?</p>", install_sec, flags=re.DOTALL | re.IGNORECASE)
        raycast_ps = [p for p in paragraphs if store_href in p]
        self.assertEqual(len(raycast_ps), 1, msg="expected 1 Raycast Store paragraph in #mise-aqua-install")
        raycast_p = raycast_ps[0]
        raycast_plain = " ".join(html_lib.unescape(re.sub(r"<[^>]+>", "", raycast_p)).split())

        self.assertIn(prereq, raycast_p, msg=f"Raycast Store paragraph must contain {prereq!r}")
        self.assertIn(guide_href, raycast_p, msg="Raycast Store paragraph must link to ../raycast-ai-agent-audit/")
        self.assertIn(
            symlink_note,
            raycast_plain,
            msg=f"Raycast Store paragraph must contain {symlink_note!r}",
        )
        self.assertLess(
            raycast_p.index(prereq),
            raycast_p.index(store_href),
            msg="Raycast Store paragraph must state 'after installing the local ward CLI' before the Store link",
        )
        self.assertLess(
            raycast_p.index("~/.local/bin/ward"),
            raycast_p.index(store_href),
            msg="Raycast Store paragraph must state the ~/.local/bin/ward symlink step before the Store link",
        )

        cases = (
            (
                "missing_cli_prereq",
                f'<p>Install from the <a {store_href}>Raycast Store</a> (see <a {guide_href}>Raycast guide</a>).</p>',
                ["missing_or_late_cli_prereq", "missing_or_late_mise_symlink_prereq", "missing_cargo_auto_detect_path"],
            ),
            (
                "cli_prereq_after_store_link",
                f'<p>Install from the <a {store_href}>Raycast Store</a> after installing the local ward CLI (symlink mise to ~/.local/bin/ward; Cargo at ~/.cargo/bin/ward is detected automatically; <a {guide_href}>guide</a>).</p>',
                ["missing_or_late_cli_prereq", "missing_or_late_mise_symlink_prereq", "missing_cargo_auto_detect_path"],
            ),
            (
                "missing_symlink_guidance",
                f'<p>after installing the local ward CLI above (Cargo at ~/.cargo/bin/ward is detected automatically), install from the <a {store_href}>Raycast Store</a> (<a {guide_href}>guide</a>).</p>',
                ["missing_or_late_mise_symlink_prereq"],
            ),
            (
                "false_cargo_in_symlink",
                f'<p>after installing the local ward CLI (if you installed via mise or Cargo, symlink ward to ~/.local/bin/ward; ~/.cargo/bin/ward), install from <a {store_href}>Raycast Store</a> (<a {guide_href}>guide</a>).</p>',
                ["false_cargo_symlink_prereq"],
            ),
            (
                "missing_mise_in_symlink",
                f'<p>after installing the local ward CLI (if you installed via Cargo, symlink ward to ~/.local/bin/ward; ~/.cargo/bin/ward), install from <a {store_href}>Raycast Store</a> (<a {guide_href}>guide</a>).</p>',
                ["missing_or_late_mise_symlink_prereq", "false_cargo_symlink_prereq"],
            ),
            (
                "wrong_symlink_target_path",
                f'<p>after installing the local ward CLI (if you installed via mise, symlink ward to /tmp/ward; Cargo at ~/.cargo/bin/ward is auto-detected), install from <a {store_href}>Raycast Store</a> (<a {guide_href}>guide</a>).</p>',
                ["missing_or_late_mise_symlink_prereq"],
            ),
            (
                "missing_cargo_auto_detect_path",
                f'<p>after installing the local ward CLI (if you installed via mise, symlink ward to ~/.local/bin/ward), install from <a {store_href}>Raycast Store</a> (<a {guide_href}>guide</a>).</p>',
                ["missing_cargo_auto_detect_path"],
            ),
            (
                "symlink_guidance_after_store_link",
                f'<p>after installing the local ward CLI, install from <a {store_href}>Raycast Store</a> (mise: symlink to ~/.local/bin/ward; ~/.cargo/bin/ward; <a {guide_href}>guide</a>).</p>',
                ["missing_or_late_mise_symlink_prereq", "missing_cargo_auto_detect_path"],
            ),
            (
                "valid_actual_paragraph",
                raycast_p,
                [],
            ),
        )
        for case_name, sample, expected in cases:
            with self.subTest(raycast_prereq_case=case_name):
                self.assertEqual(find_raycast_prereq_violations(sample), expected)

    def test_mise_aqua_install_raycast_guided_setup_view_table(self) -> None:
        def find_guided_setup_view_violations(item_plain: str) -> list[str]:
            violations: list[str] = []
            lower = item_plain.lower()
            if "guided setup view" not in lower:
                violations.append("missing-guided-setup-view")
            if "enoent" not in lower:
                violations.append("missing-enoent")
            if not re.search(r"copyable\s+homebrew\b[^.]*\bcargo\b", lower):
                violations.append("missing-copyable-brew-cargo")
            if re.search(r"(?:guided setup view|copyable)[^.]*\bcurl\b", lower):
                violations.append("false-copyable-curl")
            if "re-check" not in lower:
                violations.append("missing-recheck")
            if not re.search(r"\bmise\b[^;.)]*symlink[^;.)]*~/\.local/bin/ward", lower):
                violations.append("missing-mise-symlink")
            if re.search(r"\bmise\s+or\s+cargo\b|\bcargo\b[^;.)]*\bsymlink\b", lower):
                violations.append("false-cargo-symlink")
            if "~/.cargo/bin/ward" not in lower:
                violations.append("missing-cargo-auto-detect-path")
            return violations

        install_sec = _section_html(self.html, "mise-aqua-install")
        store_href = f'href="{SCHEME}raycast.com/dawon_lee/ward-audit"'
        paragraphs = re.findall(r"<p\b[^>]*>.*?</p>", install_sec, flags=re.DOTALL | re.IGNORECASE)
        raycast_ps = [p for p in paragraphs if store_href in p]
        self.assertEqual(len(raycast_ps), 1, msg="expected 1 Raycast Store paragraph in #mise-aqua-install")
        raycast_plain = " ".join(html_lib.unescape(re.sub(r"<[^>]+>", "", raycast_ps[0])).split())

        self.assertEqual(
            find_guided_setup_view_violations(raycast_plain),
            [],
            msg=f"#mise-aqua-install Raycast paragraph failed guided setup view check: {raycast_plain!r}",
        )

        valid_sample = (
            "Raycast extension on macOS — after installing the local ward CLI above "
            "(if you installed via mise, first symlink ward to ~/.local/bin/ward so Raycast "
            "detects it; Homebrew, curl, and Cargo at ~/.cargo/bin/ward are detected automatically), "
            "install the official extension in one click from the Raycast Store "
            "(see the Raycast guide for setup details). If the ward CLI is missing on first run, "
            "the extension opens a guided setup view instead of a raw ENOENT error, with copyable "
            "Homebrew (Apple Silicon) and Cargo (Intel Mac) install commands and a re-check action "
            "once installed."
        )
        cases = (
            ("valid", valid_sample, []),
            (
                "missing_guided_setup_view",
                valid_sample.replace("guided setup view", "setup screen"),
                ["missing-guided-setup-view"],
            ),
            (
                "missing_enoent",
                valid_sample.replace("ENOENT", "missing binary"),
                ["missing-enoent"],
            ),
            (
                "missing_copyable_brew_cargo",
                valid_sample.replace(
                    "copyable Homebrew (Apple Silicon) and Cargo (Intel Mac)",
                    "install",
                ),
                ["missing-copyable-brew-cargo"],
            ),
            (
                "false_copyable_curl",
                valid_sample.replace(
                    "Homebrew (Apple Silicon) and Cargo (Intel Mac)",
                    "Homebrew and curl",
                ),
                ["missing-copyable-brew-cargo", "false-copyable-curl"],
            ),
            (
                "false_copyable_curl_alongside_cargo",
                valid_sample.replace(
                    "Cargo (Intel Mac)",
                    "Cargo (Intel Mac), and curl",
                ),
                ["false-copyable-curl"],
            ),
            (
                "missing_recheck",
                valid_sample.replace("re-check", "retry"),
                ["missing-recheck"],
            ),
            (
                "missing_mise_symlink",
                valid_sample.replace(
                    "if you installed via mise, first symlink ward to ~/.local/bin/ward so Raycast detects it; ",
                    "",
                ),
                ["missing-mise-symlink"],
            ),
            (
                "false_cargo_symlink",
                valid_sample.replace(
                    "if you installed via mise, first symlink",
                    "if you installed via mise or Cargo, first symlink",
                ),
                ["false-cargo-symlink"],
            ),
            (
                "missing_cargo_auto_detect_path",
                valid_sample.replace(" at ~/.cargo/bin/ward", ""),
                ["missing-cargo-auto-detect-path"],
            ),
        )
        for label, sample, expected in cases:
            with self.subTest(case=label):
                self.assertEqual(find_guided_setup_view_violations(sample), expected)


if __name__ == "__main__":
    unittest.main(verbosity=2)
