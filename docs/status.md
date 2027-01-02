# Status

*2027-01-01. Replace what is no longer true; history is in git and in the decision records.*

**Phase:** building. **M1, a recording in and captions out on CPU, is done** (2026-12-29; below). **M0, the foundation, is done and merged into `main`** (2026-12-24; `plans/README.md` has the evidence): the backend starts, answers `/healthz` and `/readyz` and stops cleanly; the contracts between all parts exist with examples; `make up` and `make check` work from a fresh clone.

**M0b, traces and metrics, is done and merged into `main`** (2026-12-26; evidence in `plans/README.md`): a request can be followed through the backend, Hatchet and a worker, in the logs and in a local trace viewer, and `/metrics` answers on the internal side. With it came a docs page, `/docs/` on the internal side, made from the calls the backend really answers (R40, `api.md`).

The design is complete enough to build on: the orchestrator is chosen and tested, and the path up to a finished Recognition has been run end to end with the real engine, on CPU and on Modal, in the spikes.

## Waits for the owner

- Modal's own monthly spending limit, on the owner's Modal billing page, whenever convenient (`security.md`). Our daily one is decided: $10 before production (R30).

- **May a session push its own branch to GitHub?** Today a session pushes only what you said yes to, which is `main` after a merge, and a command can only run there on a commit that GitHub has: so work is checked there after it is merged, not before. Recommended: yes, for branches that hold nothing private. What is pushed is public at once, before its review.

## Next

**Any command can run on a machine of GitHub's** (2027-01-01; R43): `dev/on-github.sh`, described in `code-structure.md`, "Running on GitHub". It is free, and much faster than this server when that is busy. Nothing runs there by itself.

**M1 steps 1, 2, 3 and 5 are done** (2026-12-27 and 28; evidence in `plans/README.md`): what is stored, the rules a job follows, sending, storage on R2, and the API. A job can be made with a key (`make up` prints where it is), its file goes straight to storage, and the docs page shows every call. What is needed but not now, with the moment each must be done by: `plans/later.md`.

