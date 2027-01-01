# Status

*2026-12-29. Replace what is no longer true; history is in git and in the decision records.*

**Phase:** building. **M1, a recording in and captions out on CPU, is done** (2026-12-29; below). **M0, the foundation, is done and merged into `main`** (2026-12-24; `plans/README.md` has the evidence): the backend starts, answers `/healthz` and `/readyz` and stops cleanly; the contracts between all parts exist with examples; `make up` and `make check` work from a fresh clone.

**M0b, traces and metrics, is done and merged into `main`** (2026-12-26; evidence in `plans/README.md`): a request can be followed through the backend, Hatchet and a worker, in the logs and in a local trace viewer, and `/metrics` answers on the internal side. With it came a docs page, `/docs/` on the internal side, made from the calls the backend really answers (R40, `api.md`).

The design is complete enough to build on: the orchestrator is chosen and tested, and the path up to a finished Recognition has been run end to end with the real engine, on CPU and on Modal, in the spikes.

## Waits for the owner

- **The main listening model's terms** (found 2026-12-30): its author forbade commercial use on 2026-12-10. Our copy is from before, under Apache 2.0. Recommended: ask the author in writing, build on with our copy meanwhile, and train one of our own before launch if the answer is no (`licences.md`, "The main listening model").
- **Where the 34 captioned videos are from** on which the engine learned where people cut captions (`licences.md`, "To replace before launch").
- **The wording of Yusuf Ali.** He stays the default (the owner, 2026-12-31). But our copy has other words than his book in over 200 verses, and 2:260 is not his at all (`licences.md`). Recommended: the text of the printed book, from the scans, as was done for Pickthall. Open is only whether it keeps "God" and "Apostle" as printed, or gets "Allah" and "Messenger" in their place, which the credit line would then say.
- Modal's own monthly spending limit, on the owner's Modal billing page, whenever convenient (`security.md`). Our daily one is decided: $10 before production (R30).

## Next

**M1 steps 1, 2, 3 and 5 are done** (2026-12-27 and 28; evidence in `plans/README.md`): what is stored, the rules a job follows, sending, storage on R2, and the API. A job can be made with a key (`make up` prints where it is), its file goes straight to storage, and the docs page shows every call. What is needed but not now, with the moment each must be done by: `plans/later.md`.

