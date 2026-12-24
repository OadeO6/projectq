#!/usr/bin/env bash
# Fetches golangci-lint, pinned by version and checksum, to the path given. Its authors advise against building it with
# `go install`. To update: the new version, and its lines of golangci-lint-<version>-checksums.txt.
set -euo pipefail
version=2.16.0
case "$(uname -s)-$(uname -m)" in
  Linux-x86_64)  build=linux-amd64  sum=9bb2f6f4a1d527a30f4dbf185efcb6435e86578f3bef62eb0a476467ca15e758 ;;
  Linux-aarch64) build=linux-arm64  sum=528fd13315d32c624407cbd1f8e0193cbb469c3911ff5c998fbc5a40091e1066 ;;
  Darwin-arm64)  build=darwin-arm64 sum=8f3104e0d219eab74e020263cc3b7a19f5b8868bbf4778ccce2eaaa86bfe5bcf ;;
  *) echo "no pinned golangci-lint for $(uname -sm): add its checksum to $0" >&2; exit 1 ;;
esac
name=golangci-lint-$version-$build
mkdir -p "$(dirname "$1")"
curl -fsSL -o "$1.tar.gz" "https://github.com/golangci/golangci-lint/releases/download/v$version/$name.tar.gz"
echo "$sum  $1.tar.gz" | sha256sum --check --quiet
tar -xzf "$1.tar.gz" -O "$name/golangci-lint" > "$1.new"
chmod +x "$1.new"
mv "$1.new" "$1"
