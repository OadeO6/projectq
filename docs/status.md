# Status

*2026-12-21. Replace what is no longer true; history is in git and in the decision records.*

**Phase:** system design. The orchestrator is chosen and tested; the design up to a finished Recognition has been run end to end with the real engine, on CPU and on Modal. The data model and the format of results are written and tested. No product code exists.

## Waits for the owner

Nothing now.

## What is left of the design

In the order of what costs most to get wrong. After 4 there is enough to build from.

1. **Files.** Where they live, how addresses are built, who may read them; providers compared on storing and on serving (R2). Settles record 0009.
2. **What runs where on the first day, and how a new version goes out.** One server or two; two engine builds alive at once during a change; filling Modal's snapshots after a deployment; backups of both databases.
3. **Keys and limits.** What a product may do and spend, node tokens, files from strangers.
4. **Seeing trouble.** What counts as stuck or slow, who is told, how the estimate shown to users is made.

Beside these, without waiting for them: the engine as a package (`engine.md`), together with the replacements in `licences.md`.

## Not known yet

- How it behaves with a node on a real remote server: network delay, clocks that disagree, TLS. Everything ran on one machine.
- Whether a per-user limit that adapts to demand works in Hatchet as documented (fairness, `system-design.md`).
- Why preparing an hour-long recording takes 46 s.
- Why handing audio to Modal takes over a second.
- `render` against direct runs over the whole corpus; one recording was checked.
- engine1-fork still shows the three misspelled words of record 0012: its text also drives recognition there, so it changes only after a full check. The new renderer shows the right ones.
- What replacing the data inside the engine that has unclear terms does to its results (`licences.md`). Must be done before launch.
- Whether audio re-encoded on a phone changes words. Until measured, clients send the original audio track.
- How the platform tells product backends apart, and what each may do.

## Running now

The spike's containers (`projectq-spike-*`) are stopped; their data is kept. `spikes/hatchet/README.md` says how to start and how to remove them.
