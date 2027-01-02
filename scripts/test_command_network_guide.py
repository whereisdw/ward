#!/usr/bin/env python3
"""Tests for docs/ai-agent-command-network-audit/index.html (0.1.68 behavior, manual grep -l, rules_findings, mise)."""
from __future__ import annotations

import html as html_lib
import json
import os
import pathlib
import re
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
GUIDE_HTML = ROOT / "docs" / "ai-agent-command-network-audit" / "index.html"


def _extract_section(raw_html: str, section_id: str) -> str:
    match = re.search(
        rf'<section\s+id="{re.escape(section_id)}">(.*?)</section>',
        raw_html,
        flags=re.DOTALL,
    )
    if match is None:
        raise AssertionError(f"missing section #{section_id} in {GUIDE_HTML}")
    return match.group(1)


def _extract_manual_command(raw_html: str) -> tuple[str, str]:
    sec = _extract_section(raw_html, "manual-check")
    cmd_match = re.search(r"<pre><code>(.*?)</code></pre>", sec, flags=re.DOTALL)
    if cmd_match is None:
        raise AssertionError("missing <pre><code> command in #manual-check")
    cmd = html_lib.unescape(cmd_match.group(1)).strip()
    after_pre = sec.split("</pre>", 1)[1]
    return cmd, after_pre


def _claude_bash_line(ts: str, cmd: str) -> str:
    return json.dumps(
        {
            "type": "assistant",
            "timestamp": ts,
            "message": {
                "content": [
                    {
                        "type": "tool_use",
                        "name": "Bash",
                        "input": {"command": cmd},
                    }
                ]
            },
        }
    )


def _codex_shell_line(ts: str, cmd: str) -> str:
    return json.dumps(
        {
            "timestamp": ts,
            "type": "response_item",
            "payload": {
                "type": "function_call",
                "name": "shell",
                "arguments": json.dumps({"command": cmd}),
            },
        }
    )


