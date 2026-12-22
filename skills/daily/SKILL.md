---
name: daily
description: Run a daily --since-last ward check for new agent risks since your previous check
argument-hint: "[--json] [--share] [--markdown]"
---

Run `ward audit --since-last $ARGUMENTS` using Bash to check only new secret-file hits, live-looking secrets (`[masked]`), destructive commands, and network calls since your previous local checkpoint (`~/.local/state/ward/last-audit.json`).

- Share daily check-in (`/ward:daily --share` or `/ward:daily --share --markdown`): runs `ward audit --share --since-last` (plus `--markdown` for a Markdown table) to generate an anonymous shareable summary including your 7-day check count (`checked N/7 days`, no file paths, hostnames, or raw secret values); return the output verbatim inside a plain code block so the user can copy and share it in one step.
- If `ward` is not installed yet, install it by platform and then re-run `ward audit --since-last $ARGUMENTS`: on Apple Silicon macOS, run `curl -fsSL https://github.com/whereisdw/ward/releases/latest/download/install.sh | sh` (or `brew install whereisdw/ward/ward`); on other platforms (Intel Mac, Linux), run `cargo install --git https://github.com/whereisdw/ward`.
- Summarize any new risks (or confirm zero new risks cleanly) and report the 7-day check count without exposing raw secret values.
