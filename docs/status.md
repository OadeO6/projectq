# Status

*2026-12-23. Replace what is no longer true; history is in git and in the decision records.*

**Phase:** system design, complete enough to build. The orchestrator is chosen and tested; the design up to a finished Recognition has been run end to end with the real engine, on CPU and on Modal. The data model and the format of results are written and tested; files, servers, releases, keys, limits and the handling of trouble are planned. No product code exists in git (see the draft below).

## Waits for the owner

- Modal's own monthly spending limit, on the owner's Modal billing page, whenever convenient (`security.md`). Our daily one is decided: $10 before production (R30).
- A machine for heavy runs (the engine's identical-captions check, `engine.md`). This server loses CPU under long loads and will also run the platform; engine1-fork's server `regular` has not answered since mid-December; whole-corpus runs on Modal are against the owner's rule.

## Build order [proposed 2026-12-23]

Every part has a design; what was risky has been tested. **Building starts only when the owner says so**; until then only design work and measurements (the items under "Not known yet").

0. **The layout and shared tooling first**: the folders in `README.md`, a local database in a container, one command that runs every test.
1. **The processing spine, the main focus** (the owner, 12-22: "laying a solid foundation for the whole system flow and solidifying the processing flow and infra"): data model and job rules, then Hatchet's setup with the sender and reconciler, then storage, then the light worker and a CPU node, then the API, a thin layer over the tested rules whose contract is already written (`api.md`). If someone needs to build against the API sooner, a stand-in server with that contract comes first. Until the engine package passes, engine1-fork stands in behind the contract, through the converter in `spikes/recognition-format/`. Each step is accepted by its spike test run against the real code: the data-model concurrency test, the Hatchet failure tests. **Milestone 1**, on this server: a recording in, a caption file out, on CPU; the same sound again is reused, another Source is only rendered.
2. **The GPU adapter**, calling the Modal app engine1-fork already has deployed (no new deployment), under the daily cap. **Milestone 2:** the same captions as on CPU.
3. **Alongside 1 and 2: the engine package** (`engine.md` "Moving it"). It is the longest chain before launch: identical captions, then the replacements in `licences.md` one at a time, each checked the same way, then a new Modal deployment (the owner's call). It starts early so launch does not wait on it. **Milestone 3:** the package replaces engine1-fork behind the contract.
4. **Before launch:** the setup per machine with HTTPS (`deployment.md`), backups with one restore rehearsed, the checks and alerts (`operations.md`), and the drills listed there. **Milestone 4:** the MVP can go live.

Later on purpose, because none of them changes the spine: the private network and remote nodes (one server today), the CDN domain, Telegram or Slack, anything about users (R31), the second copy of files.

## Not known yet

- How it behaves with a node on a real remote server: network delay, clocks that disagree, TLS. Everything ran on one machine.
- `render` against direct runs over the whole corpus; one recording was checked.
- engine1-fork reads a disguised playlist upload (`security.md`). It matters only where strangers can send it files: today nobody can.
- engine1-fork still shows the three misspelled words of record 0012: its text also drives recognition there, so it changes only after a full check. The new renderer shows the right ones.
- What replacing the data inside the engine that has unclear terms does to its results (`licences.md`). Must be done before launch.
- Whether audio re-encoded on a phone changes words. Until measured, clients send the original audio track.
- How the platform tells product backends apart, and what each may do.

## Running now, and what exists outside git

- The spike's containers (`projectq-spike-*`) are stopped; their data is kept. `spikes/hatchet/README.md` says how to start and how to remove them.
- **An untested draft** of the platform and workers (`platform/`, `workers/`, `deploy/`, untracked) was written on 2026-12-22 by mistake, before the owner said to build. It compiles; it has never run. Do not commit it or trust it: once building starts it is a starting point, and each piece is tested as it is taken over. `deploy/.env` holds generated secrets: never commit it.
- Docker images from that draft: `projectq-engine:6948987` (and `:current`) and `projectq-adapter:current`.
- In the owner's Cloudflare account: the R2 bucket `projectq-dev`, empty, with the lifecycle rules of `storage.md`. Credentials stay in `~/.env.r2` (R33).
