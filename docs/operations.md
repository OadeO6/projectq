# Seeing trouble

What counts as trouble, how the owner hears of it, what a waiting user is told, and the first steps when something breaks. Read before adding a check or an alert, or when something is wrong. **[proposed]**; the thresholds are first guesses from the measurements cited, to be corrected from real traffic.

## Without a monitoring stack yet [begun: `internal/checker`, with one check, "Sending is stuck"]

A full monitoring and tracing stack comes later (R21). Until then a **checker inside the control plane** runs every minute: SQL over our own tables (jobs, events, Work, Dispatches), plus Hatchet's metrics endpoint for slots and reassignments. It writes what it finds as events and sends alerts. The event log already holds every time and stage (R13), so a stack added later reads the same facts; nothing is thrown away.

## Traces and metrics: the groundwork [built and tested in M0b; R39]

Laid while the code is small, so that M1 is written with it rather than retrofitted. Where traces and metrics are kept and looked at comes later (R21).

### Traces

They follow one request or one job through every part, with **OpenTelemetry**, the standard.

- **Sent nowhere by default.** `TRACES_ENDPOINT`, for the backend and for each worker, is the whole address of an OTLP receiver over HTTP (`http://127.0.0.1:4318/v1/traces`). Without it nothing is recorded and nothing leaves the program. The ids still exist and still travel, so the log lines of one request can be found in every part by their `trace` even when nobody keeps traces.
- **Every log line written inside a trace carries `trace` and `span`**, next to the job's ids; and the open span gets the job's ids, so a trace can be found by its job.
- **A receiver that is away** costs a log line a minute, and at most a second (backend) or two (worker) when the program stops. Nothing else waits for it.
- **The backend decides what is recorded.** A run it starts without a receiver of its own is marked "not recorded", and a worker follows that even when it has one; in the same way a worker without a receiver leaves its reports out of the backend's. So set it for all parts or for none.
- **A span is sent when it ends**, within about a second. A task that is still running shows only what has ended, and one whose node was killed never shows: its progress reports do (`system-design.md`).

The hops, each shown by `tests/test_traces.py` as one trace without a gap:

| From → to | Carried in | By |
|---|---|---|
| caller → backend, public side | `traceparent` header | only as a *link*: the request begins a trace of its own. A stranger may not choose our trace ids, put many requests into one trace, or decide what is recorded |
| request → the background sender | a column of the Dispatch row (M1, `data-model.md`) | `tracing.Carry` and `tracing.Continue`: the sender works after the commit and knows nothing of the request |
| backend → Hatchet → worker | the run's metadata, `traceparent` | Hatchet's Go SDK writes it by itself, from the context; `projectq_workers.tasks.task` reads it |
| worker → backend, internal side | `traceparent` header | `projectq_workers.traces.headers()`; our own workers' trace goes on |

What never goes into a span, because spans leave the program and whoever sends us requests must not decide what is stored about them:
- **anything a caller sent**, the path included: it is on the log line, which has the trace's id. The span has the route, the status and our own ids. (Tried: one request for `/%ff` in a span made the exporter drop the whole second's spans, and long paths filled the memory while the receiver was away);
- a signed address, or **an error's text**: only its code.

In the workers every span is made with `projectq_workers.traces.span`, which keeps to this: on an error the library's own way writes the whole text. (One exception, not ours: when a run cannot be started, Hatchet's Go SDK writes Hatchet's answer into its span.) Probes (`/healthz`, `/readyz`, `/metrics`) are not traced.

**Look at one in `dev/`:** `make up` starts Jaeger, which receives traces and shows them; its address is printed as "Traces". Take `trace` from a line in `dev/run/backend.log` and open `<that address>/trace/<trace>`. It keeps them in memory until `make down`.

### Metrics

Counts and times, in the Prometheus format, which every monitoring stack reads: **`/metrics` on the internal side** of the backend, and at a worker's `LISTEN_INTERNAL` (there every path but `/healthz` and `/readyz` gives them). Never on the public side.

