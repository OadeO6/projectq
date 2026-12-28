---
status: accepted
date: 2026-12-23
decided-by: us (technical choices, reasons below; the owner asked for standard, intentional choices)
serves: R18, R21, R22, R36
---
# The backend's libraries and tools

**Rule.** Use the standard library where it covers the need. Otherwise, use the most widely used, maintained library for the job. Nothing that replaces a standard interface (`net/http`, `context`, `log/slog`) with its own. Each choice stays behind our own code, so it can be replaced.

## Go

| Need | Choice | Why | Not chosen |
|---|---|---|---|
| HTTP routes and middleware | **chi** v5: a router and middleware set built on `net/http` | route groups and sub-routers, so each module mounts its own routes with its own middleware; a maintained middleware set (request id, real IP, recovery, timeouts; httprate and cors when needed); handlers stay standard `net/http`, so nothing is tied to it; no dependencies beyond the standard library | **Plain `net/http`:** our first choice; we would write route groups and the middleware ourselves (below). **Gin:** the most popular Go framework, but handlers take its own context type, and its middleware works only with Gin. **Echo:** the same tie, smaller community. **Fiber:** built on fasthttp instead of `net/http`, so standard middleware and HTTP/2 do not apply |
| Access log, recovery from panics | one short middleware of our own (`internal/httpapi/router.go`), through slog | one log format for everything; see "What M0 found" | **go-chi/httplog:** always writes the whole address, and one of ours carries a job's key in the query. **chi's Recoverer:** answers with an empty body, not the error shape of `api.md` |
| The API from its contract | **oapi-codegen** v2: types and a strict server interface for chi, generated from the OpenAPI file in `packages/contracts` | contract first: a server that drifts from the contract does not compile, and mobile clients are generated from the same file | **ogen:** strong, but brings its own router and wrapper types, and is less widely used. **Huma:** code first: the contract would come out of Go code, while here the contract is shared with apps in other languages |
| Showing the API | **Swagger UI** (Apache-2.0), its files from `swaggest/swgui` (Apache-2.0 too) built into the program; the page, its policy and the choice of what is on it are ours, `internal/apidocs` | the best known page of its kind, with "Try it out"; the Go module brings updates like any other | swgui's own page: needs inline scripts. Loading it from a CDN: an outside script on a page where keys are typed. `swaggo/files`: no release since December 2024. A copy of the files in our repo: 1.5 MB to update by hand. Showing the whole contract, as first built: the owner wants the page to show what exists (R40) |
| Checking requests | kin-openapi's request filter, called from our own middleware (`internal/httpapi/checked.go`; see "What M1 found") | requests are checked against the same contract | checks written by hand in each handler |
| OpenAPI version | **3.0.3** | fully supported by oapi-codegen and by mobile client generators. oapi-codegen's 3.1 support is new (v2.8.0, called "initial" in its release notes). Move to 3.1 once both sides support it fully | 3.1 now |
| Database driver | **pgx** v5 with its pool | the standard Postgres driver for Go; row locks, `LISTEN`/`NOTIFY`, `COPY` | `database/sql` with lib/pq: lib/pq is in maintenance mode |
| Queries | **sqlc**: typed Go functions generated from plain SQL files (`backend/sqlc.yaml`; `make generate`, and `make check` compares) | the SQL stays visible: the job rules depend on which rows are locked, and in what order | **GORM, ent:** an ORM hides both. **Query builders:** SQL assembled at run time |
| Migrations | **goose**: numbered SQL files, embedded in the program | plain SQL; run by `server migrate`, a step of its own when deploying: the serving program never changes the schema, and `/readyz` says when the two do not fit | golang-migrate: equally sound; goose embeds its files and allows a Go step when one is needed |
| Settings | environment variables, read once at start into one typed struct (**caarlos0/env**); secrets as files | the usual convention for containers (twelve-factor); one place reads the environment | **viper:** large, many sources, invites reading settings anywhere. Scattered `os.Getenv` calls: engine1-fork's mistake |
| Traces | **OpenTelemetry** Go SDK, at the version Hatchet's SDK uses; OTLP exporter over HTTP, off unless set | the standard; any later stack reads it | a vendor's own SDK |
| Metrics | **prometheus/client_golang**, `/metrics` on the internal side | the most widely used metrics library in Go; its format is read by every monitoring stack | OpenTelemetry metrics with a Prometheus exporter: workable, less settled; revisit if one API for both pays off |
| Logs | **log/slog**, JSON | standard library | zap, zerolog: faster, which we do not need |
| Object storage | **AWS SDK for Go v2** (s3, presign) | S3 API only (0013); the reference client | minio-go: fine; the AWS SDK is the reference |
| Hatchet | Hatchet's Go SDK, at the server's version | | |
| Tests | standard `testing`, go-cmp for differences, the dev Postgres | standard | testify: not needed |
| Lint | gofmt, go vet, **golangci-lint** (staticcheck, errcheck and its default set) | the common Go set | |
| Schemas of the other contracts | **santhosh-tekuri/jsonschema** v6 | what workers send is held against the same schema files the workers use; Hatchet's SDK brings it already | checks written by hand |
| Pinning tools | Go tools (sqlc, oapi-codegen) as `tool` lines (`go get -tool`, Go 1.24+) in a module of their own, `backend/tools/go.mod`; golangci-lint as a pinned release binary, by version and checksum | one version for everyone, no global installs | `tool` lines in the backend's own `go.mod`: see "What M0 found" |

