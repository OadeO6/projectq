# How the code is organised

Read this before writing, moving or reviewing code. These are technical choices, **[decided]** by us unless marked; they change by the steps in `AGENTS.md`. Some came from another project's layout that the owner showed on 2026-12-23; what was taken from it, and what was not, is at the end.

## Folders

| Folder | What | Language |
|---|---|---|
| `platform/` | the control plane: API, job rules, sending work to Hatchet, the reconciler, checks, alerts | Go |
| `workers/` | the light worker, the CPU node, the GPU adapter: each one deployable | Python |
| `packages/engine/` | the engine: prepare, listen, render (`engine.md`). Imported by workers, never run on its own | Python |
| `packages/contracts/` | what the parts exchange, as language-neutral schemas with example documents | JSON Schema, OpenAPI |
| `tests/` | tests that cross parts: a file in and captions out on the real path, the failure drills | |
| `dev/` | the local setup: our Postgres, Hatchet with its Postgres, one command that runs every test | |
| `deploy/` | images, one Compose file per machine role, the Modal app | |
| `plans/` | milestones: what is built next and how we know it is done | |
| `data/`, `docs/`, `spikes/` | data files with their licences; the design; the trials | |

- `packages/` holds code that others import; everything else at the top level runs or is run.
- A folder is created when its first code arrives, not before.
- If product backends join this repo, they go in `apps/`.
- It is `platform/`, not `backend/`: here a product backend is the *caller* of our API (`GLOSSARY.md`).
- `dev/` is for one machine and a person; `deploy/` is for servers. They share images, not Compose files: development opens ports and uses throwaway secrets, servers do neither.

## Keeping parts apart

Parts meet only through `packages/contracts` and the engine's three calls, never through each other's internals (decision 0001). This is checked by tools, not left to care:

- **Go:** `internal/` makes it a compile error to import the platform's insides from elsewhere.
- **Python:** an import check (import-linter) in the test command fails when a worker imports anything of the engine beyond its public calls.
- **Contracts:** every example document in `packages/contracts` is read and written back by the Go side and the Python side in their tests. A change on one side that the other does not follow fails a test.

## Inside each language

- **Go** follows the Go team's guide for a server project (`go.dev/doc/modules/layout`): programs in `cmd/`, everything else in `internal/`. Not the unofficial "golang-standards" layout.
- **Python** uses the src layout (`packaging.python.org`, "src layout vs flat layout"): tests import the installed package, never a stray copy beside it. A copy importing the original cost hours in engine1-fork.
- **All Python parts share one lockfile** (a uv workspace), so the CPU and GPU images run the same versions (`deployment.md`).

## Conventions in both languages

Set up once in M0 (`plans/README.md`), so that Go and Python agree from the first line:

- **Ids:** `uuidv7`, made by Postgres 18 (`data-model.md`); they sort by time. Hatchet's inputs carry ids only.
- **Times:** UTC. In JSON, a moment is an RFC 3339 string and a duration is whole milliseconds, as in the Recognition.
- **Logs:** one JSON object per line, written to standard output; every line about a job carries its job, Work and attempt ids, so one job can be followed across the control plane, Hatchet and the workers (R12, R13). Go: `log/slog`. Python: the standard `logging` with a JSON formatter.
- **Settings:** one typed settings object per program, read once at start from a file, with secrets from the environment or a secrets file. Nothing else reads the environment: engine1-fork's dozens of scattered environment switches are what this replaces.
- **Errors:** callers get the error shapes of `api.md`; inside, an error carries enough to say which job, which step and whether trying again can help.

## The control plane inside

Organised by feature, with the same layers in each:

```
platform/
  cmd/control/    starts the API, the node endpoints and the background loops
  cmd/qctl/       an operator's command line, when one is needed (e.g. mark a build replaced)
  internal/
    api/          HTTP for callers: read the request, check the key, call a service, write the answer
    nodes/        HTTP for workers: progress, results
    jobs/         jobs, Work, reuse, cancelling: the rules of data-model.md
    uploads/      uploads and the identity of Audio
    renderings/   caption files on request
    dispatch/     sending to Hatchet, the reconciler, the GPU spending cap
    events/       events and progress
    alerts/       the checker and where alerts go
    store/        object storage: keys and signed addresses
    db/           connection, transactions, migrations, generated queries
    config/
```

