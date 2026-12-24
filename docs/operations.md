# Seeing trouble

What counts as trouble, how the owner hears of it, what a waiting user is told, and the first steps when something breaks. Read before adding a check or an alert, or when something is wrong. **[proposed]**; the thresholds are first guesses from the measurements cited, to be corrected from real traffic.

## Without a monitoring stack yet

A full monitoring and tracing stack comes later (R21). Until then a **checker inside the control plane** runs every minute: SQL over our own tables (jobs, events, Work, Dispatches), plus Hatchet's metrics endpoint for slots and reassignments. It writes what it finds as events and sends alerts. The event log already holds every time and stage (R13), so a stack added later reads the same facts; nothing is thrown away.

## Traces and metrics: the groundwork [proposed; R39, built in M0b]

Laid now, while the code is small, so that M1 is written with it rather than retrofitted. Where traces and metrics are kept and looked at comes later (R21).

**Traces** follow one request or one job through every part.
- **OpenTelemetry**, the standard, in the backend and the workers.
- **The trace travels with the work:** in HTTP as the W3C `traceparent` header; into Hatchet in the run's metadata (Hatchet's SDKs have OpenTelemetry support: check what they carry by themselves); back from a worker on its reports to the backend.
- **Every log line written inside a trace carries `trace` and `span`** next to the job's ids, so a log line leads to its trace and back.
- **Sent nowhere by default.** With no exporter set, nothing leaves the program and nothing breaks. One setting points it at any OTLP receiver later. In `dev/`, a local receiver on localhost proves that the traces arrive whole.

**Metrics** are counts and times, scraped from an endpoint.
- **`/metrics` in the Prometheus format**, which every monitoring stack reads. On the internal side only, like `/readyz`.
- **From now:** requests by route and status, with their times; the database pool; each readiness check; the build; the Go and Python runtimes.
- **From M1, added as each part is built:** jobs by state, time waiting per mode, time per stage, the reconciler's resends, Hatchet's slots, the day's GPU spending.
- **Workers expose theirs too,** on their internal side. Hatchet's engine has its own.
- **Labels stay few and bounded:** a route pattern, a status, a mode, never an id. An id per label would grow without end.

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
- **`/readyz` answers from a result at most 5 s old**, so frequent probes do not hit the database, Hatchet and R2 each time.
- **`/readyz` answers only on the internal side** (localhost, later the private network), never through the public address: its detail describes our insides. Neither endpoint shows a secret.
- The workers get the same pair when they are built; Hatchet already sees whether a worker is connected.

## What counts as trouble

| Check | Trouble when | Why this number |
|---|---|---|
| **A GPU job waits** | waiting over 30 s without starting | a cold start takes 8–13 s, a slow one up to 56 s |
| **CPU jobs wait** | seconds of audio waiting ÷ what the nodes do per second > 15 minutes | a long recording may wait; a pile-up may not |
| **A stage runs long** | over 3× the usual time for that mode and length | history per stage; slow, not yet stuck |
| **A job is stuck** | no heartbeat for 30 s | Hatchet then moves it (tested: 28 s) |
| **Jobs fail** | over 5 % in an hour, or 3 in a row on one node | one bad file is normal; a pattern is not |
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
| **Now** | users are affected: the API down, GPU jobs failing or waiting, jobs stuck, spending at 100 % | a chat message to the owner's phone (a Telegram or Slack bot); repeated every 30 minutes until resolved |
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
