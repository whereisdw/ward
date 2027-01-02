#!/usr/bin/env python3
"""Offline regression tests for docs/claude-code-audit/index.html.

Verifies that the Claude Code Session Log Audit SEO guide stays aligned with
ward's 4 install paths (curl, Homebrew, mise, Cargo), truthful local write
disclosures (~/.zshrc, ~/.config/mise/config.toml, last-audit.json), and
7-day default scan window with --days 30 hint.
"""
import html as html_lib
import json
import pathlib
import re
import sys
import unittest

SCRIPTS_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from test_default_window_docs import _find_line_violations
from test_truthful_write_claims import FORBIDDEN_WRITE_PATTERNS, _plain_text

ROOT = SCRIPTS_DIR.parent
GUIDE = ROOT / "docs" / "claude-code-audit" / "index.html"
MAIN_RS = ROOT / "src" / "main.rs"
README_MD = ROOT / "README.md"
SCHEME = "https" + "://"
RAYCAST_STORE_URL = f"{SCHEME}raycast.com/dawon_lee/ward-audit"


def _section_html(html: str, section_id: str) -> str:
    m = re.search(
        rf'<section\b[^>]*\bid="{re.escape(section_id)}"[^>]*>(.*?)</section>',
        html,
        flags=re.DOTALL,
    )
    if m is None:
        raise AssertionError(f"missing <section id={section_id!r}> in {GUIDE.relative_to(ROOT)}")
    return m.group(1)


class ClaudeCodeAuditGuideTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = re.sub(r'<span class="flag">([^<]*)</span>', r"\1", GUIDE.read_text(encoding="utf-8"))
        cls.plain = _plain_text(GUIDE)
        cls.main_rs = MAIN_RS.read_text(encoding="utf-8")
        cls.readme = README_MD.read_text(encoding="utf-8")

    def test_four_install_paths_including_mise_and_aqua_registry(self) -> None:
        section = _section_html(self.html, "install-and-daily")
        for token in (
            "curl -fsSL https://github.com/whereisdw/ward/releases/latest/download/install.sh | sh",
            "brew install whereisdw/ward/ward",
            "mise use -g aqua:whereisdw/ward",
            "mise 2026.12.18+",
            "aqua-registry v4.611.0",
            "~/.config/mise/config.toml",
            "cargo install --git https://github.com/whereisdw/ward",
            f'href="{RAYCAST_STORE_URL}"',
            "Raycast Store",
            "1-click install",
            "Audit AI Agents",
            'href="../raycast-ai-agent-audit/"',
            "Apple Silicon macOS",
            "Intel Mac, Linux",
        ):
            with self.subTest(token=token):
                self.assertIn(token, section)

        # Keep mise install command synced with README.md
        self.assertIn("mise use -g aqua:whereisdw/ward", self.readme)

    def test_truthful_local_write_disclosures_include_mise_config(self) -> None:
        for pattern, reason in FORBIDDEN_WRITE_PATTERNS:
            with self.subTest(reason=reason):
                m = pattern.search(self.plain)
                if m is not None:
                    self.fail(
                        f"all-0010 violation in {GUIDE.relative_to(ROOT)}: "
                        f"{reason} (matched {m.group(0)!r})"
                    )

        note_match = re.search(r'<p\s+class="note">(.*?)</p>', _section_html(self.html, "log-paths"), flags=re.DOTALL)
        self.assertIsNotNone(note_match, msg="missing read-only guarantee note in #log-paths")
        assert note_match is not None
        note = note_match.group(1)
        for token in (
            "~/.zshrc",
            "~/.config/mise/config.toml",
            "mise use -g",
            "~/.local/state/ward/last-audit.json",
            "zero network calls",
            "zero telemetry",
        ):
            with self.subTest(disclosed_write=token):
                self.assertIn(token, note)

    def test_seven_day_default_window_and_days_30_hint(self) -> None:
        log_paths = _section_html(self.html, "log-paths")
        install_sec = _section_html(self.html, "install-and-daily")

        self.assertIn("defaults to the last 7 days", log_paths)
        self.assertIn("--days 30", log_paths)
        self.assertIn("defaults to the last 7 days", install_sec)
        self.assertIn("ward audit --days 30", install_sec)
        self.assertIn("days &lt; 30", install_sec)

        # Ensure no stale 30-day default claims or redundant --days 7 comments
        violations = []
        for lineno, line in enumerate(self.html.splitlines(), 1):
            for label in _find_line_violations(line):
                violations.append(f"{GUIDE.relative_to(ROOT)}:{lineno} ({label}): {line.strip()}")
        self.assertEqual(violations, [], msg="\n".join(violations))

        # Confirm src/main.rs matches the 7-day default and --days 30 hint
        self.assertIn("Older history? Try: ward audit --days 30", self.main_rs)

    def test_faq_page_json_ld_and_visible_faq_section(self) -> None:
        blocks = re.findall(
            r'<script\s+type=["\']application/ld\+json["\']\s*>(.*?)</script>',
            self.html,
            flags=re.DOTALL | re.IGNORECASE,
        )
        parsed = [json.loads(b) for b in blocks]
        faq_blocks = [d for d in parsed if isinstance(d, dict) and d.get("@type") == "FAQPage"]
        self.assertEqual(len(faq_blocks), 1, msg="expected exactly 1 FAQPage JSON-LD block")
        faq_ld = faq_blocks[0]
        self.assertEqual(faq_ld.get("@context"), "https://schema.org")

        entities = faq_ld.get("mainEntity", [])
        self.assertIsInstance(entities, list)
        self.assertGreaterEqual(len(entities), 3, msg="expected at least 3 FAQPage Question entries")

        faq_html = _section_html(self.html, "faq")
        self.assertLess(
            self.html.index('<section id="faq">'),
            self.html.index("<footer>"),
            msg="<section id=\"faq\"> must appear before <footer>",
        )
        faq_plain = re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", "", faq_html))).strip()

        ld_texts: list[str] = []
        for entry in entities:
            self.assertEqual(entry.get("@type"), "Question")
            q_name = re.sub(r"\s+", " ", entry.get("name", "")).strip()
            ans = entry.get("acceptedAnswer", {})
            self.assertEqual(ans.get("@type"), "Answer")
            a_text = re.sub(r"\s+", " ", ans.get("text", "")).strip()
            self.assertTrue(q_name, msg="FAQPage question must not be empty")
            self.assertTrue(a_text, msg="FAQPage answer must not be empty")
            self.assertIn(q_name, faq_plain, msg=f"FAQPage question missing from #faq: {q_name!r}")
            self.assertIn(a_text, faq_plain, msg=f"FAQPage answer missing from #faq: {a_text!r}")
            ld_texts.append(f"{q_name} {a_text}")

        combined_ld = " ".join(ld_texts)
        for surface_name, text in (("FAQPage JSON-LD", combined_ld), ("#faq", faq_plain)):
            for token in (
                "~/.claude/projects/**/*.jsonl",
                "last 7 days",
                "--days 30",
                "--since-last",
                "[masked]",
                "zero network calls",
                "zero telemetry",
                "~/.zshrc",
                "~/.config/mise/config.toml",
                "~/.local/state/ward/last-audit.json",
            ):
                with self.subTest(surface=surface_name, token=token):
                    self.assertIn(token, text)
            for forbidden in ("ward Pro", "cargo install ward-audit", "whereisdw/homebrew-tap", "zero writes", "no writes"):
                with self.subTest(surface=surface_name, forbidden=forbidden):
                    self.assertNotIn(forbidden.lower(), text.lower())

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
            if not re.search(r"\bmise\b[^;.)]*symlink[^;.)]*~/\.local/bin/ward", lower):
                violations.append("missing-mise-symlink")
            if re.search(r"\bmise\s+or\s+cargo\b|\bcargo\b[^;.)]*\bsymlink\b", lower):
                violations.append("false-cargo-symlink")
            if "~/.cargo/bin/ward" not in lower:
                violations.append("missing-cargo-auto-detect-path")
            elif not re.search(
                r"~/\.cargo/bin/ward[^;.)]*(?:detected automatically|auto-detected)",
                lower,
            ) or re.search(
                r"~/\.cargo/bin/ward[^;.)]*\b(?:not|never|aren't|isn't)\s+(?:detected automatically|auto-detected)",
                lower,
            ):
                violations.append("missing-cargo-auto-detect")
            return violations

        section = _section_html(self.html, "install-and-daily")
        store_href = f'href="{RAYCAST_STORE_URL}"'
        paragraphs = re.findall(r"<p\b[^>]*>.*?</p>", section, flags=re.DOTALL | re.IGNORECASE)
        raycast_ps = [p for p in paragraphs if store_href in p]
        self.assertEqual(len(raycast_ps), 1, msg="expected 1 Raycast Store paragraph in #install-and-daily")
        raycast_plain = " ".join(html_lib.unescape(re.sub(r"<[^>]+>", "", raycast_ps[0])).split())

        self.assertEqual(
            find_guided_setup_view_violations(raycast_plain),
            [],
            msg=f"#install-and-daily Raycast paragraph failed guided setup view check: {raycast_plain!r}",
        )

        valid_sample = (
            "Raycast extension (macOS, 1-click install) — after installing the local ward CLI "
            "(if you installed via mise, first symlink ward to ~/.local/bin/ward so Raycast "
            "detects it; Homebrew, curl, and Cargo at ~/.cargo/bin/ward are detected automatically), "
            "install the official extension in one click from the Raycast Store to run "
            '7/30/90-day local audits from Raycast via the "Audit AI Agents" command (see the Raycast '
            "guide; keep ward audit --since-last in your terminal for daily delta checks). If the ward "
            "CLI is missing on first run, the extension opens a guided setup view instead of a raw "
            "ENOENT error, with copyable Homebrew (Apple Silicon) and Cargo (Intel Mac) install commands "
            "and a re-check action once installed."
        )
        cases = (
            ("valid", valid_sample, []),
            (
                "valid_auto_detected_synonym",
                valid_sample.replace("are detected automatically", "are auto-detected"),
                [],
            ),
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
            (
                "missing_cargo_auto_detect_work_wording",
                valid_sample.replace(" are detected automatically", " work"),
                ["missing-cargo-auto-detect"],
            ),
            (
                "missing_cargo_auto_detect_omitted",
                valid_sample.replace(" are detected automatically", ""),
                ["missing-cargo-auto-detect"],
            ),
            (
                "missing_cargo_auto_detect_other_clause",
                valid_sample.replace(
                    " are detected automatically),", "); detected automatically),"
                ),
                ["missing-cargo-auto-detect"],
            ),
            (
                "missing_cargo_auto_detect_negated",
                valid_sample.replace(
                    "are detected automatically", "are not detected automatically"
                ),
                ["missing-cargo-auto-detect"],
            ),
        )
        for label, sample, expected in cases:
            with self.subTest(case=label):
                self.assertEqual(find_guided_setup_view_violations(sample), expected)


    def test_v0_1_75_lidnight_tip_opt_out_and_auto_hide(self) -> None:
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
            lower = text.lower()
            for expiring in ("half price", "half-price", "50%", "jan 16, 2027"):
                if expiring in lower:
                    violations.append(f"expiring:{expiring}")
            return violations

        install_sec = _section_html(self.html, "install-and-daily")
        install_plain = " ".join(html_lib.unescape(re.sub(r"<[^>]+>", "", install_sec)).split())
        faq_sec = _section_html(self.html, "faq")
        faq_plain = " ".join(html_lib.unescape(re.sub(r"<[^>]+>", "", faq_sec)).split())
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
                    msg=f"{surface_name} failed v0.1.75 Lidnight tip opt-out and auto-hide contract",
                )

        for expiring in ("half price", "half-price", "50%", "jan 16, 2027"):
            with self.subTest(page_expiring=expiring):
                self.assertNotIn(
                    expiring,
                    self.plain.lower(),
                    msg=f"static guide must not include expiring promo wording: {expiring!r}",
                )

        valid_sample = (
            "In v0.1.75+, interactive TTY runs of ward audit print a single read-only Lidnight Pro "
            "(one-time purchase) tip line at the end of stdout; pass --no-promo or set WARD_NO_PROMO=1 "
            "or WARD_NO_TIPS=1 to hide it, and it is automatically hidden when stdout is piped or "
            "redirected, with --json or --share, or in CI environments."
        )
        for label, sample, expected in (
            ("valid", valid_sample, []),
            ("missing_v0175", valid_sample.replace("v0.1.75+", "v0.1.74+"), ["missing:v0.1.75"]),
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
