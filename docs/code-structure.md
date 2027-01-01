# How the code is organised

Read this before writing, moving or reviewing code. These are the current best choices, not fixed rules: any agent with a justifiable reason changes them, by the steps in `AGENTS.md` (R37). Some came from another project's layout that the owner showed on 2026-12-23; what was taken from it, and what was not, is at the end. The owner asked for a design that is standard, professional and maintainable, with intentional patterns and technology: each choice here says why. Libraries and tools, with the alternatives and why not: decision 0016.

## Folders

| Folder | What | Language |
|---|---|---|
| `backend/` | the backend, in modules (decision 0015): processing now (the control plane: API, job rules, sending work to Hatchet, the reconciler, checks, alerts); the social platform's modules later | Go |
| `workers/` | the light worker, the CPU node, the GPU adapter: each one deployable | Python |
| `packages/engine/` | the engine: prepare, listen, render (`engine.md`). Imported by workers, never run on its own | Python |
| `packages/contracts/` | what the parts exchange, as language-neutral schemas with example documents | JSON Schema, OpenAPI |
| `tests/` | tests that cross parts: a file in and captions out on the real path, the failure drills; `parity/`: is the engine as good as engine1-fork (`engine.md`) | |
| `dev/` | the local setup: our Postgres, Hatchet with its Postgres, engine1-fork for the workers until M3, one command that runs every test | |
| `.github/` | one workflow that runs any command on a machine of GitHub's; `dev/on-github.sh` starts it (below) | |
| `deploy/` | images, one Compose file per machine role, the Modal app | |
| `plans/` | milestones: what is built next and how we know it is done | |
| `data/`, `docs/`, `spikes/` | data files with their licences; the design; the trials | |

- `packages/` holds code that others import; everything else at the top level runs or is run.
- A folder is created when its first code arrives, not before.
- The social platform's backend is not a separate folder: it grows as modules of `backend/` (R36, decision 0015). Client apps, if they join this repo, go in `apps/`.
- `dev/` is for one machine and a person; `deploy/` is for servers. They share images, not Compose files: development opens ports and uses throwaway secrets, servers do neither.

## Keeping parts apart

Parts meet only through `packages/contracts` and the engine's three calls, never through each other's internals (decision 0001). This is checked by tools, not left to care:

- **Go:** `internal/` makes it a compile error to import the backend's insides from elsewhere, and a module's insides from another module (below).
- **Python:** an import check (import-linter) in the test command fails when a worker imports anything of the engine beyond its public calls.
- **Contracts:** every example document in `packages/contracts` is read and written back by the Go side and the Python side in their tests. The Python types are also compared with the schemas keyword by keyword, and tried on good examples with something changed: what one refuses, the other must refuse. What only the types can say (a rule across fields) has wrong examples of its own. The Go side reads against the schemas themselves. So a change on one side that the other does not follow fails a test.

## Running on GitHub

This server is small and shared; GitHub's machines are free for a public repository. So any command can run there, when somebody asks (R43):

```
dev/on-github.sh 'cd backend && go test ./internal/health'
dev/on-github.sh 'make .venv && uv run pytest tests/parity/test_on_modal.py'
dev/on-github.sh --services 'make go'
```

`dev/on-github.sh` alone prints the rest. The machine is always new: Python needs `make .venv` first, and tests that use Postgres or Hatchet need `--services` and the Makefile's targets, which say where these are.

- **It is a runner, not a check.** No push or pull request starts it, and no merge waits for it.
- **The machine** has Ubuntu 24.04, 4 processors and 16 GB like our server, with the same ffmpeg and uv, Docker, and the Go that `backend/go.mod` names. It is new for every run and thrown away after it.
- **It runs a commit that is on GitHub**: the one your folder is at, or `--ref main`. What is not pushed cannot run there, and what may be pushed is the owner's to say (`AGENTS.md`).
- **What it takes** (2027-01-01, this server at a load of 60 to 115): about a minute around any command; `--services` adds a minute and a half.

  | | There | Here |
  |---|---|---|
  | `make check` | 7.5 minutes; 10 from the call to the answer | not measured that day |
  | the tests of `tests/parity`, about 420 | 1.5 minutes, beside the rest of the check | 36 minutes, alone |
  | the backend built from nothing | 55 seconds | not done after 9 minutes 40 |