## Changed the same day

The first version of this record chose plain `net/http`, with no framework, and called it the most maintainable. The owner questioned that, and the claim was too strong: plain `net/http` is a respected choice in Go, not the only professional one. For a backend that grows into a social platform, module by module, a router with groups and a maintained middleware set does real work: route groups per module, middleware that others keep up, a shape new developers know. chi gives that while handlers stay standard, so the choice can be reversed. Gin was the other honest candidate; its own handler type tipped it.

## What M0 found (2026-12-24)

- **Tools need a module of their own.** With sqlc 1.32 as a `tool` line in the backend's `go.mod`, Go raised the backend itself from Go 1.26 to 1.27 and moved gRPC, `golang.org/x/net` and others past the versions Hatchet's SDK was tested with. A generator must not decide what the program runs on.
- **goose is used as a library**, inside `server migrate`; its command line is not needed, so it is not pinned as a tool.
- **`oneOf` is avoided in the OpenAPI file.** oapi-codegen turns "exactly one of `file` and `audio`" into a union type with its own accessors, and client generators do similar. The file says "not both" (`not`), and the service refuses neither.
- **The contracts are a small Go module too** (`packages/contracts/go.mod`), because Go embeds files only from inside a module. The backend finds it by a `replace` line.
- **The access log and the recovery from panics are ours** (`internal/httpapi/router.go`, about 50 lines). go-chi/httplog always writes the whole address with its query, and the address that lets a client follow one job will carry a key there. chi's `Recoverer` answers with an empty body, and its `RequestID` takes the caller's text of any length as the id.
- **In `dev/` the backend runs as a process, not in a container.** The owner's R2 credentials file is replaced when it is rotated (R33), and a container that mounts one file keeps reading the file it was started with. On a server the *folder* has to be mounted (M4).
- **An address from a header is not believed.** chi's older `RealIP` is deprecated for that reason; the caller's address is the connection's until Caddy stands in front (M4), then `ClientIPFromXFF` with Caddy's address.

## What M0b found (2026-12-24)

- **Our request middleware makes the span and the measurement too**, about 30 lines, instead of otelhttp and a metrics middleware. All of them need the route, which chi knows only after the request; otelhttp does not learn it without a further third-party package; and otelhttp would take a stranger's trace as its own unless told otherwise per side.
- **Hatchet's Go SDK carries the trace by itself**: it opens a span through the global OpenTelemetry provider and writes `traceparent` into the run's metadata. That is why our provider is set globally.
- **Hatchet's Python `HatchetInstrumentor` is not used.** Unless told otherwise it sends every span to Hatchet, where any node's token can read it; it works by replacing functions inside the SDK; it writes the text of errors into spans; and it brings a second exporter over gRPC. What we need of it, reading `traceparent` from the metadata, is one line.
- **Settings under our own names** (`TRACES_ENDPOINT`), not OpenTelemetry's `OTEL_*`: a receiver's key would have to stand in the environment there, and ours are files. Both languages refuse to start with `OTEL_*` variables set, because the libraries would follow them past our settings.
- **The commit is a setting, `BUILD`.** Go stamps it only when built inside an ordinary clone: not in a git worktree, and not in an image without `.git`.
- **Not yet:** a span per database query. Worth it once M1 has queries (otelpgx, one line in `db.Open`), for work inside a trace only: the background loops would otherwise fill the receiver.

## What M1 found (2026-12-28)

- **The request check calls kin-openapi itself**, about 30 lines, instead of oapi-codegen's middleware: that one brings a second router to find what chi has found already, and its answers repeat the schema and what was sent. Ours names the place and the rule.
- **The live stream is written by hand** behind the generated interface: the generated answer copies from a reader and knows nothing of signs of life, of a server that stops, or of a request that wants only the head. (Go's `ReadTimeout` does not end it: the server lifts that limit once a request is read. We first wrote here that it does; the review looked it up.)
- **A stream looks at its job every half second** instead of waiting for a signal of Postgres: `NOTIFY` makes commits wait for one another (`../data-model.md`), and the question is a read by key.

## Python (the engine, the contracts, the workers)

| Need | Choice | Why |
|---|---|---|
| Packaging, one lockfile | **uv** workspace | `../code-structure.md` |
| Contract types | **pydantic** v2, strict: `"520"` is not a number | the standard for typed, validated data in Python |
| Settings | **pydantic-settings** | the same conventions as the backend, with the library we have |
| Lint and format | **ruff** | the common choice; replaces several tools |
| Types | **mypy**, strict for the contracts and the workers. The engine arrives from engine1-fork untyped, and is tightened as it is cleaned | |
| Tests | **pytest** | |
| Boundaries | **import-linter** | `../code-structure.md` |
| Object storage | none: workers get signed addresses and use plain HTTP | they hold no storage key (`../security.md`). boto3 only if that changes |
| Hatchet | hatchet-sdk **2.1.2**, pinned; it has version numbers of its own | the first whose listener does not keep a finished task's trace; why not newer: `../research/orchestrator.md`, "Which Python SDK" |
| Traces and metrics | **opentelemetry-sdk** with OTLP over HTTP, off unless set; **prometheus-client** for `/metrics` | the same choices as the backend |