**M1 step 4, the workers: a recording goes in and its caption file comes out,** with the real backend, storage, Hatchet, workers and listening engine (2026-12-28; `tests/test_path.py`, and `--drill path`: four recordings, the reference's words and times). engine1-fork listens until our own engine takes its place (M3); our own `prepare` and `render` are in use. The drills have passed: a node that freezes, a node whose network is cut, a restart with work under way, and the control plane away for 15 minutes (`plans/README.md`, step 4). **With that M1 is done (2026-12-29).**

**The order (the owner, 2026-12-29): first our own engine (M3), then the GPU (M2).**

**Under way, with the owner's go of 2026-12-27:** the engine package (S3, M3), branch `engine-package` in `/home/ubuntu/projectq-engine`. The reference is complete over the fast set (174 recordings), and engine1-fork repeats itself exactly; the comparison was reviewed until its "PASSES" could be trusted. The census of 514 more recordings is there too, for the checkpoints (`/home/ubuntu/projectq-engine-reference/README.md`). The first of the three calls, `prepare`, is moved, and the light worker uses it. Of the second, `listen`, the first half is moved: the main model's numbers are the reference's to the bit on 21 recordings. Its second half is under way: the first words are compared (149 of 174 recordings the same, 21 not comparable, 4 refused), and the first ten passes that correct them give engine1-fork's words and times on all 143 recordings of the fast set that can be compared without a model (2026-12-29). Eight recordings still need the second model or more memory, and four the comparison of first rounds.

**`render` (M3, step 5) is done** (2026-12-30; evidence in `plans/README.md`): our own engine package makes the caption files, and the light worker uses it. They are engine1-fork's in all 13 Sources, 430,027 captions of real and made-up recitations. On purpose one thing is other: 15 very short verses, two of them in Yusuf Ali (68:20 and 102:1), are shown to the end of their translation, which engine1-fork cuts off. The light worker needs a folder of tables for it (`SOURCES`, `deployment.md`); here that is `/home/ubuntu/projectq-engine-sources`, not in git. Whoever writes a helper searches `main` and the branch of `listen` for it first.

**Sound that begins late, or has a gap,** is heard when a player plays it, and the captions fit (R4; 2026-12-29; `engine.md`, "`prepare`, as it is now"). A file whose clock and sound are more than a second apart, or whose clock cannot be read with confidence, is told (`sound_out_of_step`) and its job is marked for review; handling such files waits until they are common (`plans/later.md`).

Hatchet's Python SDK is at 2.1.2, which has the tracing fix (why not newer: `research/orchestrator.md`). A new worktree takes its own local setup: `make up SLOT=1`.

## Not known yet

- How it behaves with a node on a real remote server: network delay, clocks that disagree, TLS. Everything ran on one machine.
- engine1-fork reads a disguised playlist upload (`security.md`). It matters only where strangers can send it files: today nobody can.
- engine1-fork still shows the three misspelled words of record 0012: its text also drives recognition there, so it changes only after a full check. Our own `render`, which writes what a viewer sees, shows the right ones.
- What replacing the data inside the engine that has unclear terms does to its results (`licences.md`). Must be done before launch. **Under way since 2026-12-30**, branch `licences` in `/home/ubuntu/projectq-licences`: three tables are ready (both spellings from Tanzil, the grammar marks from MASAQ). They are put in, one at a time, when `listen` is equal to engine1-fork. The rest is to do: the inner English reference, the model of cuts, the word by word meanings, and the text of Yusuf Ali. Pickthall as first printed is there (`data/translations/`), and needs tables of its own.
- Whether audio re-encoded on a phone changes words. Until measured, clients send the original audio track.
- How outside callers of the processing API, if any, are told apart, and what each may do. The product modules inside the backend need no key (decision 0015).

## Running now, and what exists outside git

- The spike's containers (`projectq-spike-*`) are stopped; their data is kept. `spikes/hatchet/README.md` says how to start and how to remove them.
- **The local setup** runs from `/home/ubuntu/projectq-m0` on 127.0.0.1, ports 18100 to 18106 (containers `projectq-dev-0-*`); traces are shown at 18106. Since 2026-12-26 the owner reaches 18100, 18101, 18104 and 18106 over their own Tailscale network at `https://ade1.tail6bffd8.ts.net:<port>` (`tailscale serve`, not public; off again with `tailscale serve --https=<port> off`). `make down` there stops it. Setups of the work under way, up only while something is tested, their data kept: slot 1 (`/home/ubuntu/projectq-engine`), slot 2 (`/home/ubuntu/projectq-api`), slot 3 (`/home/ubuntu/projectq-render`), slot 4 (`/home/ubuntu/projectq-workers`).
- Stopped test containers `projectq-keepalive-*` (five) and the Docker network `projectq-keepalive`, from the test of a silent network on 2026-12-27: nothing in them is needed.
- **An untested draft** of the platform and workers (`platform/`, `workers/`, `deploy/`, moved out of the repo to `/home/ubuntu/projectq-draft` on 2026-12-24 when M0 was merged; nothing deleted) was written on 2026-12-22 by mistake. It has never run. Do not commit it or trust it: it is a starting point for M1, and each piece is tested as it is taken over; M0's pieces have been. `deploy/.env` holds generated secrets: never commit it.
- In the owner's Cloudflare account: the R2 bucket `projectq-dev`, with the rules of `storage.md` (set by `server bucket`) and some small files of tests: nothing in it is needed. Credentials stay in `~/.env.r2` (R33).
