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
| **The whole fast set through our own `listen` from the files,** the main model included. So far 21 recordings were, all equal to the bit; the rest was compared from the numbers that the reference kept | **our engine takes engine1-fork's place** behind the CPU node (M3 step 6) | about 6 processor-hours, which this server has not to spare now (Lightsail, 40 % of 4 cores for good); the finished `listen` must do the same work once anyway | `plans/README.md`, M3 step 4 |
| **A node with our engine is warm before it says it is ready,** and keeps the compiled model on a volume. **A few recordings are compared on each new kind of processor** | the same: M3 step 6; and the first node of another kind | the first sound takes minutes on a machine that never compiled the model; what another processor gives is not known | `docs/engine.md` |
| **An engine that loads and ends, again and again, counts as gone.** Today only loads that fail are counted, and each one that succeeds begins the count anew | the first server that others depend on (M4) | its node goes on taking work, and each run waits through a load and may lose a try; the alarm "an engine restarted twice in an hour" (`docs/operations.md`) would tell the owner, and is not built yet | `kept.py`, `_keep`; read in the review of d791b17, never seen |
| **A step waits a little before it is tried again after a trouble of the machine**: a full disk (`internal`, or `engine_failed` when the engine meets it), and for `prepare` also no memory. Today its three tries are over in a moment | the first server that others depend on (M4) | a disk that is full for five minutes fails every upload and every recording of these minutes, though nothing is wrong with them; storage and the engine's memory are waited for already | `light.py` and `cpu.py`; `files.py` and `engine1/link.py` do it for theirs |
| **An engine that hangs is told by its processor time,** and not only by the clock: one whose processor time does not move for some minutes is stopped, one that works slowly is not | the first server that others depend on (M4), if the log has shown a hang by then: "an engine is stopped", `took` against `worked` | on a starved server 12 s of sound took 409 s with nothing wrong, so the limit is half an hour, and a hang is noticed that late | `docs/operations.md`, "Our time limits"; `cpu.py`, `listening` |
| **A worker that ends stops taking runs also while Hatchet's API is silent.** Today its SDK is then handed more of them, and one whose engine is gone gives each back at once | the first server that others depend on (M4) | the same worker is handed the same run again without a pause, so it can lose all its three tries in a moment, and then its job fails | `node.py`, `end_in_trouble`; read in the review of 7a3b2a2, not tested |
| **Many small losses of sound are made up for,** and not only gaps from 50 ms on: a lost packet is a jump of one whole block, and can be told from a clock that runs fast. **And clips that were joined** are kept in step, at each joint | live recordings over a bad line are accepted (a browser that streams to us), or an app joins clips | with 1 packet in 50 lost the words come 2 % early, a minute in an hour; after 24 joined clips they were 0.3 s late, after 20 short pauses 0.6 s early. Above 1 in 20 also a late start and the pauses are lost, because such a clock is not believed. From 1 s on the caller is told (`sound_out_of_step`); the words are early in both engines | `docs/engine.md`, "`prepare`, as it is now"; `preparing/clock.py` |
| **A gap in an Ogg file is heard as one.** Its clock is not read, because an Ogg may hold several recordings, each with a clock that begins anywhere | a browser can upload Ogg (Firefox records it), or any caller sends live recordings in it | every word after the gap comes too early by as much, and nothing is told; both engines. A late start cannot be told from a clock that simply begins elsewhere | `docs/engine.md`, "`prepare`, as it is now"; `preparing/declared.py`, `begins` |
| **Backups of our Postgres** (continuous archive plus a nightly base copy, to a second provider), **and one restore rehearsed** | **any result we could not make again**: the first real user | losing the database loses every job's history and what was paid for | `docs/deployment.md`, "Backups and restoring" |
| **The licence replacements inside the engine**, one at a time, each checked like the move | **launch** | five tables inside the engine come with unclear terms | `docs/licences.md`, "To replace before launch"; `plans/README.md` M3 |
| **A lawyer reads** the licences, and what storing users' voices and videos means | **launch** | not legal advice so far; voices are personal data | `docs/licences.md`; `docs/security.md`, "Still open" |
| **A takedown procedure** for unlawful content, and **deleting on request** | **launch** | we host what callers send (R29) | `docs/security.md`, "Still open"; `docs/storage.md` |
| **Whether audio re-encoded on a phone changes words** (a measurement, no product code) | **the mobile app's upload is built** | on iOS the simple ways to keep only the sound may re-encode it; it decides what the app sends | `docs/status.md`, "Not known yet" |
| **A paid call is made once, also when Hatchet hands its run to a second worker** because the first one was too slow to send its heartbeat (30 s without one). On a CPU both work and one result counts | **M2** (GPU) | on a server without processor time to spare this needs no fault at all; a call paid for twice is money | `docs/operations.md`, "Our time limits"; `docs/system-design.md`, "Tasks and reports" |
| **Modal's own monthly spending limit** (the owner, on Modal's billing page) | **M2** (GPU) | our $10 a day is ours; Modal's limit is the net under it | `docs/security.md`; R30 |
| **The setup per machine:** images with pinned ffmpeg and Go 1.26.10, HTTPS through Caddy, the caller's address taken from Caddy only, one Compose file per role | **the first deployment to a server** | today everything runs as processes on this one machine | `docs/deployment.md`; `docs/security.md` rule 4; decision 0016, "What M0 found" |
| **The drills, once each:** a node stopped, a bad release rolled back, a database restored | **launch** | a procedure never tried does not work when it is needed | `docs/operations.md`, "First steps" |
| **What each caller may do, and how much:** permission for `gpu` and `force`, requests a minute, jobs waiting at once, minutes a day, a brake on wrong keys. A key per caller is only a line in a file already | **the first caller other than our own backend** | one shared key without limits is enough while only we call (R31) | `docs/security.md`, "Limits"; `docs/status.md` |
| **Telling callers**: signed events to an address of theirs, sent again for a day | **the first caller other than our own backend**, or the first product module that notifies its users | until then a caller asks the job, follows it, or reads `GET /v1/events` | `docs/api.md`, "Rules callers can rely on" |
| **Bucket locks** on `uploads/` and `recognitions/` | **the first real user** | they refuse deleting and overwriting by mistake or with a stolen key; on a test bucket they would only keep rubbish. An upload that is sent twice is then refused the second time: decide with it how a client hears that its file is there | `docs/storage.md`, "Who may do what" |
| **Does an upload keep its ETag** when R2 moves it to the cheaper class? Look at the first upload in `projectq-dev` that has moved: for a file sent in one piece the ETag is the MD5 of its content | **2027-01-27**, when the first upload is 30 days old, and in any case the first real user | an upload is read only with the ETag it arrived with; if that changed, nothing older than 30 days could be prepared again, and nothing would show it before | `docs/storage.md`, "Not checked yet" |

