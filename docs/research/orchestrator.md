# Choosing the orchestrator: options, sources, and what Hatchet really does

Read this before replacing, upgrading or configuring Hatchet. The decision itself is ADR 0003. Product facts were read on 2026-12-19 and 12-21; check them again before relying on them.

## What we need

| Need | Requirement |
|---|---|
| Nodes connect out and take work, each with a slot count | R5, R6 |
| Separate work by mode; later by classifier | R3, R8 |
| Serverless GPU behind a spending limit | R7 |
| Priority, and fairness between users | R3, R9 |
| Retries, time limits, dead-node detection, cancel | R13 |
| Start well under a second | R9 |
| Python workers, control code in another language | R22 |
| Runs without Kubernetes | R21 |

Load to plan for: one million uploads a day is about 12 a second, perhaps 60 at peak; at about 5 tasks each, a few hundred tasks a second. Compute is the bottleneck, not the queue.

## The options

| Option | For | Against, for us |
|---|---|---|
| Postgres queue libraries (River, pg-boss, Procrastinate, DBOS) | One database, simplest | Every node would hold database credentials over the internet; mostly one language each; no fairness or view of the work |
| Redis queues (Celery, RQ, BullMQ) | Familiar, fast | One language each; Redis durability; long jobs collide with visibility timeouts |
| NATS JetStream or RabbitMQ, plus our own logic | NATS is one small binary with "in progress" acknowledgements and good authentication for remote nodes | We would build retries, priority, fairness and visibility |
| Temporal | Complete | Ruled out by the owner (R20): heavy to run, strict determinism |
| Inngest | Strong flow control | TypeScript first; server under SSPL; its connected workers were listed as beta |
| Restate | Light, durable, good with serverless | Pushes work to addresses; our nodes would have to be reachable, and it does not hand out work by slots |
| Trigger.dev | Pleasant to use | TypeScript first; tasks run in its own containers |
| **Hatchet** | Workers dial out over gRPC with slots; priority; fairness by key; retries, limits, cancel; dashboard; Python, Go, TypeScript | Young company; at least once; see the surprises below |
| Our own, completely | Exact fit | Months, on the most critical path |

Hatchet's own figures: hundreds of tasks a second on a 4-CPU database, 2 000 a second in their benchmark on an 8-CPU one.

## How Hatchet behaves: read before configuring it

Version 0.124.6. The spikes ran with Python SDK 2.1.1; the workers run 2.1.2 since 2026-12-27. "Tested" refers to `spikes/hatchet/README.md`.

**Which Python SDK, and when to move it.** 2.1.2, compared file by file with its neighbours on 2026-12-27:
- 2.1.1 → 2.1.2 fixes two things. The listener shared by everything that waits for a run with `await` kept the context of the task that happened to start it, trace included, for as long as the worker lived; it now starts with an empty one. Our log lines take their `trace` and ids from that context, so the listener's lines named a task long over (tried with our log formatter). And `result(timeout=...)` raises `TimeoutError` instead of returning a result that came too late. Nothing of ours waits for a run inside a task (0004): this keeps it harmless if something does.
- 2.1.3 → 2.3.0 add nothing we use: encryption of inputs and outputs (ours are ids only), which now stands in the path of every task's input and output, and more messages that our server does not know.
- An SDK can be ahead of the server: 2.1.0 to 2.1.2 already offer dynamic DAGs, which v0.124.6 does not have. We do not use them.
- So the next move goes together with the server's, or when a fix we need appears.

**Would hurt us by default**
- A task still queued after **5 minutes is cancelled**, and one running longer than **60 seconds** is stopped. Every task sets both limits; `refresh_timeout` extends the second once the recording's length is known.
- A run for a task name that was never registered is accepted, then **dropped without a trace** (tested). Once a name has been registered, runs wait even when no node is online (tested). The first deployment, and any new task name, are the dangerous moments.
- Cancelling a parent does **not** cancel its running children (tested).
- When a run fails for good, nobody tells us; our reconciler has to look (tested).
- The Python SDK starts a helper process that imports the worker's file again: load nothing heavy at import time (tested).
- A task must notice its own cancellation: the flag is set, and our code has to stop the engine.