- **Everything about a run is public**: the command, its output (for 90 days; `gh run delete ID` ends that sooner), the files kept (for 7). So no key goes there, and no model, recording, reference result or table of translations.
- **Therefore `make check` there is not the whole one.** Left out are the tests that need the translations' tables or the models, among them the one of a recording's whole way through the parts (`tests/test_path.py`). A change that these could touch is also checked on this server. In place of R2 stands a small S3 server with nothing in it.
- **When your session ends before the run does,** nothing is lost for 7 days: `gh run list --workflow run.yml` shows its number, and `dev/on-github.sh --run ID` waits for it again.
- **Changing it:** the workflow is always taken from `main`, whatever commit it runs on. Actions of others are named by commit, never by version, and the job may only read.

## Inside each language

- **Go** follows the Go team's guide for a server project (`go.dev/doc/modules/layout`): programs in `cmd/`, everything else in `internal/`. Not the unofficial "golang-standards" layout.
- **Python** uses the src layout (`packaging.python.org`, "src layout vs flat layout"): tests import the installed package, never a stray copy beside it. A copy importing the original cost hours in engine1-fork.
- **All Python parts share one lockfile** (a uv workspace), so the CPU and GPU images run the same versions (`deployment.md`).

## Conventions in both languages

Set up once in M0 (`plans/README.md`), so that Go and Python agree from the first line:

