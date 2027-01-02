#!/usr/bin/env python3
"""Offline regression gate for docs/ai-agent-share-markdown-report/index.html.

Verifies that the Share & Markdown Audit Report SEO/GEO guide stays aligned with:
- src/main.rs --share (5-line summary) and --share --markdown (Markdown table) output formats
- src/main.rs [masked] redaction (secret_value, pem_private_key, mask_credentials)
- --since-last daily delta & checked N/7 days streak, approval-rule findings row/suffix, clean stdout for pbcopy
- brew-first install ordering (Homebrew -> curl -> mise -> Cargo -> Raycast Store)
- 7-day default scan window with --days 30 hint and truthful local-write disclosures
- OG/Twitter/canonical tags, TechArticle/BreadcrumbList/FAQPage JSON-LD matching #faq, flag nowrap, and paste-safe copy boxes
"""
import html as html_lib
import json
import pathlib
import re
import subprocess
import sys
import unittest

SCRIPTS_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from test_default_window_docs import _find_line_violations
from test_flag_nowrap import find_flag_nowrap_violations
from test_truthful_write_claims import FORBIDDEN_WRITE_PATTERNS, _plain_text

ROOT = SCRIPTS_DIR.parent
SHARE_GUIDE = ROOT / "docs" / "ai-agent-share-markdown-report" / "index.html"
MAIN_RS = ROOT / "src" / "main.rs"
SCHEME = "https" + "://"
PAGES_URL = f"{SCHEME}whereisdw.github.io/ward/"
GUIDE_URL = f"{PAGES_URL}ai-agent-share-markdown-report/"
OG_IMAGE_URL = f"{PAGES_URL}og-card.png"
REPO_URL = f"{SCHEME}github.com/whereisdw/ward"
RAYCAST_STORE_URL = f"{SCHEME}raycast.com/dawon_lee/ward-audit"
BREW_INSTALL = "brew install whereisdw/ward/ward"
CURL_INSTALL = f"curl -fsSL {REPO_URL}/releases/latest/download/install.sh | sh"
CARGO_INSTALL = f"cargo install --git {REPO_URL}"


def _section_html(html: str, section_id: str) -> str:
    m = re.search(
        rf'<section\b[^>]*\bid="{re.escape(section_id)}"[^>]*>(.*?)</section>',
        html,
        flags=re.DOTALL,
    )
    if m is None:
        raise AssertionError(
            f"missing <section id={section_id!r}> in {SHARE_GUIDE.relative_to(ROOT)}"
        )
    return m.group(1)


def _strip_tags(fragment: str) -> str:
    return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", "", fragment))).strip()


_FORBIDDEN_EXPIRING_PROMO_PATTERNS = (
    (re.compile(r"\bhalf[\s-]price\b", re.IGNORECASE), "forbidden expiring half-price wording"),
    (re.compile(r"\b50\s*%", re.IGNORECASE), "forbidden expiring 50% wording"),
    (re.compile(r"\bJan\s+16,\s*2027\b", re.IGNORECASE), "forbidden expiring Jan 16, 2027 deadline"),
)


