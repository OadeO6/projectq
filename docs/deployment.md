# What runs where, and how a new version goes out

Read this before setting up a server, deploying, or upgrading any part. **[proposed]** unless marked: nothing is set up yet. Sizes come from measurements cited in the text.

## Day one

> **For now (R32):** this one server is the main machine and the processing server. It is shared with other projects and burstable (it loses CPU under long loads), so timings taken on it are not production numbers.

```
                    internet
                       │ HTTPS (API)                        Cloudflare: R2 + CDN (caption files, uploads)
                       ▼
  ┌──── main server ──────────────────────────────┐            ▲ signed addresses
  │ Caddy (TLS) → control plane (Go)               │            │
  │ Postgres: ours          Postgres: Hatchet's    │──── Modal (GPU), called by the adapter
  │ Hatchet engine + dashboard                     │
  │ light worker: prepare, renderer                │
  │ GPU adapter                                    │
  └──────────────────────┬─────────────────────────┘
          private network│(WireGuard): Hatchet gRPC, control plane
              ┌──────────┴──────────┐
         CPU node 1   …   CPU node N        (servers the owner has; R6)
```

| Machine | Runs | Size |
|---|---|---|
| Main server | everything but the engines | 4 vCPU, 16 GB, steady CPU (not burstable). Its parts need about 5–7 GB; the rest may hold one engine under limits (R6), if 10 GB are left for it: with less it leaves a model out (`engine.md`) |
| CPU node | 2 engines per 4 vCPU / 16 GB | as many as the owner adds; one is enough to start |
| Modal | the GPU engine, as today | nothing kept running (R27) |
| Cloudflare | files and the CDN | needs the product's domain on Cloudflare |

- **One private network** (WireGuard) joins our servers. Hatchet and the control plane's node side listen only on it. From outside, only the API on port 443 is reachable, behind Caddy, which also gets TLS certificates by itself.
- **Modal needs nothing from us**: it reads its sound through a signed address and answers the adapter.
- **The light worker renders by itself**, without a second process. It needs a folder with the translations and their tables (its setting `SOURCES`; `engine.md`, "`render`, as it is now"): 50 MB on the disk for each Source, and hardly any memory. Like the models it is no part of the image, but a versioned set of files in R2 under its checksum. The worker checks every file at its start and does not begin with a damaged one.
  - **Every light worker gets the same folder,** and a new Source reaches all of them before the backend's `sources.json` enables it. One that is asked for a Source it has not says that this machine is in trouble, and the run is tried again, perhaps by another worker: three times.
  - **Other tables are another renderer:** `RENDERER` in `light.py` goes up with them. Nothing checks that. Two workers with different tables and one version would write different captions under one name; the name of the set stands in each worker's log at its start.

**One kind of processor per engine role.** The engine's results depend slightly on the processor, through two of its listening models: the reading model and the second model. On AMD the second model writes other text for a stretch of a recording, and the engine's last step then asks a follow-up question that engine1-fork never asked; the stretch of sound is the same on both. It happened on 3 of 688 recordings (`video-f8f8b9a9`, `prayer-baqarah-yasin`, `fatir-b4`). `prayer-baqarah-yasin` does it on the common AMD kind too, on 26 of 26 machines, while Intel gave the reference's result on 2 of 2. `fatir-b4` does it only on one AMD kind (EPYC with AVX-512, family 25 model 17), where three words of 35:16 get other times, by up to 1.2 s; of 24 machines it was run on, it matched engine1-fork on the 23 of the common AMD kind and three kinds of Intel, and differed on the 24th, that AMD kind (2026-12-31, corrected 2027-01-01; details in `engine.md`). So every server that runs the engine for one role has the same kind of processor, and a new kind is adopted only after the fast set gives the same results on it (`plans/later.md`).

## How parts are shipped

- **Every part is a container image**, tagged with the git commit, which it also carries inside as `BUILD`: every trace, metric and log start says which build it is from. Each machine has one Compose file for its role. Deploying is: set the tag, pull, restart. No Kubernetes (R21).
- **Postgres never runs as process 1** (`init: true` in Compose, as in `dev/compose.yml`). As process 1 it inherits whatever a health check or a `docker exec` leaves behind, and when that ends with a code other than 0 or 1, Postgres takes it for a crash of its own: it ends every connection and recovers. `pg_isready` ends with 2 when nobody answers in time, so a busy machine is enough [seen on 2026-12-28, then shown in a container: restarted without an init, not with one].
- **Whatever ends is started again, always** (`restart: unless-stopped`), and with a pause that grows: a worker that Hatchet does not know any more counts on it (`operations.md`, "Health endpoints"). Stopping a node on purpose gives it the time to finish its recording (`stop_grace_period`; the longest that one may take is `limit` in `cpu.py`).
- **Models are not in the image.** They are versioned files in R2 under their checksum; a node keeps a local copy and fetches a set only when it changes. Most releases change code, not 5 GB of models. Modal keeps its own copy in its volume, as today.
- **One lockfile builds both engine images** (CPU and GPU), so both modes run the same code. Whether Modal can start from our image and keep its memory snapshots has to be tried.

## A new engine version: the careful one

1. **Test before anything else.** Replay the census, the 101 real videos and the QAB excerpts on our CPU servers against the build in use, and read every changed caption: the owner's rules in `engine1-fork/docs/WORKING_AGREEMENTS.md`. Never whole sets on Modal (cost). A build that passes is marked `accepted`.
2. **Roll out.** One CPU node first: stop it gracefully (it finishes its jobs, tested), start the new build. Then the others. Then Modal, followed by cold starts until its snapshots are made (`system-design.md`).
3. **Old and new side by side is safe.** Work is not tied to a build: every Recognition records the build that made it, and any `accepted` build's result is reused.
4. **If it turns out wrong**, mark the build `replaced`: its results stop being reused, and the next request for such a sound gets a new one. Deploy the previous tag. Files already handed out stay as they were.

## Other upgrades

- **Control plane.** A restart loses nothing (tested); a caller sees a few seconds of errors and retries with the same idempotency key. Database changes are made in two steps, adding first and removing in a later release, so old and new code can run at the same time. Two instances behind Caddy when a few seconds matter.
- **Hatchet.** The version is pinned. Before upgrading, the spike's tests run against the new version (`spikes/hatchet/`): they are the upgrade check.

## Backups and restoring [decided 0014 for Hatchet's part]

- **Our Postgres**: continuous archiving of its log plus a nightly base backup, to the second provider (B2). At most a few minutes are lost. A restore is rehearsed before launch.
- **Hatchet's Postgres: no backup.** Tested 12-22: we deleted its database while 5 jobs were running or waiting, set Hatchet up again from nothing (28 s), gave the control plane and the node new tokens, and all 5 completed, each once, from our records alone.
- **Files**: bucket locks, and the nightly copy of Recognitions (`storage.md`).
- **Main server lost**: a new server, our database restored, Hatchet started empty, new tokens for the nodes, which then reconnect. Target: under an hour. Written out as steps before launch.

Learned in that test: the reconciler sent jobs again 12 times for 5 jobs, because right after sending, Hatchet does not yet report the new run. Harmless (first result wins) but wasteful. The real one waits a while after each sending before it asks again.
