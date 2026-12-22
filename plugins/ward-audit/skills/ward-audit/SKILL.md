---
name: ward-audit
description: >-
  Run a read-only local audit of Claude Code and OpenAI Codex CLI session logs
  using the ward CLI to count secret-file hits, [masked] secrets, destructive
  commands, and outbound network calls. Use when the user asks to audit AI
  coding agent history, check for secret leaks, run a daily delta check, or
  generate an anonymous shareable audit summary.
---

# ward-audit

Audit local AI coding agent session logs (`~/.claude/projects/**/*.jsonl` for Claude Code and `~/.codex/sessions/**/*.jsonl` for OpenAI Codex CLI) using `ward audit`.

## Privacy & local scan guarantees

- **Local read-only scan:** `ward audit` only reads local session JSONL logs. It never modifies logs, repositories, or agent settings, and never executes commands recorded in the logs.
- **Nothing leaves your machine during `ward audit`:** `ward` makes zero network calls and sends zero telemetry. Matched API keys and private keys are always printed as `[masked]` — never echo or paste raw secret values.
- **Truthful local write disclosure:** Apart from installing the `ward` binary (via Homebrew into your Homebrew prefix, or via `cargo install --git` into `~/.cargo/bin/ward` and Cargo's build cache), the only local file written by `ward` is a small checkpoint at `~/.local/state/ward/last-audit.json` (timestamp, counts, and recent check dates — no file paths or secrets) when running `ward audit --since-last`.
- **AI chat output disclosure:** When you run `ward` from an AI agent tool call, the command's stdout enters the current chat session with your AI provider. If the user wants strictly offline output, tell them to run `ward audit` directly in their terminal.

## Step 1: Check if `ward` is installed

Run `command -v ward`. If `ward` is not installed, install it for the user's platform before running the audit:

- **Apple Silicon macOS (Homebrew):**
  ```sh
  brew install whereisdw/ward/ward
  ```
- **Intel Mac, Linux, or any platform with Rust (prebuilt releases target Apple Silicon macOS only):**
  ```sh
  cargo install --git https://github.com/whereisdw/ward
  ```

## Step 2: Run the requested read-only audit

Choose the command that matches the user's request:

- **Standard 30-day audit:** `ward audit`
- **Shorter window (e.g. 7 days):** `ward audit --days 7`
- **Daily delta check (only new risks since previous checkpoint):** `ward audit --since-last`
- **Anonymous 5-line shareable summary (counts only, no file paths or secrets):** `ward audit --share` (or `ward audit --share --since-last`)
- **Anonymous Markdown table summary (no file paths or secrets):** `ward audit --share --markdown`
- **Machine-readable JSON counts:** `ward audit --json`

## Step 3: Present results clearly

- Summarize the four risk counts: secret-file hits (`~/.ssh`, `.env`, cloud credentials, keychain), live-looking secrets sent to the model (always `[masked]`), destructive commands (`rm -rf`, `git reset --hard`, force push, `DROP TABLE`), and outbound network calls (`curl`, `ssh`, `git push`, publish, web fetch) with distinct host count.
- For `--share` or `--share --markdown`, return the output verbatim inside a plain code block.
- Note static-analysis boundaries when relevant: `ward` parses compound shell commands (`&&`, `||`, `;`, `|`), `bash -c` subshells, and file redirections (`>`, `>>`, `<`) while skipping heredoc bodies; actions hidden inside external scripts or runtime `eval` expansion are outside static log analysis.
