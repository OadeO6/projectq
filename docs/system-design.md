# System design

The current best design, not a contract. Each part carries a mark that says how firmly it stands:

- **[tested]** we ran it and it held. Evidence: `../spikes/hatchet/README.md`.
- **[decided]** settled in a decision record (`adr/`), named beside it.
- **[proposed]** reasoned, not yet tried or agreed. Expect to change it.

Changing it is expected (R24): see "Changing the design" in `../AGENTS.md`. Words with a capital (Audio, Recognition, Job, Node) are defined in `../GLOSSARY.md`; R-numbers are in `requirements.md`.

## The whole

```
 client app ──► product modules           (users, tiers, notifications; later, in the same backend: 0015)
                    │  API: job + mode + priority          ▲ events: progress, completed, failed
                    ▼                                      │
        ┌───────────────────────── control plane (Go) ─────┴──────────┐
        │ jobs · events · Recognitions · reconciler · step logic      │──► our Postgres
        └───────┬───────────────────────────────▲─────────────────────┘
                │ start / cancel a task          │ stages, results (HTTPS + node token)
                ▼                                │
             Hatchet ──► its own Postgres        │
                │ gRPC, opened by the nodes      │
     ┌──────────┼─────────────────┐              │
     ▼          ▼                 ▼              │
  light      pull nodes        GPU adapter ──────┤
  workers    (VPS, main        │ start / collect / cancel a call
  (prepare,   server; later    ▼
  render)     a GPU box)     Modal account A, B, another provider

  object storage (R2): uploads, normalised sound, Recognitions, caption files ──► CDN ──► viewers   (`storage.md`)
```

Three rules hold it together:

1. **Our database is the record; Hatchet only moves work.** [decided 0003]
2. **Everything can be repeated.** Any task may run twice; the first accepted result wins. [tested]
3. **Viewers never touch this system.** They read files. [decided 0009]

## The path of a job

| Step | Who | What happens |
|---|---|---|
| 1 Accept | control plane | Stores the job (mode, priority, user key, sources), then answers. From here it cannot be lost [tested] |
| 2 Prepare | light worker | Reads the upload; from a video it copies the sound out unchanged and stores it beside the video (R29). Checks it, measures its length, hashes its sound, stores normalised audio. 0.7–1.5 s for recordings of about a minute; 46 to 59 s for one of an hour, because an MP4 whose edit list ffmpeg does not follow is decoded twice (21 s each): one way of decoding halves it (`engine.md`, the clean-up) [measured, last on 12-27 with our own `prepare`] |
| 3 Reuse? | control plane | A Recognition for this Audio exists: go to 6. One is being made: wait on it [tested, 0010] |
| 4 Recognise | a node | Task `recognize-cpu` or `recognize-gpu`. Reports its stages and its result; the control plane stores the Recognition [tested without 2, 3] |
| 5 Accept result | control plane | First one wins; a late copy is refused and noted [tested] |
| 6 Render | light worker | The main Source, plus any the job asked for [decided 0002] |
| 7 Tell | control plane | Event to the product module or caller, which notifies the user |

The background loops (the sender, the **reconciler**, the checker) run as one copy at a time, each behind a Postgres advisory lock, so that several copies of the backend can serve traffic [decided 0015]. The reconciler compares every open job with Hatchet: one Hatchet does not know is sent again, one whose run failed for good is marked failed. Without it both would hang forever [tested]. The spike asks about one job at a time; the real one must ask for many at once, and wait a while after sending before it asks (`data-model.md`, "Sending").

The control plane starts each step when the one before it is recorded; there is no parent workflow [decided 0004]. Classifiers (R3) will be further tasks started after step 2, side by side with recognition; the job completes when all its required steps have.

**Usually the upload is the sound** (R16): the client copies the audio track out of the video without re-encoding. On the test clip it was 250 KB against 5.7 MB; the decoded samples and the captions were identical [tested, one clip]. Re-encoding on the phone could change words and needs a measurement before it is allowed. A video is accepted too, and kept with its sound (R29).

## What we store [core tested, record 0010]

`data-model.md`. In one sentence: a Job waits on Work, Work is done once per Audio, its result is a Recognition, and Renderings are made from that. Large content lives in object storage and the database holds its keys (`storage.md`); Hatchet's inputs carry ids only.

