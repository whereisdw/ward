# ward

**See what your AI coding agents already did on your Mac.**

[Landing page](https://whereisdw.github.io/ward/) · [Install](#install-apple-silicon-macos) · [Claude Code plugin](#claude-code-plugin) · [Raycast Store](https://raycast.com/dawon_lee/ward-audit) · [crates.io](https://crates.io/crates/ward-audit)

![ward — read-only local audit for Claude Code and Codex session logs on macOS](docs/og-card.png)

```sh
brew install whereisdw/ward/ward
ward audit
```

Apple Silicon Macs only. `brew` does not run an audit for you, so run `ward audit` next. Without Homebrew, run `curl -fsSL https://github.com/whereisdw/ward/releases/latest/download/install.sh | sh` (no sudo, runs your first audit right away — [Inspect install.sh](https://github.com/whereisdw/ward/blob/main/install.sh)).

Claude Code and Codex run shell commands, read files and fetch URLs for you all day. `ward audit` reads their local session logs (typical local history runs in seconds; large multi-hundred-session logs take ~10–20s) and counts:

- agent actions that read or wrote a **secret file** (`~/.ssh`, `.env`, cloud credentials, keychain)
- **live-looking secrets sent to the model** (API keys and private keys inside tool input or output)
- **destructive commands** (`rm -rf`, `git reset --hard`, force push, `DROP TABLE`)
- commands that **reached the network** (curl, ssh, git push, npm install, web fetch) and how many hosts

```
ward audit · last 7 days · 412 sessions · 18,204 agent actions (Claude Code 15,911 · Codex 2,293) · 19.9s
Read-only. Nothing left this Mac.

  ✗     37  agent actions that read or wrote a secret file (~/.ssh, .env, cloud credentials, keychain)
  ✗      4  live-looking secrets sent to the model   (API keys / private keys in tool input or output)
  !     61  destructive commands                     (rm -rf, reset --hard, force push, DROP TABLE)
  !    904  commands that reached the network        (curl, ssh, git push, publish, web fetch · 58 hosts)

  live-looking secrets sent to the model — latest 4:
    2026-12-17  Claude Code  AWS key appeared in tool output [masked]
    ...
```

`ward audit` is **read-only** during a scan (~2.5 MB single Rust binary): no network, no telemetry, and API keys, private keys and passwords in common forms are printed as `[masked]`. The only local writes are one `PATH` line in `~/.zshrc` (or your shell profile) during `curl` install, a tool entry in `~/.config/mise/config.toml` with `mise use -g`, and `~/.local/state/ward/last-audit.json` with `--since-last`.

## Install (Apple Silicon macOS)

Without Homebrew (`~/.local/bin/ward`, no sudo, checksum verified):

```sh
curl -fsSL https://github.com/whereisdw/ward/releases/latest/download/install.sh | sh
```

Or with mise (mise 2026.12.18 or newer): `mise use -g aqua:whereisdw/ward`

Then run:

```sh
ward audit                   # last 7 days (read-only)
ward audit --days 30         # longer window
ward audit --since-last      # only new risks since your last check (saves local checkpoint)
ward audit --share           # 5-line shareable summary (counts + install link, no paths or secrets)
ward audit --share --markdown # masked Markdown table for GitHub, Reddit, or blogs
ward audit --json            # counts only, for scripts
```

Local writes outside the scan: `curl` install adds one `PATH` line to `~/.zshrc` (or your shell profile), `mise use -g` adds a tool entry to `~/.config/mise/config.toml`, and `--since-last` saves a small checkpoint (timestamp, counts, and recent check dates — no secrets or paths) to `~/.local/state/ward/last-audit.json`.

### Share a 5-line anonymous summary

Copy a safe 5-line summary (or a Markdown table with `--markdown`) straight to your clipboard on macOS — combine with `--since-last` to include your 7-day check count (`checked N/7 days`):

```sh
ward audit --share | pbcopy
ward audit --share --since-last | pbcopy
ward audit --share --markdown | pbcopy
```

Example output (counts and install link only — no file paths, hostnames, or raw secret values):

```
ward audit (last 7 days) · 412 sessions · 18,204 agent actions
  37 secret-file hits · 4 live-looking secrets sent to model
  61 destructive commands · 904 network commands (58 hosts)
  Read-only local scan · no paths or secrets included
  Install: https://github.com/whereisdw/ward
```

Other platforms (Intel Mac, Linux, or with Rust): `cargo install --git https://github.com/whereisdw/ward` — the command is still `ward`.

### Claude Code plugin
```sh
/plugin marketplace add whereisdw/ward
/plugin install ward@ward
```

Then run `/ward:audit` (or `/ward:audit --days 30`), `/ward:daily` (`--since-last` daily check for new risks since your last checkpoint), or `/ward:share` (5-line anonymous summary or `--markdown` table, no paths or secrets) inside Claude Code.

### Codex plugin
Install the local `ward` CLI first, then use the repository root [`.codex-plugin/plugin.json`](.codex-plugin/plugin.json) (`name=ward-audit`, `skills=./skills/`, `capabilities=["Read"]`; read-only, zero network calls, `[masked]` secrets) or install `skills/ward-audit` (running `ward` inside Codex returns the local summary to your chat; run `ward audit` directly in your terminal for strictly offline output):
```sh
tmp="$(mktemp -d)" && git clone --depth 1 https://github.com/whereisdw/ward "$tmp/ward" && mkdir -p "${CODEX_HOME:-$HOME/.codex}/skills" && cp -R "$tmp/ward/skills/ward-audit" "${CODEX_HOME:-$HOME/.codex}/skills/" && rm -rf "$tmp"
```

### Raycast extension

Install the ward CLI first (`brew install whereisdw/ward/ward`, the `curl` installer, or Cargo at `~/.cargo/bin/ward` — detected automatically; if you installed via `mise`, symlink `ward` to `~/.local/bin/ward` first so Raycast detects it), then install the extension in one click from the [Raycast Store](https://raycast.com/dawon_lee/ward-audit). If the `ward` CLI is missing on first run, the extension opens a guided setup view instead of a raw `ENOENT` error, with copyable Homebrew (Apple Silicon) and Cargo (Intel Mac) install commands and a re-check action once installed.

For source or local development ([`whereisdw/raycast-ward`](https://github.com/whereisdw/raycast-ward)):
```sh
gh repo clone whereisdw/raycast-ward && cd raycast-ward && npm install && npm run dev
```

## What it reads

- `~/.claude/projects/**/*.jsonl` (Claude Code)
- `~/.codex/sessions/**/*.jsonl` (Codex)
- `~/.claude/history.jsonl` and `~/.codex/history.jsonl` (prompt history)
- `~/.codex/rules/default.rules` (Codex approval rules)
- `.claude/settings.local.json` in each working folder of the Claude Code sessions in the scan window
- `~/.local/state/ward/last-audit.json` (its own checkpoint, only with `--since-last`)

Not counted, because it is not an action: text inside here-docs (`cat > f <<EOF`), messages and prompts the agent wrote, public keys (`*.pub`, `~/.ssh/config`), key-shaped strings inside base64 or URL slugs, and AWS key ids in presigned URLs.

**Network commands counted:** `curl`, `ssh`, `git push`, publish, web fetch, plus plain package, git, GitHub and Docker commands like `git fetch`/`pull`/`clone`, `npm`/`pnpm`/`yarn`/`bun`/`pip`/`pip3`/`uv`/`cargo`/`brew` installs, `gh pr`/`issue`/`repo`/`api`/`run`/`release`, and `docker pull`/`push`.

**Chained shell commands & static scope:** `ward` splits compound shell commands on `&&`, `||`, `;`, and `|`, inspects `bash -c` subshells and file redirections (`>`, `>>`, `<`) for secret-file reads/writes and destructive flags, and skips heredoc bodies. Static log analysis only: `ward` inspects recorded session JSONL without executing commands, so actions hidden inside external scripts or runtime variable expansion (`eval`) are outside its scope.

Nothing else is read. Patterns are in [`src/main.rs`](src/main.rs); a false positive or a miss is a bug — please open an issue.

## FAQ

### Does ward send my session logs or secrets anywhere?

No. `ward audit` itself is read-only during a scan with zero network calls and zero telemetry — nothing leaves your Mac. API keys, private keys and passwords in common forms are printed as `[masked]`. The only local writes are one `PATH` line added to `~/.zshrc` (or your shell profile) during `curl` install, a tool entry in `~/.config/mise/config.toml` when installing via `mise use -g`, and a small local checkpoint (timestamp, counts, and recent check dates — no secrets or paths) written to `~/.local/state/ward/last-audit.json` when you run `--since-last`.

### Which AI coding agents and log files does ward audit?

`ward` reads Claude Code (`~/.claude/projects/**/*.jsonl`) and Codex (`~/.codex/sessions/**/*.jsonl`) session logs, `~/.claude/history.jsonl`, `~/.codex/history.jsonl`, `~/.codex/rules/default.rules`, and `.claude/settings.local.json` in each working folder of the Claude Code sessions in the scan window. With `--since-last` it also reads its own checkpoint, `~/.local/state/ward/last-audit.json`. Nothing else is read.

### How do I install ward on Apple Silicon macOS vs. Intel Mac or Linux?

Prebuilt binaries are provided for Apple Silicon macOS via `curl -fsSL https://github.com/whereisdw/ward/releases/latest/download/install.sh | sh` (checksum verified, no sudo), `brew install whereisdw/ward/ward`, or `mise use -g aqua:whereisdw/ward` (mise 2026.12.18 or newer). On Intel Mac, Linux, or any platform with Rust, build from source with `cargo install --git https://github.com/whereisdw/ward`.

## Guides

- [Claude Code session log audit guide](https://whereisdw.github.io/ward/claude-code-audit/)
- [OpenAI Codex CLI session log audit guide](https://whereisdw.github.io/ward/codex-audit/)
- [AI agent secret & .env leak check guide](https://whereisdw.github.io/ward/ai-agent-secret-leak-check/)
- [Claude Code plugin guide](https://whereisdw.github.io/ward/claude-code-plugin/)
- [Daily AI agent audit guide](https://whereisdw.github.io/ward/daily-ai-agent-audit/)
- [AI agent destructive command & network audit guide](https://whereisdw.github.io/ward/ai-agent-command-network-audit/)
- [Raycast extension AI agent audit guide](https://whereisdw.github.io/ward/raycast-ai-agent-audit/)
- [Homebrew & CLI JSON/Markdown audit automation guide](https://whereisdw.github.io/ward/homebrew-cli-json-audit/)
- [Local-only & read-only privacy AI agent audit guide](https://whereisdw.github.io/ward/ai-agent-privacy-read-only-audit/)
- [Linux & Intel Mac (Rust Cargo) AI agent audit guide](https://whereisdw.github.io/ward/linux-intel-mac-cargo-audit/)
- [Session log audit vs. static config & hooks guide](https://whereisdw.github.io/ward/session-log-audit-vs-config-hooks/)
- [mise & Aqua registry AI agent audit install guide](https://whereisdw.github.io/ward/mise-aqua-ai-agent-audit/)
- [Claude Code .claude/settings.local.json & Codex default.rules audit guide](https://whereisdw.github.io/ward/claude-code-settings-local-audit/)
- [Overnight Claude Code & Codex audit guide (--since-last & --share)](https://whereisdw.github.io/ward/claude-code-overnight-audit/)
- [macOS Keychain access audit guide (Claude Code & Codex)](https://whereisdw.github.io/ward/macos-keychain-ai-agent-audit/)
- [AI agent destructive command audit guide (rm -rf, git push --force, git reset --hard)](https://whereisdw.github.io/ward/ai-agent-destructive-command-audit/)
- [Claude Code & Codex JSONL session log locations, schema & local audit guide](https://whereisdw.github.io/ward/claude-codex-session-jsonl-audit/)
- [Auto-masked ([masked]) Markdown audit report sharing guide (ward audit --share & --since-last)](https://whereisdw.github.io/ward/ai-agent-share-markdown-report/)
- [OpenAI Codex plugin & ward-audit skill guide](https://whereisdw.github.io/ward/codex-plugin/)
- [cargo-binstall (crates.io ward-audit) prebuilt Apple Silicon install & audit guide](https://whereisdw.github.io/ward/cargo-binstall-rust-ai-agent-audit/)

## What's next (planned)

`audit` is read-only and shows what already happened. Planned future work includes a kernel sandbox around the agent, a secret-free environment, an allow-list for network hosts, and fast undo for file edits.
`ward` is free (MIT). Running overnight agent sessions on a MacBook? Our separate Mac app [Lidnight Pro](https://lidnight.app/en/buy/?from=ward-audit) keeps it awake with the lid closed (one-time purchase; 50% off until Jan 16, 2027, 17:00 KST / 08:00 UTC; hide the CLI tip with `WARD_NO_PROMO=1`, `--no-promo`, or `WARD_NO_TIPS=1`).

## License

MIT
