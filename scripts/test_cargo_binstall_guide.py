#!/usr/bin/env python3
"""Offline regression gate for docs/cargo-binstall-rust-ai-agent-audit/index.html.

Verifies that the cargo-binstall (crates.io ward-audit) prebuilt Apple Silicon guide
stays aligned with:
- Cargo.toml [package], [[bin]], [dependencies], [profile.release], [package.metadata.binstall],
  and [package.metadata.binstall.overrides.aarch64-apple-darwin]
- src/main.rs DEFAULT_DAYS (7), WIDER_HISTORY_DAYS (30), and --json schema fields
- Install paths: cargo binstall ward-audit, Homebrew (before curl), curl, mise,
  and cargo install --git (--tag v0.1.75 --locked and main) for Intel Mac / Linux
- OG/Twitter/canonical tags, TechArticle/BreadcrumbList/FAQPage JSON-LD matching #faq
- Flag nowrap, truthful local-write disclosures, paste-safe copy boxes (zsh -f -n)
- 6-index registration (README.md, docs/sitemap.xml, docs/index.html, docs/llms.txt,
  docs/llms-full.txt, Lidnight Pro L2 link)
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
SLUG = "cargo-binstall-rust-ai-agent-audit"
GUIDE_HTML = ROOT / "docs" / SLUG / "index.html"
CARGO_TOML = ROOT / "Cargo.toml"
MAIN_RS = ROOT / "src" / "main.rs"

SCHEME = "https" + "://"
PAGES_URL = f"{SCHEME}whereisdw.github.io/ward/"
GUIDE_URL = f"{PAGES_URL}{SLUG}/"
OG_IMAGE_URL = f"{PAGES_URL}og-card.png"
REPO_URL = f"{SCHEME}github.com/whereisdw/ward"
CRATES_URL = f"{SCHEME}crates.io/crates/ward-audit"
RAYCAST_STORE_URL = f"{SCHEME}raycast.com/dawon_lee/ward-audit"
BREW_INSTALL = "brew install whereisdw/ward/ward"
CURL_INSTALL = f"curl -fsSL {REPO_URL}/releases/latest/download/install.sh | sh"
CARGO_INSTALL = f"cargo install --git {REPO_URL}"


def _section_html(doc_html: str, section_id: str) -> str:
    m = re.search(
        rf'<section\b[^>]*\bid="{re.escape(section_id)}"[^>]*>(.*?)</section>',
        doc_html,
        flags=re.DOTALL,
    )
    if m is None:
        raise AssertionError(
            f"missing <section id={section_id!r}> in {GUIDE_HTML.relative_to(ROOT)}"
        )
    return m.group(1)


def _strip_tags(fragment: str) -> str:
    return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", "", fragment))).strip()


def _parse_cargo_toml(text: str) -> dict[str, str]:
    def _extract(pattern: str, label: str) -> str:
        m = re.search(pattern, text, flags=re.MULTILINE)
        if m is None:
            raise AssertionError(f"missing {label} in Cargo.toml")
        return m.group(1)

    return {
        "name": _extract(r'^name\s*=\s*"([^"]+)"', "package.name"),
        "version": _extract(r'^version\s*=\s*"([^"]+)"', "package.version"),
        "edition": _extract(r'^edition\s*=\s*"([^"]+)"', "package.edition"),
        "disabled_strategies": _extract(
            r'^disabled-strategies\s*=\s*\[([^\]]+)\]',
            "binstall.disabled-strategies",
        ),
        "pkg_url": _extract(r'^pkg-url\s*=\s*"([^"]+)"', "binstall.pkg-url"),
        "bin_dir": _extract(r'^bin-dir\s*=\s*"([^"]+)"', "binstall.bin-dir"),
        "pkg_fmt": _extract(r'^pkg-fmt\s*=\s*"([^"]+)"', "binstall.pkg-fmt"),
    }


class CargoBinstallGuideTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = GUIDE_HTML.read_text(encoding="utf-8")
        cls.html_no_flag_span = re.sub(
            r'<span class="flag">([^<]*)</span>', r"\1", cls.html
        )
        cls.plain = _plain_text(GUIDE_HTML)
        cls.cargo_text = CARGO_TOML.read_text(encoding="utf-8")
        cls.cargo_meta = _parse_cargo_toml(cls.cargo_text)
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
        self.assertEqual(
            len(blocks), 3, msg="expected TechArticle, BreadcrumbList, and FAQPage JSON-LD"
        )
        parsed = [json.loads(b) for b in blocks]

        articles = [d for d in parsed if isinstance(d, dict) and d.get("@type") == "TechArticle"]
        self.assertEqual(len(articles), 1)
        self.assertEqual(articles[0].get("@context"), f"{SCHEME}schema.org")
        self.assertEqual(articles[0].get("url"), GUIDE_URL)
        self.assertEqual(articles[0].get("mainEntityOfPage"), GUIDE_URL)
        self.assertIn("cargo binstall", articles[0].get("headline", ""))
        self.assertIn("ward-audit", articles[0].get("headline", ""))

        breadcrumbs = [
            d for d in parsed if isinstance(d, dict) and d.get("@type") == "BreadcrumbList"
        ]
        self.assertEqual(len(breadcrumbs), 1)
        items = breadcrumbs[0].get("itemListElement", [])
        self.assertTrue(
            any(item.get("item") == GUIDE_URL for item in items if isinstance(item, dict))
        )

        faq_blocks = [d for d in parsed if isinstance(d, dict) and d.get("@type") == "FAQPage"]
        self.assertEqual(len(faq_blocks), 1)
        entities = faq_blocks[0].get("mainEntity", [])
        self.assertGreaterEqual(len(entities), 4)

        faq_plain = _strip_tags(_section_html(self.html, "faq"))
        for entry in entities:
            self.assertEqual(entry.get("@type"), "Question")
            q_name = re.sub(r"\s+", " ", entry.get("name", "")).strip()
            a_text = re.sub(
                r"\s+", " ", entry.get("acceptedAnswer", {}).get("text", "")
            ).strip()
            self.assertTrue(q_name)
            self.assertTrue(a_text)
            self.assertIn(q_name, faq_plain, msg=f"FAQPage question missing from #faq: {q_name!r}")
            self.assertIn(a_text, faq_plain, msg=f"FAQPage answer missing from #faq: {a_text!r}")

    def test_cargo_toml_binstall_and_main_rs_facts_synced(self) -> None:
        version_tag = f"v{self.cargo_meta['version']}"
        meta_plain = _strip_tags(_section_html(self.html, "binstall-metadata"))

        for expected in (
            self.cargo_meta["name"],
            version_tag,
            f'edition = "{self.cargo_meta["edition"]}"',
            '[[bin]] name = "ward"',
            "[package.metadata.binstall]",
            f'disabled-strategies = [{self.cargo_meta["disabled_strategies"]}]',
            "[package.metadata.binstall.overrides.aarch64-apple-darwin]",
            self.cargo_meta["pkg_url"],
            self.cargo_meta["bin_dir"],
            f'pkg-fmt = "{self.cargo_meta["pkg_fmt"]}"',
            "rayon",
            "regex",
            "serde_json",
            "lto = true",
            "strip = true",
            "codegen-units = 1",
        ):
            with self.subTest(cargo_fact=expected):
                self.assertIn(expected, meta_plain)

        for dep in ("rayon =", "regex =", "serde_json ="):
            self.assertIn(dep, self.cargo_text)

        self.assertIn("const DEFAULT_DAYS: u64 = 7;", self.main_rs)
        self.assertIn("const WIDER_HISTORY_DAYS: u64 = 30;", self.main_rs)
        self.assertIn("fn build_audit_json(", self.main_rs)

        commands_plain = _strip_tags(_section_html(self.html, "audit-commands"))
        for expected in (
            "DEFAULT_DAYS = 7",
            "ward audit",
            "ward audit --days 30",
            "ward audit --since-last",
            "ward audit --json",
            "ward audit --share --markdown",
            "rules_findings",
            "skipped_lines",
        ):
            with self.subTest(cmd_fact=expected):
                self.assertIn(expected, commands_plain)

    def test_install_paths_brew_before_curl_and_platform_split(self) -> None:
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
        self.assertGreaterEqual(len(raw_boxes), 11)
        cmds = [
            html_lib.unescape(re.sub(r"<[^>]+>", "", b)).strip()
            for b in raw_boxes
        ]

        # First copyable box is cargo binstall ward-audit, followed by two-line Homebrew install
        self.assertEqual(cmds[0], f"cargo binstall {self.cargo_meta['name']}")
        self.assertEqual(cmds[1], f"{BREW_INSTALL}\nward audit")

        section = _section_html(self.html_no_flag_span, "install")
        version_tag = f"v{self.cargo_meta['version']}"
        pinned_cargo = f"{CARGO_INSTALL} --tag {version_tag} --locked"

        self.assertLess(section.index("cargo binstall ward-audit"), section.index(BREW_INSTALL))
        self.assertLess(section.index(BREW_INSTALL), section.index(CURL_INSTALL))
        self.assertLess(section.index(CURL_INSTALL), section.index("mise use -g aqua:whereisdw/ward"))
        self.assertLess(section.index("mise use -g aqua:whereisdw/ward"), section.index(pinned_cargo))

        for item in (
            "cargo binstall ward-audit",
            "aarch64-apple-darwin",
            BREW_INSTALL,
            CURL_INSTALL,
            "Inspect install.sh",
            "mise use -g aqua:whereisdw/ward",
            "~/.config/mise/config.toml",
            pinned_cargo,
            CARGO_INSTALL,
            f'href="{RAYCAST_STORE_URL}"',
            "guided setup view",
            "ENOENT",
            "~/.cargo/bin/ward",
            "Apple Silicon",
            "Intel Mac",
            "Linux",
        ):
            with self.subTest(install_item=item):
                self.assertIn(item, section)

        self.assertIn(f'href="{CRATES_URL}"', self.html)

    def test_flag_nowrap_and_seven_day_readonly_truthful_writes(self) -> None:
        self.assertEqual(
            find_flag_nowrap_violations(self.html, f"docs/{SLUG}/index.html"),
            [],
        )

        violations: list[str] = []
        for lineno, line in enumerate(self.html.splitlines(), 1):
            for label in _find_line_violations(line):
                violations.append(f"line {lineno} ({label}): {line.strip()}")
        self.assertEqual(
            violations, [], msg="stale default-window wording:\n" + "\n".join(violations)
        )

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
            "".join(("sk", "-ant-")),
            "".join(("AK", "IA")),
            "".join(("gh", "p_")),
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
            res = subprocess.run(
                ["zsh", "-f", "-n", "-c", text], capture_output=True, text=True, timeout=5
            )
            self.assertEqual(res.returncode, 0, msg=f"box #{idx} failed zsh -f -n: {res.stderr}")

        for rel_href in (
            'href="../linux-intel-mac-cargo-audit/"',
            'href="../homebrew-cli-json-audit/"',
            'href="../mise-aqua-ai-agent-audit/"',
            'href="../claude-code-audit/"',
            'href="../codex-audit/"',
            'href="../daily-ai-agent-audit/"',
            'href="../ai-agent-privacy-read-only-audit/"',
            'href="../ai-agent-secret-leak-check/"',
            'href="../ai-agent-share-markdown-report/"',
            'href="../raycast-ai-agent-audit/"',
        ):
            with self.subTest(cross_link=rel_href):
                self.assertIn(rel_href, self.html)

    def test_guide_registered_across_all_repo_indexes_and_lidnight_link(self) -> None:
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
            if f'href="{SLUG}/"' not in landing_guides:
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
        m_guides = re.search(
            r'<section\b[^>]*\bid="guides"[^>]*>(.*?)</section>', landing_text, flags=re.S
        )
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
            f'<a href="{SLUG}/">guide</a>',
            f"- guide: {GUIDE_URL}",
            f"20. **guide** (`{GUIDE_URL}`)",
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
