---
description: Run a daily --since-last ward check for new agent risks since your previous check
argument-hint: "[--json] [--share] [--markdown]"
---

Run `ward audit --since-last $ARGUMENTS` using Bash to check only new secret-file hits, live-looking secrets (`[masked]`), destructive commands, and network calls since your previous local checkpoint (`~/.local/state/ward/last-audit.json`).

- If `ward` is not installed yet on Apple Silicon macOS, run the 1-line installer `curl -fsSL https://github.com/whereisdw/ward/releases/latest/download/install.sh | sh` (or `brew install whereisdw/ward/ward`), then re-run `ward audit --since-last $ARGUMENTS`.
- Summarize any new risks (or confirm zero new risks cleanly) and report the 7-day check count without exposing raw secret values.