The exact feature folders follow the code; these are the expected ones.

**Layers.** Whatever starts an operation (an API call, a node's report, a background loop, the operator's command line) only translates it and calls a **service** of the feature. Services hold the operations. Inside a service, the **rules** are plain functions that take the current state and return what to do, with no database in them, so each rule is tested on its own. Below them are the **queries**.

**Transactions: the service owns them.** A service opens the transaction, takes the lock on the Audio's row first (`data-model.md`), runs the queries inside it, and commits. Queries receive the transaction and never commit. This is what makes the job rules hold: without the Audio lock, 22 of 2,400 jobs waited forever in the trial.

**Database code: SQL as written, not an ORM.** pgx as the driver; sqlc turns plain SQL files into typed Go functions; migrations are numbered SQL files applied by goose. The rules depend on exactly which rows are locked and in what order, and an ORM hides both.

Interfaces only where something real is swapped: the object store, Hatchet, the alert destinations. A service does not get an interface for its own queries.

## The engine package inside

One installable package, organised by the three calls:

```
packages/engine/src/<package>/
  prepare/     probe with the allowlists, decode once, the sound's hash, the stored copy
  listen/      the models, the decode, the repair passes: sound to Recognition
  render/      Recognition plus a Source to captions
  runtime/     loading models, the device, progress reports
```

It knows nothing of Postgres, Hatchet, R2, Modal or the platform (`engine.md`, "What stays behind").

**Optional parts.** The base install covers `prepare` and `render`; `listen` and its model libraries are an extra, in a CPU and a GPU form. Then the light worker, which only prepares and renders, needs none of the model stack, and its image stays far smaller than the 3.4 GB engine image. Whether render really runs without it is checked when the package is cut.

## The contracts

Two languages read and write the same documents, so neither language's types can be the reference. `packages/contracts` holds:

| Contract | Between | Described in |
|---|---|---|
| Recognition, format 1 | engine → storage → renderer | `recognition-format.md` |
| Caption file, `captions/1` | renderer → callers | `recognition-format.md` |
| The API | product backends ↔ control plane | `api.md` (OpenAPI 3.1 here is the exact form) |
| Task inputs and outputs | control plane ↔ workers, through Hatchet: ids only | `system-design.md` |
| Node reports | workers → control plane: progress, results | `system-design.md` |
| Events | control plane → callers | `api.md` |

Each contract is a schema plus example documents. The docs say what and why; the schema is the exact shape. Each side writes its own types and proves them on the examples, with no code generation across languages.

## Taken from the other layout, and not

| Idea | Here |
|---|---|
| Shared contracts as their own package | **Taken**, as schemas, because we have two languages |
| `packages/` for libraries | **Taken** |
| Top-level `tests/`, `dev/`, `plans/` | **Taken** |
| Folders by feature, with layers inside | **Taken** for the control plane |
| One set of services behind every entry point (REST, CLI, background tasks) | **Taken** |
| Repository and unit of work: services own the transaction | **Taken**, in Go: queries receive the transaction |
| Engine as one package with optional dependencies | **Taken** |
| Directories only when needed; no speculative abstractions | **Taken** |
| `backend/` as a name | Not taken: "product backend" means the caller here |
| Python, FastAPI, SQLAlchemy, Alembic for the backend | Not taken: the control plane is Go (decision 0007); pgx, sqlc and goose play those roles |
| Redis, RabbitMQ with Dramatiq | Not taken: Hatchet moves the work (decision 0003) and Postgres holds the state. Each would be one more system to run, for nothing we lack |
| gRPC between our own parts | Not taken for now: workers talk to Hatchet, and report to the control plane over HTTPS. Reconsidered if that traffic grows |
| Rust for hot paths | Not taken: the limit is model compute, not our code (decision 0007) |
