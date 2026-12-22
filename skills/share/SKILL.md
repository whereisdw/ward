---
name: share
description: Generate an anonymous ward audit summary ready to share (5-line plain text or --markdown table, no paths or secrets)
argument-hint: "[--markdown] [--days N] [--since-last]"
---

Run `ward audit --share $ARGUMENTS` using Bash to generate an anonymous shareable summary containing only counts and the GitHub install link (no file paths, hostnames, or raw secret values).

- Default (`/ward:share`): prints a 5-line plain summary for X, Slack, or chat.
- Daily check-in (`/ward:share --since-last`): runs `ward audit --share --since-last` (optionally with `--markdown`) to share only new risks since your last checkpoint along with your 7-day check count (`checked N/7 days`).
- Markdown table (`/ward:share --markdown`): runs `ward audit --share --markdown` to print a masked Markdown summary table ready for GitHub, Reddit, or blogs.
- If `ward` is not installed yet, install it by platform and then re-run `ward audit --share $ARGUMENTS`: on Apple Silicon macOS, run `curl -fsSL https://github.com/whereisdw/ward/releases/latest/download/install.sh | sh` (or `brew install whereisdw/ward/ward`); on other platforms (Intel Mac, Linux), run `cargo install --git https://github.com/whereisdw/ward`.
- Return the exact output verbatim inside a plain code block so the user can copy and share it in one step without adding any file paths, hostnames, or raw secrets.
