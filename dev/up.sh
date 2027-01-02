#!/usr/bin/env bash
# `make up`: starts the local setup, or brings it up to date. Safe to run again: secrets and data are kept.
# A second git worktree on this machine takes a slot of its own the first time: make up SLOT=1 (0 to 4; 20 ports each).
. "$(dirname "$0")/common.sh"
mkdir -p "$RUN"
dev/engine1.sh
# What `render` divides translations by: 50 MB each, and not in git (tests/parity/make_sources.py, docs/licences.md).
SOURCES=${ENGINE_SOURCES:-$HOME/projectq-engine-sources-2}
if [ -e "$SOURCES/sources.json" ]; then ln -sfn "$SOURCES" "$RUN/sources"
else echo "no translations in $SOURCES: the tests with real ones are left out (set ENGINE_SOURCES)" >&2; fi
# What `listen` hears with: 3.8 GB, and not in git either (tests/parity/make_models.py).
MODELS=${ENGINE_MODELS:-$HOME/projectq-engine-models-5}
if [ -e "$MODELS/models.json" ]; then ln -sfn "$MODELS" "$RUN/models"
else echo "no models in $MODELS: the test with real ones is left out (set ENGINE_MODELS)" >&2; fi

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
  (umask 077; cat > "$ENV.new" <<EOF
# Made by dev/up.sh for this machine only. Never committed.
SLOT=$slot
DEV_NAME=projectq-dev-$slot
PUBLIC_PORT=$p
INTERNAL_PORT=$((p + 1))
PG_PORT=$((p + 2))
HATCHET_GRPC_PORT=$((p + 3))
HATCHET_API_PORT=$((p + 4))
TRACES_PORT=$((p + 5))
TRACES_UI_PORT=$((p + 6))
DATABASE_PASSWORD=$(secret)
HATCHET_PG_PASSWORD=$(secret)
HATCHET_ADMIN_PASSWORD=Dev1$(secret)
EOF
)
  # The data's volume first, then the file that says it is ours: stopped in between, the slot counts as taken.
  docker compose --env-file "$ENV.new" -f dev/compose.yml create --quiet-pull pg
  mv "$ENV.new" "$ENV"
elif [ -n "${SLOT:-}" ] && ! grep -qx "SLOT=$SLOT" "$ENV"; then
  echo "this folder has slot $(sed -n 's/^SLOT=//p' "$ENV") already. To change it: make reset, which deletes its data, then make up SLOT=$SLOT" >&2
  exit 1
fi
set -a; . "$ENV"; set +a
if [ -z "${TRACES_PORT:-}" ]; then # made before there was a trace receiver
  printf 'TRACES_PORT=%s\nTRACES_UI_PORT=%s\n' $((PUBLIC_PORT + 5)) $((PUBLIC_PORT + 6)) >> "$ENV"
  set -a; . "$ENV"; set +a
fi

compose up -d --quiet-pull --wait pg hatchet-pg
compose up -d --quiet-pull hatchet-engine hatchet-dashboard jaeger

# One token per role, holding only what the role needs (docs/security.md). Hatchet accepts them as soon as they are made.
token() { # its name in dev/.env, its name in Hatchet, its capabilities
  [ -z "${!1:-}" ] || return 0
  local made
  made=$(compose run --rm --no-deps -T hatchet-setup /hatchet/hatchet-admin token create --config /hatchet/config --name "$2" --capabilities "$3" --expiresIn 8760h | tail -1)
  case "$made" in ey*.*.*) ;; *) echo "Hatchet gave no token for $2; see: docker logs $DEV_NAME-hatchet-setup-1" >&2; exit 1 ;; esac
  printf '# Valid for a year. To renew it: take out the next line and run make up.\n%s=%s\n' "$1" "$made" >> "$ENV"
}
token HATCHET_CONTROL_TOKEN control runs:trigger,runs:read,runs:manage # manage: cancel and replay
token HATCHET_WORKER_TOKEN workers worker
set -a; . "$ENV"; set +a

# The key of the API, and one for each node that this machine may run: who may call us (backend/internal/keys).
if [ -z "${API_KEY:-}" ]; then
  echo "API_KEY=pq_dev_$(openssl rand -hex 16)" >> "$ENV"
  set -a; . "$ENV"; set +a
fi
NODES="light-1 light-2 cpu-1 cpu-2"
listed() { printf '%s %s\n' "$1" "$(printf '%s' "$2" | sha256sum | cut -d' ' -f1)"; } # a name and its key, as the backend reads them

# The backend's settings, as environment variables; the secrets as files (backend/internal/config/config.go).
(umask 077; mkdir -p "$RUN/secrets"
printf '%s' "$API_KEY" > "$RUN/secrets/api_key"
listed dev "$API_KEY" > "$RUN/secrets/callers.new"
for node in $NODES; do
  [ -s "$RUN/secrets/node_$node" ] || openssl rand -hex 32 | tr -d '\n' > "$RUN/secrets/node_$node"
  listed "$node" "$(cat "$RUN/secrets/node_$node")"
done > "$RUN/secrets/nodes.new"
# In one step each: the backend that still runs reads them at every request, and must never see half a list.
mv "$RUN/secrets/callers.new" "$RUN/secrets/callers"
mv "$RUN/secrets/nodes.new" "$RUN/secrets/nodes"
printf '%s' "$DATABASE_PASSWORD" > "$RUN/secrets/database_password"
printf '%s' "$HATCHET_CONTROL_TOKEN" > "$RUN/secrets/hatchet_control_token"
printf '%s' "$HATCHET_WORKER_TOKEN" > "$RUN/secrets/hatchet_worker_token")
cat > "$RUN/backend.env" <<EOF
BUILD=$(git describe --always --dirty)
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
TRACES_ENDPOINT=http://127.0.0.1:$TRACES_PORT/v1/traces
KEYS_CALLERS_FILE=$PWD/$RUN/secrets/callers
KEYS_NODES_FILE=$PWD/$RUN/secrets/nodes
EOF

# The backend runs here and not in a container: the R2 credentials file is replaced when the owner rotates it (R33), and
# a container that mounts one file keeps reading the file it was started with.
(cd backend && go build -o "../$RUN/server.new" ./cmd/server)
stop_backend
if curl -s -o /dev/null -m 2 "http://127.0.0.1:$INTERNAL_PORT/healthz"; then
  echo "something else answers on port $INTERNAL_PORT, perhaps an older backend of this folder: ss -ltnp | grep $INTERNAL_PORT" >&2
  exit 1
fi
mv "$RUN/server.new" "$RUN/server"
mapfile -t settings < "$RUN/backend.env"
env -i "${settings[@]}" "$RUN/server" migrate
env -i "${settings[@]}" setsid nohup "$PWD/$RUN/server" >> "$RUN/backend.log" 2>&1 < /dev/null 9>&- & # 9: it must not keep the lock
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
API          http://127.0.0.1:$PUBLIC_PORT/v1/   (its key: $RUN/secrets/api_key)
Docs         http://127.0.0.1:$INTERNAL_PORT/docs/
Internal     http://127.0.0.1:$INTERNAL_PORT/readyz and /metrics
Traces       http://127.0.0.1:$TRACES_UI_PORT
Hatchet      http://127.0.0.1:$HATCHET_API_PORT   (dev@projectq.invalid, password in dev/.env)
Log          $RUN/backend.log
EOF
