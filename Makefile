# Everything a developer runs. `make up`, then `make check`.
.DEFAULT_GOAL := help
# It could send the `cd` of a recipe into another worktree.
unexport CDPATH
.PHONY: help up down reset check go go-lint generated python python-engine python-parity python-rest python-lint imports generate

help: ## this list
	@grep -hE '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F ':.*## ' '{printf "  make %-10s %s\n", $$1, $$2}'

up: ## start the local setup: our Postgres, Hatchet, the backend (safe to run again)
	@dev/up.sh
down: ## stop it and keep its data
	@dev/down.sh
reset: ## stop it and delete its data and secrets
	@dev/down.sh --data

# The parts of the check do not depend on each other and run side by side; every one is run even when another fails.
check: ## every test and lint, against the local setup
	@$(MAKE) --no-print-directory --jobs=3 --keep-going --output-sync=target go go-lint generated python-engine python-parity python-rest python-lint imports
	@echo "check: everything passed"

# The tests use the dev Postgres, in databases of their own, and the dev Hatchet.
DEV = test -s dev/.env || { echo "no local setup: run 'make up' first"; exit 1; }; set -a; . ./dev/.env; set +a; \
	export TEST_DATABASE_URL="postgres://projectq:$$DATABASE_PASSWORD@127.0.0.1:$$PG_PORT/projectq" \
	TEST_HATCHET_TOKEN_FILE="$(CURDIR)/dev/run/secrets/hatchet_control_token" \
	TEST_HATCHET_WORKER_TOKEN_FILE="$(CURDIR)/dev/run/secrets/hatchet_worker_token"; \
	if [ -e dev/run/sources/sources.json ]; then export SOURCES="$(CURDIR)/dev/run/sources"; fi; \
	if [ -e dev/run/models/models.json ]; then export MODELS="$(CURDIR)/dev/run/models"; fi;
# -count=1: Go would reuse a result when only an example, the database or Hatchet changed, all outside its module.
# -race: Hatchet's SDK makes parts of its client at first use, without a lock.
# -timeout: only for a test that hangs. About 15 s are enough on a quiet machine, and many minutes on a server that is short of processor time.
# -p: packages at once. Each has many tests side by side, and all of them the one Postgres and the one Hatchet.
go:
	@$(DEV) cd backend && go test -race -count=1 -p 2 -timeout 30m ./...
python: python-engine python-parity python-rest
python-engine: .venv
	@$(DEV) uv run --quiet pytest packages/engine
python-parity: .venv
	@$(DEV) uv run --quiet pytest tests/parity
# Whatever is new and in neither of the two is run here.
python-rest: .venv
	@$(DEV) uv run --quiet pytest --ignore=packages/engine --ignore=tests/parity

GO_MODULES = backend packages/contracts
go-lint: .tools/golangci-lint
	@bad=$$(gofmt -l $(GO_MODULES)); test -z "$$bad" || { echo "not formatted (gofmt -w $(GO_MODULES)):"; echo "$$bad"; exit 1; }
	@for m in $(GO_MODULES); do (cd $$m && go vet ./... && $(CURDIR)/.tools/golangci-lint run --allow-serial-runners ./...) || exit 1; done
python-lint: .venv
	@uv run --quiet ruff format --check --quiet . && uv run --quiet ruff check --quiet . && uv run --quiet mypy --no-error-summary
imports: .venv
	@uv run --quiet lint-imports --no-cache > .tools/imports.log || { cat .tools/imports.log; exit 1; }

# Generated Go code: the API's from its contract, the database queries' from the SQL files and the migrations
# (backend/sqlc.yaml). What is committed must be what they give now.
OAPI = cd backend/internal/httpapi && $(CURDIR)/.tools/oapi-codegen -config oapi-codegen.yaml
API = $(CURDIR)/packages/contracts/openapi/api.json
SQLC = cd backend && $(CURDIR)/.tools/sqlc
generate: .tools/oapi-codegen .tools/sqlc ## write the generated code again, after changing a contract, a query or a migration
	@$(OAPI) -o api.gen.go $(API)
	@$(SQLC) generate
generated: .tools/oapi-codegen .tools/sqlc
	@$(OAPI) -o $(CURDIR)/.tools/api.gen.go $(API)
	@cmp -s .tools/api.gen.go backend/internal/httpapi/api.gen.go || { echo "api.gen.go is not what the contract gives: make generate"; exit 1; }
	@$(SQLC) diff || { echo "the queries' Go code is not what the SQL gives: make generate"; exit 1; }

# Tools, pinned: the Go ones in backend/tools/go.mod, golangci-lint as its authors' own build (decision 0016).
.tools/oapi-codegen: backend/tools/go.mod backend/tools/go.sum
	@mkdir -p .tools && cd backend/tools && go build -o $(CURDIR)/$@ github.com/oapi-codegen/oapi-codegen/v2/cmd/oapi-codegen
.tools/sqlc: backend/tools/go.mod backend/tools/go.sum
	@mkdir -p .tools && cd backend/tools && go build -o $(CURDIR)/$@ github.com/sqlc-dev/sqlc/cmd/sqlc
.tools/golangci-lint: dev/golangci-lint.sh
	@dev/golangci-lint.sh $@
.venv: pyproject.toml uv.lock packages/contracts/pyproject.toml packages/engine/pyproject.toml workers/pyproject.toml
	@mkdir -p .tools && uv sync --all-packages --all-extras --no-extra listen-gpu --locked --quiet && touch .venv
