# Status

*2026-12-22. Replace what is no longer true; history is in git and in the decision records.*

**Phase:** system design, complete enough to build. The orchestrator is chosen and tested; the design up to a finished Recognition has been run end to end with the real engine, on CPU and on Modal. The data model and the format of results are written and tested; files, servers, releases, keys, limits and the handling of trouble are planned. No product code exists.

## Waits for the owner

Modal's own monthly spending limit, on the owner's Modal billing page, whenever convenient (`security.md`). Our daily one is decided: $10 before production (R30).

## The design is complete enough to build

Every part has a design; what was risky has been tested. Building starts when the owner says so. Until then: the engine as a package (`engine.md`) with the replacements in `licences.md` can go on, and so can anything under "Not known yet" below.

## Not known yet

- How it behaves with a node on a real remote server: network delay, clocks that disagree, TLS. Everything ran on one machine.
- Whether a per-user limit that adapts to demand works in Hatchet as documented (fairness, `system-design.md`).
- Why preparing an hour-long recording takes 46 s.
- Why handing audio to Modal takes over a second.
- `render` against direct runs over the whole corpus; one recording was checked.
- engine1-fork reads a disguised playlist upload (`security.md`). It matters only where strangers can send it files: today nobody can.
- engine1-fork still shows the three misspelled words of record 0012: its text also drives recognition there, so it changes only after a full check. The new renderer shows the right ones.
- What replacing the data inside the engine that has unclear terms does to its results (`licences.md`). Must be done before launch.
- Whether audio re-encoded on a phone changes words. Until measured, clients send the original audio track.
- How the platform tells product backends apart, and what each may do.

## Running now

The spike's containers (`projectq-spike-*`) are stopped; their data is kept. `spikes/hatchet/README.md` says how to start and how to remove them.
