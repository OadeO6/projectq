# Status

*2026-12-23. Replace what is no longer true; history is in git and in the decision records.*

**Phase:** system design, complete enough to build; the first milestone of the build (M0) is under way. The orchestrator is chosen and tested; the design up to a finished Recognition has been run end to end with the real engine, on CPU and on Modal. The data model and the format of results are written and tested; files, servers, releases, keys, limits and the handling of trouble are planned. No product code exists in git (see the draft below).

## Waits for the owner

- Modal's own monthly spending limit, on the owner's Modal billing page, whenever convenient (`security.md`). Our daily one is decided: $10 before production (R30).
- A machine for heavy runs (the engine's identical-captions check, `engine.md`). This server loses CPU under long loads and will also run the platform; engine1-fork's server `regular` has not answered since mid-December; whole-corpus runs on Modal are against the owner's rule.

## Next

**M0, the foundation, is under way** (the owner's go, 2026-12-23): branch `m0-foundation` in the worktree `/home/ubuntu/projectq-m0` (`plans/README.md`). Later milestones wait for their own go.

Every part has a design; what was risky has been tested. **Building starts only when the owner says so**; until then only design work and measurements (below). The proposed build, in milestones: `plans/README.md`. How the code will be organised: `docs/code-structure.md`.

## Not known yet

- How it behaves with a node on a real remote server: network delay, clocks that disagree, TLS. Everything ran on one machine.
- `render` against direct runs over the whole corpus; one recording was checked.
- engine1-fork reads a disguised playlist upload (`security.md`). It matters only where strangers can send it files: today nobody can.
- engine1-fork still shows the three misspelled words of record 0012: its text also drives recognition there, so it changes only after a full check. The new renderer shows the right ones.
- What replacing the data inside the engine that has unclear terms does to its results (`licences.md`). Must be done before launch.
- Whether audio re-encoded on a phone changes words. Until measured, clients send the original audio track.
- How outside callers of the processing API, if any, are told apart, and what each may do. The product modules inside the backend need no key (decision 0015).

## Running now, and what exists outside git

- The spike's containers (`projectq-spike-*`) are stopped; their data is kept. `spikes/hatchet/README.md` says how to start and how to remove them.
- **An untested draft** of the platform and workers (`platform/`, `workers/`, `deploy/`, untracked) was written on 2026-12-22 by mistake, before the owner said to build. It compiles; it has never run. Do not commit it or trust it: once building starts it is a starting point, and each piece is tested as it is taken over. `deploy/.env` holds generated secrets: never commit it.
- Docker images from that draft: `projectq-engine:6948987` (and `:current`) and `projectq-adapter:current`.
- In the owner's Cloudflare account: the R2 bucket `projectq-dev`, empty, with the lifecycle rules of `storage.md`. Credentials stay in `~/.env.r2` (R33).
