#!/usr/bin/env python3
"""Offline tests verifying README.md FAQ is synced with docs/index.html and docs/llms.txt."""
import json
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
README_MD = ROOT / "README.md"
LANDING_HTML = ROOT / "docs" / "index.html"
LLMS_TXT = ROOT / "docs" / "llms.txt"
LLMS_FULL_TXT = ROOT / "docs" / "llms-full.txt"
OG_CARD_PNG = ROOT / "docs" / "og-card.png"
SCHEME = "https" + "://"
REPO_URL = f"{SCHEME}github.com/whereisdw/ward"
CRATES_URL = f"{SCHEME}crates.io/crates/ward-audit"
ONE_LINE_INSTALL = f"curl -fsSL {REPO_URL}/releases/latest/download/install.sh | sh"
BREW_INSTALL = "brew install whereisdw/ward/ward"
MISE_INSTALL = "mise use -g aqua:whereisdw/ward"
MISE_MIN_VERSION = "mise 2026.12.18 or newer"
MISE_GLOBAL_CONFIG = "~/.config/mise/config.toml"
CARGO_GIT_INSTALL = f"cargo install --git {REPO_URL}"


def _extract_markdown_section(text: str, heading: str) -> str:
    pattern = rf"^## {re.escape(heading)}\s*\n(.*?)(?=^## |\Z)"
    m = re.search(pattern, text, flags=re.MULTILINE | re.DOTALL)
    return m.group(1).strip() if m else ""


def _extract_markdown_subsection(text: str, heading: str) -> str:
    pattern = rf"^### {re.escape(heading)}\s*\n(.*?)(?=^### |^## |\Z)"
    m = re.search(pattern, text, flags=re.MULTILINE | re.DOTALL)
    return m.group(1).strip() if m else ""


CODEX_SKILL_INSTALL_CMD = (
    'tmp="$(mktemp -d)" && git clone --depth 1 https://github.com/whereisdw/ward "$tmp/ward" '
    '&& mkdir -p "${CODEX_HOME:-$HOME/.codex}/skills" '
    '&& cp -R "$tmp/ward/skills/ward-audit" "${CODEX_HOME:-$HOME/.codex}/skills/" && rm -rf "$tmp"'
)
RAYCAST_STORE_URL = f"{SCHEME}raycast.com/dawon_lee/ward-audit"


def _validate_readme_codex_and_raycast(readme: str) -> list[str]:
    """Validate README ### Codex plugin placement/content and ### Raycast symlink guidance."""
    errors: list[str] = []
    for heading in ("### Claude Code plugin", "### Codex plugin", "### Raycast extension"):
        if heading not in readme:
            errors.append(f"README.md missing {heading!r} section")
    if not errors:
        claude_idx = readme.index("### Claude Code plugin")
        codex_idx = readme.index("### Codex plugin")
        raycast_idx = readme.index("### Raycast extension")
        if not (claude_idx < codex_idx < raycast_idx):
            errors.append("README.md must place ### Codex plugin directly between ### Claude Code plugin and ### Raycast extension")

    codex_sec = _extract_markdown_subsection(readme, "Codex plugin")
    if codex_sec:
        for token in (
            ".codex-plugin/plugin.json",
            "name=ward-audit",
            "skills=./skills/",
            'capabilities=["Read"]',
            "`ward` CLI",
            "read-only",
            "zero network",
            "[masked]",
            "chat",
            "strictly offline",
            "skills/ward-audit",
            CODEX_SKILL_INSTALL_CMD,
        ):
            if token not in codex_sec:
                errors.append(f"README.md ### Codex plugin missing {token!r}")

    raycast_sec = _extract_markdown_subsection(readme, "Raycast extension")
    if raycast_sec:
        for token in ("mise", "Cargo", "~/.cargo/bin/ward", "~/.local/bin/ward", "symlink", RAYCAST_STORE_URL):
            if token not in raycast_sec:
                errors.append(f"README.md ### Raycast extension missing {token!r}")
        if "~/.local/bin/ward" in raycast_sec and RAYCAST_STORE_URL in raycast_sec:
            if raycast_sec.index("~/.local/bin/ward") >= raycast_sec.index(RAYCAST_STORE_URL):
                errors.append("README.md ### Raycast extension must mention ~/.local/bin/ward symlink before the Raycast Store link")
        raycast_lower = raycast_sec.lower()
        if re.search(r"\bmise\s+or\s+cargo\b|\bcargo\b[^;.)]*\bsymlink\b|symlink[^;.)]*~/\.cargo/bin/ward", raycast_lower):
            errors.append("README.md ### Raycast extension falsely requires symlinking Cargo")
        if "~/.cargo/bin/ward" in raycast_lower and (
            not re.search(r"~/\.cargo/bin/ward[^;.)]*(?:detected automatically|auto-detected)", raycast_lower)
            or re.search(r"~/\.cargo/bin/ward[^;.)]*\b(?:not|never|aren't|isn't)\s+(?:detected automatically|auto-detected)", raycast_lower)
        ):
            errors.append("README.md ### Raycast extension must state ~/.cargo/bin/ward is detected automatically")
        if "guided setup view" not in raycast_lower:
            errors.append("README.md ### Raycast extension missing 'guided setup view'")
        if "enoent" not in raycast_lower:
            errors.append("README.md ### Raycast extension missing 'ENOENT'")
        if not re.search(r"copyable\s+homebrew\b[^.]*\bcargo\b", raycast_lower):
            errors.append("README.md ### Raycast extension missing copyable Homebrew and Cargo install commands")
        if re.search(r"(?:guided setup view|copyable)[^.]*\bcurl\b", raycast_lower):
            errors.append("README.md ### Raycast extension falsely claims copyable curl command in guided setup view")
        if "re-check" not in raycast_lower:
            errors.append("README.md ### Raycast extension missing 're-check'")
    return errors


