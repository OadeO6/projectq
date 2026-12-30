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
| `db_cut_off_total` by `why` | `too_long`: Postgres ended a question or a transaction at our limit of 10 s; `no_connection`: no connection could be opened, within 5 s or at all; `commit`: no answer to a commit within 5 s. On a starved machine all three happen with nothing broken, and all are safe |
| `dispatch_oldest_due_seconds` | for how long the oldest Dispatch that is to be sent has waited for it; 0 when all is well. One whose start has failed counts from when it was made. The same from every copy |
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
- **The workers answer the same pair**, on their internal side. Their `/readyz` names each engine and says whether it is loaded (the light worker has none: it renders by itself); `control plane`: whether our backend knows this worker by its key; and `hatchet`: whether Hatchet takes its heartbeats. The last comes from the helper process of Hatchet's SDK, over localhost, because the SDK's own status stays `HEALTHY` for a worker that Hatchet refuses (tested).
- **A worker connects to Hatchet once its engines are loaded.** Before, it would be handed work that it cannot do. Until then `/readyz` says what is missing, and the log why. The light worker has no engine to wait for: it reads the translations before anything else, and until that is done it answers nothing, `/healthz` neither. That takes some seconds, and a minute and a half was seen on a server without processor time to spare: whoever restarts it by `/healthz` gives it more than that to start. A folder that is damaged ends it, and the log says which file.
- **A worker ends itself for a trouble it does not get out of**, with status 1, once it has finished and delivered what it had (`node.py`). Whoever runs it must start it again, always (`deployment.md`). There are three:
  - Hatchet does not know it any more, for a minute: its database was lost or restored, or the token changed, and the SDK would try for ever with what it was given at its start. A new start registers anew, with the token that is in the file by then. The worker asks Hatchet itself: "no such run" and "not with this token" are the answers of one that is well. While Hatchet is away, or answers `INTERNAL` because its own database is away, the worker stays and finds back by itself.
  - An engine is gone for 5 minutes: it ended three times in a row before it was loaded, or has been loading for an hour. What waits for it is given back a minute later, all of it together, when the worker takes nothing new any more: that costs each of these runs one of its three tries. A worker whose engine has not loaded since its start has taken no work yet, and ends after those 6 minutes too. To load an engine takes 70 to 90 s, also after every cancel, and on a server without processor time to spare up to twenty times as long (1391 s, 2026-12-28); one that still loads is waited for. The price: an engine that hangs while it loads holds the run that waits for it for 66 minutes, and that up to three times.
  - The control plane does not know it any more, for a minute: its key was taken away. It would use up the tries of each job it is handed. It asks once more before it ends: the key may be back.

## What counts as trouble

| Check | Trouble when | Why this number |
|---|---|---|
| **A GPU job waits** | waiting over 30 s without starting | a cold start takes 8–13 s, a slow one up to 56 s |
| **CPU jobs wait** | seconds of audio waiting ÷ what the nodes do per second > 15 minutes | a long recording may wait; a pile-up may not |
| **A stage runs long** | over 3× the usual time for that mode and length | history per stage; slow, not yet stuck |
| **A job is stuck** | no heartbeat for 30 s | Hatchet then moves it (tested: 28 s) |
| **Jobs fail** | over 5 % in an hour, or 3 in a row on one node | one bad file is normal; a pattern is not |
| **Sending is stuck** | the oldest Dispatch to be sent has waited for it for over 1 minute (`data-model.md`), also one that is tried and fails again and again | it goes out within a second when all is well; this shows before a job is late |
| **Hatchet drops jobs** | the reconciler sent any job again | it should never be needed in normal running |
| **Nodes** | fewer online than configured; an engine restarted twice in an hour | |
| **GPU spending** | 80 % of the day's limit; 100 % | R30 |
| **Modal** | a GPU call failed; a cold start over 30 s | a missing snapshot, or Modal itself |
| **Quality of a build** | after a release, the share of results needing review, of uncertain captions, or of "no recitation found" moves well away from the build before | wrong captions are the worst outcome (R4); a release can cause them without crashing anything |
| **Upkeep** | a disk over 80 %; a backup older than 26 hours; a certificate expiring within 14 days | |
| **Callers** | API errors over 1 % in 5 minutes; many refused keys or rate limits from one place | |

## Our time limits, and what they do when only the server is slow [read and changed 2026-12-28]