| Metric | Says |
|---|---|
| `http_request_duration_seconds` by `side`, `method`, `route`, `status` | requests, errors and times. `route` is the pattern, or `unmatched` |
| `dependency_up`, `dependency_check_seconds` by `dependency` | the readiness checks. Reading the metrics asks them, at most every 5 s, so they are watched even when nobody probes |
| `db_pool_*` | how busy the connections to our Postgres are, and how long requests waited for one |
| `db_transactions_failed_total` by `why` | `too_long`: Postgres ended a transaction at our limit of 10 s; `no_connection`: none could be opened within 5 s. On a starved machine both happen with nothing broken, and both are safe |
| `dispatch_oldest_due_seconds` | for how long the oldest Dispatch that is to be sent has been due; 0 when all is well. The same from every copy |
| `dispatches_sent_again_total` | how often the reconciler had to send again, counted by the copy that did it |
| `jobs_open` by `state` | jobs that have not ended |
| `task_duration_seconds` by `task`, `outcome` (`ok`, `error`, `cancelled`) | a worker's tasks. `cancelled` includes those that Hatchet's time limits stopped: from inside they look the same |
| `build_info` by `build` | the commit that is running (`BUILD`, set by the image; `make up` sets it from git) |
| `go_*`, `python_*`, `process_*` | the runtimes, memory, CPU |

- **A live stream of a job is not counted** among the requests: it lasts for as long as somebody listens.
- **Still to come, added as each part is built:** time waiting per mode, time per stage, Hatchet's slots, the day's GPU spending. Hatchet's engine has metrics of its own.
- **Labels stay few and bounded:** a route pattern, a status, a mode, never an id or anything a caller chose. An id per label would grow without end.
- **Each package registers its own** with the registry it is given: the router its requests, `db` its pool, `health` its checks.

## Health endpoints [built and tested; R35]

The control plane answers two questions, separately:

| Endpoint | Answers | Checks | Answer |
|---|---|---|---|
| `GET /healthz` | is the program alive and serving? | nothing outside the program | `200` and `{"status":"ok"}` |
| `GET /readyz` | can it do its work? | each dependency, at the same time, each with a 2 s limit | `200` when all pass, `503` when any fails, and one line per dependency: passed or not, how long it took, what went wrong |

What `/readyz` checks:
- **our Postgres:** a query answers, and every migration this build needs is there. Newer ones are fine: an older build may run on a newer schema (`deployment.md`);
- **Hatchet**, as two dependencies, because it is two programs and either can be away alone: `hatchet-engine`, through which runs are started, and `hatchet-api`, through which they are looked up and cancelled. Both must take the control plane's token;
- **R2:** the bucket answers with the current credentials. They are read from `~/.env.r2`, which the owner rotates (R33), so a rotation that went wrong shows up here.

Rules:
- **Restarts look only at `/healthz`.** If the database is briefly unreachable, restarting the control plane mends nothing; `/readyz` tells people and checks, not the restart policy.
- **`/readyz` answers from a result at most 5 s old**, so frequent probes do not hit the database, Hatchet and R2 each time. Reading `/metrics` asks the same way and shares that answer.
- **`/readyz` answers only on the internal side** (localhost, later the private network), never through the public address: its detail describes our insides. Neither endpoint shows a secret.
- **The workers answer the same pair**, on their internal side. Their `/readyz` names each engine, or the renderer, and says whether it is loaded; and `hatchet`: whether Hatchet takes this worker's heartbeats. That comes from the helper process of Hatchet's SDK, over localhost, because the SDK's own status stays `HEALTHY` for a worker that Hatchet refuses (tested).
- **A worker connects to Hatchet once its engines, or its renderer, are loaded.** Before, it would be handed work that it cannot do. Until then `/readyz` says what is missing, and the log why.
- **A worker ends itself for a trouble it does not get out of**, with status 1, once it has finished and delivered what it had (`node.py`). Whoever runs it must start it again, always (`deployment.md`). There are two:
  - Hatchet does not know it any more, for a minute: its database was lost or restored, or the token changed, and the SDK would try for ever with what it was given at its start. A new start registers anew, with the token that is in the file by then. The worker asks Hatchet itself: "no such run" and "not with this token" are the answers of one that is well. While Hatchet is away, or answers `INTERNAL` because its own database is away, the worker stays and finds back by itself.
  - An engine has not been loaded for 5 minutes. It takes 70 to 90 s, also after every cancel.

## What counts as trouble

