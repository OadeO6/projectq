#!/usr/bin/env bash
# Lays out engine1-fork in dev/run/engine1, at one commit, for the workers: it stands in for the engine package until M3
# (workers/src/projectq_workers/engine1). `make up` calls it. Its models and tables (6 GB) stay where they are, and are
# only read; what the engine remembers of the recordings it heard goes to dev/run/engine1/work.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
COMMIT=6948987e7d098282bcf5caf4dc0dae4086fe10ec
SOURCE=${ENGINE1_SOURCE:-$HOME/quran_exp/engine1-fork} TO=dev/run/engine1

[ "$(cat "$TO/COMMIT" 2>/dev/null)" != "$COMMIT" ] || exit 0
if [ ! -d "$SOURCE/data" ]; then
  echo "no engine1-fork in $SOURCE: the tests with the real engine are left out (set ENGINE1_SOURCE)" >&2
  exit 0
fi
rm -rf "$TO"
mkdir -p "$TO/work"
git -C "$SOURCE" archive "$COMMIT" quran_worker.py quran_timeline.py requirements-engine.txt tools qconsole bin | tar -x -C "$TO"
ln -s "$SOURCE/data" "$TO/data"
echo "$COMMIT" > "$TO/COMMIT" # last: what stopped halfway is made again
