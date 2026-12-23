# Plans

The build in milestones: what each covers and how we know it is done. **Proposed 2026-12-23; building starts only when the owner says so.** Until then, only design work and measurements (`docs/status.md`, "Not known yet").

Each step is accepted when its test passes against the real code. Mark a milestone done here with the date and the evidence.

## M0: the layout and shared tooling

The folders in `docs/code-structure.md`, the local setup in `dev/`, one command that runs every test.

## M1: a recording in, captions out, on CPU, on this server

The main focus (the owner, 2026-12-22: "laying a solid foundation for the whole system flow and solidifying the processing flow and infra"). In order:

1. Data model and job rules. Done when the trial's concurrency test (24 callers, 8 nodes, 2,400 jobs, 3 runs) passes against this code with all seven rules holding.
2. Hatchet's setup, the sender and the reconciler. Done when the trial's failure tests pass against this code.
3. Storage: signed addresses, keys, results in R2 (`projectq-dev`).
4. The light worker and a CPU node. Until the engine package passes M3, engine1-fork stands in behind the contract, through the converter in `spikes/recognition-format/`.
5. The API: a thin layer over the tested services; its contract is already written (`docs/api.md`). If someone needs to build against it sooner, a stand-in server with that contract comes first.

Done when, on this server: a recording goes in and its caption file comes out; the same sound sent again is reused, not processed again; another Source is only rendered.

## M2: the same on GPU

The GPU adapter, calling the Modal app engine1-fork already has deployed (no new deployment), under the daily cap. Done when the captions are the same as on CPU.

## M3: the engine package (alongside M1 and M2)

`docs/engine.md`, "Moving it". The longest chain before launch: identical captions first, then the replacements in `docs/licences.md` one at a time, each checked the same way, then a new Modal deployment (the owner's call). It starts early so launch does not wait on it. Its heavy checks need a machine (waits for the owner, `docs/status.md`). Done when the package replaces engine1-fork behind the contract.

## M4: ready to go live

The setup per machine with HTTPS (`docs/deployment.md`), backups with one restore rehearsed, the checks and alerts and the drills of `docs/operations.md`.

## Later on purpose

None of these changes the processing path: the private network and remote nodes (one server today), the CDN domain, Telegram or Slack, anything about users (R31), the second copy of files.
