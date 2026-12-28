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


if __name__ == "__main__":
    unittest.main(verbosity=2)
