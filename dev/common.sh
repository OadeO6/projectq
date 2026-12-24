# Read by the other scripts here: where things are, and how Compose is called.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
ENV=dev/.env RUN=dev/run
compose() { docker compose --env-file "$ENV" -f dev/compose.yml "$@"; }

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
