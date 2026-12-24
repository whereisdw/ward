# ward-audit

Read-only local audit of Claude Code (`~/.claude/projects/**/*.jsonl`, `~/.claude/history.jsonl`) and OpenAI Codex CLI (`~/.codex/sessions/**/*.jsonl`, `~/.codex/history.jsonl`, `~/.codex/rules/default.rules`) files using the `ward` CLI.

Counts four risk categories from your local session history:
- Secret-file reads (`~/.ssh`, `.env`, cloud credentials, keychain)
- Live-looking secrets sent to the model (always printed as `[masked]`)
- Destructive commands (`rm -rf`, `git reset --hard`, force push, `DROP TABLE`)
- Outbound network calls (HTTP clients, remote SSH, git pushes, package publishes, and web fetches) with distinct host count

## Prerequisites

Install the `ward` CLI beforehand if it is not already on your `PATH`. See the [installation instructions](https://github.com/whereisdw/ward#install) for Apple Silicon macOS (Homebrew or prebuilt binary) and Intel Mac / Linux (build from source with Cargo).

## Usage

Ask Claude to audit your AI coding agent session logs, or run the `ward-audit` skill directly:
- Standard 30-day audit: `ward audit`
- Shorter window: `ward audit --days 7`
- Daily delta check: `ward audit --since-last`
- Anonymous 5-line shareable summary (counts only, no file paths or secrets): `ward audit --share`
- Anonymous Markdown table summary: `ward audit --share --markdown`
- Machine-readable JSON counts: `ward audit --json`

## Privacy & local write disclosure

Full details: [Privacy](https://whereisdw.github.io/ward/ai-agent-privacy-read-only-audit/).

- **Local read-only scan:** `ward audit` only reads local Claude Code (`~/.claude/projects/**/*.jsonl`, `~/.claude/history.jsonl`) and Codex (`~/.codex/sessions/**/*.jsonl`, `~/.codex/history.jsonl`, `~/.codex/rules/default.rules`) files when present. It never modifies logs, repositories, or agent settings, never executes commands from the logs, and makes zero network calls or telemetry requests.
- **Masked secrets:** Matched API keys and private keys are always rendered as `[masked]`.
- **Local writes:** Installing `ward` writes the CLI binary to your Homebrew prefix or `~/.cargo/bin/ward` (plus Cargo's build cache when built from source). Running `ward audit --since-last` writes a small local checkpoint at `~/.local/state/ward/last-audit.json` (timestamp, counts, and recent check dates — no file paths or secrets).
- **AI chat output disclosure:** When this plugin runs `ward` inside an AI agent tool call, the command's stdout enters your current chat session with your AI provider. For strictly offline output, run `ward audit` directly in your local terminal.
- **Static-analysis scope:** `ward` parses compound shell pipelines, inline subshells, and file redirections while skipping heredoc bodies; actions hidden inside external scripts or runtime dynamic expansion are outside static log analysis.

## License

MIT — see [LICENSE](LICENSE).
