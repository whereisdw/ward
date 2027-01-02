#!/usr/bin/env python3
"""Offline regression tests for docs/claude-code-overnight-audit/index.html.

Verifies inline styling, nav flex-wrap: wrap, TechArticle/BreadcrumbList/FAQPage
JSON-LD, canonical/og:url/og:image metadata, cross-links to all 13 existing
guides, overnight --since-last morning check & 5-line --share summary & Lidnight
Pro pairing grounded in src/main.rs, 7-day default scan + --days 30 expansion
guidance, install channels (curl/Homebrew/mise/Cargo), truthful local write
disclosures, and zero forbidden strings or external scripts/stylesheets.
"""

from __future__ import annotations

import html as html_lib
import json
import pathlib
import re
import sys
import unittest
import xml.etree.ElementTree as ET

SCRIPTS_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from test_default_window_docs import _find_line_violations
from test_truthful_write_claims import FORBIDDEN_WRITE_PATTERNS, _plain_text

ROOT = SCRIPTS_DIR.parent
GUIDE = ROOT / "docs" / "claude-code-overnight-audit" / "index.html"
REFERENCE_GUIDE = ROOT / "docs" / "homebrew-cli-json-audit" / "index.html"
SITEMAP_XML = ROOT / "docs" / "sitemap.xml"
MAIN_RS = ROOT / "src" / "main.rs"

SCHEME = "https" + "://"
PAGES_URL = f"{SCHEME}whereisdw.github.io/ward/"
GUIDE_URL = f"{PAGES_URL}claude-code-overnight-audit/"
OG_IMAGE_URL = f"{PAGES_URL}og-card.png"
REPO_URL = f"{SCHEME}github.com/whereisdw/ward"
LIDNIGHT_URL = f"{SCHEME}lidnight.app/en/buy/?from=ward-audit"
RAYCAST_STORE_URL = f"{SCHEME}raycast.com/dawon_lee/ward-audit"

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
    "mise-aqua-ai-agent-audit",
    "claude-code-settings-local-audit",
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

