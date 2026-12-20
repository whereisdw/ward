#!/bin/sh
# ward installer — Apple Silicon macOS. No sudo; installs to ~/.local/bin.
set -eu
case "$(uname -s)-$(uname -m)" in
  Darwin-arm64) asset=ward-darwin-arm64.tar.gz ;;
  *) echo "ward: prebuilt binary is Apple Silicon macOS only for now. Build from source: cargo install --git https://github.com/whereisdw/ward" >&2; exit 1 ;;
esac
base=https://github.com/whereisdw/ward/releases/latest/download
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
echo "Downloading ward ($asset)..." >&2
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
case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) echo "Add to PATH: export PATH=\"\$HOME/.local/bin:\$PATH\"" ;; esac
if [ "${WARD_SKIP_AUDIT:-0}" != "1" ]; then
  "$HOME/.local/bin/ward" audit
fi
