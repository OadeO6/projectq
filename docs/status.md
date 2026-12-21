# Status

*2026-12-21. Replace what is no longer true; history is in git and in the decision records.*

**Phase:** system design. The orchestrator is chosen and tested; the design up to a finished Recognition has been run end to end with the real engine, on CPU and on Modal. The data model is written and its core tested. No product code exists.

## Waits for the owner

Nothing now.

## What is left of the design

In the order of what costs most to get wrong. After 5 there is enough to build from.

1. **The Recognition format and the engine's contract.** Nothing is deleted (R25), so this format will be read for years, and the node, the database and the renderer all depend on it. Also: progress while the engine works, and options as one typed object.
2. **Files.** Where they live, how addresses are built, who may read them; providers compared on storing and on serving (R2). Settles record 0009.
3. **What runs where on the first day, and how a new version goes out.** One server or two; two engine builds alive at once during a change; filling Modal's snapshots after a deployment; backups of both databases.
4. **Keys and limits.** What a product may do and spend, node tokens, files from strangers.
5. **Seeing trouble.** What counts as stuck or slow, who is told, how the estimate shown to users is made.

Beside these, without waiting for them: the engine as a package (`engine.md`).

## Not known yet

- How it behaves with a node on a real remote server: network delay, clocks that disagree, TLS. Everything ran on one machine.
- Whether a per-user limit that adapts to demand works in Hatchet as documented (fairness, `system-design.md`).
- Why preparing an hour-long recording takes 46 s.
- Why handing audio to Modal takes over a second.
- `render` against direct runs over the whole corpus; one recording was checked.
- Whether audio re-encoded on a phone changes words. Until measured, clients send the original audio track.
- How the platform tells product backends apart, and what each may do.

## Running now

The spike's containers (`projectq-spike-*`) are stopped; their data is kept. `spikes/hatchet/README.md` says how to start and how to remove them.
