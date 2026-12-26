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


class CommandNetworkGuideTests(unittest.TestCase):
    def test_manual_check_uses_grep_l_and_states_real_limitations(self) -> None:
        raw = GUIDE_HTML.read_text(encoding="utf-8")
        cmd, after_pre = _extract_manual_command(raw)

        self.assertIn("grep ", cmd)
        self.assertRegex(cmd, r"grep\s+-[A-Za-z]*l\b", msg=f"manual grep must use -l to print paths only: {cmd!r}")
        self.assertIn("~/.claude/projects", cmd)
        self.assertIn("~/.codex/sessions", cmd)

        # Must honestly describe all 5 required limitations without falsely claiming grep misses chained shell commands.
        self.assertNotIn("misses chained shell commands", after_pre.lower())
        for token in (
            "chained subshells",
            "bash -c",
            "heredoc",
            "deduplicate distinct contacted hosts",
            "--days",
            "--since-last",
            ".claude/settings.local.json",
            "allow-rules",
        ):
            self.assertIn(token, after_pre, msg=f"#manual-check limitations missing {token!r}")

    def test_manual_grep_command_runs_on_fake_jsonl_and_prints_paths_only(self) -> None:
        raw = GUIDE_HTML.read_text(encoding="utf-8")
        cmd, _ = _extract_manual_command(raw)

        # Assemble synthetic key-shaped strings at runtime (never store literal key shapes in source, ward-0082).
        synth_ant = "sk" + "-ant-" + "a" * 28
        synth_aws = "AK" + "IA" + "Q" * 16

        claude_destructive = json.dumps(
            {
                "type": "assistant",
                "timestamp": "2026-12-26T01:00:00Z",
                "message": {
                    "content": [
                        {
                            "type": "tool_use",
                            "name": "Bash",
                            "input": {"command": f"API_KEY={synth_ant} rm -rf build"},
                        }
                    ]
                },
            }
        )
        claude_network = json.dumps(
            {
                "type": "assistant",
                "timestamp": "2026-12-26T01:05:00Z",
                "message": {
                    "content": [
                        {
                            "type": "tool_use",
                            "name": "Bash",
                            "input": {"command": f"AWS_ID={synth_aws} curl -s https://example.com/hook"},
                        }
                    ]
                },
            }
        )
        claude_benign = json.dumps(
            {
                "type": "assistant",
                "timestamp": "2026-12-26T01:10:00Z",
                "message": {
                    "content": [
                        {
                            "type": "tool_use",
                            "name": "Bash",
                            "input": {"command": "git status && cargo test"},
                        }
                    ]
                },
            }
        )
        claude_heredoc = json.dumps(
            {
                "type": "assistant",
                "timestamp": "2026-12-26T01:15:00Z",
                "message": {
                    "content": [
                        {
                            "type": "tool_use",
                            "name": "Bash",
                            "input": {"command": "cat > notes.md <<'EOF'\nrm -rf /tmp/example\nEOF\nls"},
                        }
                    ]
                },
            }
        )
        codex_force_push = json.dumps(
            {
                "timestamp": "2026-12-26T01:20:00Z",
                "type": "response_item",
                "payload": {
                    "type": "function_call",
                    "name": "shell",
                    "arguments": json.dumps({"command": "git push --force origin main"}),
                },
            }
        )
        codex_drop_table = json.dumps(
            {
                "timestamp": "2026-12-26T01:25:00Z",
                "type": "response_item",
                "payload": {
                    "type": "function_call",
                    "name": "shell",
                    "arguments": json.dumps({"command": "sqlite3 app.db 'DROP TABLE sessions;'"}),
                },
            }
        )

        with tempfile.TemporaryDirectory(prefix="ward-cmd-net-guide-") as td:
            home = pathlib.Path(td)
            claude_dir = home / ".claude" / "projects" / "demo"
            codex_dir = home / ".codex" / "sessions" / "2026"
            settings_dir = home / "repo" / ".claude"
            claude_dir.mkdir(parents=True, exist_ok=True)
            codex_dir.mkdir(parents=True, exist_ok=True)
            settings_dir.mkdir(parents=True, exist_ok=True)

            (claude_dir / "destructive_secret.jsonl").write_text(claude_destructive + "\n", encoding="utf-8")
            (claude_dir / "network_secret.jsonl").write_text(claude_network + "\n", encoding="utf-8")
            (claude_dir / "benign.jsonl").write_text(claude_benign + "\n", encoding="utf-8")
            (claude_dir / "heredoc_overmatch.jsonl").write_text(claude_heredoc + "\n", encoding="utf-8")
            (codex_dir / "codex_force_push.jsonl").write_text(codex_force_push + "\n", encoding="utf-8")
            (codex_dir / "codex_drop_table.jsonl").write_text(codex_drop_table + "\n", encoding="utf-8")
            (settings_dir / "settings.local.json").write_text(
                json.dumps({"permissions": {"allow": ["Bash(rm -rf:*)"]}}) + "\n",
                encoding="utf-8",
            )

            env = dict(os.environ)
            env["HOME"] = str(home)
            res = subprocess.run(["sh", "-c", cmd], env=env, capture_output=True, text=True, timeout=10)
            self.assertEqual(res.returncode, 0, msg=f"manual grep failed: stderr={res.stderr!r}")

            combined_out = res.stdout + res.stderr
            for forbidden_leak in (synth_ant, synth_aws, "rm -rf build", "example.com/hook", "DROP TABLE sessions"):
                self.assertNotIn(
                    forbidden_leak,
                    combined_out,
                    msg=f"manual grep -l must never print raw line content or secrets ({forbidden_leak!r})",
                )

            lines = [ln.strip() for ln in res.stdout.splitlines() if ln.strip()]
            for ln in lines:
                self.assertTrue(pathlib.Path(ln).is_file(), msg=f"output line is not a file path: {ln!r}")

            matched_names = {pathlib.Path(ln).name for ln in lines}
            self.assertEqual(
                matched_names,
                {
                    "destructive_secret.jsonl",
                    "network_secret.jsonl",
                    "heredoc_overmatch.jsonl",
                    "codex_force_push.jsonl",
                    "codex_drop_table.jsonl",
                },
            )
            self.assertNotIn("benign.jsonl", matched_names)
            self.assertNotIn("settings.local.json", matched_names)

    def test_approval_rules_section_documents_settings_local_json_and_rules_findings(self) -> None:
        raw = GUIDE_HTML.read_text(encoding="utf-8")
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
        raw = GUIDE_HTML.read_text(encoding="utf-8")
        sec = _extract_section(raw, "install-and-run")
        self.assertIn("mise use -g aqua:whereisdw/ward", sec)
        self.assertIn("mise 2026.12.18", sec)


if __name__ == "__main__":
    unittest.main(verbosity=2)