## Tasks and reports [built on both sides; `call` comes with M2]

What the control plane and a worker say to each other, step by step. The exact fields are in `../packages/contracts/schemas/` (`tasks`, `node`), with examples beside them.

```
control plane                 Hatchet                    worker
  │ stores a Dispatch           │                          │
  │ run(ids) ──────────────────►│ hands over the ids ─────►│
  │◄──────── start: dispatch, a random key, node, build ───│   POST /node/v1/start
  │ makes an Attempt ─── the order, or "unwanted" ────────►│
  │◄──────── progress: stage began, or how far ────────────│   POST /node/v1/attempts/{id}/progress
  │◄──────── call: the provider's call id (GPU only) ──────│   PUT  /node/v1/attempts/{id}/call
  │◄──────── exactly one result or failure ────────────────│   POST /node/v1/attempts/{id}/result | failure
  │ the answer: accepted, late or kept ───────────────────►│
```

| The worker sends | It gets | And then |
|---|---|---|
| `start` | the order | works |
| | `unwanted`: done already, nobody waits, or the day's GPU budget is used up | ends the Hatchet task without working. What happens instead, a CPU Dispatch or a failed job, the control plane has decided |
| `progress`, `call` | `standing` | goes on, or, when not wanted any more, kills the engine or cancels the provider's call, sends the failure `cancelled`, with the `usage` of a call if there was one, and returns `unwanted` to Hatchet. So a job cancelled at the moment a paid call is made still stops it, also when Hatchet's own cancel does not arrive |
| a result | `receipt`: `accepted`, `late` or `kept` | ends the Hatchet task normally |
| a failure, `retryable` | `receipt`: `accepted`, or `late` when another result came first | raises, and Hatchet tries again: a new `start` with a new key, a new Attempt |
| a failure, not `retryable` | the same; the Work has failed for good | raises Hatchet's "do not retry" error |
| the failure `cancelled` | the same; it ends the Attempt and never fails a Work, whoever cancelled | after `wanted: false`, returns `unwanted`. When Hatchet stopped the task, raises; the reconciler then sees whether the Work still needs doing. A task that ran out of time sends `timed_out` instead |
| anything not taken | a 4xx status and `refusal`: an unknown Dispatch or Attempt, a document that breaks its schema | logs it and raises. The same message again would be refused again |
| anything | 401 or 403: the worker's key, or its name, is not known. That says nothing about the message | keeps a result for ten minutes and anything else for a minute and a half, for a key that is being replaced. After a minute the worker takes no new work, delivers what it can and ends, to be started again. It asks again by itself, so one that is idle hears that its new key is known. Each worker asks at its start whether it is known, with a `start` for a Dispatch that nobody made (`019b4a10-7c00-7a14-8000-000000000014`), and connects to Hatchet only then: a wrong key uses up no tries |
| anything | no answer, a 5xx, or something that is no answer of ours | keeps the message and sends it again until it is answered; that is how work survives a lost connection. While a `start` waits, the worker asks Hatchet for more time, so that an outage of ours is not counted as a try that failed |

- **Hatchet carries ids and nothing else.** Every node's token can read the input of every run (`security.md`), so an address in an input would be readable by all of them; and a run may wait longer than an address lives.
- **`start` fetches the order**: signed addresses made at that moment, the length, the longest accepted recording. This is also where the control plane learns that an Attempt began, so there is no separate "started" report.
- **The key makes `start` repeatable.** The worker makes it once each time Hatchet hands it the task. The same key gives the same Attempt with fresh addresses, which is also how a worker renews addresses that ran out.
- **A worker reports at least every 30 s while a task runs**: when the engine says nothing new, the worker repeats the last `progress` with the next `n`. Whoever hears nothing for 2 minutes may then conclude that nobody works on it (`data-model.md`, "Sending"). Today's engine reports only at its end, so this is the worker's job.
- **Progress is counted (`n`)**, so one sent twice is stored once. A stage ends when the next begins, so durations come from the times alone (R13). A stage is any code; the ones known today are listed in the schema.
- **A result can be sent again** after a lost connection and gets the same answer. `accepted`: it is the result. `late`: another came first. `kept`: nobody waits any more, but it was paid for and the next who asks gets it (`data-model.md`).
- **`usage` comes with a failure too**: a GPU call that failed costs money like one that worked (R30). The day's count holds each call once, by its id: from the moment `call` reports it, at the most it can cost (its time limit), and at what `usage`, which names the call, says once that arrives. An adapter that dies leaves no call uncounted, and two that collect the same call do not count it twice.
- **Warnings about the file belong to the Upload**, not to the Recognition: two uploads with the same sound share one Recognition, and only one of them may be cut short.
- **A render's result repeats what a job shows** (percent, surahs, review), so the control plane needs neither the file nor the Quran text.