class CommandNetworkGuideTests(unittest.TestCase):
    def test_outbound_network_section_states_http_only_host_count_scope(self) -> None:
        raw = re.sub(r'<span class="flag">([^<]*)</span>', r"\1", GUIDE_HTML.read_text(encoding="utf-8"))
        sec = _extract_section(raw, "outbound-network-calls")
        for token in (
            "distinct host count",
            "http(s)://",
            "web fetches",
            "curl",
            "wget",
            "Package installs",
            "git fetch",
            "clone",
            "docker",
            "ssh",
            "not added to the distinct host count",
        ):
            self.assertIn(token, sec, msg=f"#outbound-network-calls missing host-count scope detail: {token!r}")

        # The package-installs bullet must not imply installs are included in distinct contacted hosts.
        self.assertNotIn("alongside the total number of distinct contacted hosts", sec)

    def test_manual_check_uses_grep_l_and_states_real_limitations(self) -> None:
        raw = re.sub(r'<span class="flag">([^<]*)</span>', r"\1", GUIDE_HTML.read_text(encoding="utf-8"))
        cmd, after_pre = _extract_manual_command(raw)

        self.assertIn("grep ", cmd)
        self.assertRegex(cmd, r"grep\s+-[A-Za-z]*l\b", msg=f"manual grep must use -l to print paths only: {cmd!r}")
        self.assertIn("~/.claude/projects", cmd)
        self.assertIn("~/.codex/sessions", cmd)

        # Must honestly describe all required limitations without falsely claiming grep misses chained shell commands.
        self.assertNotIn("misses chained shell commands", after_pre.lower())
        for token in (
            "chained subshells",
            "bash -c",
            "heredoc",
            "case-sensitive",
            "drop table",
            "~/.claude/history.jsonl",
            "~/.codex/history.jsonl",
            "deduplicate distinct contacted hosts",
            "--days",
            "--since-last",
            ".claude/settings.local.json",
            "allow-rules",
        ):
            self.assertIn(token, after_pre, msg=f"#manual-check limitations missing {token!r}")

    def test_manual_grep_command_runs_on_fake_jsonl_and_prints_paths_only(self) -> None:
        raw = re.sub(r'<span class="flag">([^<]*)</span>', r"\1", GUIDE_HTML.read_text(encoding="utf-8"))
        cmd, _ = _extract_manual_command(raw)

        # Assemble synthetic key-shaped strings at runtime (never store literal key shapes in source, ward-0082).
        synth_ant = "sk" + "-ant-" + "a" * 28
        synth_aws = "AK" + "IA" + "Q" * 16

        # Table-driven fixtures covering matches, non-matches, and documented grep limitations.
        cases: list[tuple[str, str, bool]] = [
            (
                ".claude/projects/demo/destructive_secret.jsonl",
                _claude_bash_line("2026-12-26T01:00:00Z", f"API_KEY={synth_ant} rm -rf build"),
                True,
            ),
            (
                ".claude/projects/demo/network_secret.jsonl",
                _claude_bash_line("2026-12-26T01:05:00Z", f"AWS_ID={synth_aws} curl -s https://example.com/hook"),
                True,
            ),
            (
                ".claude/projects/demo/benign.jsonl",
                _claude_bash_line("2026-12-26T01:10:00Z", "git status && cargo test"),
                False,
            ),
            (
                ".claude/projects/demo/heredoc_overmatch.jsonl",
                _claude_bash_line("2026-12-26T01:15:00Z", "cat > notes.md <<'EOF'\nrm -rf /tmp/example\nEOF\nls"),
                True,
            ),
            (
                ".claude/projects/demo/localhost_overmatch.jsonl",
                _claude_bash_line("2026-12-26T01:16:00Z", "curl -s http://localhost:3000/health"),
                True,
            ),
            (
                ".claude/projects/demo/lowercase_drop_table_miss.jsonl",
                _claude_bash_line("2026-12-26T01:17:00Z", "sqlite3 app.db 'drop table sessions;'"),
                False,
            ),
            (
                ".claude/projects/demo/split_rm_flags_miss.jsonl",
                _claude_bash_line("2026-12-26T01:18:00Z", "rm -r -f build && git clean -fdx"),
                False,
            ),
            (
                ".claude/projects/demo/kubectl_publish_miss.jsonl",
                _claude_bash_line("2026-12-26T01:19:00Z", "kubectl delete ns staging && npm publish"),
                False,
            ),
            (
                ".codex/sessions/2026/codex_force_push.jsonl",
                _codex_shell_line("2026-12-26T01:20:00Z", "git push --force origin main"),
                True,
            ),
            (
                ".codex/sessions/2026/codex_drop_table.jsonl",
                _codex_shell_line("2026-12-26T01:25:00Z", "sqlite3 app.db 'DROP TABLE sessions;'"),
                True,
            ),
            (
                ".claude/history.jsonl",
                json.dumps({"display": "!rm -rf /tmp/history-only", "timestamp": "2026-12-26T01:30:00Z"}),
                False,
            ),
            (
                ".codex/history.jsonl",
                json.dumps({"text": "!rm -rf /tmp/codex-history-only", "timestamp": "2026-12-26T01:31:00Z"}),
                False,
            ),
            (
                "repo/.claude/settings.local.json",
                json.dumps({"permissions": {"allow": ["Bash(rm -rf:*)"]}}),
                False,
            ),
        ]

        with tempfile.TemporaryDirectory(prefix="ward-cmd-net-guide-") as td:
            home = pathlib.Path(td)
            for rel_path, body, _ in cases:
                target = home / rel_path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(body + "\n", encoding="utf-8")

            env = dict(os.environ)
            env["HOME"] = str(home)
            res = subprocess.run(["sh", "-c", cmd], env=env, capture_output=True, text=True, timeout=10)
            self.assertEqual(res.returncode, 0, msg=f"manual grep failed: stderr={res.stderr!r}")

            combined_out = res.stdout + res.stderr
            for forbidden_leak in (
                synth_ant,
                synth_aws,
                "rm -rf build",
                "example.com/hook",
                "DROP TABLE sessions",
            ):
                self.assertNotIn(
                    forbidden_leak,
                    combined_out,
                    msg=f"manual grep -l must never print raw line content or secrets ({forbidden_leak!r})",
                )

            lines = [ln.strip() for ln in res.stdout.splitlines() if ln.strip()]
            matched_rel: set[str] = set()
            for ln in lines:
                p = pathlib.Path(ln)
                self.assertTrue(p.is_file(), msg=f"output line is not a file path: {ln!r}")
                matched_rel.add(p.resolve().relative_to(home.resolve()).as_posix())

            for rel_path, _, expected_match in cases:
                with self.subTest(fixture=rel_path):
                    self.assertEqual(
                        rel_path in matched_rel,
                        expected_match,
                        msg=f"{rel_path}: matched={rel_path in matched_rel}, expected={expected_match}, stdout={res.stdout!r}",
                    )

    def test_approval_rules_section_documents_settings_local_json_and_rules_findings(self) -> None:
        raw = re.sub(r'<span class="flag">([^<]*)</span>', r"\1", GUIDE_HTML.read_text(encoding="utf-8"))
        sec = _extract_section(raw, "approval-rules")
        for token in (
            ".claude/settings.local.json",
            "permissions.allow",
            "Bash",
            "rules_findings",
            "ward audit --json",
            "separate from the 4 executed agent-action counts",
        ):
            self.assertIn(token, sec, msg=f"#approval-rules missing {token!r}")

    def test_install_section_includes_mise_one_liner(self) -> None:
        raw = re.sub(r'<span class="flag">([^<]*)</span>', r"\1", GUIDE_HTML.read_text(encoding="utf-8"))
        sec = _extract_section(raw, "install-and-run")
        self.assertIn("mise use -g aqua:whereisdw/ward", sec)
        self.assertIn("mise 2026.12.18", sec)

    def test_install_section_includes_raycast_store_one_click_install(self) -> None:
        raw = re.sub(r'<span class="flag">([^<]*)</span>', r"\1", GUIDE_HTML.read_text(encoding="utf-8"))
        sec = _extract_section(raw, "install-and-run")
        raycast_store_url = "https" + "://raycast.com/dawon_lee/ward-audit"
        for token in (
            "brew install whereisdw/ward/ward",
            "install.sh",
            "mise use -g aqua:whereisdw/ward",
            "cargo install --git https://github.com/whereisdw/ward",
            f'href="{raycast_store_url}"',
            "Raycast Store",
            "1-click install",
            "Audit AI Agents",
            'href="../raycast-ai-agent-audit/"',
            'href="https://lidnight.app/en/buy/?from=ward-audit"',
        ):
            with self.subTest(token=token):
                self.assertIn(token, sec, msg=f"#install-and-run missing {token!r}")

    def test_faq_page_json_ld_and_visible_faq_section(self) -> None:
        raw = re.sub(r'<span class="flag">([^<]*)</span>', r"\1", GUIDE_HTML.read_text(encoding="utf-8"))
        scripts = re.findall(
            r'<script\s+type="application/ld\+json">\s*(.*?)\s*</script>',
            raw,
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

        faq_pos = raw.find('<section id="faq">')
        footer_pos = raw.find("<footer>")
        self.assertNotEqual(faq_pos, -1, 'Missing <section id="faq">')
        self.assertLess(faq_pos, footer_pos, "#faq section must appear before <footer>")

        faq_sec = _extract_section(raw, "faq")
        faq_plain = re.sub(
            r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", "", faq_sec))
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
            "rules_findings",
            "localhost",
            "in each working folder of the Claude Code sessions",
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
            "each session working directory",
        ):
            self.assertNotIn(forbidden, faq_lower, f"#faq contains forbidden {forbidden!r}")

    def test_faq_factual_accuracy_guard_table(self) -> None:
        def _find_faq_fact_violations(text: str) -> list[str]:
            hits: list[str] = []
            if re.search(
                r"\.claude/settings\.local\.json[^.]{0,120}\b(?:each|every|all)\s+session\s+working\s+(?:director(?:y|ies)|folder)",
                text,
                re.IGNORECASE,
            ):
                hits.append("settings_local_overbroad_session_scope")
            for sentence in re.split(r"(?<=[.!])\s+", text):
                if re.search(
                    r"\b(?:the only local writes are|local writes are limited to)\b",
                    sentence,
                    re.IGNORECASE,
                ) and not re.search(
                    r"apart from installing the ward binary",
                    sentence,
                    re.IGNORECASE,
                ):
                    hits.append("local_writes_omits_ward_binary")
                if re.search(
                    r"limited to\s+~/.cargo/bin/ward\b",
                    sentence,
                    re.IGNORECASE,
                ) and "build cache" not in sentence.lower():
                    hits.append("cargo_writes_omits_build_cache")
                if (
                    "Older history? Try: ward audit --days 30" in sentence
                    and "under 30 days" in sentence.lower()
                    and "when sessions are found" not in sentence.lower()
                ):
                    hits.append("days_30_hint_omits_sessions_found_condition")
                if "~/.zshrc" in sentence and not re.search(
                    r"(?:shell profile|\.bash_profile|\.bashrc|\.profile)",
                    sentence,
                    re.IGNORECASE,
                ):
                    hits.append("zshrc_only_shell_profile_write")
            return hits

        cases = (
            (
                "overbroad_each_session_dir",
                "ward checks .claude/settings.local.json in each session working directory.",
                ["settings_local_overbroad_session_scope"],
            ),
            (
                "overbroad_all_session_dirs",
                "ward scans .claude/settings.local.json in all session working directories.",
                ["settings_local_overbroad_session_scope"],
            ),
            (
                "only_local_writes_missing_binary",
                "The only local writes are ~/.zshrc (or your shell profile) and ~/.local/state/ward/last-audit.json.",
                ["local_writes_omits_ward_binary"],
            ),
            (
                "limited_local_writes_missing_binary",
                "Local writes are limited to ~/.zshrc (or your shell profile) and ~/.config/mise/config.toml.",
                ["local_writes_omits_ward_binary"],
            ),
            (
                "cargo_install_missing_build_cache",
                "Apart from installing the ward binary itself, local writes are limited to ~/.cargo/bin/ward during Cargo install.",
                ["cargo_writes_omits_build_cache"],
            ),
            (
                "days_30_hint_missing_sessions_found",
                "When the scan window is under 30 days, it prints Older history? Try: ward audit --days 30.",
                ["days_30_hint_omits_sessions_found_condition"],
            ),
            (
                "zshrc_only_curl_path_line",
                "Apart from installing the ward binary itself, local writes are limited to ~/.zshrc (curl install PATH line), ~/.config/mise/config.toml, and ~/.local/state/ward/last-audit.json.",
                ["zshrc_only_shell_profile_write"],
            ),
            (
                "zshrc_only_curl_installer",
                "Apart from installing the ward binary itself, local writes are limited to ~/.zshrc (curl installer), ~/.config/mise/config.toml, and ~/.local/state/ward/last-audit.json.",
                ["zshrc_only_shell_profile_write"],
            ),
            (
                "zshrc_only_append_statement",
                "The curl installer appends a PATH line to ~/.zshrc.",
                ["zshrc_only_shell_profile_write"],
            ),
            (
                "zshrc_only_may_add_statement",
                "Installing ward writes ~/.local/bin/ward and may add one PATH line to ~/.zshrc during curl install.",
                ["zshrc_only_shell_profile_write"],
            ),
            (
                "zshrc_with_explicit_shell_files_allowed",
                "Depending on SHELL, install.sh appends PATH to ~/.zshrc, ~/.bash_profile, ~/.bashrc, or ~/.profile.",
                [],
            ),
            (
                "truthful_complete_faq_statements",
                "ward checks .claude/settings.local.json in each working folder of the Claude Code sessions. "
                "Apart from installing the ward binary itself (~/.cargo/bin/ward and Cargo's own build cache), "
                "the only local writes are ~/.zshrc (or your shell profile) and ~/.local/state/ward/last-audit.json. "
                "When sessions are found and the scan window is under 30 days, it prints Older history? Try: ward audit --days 30.",
                [],
            ),
        )
        for name, sample, expected in cases:
            with self.subTest(case=name):
                self.assertEqual(_find_faq_fact_violations(sample), expected)

        for rel in (
            "docs/ai-agent-command-network-audit/index.html",
            "docs/ai-agent-privacy-read-only-audit/index.html",
            "docs/homebrew-cli-json-audit/index.html",
            "docs/linux-intel-mac-cargo-audit/index.html",
        ):
            raw = (ROOT / rel).read_text(encoding="utf-8")
            faq_plain = re.sub(
                r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", "", _extract_section(raw, "faq")))
            ).strip()
            with self.subTest(guide=rel, surface="faq"):
                self.assertEqual(_find_faq_fact_violations(faq_plain), [])
            scripts = re.findall(
                r'<script\s+type="application/ld\+json">\s*(.*?)\s*</script>',
                raw,
                re.DOTALL,
            )
            faq_blocks = [
                data for s in scripts if (data := json.loads(s)).get("@type") == "FAQPage"
            ]
            self.assertEqual(len(faq_blocks), 1, msg=f"Expected 1 FAQPage in {rel}")
            ld_text = " ".join(
                item.get("acceptedAnswer", {}).get("text", "")
                for item in faq_blocks[0].get("mainEntity", [])
            )
            with self.subTest(guide=rel, surface="json-ld"):
                self.assertEqual(_find_faq_fact_violations(ld_text), [])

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

        raw = re.sub(r'<span class="flag">([^<]*)</span>', r"\1", GUIDE_HTML.read_text(encoding="utf-8"))
        section = _extract_section(raw, "install-and-run")
        raycast_store_url = "https" + "://raycast.com/dawon_lee/ward-audit"
        store_href = f'href="{raycast_store_url}"'
        paragraphs = re.findall(r"<p\b[^>]*>.*?</p>", section, flags=re.DOTALL | re.IGNORECASE)
        raycast_ps = [p for p in paragraphs if store_href in p]
        self.assertEqual(len(raycast_ps), 1, msg="expected 1 Raycast Store paragraph in #install-and-run")
        raycast_plain = " ".join(html_lib.unescape(re.sub(r"<[^>]+>", "", raycast_ps[0])).split())

        self.assertEqual(
            find_guided_setup_view_violations(raycast_plain),
            [],
            msg=f"#install-and-run Raycast paragraph failed guided setup view check: {raycast_plain!r}",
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

    def test_v0_1_75_lidnight_tip_auto_hide_and_tty_opt_out(self) -> None:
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

        raw = GUIDE_HTML.read_text(encoding="utf-8")
        install_plain = " ".join(
            html_lib.unescape(re.sub(r"<[^>]+>", "", _extract_section(raw, "install-and-run"))).split()
        )
        faq_plain = " ".join(
            html_lib.unescape(re.sub(r"<[^>]+>", "", _extract_section(raw, "faq"))).split()
        )
        blocks = re.findall(
            r'<script\s+type=["\']application/ld\+json["\']\s*>(.*?)</script>',
            raw,
            flags=re.DOTALL | re.IGNORECASE,
        )
        faq_ld = next(
            d for d in (json.loads(b) for b in blocks) if isinstance(d, dict) and d.get("@type") == "FAQPage"
        )
        faq_ld_text = " ".join(
            e.get("acceptedAnswer", {}).get("text", "") for e in faq_ld.get("mainEntity", [])
        )

        for surface_name, text in (
            ("#install-and-run", install_plain),
            ("#faq", faq_plain),
            ("FAQPage JSON-LD", faq_ld_text),
        ):
            with self.subTest(surface=surface_name):
                self.assertEqual(
                    find_lidnight_tip_v0175_violations(text),
                    [],
                    msg=f"{surface_name} failed v0.1.75 Lidnight tip auto-hide and TTY opt-out contract",
                )

        page_plain_lower = " ".join(
            html_lib.unescape(re.sub(r"<[^>]+>", "", raw)).split()
        ).lower()
        for expiring in ("half price", "half-price", "50%", "jan 16, 2027"):
            with self.subTest(page_expiring=expiring):
                self.assertNotIn(
                    expiring,
                    page_plain_lower,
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
