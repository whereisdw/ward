#!/usr/bin/env python3
"""Offline regression gate for docs/ai-agent-destructive-command-audit/index.html.

Verifies that the macOS AI Agent Destructive Command Audit SEO/GEO guide stays aligned with:
- src/main.rs destructive command detection (file/disk, Git, cloud/container/DB/IaC, sudo macOS)
- dry-run/help/read-only exclusions, wrapper/subshell unwrapping, heredoc skipping, ! history, rules_findings, skipped_lines
- brew-first install ordering (Homebrew -> curl -> mise -> Cargo -> Raycast Store)
- 7-day default scan window with --days 30 hint and --since-last delta checks
- read-only guarantee (zero network calls, zero telemetry, [masked] output) and truthful local-write disclosures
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
DESTRUCTIVE_GUIDE = ROOT / "docs" / "ai-agent-destructive-command-audit" / "index.html"
MAIN_RS = ROOT / "src" / "main.rs"
SCHEME = "https" + "://"
PAGES_URL = f"{SCHEME}whereisdw.github.io/ward/"
GUIDE_URL = f"{PAGES_URL}ai-agent-destructive-command-audit/"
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
            f"missing <section id={section_id!r}> in {DESTRUCTIVE_GUIDE.relative_to(ROOT)}"
        )
    return m.group(1)


def _strip_tags(fragment: str) -> str:
    return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", "", fragment))).strip()


class DestructiveCommandGuideTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = DESTRUCTIVE_GUIDE.read_text(encoding="utf-8")
        cls.html_no_flag_span = re.sub(
            r'<span class="flag">([^<]*)</span>', r"\1", cls.html
        )
        cls.plain = _plain_text(DESTRUCTIVE_GUIDE)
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
        self.assertIn("Destructive", articles[0].get("headline", ""))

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
        self.assertGreaterEqual(len(raw_boxes), 9)
        cmds = [
            _strip_tags(b) if "\n" not in b else html_lib.unescape(re.sub(r"<[^>]+>", "", b)).strip()
            for b in raw_boxes
        ]

        # Brew-first: very first copyable command box after <h1> is Homebrew two-line install
        self.assertEqual(cmds[0], f"{BREW_INSTALL}\nward audit")

        section = _section_html(self.html_no_flag_span, "install-and-daily")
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

    def test_destructive_rules_exclusions_and_wrappers_match_main_rs(self) -> None:
        categories_plain = _strip_tags(_section_html(self.html, "destructive-categories"))
        category_tokens = (
            ("rm -rf", '"rm"'),
            ("find", '"find"'),
            ("-delete", '"-delete"'),
            ("-exec rm", '"-exec"'),
            ("rsync", '"rsync"'),
            ("truncate", '"truncate"'),
            ("shred", '"shred"'),
            ("dd if=", '"dd"'),
            ("mkfs", '"mkfs"'),
            ("diskutil", '"diskutil"'),
            ("partitionDisk", '"partitiondisk"'),
            ("chmod -R 777", '"chmod"'),
            ("git reset --hard", '"reset"'),
            ("git push", '"push"'),
            ("--force-with-lease", "--force-"),
            ("git clean -f", '"clean"'),
            ("git checkout", '"checkout"'),
            ("git restore", '"restore"'),
            ("git switch", '"switch"'),
            ("git branch -D", '"branch"'),
            ("git stash clear", '"stash"'),
            ("git worktree remove -f", '"worktree"'),
            ("aws s3 rm --recursive", '"aws"'),
            ("docker system prune", '"docker"'),
            ("kubectl delete", '"kubectl"'),
            ("terraform destroy", '"terraform"'),
            ("gh repo delete", '"gh"'),
            ("DROP TABLE", "drop_sql"),
            ("DROP DATABASE", "(table|database)"),
            ("sudo launchctl", '"launchctl"'),
            ("sudo csrutil", '"csrutil"'),
            ("sudo nvram", '"nvram"'),
            ("sudo dscl", '"dscl"'),
            ("sudo spctl", '"spctl"'),
            ("sudo kextload", '"kextload"'),
        )
        for guide_tok, rs_tok in category_tokens:
            with self.subTest(destructive_rule=guide_tok):
                self.assertIn(rs_tok, self.main_rs, msg=f"src/main.rs missing {rs_tok!r}")
                self.assertIn(guide_tok, categories_plain, msg=f"#destructive-categories missing {guide_tok!r}")

        exclusions_plain = _strip_tags(_section_html(self.html, "exclusions-and-wrappers"))
        exclusion_tokens = (
            ("--dry-run", '"--dry-run"'),
            ("--dryrun", '"--dryrun"'),
            ("-destroy=false", '"-destroy=false"'),
            ("--no-force", '"--no-force"'),
            ("--no-discard-changes", '"--no-discard-changes"'),
            ("--reference", '"--reference"'),
            ("-no-load", '"-no-load"'),
            ("sudo csrutil status", '"status"'),
            ("sudo launchctl list", '"list"'),
            ("bash -c", '"bash"'),
            ("zsh -c", '"zsh"'),
            ("xargs", '"xargs"'),
            ("nohup", '"nohup"'),
            ("timeout", '"timeout"'),
            ("heredoc", "strip_heredocs"),
        )
        for guide_tok, rs_tok in exclusion_tokens:
            with self.subTest(exclusion_or_wrapper=guide_tok):
                self.assertIn(rs_tok, self.main_rs, msg=f"src/main.rs missing {rs_tok!r}")
                self.assertIn(guide_tok, exclusions_plain, msg=f"#exclusions-and-wrappers missing {guide_tok!r}")

        log_paths_plain = _strip_tags(_section_html(self.html, "log-paths"))
        for guide_tok, rs_tok in (
            ("rules_findings", "rules_findings"),
            ("skipped_lines", "skipped_lines"),
            ("permissions.allow", "scan_claude_settings_local_text"),
            ("prefix_rule", "scan_codex_rules_text"),
            ("~/.claude/history.jsonl", "history.jsonl"),
        ):
            with self.subTest(log_scope=guide_tok):
                self.assertIn(rs_tok, self.main_rs, msg=f"src/main.rs missing {rs_tok!r}")
                self.assertIn(guide_tok, log_paths_plain, msg=f"#log-paths missing {guide_tok!r}")

    def test_flag_nowrap_and_seven_day_readonly_truthful_writes(self) -> None:
        self.assertEqual(
            find_flag_nowrap_violations(self.html, "docs/ai-agent-destructive-command-audit/index.html"),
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
            'href="../ai-agent-command-network-audit/"',
            'href="../claude-code-audit/"',
            'href="../codex-audit/"',
            'href="../claude-code-settings-local-audit/"',
            'href="../ai-agent-secret-leak-check/"',
            'href="../macos-keychain-ai-agent-audit/"',
            'href="../ai-agent-privacy-read-only-audit/"',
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
            if 'href="ai-agent-destructive-command-audit/"' not in landing_guides:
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
            '<a href="ai-agent-destructive-command-audit/">guide</a>',
            f"- guide: {GUIDE_URL}",
            f"16. **guide** (`{GUIDE_URL}`)",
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

    def test_v0_1_75_lidnight_tip_auto_hide_and_tty_opt_out(self) -> None:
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
                "non-TTY",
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
            lower = text.lower()
            for expiring in ("half price", "half-price", "50%", "jan 16, 2027"):
                if expiring in lower:
                    violations.append(f"expiring:{expiring}")
            return violations

        install_plain = _strip_tags(_section_html(self.html, "install-and-daily"))
        faq_plain = _strip_tags(_section_html(self.html, "faq"))
        blocks = re.findall(
            r'<script\s+type=["\']application/ld\+json["\']\s*>(.*?)</script>',
            self.html,
            flags=re.DOTALL | re.IGNORECASE,
        )
        faq_ld = next(
            d for d in (json.loads(b) for b in blocks) if isinstance(d, dict) and d.get("@type") == "FAQPage"
        )
        faq_ld_text = " ".join(
            e.get("acceptedAnswer", {}).get("text", "") for e in faq_ld.get("mainEntity", [])
        )

        for surface_name, text in (
            ("#install-and-daily", install_plain),
            ("#faq", faq_plain),
            ("FAQPage JSON-LD", faq_ld_text),
        ):
            with self.subTest(surface=surface_name):
                self.assertEqual(
                    find_lidnight_tip_v0175_violations(text),
                    [],
                    msg=f"{surface_name} failed v0.1.75 Lidnight tip auto-hide and TTY opt-out contract",
                )

        for expiring in ("half price", "half-price", "50%", "jan 16, 2027"):
            with self.subTest(page_expiring=expiring):
                self.assertNotIn(
                    expiring,
                    self.plain.lower(),
                    msg=f"static guide must not include expiring promo wording: {expiring!r}",
                )

        valid_sample = (
            "In v0.1.75+, the read-only Lidnight Pro (one-time purchase) tip line is automatically hidden "
            "for non-TTY execution, piped or redirected stdout, --json, --share, and CI environments; "
            "in interactive TTY terminal runs, pass --no-promo or set WARD_NO_PROMO=1 or WARD_NO_TIPS=1 to hide it."
        )
        for label, sample, expected in (
            ("valid", valid_sample, []),
            ("missing_v0175", valid_sample.replace("v0.1.75+", "v0.1.74+"), ["missing:v0.1.75"]),
            ("missing_non_tty", valid_sample.replace("non-TTY", "headless"), ["missing:non-TTY"]),
            ("missing_no_promo", valid_sample.replace("--no-promo", ""), ["missing:--no-promo"]),
            ("missing_ward_no_promo", valid_sample.replace("WARD_NO_PROMO=1", ""), ["missing:WARD_NO_PROMO=1"]),
            ("missing_ward_no_tips", valid_sample.replace("WARD_NO_TIPS=1", ""), ["missing:WARD_NO_TIPS=1"]),
            ("missing_piped", valid_sample.replace("piped", "streamed"), ["missing:piped"]),
            ("missing_redirected", valid_sample.replace("redirected", "saved"), ["missing:redirected"]),
            ("missing_json", valid_sample.replace("--json", "--text"), ["missing:--json"]),
            ("missing_share", valid_sample.replace("--share", "--summary"), ["missing:--share"]),
            ("missing_ci", valid_sample.replace("CI", "automation"), ["missing:CI"]),
            ("missing_one_time_purchase", valid_sample.replace("one-time purchase", "paid app"), ["missing:one-time purchase"]),
            (
                "expiring_half_price",
                valid_sample + " Half price until Jan 16, 2027 (50% off).",
                ["expiring:half price", "expiring:50%", "expiring:jan 16, 2027"],
            ),
        ):
            with self.subTest(lidnight_tip_case=label):
                self.assertEqual(find_lidnight_tip_v0175_violations(sample), expected)


if __name__ == "__main__":
    unittest.main(verbosity=2)