**M1 step 4, the workers: a recording goes in and its caption file comes out,** with the real backend, storage, Hatchet, workers and listening engine (2026-12-28; `tests/test_path.py`, and `--drill path`: four recordings, the reference's words and times). engine1-fork listens until our own engine takes its place (M3); our own `prepare` and `render` are in use. The drills have passed: a node that freezes, a node whose network is cut, a restart with work under way, and the control plane away for 15 minutes (`plans/README.md`, step 4). **With that M1 is done (2026-12-29).**

**The order (the owner, 2026-12-29): first our own engine (M3), then the GPU (M2).**

**Our own engine makes the whole way now** (M3, steps 1 to 5; merged on 2027-01-01; evidence in `plans/README.md`): `prepare` takes the sound out of a file, `listen` says what is recited in it and when, `render` writes the caption file. On the 688 test recordings its captions were engine1-fork's, before the marks of the verbs were exchanged (below), in Arabic and in Yusuf Ali, but for one text that engine1-fork cuts off (68:20); 4 of them both engines refuse. The models' answers in that comparison were engine1-fork's own; with our own models two recordings have gone through everything.

**Next:** the check that the move is correct (`plans/README.md`, M3, step 6): on a GPU it is shown: our engine gives what engine1-fork gives on a GPU, in all 58 recordings that differ from the CPU's results. In nine of 362 a viewer sees something worse than on the CPU, and that is the GPU's doing, not our code's. Left: six chosen recordings on the CPU, not the whole fast set (the owner, 2027-01-01, R42). Then our engine takes engine1-fork's place behind the CPU node. The data inside the engine with unclear terms is replaced one table at a time, each checked on Modal with the recordings it can touch (`licences.md`; `engine.md`, "Where the tests run"). Then the GPU (M2), on the owner's word.

**Our engine hears on a GPU too, and its comparisons run there** (2027-01-01; `docs/engine.md`, "On a GPU"; `plans/README.md`, M3, "Our engine on a GPU"). On 358 recordings it has the same words as engine1-fork on the CPU in 343. In three hall recordings it shows another verse than the one recited; engine1-fork on a GPU does the same. What is to be done before a GPU works for users: `plans/later.md`. A comparison of the whole fast set costs about $0.55 and takes ten minutes.

**All servers of one engine role need the same kind of processor:** two of the models write other texts on another kind, and a few recordings then get other words or times (`deployment.md`; the numbers: `engine.md`, "Repeatable").

**`render` (M3, step 5) is done** (2026-12-30; evidence in `plans/README.md`): our own engine package makes the caption files, and the light worker uses it. They are engine1-fork's in all 13 Sources, 430,027 captions of real and made-up recitations. On purpose one thing is other: 15 very short verses, two of them in Yusuf Ali (68:20 and 102:1), are shown to the end of their translation, which engine1-fork cuts off. The light worker needs a folder of tables for it (`SOURCES`, `deployment.md`); here that is `/home/ubuntu/projectq-engine-sources`, not in git. Whoever writes a helper searches `main` and the other branches for it first.

**Sound that begins late, or has a gap,** is heard when a player plays it, and the captions fit (R4; 2026-12-29; `engine.md`, "`prepare`, as it is now"). A file whose clock and sound are more than a second apart, or whose clock cannot be read with confidence, is told (`sound_out_of_step`) and its job is marked for review; handling such files waits until they are common (`plans/later.md`).

Hatchet's Python SDK is at 2.1.2, which has the tracing fix (why not newer: `research/orchestrator.md`). A new worktree takes its own local setup: `make up SLOT=1`.

## Not known yet

- How it behaves with a node on a real remote server: network delay, clocks that disagree, TLS. Everything ran on one machine.
- engine1-fork reads a disguised playlist upload (`security.md`). It matters only where strangers can send it files: today nobody can.
- engine1-fork still shows the three misspelled words of record 0012: its text also drives recognition there, so it changes only after a full check. Our own `render`, which writes what a viewer sees, shows the right ones.
- What replacing the data inside the engine that has unclear terms does to its results (`licences.md`). Must be done before launch. **Under way since 2026-12-30** (`plans/README.md`, M3, step 8): both spellings come from Tanzil now, and no caption changed by it (2027-01-01). The marks of which verbs belong with the next word come from MASAQ's grammar: 21 verses of the test recordings are cut elsewhere, most of them better; in four the English is divided worse in part, and in two a caption became about 11.5 s long. The owner took them in with that (2027-01-01; `licences.md`, "What the marks of `bound.json` change"); the six verses are in `plans/later.md`. The rest is to do: the inner English reference, the model of cuts, and the word by word meanings. Pickthall and Yusuf Ali as printed are there (`data/translations/`), and need tables of their own.
- Whether audio re-encoded on a phone changes words. Until measured, clients send the original audio track.
- How outside callers of the processing API, if any, are told apart, and what each may do. The product modules inside the backend need no key (decision 0015).

## Running now, and what exists outside git

- **M3, step 6, six recordings on the CPU with our own models** (list and reasons: `plans/README.md`): **not running, and none of them is heard yet.** On 2027-01-01 it waited for memory from 16:07 to 17:57 UTC, and was ended for the licence session's `make check`; it is started again when that is over: `/home/ubuntu/projectq-engine-new/runs/own-sample.sh`, by itself, apart from any session (`setsid nohup`). Its process is in `own-sample.pid` there, what it says in `own-sample.out`. It waits until 6 GB of memory are free, keeps every finished recording in `/home/ubuntu/projectq-engine-new/own-cpu-172d7a4`, goes on where it was when it is started again, and at its end holds them against the reference (`own-sample-steps.txt`, `own-sample-compare.txt`). It uses the worktree `projectq-engine-runs/later` and the models `projectq-engine-models-3`: leave both as they are. `own-models.sh` beside it is the run of the whole fast set that was given up: do not start it.
- The spike's containers (`projectq-spike-*`) are stopped; their data is kept. `spikes/hatchet/README.md` says how to start and how to remove them.
- **The local setup** runs from `/home/ubuntu/projectq-m0` on 127.0.0.1, ports 18100 to 18106 (containers `projectq-dev-0-*`); traces are shown at 18106. Since 2026-12-26 the owner reaches 18100, 18101, 18104 and 18106 over their own Tailscale network (`tailscale serve`, not public; off again with `tailscale serve --https=<port> off`); its address is not written here, because this repository is public. `make down` there stops it. Setups of the work under way, up only while something is tested, their data kept: slot 1 (`/home/ubuntu/projectq-engine`), slot 2 (`/home/ubuntu/projectq-api`), slot 3 (`/home/ubuntu/projectq-render`), slot 4 (`/home/ubuntu/projectq-workers`).
- Stopped test containers `projectq-keepalive-*` (five) and the Docker network `projectq-keepalive`, from the test of a silent network on 2026-12-27: nothing in them is needed.
- **An untested draft** of the platform and workers (`platform/`, `workers/`, `deploy/`, moved out of the repo to `/home/ubuntu/projectq-draft` on 2026-12-24 when M0 was merged; nothing deleted) was written on 2026-12-22 by mistake. It has never run. Do not commit it or trust it: it is a starting point for M1, and each piece is tested as it is taken over; M0's pieces have been. `deploy/.env` holds generated secrets: never commit it.
- In the owner's Cloudflare account: the R2 bucket `projectq-dev`, with the rules of `storage.md` (set by `server bucket`) and some small files of tests: nothing in it is needed. Credentials stay in `~/.env.r2` (R33).
