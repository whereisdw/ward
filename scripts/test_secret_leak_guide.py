#!/usr/bin/env python3
"""Offline regression gate for docs/ai-agent-secret-leak-check/index.html.

Verifies that the AI Agent Secret & .env Leak Check SEO guide stays aligned with
ward's 4 install paths (curl, Homebrew, mise via aqua-registry v4.611.0, Cargo),
7-day default scan with --days 30 hint, and truthful local-write disclosures
(including ~/.config/mise/config.toml).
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
from test_flag_nowrap import find_flag_nowrap_violations
from test_truthful_write_claims import FORBIDDEN_WRITE_PATTERNS, _plain_text

ROOT = SCRIPTS_DIR.parent
SECRET_LEAK_GUIDE = ROOT / "docs" / "ai-agent-secret-leak-check" / "index.html"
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
        raise AssertionError(
            f"missing <section id={section_id!r}> in {SECRET_LEAK_GUIDE.relative_to(ROOT)}"
        )
    return m.group(1)


class SecretLeakGuideTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = SECRET_LEAK_GUIDE.read_text(encoding="utf-8")
        cls.plain = _plain_text(SECRET_LEAK_GUIDE)
        cls.main_rs = MAIN_RS.read_text(encoding="utf-8")
        cls.readme = README_MD.read_text(encoding="utf-8")

    def test_four_install_paths_including_mise_aqua_registry(self) -> None:
        section = _section_html(self.html, "install-and-daily")
        for token in (
            "curl -fsSL https://github.com/whereisdw/ward/releases/latest/download/install.sh | sh",
            "brew install whereisdw/ward/ward",
            "mise use -g aqua:whereisdw/ward",
            "mise 2026.12.18",
            "aqua-registry v4.611.0",
            "~/.config/mise/config.toml",
            "Apple Silicon macOS",
            "cargo install --git https://github.com/whereisdw/ward",
            f'href="{RAYCAST_STORE_URL}"',
            "Raycast Store",
            "1-click install",
            "Audit AI Agents",
            'href="../raycast-ai-agent-audit/"',
        ):
            with self.subTest(token=token):
                self.assertIn(token, section)

        self.assertIn("mise use -g aqua:whereisdw/ward", self.readme)

    def test_seven_day_default_and_days_30_hint(self) -> None:
        section = _section_html(self.html, "install-and-daily")
        section_plain = " ".join(
            html_lib.unescape(re.sub(r"<[^>]+>", "", section)).split()
        )
        for token in (
            "7-day default",
            "last 7 days",
            "Older history? Try: ward audit --days 30",
            "ward audit --days 30",
            "ward audit --since-last",
        ):
            with self.subTest(token=token):
                self.assertIn(token, section_plain)

        self.assertIn("const DEFAULT_DAYS: u64 = 7;", self.main_rs)
        self.assertIn("const WIDER_HISTORY_DAYS: u64 = 30;", self.main_rs)

        violations: list[str] = []
        for lineno, line in enumerate(self.html.splitlines(), 1):
            for label in _find_line_violations(line):
                violations.append(f"line {lineno} ({label}): {line.strip()}")
        self.assertEqual(violations, [], msg="stale default-window wording:\n" + "\n".join(violations))

    def test_truthful_local_write_disclosure_includes_mise_config(self) -> None:
        for pattern, reason in FORBIDDEN_WRITE_PATTERNS:
            with self.subTest(reason=reason):
                m = pattern.search(self.plain)
                if m is not None:
                    self.fail(
                        f"all-0010 violation in {SECRET_LEAK_GUIDE.relative_to(ROOT)}: "
                        f"{reason} (matched {m.group(0)!r})"
                    )

        log_paths = _section_html(self.html, "log-paths")
        note_match = re.search(r'<p\s+class="note">(.*?)</p>', log_paths, flags=re.DOTALL)
        self.assertIsNotNone(note_match, msg="missing .note read-only guarantee in #log-paths")
        assert note_match is not None
        note_html = note_match.group(1)
        note_plain = " ".join(
            html_lib.unescape(re.sub(r"<[^>]+>", "", note_html)).split()
        )
        for token in (
            "~/.zshrc",
            "~/.config/mise/config.toml",
            "mise use -g",
            "~/.local/state/ward/last-audit.json",
            "ward audit --since-last",
            "zero network calls",
            "zero telemetry",
        ):
            with self.subTest(disclosed=token):
                self.assertIn(token, note_plain)

    def test_scan_targets_and_static_scope_documented(self) -> None:
        log_paths = _section_html(self.html, "log-paths")
        for token in (
            "~/.claude/projects/**/*.jsonl",
            "~/.codex/sessions/**/*.jsonl",
            "~/.claude/history.jsonl",
            "~/.codex/history.jsonl",
            ".claude/settings.local.json",
            "~/.codex/rules/default.rules",
            "rules_findings",
        ):
            with self.subTest(token=token):
                self.assertIn(token, log_paths)

        shell_scope = _section_html(self.html, "shell-scope")
        for token in ("Static log analysis only", "heredoc", "eval"):
            with self.subTest(token=token):
                self.assertIn(token, shell_scope)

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
                "~/.ssh",
                ".env",
                "[masked]",
                "last 7 days",
                "--days 30",
                "--since-last",
                "zero network calls",
                "zero telemetry",
                "~/.zshrc",
                "~/.config/mise/config.toml",
                "~/.local/state/ward/last-audit.json",
            ):
                with self.subTest(surface=surface_name, token=token):
                    self.assertIn(token, text)
            for forbidden in ("ward Pro", "cargo install ward-audit", "whereisdw/homebrew-tap", "zero writes", "no writes", "Azure"):
                with self.subTest(surface=surface_name, forbidden=forbidden):
                    self.assertNotIn(forbidden.lower(), text.lower())

    def test_documented_secret_sources_match_main_rs_and_exclude_unsupported_claims(self) -> None:
        m_secret_path = re.search(r'regex!\(secret_path,\s*r"([^"]+)"\);', self.main_rs)
        self.assertIsNotNone(m_secret_path, msg="missing secret_path regex in src/main.rs")
        assert m_secret_path is not None
        secret_path_pat = m_secret_path.group(1)

        # Every credential family named in the guide must map to a real pattern in src/main.rs
        supported_claims = (
            ("AWS", r"\.aws/credentials"),
            ("GCP", r"\.config/gcloud"),
            ("Docker", r"\.docker/config\.json"),
            ("npm", r"\.npmrc"),
            ("PyPI", r"\.pypirc"),
        )
        for label, pat_token in supported_claims:
            with self.subTest(supported_claim=label):
                self.assertIn(pat_token, secret_path_pat, msg=f"src/main.rs secret_path missing {pat_token} for {label}")
                self.assertIn(label, self.html, msg=f"guide missing supported credential label {label}")

        # Table-driven check rejecting unsupported credential stores absent from src/main.rs (all-0010)
        unsupported_rules = (
            ("Azure", re.compile(r"\bazure\b|\.azure\b", re.IGNORECASE)),
            ("HashiCorp Vault", re.compile(r"\bhashicorp\s+vault\b", re.IGNORECASE)),
            ("Bitwarden", re.compile(r"\bbitwarden\b", re.IGNORECASE)),
            ("LastPass", re.compile(r"\blastpass\b", re.IGNORECASE)),
            ("KeePass", re.compile(r"\bkeepass\b", re.IGNORECASE)),
        )

        def _find_unsupported_claims(text: str) -> list[str]:
            return [name for name, rx in unsupported_rules if rx.search(text)]

        table_cases = (
            ("azure_in_list", "cloud credentials (AWS, GCP, Azure, Docker)", True),
            ("azure_dot_dir", "detects ~/.azure/accessTokens.json reads", True),
            ("hashicorp_vault", "scans HashiCorp Vault tokens automatically", True),
            ("bitwarden_store", "flags Bitwarden CLI exports", True),
            ("lastpass_store", "checks LastPass vault files", True),
            ("keepass_store", "detects KeePass .kdbx reads", True),
            ("supported_only_list", "cloud credentials (AWS, GCP, Docker, npm, PyPI)", False),
        )
        for case_name, sample, expect_hit in table_cases:
            with self.subTest(table_case=case_name):
                hits = _find_unsupported_claims(sample)
                self.assertEqual(bool(hits), expect_hit, msg=f"{case_name}: {hits}")

        self.assertEqual(
            _find_unsupported_claims(self.html),
            [],
            msg="guide promises unsupported credential detection absent from src/main.rs",
        )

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

    def test_wrapped_keychain_inert_suppression_and_skipped_lines_match_main_rs(self) -> None:
        # Ground against src/main.rs so docs cannot drift from binary behavior (all-0010).
        for rs_token in (
            "find-generic-password",
            "dump-generic-password",
            "find-internet-password",
            "dump-internet-password",
            "dump-keychain",
            "Library/Keychains",
            "fn is_inert_keychain_wrapper(",
            "fn keychain_tokens_ask_help(",
            "fn subcommand_discards_stdout_to_dev_null(",
            "fn python_script_has_keychain_read(",
            "fn subcommand_has_secret_print_subst(",
            "DEVNULL",
            '"skipped_lines"',
            "fn skipped_lines_notice(",
            '"malformed JSONL line"',
            '"malformed JSONL lines"',
            "Note: skipped {} {noun} while reading session logs.",
        ):
            with self.subTest(main_rs_token=rs_token):
                self.assertIn(rs_token, self.main_rs)

        def _plain_section(section_id: str) -> str:
            raw = _section_html(self.html, section_id)
            return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", "", raw))).strip()

        secret_risks_plain = _plain_section("secret-leaks-and-risks")
        shell_scope_plain = _plain_section("shell-scope")
        faq_plain = _plain_section("faq")

        blocks = re.findall(
            r'<script\s+type=["\']application/ld\+json["\']\s*>(.*?)</script>',
            self.html,
            flags=re.DOTALL | re.IGNORECASE,
        )
        faq_ld = next(
            d
            for d in (json.loads(b) for b in blocks)
            if isinstance(d, dict) and d.get("@type") == "FAQPage"
        )
        faq_ld_plain = " ".join(
            f"{e.get('name', '')} {e.get('acceptedAnswer', {}).get('text', '')}"
            for e in faq_ld.get("mainEntity", [])
        )

        # Wrapped/nested macOS Keychain detection + inert wrapper / existence-check suppression
        # must appear in body (#secret-leaks-and-risks, #shell-scope), FAQPage JSON-LD, and #faq.
        keychain_and_suppression_tokens = (
            "sh -c",
            "bash -c",
            "zsh -c",
            "sudo",
            "env",
            "xargs",
            "find -exec",
            "ssh",
            "$(...)",
            "backticks",
            "<(...)",
            ">(...)",
            "python3 -c",
            "subprocess",
            "os.system",
            "echo",
            "printf",
            "grep",
            "rg",
            "git commit",
            "--help",
            "-h",
            ">/dev/null",
            "1>/dev/null",
            "&>/dev/null",
            "stdout=subprocess.DEVNULL",
            "2>/dev/null",
        )
        for surface_name, text in (
            ("#secret-leaks-and-risks", secret_risks_plain),
            ("#shell-scope", shell_scope_plain),
            ("FAQPage JSON-LD", faq_ld_plain),
            ("#faq", faq_plain),
        ):
            for token in keychain_and_suppression_tokens:
                with self.subTest(surface=surface_name, token=token):
                    self.assertIn(token, text)

        # Specific Keychain subcommands and path in #secret-leaks-and-risks, FAQPage JSON-LD, and #faq.
        keychain_subcmd_tokens = (
            "security find-generic-password",
            "dump-generic-password",
            "find-internet-password",
            "dump-internet-password",
            "dump-keychain",
            "Library/Keychains",
        )
        for surface_name, text in (
            ("#secret-leaks-and-risks", secret_risks_plain),
            ("FAQPage JSON-LD", faq_ld_plain),
            ("#faq", faq_plain),
        ):
            for token in keychain_subcmd_tokens:
                with self.subTest(surface=surface_name, keychain_token=token):
                    self.assertIn(token, text)

        # Malformed JSONL skipped_lines reporting in #shell-scope, FAQPage JSON-LD, and #faq.
        skipped_lines_tokens = (
            "skipped_lines",
            "ward audit --json",
            "Note: skipped N malformed JSONL lines while reading session logs.",
        )
        for surface_name, text in (
            ("#shell-scope", shell_scope_plain),
            ("FAQPage JSON-LD", faq_ld_plain),
            ("#faq", faq_plain),
        ):
            for token in skipped_lines_tokens:
                with self.subTest(surface=surface_name, skipped_token=token):
                    self.assertIn(token, text)

    def test_guide_visible_cli_flags_are_nowrap_protected_table(self) -> None:
        self.assertEqual(
            find_flag_nowrap_violations(self.html, str(SECRET_LEAK_GUIDE.relative_to(ROOT))),
            [],
            msg="unprotected or overwide CLI flag in secret-leak guide",
        )

        base_css = (
            "<style>"
            "code { overflow-wrap: anywhere; word-break: break-word; } "
            "code.flag, .flag { white-space: nowrap; overflow-wrap: normal; word-break: normal; }"
            "</style>"
        )
        table_cases = (
            ("wrapped_shell_and_exec_flags", '<p><code class="flag">sh -c</code>, <code class="flag">bash -c</code>, <code class="flag">zsh -c</code>, <code class="flag">find -exec</code>, <code class="flag">python3 -c</code>, <code class="flag">--help</code>/<code class="flag">-h</code>, <code>ward audit <span class="flag">--json</span></code></p>', None),
            ("unwrapped_sh_c", "<p>Wrapped in <code>sh -c</code></p>", "-c"),
            ("unwrapped_zsh_c", "<p>Wrapped in <code>zsh -c</code></p>", "-c"),
            ("unwrapped_find_exec", "<p>Wrapped in <code>find -exec</code></p>", "-exec"),
            ("unwrapped_python3_c", "<p>Wrapped in <code>python3 -c</code></p>", "-c"),
            ("unwrapped_help_short_h", "<p>Ignores <code>--help</code>/<code>-h</code></p>", "--help"),
            ("unwrapped_json_flag", "<p>Run <code>ward audit --json</code></p>", "--json"),
            ("overwide_flag_span", '<p><code class="flag">security find-generic-password -w</code></p>', "too wide for 390px"),
        )
        for case_name, snippet, expected_substr in table_cases:
            with self.subTest(flag_case=case_name):
                doc = (
                    f"<html><head>{base_css}</head><body>"
                    f'{snippet}<p><span class="flag">--ok</span></p></body></html>'
                )
                violations = find_flag_nowrap_violations(doc, case_name)
                if expected_substr is None:
                    self.assertEqual(violations, [], msg=f"{case_name}: {violations}")
                else:
                    self.assertTrue(
                        any(expected_substr in v for v in violations),
                        msg=f"{case_name}: expected {expected_substr!r} in {violations}",
                    )


if __name__ == "__main__":
    unittest.main(verbosity=2)