- The Go SDK **panics** on a token it cannot read; `dispatch` turns that into an error (tested). An expired one it takes, and Hatchet refuses it (tested).
- The Go SDK makes parts of its client at first use without a lock (`client.Runs()`): get them once, before starting goroutines. Found by `go test -race`.
- Both SDKs follow `HATCHET_CLIENT_*` variables, and the Go one a `client.yaml` in the current folder, past what the program sets, and the Python one also reads `.env`, `.env.hatchet`, `.env.dev` and `.env.local` there: our token went to another server (tested). The backend and the workers refuse to start with the variables or `client.yaml`, and the workers do not read the files.
- **The Python SDK never gives up a worker that Hatchet refuses**, and never says so: each of its slow tries sets its own count of 15 back (read), and `worker.status` stays `HEALTHY` (tested, 12-27, with Hatchet's database lost and its tokens with it). Only its helper process knows, at the `/health` it can serve. `projectq_workers.node` asks there, and ends a worker that stays lost. What such a worker had begun it finishes and delivers (tested); Hatchet's Go worker ends its program at once.
- The Python SDK writes its log lines in a form of its own, also from its helper process; `projectq_workers.logs.setup` takes them over, called where the worker's file is imported (tested).

- The Python SDK's OpenTelemetry add-on (`HatchetInstrumentor`) sends every span to Hatchet unless told otherwise; not used (decision 0016). The Go SDK writes the trace into a run's metadata by itself (tested).

- An idempotency key belongs to the task's declaration, as an expression over the input, and so to the worker that registers it. A second start gives an error that holds the id of the first run, also after that run ended or failed, until the key's time is up (tested). The key and the run are stored in one transaction (read), so a start that failed gives the key back. The reconciler stays all the same: for a task name nobody registered, and for a lost database.
- An expression that does not fit the input is no error: the run starts without a key (tested 2026-12-27).
- Runs can be listed by their idempotency keys (`idempotency_keys`), many at once; the list lags by up to a second or so, `GetDetails` does not (tested). Cancelling a run that has ended, or that Hatchet does not know, is no error (tested).

**Good to know**
- Two servers, two answers: runs are started through the engine (gRPC), read and cancelled through the dashboard's container (REST). Either can be away alone, so `/readyz` shows them as two.
- Token capabilities are listed in its source, `internal/permissions/tokens.yaml`; what they mean for us is in `../security.md`. A missing capability is refused with the name of the call: 401 over REST, `PERMISSION_DENIED` over gRPC.
- Heartbeat every 4 s; after 30 s of silence the node is dead and its tasks go elsewhere (tested: about 28 s).
- After its database was unreachable, Hatchet stops reassigning for one minute.
- Priority has three levels and orders runs of the **same task name only**.
- A concurrency limit with a fixed key holds across all workers, including while a dead worker's tasks wait to be reassigned.
- Worker affinity is marked beta. We route by task name instead.
- Serverless endpoints exist as a "Labs" feature: public HTTPS only, 10 minutes at most. We use adapters, which also let us keep the call's id and enforce a spending limit.

## Sources

- Hatchet: [architecture and guarantees](https://docs.hatchet.run/llms/v1/architecture-and-guarantees.md), [timeouts](https://docs.hatchet.run/v1/timeouts), [concurrency](https://docs.hatchet.run/v1/concurrency), [priority](https://docs.hatchet.run/v1/priority), [worker affinity](https://docs.hatchet.run/v1/advanced-assignment/worker-affinity), [performance](https://docs.hatchet.run/self-hosting/improving-performance), [benchmarks](https://docs.hatchet.run/self-hosting/benchmarking), [Docker Compose](https://docs.hatchet.run/self-hosting/docker-compose), [everything in one file](https://docs.hatchet.run/llms-full.txt), [source](https://github.com/hatchet-dev/hatchet)
- NATS: [acknowledgements](https://docs.nats.io/learn/jetstream/acknowledgment), [worker pools](https://docs.nats.io/learn/jetstream/worker-pool)
- Modal: [Go and JavaScript SDKs](https://modal.com/docs/guide/sdk-javascript-go)
- Inngest: [connected workers](https://www.inngest.com/docs/setup/connect), [self-hosting](https://www.inngest.com/docs/self-hosting)
- Restate: [serverless](https://restate.dev/blog/resilient-serverless-agents)
