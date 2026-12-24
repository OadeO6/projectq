# Plans

The build in milestones: what each covers and how we know it is done. **Proposed 2026-12-23; building starts only when the owner says so.** Until then, only design work and measurements (`docs/status.md`, "Not known yet").

The milestones, their order and their steps can be re-cut when the work shows a better way (R37). Each step is accepted when its test passes against the real code and a subagent has reviewed it (R38). Mark a milestone done here with the date and the evidence.

## M0 first: the foundation, by one agent, before the streams split

What every stream builds on. It comes first and from one agent because some of it is shared: the streams would each create it their own way, and collide. Example: the Python workspace's root and lockfile are shared by the workers and the engine, and whichever stream came second would rewrite them.

**Under way**, authorised by the owner on 2026-12-23 and handed to one agent. How it is run:
- **Where:** a git worktree, `/home/ubuntu/projectq-m0`, on the branch `m0-foundation`; the design session keeps committing docs on `main` in `/home/ubuntu/projectq`. Merged into `main` when "Done when" below passes and the owner agrees.
- **Scope:** M0 only. M1 and later each need the owner's own go. No new cloud resources, no Modal, no deployments, no pushes.
- **The draft:** untracked, so it exists only in `/home/ubuntu/projectq` (`platform/`, `workers/`, `deploy/`), not in the worktree. Read it from there.
- **Real examples for the contracts:** engine1-fork results in `/home/ubuntu/quran_exp_r25/runs/census49/*.json` and `/home/ubuntu/quran_exp_r25/runs/reg101_r29d/json/*.json`, converted by `to_recognition` in `spikes/recognition-format/recognition.py` (see `test.py` there). Caption examples carry Arabic and translation text: follow `docs/licences.md` before committing them.
- **Hatchet:** the tested setup is `spikes/hatchet/` (compose and README); the draft's `deploy/compose.yml` and `deploy/init.sh` add the scoped-token bootstrap, untested. Read `docs/research/orchestrator.md` first: Hatchet's defaults lose jobs.
- **Design left to this milestone:** the task inputs and node reports field by field. Technical calls, written into the docs with their reasons (`AGENTS.md`, "Changing the design").

In order:

1. **The skeleton** of `docs/code-structure.md`. The Go module in `backend/` (Go 1.26, installed: 1.26.5), with a `cmd/server` that starts and stops cleanly; libraries and tools as decision 0016 lists them, tools pinned as it says. The Python workspace at the root (`pyproject.toml`, `uv.lock`; Python 3.12, as engine1-fork), whose members `packages/contracts`, `packages/engine` and `workers/` start as empty src-layout packages. Ruff comes through uv as a development dependency; it is not installed on this server.
2. **The local setup** in `dev/`:
   - our Postgres 18, and Hatchet v0.124.6 with its own Postgres and its dashboard;
   - everything on 127.0.0.1, ports 18100–18199 (free on 2026-12-23; this server runs about twenty containers of other projects);
   - a bootstrap that creates Hatchet's scoped tokens: one for workers, one for the control plane that can read, start and cancel runs (the exact name of the cancel permission is still unverified: check it here);
   - generated secrets in an ignored `dev/.env`; R2 credentials read from `~/.env.r2` when needed, never copied (R33);
   - `make up`, `make down`, `make reset`.
