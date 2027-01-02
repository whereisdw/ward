#!/usr/bin/env python3
"""Verify docs/homebrew-cli-json-audit/index.html matches ward's actual --json schema and install/scan docs."""

from __future__ import annotations

import html
import json
import pathlib
import re
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
GUIDE_PATH = REPO_ROOT / "docs" / "homebrew-cli-json-audit" / "index.html"
MAIN_RS_PATH = REPO_ROOT / "src" / "main.rs"
CARGO_TOML_PATH = REPO_ROOT / "Cargo.toml"


def extract_cargo_version() -> str:
    text = CARGO_TOML_PATH.read_text(encoding="utf-8")
    match = re.search(r'^version\s*=\s*"([^"]+)"', text, re.MULTILINE)
    if not match:
        raise AssertionError("Could not find package version in Cargo.toml")
    return match.group(1)


def _extract_braced_body(text: str, open_brace_idx: int) -> str:
    depth = 0
    in_str = False
    escape = False
    for idx in range(open_brace_idx, len(text)):
        ch = text[idx]
        if in_str:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[open_brace_idx + 1 : idx]
    raise AssertionError("Unbalanced braces in Rust source")


def extract_main_rs_json_schema(src: str | None = None) -> dict[str, set[str]]:
    if src is None:
        src = MAIN_RS_PATH.read_text(encoding="utf-8")

    # Extract Kind::key mappings -> counts keys
    kind_block = re.search(
        r"fn\s+key\s*\([^)]*\)\s*->\s*&'static\s+str\s*\{(.*?)\n\s*\}",
        src,
        re.DOTALL,
    )
    if not kind_block:
        raise AssertionError("Could not locate Kind::key in src/main.rs")
    counts_keys = set(re.findall(r'=>\s*"([a-z0-9_]+)"', kind_block.group(1)))

    # Extract audit --json serde_json::json!({ ... }) payload from build_audit_json() or inline let [mut] out =
    build_fn = re.search(
        r"fn\s+build_audit_json\s*\([^)]*\)\s*->\s*[^{]+\{",
        src,
        re.DOTALL,
    )
    if build_fn:
        fn_body = _extract_braced_body(src, build_fn.end() - 1)
        macro_head = re.search(r"serde_json::json!\(\s*\{", fn_body, re.DOTALL)
        macro_body = _extract_braced_body(fn_body, macro_head.end() - 1) if macro_head else None
    else:
        macro_head = re.search(
            r"let\s+(?:mut\s+)?out\s*=\s*serde_json::json!\(\s*\{",
            src,
            re.DOTALL,
        )
        macro_body = _extract_braced_body(src, macro_head.end() - 1) if macro_head else None
    if macro_body is None:
        raise AssertionError(
            "Could not locate audit `serde_json::json!({...})` in `build_audit_json` or `let [mut] out = ...` in src/main.rs"
        )

    actions_match = re.search(r'"actions"\s*:\s*\{(.*?)\}', macro_body, re.DOTALL)
    if not actions_match:
        raise AssertionError("Could not locate `actions` object in serde_json::json! payload")
    actions_keys = set(re.findall(r'"([a-z0-9_]+)"\s*:', actions_match.group(1)))

    # Strip nested actions block before extracting top-level keys
    top_body = macro_body[: actions_match.start()] + macro_body[actions_match.end() :]
    top_keys = set(re.findall(r'"([a-z0-9_]+)"\s*:', top_body)) | {"actions"}

    # Extract add_since_last_json_fields keys
    since_last_fn = re.search(
        r"fn\s+add_since_last_json_fields\s*\(.*?\n\}",
        src,
        re.DOTALL,
    )
    if not since_last_fn:
        raise AssertionError("Could not locate add_since_last_json_fields in src/main.rs")
    since_last_keys = set(
        re.findall(r'obj\.insert\(\s*"([a-z0-9_]+)"\.into\(\)', since_last_fn.group(0))
    )

    return {
        "top_keys": top_keys,
        "actions_keys": actions_keys,
        "counts_keys": counts_keys,
        "since_last_keys": since_last_keys,
    }


