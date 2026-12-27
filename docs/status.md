# Status

*2026-12-27. Replace what is no longer true; history is in git and in the decision records.*

**Phase:** building. **M0, the foundation, is done and merged into `main`** (2026-12-24; `plans/README.md` has the evidence): the backend starts, answers `/healthz` and `/readyz` and stops cleanly; the contracts between all parts exist with examples; `make up` and `make check` work from a fresh clone. It does nothing for a caller yet: no job can be created until M1.

**M0b, traces and metrics, is done and merged into `main`** (2026-12-26; evidence in `plans/README.md`): a request can be followed through the backend, Hatchet and a worker, in the logs and in a local trace viewer, and `/metrics` answers on the internal side. With it came a docs page, `/docs/` on the internal side, made from the calls the backend really answers (R40, `api.md`); the planned calls are read in `api.md` and `packages/contracts/openapi/api.json`.

The design is complete enough to build on: the orchestrator is chosen and tested, and the path up to a finished Recognition has been run end to end with the real engine, on CPU and on Modal, in the spikes.

## Waits for the owner

- Modal's own monthly spending limit, on the owner's Modal billing page, whenever convenient (`security.md`). Our daily one is decided: $10 before production (R30).

## Next

**Under way since 2026-12-27, with the owner's go:** M1 steps 1 and 2 (the data model and job rules; sending and the reconciler), the workers (S2), and the engine package (S3, M3), handed to one agent in the `projectq` Herdr tab. Hatchet's Python SDK is at 2.1.2, which has the tracing fix (why not newer: `research/orchestrator.md`). The engine's heavy checks run on this server, selectively (R41, `engine.md`); `regular` still did not answer on 2026-12-27. The streams are in the plan. A new worktree takes its own local setup: `make up SLOT=1`.

## Not known yet

- The exchange between a worker and the control plane (`system-design.md`, "Tasks and reports") is a tested contract, not yet a running one.
- How it behaves with a node on a real remote server: network delay, clocks that disagree, TLS. Everything ran on one machine.
- `render` against direct runs over the whole corpus; one recording was checked.
- engine1-fork reads a disguised playlist upload (`security.md`). It matters only where strangers can send it files: today nobody can.
- engine1-fork still shows the three misspelled words of record 0012: its text also drives recognition there, so it changes only after a full check. The new renderer shows the right ones.
- What replacing the data inside the engine that has unclear terms does to its results (`licences.md`). Must be done before launch.
- Whether audio re-encoded on a phone changes words. Until measured, clients send the original audio track.
- How outside callers of the processing API, if any, are told apart, and what each may do. The product modules inside the backend need no key (decision 0015).

## Running now, and what exists outside git

- The spike's containers (`projectq-spike-*`) are stopped; their data is kept. `spikes/hatchet/README.md` says how to start and how to remove them.
- **The local setup** runs from `/home/ubuntu/projectq-m0` on 127.0.0.1, ports 18100 to 18106 (containers `projectq-dev-0-*`); traces are shown at 18106. Since 2026-12-26 the owner reaches 18100, 18101, 18104 and 18106 over their own Tailscale network at `https://ade1.tail6bffd8.ts.net:<port>` (`tailscale serve`, not public; off again with `tailscale serve --https=<port> off`). `make down` there stops it.
- **An untested draft** of the platform and workers (`platform/`, `workers/`, `deploy/`, moved out of the repo to `/home/ubuntu/projectq-draft` on 2026-12-24 when M0 was merged; nothing deleted) was written on 2026-12-22 by mistake. It has never run. Do not commit it or trust it: it is a starting point for M1, and each piece is tested as it is taken over; M0's pieces have been. `deploy/.env` holds generated secrets: never commit it.
- Docker images from that draft: `projectq-engine:6948987` (and `:current`) and `projectq-adapter:current`.
- In the owner's Cloudflare account: the R2 bucket `projectq-dev`, empty, with the lifecycle rules of `storage.md`. Credentials stay in `~/.env.r2` (R33).