Both sides check every document against its schema and its rules. A result is kept for years, so the control plane does not rely on the worker having checked it. What it also compares, because no single document shows it: `node` is the name its token was made for, and the Attempt is that node's; the Recognition's `build` and `mode` are those of the `start` and the order (R12); its `duration` is the Audio's.

## Nodes [tested, decided 0006]

**Pull node.** One Python process connected to Hatchet, with one engine process per slot.
- The engine is loaded once, by the main process only. Hatchet's SDK starts a helper process that imports the worker file again: an engine loaded at import time was loaded twice (4 GB and 55 s wasted in the test).
- An engine dies with its node (`PR_SET_PDEATHSIG`).
- Cancel means killing the engine process. The next job then pays the reload (about 70 s on CPU), so it is loaded again at once, not when the next job comes [built]. A spare would hide the wait and cost 4 GB [not now].
- Without network, a node finishes its work and delivers it when the connection returns.
- On the main server the node runs under CPU and memory limits, so that it cannot starve the API [proposed]. Not under 10 GB for each engine, or its captions get worse (`engine.md`): whether the main server has room for one beside everything else is open.
- Adding a node: install, give it a token, start it. Removing one: stop it with enough grace; it takes no new work, finishes what it has, and leaves [tested].

**One image per engine build**, made from one lockfile, in a CPU and a GPU variant. Servers and Modal run that image, so "which code made this" has one answer everywhere, and a node says which build it runs. [proposed]

**When to add a server.** The measure is the seconds of audio waiting, divided by what the nodes process per second, not the number of jobs: one hour-long recording is not one 30-second clip. A 4-vCPU server with two engines does about 3.7 hours of audio per hour. The owner adds and removes servers by hand for now. [proposed]

**Adapter.** Follows many provider calls at once. The spending limit is a rule in Hatchet with one fixed key, shared by all adapters of that provider account, never the adapter's slot count.

## Limits, failures, stuck work

Every task sets its own limits, because Hatchet's defaults would hurt us (`research/orchestrator.md`).

| What goes wrong | What happens | |
|---|---|---|
| No node online | The job waits and runs when one arrives | tested |
| Hatchet loses a run | The reconciler stores a new Dispatch, and it is sent again | tested |
| Hatchet is away, or we stop between storing and sending | The Dispatch waits and is sent afterwards; its key keeps it to one run | tested (`data-model.md`, "Sending") |
| A node dies mid-job | Restarted elsewhere after about 28 s | tested |
| A node loses its network for a short time | Nothing; it carries on | tested, 12 s |
| ... for longer | Another node runs the job too; the late copy is refused; the node works again afterwards | tested, 120 s |
| The adapter dies mid-call | The next one collects the same call after about 28 s; paid once | tested on live Modal |
| Hatchet restarts | Running and waiting jobs all complete, none twice | tested |
| The control plane restarts | Same | tested |
| The user cancels | Engine stopped within 0.1 s, slot free at once; a waiting job never starts | tested |
| A recording crashes the engine again and again | After 3 attempts the reconciler marks the job failed; the next job is unharmed | tested; the job shows `processing_failed`, the Work remembers the code and the build |
| The provider is down | Retry; use the other mode only if the job allows it (R8) | proposed |
| Modal refuses for its own budget | As a provider outage | proposed (`security.md`) |
| A stage takes far longer than its history | Marked slow, the owner told | proposed (`operations.md`) |
| Hatchet's database is lost | Set up again empty; every open job completes from our records | tested (0014) |
| Our database is lost | Restored from continuous backup; minutes lost at most | proposed (`deployment.md`) |

