#!/usr/bin/env bash
# `make down` stops the local setup and keeps its data. `make reset` (down.sh --data) deletes its data and secrets too.
. "$(dirname "$0")/common.sh"
stop_backend
[ -s "$ENV" ] || { echo "nothing to stop: no dev/.env"; exit 0; }
if [ "${1:-}" = --data ]; then
  compose down --volumes
  rm -rf "$ENV" "$RUN"
else
  compose down
fi
