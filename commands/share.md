---
description: Generate a 5-line anonymous ward audit summary ready to share (no paths or secrets)
argument-hint: "[--days N] [--since-last]"
---

Run `ward audit --share $ARGUMENTS` using Bash to generate a 5-line shareable summary containing only counts and the GitHub install link (no file paths, hostnames, or raw secret values).

- If `ward` is not installed yet on Apple Silicon macOS, offer to install it via `brew install whereisdw/ward/ward` or `curl -fsSL https://github.com/whereisdw/ward/releases/latest/download/install.sh | sh`, then re-run `ward audit --share $ARGUMENTS`.
- Return the exact 5-line output verbatim inside a plain code block so the user can copy and share it in one step without adding any file paths, hostnames, or raw secrets.
