#!/bin/sh
# ward installer — Apple Silicon macOS. No sudo; installs to ~/.local/bin.
set -eu
case "$(uname -s)-$(uname -m)" in
  Darwin-arm64) asset=ward-darwin-arm64.tar.gz ;;
  *) echo "ward: prebuilt binary is Apple Silicon macOS only for now. Build from source: cargo install --git https://github.com/whereisdw/ward" >&2; exit 1 ;;
esac
echo "Downloading ward ($asset)..." >&2
base=https://github.com/whereisdw/ward/releases/latest/download
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
curl -fsSL "$base/$asset" -o "$tmp/$asset"
curl -fsSL "$base/$asset.sha256" -o "$tmp/sum"
echo "Verifying checksum..." >&2
want=$(cut -d' ' -f1 "$tmp/sum"); got=$(shasum -a 256 "$tmp/$asset" | cut -d' ' -f1)
[ "$want" = "$got" ] || { echo "ward: checksum mismatch, not installing" >&2; exit 1; }
echo "Installing ward to ~/.local/bin/ward..." >&2
mkdir -p "$HOME/.local/bin"
tar -xzf "$tmp/$asset" -C "$tmp"
install -m 0755 "$tmp/ward" "$HOME/.local/bin/ward"
echo "ward installed: $HOME/.local/bin/ward"
path_updated_rc=""
case ":$PATH:" in
  *":$HOME/.local/bin:"*) ;;
  *)
    path_line='export PATH="$HOME/.local/bin:$PATH"'
    case "${SHELL:-}" in
      */bash)
        if [ -f "$HOME/.bashrc" ] && [ ! -f "$HOME/.bash_profile" ]; then
          rc_file="$HOME/.bashrc"
        else
          rc_file="$HOME/.bash_profile"
        fi
        ;;
      */zsh|"")
        rc_file="$HOME/.zshrc"
        ;;
      *)
        rc_file="$HOME/.profile"
        ;;
    esac
    if ! grep -Fqx "$path_line" "$rc_file" 2>/dev/null; then
      if [ -f "$rc_file" ] && [ -s "$rc_file" ] && [ -n "$(tail -c 1 "$rc_file")" ]; then
        printf '\n' >> "$rc_file"
      fi
      printf '%s\n' "$path_line" >> "$rc_file"
    fi
    path_updated_rc="$rc_file"
    ;;
esac
if [ "${WARD_SKIP_AUDIT:-0}" != "1" ]; then
  "$HOME/.local/bin/ward" audit
  echo "Next — daily delta check: ward audit --since-last" >&2
  echo "Share — anonymous 5-line summary (no paths or secrets): ward audit --share | pbcopy" >&2
fi
if [ -n "$path_updated_rc" ]; then
  rc_display="~/${path_updated_rc#"$HOME/"}"
  echo "PATH updated in $rc_display — open a new terminal or run: source $rc_display" >&2
fi