The 28 s after a dead adapter is long for someone watching the screen (R9). Two adapters would halve the exposure, not the delay; shortening it needs our own quicker check. Accept for now.

## Progress and timing (R13)

Every change is an event with two times: when it happened and when we heard of it. A duration is the difference of two events, so time in the queue is measured like any stage: `queued → started → read → acoustic → decode_repair → captions → result → render → completed` for the recognition of a known sound (every stage's name: `known_stage` in `../packages/contracts/schemas/node.schema.json`). In the spike all 800 completed jobs had every time recorded [tested].

- **Shown to the user:** the current step, and an estimate from the history of that mode and length. [proposed, `operations.md`]
- **Stuck:** no heartbeat (Hatchet, 30 s); a stage beyond several times its usual length; the oldest waiting job of a mode beyond its target.
- The engine must learn to report its stages while it works; today it reports them only at the end (`engine.md`).
- The client reads progress as a stream of events (SSE), or asks for the job. [proposed, `api.md`]

## How fast it is (R9)

Measured with a 30 s recording, real engine, everything but the upload and rendering:

| | Total | of which engine |
|---|---|---|
| GPU, container already running | **3.0 s** | 1.5 s |
| GPU, no container running, restored from Modal's snapshot | 8–13 s (5 of 8 starts) | 3.3 s |
| GPU, no container running, no usable snapshot | 37–56 s (3 of 8 starts) | 3–4 s |
| CPU, node idle (this shared 4-vCPU server) | 14 s | 14 s |

Of the 3.0 s, 1.3 s went into handing the audio to Modal. Measured alone on a warm container (12-22): sending the call takes about 0.4 s (0.8 s the first time), collecting the result about 0.5 s after the engine is done; `import modal` costs 0.85 s once per adapter process. About 0.9 s is Modal's own; the rest was the spike's polling. A warm short job should come to about 2.5 s. Hashing takes no measurable time; preparing adds about 1 s that the table does not include.

Handing a job to an idle node takes 44 ms (median; 62 ms at the 95th percentile). The orchestrator is not what a user waits for: a cold container is. We live with that and keep nothing running (R27).

**Making the 7-second start the normal one.** Modal's snapshot fits only the type of machine it was made on, and its documentation says a GPU app needs 2–3 of them per GPU type before starts are reliably fast; every deployment throws them away. Our 8 starts fit that: the 3 slow ones each made a new snapshot, the other 5 reused one. So a deployment ends by starting cold containers until several in a row are fast, a few cents each time, instead of leaving the slow starts to the first users. [proposed: the explanation fits what we saw, but has not been tested by a fresh deployment]

Rejected by the owner on 12-21 for its cost: starting a container before a job exists, and keeping one alive between jobs (5 minutes $0.12, all day $34).

## Priority and fairness

> Fairness between users waits (R31). Priorities stay: they are about the flow, not about users.

Three priorities, set by the backend: someone is waiting / normal / background. A waiting user's job overtook a backlog of 30 at the next free slot [tested].

Fairness between users needs each user's limit to be **at most the number of slots of that pool**. Equal to it is best: a user alone used all 4 slots (10 jobs started in 2 s), and a second user still started 0.08 s after arriving behind 120 of them [tested]. With a limit far above the slots (100 on 4), the second user waited 15 s, because Hatchet had already handed the first user's jobs on; with 2 on 4 they started at once, but a lone user used only half the pool [tested]. So the limit is the pool's slot count, kept up to date as nodes join and leave.

## Security

`security.md`: keys and what each may do, limits and the GPU spending ceiling, and reading uploads safely (a disguised upload was tested there). Hatchet's gRPC needs TLS before any node outside the main server connects; the spike runs without it, on localhost.

## Left for later, with room kept (R21)

Billing; Kubernetes; the monitoring stack (the event log is made to feed it, and a checker in the control plane stands in until then: `operations.md`); acoustic fingerprints for re-encoded copies (0008); NATS as the social platform's event backbone; links as input (a new kind of Upload; everything after step 2 is unchanged).