- **Ids:** `uuidv7`, made by Postgres 18 (`data-model.md`); they sort by time. Hatchet's inputs carry ids only.
- **Times:** UTC. In JSON, a moment is an RFC 3339 string and a duration is whole milliseconds, as in the Recognition.
- **Logs:** one JSON object per line, written to standard output; every line about a job carries its job, Work and attempt ids, so one job can be followed across the backend, Hatchet and the workers (R12, R13). Both write `time`, `level`, `msg`, `part` (which program), the line's own fields, and the ids; a test on each side holds the form. Go: `log/slog` (`internal/logging`). Python: the standard `logging` with a JSON formatter (`projectq_workers.logs`). Inside a trace, a line also carries `trace` and `span` (`operations.md`, "Traces and metrics").
- **Traces:** the trace travels with every hop: the `traceparent` header in HTTP, the run's metadata in Hatchet, the workers' reports (`operations.md`, with what may never be in a span). A worker's task does its work inside `projectq_workers.tasks.task`, which goes on with the trace, measures the task and logs inside the trace when it failed or was cancelled; a part of the work gets a span of its own with `projectq_workers.traces.span`.
- **Settings:** environment variables, read once at start into one typed settings object per program (the usual container convention, twelve-factor); secrets come as files, so a rotated file is read again without a restart (except Hatchet's token, which its SDK takes once at start). Nothing else reads the environment: engine1-fork's dozens of scattered environment switches are what this replaces.
- **Errors:** callers get the error shapes of `api.md`; inside, an error carries enough to say which job, which step and whether trying again can help (`internal/fault`, `projectq_workers.fault`).
- **Unknown fields:** a reader ignores them in documents and reports, because a contract grows by new fields and the other side may be newer. In a caller's *request* they are refused: a misspelled option must not be ignored.

## The backend inside

A modular monolith (decision 0015): one program, made of modules that could each become a service of its own. Processing is the first module; the social platform's come later.

```
backend/
  cmd/server/       the one program: the public API, the workers' endpoints, the background loops; `server migrate`
  tools/            the code generators, pinned, in a module of their own (decision 0016)
  cmd/qctl/         an operator's command line, when one is needed (e.g. mark a build replaced)
  internal/
    processing/     module: Audio, Uploads, Jobs, Work, Recognitions, Renderings (the control plane)
      service.go    what other modules and the entry points may call; callers.go for the API, nodes.go for the workers
      internal/     invisible outside processing/
        jobs/         every change to uploads, jobs, Work, Recognitions, Renderings and Dispatches: the rules of data-model.md
        queries/      the SQL of this module, and the Go code sqlc makes of it
        uploads/      notices that a job's file has arrived, and ends jobs whose file never came
        dispatch/     sending to Hatchet, the reconciler, the GPU spending cap
        checker/      the checks of operations.md
    httpapi/        the public HTTP API: chi routes generated from the contract, middleware; each module mounts its own group
    apidocs/        the page that shows what the backend answers now: /docs on the internal side (api.md)
    nodeapi/        HTTP for workers: orders, progress, results
    keys/           who is calling: the lists of keys, for callers and for nodes
    contract/       what is exchanged with the workers: tasks, reports, the Recognition; read against the schemas
    health/         /healthz and /readyz (operations.md)
    alerts/         where alerts go
    store/          object storage: keys and signed addresses
    db/             the pool, transactions, migrations, the leader lock
    tracing/  metrics/   set up once; each package makes its own spans and registers its own metrics (operations.md)
    config/  logging/  fault/  dbtest/ (a database of its own for each test)  jsontest/
  (later) internal/accounts/, internal/videos/, internal/feed/, ...: each shaped like processing/
```

The exact folders follow the code; these are the expected ones. The rules of Uploads and Renderings were planned as packages of their own; they are in `jobs/`, because one move changes several of them in one transaction: a finished Rendering completes jobs, a prepared upload starts Work. `uploads/` only looks into storage, and then calls `jobs/`.

**Modules.**
- A module exports one service; its insides sit in its own `internal/`, which Go forbids other modules to import.
- A module owns its tables, in its own Postgres schema (`processing.jobs`, ...). No other module reads them, joins across schemas or keeps a foreign key into them: it keeps ids and asks the service.
- Shared infrastructure (`db/`, `store/`, `alerts/`, `config/`, `logging/`) holds no product rules.

**Layers.** Whatever starts an operation (an API call, a worker's report, a background loop, the operator's command line) only translates it and calls a module's **service**. Services hold the operations. Inside a service, the **rules** are plain functions that take the current state and return what to do, with no database in them, so each rule is tested on its own. Below them are the **queries**.

**Database work, by pattern name.** The usual patterns, in the form Go projects give them:

| Pattern | Here |
|---|---|
| **Repository** | each module's queries: plain SQL files that sqlc turns into typed Go functions (`LockAudio`, `InsertJob`, ...), one set per module, over that module's schema only |
| **Unit of work** | the database transaction itself. The service opens it through one helper, `db.InTx`: begin, run, commit when the function succeeds, roll back when it fails, and try again up to twice when Postgres reports a deadlock or a serialization failure (`40P01`, `40001`) |
| **Repositories cannot commit** | enforced by types: the query functions receive sqlc's `DBTX`, which runs statements and has no commit |
| **Transactional outbox** | what must leave the database, a Dispatch to Hatchet or a notice to a caller, is first a row written in the same transaction as the change. A background sender delivers it after the commit (`data-model.md`). A crash can delay a delivery; it cannot lose one, or deliver one for a change that was rolled back |

Inside a transaction the service takes the lock on the Audio's row first (`data-model.md`). This is what makes the job rules hold: without the Audio lock, 22 of 2,400 jobs waited forever in the trial. A sketch:

```go
func (j *Jobs) Recognized(ctx context.Context, attempt uuid.UUID, ...) (string, error) {
    return inTx(ctx, j, func(q *queries.Queries) (string, error) { // db.InTx, with this module's queries
        s, a, err := lockFor(ctx, q, attempt) // the Audio first, always
        // ...
        out := receive(s.open, have) // a plain function: no database
        // ... store the Recognition, close the Work, insert the Dispatches of the Renderings (the outbox rows)
    })
}
```

Not used, on purpose:
- **An ORM's unit of work that tracks changed objects** (a SQLAlchemy session, GORM). It hides which rows are locked and in what order, which is exactly what the rules depend on.
- **A repository interface written for mocking.** The rules are plain functions, tested without a database. The services are tested against the real dev Postgres, because the locks are what needs testing.
- **Repositories as the boundary between modules.** Another module calls `processing.Service`, never processing's queries (decision 0015).

**Background loops run as one copy at a time** (`db.Loop`). The sender, the reconciler and the checker each hold a Postgres advisory lock while they run. A second copy of the backend serves requests but leaves the loops to the lock holder, and takes over when that copy stops. Social traffic will need several copies of the backend long before processing does.

**Database code: SQL as written, not an ORM** (pgx, sqlc, goose; decision 0016). The rules depend on exactly which rows are locked and in what order, and an ORM hides both.

Interfaces only where something real is swapped: the object store, Hatchet, the alert destinations. A service does not get an interface for its own queries.

## The engine package inside

One installable package, organised by the three calls:

```
packages/engine/src/<package>/
  __init__.py  the three calls, prepare, listen and render: all that others may import
  quran.py     the text: its words, their numbers and letters. Listening and rendering both need it, and one reading
               of it keeps a word's number the same in both
  preparing/   probe with the allowlists, decode once, the sound's hash, the stored copy
  listening/   the models, the decode, the repair passes, the captions: sound to Recognition. engine (the call), listener
               (the way, whoever answers for the models)
  rendering/   Recognition plus a Source to captions: sources (what is known of each verse), dividing, edges and lone
               (one verse among its captions), passes (all captions of a recitation), marks, captions (the call)
  runtime/     is a folder of models or Sources whole, and what is it called
```

A folder never has the name of a call: `from projectq_engine import prepare` could then mean either, and the import check refuses the call as if it were the folder (tried).

It knows nothing of Postgres, Hatchet, R2, Modal or the backend (`engine.md`, "What stays behind").

**Optional parts.** The base install covers `prepare` and `render`; `listen` and its model libraries are an extra, in a CPU and a GPU form. Then the light worker, which only prepares and renders, needs none of the model stack, and its image stays far smaller than the 3.4 GB engine image. `render` runs without it (tested: `packages/engine/tests/test_render.py` in an environment without the extra).

## The contracts

Two languages read and write the same documents, so neither language's types can be the reference. `packages/contracts` holds:

| Contract | Between | Described in |
|---|---|---|
| Recognition, format 1 | engine → storage → renderer | `recognition-format.md` |
| Caption file, `captions/1` | renderer → callers | `recognition-format.md` |
| The API | callers and apps ↔ backend | `api.md` (OpenAPI 3.0.3 here is the exact form; decision 0016) |
| Task inputs and outputs | backend ↔ workers, through Hatchet: ids only | `system-design.md` |
| Node reports | workers → backend: progress, results | `system-design.md` |
| Events | backend → callers | `api.md` |

Each contract is a schema plus example documents, good ones and wrong ones: a wrong example names the place where it is wrong, and both languages must refuse it. `packages/contracts/README.md` says how to change one. The docs say what and why; the schema is the exact shape. For the API, the Go server's types and the apps' clients are generated from its OpenAPI file (decision 0016). For the rest, each side writes its own types (Go structs, pydantic models) and proves them on the examples.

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
| `backend/` as a name | **Taken** since R36: the social platform's backend grows inside it (decision 0015). It had first been refused while product backends were separate callers |
| Python, FastAPI, SQLAlchemy, Alembic for the backend | Not taken: the backend is Go (decision 0007); chi with oapi-codegen, pgx, sqlc and goose play those roles (decision 0016) |
| Redis, RabbitMQ with Dramatiq | Not taken: Hatchet moves the work (decision 0003) and Postgres holds the state. Each would be one more system to run, for nothing we lack |
| gRPC between our own parts | Not taken for now: workers talk to Hatchet, and report to the control plane over HTTPS. Reconsidered if that traffic grows |
| Rust for hot paths | Not taken: the limit is model compute, not our code (decision 0007) |
