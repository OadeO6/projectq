# Later: what must be done, but not now

The work we know is needed and have chosen not to do yet, each with **when it must be done at the latest**. The details stay where they are; this file decides only *when*. Started 2026-12-27 at the owner's request.

**Keep it alive.** Whoever postpones something writes it here, with its gate and a pointer to the details. Whoever finishes one deletes its row; the docs and git keep the record. At the end of each milestone, read it through: anything whose gate is that milestone is done before the milestone is.

## What may not be postponed

The owner: "not everything can be postponed: you should be able to make the call". Done **now**, or made a **gate** on the first moment it could bite, never "someday":
- anything that could **lose or corrupt data**, or let a result be counted twice;
- anything that could **leak** a user's file, a key or a secret;
- anything that could put a **wrong or misleading caption** in front of a viewer (R4);
- anything that gets **much dearer later**: conventions, contracts, the shape of the data, instrumentation. These were done first (M0, M0b) for that reason.

Everything else may wait for its gate.

## Gates: must be done before a named moment

| What | Must be done before | Why | Details |
|---|---|---|---|
| **`prepare` in a container of its own:** no network, read-only system, unprivileged user, only its one file visible, limits on CPU, memory and time, a folder for its files emptied at each start | **any file from anyone but the owner** reaches the light worker. Until then the API is reachable only from this machine and the owner's own Tailscale network | an upload can point the media tools at other files (tested: HLS and DASH lists); the format list and the limits already stop what was tested, the container stops what was not | `docs/security.md` rule 2; `plans/README.md` M1 step 4 and M4 |
| **The light worker's `/readyz` says whether it can prepare** | the first deployment to a server | an image without ffmpeg, prlimit or numpy would take uploads and fail each | `plans/README.md` M4 |
| **Sound that begins late in an MKV, WebM or fragmented MP4 is heard too early,** so every caption comes early, without a warning (1.5 s in our made files; both engines) | **a browser can upload** (browsers record WebM), or any caller sends such files | a misleading caption (R4). None of the 688 reference recordings but the one made for it begins late, so our own material does not show it | `docs/engine.md`, the clean-up list, row 3 |
| **The whole fast set through our own `listen` from the files,** the main model included. So far 21 recordings were, all equal to the bit; the rest was compared from the numbers that the reference kept | **our engine takes engine1-fork's place** behind the CPU node (M3 step 6) | about 6 processor-hours, which this server has not to spare now (Lightsail, 40 % of 4 cores for good); the finished `listen` must do the same work once anyway | `plans/README.md`, M3 step 4 |
| **A node with our engine is warm before it says it is ready,** and keeps the compiled model on a volume. **A few recordings are compared on each new kind of processor** | the same: M3 step 6; and the first node of another kind | the first sound takes minutes on a machine that never compiled the model; what another processor gives is not known | `docs/engine.md` |
| **Backups of our Postgres** (continuous archive plus a nightly base copy, to a second provider), **and one restore rehearsed** | **any result we could not make again**: the first real user | losing the database loses every job's history and what was paid for | `docs/deployment.md`, "Backups and restoring" |
| **The licence replacements inside the engine**, one at a time, each checked like the move | **launch** | five tables inside the engine come with unclear terms | `docs/licences.md`, "To replace before launch"; `plans/README.md` M3 |
| **A lawyer reads** the licences, and what storing users' voices and videos means | **launch** | not legal advice so far; voices are personal data | `docs/licences.md`; `docs/security.md`, "Still open" |
| **A takedown procedure** for unlawful content, and **deleting on request** | **launch** | we host what callers send (R29) | `docs/security.md`, "Still open"; `docs/storage.md` |
| **Whether audio re-encoded on a phone changes words** (a measurement, no product code) | **the mobile app's upload is built** | on iOS the simple ways to keep only the sound may re-encode it; it decides what the app sends | `docs/status.md`, "Not known yet" |
| **Modal's own monthly spending limit** (the owner, on Modal's billing page) | **M2** (GPU) | our $10 a day is ours; Modal's limit is the net under it | `docs/security.md`; R30 |
| **The setup per machine:** images with pinned ffmpeg and Go 1.26.10, HTTPS through Caddy, the caller's address taken from Caddy only, one Compose file per role | **the first deployment to a server** | today everything runs as processes on this one machine | `docs/deployment.md`; `docs/security.md` rule 4; decision 0016, "What M0 found" |
| **The drills, once each:** a node stopped, a bad release rolled back, a database restored | **launch** | a procedure never tried does not work when it is needed | `docs/operations.md`, "First steps" |
| **A key per outside caller**, and what each may do | **the first caller other than our own backend** | one shared key is enough while only we call (R31) | `docs/security.md`; `docs/status.md` |

## Later, when it is needed

| What | When | Details |
|---|---|---|
| Where traces, metrics and logs are kept and seen: dashboards, alert rules, error tracking (R21) | around M4, or when one server is no longer enough to read by hand | `docs/operations.md` |
| Telegram or Slack for alerts (R34) | with the above | `docs/operations.md` |
| The private network and remote nodes, with TLS between them | when the second server comes | `docs/deployment.md`; `docs/status.md`, "Not known yet" |
| The CDN domain for caption files | before the social platform, or when downloads cost more than a few dollars | `docs/storage.md` |
| A second copy of the files with another provider | after launch, when there are files worth it | `docs/storage.md`, "Second copy" |
| Checks on every push to GitHub (CI running `make check`) | after M1, when more than one agent merges into `main` every day | not designed yet |
| Splitting the events table by month | when it passes a few million rows | `docs/data-model.md`, "Sizes, and what follows" |
| Hatchet's SDK and server past 2.1.2 / v0.124.6 | at each upgrade, with the spike's tests as the check | `docs/research/orchestrator.md` |
| A read-only address that lets a caller's own client follow one job | when a product asks for it | `docs/api.md` |
| Fingerprints that know a re-encoded copy of a recording | when duplicates cost real money | decision 0008 |
| Links as input (a new kind of Upload) | when a product asks for it | `docs/system-design.md`, "Left for later" |
| Billing, Kubernetes, anything about users (R21, R31) | when the owner asks | `docs/requirements.md` |
| **Cleanup on this server:** the untested draft in `/home/ubuntu/projectq-draft`, its images `projectq-engine` (3.4 GB, twice) and `projectq-adapter`, the stopped `projectq-spike-*` containers, the merged branches | when M2 and M3 have images of their own; earlier if the disk passes 90 % | `docs/status.md`, "Running now" |