def _parse_markdown_faq(section: str) -> dict[str, str]:
    pairs: dict[str, str] = {}
    chunks = re.split(r"^### ", section, flags=re.MULTILINE)
    for chunk in chunks[1:]:
        lines = chunk.strip().splitlines()
        if not lines:
            continue
        question = lines[0].strip()
        answer = " ".join(line.strip() for line in lines[1:] if line.strip())
        pairs[question] = answer
    return pairs


def _normalize_text(text: str) -> str:
    return " ".join(text.replace("`", "").split())


INSTALL_FAQ_QUESTION = "How do I install ward on Apple Silicon macOS vs. Intel Mac or Linux?"
INSTALL_FAQ_BREW_FIRST_PAIR = f"{BREW_INSTALL}, {ONE_LINE_INSTALL} (checksum verified, no sudo), "
INSTALL_FAQ_CURL_FIRST_PAIR = f"{ONE_LINE_INSTALL} (checksum verified, no sudo), {BREW_INSTALL}, "
INSTALL_FAQ_CORE_TOKENS = (
    "Apple Silicon macOS",
    BREW_INSTALL,
    ONE_LINE_INSTALL,
    "checksum verified, no sudo",
    MISE_INSTALL,
    MISE_MIN_VERSION,
    "Intel Mac",
    "Linux",
    CARGO_GIT_INSTALL,
)


def _validate_faq_sync(
    entities: list[dict],
    readme_faq: dict[str, str],
    llms_faq: dict[str, str],
) -> list[str]:
    """Validate FAQ sync across docs/index.html, README.md, and docs/llms.txt.

    Non-install FAQs must match verbatim across all three surfaces. The install FAQ
    must carry all core install tokens on every surface, place Homebrew before curl
    on docs/index.html and docs/llms.txt, and match verbatim between README.md and
    docs/index.html except for the Homebrew/curl order swap.
    """
    errors: list[str] = []
    for entry in entities:
        question = entry["name"]
        landing_ans = _normalize_text(entry["acceptedAnswer"]["text"])
        if question not in readme_faq:
            errors.append(f"README.md ## FAQ missing question: {question!r}")
            continue
        if question not in llms_faq:
            errors.append(f"docs/llms.txt ## FAQ missing question: {question!r}")
            continue

        readme_ans = _normalize_text(readme_faq[question])
        llms_ans = _normalize_text(llms_faq[question])
        if question == INSTALL_FAQ_QUESTION:
            for surface, ans, extra_tokens, require_brew_first in (
                ("docs/index.html", landing_ans, (), True),
                ("docs/llms.txt", llms_ans, ("ward audit",), True),
                ("README.md", readme_ans, (), False),
            ):
                for token in (*INSTALL_FAQ_CORE_TOKENS, *extra_tokens):
                    if token not in ans:
                        errors.append(f"{surface} install FAQ missing {token!r}")
                if (
                    require_brew_first
                    and BREW_INSTALL in ans
                    and ONE_LINE_INSTALL in ans
                    and ans.index(BREW_INSTALL) >= ans.index(ONE_LINE_INSTALL)
                ):
                    errors.append(f"{surface} install FAQ must place brew before curl")
            expected_readme_from_landing = landing_ans.replace(
                INSTALL_FAQ_BREW_FIRST_PAIR,
                INSTALL_FAQ_CURL_FIRST_PAIR,
                1,
            )
            if readme_ans not in (landing_ans, expected_readme_from_landing):
                errors.append(
                    f"README.md FAQ answer drifted from docs/index.html for {question!r}"
                )
        else:
            if readme_ans != landing_ans:
                errors.append(f"README.md FAQ answer drifted from docs/index.html for {question!r}")
            if readme_ans != llms_ans:
                errors.append(f"README.md FAQ answer drifted from docs/llms.txt for {question!r}")
    return errors


