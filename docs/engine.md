# The engine: what it imposes, and how it moves here

Read this before touching anything that runs the engine or brings its code over. The reference implementation is `/home/ubuntu/quran_exp/engine1-fork` (its own `AGENTS.md` explains it). It keeps being improved there; check `git log` before relying on a number below.

## What it imposes on the platform

Measured in engine1-fork (`docs/CONCURRENCY.md`, `docs/TIMING.md`, `docs/PLATFORMS.md`) unless marked otherwise.

| Fact | Number | Consequence |
|---|---|---|
| Size of one loaded engine | about 4.5 GB on disk; 3–4 GB RAM on CPU, 6 GB at the peak of a 58-minute file; about 5 GB of GPU memory | Engines stay loaded. Loading per job is never acceptable |
| Start | about 70 s on CPU; on Modal 8–13 s for a whole short job when a snapshot is restored, 37–56 s when it is not (projectq spike, 12-21; engine1-fork quotes 7–9 s) | A new CPU node takes minutes to be useful. On Modal the start is the user's wait: see "How fast it is" in `system-design.md` |
| CPU speed, 4 vCPU | 3 min of audio in 50–67 s; 20 min in about 9.5 min | |
| GPU speed, A10G | 3 min in about 6 s; 20 min in about 47 s | |
| Jobs per process | one: per-job state lives in module globals | One slot = one engine process |
| Best packing | 2 engines per 4 vCPU / 16 GB; 2 per A10G container | |
| Hard recordings | can take several times what their length suggests | Limits scale with length and leave room |
| CPU against GPU | identical on every recording compared directly; rare ones can differ over the whole corpus | Every Recognition says where it was made |
| Burstable servers | a t3 lost 30–60 % of its CPU to throttling | CPU nodes need steady CPU |
| Cost | about $0.04 per hour of audio on Modal at 2 jobs per container, in batch; a container up all day about $34 | A rented CPU server comes to about the same per hour of audio only while it is busy, and is some 10 times slower. CPU nodes pay off because the servers are there anyway (R6) |

## The two functions

```
listen(audio, on_stage) -> Recognition        expensive, needs models, runs on nodes
render(Recognition, sources, options) -> Rendering      about 10 ms, needs only translation tables, no models
```

That the split is sound was checked on 2026-12-19: a finished result re-rendered from Yusuf Ali to Pickthall was identical to running the engine directly with Pickthall (one 30 s recording, 7 captions). First use of a source loads its tables in 1.5–2.4 s; three sources held about 0.9 GB. **Still to do:** the same check over the whole corpus, as part of the migration.

`on_stage` does not exist yet: today's worker reports its stage times only when the job ends. Live progress needs it.

## Moving it

1. Freeze engine1-fork at a tag. It is the reference.
2. Move only the runtime (about 60 of its 230 modules) behind `listen` and `render`.
3. Acceptance: **identical JSON** on the census (716 recordings), the 101 real videos and the QAB excerpts. Only after that, clean up, one step at a time, each step checked the same way.
4. Models become versioned, checksummed files in object storage.

Accuracy work follows the owner's rules in `engine1-fork/docs/WORKING_AGREEMENTS.md`, wherever the code lives.

## What stays behind

| In engine1-fork | Here |
|---|---|
| Dozens of environment variables as settings | One typed options object per call |
| Per-job state in module globals | State in a job object; separate processes only to contain crashes |
| The engine decides where it runs (`backend.py`, Modal and server code inside it) | The engine computes. Placement belongs to the control plane |
| Translation written while the captions are built | `render`, separate |
| Audio extraction and the preview video inside the engine | Extraction is its own step; there is no preview |
| Hidden caches on disk | Explicit caches with explicit keys |
| One JSON line on stdin / stdout | A typed function call inside the node worker |