def extract_json_examples(doc_html: str) -> list[dict]:
    blocks = re.findall(
        r'<pre><code\s+class="language-json">(.*?)</code></pre>',
        doc_html,
        re.DOTALL,
    )
    parsed: list[dict] = []
    for raw in blocks:
        text = html.unescape(raw).strip()
        obj = json.loads(text)
        if not isinstance(obj, dict):
            raise AssertionError(f"Expected JSON object in code block, got {type(obj).__name__}")
        parsed.append(obj)
    return parsed


class HomebrewJsonGuideTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = GUIDE_PATH.read_text(encoding="utf-8")
        cls.schema = extract_main_rs_json_schema()
        cls.version = extract_cargo_version()
        cls.json_examples = extract_json_examples(cls.html)

    def test_base_json_example_matches_src_main_rs_schema(self) -> None:
        base_examples = [ex for ex in self.json_examples if "since_last" not in ex]
        self.assertEqual(
            len(base_examples),
            1,
            "Expected exactly one base `ward audit --json` JSON example block",
        )
        ex = base_examples[0]
        self.assertEqual(set(ex.keys()), self.schema["top_keys"])
        self.assertEqual(ex["version"], self.version)
        self.assertIsInstance(ex["days"], int)
        self.assertIsInstance(ex["sessions"], int)
        self.assertIsInstance(ex["hosts"], int)
        self.assertIsInstance(ex["rules_findings"], int)
        self.assertIsInstance(ex["skipped_lines"], int)

        self.assertIsInstance(ex["actions"], dict)
        self.assertEqual(set(ex["actions"].keys()), self.schema["actions_keys"])
        for val in ex["actions"].values():
            self.assertIsInstance(val, int)

        self.assertIsInstance(ex["counts"], dict)
        self.assertEqual(set(ex["counts"].keys()), self.schema["counts_keys"])
        self.assertNotIn("rules_findings", ex["counts"])
        for val in ex["counts"].values():
            self.assertIsInstance(val, int)

    def test_since_last_json_example_matches_src_main_rs_schema(self) -> None:
        since_last_examples = [ex for ex in self.json_examples if "since_last" in ex]
        self.assertEqual(
            len(since_last_examples),
            1,
            "Expected exactly one `ward audit --since-last --json` JSON example block",
        )
        ex = since_last_examples[0]
        expected_keys = self.schema["top_keys"] | self.schema["since_last_keys"]
        self.assertEqual(set(ex.keys()), expected_keys)
        self.assertEqual(ex["version"], self.version)
        self.assertIs(ex["since_last"], True)
        self.assertIsInstance(ex["checkpoint_saved"], bool)
        self.assertEqual(ex["new_risks"], sum(ex["counts"].values()))

    def test_all_schema_fields_are_documented_in_guide(self) -> None:
        all_fields = (
            self.schema["top_keys"]
            | self.schema["actions_keys"]
            | self.schema["counts_keys"]
            | self.schema["since_last_keys"]
        )
        for field in sorted(all_fields):
            self.assertIn(
                f"<code>{field}</code>",
                self.html,
                f"Missing field documentation for `{field}` in guide",
            )
        # Ensure rules_findings is explicitly described as separate from the 4 counts
        self.assertIn("rules_findings", self.html)
        self.assertRegex(
            self.html,
            r"rules_findings.*separate",
            "Guide must clarify that rules_findings is separate from the 4 executed agent action counts",
        )

    def test_mise_install_instructions_present(self) -> None:
        self.assertIn("mise use -g aqua:whereisdw/ward", self.html)
        self.assertIn("mise 2026.12.18+", self.html)
        self.assertIn("Apple Silicon", self.html)

    def test_settings_local_json_scan_scope_present(self) -> None:
        self.assertIn(".claude/settings.local.json", self.html)
        self.assertIn("~/.codex/rules/default.rules", self.html)
        self.assertRegex(
            self.html,
            r"working directories.*session window|active session working directories",
            "Guide should explain that .claude/settings.local.json is scanned for active session working directories",
        )

    def test_faq_page_json_ld_and_visible_faq_section(self) -> None:
        scripts = re.findall(
            r'<script\s+type="application/ld\+json">\s*(.*?)\s*</script>',
            self.html,
            re.DOTALL,
        )
        faq_blocks = [
            data for s in scripts if (data := json.loads(s)).get("@type") == "FAQPage"
        ]
        self.assertEqual(len(faq_blocks), 1, "Expected exactly 1 FAQPage JSON-LD block")
        faq_ld = faq_blocks[0]
        self.assertEqual(faq_ld.get("@context"), "https://schema.org")
        entities = faq_ld.get("mainEntity", [])
        self.assertGreaterEqual(len(entities), 3, "FAQPage must have at least 3 Q&As")

        faq_pos = self.html.find('<section id="faq">')
        footer_pos = self.html.find("<footer>")
        self.assertNotEqual(faq_pos, -1, 'Missing <section id="faq">')
        self.assertLess(faq_pos, footer_pos, "#faq section must appear before <footer>")

        match = re.search(r'<section\s+id="faq">(.*?)</section>', self.html, re.DOTALL)
        self.assertIsNotNone(match, 'Could not extract <section id="faq">')
        faq_plain = re.sub(
            r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", match.group(1)))
        ).strip()

        for item in entities:
            self.assertEqual(item.get("@type"), "Question")
            q = item.get("name", "").strip()
            ans = item.get("acceptedAnswer", {})
            self.assertEqual(ans.get("@type"), "Answer")
            a = ans.get("text", "").strip()
            self.assertTrue(q and a)
            self.assertIn(q, faq_plain, f"FAQPage question missing from #faq: {q!r}")
            self.assertIn(a, faq_plain, f"FAQPage answer missing from #faq: {a!r}")

        for token in (
            "last 7 days",
            "--days 30",
            "[masked]",
            "zero network calls",
            "zero telemetry",
            "brew install whereisdw/ward/ward",
            "ward audit --json",
            "rules_findings",
            "Apart from installing the ward binary itself",
            "~/.zshrc (or your shell profile)",
            "or your shell profile",
            "~/.config/mise/config.toml",
            "~/.local/state/ward/last-audit.json",
        ):
            self.assertIn(token, faq_plain, f"#faq missing required token {token!r}")

        faq_lower = faq_plain.lower()
        for forbidden in (
            "ward pro",
            "cargo install ward-audit",
            "whereisdw/homebrew-tap",
            "zero writes",
            "no writes",
            "pip install",
            "azure",
        ):
            self.assertNotIn(forbidden, faq_lower, f"#faq contains forbidden {forbidden!r}")

    def test_lidnight_pro_l2_note_and_ward_pro_guard(self) -> None:
        raw_html = GUIDE_PATH.read_text(encoding="utf-8")
        self.assertIsNone(
            re.search(r"\bward[\s-]+pro\b", raw_html, flags=re.IGNORECASE),
            msg="forbidden unreleased 'ward Pro' wording present (ward-0088)",
        )
        article_match = re.search(
            r"<article\b[^>]*>(.*?)</article>", raw_html, flags=re.DOTALL | re.IGNORECASE
        )
        self.assertIsNotNone(article_match, msg="missing <article> element")
        assert article_match is not None
        article_html = article_match.group(1)

        faq_match = re.search(
            r'<section\b[^>]*\bid=["\']faq["\']', article_html, flags=re.IGNORECASE
        )
        self.assertIsNotNone(faq_match, msg="missing #faq section inside <article>")
        assert faq_match is not None
        before_faq = article_html[: faq_match.start()]

        lidnight_url = "https" + "://lidnight.app/en/buy/?from=ward-audit"
        anchor_re = re.compile(
            rf'<a\s+href="{re.escape(lidnight_url)}"[^>]*>Lidnight Pro</a>'
        )
        matching_paragraphs = [
            p
            for p in re.findall(r"<p\b[^>]*>.*?</p>", before_faq, flags=re.DOTALL | re.IGNORECASE)
            if anchor_re.search(p)
        ]
        self.assertEqual(
            len(matching_paragraphs),
            1,
            msg="expected 1 <p> with Lidnight Pro L2 link inside <article> before #faq",
        )
        note_html = matching_paragraphs[0]
        note_plain = re.sub(
            r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", note_html))
        ).strip()
        for token in (
            "free (MIT)",
            "separate Mac app",
            "one-time purchase",
            "lid closed",
        ):
            with self.subTest(l2_token=token):
                self.assertIn(token.lower(), note_plain.lower())
        self.assertIn(
            'ward audit <span class="flag">--since-last</span>',
            note_html,
            msg="--since-last inside Lidnight Pro note must use <span class=\"flag\">",
        )

    def test_homebrew_install_raycast_store_requires_local_ward_cli_first(self) -> None:
        sec_match = re.search(
            r'<section\b[^>]*\bid="homebrew-install"[^>]*>(.*?)</section>',
            self.html,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(sec_match, msg='missing <section id="homebrew-install">')
        assert sec_match is not None
        section = sec_match.group(1)

        cargo_cmd = "cargo install --git https://github.com/whereisdw/ward"
        store_url = "https" + "://raycast.com/dawon_lee/ward-audit"
        store_href = f'href="{store_url}"'
        guide_href = 'href="../raycast-ai-agent-audit/"'
        prereq = "after installing the local ward CLI"
        note_marker = '<p class="note">'

        self.assertIn(cargo_cmd, section, msg="#homebrew-install missing cargo install command")
        self.assertIn(store_href, section, msg="#homebrew-install missing official Raycast Store link")
        self.assertIn(note_marker, section, msg="#homebrew-install missing .note disclosure")
        self.assertLess(
            section.index(cargo_cmd),
            section.index(store_href),
            msg="Raycast Store link must appear right below cargo install --git in #homebrew-install",
        )
        self.assertLess(
            section.index(store_href),
            section.index(note_marker),
            msg="Raycast Store link must appear before the .note disclosure in #homebrew-install",
        )

        paragraphs = re.findall(r"<p\b[^>]*>.*?</p>", section, flags=re.DOTALL | re.IGNORECASE)
        raycast_ps = [p for p in paragraphs if store_href in p]
        self.assertEqual(len(raycast_ps), 1, msg="expected 1 Raycast Store paragraph in #homebrew-install")
        raycast_p = raycast_ps[0]
        self.assertIn(
            prereq,
            raycast_p,
            msg=f"Raycast Store paragraph must contain {prereq!r}",
        )
        self.assertIn(
            guide_href,
            raycast_p,
            msg="Raycast Store paragraph must link to ../raycast-ai-agent-audit/",
        )
        self.assertLess(
            raycast_p.index(prereq),
            raycast_p.index(store_href),
            msg="Raycast Store paragraph must state 'after installing the local ward CLI' before the Store link",
        )

    def test_homebrew_install_raycast_guided_setup_view_table(self) -> None:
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
            sentences = re.split(r"\.\s+", lower)
            if not any(
                re.search(
                    r"\bhomebrew\b[^;()]*\bcurl\b[^;()]*\bcargo\b\s*\(~/\.cargo/bin/ward\)[^;()]*\b(?<!not\s)(?<!never\s)(?:detected\s+automatically|auto-?detected)\b",
                    sentence,
                )
                for sentence in sentences
            ):
                violations.append("missing-auto-detect-sources")
            if not any(
                re.search(
                    r"\bmise\b[^;)]*\bsymlink(?:ing)?\b[^;)]*~/\.local/bin/ward",
                    sentence,
                )
                for sentence in sentences
            ):
                violations.append("missing-mise-symlink")
            if any(
                re.search(
                    r"\bmise\s+or\s+cargo\b"
                    r"|\bcargo\s+or\s+mise\b"
                    r"|\bsymlink(?:ing)?\s+~/\.cargo/bin/ward\b"
                    r"|\bln\s+-sf\s+~/\.cargo/bin/ward\b"
                    r"|\bcargo\b[^;()]*\b(?<!no\s)symlink(?:ing)?\b[^;()]*~/\.local/bin/ward",
                    sentence,
                )
                for sentence in sentences
            ):
                violations.append("false-cargo-symlink")
            return violations

        sec_match = re.search(
            r'<section\b[^>]*\bid="homebrew-install"[^>]*>(.*?)</section>',
            self.html,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(sec_match, msg='missing <section id="homebrew-install">')
        assert sec_match is not None
        store_href = 'href="' + "https" + '://raycast.com/dawon_lee/ward-audit"'
        paragraphs = re.findall(
            r"<p\b[^>]*>.*?</p>", sec_match.group(1), flags=re.DOTALL | re.IGNORECASE
        )
        raycast_ps = [p for p in paragraphs if store_href in p]
        self.assertEqual(len(raycast_ps), 1, msg="expected 1 Raycast Store paragraph in #homebrew-install")
        raycast_plain = " ".join(html.unescape(re.sub(r"<[^>]+>", "", raycast_ps[0])).split())

        self.assertEqual(
            find_guided_setup_view_violations(raycast_plain),
            [],
            msg=f"#homebrew-install Raycast paragraph failed guided setup view check: {raycast_plain!r}",
        )

        valid_sample = (
            "Raycast extension on macOS — after installing the local ward CLI above, Homebrew, curl, "
            "and Cargo (~/.cargo/bin/ward) installs are detected automatically (only mise installs "
            'need to symlink ward to ~/.local/bin/ward via mkdir -p ~/.local/bin && ln -sf "$(mise which ward)" '
            "~/.local/bin/ward), so you can install the official extension in one click from the "
            "Raycast Store (see the Raycast guide for setup details). "
            "If the ward CLI is missing on first run, the extension opens a guided setup view instead of "
            "a raw ENOENT error, with copyable Homebrew (Apple Silicon) and Cargo (Intel Mac) install "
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
                "missing_auto_detect_wording",
                valid_sample.replace("are detected automatically", "work"),
                ["missing-auto-detect-sources"],
            ),
            (
                "negated_auto_detect",
                valid_sample.replace("are detected automatically", "are not detected automatically"),
                ["missing-auto-detect-sources"],
            ),
            (
                "missing_cargo_path_auto_detect",
                valid_sample.replace(" (~/.cargo/bin/ward)", ""),
                ["missing-auto-detect-sources"],
            ),
            (
                "missing_mise_symlink",
                valid_sample.replace(
                    ' (only mise installs need to symlink ward to ~/.local/bin/ward via mkdir -p ~/.local/bin && ln -sf "$(mise which ward)" ~/.local/bin/ward)',
                    "",
                ),
                ["missing-mise-symlink"],
            ),
            (
                "false_cargo_symlink_mise_or_cargo",
                valid_sample.replace("only mise installs", "mise or cargo installs"),
                ["false-cargo-symlink"],
            ),
            (
                "false_cargo_symlink_path",
                valid_sample.replace(
                    'ln -sf "$(mise which ward)" ~/.local/bin/ward',
                    "ln -sf ~/.cargo/bin/ward ~/.local/bin/ward",
                ),
                ["false-cargo-symlink"],
            ),
            (
                "false_cargo_symlink_verb",
                valid_sample.replace(
                    "symlink ward to ~/.local/bin/ward",
                    "symlink ~/.cargo/bin/ward to ~/.local/bin/ward",
                ),
                ["false-cargo-symlink"],
            ),
        )
        for label, sample, expected in cases:
            with self.subTest(case=label):
                self.assertEqual(find_guided_setup_view_violations(sample), expected)

    def test_extract_main_rs_json_schema_table(self) -> None:
        kind_stub = (
            "impl Kind {\n"
            "    fn key(self) -> &'static str {\n"
            "        match self {\n"
            '            Kind::SecretFile => "secret_files",\n'
            '            Kind::Network => "network",\n'
            "        }\n"
            "    }\n"
            "}\n"
        )
        since_last_stub = (
            "fn add_since_last_json_fields(out: &mut Value) {\n"
            "    if let Some(obj) = out.as_object_mut() {\n"
            '        obj.insert("since_last".into(), true.into());\n'
            "    }\n"
            "}\n"
        )
        expected_top = {"version", "days", "actions", "counts", "rules_findings", "skipped_lines"}
        expected_actions = {"claude_code", "codex"}

        valid_cases = (
            (
                "build_audit_json_expr_return",
                kind_stub
                + "fn build_audit_json() -> Value {\n"
                + '    serde_json::json!({"version": VERSION, "days": 7, "actions": {"claude_code": 0, "codex": 0}, "counts": counts, "rules_findings": 0, "skipped_lines": 0,})\n'
                + "}\n"
                + since_last_stub,
            ),
            (
                "build_audit_json_let_mut_out",
                kind_stub
                + "fn build_audit_json() -> Value {\n"
                + '    let mut out = serde_json::json!({"version": VERSION, "days": 7, "actions": {"claude_code": 0, "codex": 0}, "counts": counts, "rules_findings": 0, "skipped_lines": 0});\n'
                + "    out\n}\n"
                + since_last_stub,
            ),
            (
                "inline_let_mut_out",
                kind_stub
                + "fn main() {\n"
                + '    let mut out = serde_json::json!({"version": VERSION, "days": 7, "actions": {"claude_code": 0, "codex": 0}, "counts": counts, "rules_findings": 0, "skipped_lines": 0});\n'
                + "}\n"
                + since_last_stub,
            ),
            (
                "inline_immutable_let_out",
                kind_stub
                + "fn main() {\n"
                + '    let out = serde_json::json!({"version": VERSION, "days": 7, "actions": {"claude_code": 0, "codex": 0}, "counts": counts, "rules_findings": 0, "skipped_lines": 0});\n'
                + "}\n"
                + since_last_stub,
            ),
            (
                "actions_last_without_trailing_comma",
                kind_stub
                + "fn build_audit_json() -> Value {\n"
                + '    serde_json::json!({"version": VERSION, "days": 7, "counts": counts, "rules_findings": 0, "skipped_lines": 0, "actions": {"claude_code": 0, "codex": 0}})\n'
                + "}\n"
                + since_last_stub,
            ),
        )
        for label, sample in valid_cases:
            with self.subTest(case=label):
                schema = extract_main_rs_json_schema(sample)
                self.assertEqual(schema["top_keys"], expected_top)
                self.assertEqual(schema["actions_keys"], expected_actions)
                self.assertEqual(schema["counts_keys"], {"secret_files", "network"})
                self.assertEqual(schema["since_last_keys"], {"since_last"})

        error_cases = (
            ("missing_json_macro", kind_stub + "fn main() {}\n" + since_last_stub),
            ("missing_kind_key", since_last_stub),
        )
        for label, sample in error_cases:
            with self.subTest(case=label):
                with self.assertRaises(AssertionError):
                    extract_main_rs_json_schema(sample)


    def test_src_main_rs_lidnight_tip_auto_hide_and_opt_out_contract(self) -> None:
        src = MAIN_RS_PATH.read_text(encoding="utf-8")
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
                self.assertIn(token, src)

    def test_homebrew_guide_documents_lidnight_tip_output_contract(self) -> None:
        self.assertEqual(
            _validate_homebrew_lidnight_tip_contract(self.html),
            [],
            msg="docs/homebrew-cli-json-audit/index.html must document v0.1.75 Lidnight tip auto-hide and opt-out output contract in body and FAQ",
        )

    def test_lidnight_tip_contract_validator_table(self) -> None:
        valid_doc = (
            '<script type="application/ld+json">'
            '{"@context":"https://schema.org","@type":"FAQPage","mainEntity":['
            '{"@type":"Question","name":"Does the interactive Lidnight tip affect ward audit --json, pipes, or CI scripts?",'
            '"acceptedAnswer":{"@type":"Answer","text":"No. The single-line Lidnight Pro (one-time purchase) tip only prints on interactive TTY runs (zero network calls, zero extra file writes) and is automatically hidden for --json, --share, piped or redirected stdout, and CI environments (CI, GITHUB_ACTIONS, etc.). Hide it on interactive TTY runs with --no-promo, WARD_NO_PROMO=1, or WARD_NO_TIPS=1."}}'
            "]}</script>"
            '<section id="cli-automation">'
            "<pre><code>ward audit --no-promo</code></pre>"
            "<p>On interactive TTY runs, ward audit prints a single read-only Lidnight Pro (one-time purchase) tip at the end with zero network calls and zero extra file writes. "
            "It is automatically hidden for --json, --share, piped or redirected stdout, and CI environments (CI, GITHUB_ACTIONS, etc.), and can be hidden on TTY runs with --no-promo, WARD_NO_PROMO=1, or WARD_NO_TIPS=1.</p>"
            "</section>"
            '<section id="faq">'
            "<p><strong>Does the interactive Lidnight tip affect ward audit --json, pipes, or CI scripts?</strong><br>"
            "No. The single-line Lidnight Pro (one-time purchase) tip only prints on interactive TTY runs (zero network calls, zero extra file writes) and is automatically hidden for --json, --share, piped or redirected stdout, and CI environments (CI, GITHUB_ACTIONS, etc.). "
            "Hide it on interactive TTY runs with --no-promo, WARD_NO_PROMO=1, or WARD_NO_TIPS=1.</p>"
            "</section>"
        )
        cases = (
            ("valid", valid_doc, []),
            ("expiring_half_price", valid_doc + "<p>half-price offer</p>", ["forbidden-expiring-promo:half-price"]),
            ("expiring_50_percent", valid_doc + "<p>50% off</p>", ["forbidden-expiring-promo:50%"]),
            ("missing_body_no_promo_cmd", valid_doc.replace("ward audit --no-promo", "ward audit"), ["body-missing:ward audit --no-promo"]),
            ("missing_github_actions", valid_doc.replace("GITHUB_ACTIONS", "BUILD_ENV"), ["body-missing:GITHUB_ACTIONS", "faq-ld-missing:GITHUB_ACTIONS", "faq-visible-missing:GITHUB_ACTIONS"]),
            ("missing_redirected", valid_doc.replace("redirected", "captured"), ["body-missing:redirected", "faq-ld-missing:redirected", "faq-visible-missing:redirected"]),
            ("missing_ward_no_tips", valid_doc.replace("WARD_NO_TIPS=1", "WARD_NO_PROMO=1"), ["body-missing:WARD_NO_TIPS=1", "faq-ld-missing:WARD_NO_TIPS=1", "faq-visible-missing:WARD_NO_TIPS=1"]),
        )
        for label, sample, expected in cases:
            with self.subTest(case=label):
                self.assertEqual(_validate_homebrew_lidnight_tip_contract(sample), expected)


def _validate_homebrew_lidnight_tip_contract(doc_html: str) -> list[str]:
    normalized = re.sub(r'<span class="flag">([^<]*)</span>', r"\1", doc_html)
    issues: list[str] = []

    lower_doc = normalized.lower()
    for forbidden in ("half price", "half-price", "50%"):
        if forbidden in lower_doc:
            issues.append(f"forbidden-expiring-promo:{forbidden}")

    cli_match = re.search(
        r'<section\b[^>]*\bid="cli-automation"[^>]*>(.*?)</section>',
        normalized,
        flags=re.DOTALL,
    )
    if cli_match is None:
        return issues + ["missing-cli-automation-section"]
    cli_plain = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", cli_match.group(1))).split())
    for token in (
        "ward audit --no-promo",
        "--no-promo",
        "WARD_NO_PROMO=1",
        "WARD_NO_TIPS=1",
        "TTY",
        "zero network calls",
        "zero extra file writes",
        "--json",
        "--share",
        "piped",
        "redirected",
        "GITHUB_ACTIONS",
    ):
        if token not in cli_plain:
            issues.append(f"body-missing:{token}")
    if re.search(r"\bCI\b", cli_plain) is None:
        issues.append("body-missing-ci-auto-hide")

    ld_blocks = [
        json.loads(block)
        for block in re.findall(
            r'<script\s+type="application/ld\+json">(.*?)</script>',
            normalized,
            flags=re.DOTALL,
        )
    ]
    faq_blocks = [b for b in ld_blocks if b.get("@type") == "FAQPage"]
    if len(faq_blocks) != 1:
        return issues + ["faq-ld-count"]

    faq_ld_text = " ".join(
        f"{item.get('name', '')} {item.get('acceptedAnswer', {}).get('text', '')}"
        for item in faq_blocks[0].get("mainEntity", [])
    )
    faq_match = re.search(
        r'<section\b[^>]*\bid="faq"[^>]*>(.*?)</section>',
        normalized,
        flags=re.DOTALL,
    )
    if faq_match is None:
        return issues + ["missing-faq-section"]
    faq_visible = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", faq_match.group(1))).split())

    for scope, text in (("faq-ld", faq_ld_text), ("faq-visible", faq_visible)):
        for token in (
            "Lidnight",
            "one-time purchase",
            "--no-promo",
            "WARD_NO_PROMO=1",
            "WARD_NO_TIPS=1",
            "TTY",
            "zero network calls",
            "zero extra file writes",
            "--json",
            "--share",
            "piped",
            "redirected",
            "GITHUB_ACTIONS",
        ):
            if token not in text:
                issues.append(f"{scope}-missing:{token}")
        if re.search(r"\bCI\b", text) is None:
            issues.append(f"{scope}-missing-ci-auto-hide")

    return issues


if __name__ == "__main__":
    unittest.main()