3. **One test command, `make check`:** gofmt, go vet and go test; ruff and pytest; the import check (workers may use only the engine's public calls); the contract examples in both languages. Tests that need Postgres use the dev one, with a throwaway database per run. The check is proven by breaking it: a forbidden import and a wrong example must each turn it red.
4. **The conventions** of `docs/code-structure.md`, as the small shared code: in Go, logs through slog carrying the job, Work and attempt ids, typed settings read once, an error that says the job, the step and whether a retry can help; in the workers, the same in Python. The engine uses plain logging and knows nothing of the platform.
5. **The contracts** in `packages/contracts`, the largest piece:
   - a JSON Schema and examples for: Recognition format 1; `captions/1`; the inputs and outputs of the tasks prepare, recognize-cpu, recognize-gpu and render; the node reports (progress, result, failure); the events; the API as OpenAPI 3.0.3, from `docs/api.md`;
   - examples from real data (Recognitions converted from real engine1-fork results, as the converter did for 707; caption files from the tested renderer), plus wrong ones that must be refused;
   - in Go and in Python, the types for the contracts each side uses, tested on the examples.
   This is where the last field-level design happens: the task inputs and node reports are described in `docs/system-design.md`, but not yet field by field.
6. **The control plane runs** (R35): it starts with its settings, logs in the agreed form, stops cleanly, and answers `/healthz` and `/readyz` as `docs/operations.md` describes (Postgres, Hatchet, R2). `make up` starts it with the rest of `dev/`.
7. **The docs:** the commands in `AGENTS.md`, the state in `docs/status.md`.

Taken from the untested draft, each piece read and tested rather than copied: its Compose file and token bootstrap (for `dev/`), its settings code, its Recognition and caption code (for the contracts).

Done when, from a fresh clone: `make up` and then `make check` both pass; the check turns red on a forbidden import and on a wrong example; the dev Hatchet accepts a worker with its token, and the control plane's token can start and cancel a run. `/healthz` and `/readyz` answer `200`. With our Postgres stopped, `/readyz` answers `503` and names the database while `/healthz` stays `200`; the same with Hatchet stopped, and with a wrong R2 key.

## Then: the streams, at the same time

Each stream owns its folders, so parallel agents rarely touch the same file. Each works in its own git worktree and branch, merged into main at the milestones.

| Stream | Owns | Starts with | Waits for |
|---|---|---|---|
| **S1 Backend (Go)** | `backend/` | M1 step 1: the data model and job rules | M0 |
| **S2 Workers (Python)** | `workers/`, `deploy/` | M1 step 4: the light worker and the CPU node; then the GPU adapter | M0; S1's node endpoints and dispatch for the end-to-end test |
| **S3 Engine** | `packages/engine/` | M3: the move behind prepare / listen / render, and the comparison harness | M0; a machine for the heavy checks (`docs/status.md`) |
| **S4 Measurements and research** | `spikes/`, notes in `docs/` | day one, during M0 too: it touches no product folder | nothing |

S4 covers, with no product code: whether audio re-encoded on a phone changes words; render against direct runs over the corpus; finding the replacements in `docs/licences.md` (applying them is S3's, after its identical-captions check).

Where they meet:
- **The contracts** come out of M0, and S1 and S2 build against them. A later change to a contract updates both sides and the examples in one commit, and the other stream is told.
- **M1** is where S1 and S2 join: `tests/` runs a recording through the real path.
- **M2** joins S2's GPU adapter to S1's dispatch and spending cap.
- **M3** is where S3 replaces the stand-in engine.
- **M4** splits: S2 takes the setup per machine and backups, S1 the checker and alerts.

Limits:
- **This server** has 4 burstable vCPUs and other projects on it. The heavy runs of S3 and S4 slow everyone and distort timings: one at a time, in the background, until a machine for heavy runs exists.
- **No more than three coding streams.** More would cost more coordination than it saves.
- **Shared files:** each stream updates only its own milestone here and its own line in `docs/status.md`. The workspace root, the lockfile and `dev/` change through one stream at a time, merged before the others continue.
- S1 and S2 take over their part of the untested draft piece by piece (`docs/status.md`).

## M1: a recording in, captions out, on CPU, on this server

The main focus (the owner, 2026-12-22: "laying a solid foundation for the whole system flow and solidifying the processing flow and infra"). In order:

1. Data model and job rules. Done when the trial's concurrency test (24 callers, 8 nodes, 2,400 jobs, 3 runs) passes against this code with all seven rules holding.
2. Hatchet's setup, the sender and the reconciler, each behind its leader lock (decision 0015). Done when the trial's failure tests pass against this code, and also with two copies of the backend running.
3. Storage: signed addresses, keys, results in R2 (`projectq-dev`).
4. The light worker and a CPU node. Until the engine package passes M3, engine1-fork stands in behind the contract, through the converter in `spikes/recognition-format/`.
5. The API: a thin layer over the tested services; its contract is already written (`docs/api.md`). If someone needs to build against it sooner, a stand-in server with that contract comes first.

Done when, on this server: a recording goes in and its caption file comes out; the same sound sent again is reused, not processed again; another Source is only rendered.

## M2: the same on GPU

The GPU adapter, calling the Modal app engine1-fork already has deployed (no new deployment), under the daily cap. Done when the captions are the same as on CPU.

## M3: the engine package (alongside M1 and M2)

`docs/engine.md`, "Moving it". The longest chain before launch: identical captions first, then the replacements in `docs/licences.md` one at a time, each checked the same way, then a new Modal deployment (the owner's call). It starts early so launch does not wait on it. Its heavy checks need a machine (waits for the owner, `docs/status.md`). Done when the package replaces engine1-fork behind the contract.

## M4: ready to go live

The setup per machine with HTTPS (`docs/deployment.md`), backups with one restore rehearsed, the checks and alerts and the drills of `docs/operations.md`.

## Later on purpose

None of these changes the processing path: the private network and remote nodes (one server today), the CDN domain, Telegram or Slack, anything about users (R31), the second copy of files.