def _validate_share_lidnight_tip_contract(doc_html: str) -> list[str]:
    violations: list[str] = []
    plain_all = _strip_tags(doc_html)
    for pat, label in _FORBIDDEN_EXPIRING_PROMO_PATTERNS:
        if pat.search(plain_all):
            violations.append(label)

    try:
        share_formats_plain = _strip_tags(_section_html(doc_html, "share-formats"))
    except AssertionError:
        share_formats_plain = ""
    try:
        install_plain = _strip_tags(_section_html(doc_html, "install-and-share"))
    except AssertionError:
        install_plain = ""
    body_plain = f"{share_formats_plain} {install_plain}".strip()

    for token, label in (
        ("--share", "body missing --share auto-hide"),
        ("--share --markdown", "body missing --share --markdown auto-hide"),
        ("--json", "body missing --json auto-hide"),
        ("CI", "body missing CI auto-hide"),
        ("--no-promo", "body missing --no-promo opt-out"),
        ("WARD_NO_PROMO=1", "body missing WARD_NO_PROMO=1 opt-out"),
        ("WARD_NO_TIPS=1", "body missing WARD_NO_TIPS=1 opt-out"),
        ("one-time purchase", "body missing one-time purchase wording"),
    ):
        if token not in body_plain:
            violations.append(label)

    if not re.search(r"\bpiped?\b", body_plain, re.IGNORECASE):
        violations.append("body missing pipe/piped stdout auto-hide")
    if "TTY" not in body_plain:
        violations.append("body missing interactive TTY context")

    try:
        faq_plain = _strip_tags(_section_html(doc_html, "faq"))
    except AssertionError:
        violations.append("missing #faq section")
        faq_plain = ""

    faq_ld_answers: list[str] = []
    for raw_block in re.findall(
        r'<script\s+type=["\']application/ld\+json["\']\s*>(.*?)</script>',
        doc_html,
        flags=re.DOTALL | re.IGNORECASE,
    ):
        data = json.loads(raw_block)
        if isinstance(data, dict) and data.get("@type") == "FAQPage":
            for entry in data.get("mainEntity", []):
                if isinstance(entry, dict):
                    q = re.sub(r"\s+", " ", str(entry.get("name", ""))).strip()
                    a = re.sub(r"\s+", " ", str(entry.get("acceptedAnswer", {}).get("text", ""))).strip()
                    faq_ld_answers.append(f"{q} {a}")

    faq_ld_joined = " ".join(faq_ld_answers)
    for surface, text in (("faq-visible", faq_plain), ("faq-jsonld", faq_ld_joined)):
        for token in (
            "--share",
            "--markdown",
            "--json",
            "CI",
            "--no-promo",
            "WARD_NO_PROMO=1",
            "WARD_NO_TIPS=1",
            "one-time purchase",
        ):
            if token not in text:
                violations.append(f"{surface} missing {token}")
        if not re.search(r"\bpiped?\b", text, re.IGNORECASE):
            violations.append(f"{surface} missing pipe/piped stdout auto-hide")
        if "TTY" not in text:
            violations.append(f"{surface} missing interactive TTY context")

    return violations


class ShareMarkdownGuideTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = SHARE_GUIDE.read_text(encoding="utf-8")
        cls.html_no_flag_span = re.sub(
            r'<span class="flag">([^<]*)</span>', r"\1", cls.html
        )
        cls.plain = _plain_text(SHARE_GUIDE)
        cls.main_rs = MAIN_RS.read_text(encoding="utf-8")

    def test_meta_og_canonical_and_json_ld_schemas(self) -> None:
        self.assertTrue(self.html.lstrip().lower().startswith("<!doctype html>"))
        self.assertNotRegex(self.html, r'<script[^>]+src=["\']https?://')
        self.assertNotRegex(
            self.html, r'<link[^>]+rel=["\']stylesheet["\'][^>]+href=["\']https?://'
        )

        for expected in (
            f'<link rel="canonical" href="{GUIDE_URL}">',
            f'<meta property="og:url" content="{GUIDE_URL}">',
            f'<meta property="og:image" content="{OG_IMAGE_URL}">',
            '<meta property="og:image:width" content="1200">',
            '<meta property="og:image:height" content="630">',
            f'<meta name="twitter:image" content="{OG_IMAGE_URL}">',
            '<meta name="twitter:card" content="summary_large_image">',
        ):
            with self.subTest(meta=expected):
                self.assertIn(expected, self.html)

        blocks = re.findall(
            r'<script\s+type=["\']application/ld\+json["\']\s*>(.*?)</script>',
            self.html,
            flags=re.DOTALL | re.IGNORECASE,
        )
        self.assertEqual(len(blocks), 3, msg="expected TechArticle, BreadcrumbList, and FAQPage JSON-LD")
        parsed = [json.loads(b) for b in blocks]

        articles = [d for d in parsed if isinstance(d, dict) and d.get("@type") == "TechArticle"]
        self.assertEqual(len(articles), 1)
        self.assertEqual(articles[0].get("@context"), f"{SCHEME}schema.org")
        self.assertEqual(articles[0].get("url"), GUIDE_URL)
        self.assertEqual(articles[0].get("mainEntityOfPage"), GUIDE_URL)
        self.assertIn("Markdown", articles[0].get("headline", ""))

        breadcrumbs = [d for d in parsed if isinstance(d, dict) and d.get("@type") == "BreadcrumbList"]
        self.assertEqual(len(breadcrumbs), 1)
        items = breadcrumbs[0].get("itemListElement", [])
        self.assertTrue(any(item.get("item") == GUIDE_URL for item in items if isinstance(item, dict)))

        faq_blocks = [d for d in parsed if isinstance(d, dict) and d.get("@type") == "FAQPage"]
        self.assertEqual(len(faq_blocks), 1)
        entities = faq_blocks[0].get("mainEntity", [])
        self.assertGreaterEqual(len(entities), 4)

        faq_plain = _strip_tags(_section_html(self.html, "faq"))
        for entry in entities:
            self.assertEqual(entry.get("@type"), "Question")
            q_name = re.sub(r"\s+", " ", entry.get("name", "")).strip()
            a_text = re.sub(r"\s+", " ", entry.get("acceptedAnswer", {}).get("text", "")).strip()
            self.assertTrue(q_name)
            self.assertTrue(a_text)
            self.assertIn(q_name, faq_plain, msg=f"FAQPage question missing from #faq: {q_name!r}")
            self.assertIn(a_text, faq_plain, msg=f"FAQPage answer missing from #faq: {a_text!r}")

    def test_brew_first_install_order_and_all_install_paths(self) -> None:
        m_h1 = re.search(r"</h1>", self.html_no_flag_span, flags=re.IGNORECASE)
        self.assertIsNotNone(m_h1)
        assert m_h1 is not None
        after_h1 = self.html_no_flag_span[m_h1.end() :]
        raw_boxes = re.findall(
            r'<div\s+class="cmd-box"><pre><code[^>]*>(.*?)</code></pre>'
            r'<button\s+type="button"\s+class="copy-btn"\s+data-copy-pre\b[^>]*>Copy</button></div>',
            after_h1,
            flags=re.S,
        )
        self.assertGreaterEqual(len(raw_boxes), 10)
        cmds = [
            _strip_tags(b) if "\n" not in b else html_lib.unescape(re.sub(r"<[^>]+>", "", b)).strip()
            for b in raw_boxes
        ]

        # Brew-first: very first copyable command box after <h1> is Homebrew two-line install
        self.assertEqual(cmds[0], f"{BREW_INSTALL}\nward audit")

        section = _section_html(self.html_no_flag_span, "install-and-share")
        self.assertLess(section.index(BREW_INSTALL), section.index(CURL_INSTALL))
        self.assertLess(section.index(CURL_INSTALL), section.index("mise use -g aqua:whereisdw/ward"))
        self.assertLess(section.index("mise use -g aqua:whereisdw/ward"), section.index(CARGO_INSTALL))

        for token in (
            BREW_INSTALL,
            CURL_INSTALL,
            "mise use -g aqua:whereisdw/ward",
            "mise 2026.12.18",
            "aqua-registry v4.611.0",
            "~/.config/mise/config.toml",
            CARGO_INSTALL,
            f'href="{RAYCAST_STORE_URL}"',
            "guided setup view",
            "ENOENT",
            "~/.cargo/bin/ward",
            "Apple Silicon",
            "Intel Mac",
            "Linux",
        ):
            with self.subTest(install_token=token):
                self.assertIn(token, section)

    def test_share_formats_and_masking_rules_match_main_rs(self) -> None:
        formats_plain = _strip_tags(_section_html(self.html, "share-formats"))
        for guide_tok, rs_tok in (
            ("Sessions scanned", "| Sessions scanned |"),
            ("Agent actions", "| Agent actions |"),
            ("Secret-file hits", "| Secret-file hits |"),
            ("Live-looking secrets sent to model", "| Live-looking secrets sent to model |"),
            ("Destructive commands", "| Destructive commands |"),
            ("Network commands", "| Network commands |"),
            ("Approval-rule findings", "| Approval-rule findings |"),
            ("checked N/7 days", "checked {checked}/7 days"),
            ("no paths or secrets included", "no paths or secrets included"),
            ("no paths, hostnames, or raw secrets included", "no paths, hostnames, or raw secrets included"),
            ("pbcopy", "should_show_progress"),
            ("stderr", "checkpoint_save_warning"),
        ):
            with self.subTest(share_format_token=guide_tok):
                self.assertIn(rs_tok, self.main_rs, msg=f"src/main.rs missing {rs_tok!r}")
                self.assertIn(guide_tok, formats_plain, msg=f"#share-formats missing {guide_tok!r}")

        masking_plain = _strip_tags(_section_html(self.html, "auto-masking"))
        for guide_tok, rs_tok in (
            ("[masked]", 'replace_all(&t, "[masked]")'),
            ("PRIVATE KEY", "pem_private_key"),
            ("password=", "cred_assign"),
            ("Authorization:", "cred_header"),
            ("X-API-Key:", "x-api-key:"),
            ("--password", "cred_long_opt"),
            ("--token", "--(?:password|token)"),
            ("curl -u", "cred_curl_user"),
            ("mysql", "cred_mysql_pass"),
            ("PWD", '"PWD" | "OLDPWD"'),
            ("variable references", "is_reference"),
        ):
            with self.subTest(masking_token=guide_tok):
                self.assertIn(rs_tok, self.main_rs, msg=f"src/main.rs missing {rs_tok!r}")
                self.assertIn(guide_tok, masking_plain, msg=f"#auto-masking missing {guide_tok!r}")

    def test_flag_nowrap_and_seven_day_readonly_truthful_writes(self) -> None:
        self.assertEqual(
            find_flag_nowrap_violations(self.html, "docs/ai-agent-share-markdown-report/index.html"),
            [],
        )
        self.assertIn("const DEFAULT_DAYS: u64 = 7;", self.main_rs)
        self.assertIn("const WIDER_HISTORY_DAYS: u64 = 30;", self.main_rs)

        violations: list[str] = []
        for lineno, line in enumerate(self.html.splitlines(), 1):
            for label in _find_line_violations(line):
                violations.append(f"line {lineno} ({label}): {line.strip()}")
        self.assertEqual(violations, [], msg="stale default-window wording:\n" + "\n".join(violations))

        for pattern, reason in FORBIDDEN_WRITE_PATTERNS:
            with self.subTest(write_claim_rule=reason):
                m = pattern.search(self.plain)
                if m is not None:
                    self.fail(f"forbidden write claim: {reason} (matched {m.group(0)!r})")

        for required in (
            "last 7 days",
            "Older history? Try: ward audit --days 30",
            "ward audit --days 30",
            "ward audit --since-last",
            "ward audit --share",
            "ward audit --share --markdown",
            "[masked]",
            "zero network calls",
            "zero telemetry",
            "~/.zshrc",
            "~/.config/mise/config.toml",
            "~/.local/state/ward/last-audit.json",
            "Static log analysis only",
            "without executing",
            "external scripts",
            "eval",
        ):
            with self.subTest(required=required):
                self.assertIn(required, self.plain)

        for forbidden in (
            "cargo install ward-audit",
            "whereisdw/homebrew-tap",
            "ward Pro",
            "zero writes",
            "no writes",
            "sk-ant-",
            "AKIA",
            "ghp_",
            "Azure",
        ):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, self.html)

    def test_copy_boxes_paste_safe_and_internal_cross_links(self) -> None:
        self.assertIn("execCommandFallback", self.html)
        self.assertIn("sanitizeCopyText", self.html)

        boxes = re.findall(
            r'<div\s+class="cmd-box"><pre><code[^>]*>(.*?)</code></pre>'
            r'<button\s+type="button"\s+class="copy-btn"\s+data-copy-pre\b[^>]*>Copy</button></div>',
            self.html_no_flag_span,
            flags=re.S,
        )
        self.assertGreater(len(boxes), 0)
        for idx, raw_code in enumerate(boxes, 1):
            text = html_lib.unescape(re.sub(r"<[^>]+>", "", raw_code)).strip()
            for ln in text.splitlines():
                self.assertFalse(ln.strip().startswith("#"), msg=f"box #{idx} has # comment")
                self.assertNotRegex(ln, r"\s+#", msg=f"box #{idx} has trailing # comment")
            res = subprocess.run(["zsh", "-f", "-n", "-c", text], capture_output=True, text=True, timeout=5)
            self.assertEqual(res.returncode, 0, msg=f"box #{idx} failed zsh -f -n: {res.stderr}")

        for rel_href in (
            'href="../daily-ai-agent-audit/"',
            'href="../homebrew-cli-json-audit/"',
            'href="../ai-agent-privacy-read-only-audit/"',
            'href="../ai-agent-secret-leak-check/"',
            'href="../claude-code-settings-local-audit/"',
            'href="../claude-codex-session-jsonl-audit/"',
            'href="../claude-code-plugin/"',
            'href="../raycast-ai-agent-audit/"',
        ):
            with self.subTest(cross_link=rel_href):
                self.assertIn(rel_href, self.html)

    def test_guide_registered_across_all_repo_indexes_and_l2_table(self) -> None:
        lidnight_url = f"{SCHEME}lidnight.app/en/buy/?from=ward-audit"

        def find_index_sync_gaps(
            readme_guides: str,
            sitemap_text: str,
            landing_guides: str,
            llms_links: str,
            llms_full_text: str,
            guide_html: str,
        ) -> list[str]:
            gaps: list[str] = []
            if GUIDE_URL not in readme_guides:
                gaps.append("missing-readme-guides")
            if GUIDE_URL not in sitemap_text:
                gaps.append("missing-sitemap")
            if 'href="ai-agent-share-markdown-report/"' not in landing_guides:
                gaps.append("missing-landing-guides")
            if GUIDE_URL not in llms_links:
                gaps.append("missing-llms-txt")
            if GUIDE_URL not in llms_full_text:
                gaps.append("missing-llms-full-txt")
            if lidnight_url not in guide_html:
                gaps.append("missing-l2-lidnight-link")
            return gaps

        readme_text = (ROOT / "README.md").read_text(encoding="utf-8")
        readme_guides = readme_text.split("## Guides", 1)[1].split("## ", 1)[0]
        sitemap_text = (ROOT / "docs" / "sitemap.xml").read_text(encoding="utf-8")
        landing_text = (ROOT / "docs" / "index.html").read_text(encoding="utf-8")
        m_guides = re.search(r'<section\b[^>]*\bid="guides"[^>]*>(.*?)</section>', landing_text, flags=re.S)
        self.assertIsNotNone(m_guides)
        assert m_guides is not None
        landing_guides = m_guides.group(1)
        llms_links = (ROOT / "docs" / "llms.txt").read_text(encoding="utf-8").split("## Links", 1)[1]
        llms_full_text = (ROOT / "docs" / "llms-full.txt").read_text(encoding="utf-8")

        self.assertEqual(
            find_index_sync_gaps(
                readme_guides, sitemap_text, landing_guides, llms_links, llms_full_text, self.html
            ),
            [],
        )

        valid_args = (
            f"- [guide]({GUIDE_URL})",
            f"<loc>{GUIDE_URL}</loc>",
            '<a href="ai-agent-share-markdown-report/">guide</a>',
            f"- guide: {GUIDE_URL}",
            f"18. **guide** (`{GUIDE_URL}`)",
            f'<a href="{lidnight_url}">Lidnight Pro</a>',
        )
        cases = (
            ("all_synced", valid_args, []),
            ("missing_readme", ("",) + valid_args[1:], ["missing-readme-guides"]),
            ("missing_sitemap", valid_args[:1] + ("",) + valid_args[2:], ["missing-sitemap"]),
            ("missing_landing", valid_args[:2] + ("",) + valid_args[3:], ["missing-landing-guides"]),
            ("missing_llms", valid_args[:3] + ("",) + valid_args[4:], ["missing-llms-txt"]),
            ("missing_llms_full", valid_args[:4] + ("",) + valid_args[5:], ["missing-llms-full-txt"]),
            ("missing_l2_link", valid_args[:5] + ("",), ["missing-l2-lidnight-link"]),
        )
        for label, args, expected in cases:
            with self.subTest(case=label):
                self.assertEqual(find_index_sync_gaps(*args), expected)


    def test_src_main_rs_lidnight_tip_auto_hide_and_opt_out_contract(self) -> None:
        for token in (
            "--no-promo",
            "WARD_NO_PROMO",
            "WARD_NO_TIPS",
            "GITHUB_ACTIONS",
            "fn emit_lidnight_tip_if_eligible(",
            "fn maybe_lidnight_tip_with(",
            "fn tip_disabled_by_opt_out(",
            "fn is_ci_env_with<",
        ):
            with self.subTest(src_token=token):
                self.assertIn(token, self.main_rs)

    def test_share_guide_documents_lidnight_tip_auto_hide_and_opt_out(self) -> None:
        self.assertEqual(
            _validate_share_lidnight_tip_contract(self.html),
            [],
            msg="docs/ai-agent-share-markdown-report/index.html must document v0.1.75 Lidnight tip auto-hide and interactive TTY opt-out in body and FAQ",
        )

    def test_lidnight_tip_contract_validator_table(self) -> None:
        faq_q = "Does the interactive Lidnight tip appear in ward audit --share, --share --markdown, or piped pbcopy output?"
        faq_a = (
            "No. On interactive TTY runs, ward audit prints a single read-only Lidnight Pro "
            "(one-time purchase) tip at the end with zero network calls and zero extra file writes. "
            "It is automatically hidden for --share, --share --markdown, --json, piped or redirected stdout "
            "(such as pbcopy), and CI environments (CI, GITHUB_ACTIONS, etc.). To hide it on interactive "
            "TTY runs too, pass --no-promo or set WARD_NO_PROMO=1 or WARD_NO_TIPS=1."
        )
        valid_doc = (
            '<script type="application/ld+json">'
            + json.dumps(
                {
                    "@context": f"{SCHEME}schema.org",
                    "@type": "FAQPage",
                    "mainEntity": [
                        {
                            "@type": "Question",
                            "name": faq_q,
                            "acceptedAnswer": {"@type": "Answer", "text": faq_a},
                        }
                    ],
                }
            )
            + "</script>"
            '<section id="share-formats">'
            "<p>The interactive TTY Lidnight Pro (one-time purchase) tip is automatically hidden for "
            "--share, --share --markdown, --json, piped stdout (pbcopy), and CI environments. "
            "On interactive TTY runs, hide it with --no-promo, WARD_NO_PROMO=1, or WARD_NO_TIPS=1.</p>"
            "</section>"
            '<section id="install-and-share"><p>one-time purchase</p></section>'
            f'<section id="faq"><p><strong>{faq_q}</strong><br>{faq_a}</p></section>'
        )
        cases = (
            ("valid", valid_doc, False),
            ("forbidden_half_price", valid_doc.replace("one-time purchase", "one-time purchase; half price"), True),
            ("forbidden_50_pct", valid_doc.replace("one-time purchase", "one-time purchase (50% off)"), True),
            ("missing_no_promo", valid_doc.replace("--no-promo", "--quiet"), True),
            ("missing_ward_no_promo", valid_doc.replace("WARD_NO_PROMO=1", "NO_PROMO=1"), True),
            ("missing_ward_no_tips", valid_doc.replace("WARD_NO_TIPS=1", "NO_TIPS=1"), True),
            ("missing_ci", valid_doc.replace("CI", "env"), True),
            ("missing_pipe", valid_doc.replace("piped", "redirected"), True),
        )
        for label, snippet, expect_violation in cases:
            with self.subTest(case=label):
                violations = _validate_share_lidnight_tip_contract(snippet)
                if expect_violation:
                    self.assertTrue(violations, msg=f"expected violation for {label}")
                else:
                    self.assertEqual(violations, [], msg=f"unexpected violations for {label}: {violations}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
