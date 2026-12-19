---
description: Run a read-only ward audit on local Claude Code and Codex session logs
argument-hint: "[--days N] [--json]"
---

Run `ward audit $ARGUMENTS` using Bash to count secret files named, live-looking secrets in context (always `[masked]`), destructive commands, and network calls across local Claude Code and Codex session logs.

- If `ward` is not installed yet on Apple Silicon macOS, offer to install it via `brew install whereisdw/ward/ward` or `curl -fsSL https://github.com/whereisdw/ward/releases/latest/download/install.sh | sh`, then re-run `ward audit $ARGUMENTS`.
- Present the counts and latest masked examples clearly without exposing raw secret values.