## Later, when it is needed

| What | When | Details |
|---|---|---|
| Where traces, metrics and logs are kept and seen: dashboards, alert rules, error tracking (R21) | around M4, or when one server is no longer enough to read by hand | `docs/operations.md` |
| Telegram or Slack for alerts (R34) | with the above | `docs/operations.md` |
| The private network and remote nodes, with TLS between them | when the second server comes | `docs/deployment.md`; `docs/status.md`, "Not known yet" |
| The CDN domain for caption files, and a bucket of their own or a rule that opens `captions/` only: a domain opens a whole bucket, uploads included. Then set `STORAGE_PUBLIC` | before the social platform, or when a caption's address must live longer than a day | `docs/storage.md` |
| How long is left (`remaining`, `wait`), from the history of each mode and length | before an app shows a waiting screen | `docs/operations.md`, "What a waiting user is told" |
| Removing uploads that led to nothing: refused files, and files that came after their job had expired | when they cost real money; nothing of ours deletes a file today | `docs/storage.md` |
| Uploading from a browser: a CORS rule on the bucket | the first web client | `docs/storage.md` |
| Preparing a known Audio from another upload of the same sound, when the last one was replaced and cannot be read. Today the job fails | when it is seen to happen: it needs a caller that replaced its own file within the hour | `docs/storage.md`, "Who may do what" |
| A second copy of the files with another provider | after launch, when there are files worth it | `docs/storage.md`, "Second copy" |
| Checks on every push to GitHub (CI running `make check`) | after M1, when more than one agent merges into `main` every day | not designed yet |
| Splitting the events table by month | when it passes a few million rows | `docs/data-model.md`, "Sizes, and what follows" |
| Hatchet's SDK and server past 2.1.2 / v0.124.6 | at each upgrade, with the spike's tests as the check | `docs/research/orchestrator.md` |
| A read-only address that lets a caller's own client follow one job | when a product asks for it | `docs/api.md` |
| Fingerprints that know a re-encoded copy of a recording | when duplicates cost real money | decision 0008 |
| Links as input (a new kind of Upload) | when a product asks for it | `docs/system-design.md`, "Left for later" |
| Billing, Kubernetes, anything about users (R21, R31) | when the owner asks | `docs/requirements.md` |
| **Cleanup on this server:** the untested draft in `/home/ubuntu/projectq-draft` (its images were deleted on 2026-12-28, with the owner's yes), the stopped `projectq-spike-*` containers, the merged branches | when M2 and M3 have images of their own; earlier if the disk passes 90 % | `docs/status.md`, "Running now" |
