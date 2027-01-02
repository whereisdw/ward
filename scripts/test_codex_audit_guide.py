#!/usr/bin/env python3
"""Offline regression gate for docs/codex-audit/index.html.

Verifies that the OpenAI Codex CLI Session Log Audit SEO guide stays aligned with
ward's 4 install paths (curl, Homebrew, mise via aqua-registry v4.611.0+, Cargo),
7-day default scan window with --days 30 hint, and truthful local write disclosures
(~/.zshrc, ~/.config/mise/config.toml, ~/.local/state/ward/last-audit.json).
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

from test_codex_plugin_manifest import _read_cargo_version
from test_default_window_docs import _find_line_violations
from test_truthful_write_claims import FORBIDDEN_WRITE_PATTERNS, _plain_text

ROOT = SCRIPTS_DIR.parent
CODEX_GUIDE = ROOT / "docs" / "codex-audit" / "index.html"
README_MD = ROOT / "README.md"

ONE_LINE_INSTALL = "curl -fsSL https://github.com/whereisdw/ward/releases/latest/download/install.sh | sh"
BREW_INSTALL = "brew install whereisdw/ward/ward"
MISE_INSTALL = "mise use -g aqua:whereisdw/ward"
CARGO_GIT_INSTALL = "cargo install --git https://github.com/whereisdw/ward"
SCHEME = "https" + "://"
RAYCAST_STORE_URL = f"{SCHEME}raycast.com/dawon_lee/ward-audit"
CODEX_SKILL_INSTALL_TIMEOUT_SECS = 60


def _init_isolated_skill_fixture_repo(fixture_dir: pathlib.Path) -> str:
    """Create a minimal 1-commit git repo with only skills/ward-audit and return its file:// URI."""
    import os
    import shutil
    import subprocess

    skill_src = ROOT / "skills" / "ward-audit"
    skill_dst = fixture_dir / "skills" / "ward-audit"
    skill_dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(skill_src, skill_dst)
    git_env = dict(os.environ)
    git_env["GIT_CONFIG_GLOBAL"] = "/dev/null"
    subprocess.run(
        ["git", "init", "-q", str(fixture_dir)],
        env=git_env,
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    subprocess.run(
        ["git", "-C", str(fixture_dir), "add", "skills/ward-audit"],
        env=git_env,
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    subprocess.run(
        [
            "git",
            "-C",
            str(fixture_dir),
            "-c",
            "user.name=ward-test",
            "-c",
            "user.email=ward-test@example.invalid",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "-q",
            "-m",
            "fixture",
        ],
        env=git_env,
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    return fixture_dir.resolve().as_uri()


def _section_html(html: str, section_id: str) -> str:
    m = re.search(
        rf'<section\b[^>]*\bid="{re.escape(section_id)}"[^>]*>(.*?)</section>',
        html,
        flags=re.DOTALL,
    )
    if m is None:
        raise AssertionError(f"missing <section id={section_id!r}> in {CODEX_GUIDE.relative_to(ROOT)}")
    return m.group(1)


def validate_codex_guide_skill_safety(para_plain: str, *, cargo_version: str) -> None:
    """Verify Codex plugin paragraph reflects 9f9d350 skill install safety guarantees."""
    lower = para_plain.lower()
    tag = f"v{cargo_version}"
    pinned_cargo = f"{CARGO_GIT_INSTALL} --tag {tag} --locked"
    for required in (
        "does not auto-install",
        "explicit user confirmation",
        "avoids mutable latest curl | sh",
        "sha-256",
        f"{tag}-pinned",
        "release archive",
        pinned_cargo.lower(),
        "the scan stays local",
    ):
        if required not in lower:
            raise AssertionError(f"Codex plugin paragraph missing safety guarantee: {required!r}")
    for forbidden in ("releases/latest", "install.sh"):
        if forbidden in lower:
            raise AssertionError(f"Codex plugin paragraph must not reference {forbidden!r}")
    if re.search(r"\ball\s+install\s+paths\b[^.;:\n]*\bpinned\b", para_plain, re.IGNORECASE):
        raise AssertionError("Codex plugin paragraph must not claim all install paths are pinned")
    if lower.index("does not auto-install") > lower.index("the scan stays local"):
        raise AssertionError(
            "Codex plugin safety sentence must appear before 'The scan stays local' so the trailing colon introduces the skill copy box"
        )
    if not re.search(
        rf"{re.escape(pinned_cargo)}\s+build\.\s+The\s+scan\s+stays\s+local",
        para_plain,
    ):
        raise AssertionError(
            "Codex plugin safety sentence must end with a period before 'The scan stays local'"
        )
    last_sentence = re.split(r"\.\s+", para_plain.strip())[-1]
    if re.search(r"(?:cargo\s+install\b|release\s+archive|formula|build)\b[^\n]*:\s*$", last_sentence, re.IGNORECASE):
        raise AssertionError(
            "Codex plugin paragraph must not end with a colon after an install/build method before the git clone skill-copy box"
        )


class CodexAuditGuideTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = re.sub(r'<span class="flag">([^<]*)</span>', r"\1", CODEX_GUIDE.read_text(encoding="utf-8"))
        cls.plain = _plain_text(CODEX_GUIDE)
        cls.readme = README_MD.read_text(encoding="utf-8")

    def test_four_install_paths_and_mise_details(self) -> None:
        section = _section_html(self.html, "install-and-daily")
        for token in (
            ONE_LINE_INSTALL,
            BREW_INSTALL,
            MISE_INSTALL,
            CARGO_GIT_INSTALL,
            f'href="{RAYCAST_STORE_URL}"',
            "Raycast Store",
            "1-click install",
            "Audit AI Agents",
            'href="../raycast-ai-agent-audit/"',
            "mise 2026.12.18",
            "aqua-registry v4.611.0",
            "Apple Silicon macOS",
            "~/.config/mise/config.toml",
            "Intel Mac",
            "Linux",
        ):
            with self.subTest(token=token):
                self.assertIn(token, section)

        # Heading should reflect mise alongside Apple Silicon, Homebrew, Intel Mac, Linux
        h2_match = re.search(r"<h2>(.*?)</h2>", section, flags=re.DOTALL)
        self.assertIsNotNone(h2_match, msg="missing <h2> in #install-and-daily")
        assert h2_match is not None
        for heading_token in ("Apple Silicon", "Homebrew", "mise", "Intel Mac", "Linux"):
            with self.subTest(heading_token=heading_token):
                self.assertIn(heading_token, h2_match.group(1))

        # Align with README.md mise command
        self.assertIn(MISE_INSTALL, self.readme)

    def test_seven_day_default_and_days_30_hint(self) -> None:
        log_paths = _section_html(self.html, "log-paths")
        install_daily = _section_html(self.html, "install-and-daily")

        for token in ("7-day default", "--days 30"):
            with self.subTest(section="log-paths", token=token):
                self.assertIn(token, log_paths)

        for token in (
            "7-day default",
            "last 7 days by default",
            "ward audit --days 30",
            "--days 7",
            "ward audit --since-last",
        ):
            with self.subTest(section="install-and-daily", token=token):
                self.assertIn(token, install_daily)

        # Must not contain stale 30-day default claims or redundant --days 7 comments
        violations: list[str] = []
        for lineno, line in enumerate(self.html.splitlines(), 1):
            for label in _find_line_violations(line):
                violations.append(f"docs/codex-audit/index.html:{lineno} ({label}): {line.strip()}")
        self.assertEqual(violations, [], msg="Default window doc violations:\n" + "\n".join(violations))

    def test_truthful_local_write_disclosures(self) -> None:
        for pattern, reason in FORBIDDEN_WRITE_PATTERNS:
            with self.subTest(reason=reason):
                m = pattern.search(self.plain)
                if m is not None:
                    self.fail(
                        f"all-0010 violation in {CODEX_GUIDE.relative_to(ROOT)}: "
                        f"{reason} (matched {m.group(0)!r})"
                    )

        log_paths = _section_html(self.html, "log-paths")
        note_match = re.search(r'<p\s+class="note">(.*?)</p>', log_paths, flags=re.DOTALL)
        self.assertIsNotNone(note_match, msg="missing .note read-only guarantee in #log-paths")
        assert note_match is not None
        note_html = note_match.group(1)

        for token in (
            "zero network calls",
            "zero telemetry",
            "~/.zshrc",
            "~/.config/mise/config.toml",
            "mise use -g",
            "~/.local/state/ward/last-audit.json",
            "ward audit --since-last",
        ):
            with self.subTest(disclosed_write=token):
                self.assertIn(token, note_html)

    def test_meta_and_json_ld_reflect_mise_and_seven_day_default(self) -> None:
        meta_desc = re.search(r'<meta\s+name="description"\s+content="([^"]+)"', self.html)
        self.assertIsNotNone(meta_desc, msg="missing meta description")
        assert meta_desc is not None
        for token in ("mise", "7-day default"):
            with self.subTest(surface="meta-description", token=token):
                self.assertIn(token, meta_desc.group(1))

        blocks = re.findall(
            r'<script\s+type=["\']application/ld\+json["\']\s*>(.*?)</script>',
            self.html,
            flags=re.DOTALL | re.IGNORECASE,
        )
        parsed = [json.loads(b) for b in blocks]
        articles = [d for d in parsed if isinstance(d, dict) and d.get("@type") == "TechArticle"]
        self.assertEqual(len(articles), 1, msg="expected 1 TechArticle JSON-LD block")
        article_desc = articles[0].get("description", "")
        for token in ("mise", "7-day default"):
            with self.subTest(surface="json-ld-description", token=token):
                self.assertIn(token, article_desc)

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
                "~/.codex/sessions/**/*.jsonl",
                "~/.codex/rules/default.rules",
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


    def test_codex_plugin_manifest_guidance_in_install_section(self) -> None:
        manifest_path = ROOT / ".codex-plugin" / "plugin.json"
        self.assertTrue(manifest_path.is_file(), msg=f"missing {manifest_path}")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(manifest.get("name"), "ward-audit")
        self.assertEqual(manifest.get("skills"), "./skills/")
        self.assertEqual(manifest.get("interface", {}).get("capabilities"), ["Read"])

        section = _section_html(self.html, "install-and-daily")
        section_plain = re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", "", section))).strip()
        for token in (
            ".codex-plugin/plugin.json",
            "ward-audit",
            "./skills/",
            'capabilities: ["Read"]',
            "after installing the local ward CLI",
            "read-only",
            "zero network calls",
            "zero telemetry",
            "[masked]",
            "Codex conversation",
            "strictly offline",
            "directly in your terminal",
        ):
            with self.subTest(token=token):
                self.assertIn(token, section_plain)

        codex_para_match = re.search(
            r"<p><strong>Codex plugin manifest.*?</strong>(.*?)</p>",
            section,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(codex_para_match, msg="missing Codex plugin manifest paragraph in #install-and-daily")
        assert codex_para_match is not None
        codex_para_plain = re.sub(
            r"\s+",
            " ",
            html_lib.unescape(re.sub(r"<[^>]+>", "", codex_para_match.group(0))),
        ).strip()
        for forbidden in (
            "Write",
            "ward Pro",
            "no writes",
            "zero writes",
            "cargo install ward-audit",
            "whereisdw/homebrew-tap",
            "sk-ant-",
            "AKIA",
            "ghp_",
            "load the repository root manifest",
        ):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden.lower(), codex_para_plain.lower())

        validate_codex_guide_skill_safety(codex_para_plain, cargo_version=_read_cargo_version())

        # Must provide a copyable, runnable Codex skill install command box right after the paragraph.
        after_para = section[codex_para_match.end() :]
        box_match = re.match(
            r'\s*<div\s+class="cmd-box"><pre><code>(.*?)</code></pre>'
            r'<button\s+type="button"\s+class="copy-btn"\s+data-copy-pre\b[^>]*>Copy</button></div>',
            after_para,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(box_match, msg="expected a .cmd-box install command right after Codex plugin paragraph")
        assert box_match is not None
        cmd = html_lib.unescape(re.sub(r"<[^>]+>", "", box_match.group(1))).strip()
        repo_url = "https://github.com/whereisdw/ward"
        for cmd_token in (
            f"git clone --depth 1 {repo_url}",
            "skills/ward-audit",
            "${CODEX_HOME:-$HOME/.codex}/skills/",
        ):
            with self.subTest(cmd_token=cmd_token):
                self.assertIn(cmd_token, cmd)

        # Verify shell syntax and offline execution (first install + idempotent reinstall) against an isolated 1-commit fixture repo.
        import os
        import subprocess
        import tempfile

        syntax = subprocess.run(["zsh", "-f", "-n", "-c", cmd], capture_output=True, text=True, timeout=30)
        self.assertEqual(syntax.returncode, 0, msg=f"zsh -f -n failed: {syntax.stderr!r}")

        with tempfile.TemporaryDirectory(prefix="ward-codex-skill-install-") as td:
            fixture_uri = _init_isolated_skill_fixture_repo(pathlib.Path(td) / "fixture-repo")
            local_cmd = cmd.replace(repo_url, fixture_uri)
            env = dict(os.environ)
            env["CODEX_HOME"] = str(pathlib.Path(td) / "codex-home")
            for attempt in (1, 2):
                with self.subTest(install_attempt=attempt):
                    run = subprocess.run(
                        ["sh", "-c", local_cmd],
                        env=env,
                        capture_output=True,
                        text=True,
                        timeout=CODEX_SKILL_INSTALL_TIMEOUT_SECS,
                    )
                    self.assertEqual(run.returncode, 0, msg=f"stderr={run.stderr!r}")
                    installed_skill = pathlib.Path(env["CODEX_HOME"]) / "skills" / "ward-audit" / "SKILL.md"
                    self.assertTrue(installed_skill.is_file(), msg=f"missing {installed_skill}")
                    nested = pathlib.Path(env["CODEX_HOME"]) / "skills" / "ward-audit" / "ward-audit"
                    self.assertFalse(nested.exists(), msg=f"reinstall nested directory: {nested}")

    def test_codex_guide_skill_safety_validator_table(self) -> None:
        ver = _read_cargo_version()
        tag = f"v{ver}"
        pinned_cargo = f"{CARGO_GIT_INSTALL} --tag {tag} --locked"
        safety_sentence = (
            "If ward is missing, the skill does not auto-install it — it requires explicit user confirmation first "
            "and avoids mutable latest curl | sh pipes in favor of Homebrew (SHA-256 verified formula), "
            f"a {tag}-pinned SHA-256 verified release archive, or a pinned {pinned_cargo} build."
        )
        scan_sentence = (
            "The scan stays local with zero network calls, zero telemetry, and [masked] secret output; "
            "for strictly offline output, run ward audit directly in your terminal:"
        )
        valid = f"{safety_sentence} {scan_sentence}"
        cases: tuple[tuple[str, str, bool], ...] = (
            ("valid_9f9d350_safety", valid, True),
            ("missing_no_auto_install", valid.replace("does not auto-install", "installs"), False),
            ("missing_user_confirmation", valid.replace("explicit user confirmation", "approval"), False),
            ("missing_mutable_latest_avoidance", valid.replace("avoids mutable latest curl | sh", "uses curl"), False),
            ("stale_version_pin", valid.replace(tag, "v0.0.1"), False),
            ("missing_sha256", valid.replace("SHA-256", "checksum"), False),
            ("missing_git_flag_and_url", valid.replace(pinned_cargo, f"cargo install --tag {tag} --locked"), False),
            ("missing_git_url_only", valid.replace(pinned_cargo, f"cargo install --git --tag {tag} --locked"), False),
            (
                "wrong_git_repo_url",
                valid.replace(pinned_cargo, pinned_cargo.replace("whereisdw", "other")),
                False,
            ),
            ("missing_tag_flag", valid.replace(pinned_cargo, f"{CARGO_GIT_INSTALL} --locked"), False),
            ("missing_locked_flag", valid.replace(pinned_cargo, f"{CARGO_GIT_INSTALL} --tag {tag}"), False),
            ("forbidden_releases_latest_url", valid + " releases/latest/download/install.sh", False),
            ("false_all_paths_pinned", f"All install paths are pinned to {tag}. " + valid, False),
            (
                "safety_sentence_after_scan_ending_with_colon",
                f"{scan_sentence[:-1]}. {safety_sentence[:-1]}:",
                False,
            ),
            (
                "safety_sentence_after_scan_ending_with_period",
                f"{scan_sentence[:-1]}. {safety_sentence}",
                False,
            ),
            (
                "safety_sentence_colon_before_scan",
                f"{safety_sentence[:-1]}: {scan_sentence}",
                False,
            ),
            (
                "paragraph_ends_with_cargo_install_colon",
                f"{valid[:-1]}. Run {pinned_cargo}:",
                False,
            ),
            (
                "paragraph_ends_with_release_archive_colon",
                f"{valid[:-1]}. Or use the release archive:",
                False,
            ),
            (
                "paragraph_ends_with_formula_colon",
                f"{valid[:-1]}. Or use the SHA-256 verified formula:",
                False,
            ),
        )
        for label, sample, should_pass in cases:
            with self.subTest(case=label):
                if should_pass:
                    validate_codex_guide_skill_safety(sample, cargo_version=ver)
                else:
                    with self.assertRaises(AssertionError):
                        validate_codex_guide_skill_safety(sample, cargo_version=ver)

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


    def test_codex_skill_install_uses_isolated_fixture_repo_without_full_root_clone(self) -> None:
        import inspect
        import subprocess
        import tempfile
        import urllib.parse

        src = inspect.getsource(self.test_codex_plugin_manifest_guidance_in_install_section)
        self.assertNotIn(
            "cmd.replace(repo_url, str(ROOT))",
            src,
            msg="test_codex_plugin_manifest_guidance_in_install_section must not clone full ROOT repo",
        )
        self.assertNotIn(
            "timeout=5",
            src,
            msg="test_codex_plugin_manifest_guidance_in_install_section must not use 5s zsh timeout",
        )
        self.assertIn(
            "timeout=30",
            src,
            msg="test_codex_plugin_manifest_guidance_in_install_section must use 30s zsh timeout",
        )
        self.assertNotIn(
            "timeout=15",
            src,
            msg="test_codex_plugin_manifest_guidance_in_install_section must not use 15s timeout",
        )
        self.assertIn(
            "CODEX_SKILL_INSTALL_TIMEOUT_SECS",
            src,
            msg="test_codex_plugin_manifest_guidance_in_install_section must use CODEX_SKILL_INSTALL_TIMEOUT_SECS",
        )
        self.assertGreaterEqual(
            globals().get("CODEX_SKILL_INSTALL_TIMEOUT_SECS", 0),
            60,
            msg="CODEX_SKILL_INSTALL_TIMEOUT_SECS must be >= 60",
        )
        init_helper = globals().get("_init_isolated_skill_fixture_repo")
        self.assertIsNotNone(init_helper, msg="missing _init_isolated_skill_fixture_repo helper")
        assert callable(init_helper)
        self.assertIn(
            "GIT_CONFIG_GLOBAL",
            inspect.getsource(init_helper),
            msg="_init_isolated_skill_fixture_repo must isolate GIT_CONFIG_GLOBAL",
        )
        with tempfile.TemporaryDirectory(prefix="ward-codex-fixture-check-") as td:
            fixture_dir = pathlib.Path(td) / "fixture-repo"
            uri = init_helper(fixture_dir)
            self.assertTrue(uri.startswith("file://"), msg=f"expected file:// URI, got {uri!r}")
            repo_path = pathlib.Path(urllib.parse.unquote(urllib.parse.urlparse(uri).path))
            self.assertEqual(repo_path.resolve(), fixture_dir.resolve())
            count = subprocess.run(
                ["git", "-C", str(fixture_dir), "rev-list", "--count", "HEAD"],
                capture_output=True,
                text=True,
                check=True,
                timeout=30,
            )
            self.assertEqual(count.stdout.strip(), "1", msg="fixture repo must have exactly 1 commit")
            tracked = subprocess.run(
                ["git", "-C", str(fixture_dir), "ls-files"],
                capture_output=True,
                text=True,
                check=True,
                timeout=30,
            )
            files = [ln for ln in tracked.stdout.splitlines() if ln.strip()]
            self.assertTrue(files, msg="fixture repo must track skills/ward-audit files")
            self.assertIn("skills/ward-audit/SKILL.md", files)
            for rel in files:
                self.assertTrue(
                    rel.startswith("skills/ward-audit/"),
                    msg=f"fixture repo must contain only skills/ward-audit, found {rel!r}",
                )


    def test_v0_1_75_lidnight_tip_opt_out_and_auto_hide(self) -> None:
        main_rs = (ROOT / "src" / "main.rs").read_text(encoding="utf-8")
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
                self.assertIn(rust_symbol, main_rs)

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
