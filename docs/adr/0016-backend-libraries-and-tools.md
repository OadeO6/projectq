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
| HTTP server and routes | standard `net/http`; since Go 1.22 its router matches methods and path parts (`GET /v1/jobs/{id}`) | covers every route we have; every middleware and tool works with it; there is no framework to outlive us or to upgrade | **Gin, Echo:** their own handler and context types tie every handler to them. **Fiber:** built on fasthttp instead of `net/http`, so standard middleware and HTTP/2 do not apply. **chi:** good and `net/http`-compatible, but since Go 1.22 the standard router does what we need |
| Middleware | our own, small, plain `func(http.Handler) http.Handler`: request id, recovery from panics, access log, body-size limit, timeouts, the API key | each is a few lines; standard shape | a framework's middleware set |
| The API from its contract | **oapi-codegen** v2: types and a strict server interface for `net/http`, generated from the OpenAPI file in `packages/contracts` | contract first: a server that drifts from the contract does not compile, and mobile clients are generated from the same file | **ogen:** strong, but brings its own router and wrapper types, and is less widely used. **Huma:** code first: the contract would come out of Go code, while here the contract is shared with apps in other languages |
| Checking requests | oapi-codegen's `net/http` validator middleware (kin-openapi) | requests are checked against the same contract | checks written by hand in each handler |
| OpenAPI version | **3.0.3** | fully supported by oapi-codegen and by mobile client generators. oapi-codegen's 3.1 support is new (v2.8.0, called "initial" in its release notes). Move to 3.1 once both sides support it fully | 3.1 now |
| Database driver | **pgx** v5 with its pool | the standard Postgres driver for Go; row locks, `LISTEN`/`NOTIFY`, `COPY` | `database/sql` with lib/pq: lib/pq is in maintenance mode |
| Queries | **sqlc**: typed Go functions generated from plain SQL files | the SQL stays visible: the job rules depend on which rows are locked, and in what order | **GORM, ent:** an ORM hides both. **Query builders:** SQL assembled at run time |
| Migrations | **goose**: numbered SQL files, embedded in the program | plain SQL; runs at start or from the command line | golang-migrate: equally sound; goose embeds its files and allows a Go step when one is needed |
| Settings | environment variables, read once at start into one typed struct (**caarlos0/env**); secrets as files | the usual convention for containers (twelve-factor); one place reads the environment | **viper:** large, many sources, invites reading settings anywhere. Scattered `os.Getenv` calls: engine1-fork's mistake |
| Logs | **log/slog**, JSON | standard library | zap, zerolog: faster, which we do not need |
| Object storage | **AWS SDK for Go v2** (s3, presign) | S3 API only (0013); the reference client | minio-go: fine; the AWS SDK is the reference |
| Hatchet | Hatchet's Go SDK, at the server's version | | |
| Tests | standard `testing`, go-cmp for differences, the dev Postgres | standard | testify: not needed |
| Lint | gofmt, go vet, **golangci-lint** (staticcheck, errcheck and its default set) | the common Go set | |
| Pinning tools | Go tools (sqlc, goose, oapi-codegen) in `go.mod` as `tool` lines (`go get -tool`, Go 1.24+); golangci-lint as a pinned release binary, as its authors recommend | one version for everyone, no global installs | |

## Python (the engine, the contracts, the workers)

| Need | Choice | Why |
|---|---|---|
| Packaging, one lockfile | **uv** workspace | `../code-structure.md` |
| Contract types | **pydantic** v2 | the standard for typed, validated data in Python |
| Lint and format | **ruff** | the common choice; replaces several tools |
| Types | **mypy**, strict for the contracts and the workers. The engine arrives from engine1-fork untyped, and is tightened as it is cleaned | |
| Tests | **pytest** | |
| Boundaries | **import-linter** | `../code-structure.md` |
| Object storage | **boto3** | the reference S3 client |
| Hatchet | hatchet-sdk, at the server's version | |