_MISE_VIOLATION_RULES = (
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


_SINCE_LAST_CMD_RE = re.compile(r"\bward\s+audit\b[^\n#]*--since-last\b")
_TIME_BOUNDARY_COMMENT_RE = re.compile(
    r"^#.*\b(?:next\s+morning|tomorrow|next\s+day|morning\s+after|later\s+day)\b",
    re.IGNORECASE,
)
_CHAINED_SINCE_LAST_RE = re.compile(
    r"\bward\s+audit\b[^\n#]*--since-last\b[^\n#]*(?:&&|;)\s*ward\s+audit\b[^\n#]*--since-last\b"
)


def _find_since_last_double_run_violations(doc_html: str) -> list[str]:
    """Reject code blocks that run --since-last twice in the same morning/session.

    Every `ward audit --since-last` invocation (including --share, --markdown,
    --json) immediately advances ~/.local/state/ward/last-audit.json, so a
    second uncommented --since-last run in the same session diffs against the
    checkpoint just saved and drops overnight risks.
    """
    violations: list[str] = []
    for block in re.findall(r"<pre>\s*<code\b[^>]*>(.*?)</code>\s*</pre>", doc_html, flags=re.DOTALL | re.IGNORECASE):
        text = html_lib.unescape(block)
        since_last_in_phase = 0
        for raw_line in text.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            if line.startswith("#"):
                if _TIME_BOUNDARY_COMMENT_RE.search(line):
                    since_last_in_phase = 0
                continue
            if _CHAINED_SINCE_LAST_RE.search(line):
                violations.append(f"chained --since-last double run in one line: {line}")
                continue
            if _SINCE_LAST_CMD_RE.search(line):
                since_last_in_phase += 1
                if since_last_in_phase >= 2:
                    violations.append(
                        f"sequential --since-last command in same phase wipes overnight delta: {line}"
                    )
    return violations


_BARE_SHARE_RE = re.compile(r"\bward\s+audit\s+--share\b")
_SINCE_LAST_SHARE_RE = re.compile(r"\bward\s+audit\s+--since-last\s+--share\b")
_SINCE_LAST_SHARE_OUTPUT_RE = re.compile(
    r"ward\s+audit\s+\(since\s+last\s+check\)|checked\s+\d+/7\s+days"
)


def _find_share_scope_mismatch_violations(doc_html: str) -> list[str]:
    """Reject mismatched bare `ward audit --share` claims paired with `--since-last --share` output."""
    violations: list[str] = []
    lead_match = re.search(r'<p\s+class="lead">(.*?)</p>', doc_html, flags=re.DOTALL | re.IGNORECASE)
    if lead_match is not None:
        lead_text = re.sub(r"<[^>]+>", "", html_lib.unescape(lead_match.group(1)))
        if _BARE_SHARE_RE.search(lead_text) and not _SINCE_LAST_SHARE_RE.search(lead_text):
            violations.append("lead claims bare `ward audit --share` reviews overnight delta")

    for m in re.finditer(
        r"(<p\b[^>]*>.*?</p>)\s*<pre>\s*<code\b[^>]*>(.*?)</code>\s*</pre>",
        doc_html,
        flags=re.DOTALL | re.IGNORECASE,
    ):
        intro_text = re.sub(r"<[^>]+>", "", html_lib.unescape(m.group(1)))
        code_text = html_lib.unescape(m.group(2))
        if _SINCE_LAST_SHARE_OUTPUT_RE.search(code_text):
            if not _SINCE_LAST_SHARE_RE.search(intro_text):
                violations.append(
                    "`(since last check)` / `checked N/7 days` share example is not introduced as `ward audit --since-last --share`"
                )
    return violations


class OvernightAuditGuideTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not GUIDE.is_file():
            raise AssertionError(f"missing guide page: {GUIDE}")
        cls.html = re.sub(r'<span class="flag">([^<]*)</span>', r"\1", GUIDE.read_text(encoding="utf-8"))
        cls.plain = _plain_text(GUIDE)
        cls.ref_html = REFERENCE_GUIDE.read_text(encoding="utf-8")
        cls.main_rs = MAIN_RS.read_text(encoding="utf-8")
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
        self.assertIn("overnight", article.get("headline", "").lower())

        breadcrumbs = [d for d in self.json_ld if isinstance(d, dict) and d.get("@type") == "BreadcrumbList"]
        self.assertEqual(len(breadcrumbs), 1, msg="expected exactly 1 BreadcrumbList JSON-LD block")
        items = breadcrumbs[0].get("itemListElement", [])
        self.assertTrue(any(item.get("item") == PAGES_URL for item in items if isinstance(item, dict)))
        self.assertTrue(any(item.get("item") == GUIDE_URL for item in items if isinstance(item, dict)))

        faq_blocks = [d for d in self.json_ld if isinstance(d, dict) and d.get("@type") == "FAQPage"]
        self.assertEqual(len(faq_blocks), 1, msg="expected exactly 1 FAQPage JSON-LD block")
        self.assertGreaterEqual(len(faq_blocks[0].get("mainEntity", [])), 3)

    def test_cross_links_to_all_thirteen_existing_guides(self) -> None:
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

    def test_overnight_workflow_share_summary_and_lidnight_pairing(self) -> None:
        for rust_symbol in (
            "fn format_share_summary_with_rules",
            "fn format_share_markdown_with_rules",
            "separate Mac app Lidnight Pro",
            LIDNIGHT_URL,
        ):
            with self.subTest(main_rs_symbol=rust_symbol):
                self.assertIn(rust_symbol, self.main_rs)

        workflow_sec = _section_html(self.html, "overnight-workflow")
        for token in (
            "ward audit --since-last",
            "ward audit --since-last --share | pbcopy",
            "choose ONE",
            "updates the checkpoint",
            "~/.local/state/ward/last-audit.json",
            "~/.claude/projects/**/*.jsonl",
            "~/.codex/sessions/**/*.jsonl",
            ".claude/settings.local.json",
            "~/.codex/rules/default.rules",
            "mtime",
            "rules_findings",
            "[masked]",
        ):
            with self.subTest(workflow_token=token):
                self.assertIn(token, workflow_sec)

        share_sec = _section_html(self.html, "share-summary")
        for token in (
            "5-line",
            "ward audit --since-last --share",
            "ward audit --share",
            "last 7 days",
            "ward audit (since last check)",
            "secret-file hits",
            "live-looking secrets sent to model",
            "destructive commands",
            "network commands",
            "Read-only local scan",
            f"Install: {REPO_URL}",
            "ward audit --since-last --share --markdown",
            "ward audit --since-last --json",
            "checkpoint_saved",
            "also update <code>~/.local/state/ward/last-audit.json</code>",
        ):
            with self.subTest(share_token=token):
                self.assertIn(token, share_sec)

        self.assertEqual(_find_since_last_double_run_violations(self.html), [])
        self.assertEqual(_find_share_scope_mismatch_violations(self.html), [])

        lidnight_sec = _section_html(self.html, "lidnight-pairing")
        for token in (
            "separate Mac app",
            "Lidnight Pro",
            f'href="{LIDNIGHT_URL}"',
            "one-time purchase",
            "lid closed",
        ):
            with self.subTest(lidnight_token=token):
                self.assertIn(token, lidnight_sec)

    def test_since_last_double_run_and_share_scope_rule_tables(self) -> None:
        double_run_cases = (
            (
                "sequential morning --since-last then --share",
                "<pre><code># 1) Before bed\nward audit --since-last\n# 2) Next morning\nward audit --since-last\n# 3) Optional\nward audit --since-last --share | pbcopy</code></pre>",
                True,
            ),
            (
                "sequential morning --since-last then --markdown",
                "<pre><code># Next morning\nward audit --since-last\nward audit --since-last --share --markdown</code></pre>",
                True,
            ),
            (
                "sequential morning --since-last then --json",
                "<pre><code># Next morning\nward audit --since-last\nward audit --since-last --json</code></pre>",
                True,
            ),
            (
                "chained with && on one line",
                "<pre><code>ward audit --since-last && ward audit --since-last --share</code></pre>",
                True,
            ),
            (
                "two --since-last without night/morning boundary",
                "<pre><code>ward audit --since-last\nward audit --since-last --share</code></pre>",
                True,
            ),
            (
                "valid before bed + single morning choice with commented alt",
                "<pre><code># 1) Before bed\nward audit --since-last\n# 2) Next morning — choose ONE\nward audit --since-last\n# ward audit --since-last --share | pbcopy</code></pre>",
                False,
            ),
            (
                "valid single morning --since-last --share",
                "<pre><code># Next morning\nward audit --since-last --share | pbcopy</code></pre>",
                False,
            ),
            (
                "valid --since-last followed by non-checkpoint --days 1 --share",
                "<pre><code># Next morning\nward audit --since-last\nward audit --days 1 --share</code></pre>",
                False,
            ),
        )
        for label, snippet, expect_violation in double_run_cases:
            with self.subTest(double_run_case=label):
                violations = _find_since_last_double_run_violations(snippet)
                if expect_violation:
                    self.assertTrue(violations, msg=f"expected violation for {label!r}")
                else:
                    self.assertEqual(violations, [], msg=f"unexpected violation for {label!r}: {violations}")

        share_scope_cases = (
            (
                "lead uses bare --share for overnight",
                '<p class="lead">Use <code>ward audit --since-last</code> and <code>ward audit --share</code> overnight.</p>',
                True,
            ),
            (
                "since-last output introduced as bare --share",
                '<p>Run <code>ward audit --share</code>:</p><pre><code>ward audit (since last check) · 3 sessions\n  Read-only local scan · checked 5/7 days</code></pre>',
                True,
            ),
            (
                "checked X/7 days output introduced as bare --share",
                '<p><code>ward audit --share</code> prints:</p><pre><code>ward audit (last 7 days)\n  Read-only local scan · checked 4/7 days</code></pre>',
                True,
            ),
            (
                "valid lead with --since-last --share",
                '<p class="lead">Use <code>ward audit --since-last</code> or <code>ward audit --since-last --share</code> overnight.</p>',
                False,
            ),
            (
                "valid since-last output introduced with --since-last --share",
                '<p><code>ward audit --since-last --share</code> prints (plain <code>ward audit --share</code> shows last 7 days):</p><pre><code>ward audit (since last check) · 3 sessions\n  Read-only local scan · checked 5/7 days</code></pre>',
                False,
            ),
            (
                "valid 7-day output introduced as bare --share",
                '<p><code>ward audit --share</code> prints:</p><pre><code>ward audit (last 7 days) · 3 sessions\n  Read-only local scan · no paths or secrets included</code></pre>',
                False,
            ),
        )
        for label, snippet, expect_violation in share_scope_cases:
            with self.subTest(share_scope_case=label):
                violations = _find_share_scope_mismatch_violations(snippet)
                if expect_violation:
                    self.assertTrue(violations, msg=f"expected violation for {label!r}")
                else:
                    self.assertEqual(violations, [], msg=f"unexpected violation for {label!r}: {violations}")

    def test_install_channels_and_truthful_local_write_disclosures(self) -> None:
        install_sec = _section_html(self.html, "install-and-privacy")
        for token in (
            f"curl -fsSL {REPO_URL}/releases/latest/download/install.sh | sh",
            "brew install whereisdw/ward/ward",
            "mise use -g aqua:whereisdw/ward",
            "mise 2026.12.18+",
            "aqua-registry v4.611.0",
            f"cargo install --git {REPO_URL}",
            f'href="{RAYCAST_STORE_URL}"',
            "Raycast Store",
            "1-click install",
            "Audit AI Agents",
            'href="../raycast-ai-agent-audit/"',
            "Apple Silicon macOS",
            "Intel Mac",
            "Linux",
        ):
            with self.subTest(install_token=token):
                self.assertIn(token, install_sec)

        for pattern, reason in _MISE_VIOLATION_RULES:
            with self.subTest(mise_rule=reason):
                self.assertIsNone(
                    pattern.search(self.plain),
                    msg=f"mise claim violation: {reason}",
                )

        note_match = re.search(r'<p\s+class="note">(.*?)</p>', install_sec, flags=re.DOTALL)
        self.assertIsNotNone(note_match, msg="missing .note disclosure in #install-and-privacy")
        assert note_match is not None
        faq_sec = _section_html(self.html, "faq")
        faq_ld = next(d for d in self.json_ld if isinstance(d, dict) and d.get("@type") == "FAQPage")
        faq_ld_text = " ".join(e["acceptedAnswer"]["text"] for e in faq_ld.get("mainEntity", []))

        for surface_name, text in (
            ("#install-and-privacy .note", note_match.group(1)),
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

    def test_faq_page_json_ld_matches_visible_faq_and_double_run_warning(self) -> None:
        faq_sec = _section_html(self.html, "faq")
        faq_plain = re.sub(
            r"\s+",
            " ",
            html_lib.unescape(re.sub(r"<[^>]+>", "", faq_sec)),
        ).strip()
        faq_ld = next(d for d in self.json_ld if isinstance(d, dict) and d.get("@type") == "FAQPage")
        entities = faq_ld.get("mainEntity", [])
        self.assertEqual(len(entities), 4, msg="expected 4 FAQPage entries in overnight audit guide")

        ld_answers: list[str] = []
        for idx, entry in enumerate(entities, 1):
            q = re.sub(r"\s+", " ", entry.get("name", "")).strip()
            a = re.sub(r"\s+", " ", entry.get("acceptedAnswer", {}).get("text", "")).strip()
            with self.subTest(faq_index=idx):
                self.assertIn(q, faq_plain, msg=f"FAQPage Q#{idx} missing from #faq: {q!r}")
                self.assertIn(a, faq_plain, msg=f"FAQPage A#{idx} missing from #faq: {a!r}")
            ld_answers.append(a)

        for surface_name, text in (("#faq", faq_plain), ("FAQPage JSON-LD", " ".join(ld_answers))):
            for warning_token in ("running it twice in a row", "0 overnight risks"):
                with self.subTest(surface=surface_name, warning_token=warning_token):
                    self.assertIn(warning_token, text)

    def test_seven_day_default_scan_and_days_30_expansion(self) -> None:
        scan_sec = _section_html(self.html, "default-7-day-scan")
        self.assertIn("const DEFAULT_DAYS: u64 = 7;", self.main_rs)
        self.assertIn("const WIDER_HISTORY_DAYS: u64 = 30;", self.main_rs)

        for token in (
            "last 7 days",
            "ward audit",
            "ward audit --days 30",
            "Older history? Try: ward audit --days 30",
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
            with self.subTest(scan_token=token):
                self.assertIn(token, scan_sec)

        violations = []
        for lineno, line in enumerate(self.html.splitlines(), 1):
            for label in _find_line_violations(line):
                violations.append(f"{GUIDE.relative_to(ROOT)}:{lineno} ({label}): {line.strip()}")
        self.assertEqual(violations, [], msg="\n".join(violations))

    def test_no_forbidden_strings_or_false_write_claims(self) -> None:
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

    def test_quick_install_first_and_no_duplicate_share_box_or_eight_guide_wall(self) -> None:
        after_h1 = self.html.split("</h1>", 1)[1]
        boxes = [
            html_lib.unescape(re.sub(r"<[^>]+>", "", b)).strip()
            for b in re.findall(
                r'<div\s+class="cmd-box"><pre><code[^>]*>(.*?)</code></pre>'
                r'<button\s+type="button"\s+class="copy-btn"\s+data-copy-pre\b[^>]*>Copy</button></div>',
                after_h1,
                flags=re.S,
            )
        ]
        self.assertGreater(len(boxes), 0)
        self.assertEqual(
            boxes[0],
            "brew install whereisdw/ward/ward\nward audit",
        )
        quick_sec = _section_html(self.html, "quick-install")
        self.assertIn("Apple Silicon Macs only", quick_sec)
        self.assertIn("<code>brew</code> does not run an audit for you", quick_sec)
        self.assertIn(f"{REPO_URL}/blob/main/install.sh", quick_sec)
        self.assertIn('href="#install"', quick_sec)
        self.assertRegex(self.html, r'\bid="install"')

        scan_sec = _section_html(self.html, "default-7-day-scan")
        scan_boxes = [
            html_lib.unescape(re.sub(r"<[^>]+>", "", b)).strip()
            for b in re.findall(r'<div\s+class="cmd-box"><pre><code[^>]*>(.*?)</code></pre>', scan_sec, flags=re.S)
        ]
        self.assertNotIn("ward audit --since-last --share", scan_boxes)
        m_related = re.search(r"Explore related workflows in the .*?</p>", scan_sec, flags=re.S)
        self.assertIsNotNone(m_related)
        assert m_related is not None
        related_links = re.findall(r'<a\s+href="\.\./[^"]+">', m_related.group(0))
        self.assertEqual(len(related_links), 3, msg=f"expected 3 related guide links, got {len(related_links)}")

    def test_install_section_raycast_guided_setup_view_and_symlink_table(self) -> None:
        def find_guided_setup_view_violations(text: str) -> list[str]:
            violations: list[str] = []
            lower = text.lower()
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
            if not re.search(r"\bmise\b[^.)]*symlink[^.)]*~/\.local/bin/ward", lower):
                violations.append("missing-mise-symlink")
            if re.search(r"\bmise\s+or\s+cargo\b[^.)]*symlink|\bcargo\b[^.)]*symlink[^.)]*~/\.local/bin/ward", lower):
                violations.append("false-cargo-symlink")
            if "~/.cargo/bin/ward" not in lower:
                violations.append("missing-cargo-auto-detect-path")
            return violations

        section = _section_html(self.html, "install-and-privacy")
        store_href = f'href="{RAYCAST_STORE_URL}"'
        paragraphs = re.findall(r"<p\b[^>]*>.*?</p>", section, flags=re.DOTALL | re.IGNORECASE)
        raycast_ps = [p for p in paragraphs if store_href in p]
        self.assertEqual(len(raycast_ps), 1, msg="expected 1 Raycast Store paragraph in #install-and-privacy")
        raycast_plain = " ".join(html_lib.unescape(re.sub(r"<[^>]+>", "", raycast_ps[0])).split())

        self.assertEqual(
            find_guided_setup_view_violations(raycast_plain),
            [],
            msg=f"#install-and-privacy Raycast paragraph failed guided setup view check: {raycast_plain!r}",
        )

        valid_sample = (
            "Raycast extension (macOS, 1-click install) — after installing the local ward CLI "
            "(if you installed via mise, first symlink ward to ~/.local/bin/ward so Raycast "
            "detects it; Homebrew, curl, and Cargo at ~/.cargo/bin/ward are detected automatically), "
            "install the official extension in one click from the Raycast Store to run "
            '7/30/90-day local audits from Raycast via the "Audit AI Agents" command (see the Raycast '
            "guide; keep ward audit --since-last in your terminal for overnight delta checks). If the "
            "ward CLI is missing on first run, the extension opens a guided setup view instead of a "
            "raw ENOENT error, with copyable Homebrew (Apple Silicon) and Cargo (Intel Mac) install "
            "commands and a re-check action once installed."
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
                    " (if you installed via mise, first symlink ward to ~/.local/bin/ward so Raycast detects it; Homebrew, curl, and Cargo at ~/.cargo/bin/ward are detected automatically)",
                    "",
                ),
                ["missing-mise-symlink", "missing-cargo-auto-detect-path"],
            ),
            (
                "false_cargo_symlink",
                valid_sample.replace(
                    "if you installed via mise, first symlink ward to ~/.local/bin/ward",
                    "if you installed via mise or Cargo, first symlink ward to ~/.local/bin/ward",
                ),
                ["false-cargo-symlink"],
            ),
        )
        for label, sample, expected in cases:
            with self.subTest(case=label):
                self.assertEqual(find_guided_setup_view_violations(sample), expected)

    def test_lidnight_tip_opt_out_auto_hide_and_sitemap_lastmod(self) -> None:
        for rust_symbol in (
            "--no-promo",
            "WARD_NO_PROMO",
            "WARD_NO_TIPS",
            "stdout_is_tty",
            "is_ci_env_with",
            "maybe_lidnight_tip_with",
            "tip_disabled_by_opt_out",
            "emit_lidnight_tip_if_eligible",
            "GITHUB_ACTIONS",
        ):
            with self.subTest(main_rs_symbol=rust_symbol):
                self.assertIn(rust_symbol, self.main_rs)

        def find_lidnight_tip_v0175_violations(text: str) -> list[str]:
            violations: list[str] = []
            for required in (
                "v0.1.75",
                "read-only",
                "--no-promo",
                "WARD_NO_PROMO=1",
                "WARD_NO_TIPS=1",
                "piped",
                "redirected",
                "--json",
                "--share",
                "CI",
                "automatically hidden",
                "one-time purchase",
            ):
                if required not in text:
                    violations.append(f"missing:{required}")
            if "v0.1.74" in text:
                violations.append("stale:v0.1.74")
            for expiring in ("half price", "half-price", "50%", "jan 16, 2027"):
                if expiring in text.lower():
                    violations.append(f"expiring:{expiring}")
            return violations

        lidnight_sec = _section_html(self.html, "lidnight-pairing")
        lidnight_plain = " ".join(html_lib.unescape(re.sub(r"<[^>]+>", "", lidnight_sec)).split())
        faq_sec = _section_html(self.html, "faq")
        faq_plain = " ".join(html_lib.unescape(re.sub(r"<[^>]+>", "", faq_sec)).split())
        faq_ld = next(d for d in self.json_ld if isinstance(d, dict) and d.get("@type") == "FAQPage")
        faq_ld_text = " ".join(e["acceptedAnswer"]["text"] for e in faq_ld.get("mainEntity", []))

        for surface_name, text in (
            ("#lidnight-pairing", lidnight_plain),
            ("#faq", faq_plain),
            ("FAQPage JSON-LD", faq_ld_text),
        ):
            with self.subTest(surface=surface_name):
                self.assertEqual(
                    find_lidnight_tip_v0175_violations(text),
                    [],
                    msg=f"{surface_name} failed v0.1.75 Lidnight tip contract",
                )

        for expiring in ("half price", "half-price", "50%", "jan 16, 2027"):
            with self.subTest(page_expiring=expiring):
                self.assertNotIn(
                    expiring,
                    self.plain.lower(),
                    msg=f"static guide must not include expiring promo wording: {expiring!r}",
                )

        valid_tip_sample = (
            "Lidnight Pro (one-time purchase) keeps your MacBook awake. "
            "Since v0.1.75, interactive TTY runs print a single read-only Lidnight tip line; "
            "pass --no-promo or set WARD_NO_PROMO=1 / WARD_NO_TIPS=1 to hide it, and it is "
            "automatically hidden when stdout is piped or redirected, with --json or --share, "
            "or in CI environments."
        )
        for label, sample, expected in (
            ("valid", valid_tip_sample, []),
            ("stale_v0174", valid_tip_sample.replace("v0.1.75", "v0.1.74"), ["missing:v0.1.75", "stale:v0.1.74"]),
            ("missing_no_promo", valid_tip_sample.replace("--no-promo", ""), ["missing:--no-promo"]),
            ("missing_ward_no_promo", valid_tip_sample.replace("WARD_NO_PROMO=1", ""), ["missing:WARD_NO_PROMO=1"]),
            ("missing_ward_no_tips", valid_tip_sample.replace("WARD_NO_TIPS=1", ""), ["missing:WARD_NO_TIPS=1"]),
            (
                "expiring_half_price",
                valid_tip_sample + " Half price until Jan 16, 2027 (50% off).",
                ["expiring:half price", "expiring:50%", "expiring:jan 16, 2027"],
            ),
        ):
            with self.subTest(lidnight_tip_case=label):
                self.assertEqual(find_lidnight_tip_v0175_violations(sample), expected)

        self.assertTrue(SITEMAP_XML.is_file(), msg=f"missing sitemap.xml: {SITEMAP_XML}")
        tree = ET.parse(SITEMAP_XML)
        lastmod_by_loc: dict[str, str] = {}
        for url_el in tree.getroot():
            if url_el.tag.split("}")[-1] != "url":
                continue
            loc_text = ""
            lastmod_text = ""
            for child in url_el:
                local = child.tag.split("}")[-1]
                if local == "loc" and child.text:
                    loc_text = child.text.strip()
                elif local == "lastmod" and child.text:
                    lastmod_text = child.text.strip()
            if loc_text and lastmod_text:
                lastmod_by_loc[loc_text] = lastmod_text

        for url in (
            PAGES_URL,
            f"{PAGES_URL}llms.txt",
            f"{PAGES_URL}llms-full.txt",
            GUIDE_URL,
        ):
            with self.subTest(sitemap_url=url):
                self.assertEqual(
                    lastmod_by_loc.get(url),
                    "2027-01-01",
                    msg=f"expected sitemap.xml <lastmod> 2027-01-01 for {url}, got {lastmod_by_loc.get(url)!r}",
                )


if __name__ == "__main__":
    unittest.main(verbosity=2)
