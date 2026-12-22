---
name: audit
description: Run a read-only ward audit on local Claude Code and Codex session logs
argument-hint: "[--days N] [--since-last] [--share] [--markdown] [--json]"
---

Run `ward audit $ARGUMENTS` using Bash to count secret files named, live-looking secrets in context (always `[masked]`), destructive commands, and network calls across local Claude Code and Codex session logs.

- Daily delta check (`/ward:audit --since-last` or `/ward:daily`): runs `ward audit --since-last` to show only new risks since your previous local checkpoint (`~/.local/state/ward/last-audit.json`) along with your 7-day check count (`checked N/7 days`).
- Anonymous sharing (`/ward:audit --share`, `/ward:audit --share --markdown`, or `/ward:share`): runs `ward audit --share` (optionally with `--markdown` for a Markdown table and/or `--since-last` to include `checked N/7 days`, with no file paths, hostnames, or raw secret values) and returns the output verbatim inside a plain code block.
- If `ward` is not installed yet, install it by platform and then re-run `ward audit $ARGUMENTS`: on Apple Silicon macOS, run `curl -fsSL https://github.com/whereisdw/ward/releases/latest/download/install.sh | sh` (or `brew install whereisdw/ward/ward`); on other platforms (Intel Mac, Linux), run `cargo install --git https://github.com/whereisdw/ward`.
- Present the counts and latest masked examples clearly without exposing raw secret values.
