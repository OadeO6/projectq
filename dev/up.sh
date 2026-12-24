#!/usr/bin/env bash
# `make up`: starts the local setup, or brings it up to date. Safe to run again: secrets and data are kept.
# A second git worktree on this machine takes a slot of its own the first time: make up SLOT=1 (0 to 4; 20 ports each).
. "$(dirname "$0")/common.sh"
mkdir -p "$RUN"

if [ ! -s "$ENV" ]; then
  slot=${SLOT:-0}
  [[ $slot =~ ^[0-4]$ ]] || { echo "SLOT is 0 to 4" >&2; exit 1; }
  p=$((18100 + 20 * slot))
  # Data made with other passwords would only show up later, as a login that fails.
  if docker volume inspect "projectq-dev-${slot}_pg" >/dev/null 2>&1; then
    echo "slot $slot already has data that this folder did not make. Another worktree uses it? Then: make up SLOT=$(((slot + 1) % 5))" >&2
    echo "If nobody needs that data: docker compose -p projectq-dev-$slot down --volumes" >&2
    exit 1
  fi
  secret() { openssl rand -hex 20; }
  (umask 077; cat > "$ENV" <<EOF
# Made by dev/up.sh for this machine only. Never committed.
DEV_NAME=projectq-dev-$slot
PUBLIC_PORT=$p
INTERNAL_PORT=$((p + 1))
PG_PORT=$((p + 2))
HATCHET_GRPC_PORT=$((p + 3))
HATCHET_API_PORT=$((p + 4))
DATABASE_PASSWORD=$(secret)
HATCHET_PG_PASSWORD=$(secret)
HATCHET_ADMIN_PASSWORD=Dev1$(secret)
EOF
)
fi
set -a; . "$ENV"; set +a

compose up -d --quiet-pull --wait pg hatchet-pg
compose up -d --quiet-pull hatchet-engine hatchet-dashboard

# One token per role, holding only what the role needs (docs/security.md). Hatchet accepts them as soon as they are made.
token() { # name, capabilities
  compose run --rm --no-deps -T hatchet-setup /hatchet/hatchet-admin token create --config /hatchet/config --name "$1" --capabilities "$2" --expiresIn 8760h | tail -1
}
if [ -z "${HATCHET_CONTROL_TOKEN:-}" ]; then
  control=$(token control runs:trigger,runs:read,runs:manage) # manage: cancel and replay
  worker=$(token workers worker)
  case "$control$worker" in ey*ey*) ;; *) echo "Hatchet gave no token; see: docker logs $DEV_NAME-hatchet-setup-1" >&2; exit 1 ;; esac
  printf 'HATCHET_CONTROL_TOKEN=%s\nHATCHET_WORKER_TOKEN=%s\n' "$control" "$worker" >> "$ENV"
  set -a; . "$ENV"; set +a
fi

# The backend's settings, as environment variables; the secrets as files (backend/internal/config/config.go).
(umask 077; mkdir -p "$RUN/secrets"
printf '%s' "$DATABASE_PASSWORD" > "$RUN/secrets/database_password"
printf '%s' "$HATCHET_CONTROL_TOKEN" > "$RUN/secrets/hatchet_control_token"
printf '%s' "$HATCHET_WORKER_TOKEN" > "$RUN/secrets/hatchet_worker_token")
cat > "$RUN/backend.env" <<EOF
LISTEN_PUBLIC=127.0.0.1:$PUBLIC_PORT
LISTEN_INTERNAL=127.0.0.1:$INTERNAL_PORT
DATABASE_ADDRESS=127.0.0.1:$PG_PORT
DATABASE_NAME=projectq
DATABASE_USER=projectq
DATABASE_PASSWORD_FILE=$PWD/$RUN/secrets/database_password
HATCHET_TOKEN_FILE=$PWD/$RUN/secrets/hatchet_control_token
HATCHET_TLS=false
STORAGE_CREDENTIALS_FILE=$HOME/.env.r2
STORAGE_BUCKET=projectq-dev
EOF

# The backend runs here and not in a container: the R2 credentials file is replaced when the owner rotates it (R33), and
# a container that mounts one file keeps reading the file it was started with.
(cd backend && go build -o "../$RUN/server.new" ./cmd/server)
stop_backend
mv "$RUN/server.new" "$RUN/server"
mapfile -t settings < "$RUN/backend.env"
env -i "${settings[@]}" "$RUN/server" migrate
env -i "${settings[@]}" setsid nohup "$PWD/$RUN/server" >> "$RUN/backend.log" 2>&1 < /dev/null &
echo $! > "$RUN/backend.pid"

# Up means ready: every dependency answers, not only the program.
for _ in $(seq 60); do
  [ "$(curl -s -o "$RUN/readyz.json" -w '%{http_code}' "http://127.0.0.1:$INTERNAL_PORT/readyz")" = 200 ] && break
  backend_pid >/dev/null || { echo "the backend stopped:" >&2; tail -5 "$RUN/backend.log" >&2; exit 1; }
  sleep 1
done
cat "$RUN/readyz.json"; echo
curl -sf -o /dev/null "http://127.0.0.1:$INTERNAL_PORT/readyz" || { echo "not ready after a minute: see $RUN/backend.log" >&2; exit 1; }
cat <<EOF
API          http://127.0.0.1:$PUBLIC_PORT/healthz
Internal     http://127.0.0.1:$INTERNAL_PORT/readyz
Hatchet      http://127.0.0.1:$HATCHET_API_PORT   (dev@projectq.invalid, password in dev/.env)
Log          $RUN/backend.log
EOF
