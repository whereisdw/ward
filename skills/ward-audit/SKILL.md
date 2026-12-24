---
name: ward-audit
description: Run a read-only local ward audit on Claude Code and OpenAI Codex CLI session logs to count secret-file hits, [masked] leaked keys, destructive commands, and outbound network calls. The scan runs locally with zero telemetry; when invoked via an AI assistant, its printed summary enters that conversation.
---

# ward-audit

Audit local AI coding agent files (`~/.claude/projects/**/*.jsonl`, `~/.claude/history.jsonl`, `~/.codex/sessions/**/*.jsonl`, `~/.codex/history.jsonl`, and `~/.codex/rules/default.rules`) using the read-only `ward` CLI.

## Privacy & Read-Only Guarantees

- **Read-only local scan**: `ward audit` only reads those local session logs, history files, and Codex approval rules when present. It performs zero writes, zero network calls, and zero telemetry during a scan.
- **Conversation visibility**: When you invoke `ward` through an AI assistant tool call, the scan stays local, but the printed summary enters that assistant conversation. For strictly offline output, run `ward audit` directly in your terminal.
- **Masked secrets**: Any live-looking API key or private key matched in tool input or output is printed as `[masked]` — never echo raw secret values.
- **Local checkpoint exception**: Passing `--since-last` writes a small local checkpoint at `~/.local/state/ward/last-audit.json` (timestamp, counts, and recent check dates — no file paths or secrets).

## Install `ward` (if missing)

Check `command -v ward` first. If `ward` is not installed, install it for the user's platform before running the audit:

- **Apple Silicon macOS (prebuilt binary, SHA-256 verified, no sudo)**:
  ```sh
  curl -fsSL https://github.com/whereisdw/ward/releases/latest/download/install.sh | sh
  ```
  Or via Homebrew (Apple Silicon macOS):
  ```sh
  brew install whereisdw/ward/ward
  ```
- **Intel Mac, Linux, or other platforms (build from source with Rust)**:
  ```sh
  cargo install --git https://github.com/whereisdw/ward
  ```

## How to Run

1. Default 30-day audit:
   ```sh
   ward audit
   ```
2. Daily delta check since the previous audit (shows `checked N/7 days`):
   ```sh
   ward audit --since-last
   ```
3. Machine-readable JSON output for a custom window:
   ```sh
   ward audit --days 7 --json
   ```
4. Anonymous shareable summary (no file paths, hostnames, or raw secrets):
   ```sh
   ward audit --share --markdown
   ```

## Scope

`ward` performs static analysis of recorded JSONL session logs (showing attempted tool calls, including calls that may have been blocked or rejected). It does not inspect `.claude/settings.json` or hook scripts, does not block commands at runtime, and cannot see actions hidden inside external scripts or runtime `eval` expansion.