| Check | Trouble when | Why this number |
|---|---|---|
| **A GPU job waits** | waiting over 30 s without starting | a cold start takes 8–13 s, a slow one up to 56 s |
| **CPU jobs wait** | seconds of audio waiting ÷ what the nodes do per second > 15 minutes | a long recording may wait; a pile-up may not |
| **A stage runs long** | over 3× the usual time for that mode and length | history per stage; slow, not yet stuck |
| **A job is stuck** | no heartbeat for 30 s | Hatchet then moves it (tested: 28 s) |
| **Jobs fail** | over 5 % in an hour, or 3 in a row on one node | one bad file is normal; a pattern is not |
| **Sending is stuck** | the oldest Dispatch to be sent has been due for over 1 minute (`data-model.md`) | it goes out within a second when all is well; this shows before a job is late |
| **Hatchet drops jobs** | the reconciler sent any job again | it should never be needed in normal running |
| **Nodes** | fewer online than configured; an engine restarted twice in an hour | |
| **GPU spending** | 80 % of the day's limit; 100 % | R30 |
| **Modal** | a GPU call failed; a cold start over 30 s | a missing snapshot, or Modal itself |
| **Quality of a build** | after a release, the share of results needing review, of uncertain captions, or of "no recitation found" moves well away from the build before | wrong captions are the worst outcome (R4); a release can cause them without crashing anything |
| **Upkeep** | a disk over 80 %; a backup older than 26 hours; a certificate expiring within 14 days | |
| **Callers** | API errors over 1 % in 5 minutes; many refused keys or rate limits from one place | |

## How the owner hears of it

| How urgent | What | Where |
|---|---|---|
| **Now** | users are affected: the API down, GPU jobs failing or waiting, jobs or sending stuck, spending at 100 % | a chat message to the owner's phone (a Telegram or Slack bot); repeated every 30 minutes until resolved |
| **Today** | spending at 80 %, a slow stage, a failure pattern, quality moving, upkeep | the same chat, once |
| **Weekly** | jobs, minutes of audio, costs, waiting times, slowest stages, quality per build | a short summary |

An alert says what is wrong, since when, how many jobs it touches, and which step in this file to follow.

## What a waiting user is told

- **Where the job is:** checking, waiting, listening, finishing (`api.md`).
- **About how long:** a range, not a promise. While waiting: the work ahead on that mode divided by its free slots, plus the job's own expected time. While running: what remains of its stages, from the progress the engine reports. Each part comes from history for that mode and recording length (median and 90th percentile).
- **GPU when no container is running:** add a cold start, 8–13 s.
- **Long CPU jobs:** the range tells the product when to offer "we'll notify you" (R10).

## First steps

| Alert | Look at | Usually |
|---|---|---|
| GPU jobs failing | Modal's status page; our and Modal's spending limits; the last deployment | jobs that allow it are already on CPU; roll back the deployment, or raise a limit |
| Cold starts slow | was there a deployment? | fill the snapshots (`deployment.md`) |
| CPU queue growing | nodes online, engine restarts | start or add a node; ask the product modules or callers to use GPU for waiting users |
| A node offline | the server, its private network, its token | its jobs have already moved; repair or replace it |
| Hatchet dropping jobs | Hatchet's logs and database | the reconciler covers it; if it continues, rebuild Hatchet (`deployment.md`) |
| Quality moved after a release | the changed results, read against the build before | mark the build `replaced` and roll back (`deployment.md`) |
| Main server down | the provider's console | restore as in `deployment.md`, under an hour |
| Spending at 100 % | which product used it, and on what | look for a loop or a leaked key before raising the limit |

These steps are tried once before launch, on purpose: one node stopped, one bad release rolled back, one restore of the database.

### Drills that exist

Both run the real loops against a real Hatchet, from `backend/`, with the settings `make go` uses:

- **Hatchet away for 2 minutes:** `go test ./internal/processing/internal/dispatch -run TestHatchetIsAway -slow -v`.
- **Hatchet's database lost** while a node works for longer than 2 minutes: `-run TestHatchetLosesItsDatabase -lose -v -timeout 12m`, in a worktree whose setup may be destroyed (`make up SLOT=3`). When it says `LOSE NOW`: remove the Hatchet containers and their volumes, take the two token lines out of `dev/.env`, and `make up`.
