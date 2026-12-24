# Read by the other scripts here: where things are, and how Compose is called.
set -euo pipefail
# What the caller's shell happens to export must not decide which setup is meant: Compose lets it win over dev/.env, and
# `make reset` would then delete another setup's data.
unset CDPATH ${!COMPOSE_@} ${!DEV_@} ${!DATABASE_@} ${!HATCHET_@} ${!TRACES_@} PUBLIC_PORT INTERNAL_PORT PG_PORT
cd "$(dirname "${BASH_SOURCE[0]}")/.."
ENV=dev/.env RUN=dev/run
compose() { docker compose --env-file "$ENV" -f dev/compose.yml "$@"; }

# One at a time on this machine, whichever worktree: two first runs would take the same slot.
exec 9>> "/tmp/projectq-dev-$(id -u).lock"
flock --nonblock 9 || { echo "waiting for another make up, down or reset to end"; flock 9; }

# The backend's process, if it is ours and alive. The pid alone could by now belong to somebody else's process.
backend_pid() {
  local pid
  pid=$(cat "$RUN/backend.pid" 2>/dev/null) || return 1
  [ "$(readlink "/proc/$pid/exe" 2>/dev/null | sed 's/ (deleted)$//')" = "$PWD/$RUN/server" ] && echo "$pid"
}
stop_backend() {
  local pid
  pid=$(backend_pid) || return 0
  kill "$pid"
  for _ in $(seq 100); do backend_pid >/dev/null || break; sleep 0.1; done
  if backend_pid >/dev/null; then echo "the backend (pid $pid) did not stop within 10 s" >&2; return 1; fi
  rm -f "$RUN/backend.pid"
}
