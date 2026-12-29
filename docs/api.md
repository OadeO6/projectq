# The processing API

Read this before building the control plane or anything that calls it. **[built]** since M1 step 5, all nine calls; what is not there yet is marked. It settles what is promised to callers; how it works inside is `system-design.md`.

## What it is

An ordinary API: a caller sends audio (or a video, whose audio we take out) and gets back what was recited, when, with a translation. **What the caller does with the result is not ours**: showing it, burning it into a video, notifying its users (R17). Nothing here should assume a particular app or screen.

- **The caller** holds an API key. Today that is whoever sends recordings, with plain endpoints (R31). Once the product modules exist inside the backend (decision 0015), they call the processing service directly and their own endpoints face the app; this API stays for them to share its services, and for any product outside the backend. Callers know their users and tiers; processing does not (R8).
- **Files go straight to storage**, not through the API: creating a job returns a short-lived address for its file. The caller uses it, or hands it to whoever holds the file. It works for that job only and carries no key.
- **Finished captions are plain files** (record 0009). Reading one is not an API call.

## The usual flow

```
caller                                   platform                    storage
  │ POST /v1/jobs ──────────────────────►│ stores the job
  │◄── job id, upload address ───────────│
  │ puts the file ──────────────────────────────────────────────────────►│
  │ POST /v1/jobs/{id}/uploaded ────────►│ checks it, starts work
  │ GET /v1/jobs/{id}  or  /events ─────►│ state and progress, if wanted
  │◄── event: job.completed ─────────────│
  │ reads the captions ◄─────────────────────────────────────────────────│
```

The job exists **before** the upload, so one call is enough to begin, and an upload that never arrives is a visible job rather than a silence. When nobody says "uploaded", we look for the file ourselves every 30 s. The address works for an hour, and a job without its file expires after an hour and a half.

**No compute is started before a job is ready to run.** The GPU container starts when the job does.

## The calls

| Call | Does |
|---|---|
| `POST /v1/jobs` | Creates a job |
| `GET /v1/jobs/{id}` | The job now: state, times, estimate, outputs or error |
| `GET /v1/jobs/{id}/events` | The same, live (SSE): the whole job at every change. Later also open to a read-only address for that one job, so a caller can let its own client follow it; it is added to the contract with the first product that has clients (R31) |
| `POST /v1/jobs/{id}/uploaded` | The file is in storage |
| `POST /v1/jobs/{id}/cancel` | Stops waiting for it |
| `GET /v1/recognitions/{id}/captions?source=…` | The captions in any enabled Source; made on the first request, a file afterwards (R14) |
| `GET /v1/sources` | The enabled Sources: id, language, translator, the credit line that must be shown |
| `GET /v1/capacity` | Expected wait per mode, and the longest recording accepted |
| `GET /v1/events?after=…` | Every event since a point, for a backend that was down |

Creating a job:

```json
{
  "reference": "post_8812",
  "user": "u_193",
  "mode": "gpu",
  "allow_other_mode": true,
  "priority": "waiting",
  "file": { "bytes": 250098, "type": "audio/mp4" },
  "outputs": { "captions": { "sources": ["yusuf_ali"] } }
}
```

- `reference` is the backend's own name for it, returned in every event.
- `user` is any stable text. We use it only for fairness and never learn who it is.
- `priority`: `waiting` (someone is looking at the screen), `normal`, `background`.
- `audio` may stand in place of `file`: the id of an Audio we already have. Nothing is uploaded; useful with `force`, or for a new kind of output.
- `outputs` names what is wanted. Today only `captions`. A classifier (R3) becomes one more name beside it with its own state and result: the calls stay the same.
- `force: true` processes the Audio again even if it is known (R11). Needs a key that is allowed to: the one there is may.
- `mode: "gpu"` without `allow_other_mode` is refused until M2, because nothing would ever do it.

A finished job:

```json
{
  "id": "019b4a10-…", "reference": "post_8812", "state": "completed", "since": "2026-12-24T09:15:03.480Z", "mode": "gpu", "priority": "waiting", "audio": "019b4a10-…",
  "outputs": { "captions": {
    "state": "completed", "sources": ["yusuf_ali"],
    "recognition": "019b4a10-…",
    "files": { "yusuf_ali": "https://…/captions/019b4a10-…/yusuf_ali-1.json" },
    "recitation_percent": 95.3, "surahs": [ { "surah": 17, "name": "Al-Isra", "ayahs": [9, 10] } ],
    "review": { "needed": false, "reasons": [] }, "warnings": [],
    "made_by": { "engine": "0", "build": "f5d375c", "mode": "gpu", "reused": false }
  } },
  "times": { "created": "…", "uploaded": "…", "queued": "…", "started": "…", "ended": "…" }
}
```