On 2026-12-27 and 28 this server had no processor time to spare for hours: load 60 to 130 on 4 cores, 60 % taken by the host. Several limits fired with nothing broken. Production can get there too, so each was looked at for that case: is it safe when it fires for no fault, and does one see it? Those that were not safe are changed, and in **bold**; each row says what it was before. What a caller hears whose request did not arrive in time is changed too.

| Limit | Where | When it fires though nothing is broken | Safe | Seen by |
|---|---|---|---|---|
| **10 s** for every question to Hatchet; it was 2 s for "is it there?" | `dispatch/sender.go`, `reconciler.go` | the round ends, the next comes 1 to 10 s later. With 2 s nothing at all would have been sent for as long as Hatchet took longer than that | yes, since 2026-12-28 | "sending stopped", "cannot look after the runs"; the checker's "Sending is stuck" |
| 10 s for a start | `dispatch/sender.go` | Hatchet may have taken it: the next try has the same key and finds that run. **In its first hour it is not held against the Dispatch**: before, a start that timed out six times while others went out failed its job. After an hour it is, or a start that Hatchet never answers would be tried for ever (`data-model.md`) | yes | "a start failed" |
| 2 minutes of silence | `jobs.Silence`, in `jobs/attempts.go` | nothing by itself: work is sent again only when Hatchet has also lost or ended its run | yes | "sent again", `dispatches_sent_again_total` |
| 1 minute without a round of the reconciler | `gap`, in `dispatch/reconciler.go` | the silence of the nodes counts for nothing for the next 2 minutes: later, never wrong | yes |  |
| 5 s for an answer on a loop's own connection | `db/lead.go` | the lock is given back, and the loop leads again a second later, here or in another copy. A round is made each time before the next question, so the work goes on | yes | "not leading: the database connection failed" |
| 25 s until Postgres ends the session of a leader that went silent | `db/lead.go` | it is the system's network code that answers, not our program: a busy server does not make it fire | yes | the same |
| 30 s for a worker's message, then it is said again | `control.py` | the control plane may have taken it: the second one changes nothing | yes | "the control plane does not answer" |
| 20 s between a worker's reports | `attempt.py` | later reports; see the 2 minutes of silence | yes |  |
| 30 s without a heartbeat to Hatchet (its own limit; it beats every 4 s, and 5.5 s were seen) | Hatchet | it hands the run to another node while the first goes on. Both work, the first result counts, the other is `late`. On a CPU that costs time; **before a paid call is made twice for it, M2 must look at this** | for a CPU, yes; for a paid call not yet looked at | two Attempts of one Dispatch |
| 60 s in which Hatchet is well and does not know a worker | `node.py` | the worker takes nothing new, delivers what it has, ends, and is started again | yes | "this worker ends, to be started again" |
| **5 minutes without an engine, but only when it is gone; one that loads has an hour** | `kept.py`; the times to load in `engine1/link.py` | before, whatever waited for an engine that was slow to load failed, three times over, and so did its job. The engine took 554 to 1391 s at a load of 100 and more, and 70 on a quiet server | yes, since 2026-12-28 | "does not load any more" |
| **Rendering 10 minutes** (it was 2), **preparing 60** (20), **listening half an hour and 6 times the length** (5 minutes and 6 times), which alone counts from when a loaded engine is there | `light.py`, `cpu.py` | the Attempt ends as `timed_out` and is tried again, three times in all. A tool or an engine that hangs is noticed that much later: that is the price | yes, since 2026-12-28 | "the attempt failed", `timed_out` |
| **Storage is tried for 10 minutes** (it was 30 s) | `files.py` | storage that was away for two minutes threw finished work away, three times over, and failed the job. Rendering has 10 minutes in all, so there the Attempt ends as `timed_out` first | yes, since 2026-12-28 | "storage did not take it, trying again" |
| **A recording waits 10 minutes for memory**, asked again every 30 s | `engine1/link.py`, `ROOM` | the engine refuses before any listening when too little memory is free (`engine.md`). Before, that was taken for a fault of the file: the recording failed for good, and its caller was told that it is too long. Tried again without a wait, all three tries would be over in a moment, and so would those of all that waits behind it. The wait counts as listening, whose half hour is long enough for both. So does the time to load, if the engine is lost while a recording waits: on a starved server that is too much (10 minutes and 1391 s), the Attempt ends as `timed_out` and is tried again. The wait happened on the next day, in the drill with the real engine: refused six times, a recording of 12 s was heard at the seventh asking, after 4 minutes, and delivered | yes, since 2026-12-28 | the ERROR line "this node has too little memory", with what the engine needs and has |
| 60 s without a key that is known, 90 s for what the worker was handed, 10 minutes for a result | `node.py`, `control.py` | nothing: a backend that is slow or away does not say that a key is unknown | yes | "the control plane does not take our token" |
| 10 s in all to see whether Hatchet is there: 7.5 for the question, and the rest for a connection of our own | `dispatch/hatchet.go`, `CheckEngine` | a new client of Hatchet's SDK takes the place of the old one, which cannot be closed | yes, but it only grows: 2 connections after 4 h 43 min under this load, 1 after 16 h with 35 changes of `/readyz` | the connections to Hatchet of the backend |
| A transaction: 10 s | `db.Serving`, as Postgres's `transaction_timeout`; waiting for a lock counts | Postgres ends the connection and undoes the transaction; a caller hears 500 `internal`, `retryable`, a worker 503, a loop goes on in its next round | yes: nothing was done, and the same again is one job, one Attempt, one result (`TestManyAtOnce` repeats what was cut off, and every rule holds) | `db_cut_off_total{why="too_long"}`; an ERROR line with 25P04 |
| Opening a connection to Postgres: 5 s | `db.Open`, `ConnectTimeout` | as above, before anything was done. On 2026-12-28 all 26 creates that two runs of `TestManyAtOnce` lost were this limit, at load 74 to 95; in a later run, at load 118, creates were lost to the 10 s as well | yes | `db_cut_off_total{why="no_connection"}` |
| Commit and rollback: 5 s | `db.InTx`, `endLimit` | we do not know whether it was stored, and say 500 or 503 | yes, because every move may be said twice: a create finds its job by its key, a result its own answer | `db_cut_off_total{why="commit"}`; the same ERROR line, "commit:" |
| A readiness check: 2 s | `health.limit` | `/readyz` says 503 and "no answer within 2s" of a dependency that is only slow, and is well again 5 s later | yes: restarts look only at `/healthz`, which asks nobody. The check of Hatchet is also where a new client is made: see "10 s in all" | `dependency_up`, and one line "readiness changed" each time |
| Reading `/metrics` from the database: 2 s | `checker.Metrics` | `dispatch_oldest_due_seconds` and `jobs_open` are missing from that answer. They are never shown as 0 | yes, but whoever watches must take a missing line for trouble, not for calm | the lines are missing |
| Is the file in storage: 10 s | `uploads.answer` | the caller who said "uploaded" hears 500, `retryable`; the loop ends its round and goes on behind that job in the next | yes: only a clear "not there" lets a job expire, never silence | a WARN line "cannot look for uploads", once |
| Storing a Recognition: 20 s | `processing.putLimit` | the worker hears 503, keeps its result and says it again. The file of the first try may be there all the same, a few kB that nobody reads | yes: the row is written once, whichever try gets there | an ERROR line `store_recognition` |
| A request's headers 10 s, the whole request 30 s | `cmd/server`, `reading` | headers that come too late: the connection is closed without an answer, and a caller tries again. A body that does: 408 `request_incomplete`, `retryable`. Until 2026-12-28 it was 400 `bad_request`, not retryable: a caller would have given up a good job | yes, since then | `http_request_duration_seconds{status="408"}` |
| A stream's sign of life: every 15 s | `httpapi.silence` | nothing: it is sent late. A question to the database that fails, or is not answered, is asked again; the stream ends 30 s after the first of them, or up to 15 s later, and the client connects again. Until 2026-12-28 one failed question ended it, and every client would have come back at once | yes: every event is the whole job | an ERROR line "a stream broke off" |
| Stopping: 7 s for open requests | `cmd/server`, `grace` | requests are cut off, and their transactions undone | yes: the same again | a WARN line "requests cut off" |
| An upload's address: 1 hour, its job: 1½ hours | `uploads.AddressLife`, `patience` | nothing that starvation of the server brings about; a client that is slow for an hour and a half must make a new job | yes: the job says `expired` | the job's event |
| A worker's addresses: 30 min | `processing.fileLife` | storage answers 403, and the worker asks for new ones with the same key | yes: the same Attempt | nothing to see |

The whole path passed its five cases at a load of 100 (`tests/test_path.py`, 2026-12-28): nothing lost, nothing done twice, every caption right. A drill that starves the processors on purpose was considered and is not made: that run was one.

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