class ReadmeSyncTests(unittest.TestCase):
    def test_faq_sync_validator_table(self) -> None:
        other_q = "Does ward send my session logs or secrets anywhere?"
        other_a = "No. ward audit itself is read-only."
        brew_first_landing = (
            f"Prebuilt binaries are provided for Apple Silicon macOS via {BREW_INSTALL}, "
            f"{ONE_LINE_INSTALL} (checksum verified, no sudo), or {MISE_INSTALL} ({MISE_MIN_VERSION}). "
            f"On Intel Mac, Linux, or any platform with Rust, build from source with {CARGO_GIT_INSTALL}."
        )
        brew_first_llms = (
            f"Prebuilt binaries are provided for Apple Silicon macOS only: install via {BREW_INSTALL} "
            f"(does not run an audit automatically, so run ward audit next), "
            f"{ONE_LINE_INSTALL} (checksum verified, no sudo, runs your first ward audit automatically), "
            f"or {MISE_INSTALL} ({MISE_MIN_VERSION}). "
            f"On Intel Mac, Linux, or any platform with Rust, build from source with {CARGO_GIT_INSTALL}."
        )
        curl_first_readme = (
            f"Prebuilt binaries are provided for Apple Silicon macOS via {ONE_LINE_INSTALL} "
            f"(checksum verified, no sudo), {BREW_INSTALL}, or {MISE_INSTALL} ({MISE_MIN_VERSION}). "
            f"On Intel Mac, Linux, or any platform with Rust, build from source with {CARGO_GIT_INSTALL}."
        )

        def _entities(landing_install: str, landing_other: str = other_a) -> list[dict]:
            return [
                {"name": other_q, "acceptedAnswer": {"text": landing_other}},
                {"name": INSTALL_FAQ_QUESTION, "acceptedAnswer": {"text": landing_install}},
            ]

        cases = (
            (
                "valid_brew_first_landing_and_llms_with_curl_first_readme",
                _entities(brew_first_landing),
                {other_q: other_a, INSTALL_FAQ_QUESTION: curl_first_readme},
                {other_q: other_a, INSTALL_FAQ_QUESTION: brew_first_llms},
                None,
            ),
            (
                "valid_when_readme_also_matches_landing_brew_first_verbatim",
                _entities(brew_first_landing),
                {other_q: other_a, INSTALL_FAQ_QUESTION: brew_first_landing},
                {other_q: other_a, INSTALL_FAQ_QUESTION: brew_first_llms},
                None,
            ),
            (
                "landing_curl_before_brew_fails",
                _entities(curl_first_readme),
                {other_q: other_a, INSTALL_FAQ_QUESTION: curl_first_readme},
                {other_q: other_a, INSTALL_FAQ_QUESTION: brew_first_llms},
                "docs/index.html install FAQ must place brew before curl",
            ),
            (
                "llms_curl_before_brew_fails",
                _entities(brew_first_landing),
                {other_q: other_a, INSTALL_FAQ_QUESTION: curl_first_readme},
                {other_q: other_a, INSTALL_FAQ_QUESTION: f"{curl_first_readme} ward audit"},
                "docs/llms.txt install FAQ must place brew before curl",
            ),
            (
                "readme_missing_no_sudo_fails",
                _entities(brew_first_landing),
                {
                    other_q: other_a,
                    INSTALL_FAQ_QUESTION: curl_first_readme.replace(
                        "(checksum verified, no sudo)", "(checksum verified)"
                    ),
                },
                {other_q: other_a, INSTALL_FAQ_QUESTION: brew_first_llms},
                f"README.md FAQ answer drifted from docs/index.html for {INSTALL_FAQ_QUESTION!r}",
            ),
            (
                "landing_missing_no_sudo_fails",
                _entities(
                    brew_first_landing.replace("(checksum verified, no sudo)", "(checksum verified)")
                ),
                {other_q: other_a, INSTALL_FAQ_QUESTION: curl_first_readme},
                {other_q: other_a, INSTALL_FAQ_QUESTION: brew_first_llms},
                f"README.md FAQ answer drifted from docs/index.html for {INSTALL_FAQ_QUESTION!r}",
            ),
            (
                "readme_extra_wording_drift_fails",
                _entities(brew_first_landing),
                {
                    other_q: other_a,
                    INSTALL_FAQ_QUESTION: curl_first_readme + " Sudo required.",
                },
                {other_q: other_a, INSTALL_FAQ_QUESTION: brew_first_llms},
                f"README.md FAQ answer drifted from docs/index.html for {INSTALL_FAQ_QUESTION!r}",
            ),
            (
                "landing_tail_sentence_drift_fails",
                _entities(
                    brew_first_landing.replace(
                        "or any platform with Rust", "or other Rust hosts"
                    )
                ),
                {other_q: other_a, INSTALL_FAQ_QUESTION: curl_first_readme},
                {other_q: other_a, INSTALL_FAQ_QUESTION: brew_first_llms},
                f"README.md FAQ answer drifted from docs/index.html for {INSTALL_FAQ_QUESTION!r}",
            ),
            (
                "readme_missing_mise_token_fails",
                _entities(brew_first_landing),
                {other_q: other_a, INSTALL_FAQ_QUESTION: curl_first_readme.replace(MISE_INSTALL, "")},
                {other_q: other_a, INSTALL_FAQ_QUESTION: brew_first_llms},
                f"README.md install FAQ missing {MISE_INSTALL!r}",
            ),
            (
                "landing_missing_cargo_token_fails",
                _entities(brew_first_landing.replace(CARGO_GIT_INSTALL, "")),
                {other_q: other_a, INSTALL_FAQ_QUESTION: curl_first_readme},
                {other_q: other_a, INSTALL_FAQ_QUESTION: brew_first_llms},
                f"docs/index.html install FAQ missing {CARGO_GIT_INSTALL!r}",
            ),
            (
                "non_install_faq_drift_fails",
                _entities(brew_first_landing, landing_other="Altered privacy answer."),
                {other_q: other_a, INSTALL_FAQ_QUESTION: curl_first_readme},
                {other_q: other_a, INSTALL_FAQ_QUESTION: brew_first_llms},
                f"README.md FAQ answer drifted from docs/index.html for {other_q!r}",
            ),
        )
        for label, entities, readme_faq, llms_faq, expected_err in cases:
            with self.subTest(case=label):
                errs = _validate_faq_sync(entities, readme_faq, llms_faq)
                if expected_err is None:
                    self.assertEqual(errs, [], msg=f"unexpected errors: {errs}")
                else:
                    self.assertTrue(
                        any(expected_err in err for err in errs),
                        msg=f"expected error containing {expected_err!r}, got {errs}",
                    )

    def test_readme_faq_synced_with_landing_and_llms_txt(self) -> None:
        for path in (README_MD, LANDING_HTML, LLMS_TXT):
            self.assertTrue(path.is_file(), msg=f"missing file: {path}")

        readme = README_MD.read_text(encoding="utf-8")
        html = re.sub(r'<span class="flag">([^<]*)</span>', r"\1", LANDING_HTML.read_text(encoding="utf-8"))
        llms = LLMS_TXT.read_text(encoding="utf-8")

        readme_faq_sec = _extract_markdown_section(readme, "FAQ")
        llms_faq_sec = _extract_markdown_section(llms, "FAQ")
        self.assertTrue(readme_faq_sec, msg="README.md missing ## FAQ section")
        self.assertTrue(llms_faq_sec, msg="docs/llms.txt missing ## FAQ section")

        readme_faq = _parse_markdown_faq(readme_faq_sec)
        llms_faq = _parse_markdown_faq(llms_faq_sec)

        blocks = re.findall(
            r'<script\s+type=["\']application/ld\+json["\']\s*>(.*?)</script>',
            html,
            flags=re.DOTALL | re.IGNORECASE,
        )
        faq_blocks = [d for d in (json.loads(b) for b in blocks) if isinstance(d, dict) and d.get("@type") == "FAQPage"]
        self.assertEqual(len(faq_blocks), 1, msg="expected exactly 1 FAQPage JSON-LD block in docs/index.html")
        entities = faq_blocks[0].get("mainEntity", [])
        self.assertEqual(len(entities), 3, msg="expected 3 FAQ entries in docs/index.html")
        self.assertEqual(len(readme_faq), 3, msg=f"expected 3 FAQ entries in README.md, found {len(readme_faq)}")

        errors = _validate_faq_sync(entities, readme_faq, llms_faq)
        self.assertEqual(errors, [], msg="\n".join(errors))

        for expected in (
            "read-only",
            "~/.zshrc",
            MISE_GLOBAL_CONFIG,
            "zero network calls",
            "zero telemetry",
            "[masked]",
            "~/.local/state/ward/last-audit.json",
            "Claude Code",
            "Codex",
            "~/.claude/projects/**/*.jsonl",
            "~/.codex/sessions/**/*.jsonl",
            "Apple Silicon macOS",
            "Intel Mac",
            "Linux",
            ONE_LINE_INSTALL,
            BREW_INSTALL,
            MISE_INSTALL,
            MISE_MIN_VERSION,
            CARGO_GIT_INSTALL,
        ):
            self.assertIn(expected, readme_faq_sec, msg=f"README.md ## FAQ missing {expected!r}")

        for forbidden in ("cargo install ward-audit", "whereisdw/homebrew-tap", "sk-ant-", "AKIA", "ghp_"):
            self.assertNotIn(forbidden, readme, msg=f"README.md contains forbidden string: {forbidden!r}")

    def test_readme_top_has_visual_preview_and_crates_io_link(self) -> None:
        self.assertTrue(README_MD.is_file(), msg=f"missing README: {README_MD}")
        self.assertTrue(OG_CARD_PNG.is_file(), msg=f"missing preview image: {OG_CARD_PNG}")

        readme = README_MD.read_text(encoding="utf-8")
        top = "\n".join(readme.splitlines()[:15])

        self.assertRegex(
            top,
            r"!\[[^\]]+\]\(docs/og-card\.png\)",
            msg="README.md top must embed docs/og-card.png visual preview",
        )
        self.assertIn(f"({CRATES_URL})", top, msg=f"README.md top missing crates.io link: {CRATES_URL}")
        self.assertIn(CARGO_GIT_INSTALL, readme, msg=f"README.md missing {CARGO_GIT_INSTALL!r}")
        self.assertNotIn(
            "cargo install ward-audit",
            readme,
            msg="ward-0084: README.md must keep cargo install --git, not cargo install ward-audit",
        )

    def test_chained_shell_parsing_and_static_scope_synced_across_docs(self) -> None:
        for path in (README_MD, LLMS_TXT, LANDING_HTML):
            self.assertTrue(path.is_file(), msg=f"missing file: {path}")

        readme = README_MD.read_text(encoding="utf-8")
        llms = LLMS_TXT.read_text(encoding="utf-8")
        html = re.sub(r'<span class="flag">([^<]*)</span>', r"\1", LANDING_HTML.read_text(encoding="utf-8"))

        md_expected = (
            "&&",
            "||",
            ";",
            "|",
            "bash -c",
            "redirections",
            "`>`",
            "`>>`",
            "`<`",
            "Static log analysis",
            "without executing",
            "external scripts",
            "eval",
        )
        for label, content in (("README.md", readme), ("docs/llms.txt", llms)):
            for token in md_expected:
                self.assertIn(token, content, msg=f"{label} missing chained-command / static-scope detail: {token!r}")

        for token in (
            "&amp;&amp;",
            "||",
            ";",
            "|",
            "bash -c",
            "redirections",
            "&gt;",
            "&gt;&gt;",
            "&lt;",
            "Static log analysis",
            "without executing",
            "external scripts",
            "eval",
        ):
            self.assertIn(token, html, msg=f"docs/index.html missing chained-command / static-scope detail: {token!r}")

    def test_mise_install_synced_across_readme_landing_and_llms(self) -> None:
        for path in (README_MD, LANDING_HTML, LLMS_TXT, LLMS_FULL_TXT):
            self.assertTrue(path.is_file(), msg=f"missing file: {path}")

        readme = README_MD.read_text(encoding="utf-8")
        html = re.sub(r'<span class="flag">([^<]*)</span>', r"\1", LANDING_HTML.read_text(encoding="utf-8"))
        llms = LLMS_TXT.read_text(encoding="utf-8")
        llms_full = LLMS_FULL_TXT.read_text(encoding="utf-8")

        # 1. README.md: mise line appears below the curl block and does not repeat Apple Silicon macOS
        readme_install = _extract_markdown_section(readme, "Install (Apple Silicon macOS)")
        self.assertTrue(readme_install, msg="README.md missing ## Install (Apple Silicon macOS) section")
        self.assertIn(ONE_LINE_INSTALL, readme_install)
        self.assertIn(MISE_INSTALL, readme_install)
        self.assertIn(MISE_MIN_VERSION, readme_install)
        self.assertGreater(
            readme_install.index(MISE_INSTALL),
            readme_install.index(ONE_LINE_INSTALL),
            msg="README.md mise install line must appear below the curl block",
        )
        mise_lines = [line for line in readme_install.splitlines() if MISE_INSTALL in line]
        self.assertEqual(len(mise_lines), 1, msg="expected exactly one mise line in README.md install section")
        self.assertNotIn(
            "Apple Silicon macOS",
            mise_lines[0],
            msg="README.md mise line should not duplicate 'Apple Silicon macOS' from the section heading",
        )

        # 2. docs/index.html: #hero-install has mise command + copy button + version note, and FAQ/JSON-LD synced
        hero_install_match = re.search(
            r'<section\b[^>]*\bid="hero-install"[^>]*>(.*?)</section>',
            html,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(hero_install_match, msg="docs/index.html missing #hero-install")
        assert hero_install_match is not None
        hero_install = hero_install_match.group(1)
        self.assertIn(f'<code id="mise-cmd">{MISE_INSTALL}</code>', hero_install)
        self.assertRegex(
            hero_install,
            r'<button\b[^>]*\bid="copy-mise-btn"[^>]*\bdata-copy-target="mise-cmd"[^>]*>Copy</button>',
        )
        self.assertIn(MISE_MIN_VERSION, hero_install)

        faq_match = re.search(r'<section\b[^>]*\bid="faq"[^>]*>(.*?)</section>', html, flags=re.DOTALL)
        self.assertIsNotNone(faq_match, msg="docs/index.html missing #faq")
        assert faq_match is not None
        for token in (MISE_INSTALL, MISE_MIN_VERSION):
            self.assertIn(token, faq_match.group(1), msg=f"docs/index.html #faq missing {token!r}")

        # 3. docs/llms.txt and docs/llms-full.txt: Install and FAQ sections both include mise
        llms_install = _extract_markdown_section(llms, "Install")
        llms_faq = _parse_markdown_faq(_extract_markdown_section(llms, "FAQ"))
        llms_full_install_match = re.search(
            r"^## Install[^\n]*\n(.*?)(?=^## |\Z)",
            llms_full,
            flags=re.MULTILINE | re.DOTALL,
        )
        self.assertIsNotNone(llms_full_install_match, msg="docs/llms-full.txt missing ## Install section")
        assert llms_full_install_match is not None
        llms_full_install = llms_full_install_match.group(1)
        llms_full_faq = _parse_markdown_faq(_extract_markdown_section(llms_full, "FAQ"))

        for label, section in (("docs/llms.txt ## Install", llms_install), ("docs/llms-full.txt ## Install", llms_full_install)):
            for token in (MISE_INSTALL, MISE_MIN_VERSION):
                self.assertIn(token, section, msg=f"{label} missing {token!r}")

        install_q = "How do I install ward on Apple Silicon macOS vs. Intel Mac or Linux?"
        self.assertEqual(
            _normalize_text(llms_full_faq[install_q]),
            _normalize_text(llms_faq[install_q]),
            msg="docs/llms-full.txt install FAQ drifted from docs/llms.txt",
        )
        for label, ans in (("docs/llms.txt", llms_faq[install_q]), ("docs/llms-full.txt", llms_full_faq[install_q])):
            norm = _normalize_text(ans)
            for token in (BREW_INSTALL, "ward audit", ONE_LINE_INSTALL, MISE_INSTALL, MISE_MIN_VERSION, CARGO_GIT_INSTALL):
                self.assertIn(token, norm, msg=f"{label} install FAQ missing {token!r}")
            self.assertLess(
                norm.index(BREW_INSTALL),
                norm.index(ONE_LINE_INSTALL),
                msg=f"{label} install FAQ must place brew before curl",
            )

        # 4. Truthful local write disclosures across all 4 public docs must include ~/.config/mise/config.toml
        ld_blocks = [
            json.loads(b)
            for b in re.findall(
                r'<script\s+type=["\']application/ld\+json["\']\s*>(.*?)</script>',
                html,
                flags=re.DOTALL | re.IGNORECASE,
            )
        ]
        software_ld = next(d for d in ld_blocks if isinstance(d, dict) and d.get("@type") == "SoftwareApplication")
        faq_ld = next(d for d in ld_blocks if isinstance(d, dict) and d.get("@type") == "FAQPage")
        hero_benefits_match = re.search(
            r'<div\b[^>]*\bid="hero-benefits"[^>]*>(.*?)</div>',
            html,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(hero_benefits_match, msg="docs/index.html missing #hero-benefits")
        assert hero_benefits_match is not None
        llms_full_ro_match = re.search(
            r"^## Read-only guarantee[^\n]*\n(.*?)(?=^## |\Z)",
            llms_full,
            flags=re.MULTILINE | re.DOTALL,
        )
        self.assertIsNotNone(llms_full_ro_match, msg="docs/llms-full.txt missing ## Read-only guarantee section")
        assert llms_full_ro_match is not None

        hero_benefits_plain = " ".join(re.sub(r"<[^>]+>", " ", hero_benefits_match.group(1)).split())
        self.assertIn("Read-only · nothing leaves your Mac.", hero_benefits_plain)
        for dup_token in ("~/.zshrc", MISE_GLOBAL_CONFIG, "last-audit.json"):
            self.assertNotIn(
                dup_token,
                hero_benefits_plain,
                msg=f"docs/index.html #hero-benefits should keep concise read-only line without duplicating {dup_token!r}",
            )

        write_disclosure_surfaces = (
            ("README.md intro", readme.split("## Install", 1)[0], ("~/.zshrc", MISE_GLOBAL_CONFIG, "last-audit.json")),
            ("README.md ## Install", readme_install, ("~/.zshrc", MISE_GLOBAL_CONFIG, "last-audit.json")),
            ("README.md ## FAQ", _extract_markdown_section(readme, "FAQ"), ("~/.zshrc", MISE_GLOBAL_CONFIG, "last-audit.json")),
            ("docs/index.html SoftwareApplication JSON-LD", " ".join(software_ld.get("featureList", [])), ("~/.zshrc", MISE_GLOBAL_CONFIG, "--since-last")),
            ("docs/index.html FAQPage JSON-LD", " ".join(e["acceptedAnswer"]["text"] for e in faq_ld["mainEntity"]), ("~/.zshrc", MISE_GLOBAL_CONFIG, "last-audit.json")),
            ("docs/index.html #faq", faq_match.group(1), ("~/.zshrc", MISE_GLOBAL_CONFIG, "last-audit.json")),
            ("docs/llms.txt ## Read-only guarantee", _extract_markdown_section(llms, "Read-only guarantee"), ("~/.zshrc", MISE_GLOBAL_CONFIG, "last-audit.json")),
            ("docs/llms.txt ## FAQ", _extract_markdown_section(llms, "FAQ"), ("~/.zshrc", MISE_GLOBAL_CONFIG, "last-audit.json")),
            ("docs/llms-full.txt ## Read-only guarantee", llms_full_ro_match.group(1), ("~/.zshrc", MISE_GLOBAL_CONFIG, "last-audit.json")),
            ("docs/llms-full.txt ## FAQ", _extract_markdown_section(llms_full, "FAQ"), ("~/.zshrc", MISE_GLOBAL_CONFIG, "last-audit.json")),
        )
        for surface_name, surface_text, required_tokens in write_disclosure_surfaces:
            for token in required_tokens:
                with self.subTest(surface=surface_name, token=token):
                    self.assertIn(token, surface_text, msg=f"{surface_name} missing write disclosure token {token!r}")

        # 5. Guard against PyPI install claims across all 4 public docs
        for label, content in (
            ("README.md", readme),
            ("docs/index.html", html),
            ("docs/llms.txt", llms),
            ("docs/llms-full.txt", llms_full),
        ):
            for forbidden in ("pip install ward", "uv tool install ward", "pypi.org/project/ward"):
                self.assertNotIn(forbidden, content, msg=f"{label} contains forbidden PyPI text: {forbidden!r}")

    def test_readme_codex_plugin_and_raycast_symlink_guidance(self) -> None:
        self.assertTrue(README_MD.is_file(), msg=f"missing README: {README_MD}")
        readme = README_MD.read_text(encoding="utf-8")
        errors = _validate_readme_codex_and_raycast(readme)
        self.assertEqual(errors, [], msg="\n".join(errors))

    def test_readme_codex_and_raycast_validator_table(self) -> None:
        valid_sample = (
            "### Claude Code plugin\n\n/plugin install ward@ward\n\n"
            "### Codex plugin\n"
            "Install the local `ward` CLI first, then use `.codex-plugin/plugin.json` "
            "(`name=ward-audit`, `skills=./skills/`, `capabilities=[\"Read\"]`; read-only, zero network calls, `[masked]` secrets) "
            "or install `skills/ward-audit` (output enters your chat; run `ward audit` in terminal for strictly offline output):\n"
            f"```sh\n{CODEX_SKILL_INSTALL_CMD}\n```\n\n"
            "### Raycast extension\n"
            "Install the ward CLI first (`brew install whereisdw/ward/ward`, the `curl` installer, or Cargo at `~/.cargo/bin/ward` — detected automatically; if you installed via `mise`, symlink `ward` to `~/.local/bin/ward` first), "
            f"then install from [Raycast Store]({RAYCAST_STORE_URL}). "
            "If the `ward` CLI is missing on first run, the extension opens a guided setup view instead of a raw `ENOENT` error, "
            "with copyable Homebrew (Apple Silicon) and Cargo (Intel Mac) install commands and a re-check action once installed.\n"
        )
        cases = (
            ("valid", valid_sample, None),
            (
                "missing_codex_section",
                valid_sample.replace("### Codex plugin", "### Other plugin"),
                "missing '### Codex plugin'",
            ),
            (
                "missing_manifest_path",
                valid_sample.replace(".codex-plugin/plugin.json", "plugin.json"),
                "missing '.codex-plugin/plugin.json'",
            ),
            (
                "missing_skill_install_cmd",
                valid_sample.replace(CODEX_SKILL_INSTALL_CMD, "echo nope"),
                "README.md ### Codex plugin missing",
            ),
            (
                "missing_chat_offline_disclosure",
                valid_sample.replace("strictly offline", "local"),
                "missing 'strictly offline'",
            ),
            (
                "missing_raycast_symlink_path",
                valid_sample.replace("~/.local/bin/ward", "/usr/local/bin/ward"),
                "missing '~/.local/bin/ward'",
            ),
            (
                "missing_raycast_mise_mention",
                valid_sample.replace("mise", "asdf"),
                "missing 'mise'",
            ),
            (
                "false_raycast_cargo_symlink",
                valid_sample.replace("via `mise`, symlink", "via mise or Cargo, symlink"),
                "falsely requires symlinking Cargo",
            ),
            (
                "missing_raycast_cargo_auto_detect_path",
                valid_sample.replace(" at `~/.cargo/bin/ward`", ""),
                "missing '~/.cargo/bin/ward'",
            ),
            (
                "missing_raycast_cargo_auto_detect_phrase",
                valid_sample.replace(" — detected automatically", ""),
                "must state ~/.cargo/bin/ward is detected automatically",
            ),
            (
                "missing_raycast_guided_setup_view",
                valid_sample.replace("guided setup view", "setup screen"),
                "missing 'guided setup view'",
            ),
            (
                "missing_raycast_enoent",
                valid_sample.replace("ENOENT", "spawn error"),
                "missing 'ENOENT'",
            ),
            (
                "missing_raycast_copyable_brew_cargo",
                valid_sample.replace(
                    "copyable Homebrew (Apple Silicon) and Cargo (Intel Mac)",
                    "install",
                ),
                "missing copyable Homebrew and Cargo",
            ),
            (
                "false_raycast_copyable_curl",
                valid_sample.replace(
                    "Homebrew (Apple Silicon) and Cargo (Intel Mac)",
                    "Homebrew and curl",
                ),
                "falsely claims copyable curl",
            ),
            (
                "missing_raycast_recheck",
                valid_sample.replace("re-check", "retry"),
                "missing 're-check'",
            ),
        )
        for label, sample, expected_err in cases:
            with self.subTest(case=label):
                errs = _validate_readme_codex_and_raycast(sample)
                if expected_err is None:
                    self.assertEqual(errs, [], msg=f"unexpected errors: {errs}")
                else:
                    self.assertTrue(
                        any(expected_err in err for err in errs),
                        msg=f"expected error containing {expected_err!r}, got {errs}",
                    )

    def test_readme_and_landing_runtime_claims_match_measured_412_session_sample(self) -> None:
        for path in (README_MD, LANDING_HTML):
            self.assertTrue(path.is_file(), msg=f"missing file: {path}")

        readme = README_MD.read_text(encoding="utf-8")
        html = LANDING_HTML.read_text(encoding="utf-8")

        self.assertNotIn(
            "counts, in seconds",
            readme.lower(),
            msg="README.md must not make an unqualified 'counts, in seconds' claim",
        )
        self.assertRegex(
            readme.lower(),
            r"typical local history[^)\n]*in seconds",
            msg="README.md must qualify 'in seconds' to typical local history",
        )
        self.assertRegex(
            readme.lower(),
            r"multi-hundred-session logs[^)\n]*~10[–-]20s",
            msg="README.md must state ~10-20s for large multi-hundred-session logs",
        )
        self.assertNotIn(
            "· 2.1s",
            readme,
            msg="README.md must not show exaggerated 2.1s runtime for 412 sessions",
        )
        self.assertIn(
            "412 sessions · 18,204 agent actions (Claude Code 15,911 · Codex 2,293) · 19.9s",
            readme,
            msg="README.md 412-session sample output must reflect measured 19.9s runtime",
        )

        # Cross-surface consistency: docs/index.html sample also uses 19.9s (not 2.1s) for 412 sessions
        self.assertNotIn("· 2.1s", html, msg="docs/index.html must not show exaggerated 2.1s runtime")
        self.assertIn(
            "412 sessions · 18,204 agent actions · 19.9s",
            html,
            msg="docs/index.html 412-session sample must match README.md measured 19.9s runtime",
        )


    def test_landing_sample_matches_cli_secret_file_label_and_four_masked_examples(self) -> None:
        self.assertTrue(LANDING_HTML.is_file(), msg=f"missing file: {LANDING_HTML}")
        html = LANDING_HTML.read_text(encoding="utf-8")
        sample_match = re.search(
            r'<div\b[^>]*\bid="hero-sample"[^>]*>.*?<pre>(.*?)</pre>',
            html,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(sample_match, msg="docs/index.html missing #hero-sample <pre>")
        assert sample_match is not None
        sample_text = re.sub(r"<[^>]+>", "", sample_match.group(1))
        self.assertIn("agent actions that read or wrote a secret file", sample_text)
        self.assertNotIn("agent actions that named a secret file", sample_text)
        latest_marker = "live-looking secrets sent to the model — latest 4:"
        self.assertIn(latest_marker, sample_text)
        example_lines = [line for line in sample_text.split(latest_marker, 1)[1].splitlines() if line.strip()]
        self.assertEqual(len(example_lines), 4, msg=f"expected 4 masked examples under latest 4:, got {example_lines!r}")
        for line in example_lines:
            self.assertIn("[masked]", line)

    def test_readme_sample_matches_cli_secret_file_label(self) -> None:
        self.assertTrue(README_MD.is_file(), msg=f"missing file: {README_MD}")
        readme = README_MD.read_text(encoding="utf-8")
        self.assertIn("agent actions that read or wrote a secret file", readme)
        self.assertIn("agent actions that read or wrote a **secret file**", readme)
        self.assertNotIn("named a secret file", readme)
        self.assertNotIn("named a **secret file**", readme)


if __name__ == "__main__":
    unittest.main(verbosity=2)