**The exact form is `../packages/contracts/openapi/api.json`**, with examples in `../packages/contracts/examples/api.*`. Settled there on 2026-12-24, and why:
- **Ids are plain UUIDs** (`uuidv7`), not `job_7Q…`: one form in the API, the files, the logs and the database, so an id can be searched everywhere as it is.
- **`made_by` belongs to the output**: with a second kind of output (R3), each has its own maker. `engine` and `build` are two fields.
- **`review` and `surahs` look as in the caption file**, so a caller reads one shape. The job's `review` is the one to go by: it also counts what is wrong with this file (`sound_out_of_step`), which the caption file cannot say, because everybody who sends the same sound gets the same one.
- **`times.ended`** for every way a job can end, instead of one name per state.
- **`remaining`** is a range, `low` and `high`: the usual time and the one nine in ten stay under (`operations.md`, "What a waiting user is told").
- **The live stream sends the whole job each time**, so a client that reconnects has missed nothing and there is nothing to resume. It comes within half a second of the change, with a comment line every 15 s while nothing happens. It also ends when the backend is stopped, for example by a new release: connect again.
- **The same `Idempotency-Key` with a different request is refused** (`idempotency_conflict`): answering with the first job would hide a caller's mistake.
- **A field we do not know in a request is refused**; one a caller does not know in an answer is to be ignored (rule 5).

## Reading and trying it [built and tested]

**`/docs/` on the internal side shows what this backend answers now** (Swagger UI): each call, what it takes and answers, with the same examples that both languages are tested on. `make up` prints its address. Since M1 those are the nine calls above, the workers' four, `/healthz`, `/readyz` and `/metrics` (R40).

- **It is made from the routes themselves**, when the backend starts (`internal/apidocs`). A call of the contract appears once a router answers it, with the parts of the contract that it needs. Whatever else the backend answers is described in `internal/apidocs/service.json`. An answered call that neither describes stops the backend from starting, so the page and the backend cannot part over which calls there are. The number beside the title is the build.
- **So a call gets its route when it is built, not before.** The generated `HandlerFromMux` would register a new one before it is written, and the page would show it: `MountProcessing` has a line for each.
- **"Try it out" calls the real backend**, with the key typed under "Authorize" (shown once there is a call that needs one). Two calls are better tried with curl. The live stream: the page shows it only once it has ended, so take the command of "Read a job" and add `/events` and `-N`. And a recognition's captions, with the command the page shows and `-L`, because the browser may not follow the answer into storage and the page then says "Failed to fetch".
- **Why on the internal side:** it is for us. The page has no login, so it goes where strangers cannot reach, and it describes our insides too (`/readyz`, `/metrics`). If a caller outside ever needs a page, the contract alone can be shown on the public side: it holds nothing secret.
- **For that, the internal side answers `/v1/` as well**, through the public side's own handler: same keys, same limits, logged and counted as `public`. The other way of making "Try it out" work was letting pages from another address call the public API (CORS), which needs a setting per environment and opens more. What follows from it for limits: `security.md`, "Limits".
- **Nothing is loaded from or sent to outside**, held by the page's own policy (Content-Security-Policy). Swagger UI would otherwise send the page's address to `validator.swagger.io`. A typed key stays in the open page and is gone when it closes; the browser is told not to remember the field either, which Chrome otherwise does, on disk. It does stand in the curl command on the page: mind that in a screenshot.

## States

`waiting_for_upload → checking → queued → recognising → finishing → completed`, or `failed`, `cancelled`, `expired`.

Each carries `since` and, once history allows it, `remaining` [not built: no estimate is given yet, nor `wait` in the capacity]. A known Audio goes from `checking` straight to `finishing`: a repeat takes a second or so in either mode.

**Warnings** say what a caller should know about a file that was processed all the same:

| Code | Says |
|---|---|
| `audio_shorter_than_declared` | the file holds less sound than it says: the upload may have broken off |
| `audio_very_short` | under a second of sound |
| `stereo_out_of_phase` | the two channels cancelled each other, and one was turned round so that the voice is heard |
| `track_not_copied` | the video's sound could not be stored beside it; the video still has it |
| `sound_out_of_step` | the file's own clock and its sound are more than a second apart somewhere, or its clock cannot be read with confidence: captions may come early or late. The job's `review` is needed then, with this code among its reasons |
| `no_recitation_found` | nothing was recited |

**No recitation in the file is a completed job** with no captions, `recitation_percent` 0 and the warning `no_recitation_found`. On a social platform that is an ordinary answer, not a fault.

## When it goes wrong

- **The request is wrong** (unknown Source, a mode that nobody serves, no permission for `force`): refused at once, nothing is created.
- **The file is wrong**: the job fails with a code the caller can turn into a sentence. From the engine's checks: `empty_file`, `not_audio`, `no_audio_stream`, `no_audio_samples`, `audio_too_short`, `decode_failed`; ours: `too_long`, `too_big`.
- **The money is used up**: `gpu_budget_reached`, when the job may not run on the other mode (`security.md`).
- **We are at fault**: retried by ourselves first. If it still fails, the code is `processing_failed`, and `retryable` says whether sending it again makes sense.

A request itself can be refused with:

| Status | Code | When |
|---|---|---|
| 400 | `bad_request` | it breaks the contract; the message says where |
| 400 | `source_not_enabled`, `mode_unavailable` | `GET /v1/sources` and `/v1/capacity` say what there is |
| 401 | `unauthorized` | no key, or one we do not know |
| 403 | `forbidden` | a permission the key lacks [no key lacks one yet: `later.md`] |
| 404, 405 | `not_found`, `method_not_allowed` | another product's job is not found either |
| 408 | `request_incomplete` | its body did not arrive whole within 30 s: nothing is wrong with it, send it again |
| 409 | `idempotency_conflict`, `upload_missing`, `upload_mismatch` | it does not fit what we have; only `upload_missing` can be mended by waiting |
| 413 | `too_big` | the file, or the request itself |
| 429 | `too_many_requests` | [no limits yet: `later.md`] |
| 500 | `internal`, `processing_failed` | our fault; the second for a caption file that could not be made |

## Rules callers can rely on

1. **Creating twice is safe.** Every create carries an `Idempotency-Key`. The same key returns the same job, so a backend whose connection dropped just sends it again.
2. **Events arrive at least once, in any order.** `job.completed`, `job.failed`, `job.cancelled`, `job.expired`, each with its own id and signed. We retry for a day. [Sending them is not built: `later.md`. `GET /v1/events` is, and gives them once each, in order.] An event only says "look"; the job itself is the truth, and `GET /v1/events` fills any gap.
3. **Cancelling affects one job.** Two jobs can wait on the same Audio (record 0008). Cancelling one leaves the other alone; the engine stops only when nobody waits any more.
4. **A caption file never changes** under its address. A corrected translation gets a new address, and asking for the captions returns the newest.
5. **Version 1 only grows.** New fields and new outputs may appear and callers ignore what they do not know. Anything that would break a caller is a version 2.

## Limits and keeping

- **Longest recording:** one setting for both modes, `PROCESSING_LONGEST`, 60 minutes to begin with, changed without a release (R26). Longer ones fail with `too_long` before any engine time is spent. Raising it is a question of node memory: a 58-minute recording peaked at 6 GB, and nothing longer has been measured. A setting per mode comes when the GPU can take longer ones than a node.
- **Largest file:** `PROCESSING_LARGEST`, 1 GB: an hour of video at 14 MB a minute, and some. A larger one is refused when the job is made (`too_big`).
- **Nothing is deleted for now** (R25): uploads, the sound of videos, and results all stay. Only our normalised copy of a sound goes after 7 days; it can be made again. The data model still records where every file of a job is, so that deleting on request can be added without a search. App stores require an account to be deletable, so that request will come.

## The caption file

One file per Source, complete in itself: times, Arabic, translation, the credit that must be shown. Its format is in `recognition-format.md`.

## Why REST with JSON

Callers may be written in anything. The contract is one OpenAPI file; client libraries and checks are generated from it. gRPC would gain nothing measurable: a call takes milliseconds, and the work behind it takes seconds.

## Open

- Large video uploads that resume after a lost connection. The normal path is a small audio file (R16).
