# Plans

The build in milestones: what each covers and how we know it is done. **Each milestone starts only when the owner says so.** Between them, only design work and measurements (`docs/status.md`, "Not known yet").

The milestones, their order and their steps can be re-cut when the work shows a better way (R37). Each step is accepted when its test passes against the real code and a subagent has reviewed it (R38). Mark a milestone done here with the date and the evidence.

## M0 first: the foundation, by one agent, before the streams split

What every stream builds on. It comes first and from one agent because some of it is shared: the streams would each create it their own way, and collide. Example: the Python workspace's root and lockfile are shared by the workers and the engine, and whichever stream came second would rewrite them.

**Done on 2026-12-24**, on the branch `m0-foundation` (worktree `/home/ubuntu/projectq-m0`). It is merged into `main` when the owner says so. No cloud resources, no Modal, no deployment, no push.

Evidence, each run on this server:
- **From a fresh clone** `make up` and `make check` pass (24 s and about 40 s, with the tools' build caches warm), beside a second setup in another slot.
- **The check turns red** on a worker importing the engine's insides and on a wrong document among the good examples, and is green again without them. The import rules are also broken on purpose in every run (`tests/test_boundaries.py`).
- **Hatchet's tokens** (`tests/test_hatchet.py`): a worker connects with its token; the control plane's token starts, follows and cancels a run, and cannot act as a worker; the worker's token cannot cancel.
- **`/healthz` and `/readyz`:** 200 with everything up. With our Postgres stopped, with it hanging, with Hatchet's engine stopped, with its API stopped, and with a wrong key against the real R2: `/readyz` answers 503 and names what is missing, `/healthz` stays 200, and it recovers by itself. Done by hand, with `docker stop`, `pause` and a second settings file; the same as tests come with M4's drills.
- **The contracts** hold on 707 real results: every one becomes a Recognition both languages take, and turns back into identical captions.
- **Reviewed** by fresh subagents (R38): the three parts, then all fixes, then the changes after that, until nothing real was left. What was changed for it is in the commits that name a review.

What came out differently than planned, with the reasons in decision 0016 ("What M0 found"): the code generators in a module of their own; our own access log and recovery; the backend as a process in `dev/`, not in a container. And in `docs/operations.md`: Hatchet as two dependencies on `/readyz`.

For M1: the messages between the control plane and the workers are defined and tested as documents; nothing sends or answers them yet, nor the API's calls. `docs/system-design.md`, "Tasks and reports", says what each side does with them. The untested draft in `/home/ubuntu/projectq` (`platform/`, `workers/pq/`, `deploy/`) stays a starting point for its steps; M0 took over its Compose file, token bootstrap, storage client and caption conversion, rewritten and tested.

What was asked for, in order:

1. **The skeleton** of `docs/code-structure.md`. The Go module in `backend/` (Go 1.26, installed: 1.26.5), with a `cmd/server` that starts and stops cleanly; libraries and tools as decision 0016 lists them, tools pinned as it says. The Python workspace at the root (`pyproject.toml`, `uv.lock`; Python 3.12, as engine1-fork), whose members `packages/contracts`, `packages/engine` and `workers/` start as empty src-layout packages. Ruff comes through uv as a development dependency; it is not installed on this server.
2. **The local setup** in `dev/`:
   - our Postgres 18, and Hatchet v0.124.6 with its own Postgres and its dashboard;
   - everything on 127.0.0.1, ports 18100–18199 (free on 2026-12-23; this server runs about twenty containers of other projects);
   - a bootstrap that creates Hatchet's scoped tokens: one for workers, one for the control plane that can read, start and cancel runs (the exact name of the cancel permission is still unverified: check it here);
   - generated secrets in an ignored `dev/.env`; R2 credentials read from `~/.env.r2` when needed, never copied (R33);
   - `make up`, `make down`, `make reset`.
3. **One test command, `make check`:** gofmt, go vet and go test; ruff and pytest; the import check (workers may use only the engine's public calls); the contract examples in both languages. Tests that need Postgres use the dev one, with a throwaway database per run. The check is proven by breaking it: a forbidden import and a wrong example must each turn it red.
4. **The conventions** of `docs/code-structure.md`, as the small shared code: in Go, logs through slog carrying the job, Work and attempt ids, typed settings read once, an error that says the job, the step and whether a retry can help; in the workers, the same in Python. The engine uses plain logging and knows nothing of the platform.
5. **The contracts** in `packages/contracts`, the largest piece:
   - a JSON Schema and examples for: Recognition format 1; `captions/1`; the inputs and outputs of the tasks prepare, recognize-cpu, recognize-gpu and render; the node reports (progress, result, failure); the events; the API as OpenAPI 3.0.3, from `docs/api.md`;
   - examples from real data (Recognitions converted from real engine1-fork results, as the converter did for 707; caption files from the tested renderer), plus wrong ones that must be refused;
   - in Go and in Python, the types for the contracts each side uses, tested on the examples.
   This is where the last field-level design happens: the task inputs and node reports are described in `docs/system-design.md`, but not yet field by field.
6. **The control plane runs** (R35): it starts with its settings, logs in the agreed form, stops cleanly, and answers `/healthz` and `/readyz` as `docs/operations.md` describes (Postgres, Hatchet, R2). `make up` starts it with the rest of `dev/`.
7. **The docs:** the commands in `AGENTS.md`, the state in `docs/status.md`.

Taken from the untested draft, each piece read and tested rather than copied: its Compose file and token bootstrap (for `dev/`), its settings code, its Recognition and caption code (for the contracts).

Done when, from a fresh clone: `make up` and then `make check` both pass; the check turns red on a forbidden import and on a wrong example; the dev Hatchet accepts a worker with its token, and the control plane's token can start and cancel a run. `/healthz` and `/readyz` answer `200`. With our Postgres stopped, `/readyz` answers `503` and names the database while `/healthz` stays `200`; the same with Hatchet stopped, and with a wrong R2 key.

## Then: the streams, at the same time

Each stream owns its folders, so parallel agents rarely touch the same file. Each works in its own git worktree and branch, merged into main at the milestones.

| Stream | Owns | Starts with | Waits for |
|---|---|---|---|
| **S1 Backend (Go)** | `backend/` | M1 step 1: the data model and job rules | M0 |
| **S2 Workers (Python)** | `workers/`, `deploy/` | M1 step 4: the light worker and the CPU node; then the GPU adapter | M0; S1's node endpoints and dispatch for the end-to-end test |
| **S3 Engine** | `packages/engine/` | M3: the move behind prepare / listen / render, and the comparison harness | M0; a machine for the heavy checks (`docs/status.md`) |
| **S4 Measurements and research** | `spikes/`, notes in `docs/` | day one, during M0 too: it touches no product folder | nothing |

S4 covers, with no product code: whether audio re-encoded on a phone changes words; render against direct runs over the corpus; finding the replacements in `docs/licences.md` (applying them is S3's, after its identical-captions check).

Where they meet:
- **The contracts** come out of M0, and S1 and S2 build against them. A later change to a contract updates both sides and the examples in one commit, and the other stream is told.
- **M1** is where S1 and S2 join: `tests/` runs a recording through the real path.
- **M2** joins S2's GPU adapter to S1's dispatch and spending cap.
- **M3** is where S3 replaces the stand-in engine.
- **M4** splits: S2 takes the setup per machine and backups, S1 the checker and alerts.

Limits:
- **This server** has 4 burstable vCPUs and other projects on it. The heavy runs of S3 and S4 slow everyone and distort timings: one at a time, in the background, until a machine for heavy runs exists.
- **No more than three coding streams.** More would cost more coordination than it saves.
- **Shared files:** each stream updates only its own milestone here and its own line in `docs/status.md`. The workspace root, the lockfile and `dev/` change through one stream at a time, merged before the others continue.
- S1 and S2 take over their part of the untested draft piece by piece (`docs/status.md`).

## M0b: traces and metrics, the groundwork (R39)

**Done** on 2026-12-24, merged into `main` on 2026-12-26 with the owner's go. What was built and how to use it: `docs/operations.md`, "Traces and metrics". What came out differently than planned, with the reasons: decision 0016, "What M0b found".

The evidence, point by point of "Done when":
- **One request, one trace, and its log lines lead there:** `tests/test_traces.py`, against the running backend and the local receiver.
- **Through Hatchet and back:** the same file. The request, the start of the run, the worker's task and its report to the backend are one trace of four spans without a gap, and the log lines of both programs carry its id. The request is a small program's (`startrun`) and the report goes to an address that answers "not found": the real ones are M1.
- **`/metrics` on the internal side only:** the same file, for the backend and a worker, and `cmd/server/main_test.go`.
- **Nothing sent without a receiver set:** tests in both languages, and by hand: a backend and a real worker without `TRACES_ENDPOINT` made no connection to the receiver, which knew nothing of their traces, while the log lines of both still had the id.
- **A receiver that hangs** (by hand, the receiver paused): requests took 2 ms, and the backend stopped in 1.0 s. Tests hold both programs to it.
- **`make check`** is green, also from a clean clone (27 s to set up, 54 s to check). Four reviews by subagents: the backend, the workers, the fixes, and the last fixes.

For M1: a job's work starts after its request has ended, so the trace is kept in the Dispatch row (`tracing.Carry`, `tracing.Continue`). `dispatch.Client.Start` returns when its context ends, but Hatchet's SDK goes on trying for up to minutes: a run may start late or twice.

1. **Traces** in the backend and the workers: OpenTelemetry set up once per program from the settings, off unless an exporter is set; the incoming `traceparent` taken; `trace` and `span` on every log line written inside a trace.
2. **Carried across:** from the backend into Hatchet's run metadata, out to a worker, and back on its reports. Shown with the test worker of `tests/`.
3. **Metrics:** `/metrics` on the internal side of the backend and of a worker: requests by route and status with their times, the database pool, each readiness check, the build, the runtimes.
4. **In `dev/`:** a local trace receiver, on localhost only, so that traces can be seen whole.
5. **The docs:** what was built, the settings, how to look at a trace in `dev/`.

Done when:
- a request to the backend gives one trace in the dev receiver, and its log lines carry that trace's id;
- a run handed through Hatchet to the test worker continues the same trace, in the worker's spans and log lines;
- `/metrics` answers on the internal side, and from the public side it is not found;
- with no exporter set, nothing is sent and every test passes;
- `make check` passes, and each part has been reviewed by a subagent (R38).

## M1: a recording in, captions out, on CPU, on this server

The main focus (the owner, 2026-12-22: "laying a solid foundation for the whole system flow and solidifying the processing flow and infra"). In order:

1. Data model and job rules, with the time limit on transactions (`docs/data-model.md`, "Sending"). Done when the trial's concurrency test (24 callers, 8 nodes, 2,400 jobs, 3 runs) passes against this code with all seven rules holding.
   **Done on 2026-12-27.** Three runs of 2,400 whole jobs (105, 137 and 145 s), every rule held, the seven and four more (`TestManyAtOnce`; `make check` runs a small one). The time limit: `TestATransactionLeftOpenIsEnded`. The review by a subagent found three bugs, each with a failing test: a paid result that could never be delivered, a panic for an Audio whose upload had moved, and a repeated request that named another job's upload. All are fixed, and each of the 17 places where the code was broken on purpose is noticed by a test. What the build changed in the design: `docs/data-model.md`. Nothing calls this code yet.
2. Hatchet's setup, the sender and the reconciler, each behind its leader lock (decision 0015), by the rules of `docs/data-model.md`, "Sending, and what gets lost on the way". Done when the trial's failure tests pass against this code, and also with two copies of the backend running, and these do too:
   - a job accepted by the copy that does not send reaches Hatchet within a second;
   - jobs accepted while Hatchet is away for two minutes have all gone out 20 s after it is back, each processed once, with one new client however long it was away;
   - the sender is killed between the call and writing the run id, and the answer is lost after Hatchet saved the run: one run each, and its id is written in the end;
   - the sender's database connection is cut: the other copy takes over within 10 s, and a waiting job goes out;
   - a job cancelled before it was sent is never sent, and no longer counts as waiting;
   - a Dispatch that Hatchet always refuses does not hold up the others, and its job fails in the end;
   - a run just sent is not sent again; one that Hatchet lost is; one that a node still works on is not, also after Hatchet's database was lost, tried with a task that runs for longer than 2 minutes;
   - each real task, started twice with the same Dispatch, runs once: the key belongs to what the worker registers, and a worker without it would take it away unnoticed;
   - of two results for the same prepare, and for the same render, the first counts;
   - a transaction left open is ended at its limit, and the backend goes on working;
   - `/metrics` shows for how long the oldest Dispatch to be sent has been due, and the check in `docs/operations.md` notices it.

   **Built on 2026-12-27, and tested against the real Hatchet with two copies of the loops, and with two whole programs; what needs the real workers is left for step 4.** Point by point, in `backend/internal/processing/internal/dispatch/` unless named otherwise:
   - accepted by the copy that does not send: in Hatchet after 0.15 to 0.95 s, on this server at load 15 (`TestTwoCopiesSendAtOnce -slow`; `TestTwoCopiesOfTheProgram` in `backend/cmd/server`);
   - Hatchet away for two minutes: 40 jobs went out 6.6 to 10.5 s after it was back, each processed once, one new client (`TestHatchetIsAwayForAWhile -slow`);
   - killed between the call and the run id, and the answer lost: one run each, its id written (`TestARunOfWhichWeNeverHeard`);
   - the sender's connection cut: a waiting job went out 0.1 to 1.2 s later (`TestTwoCopiesSendAtOnce`, `TestOneCopyLeadsAndAnotherTakesOver`);
   - cancelled before it was sent (`TestWhatIsCancelledIsNotSent`); always refused (`TestOneBadDispatchDoesNotHoldUpTheOthers`, with a stand-in: we found nothing of ours that the real one refuses);
   - just sent, lost, at work (`TestARunThatHatchetForgets`, `TestARunThatWasLostIsSentAgain`, `TestARunIsLeftAloneWhileANodeIsAtWork`); and with Hatchet's database really destroyed while a node worked for three minutes: that work was left alone and accepted, and the job nobody had begun was sent again: once in two runs, twice in a third. The backend was back about 0.1 s before the new worker had registered, and a run for a task that nobody has registered is taken and forgotten, which most likely explains the third (not seen happening). It costs a resend, never work done twice (`TestHatchetLosesItsDatabase -lose`, which now prints each resend);
   - the first result counts, and the transaction left open: step 1's tests;
   - `/metrics` and the check (`internal/checker`).
   The review by a subagent, of this and of step 1's fixes, found four faults that had to go first, each now with a test that fails without its fix: a result of a replaced build could take the place of a good one; after an absence of our own every node counted as silent, and its work was sent again; a job failed although a node that had been silent was back at work on it; and one run that cannot be asked about would have kept the reconciler from all behind it. Its second look found that a verdict could come late, or be lost, while another node was still trying. Also changed after it: the leader's lock is free 25 s after a network goes silent, not after two hours; a refused Dispatch keeps nobody waiting; what `NOTIFY` costs is written down. All 46 places where step 2's code was broken on purpose are noticed.
   Left for step 4: every real task started twice with the same Dispatch, and the trial's failure tests that need a node to kill or cut off (2, 3, 10 to 13 in `spikes/hatchet/README.md`), with the real workers and two copies of the backend. Two things found on the way that step 4 must hold: a key that does not fit the input is no error in Hatchet, the run just has none; and a worker whose token is refused must finish its work and deliver it (Hatchet's Go worker ends its program; try the Python one). And one from the review: a job waits for as long as a node reports on it, so a worker must end its work, and its reports, at its own time limit.
3. Storage: signed addresses, keys, results in R2 (`projectq-dev`). Also: a normalised copy is removed after a day, and Work that waits longer than that for a node is handed a sound that is gone (its job fails, and may be sent again). Keeping the copies for a week costs cents; decide it here.
   **Done on 2026-12-28** (`backend/internal/store`, `internal/processing/internal/uploads`).
   - What we build on was asked of R2 itself, and can be asked again (`TestR2 -r2`): an address takes one size and one type, reads or writes and never both, ends in time; a file that was replaced is not read (412). The list is in `docs/storage.md`, "Checked".
   - Decided: a normalised copy is kept for 7 days and relied on for 6. The bucket's rules are code: `server bucket`.
   - A file that nobody tells us about is found within a minute, and a job whose file never comes expires. While storage does not answer nothing expires.
   - The review by a subagent found that the loop that looks for files could wait for ever for an answer of storage, and that an upload replaced within its hour could give a later job the captions of another recording. Both are mended, each with a test. Its second look found nothing that had to go first.
4. The light worker and a CPU node. `prepare` is the engine package's (M3, step 3); for `listen` and `render` engine1-fork stands in behind the contract until they pass M3, through the converter in `spikes/recognition-format/`.
   **Done on 2026-12-29, and run on the whole path with steps 3 and 5.** First the real programs ran against the real Hatchet, with a stand-in for the control plane and the storage (`tests/plane.py`) that holds every message to the contract.
   - Each real task started twice with one Dispatch runs once; a cancel kills the engine and the next recording gets a new one; a node that is stopped finishes, delivers, and takes nothing new; one without its engine takes no work and says why; the light worker prepares a video and renders captions, with its default settings (`tests/test_workers.py`).
   - The drills (`tests/test_drills.py`). Hatchet's database lost while a node works: it delivers, says at `/readyz` that it is not connected, ends by itself and, started again, takes work. Hatchet away, or its database away, for 2 minutes: it delivers meanwhile, stays, and takes work again.
   - The caption files of the contract's six examples come out exactly as they are there. Uploads that are no good, too long or disguised are refused; a tool that is killed, missing or cannot write is no verdict on the file (`workers/tests/test_light.py`; since M3 step 3 the rules for files are tested in `packages/engine/tests/test_prepare.py`).
   - Four short real recordings through our `prepare` and `listen`: the same sound and the same Recognition as the reference's (`--drill real`). 37 recordings, four of them refused: the same sound, or the same reason (`--drill sounds`).
   - The review by a subagent found that the light worker never rendered with its default settings, that one unreadable answer silenced an Attempt or lost its result, that a node short of memory refused good files for good, and that an engine could die while its node went on taking work. Its second look: a signed address could still reach a log, and a node whose engine is gone held on to the recording that waited for it. Each is fixed, with a test.

   - **The whole path** (`tests/test_path.py`), with the real backend, R2, Hatchet and workers; in place of the listening engine stands a small program that hears the same in everything. A new video goes in and its caption file comes out; the same sound in another file is known and not listened to again; another Source is only rendered. A file that is no recording is refused and nobody listens; a cancel kills the engine and the next recording is heard; a recording that crashes the engine is given up after three tries and harms no other; the work of a node that is killed is done by another (37 s after that one was up, at a load of 90 on 4 cores).
   - A worker whose key is not taken keeps what it has finished, and says it again when the key is known; one whose key is gone for good ends, and takes no work before it is known (each with a test against the stand-in). An upload that was replaced after it was told of fails its job for good: shown on each side alone, not on the whole path. A last report that arrives after the result is answered, and changes nothing.
   - The review by a subagent of these last changes found that a key taken away for good would have blocked a node for ever while it went on swallowing runs, and that two drills would have stopped the setup of another worktree. Both are changed.

   - **The real listening engine on that path** (`--drill path`, passed twice on 2026-12-28): four recordings of 11 to 23 s, sent as a caller does; their captions have the reference's words, times and verses, all 45 words, and no model was left out for want of memory. In the second run they were there 500, 389, 331 and 435 s after they were sent. The server was starved (load 98 to 152 on 4 cores, 60 % of them taken by the host): the engine took 1391 s to load, with 256 s of processor time, and listening took 366, 324, 241 and 332 s. The first of them, 11 s of sound, took 366 s, and 53 of these on the processor. The run before these two found that our own limit for listening stopped an engine that worked; it is half an hour and 6 times the length now. **Both ran before the way a node keeps its engine was rebuilt** (`kept.py`, 43ceb10 and c0485f6; the second run was on fed2a28), so this drill is repeated with the four below.
   - **One check over several commits, and not one green run** (2026-12-28, load 80 to 190). `go` with `-race`, 17 packages in one run, on 7a3b2a2; `python-engine` 118 on fed2a28; `generated`, `go-lint` and `python-parity`, 216 in one run, on de6bce6; `imports`, `python-lint` and `python-rest`, 382 passed in one run, on 4289303, which is the program as it was merged. Between these commits nothing changed that the earlier ones test, but for one Go test, which was run again. The drills are no part of the check.
   - Before that the check was red more than once. Nothing of what failed was lost or done twice by the program: a stand-in for a worker gave up where the real one says it again, tests gave a slow server too little time, and some were slips. But it showed which of our own time limits did harm with nothing broken (`docs/operations.md`, "Our time limits").
   - Ten fresh subagents reviewed it on 2026-12-28, each without knowing what the others thought. Five of them found something that had to be mended first, the last one nothing. What was found and is mended, each with a test: a Dispatch that Hatchet refuses in a way its SDK hides was sent for ever, and its job never ended; a storage that was away for two minutes threw finished work away; and how a node keeps its engine (`kept.py`) was wrong again and again: an engine that was stopped counted as gone for hours, a stop that came late put out the next one, and a recording was blamed for the end of an engine that had never read it. These had one cause, state that all lives of an engine shared. Each has a record of its own now, and an engine that goes wrong at random was tried for 200 s: 335 questions, 113 engines that ended, no wrong answer.

   - **Four drills of nodes that go wrong, all passed in the night to 2026-12-29** (`tests/test_drills.py`; on 0fccf29, with a small program in place of the listening engine, load 120 to 182 on 4 cores).
     - `frozen`: a node that stands still for 12 s goes on and delivers. After 2 minutes another has done its work (begun 50 s after the first); the first one's result comes 72 s after the other's, is refused as late, and the node takes the next job.
     - `cut`: the same with the network gone and the engine at work: the other node began after 101 s, one result came too late and was refused, the node takes the next job.
     - `restart`: Hatchet, and then our backend, started again with four jobs under way: all four completed both times, each heard once. The backend was away for 12 and a half minutes, because it took that long to start at this load; the light worker kept a finished result all that time and delivered it.
     - `quarter`: a stand-in for our backend answers nothing but 503 for 15 minutes while a run is handed out. The node asked for its order about once a minute, was answered at the end of them, and the run was done a second later: one start, one result, none of its tries used up.
   - **The real engine once more, on the program as it is now:** `--drill path` on aa16f26, 2026-12-29, load 117 to 195: the reference's 11, 4, 15 and 15 words with its times and verses, 269, 429, 200 and 286 s after they were sent; no model left out. The engine was loaded after 985 s; listening took 196, 166, 148 and 236 s, of which 53, 42, 41 and 69 s on the processor. **The second recording met what the point below is about:** it was refused six times for want of memory, waited, and was heard at the seventh asking.
   - **What followed the merge of 486c8bf:** a recording for which too little memory was free just then failed for good, as too long. It waits for memory now, 10 minutes for each of its three tries, and it is not blamed when the kernel kills the engine for want of memory. Three fresh subagents read it: the first found that 'tried again' was three tries in a moment, the other two nothing that had to be mended. The check: `imports` and `python-lint` on aa16f26, and `python-rest` with 389 passed and one red, a test that took the end of the engine of the test before for its own. That one is mended, and on ae52758, which is the program as it was merged, `imports`, `python-lint` and all of `workers/tests` are green, 168 passed and none skipped in one run, with the real renderer. The other parts stand as above: nothing of theirs has changed.

   Left for the setup per machine (M4): `prepare` in a container of its own (rule 2 of `docs/security.md`, before a stranger can send a file), with a folder for its files that is emptied at each start: a node that is killed leaves the upload it had there.
5. The API: a thin layer over the tested services; its contract is already written (`docs/api.md`). If someone needs to build against it sooner, a stand-in server with that contract comes first.
   **Done on 2026-12-28:** the nine calls for callers (`backend/internal/httpapi`) and the four for workers (`internal/nodeapi`), each with a key; the docs page shows them because they are answered.
   - `cmd/server/calls_test.go` plays callers and workers over HTTP against the whole program: a recording in and its captions out, the same sound reused, another Source only rendered, and what is refused, call by call. Every answer is held to the contract. `tests/test_path.py` does it with the real workers (step 4).
   - The review by a subagent found that a list of keys caught half-written would have cost a finished result; the lists are replaced whole now, and a worker keeps what it has.
   - The server had no processor time to spare while this was tested, load 60 to 130. That showed which of our time limits did harm with nothing broken: `docs/operations.md`, "Our time limits". One of the API's did: a request that came in slowly was called bad, and not worth saying again.
   - The check at that load was red twice, 16 tests and then 7, before it was green: mistakes in tests, tests that judged a speed, and three things in the program (`docs/operations.md`, the same place). The tests now say how slow it was, and fail for what is wrong.
   - What is not there yet stands in `plans/later.md` with its gate: telling callers by itself, what each caller may do and how much, how long is left.

Done when, on this server: a recording goes in and its caption file comes out; the same sound sent again is reused, not processed again; another Source is only rendered.

**M1 is done (2026-12-29):** all of that happens, with the real engine, and nothing is lost or done twice when a node freezes, loses its network, or the control plane or Hatchet goes away (step 4).

## M2: the same on GPU

**It starts when M3 is done (the owner, 2026-12-29).** The server can hardly carry two large pieces of work at once, and our own engine is the longest chain before launch. Starting it still takes the owner's word: each run costs money.

The GPU adapter, calling the Modal app engine1-fork already has deployed (no new deployment), under the daily cap. To decide with it: when the job that wanted the GPU is cancelled and one for the CPU still waits, the GPU copy goes on today, and costs money. Done when the captions are the same as on CPU.

## M3: the engine package (before M2)

`docs/engine.md`, "Moving it". The longest chain before launch: no recording worse first (identical, or different and as correct: `docs/engine.md`, R41), then the replacements in `docs/licences.md` one at a time, each checked the same way, then a new Modal deployment (the owner's call). It starts early so launch does not wait on it. Its heavy checks are chosen, and run on Modal (`docs/engine.md`, "Where the tests run"). Done when the package replaces engine1-fork behind the contract.

1. **The reference and the comparison** (`tests/parity/`): engine1-fork frozen and run once over the fast set and the census; every difference classified, and a run that hides nothing.
   **Done on 2026-12-27.** The census, needed at the checkpoint (6), finished the same day.
   - The reference counts for all 174 recordings of the fast set: none was made with a model left out or a pass that failed.
   - engine1-fork repeats itself: eleven recordings heard a second time, in another process, gave the same captions, the same numbers of the main model and the same words after every pass. So a difference on the new side is one.
   - The comparison was reviewed four times by a subagent that changed real results in ways that would hurt a viewer. At first it called an empty result "the same"; at the end about 5,400 changes of 41 kinds were all reported but one kind, which its answer names as not compared, and none of 312 changed results passed under an older verdict.
   - Three functions of engine1-fork never ran in the fast set (`held_ends`, `rescue_keeps`, `skel_ambiguous`), and four of its passes changed something in one recording only: whoever moves them has less to go by.
2. **What a comparison needs on the new side:** the package's own runner, the way in for saved output, the table instead of the translations inside `listen`.
   **Built on 2026-12-27 as far as it goes without the second half of `listen`** (`docs/engine.md`, "Before the first comparison"): the runner, the folder of models, the table, and `python -m tests.parity steps`, which names the first step in which two engines differ. The way in for saved output and `passes.json` came with the first words, and `passes.json` grows with each pass.
3. **`prepare`.** Done when the samples have the same hash for every file of the fast set, and the refused files the same codes.
   **Done on 2026-12-27,** after four rounds of review.
   - All 174 files of the fast set give engine1-fork's hash, warnings or error code (`python -m tests.parity prepare`). Where it answers otherwise on purpose stands in `docs/engine.md`, "`prepare`, as it is now".
   - The rules for strangers' files are part of it. About 120 changes were made to the code, each undoing a rule, a condition or a fix; none is left that no test notices.
   - The review by a subagent found that a good video failed for good when Matroska could not hold its sound or ffmpeg could not read its subtitles, that the copied sound told where the video was taken, that an MP4 without its last bytes lost its late start, and that a disk failing halfway gave half the sound without a word. Its second look found that our own choice among several sounds refused a good video whose default sound is empty, and could take another sound than the one that is heard: now ffmpeg chooses, and is asked which.
   - The light worker calls it, in a process of its own for each file (`workers/src/projectq_workers/preparing.py`).
   - **Late sound, and gaps** (2026-12-29): `prepare` reads when each block of the sound is played, puts the silence in that ffmpeg leaves out, and follows an MP4's edit list itself. The 174 files give the same sound as before. Of 155 damaged files 153 do, and the other two have a gap that is now kept. Each rule taken out makes a test fail. Several fresh subagents reviewed it, one after the other; what they found, each now with a test: jumps of the clock that were added up made 34 s of silence in an hour; a gap in an MP4 of long blocks was lost; a plain MP4 whose clock runs off was not told, and good MP4s in pieces were told falsely; a clip cut out after a gap came 2 s early; a copied track of plain samples lost its gap. After the fourth review it was time-boxed: a file whose clock is not certain is told and marked for review, and not handled.
4. **`listen`,** as it is. Done when the fast set passes from the files.
   **Written, compared and merged on 2027-01-01,** with the models' answers of the reference; from the files with our own models two recordings then, and more since (step 6). `docs/engine.md` says how each part works and what it does otherwise on purpose.
   - **After every step** the same words, at the same times, found by the same pass, on all 688 recordings of the fast set and the census: 684 that can be heard, up to 47 steps each, and 4 that both engines refuse with the same codes (2026-12-31, build 408fdbf).
   - **Whole captions** on the same 684 (2027-01-01, build 315ef6a, one of them 0d373fe): cuts, times, doubts, quotations, notes, Arabic and Yusuf Ali. One text is another on purpose, 68:20, whose end engine1-fork loses. Held together a second time by a script that shares nothing with `tests/parity` (build ca699e1, 683 recordings): 14,166 captions, 62,874 words.
   - **On Modal's ordinary processors,** a few minutes for all of it; three recordings that depend on the kind of processor ran on this server (`docs/engine.md`, "Repeatable").
   - **Made-up recordings,** through every pass of both engines (`side_by_side`): no difference.
   - **The reading model no longer draws texts at random.** engine1-fork does, and its own texts of such places are chance; no word of the 688 changes by it.
   - **Six reviews by fresh subagents.** They found four places where rare input gave other words or times, that lack of memory could pass for a mistake of a step, that nobody was told when a correcting step had failed, and places where the comparison was silent instead of saying "not compared": all mended. Of the time that grew with the square of the length the worst is mended, and what is left is measured (about three minutes in three hours of sound). 53 of 63 rules of the last round could be taken out without a test of ours noticing; most of them still can (`plans/later.md`). The recordings do notice many of them.
   - **From the files, with nothing of the reference:** `video-bfa92a09` and `section_1`, the same after every step, and a test with the real models (11 s of 18:1). Six more on the CPU, and 362 on a GPU: step 6.
5. **`render`,** and with it the comparison of whole caption files. Done when the fast set passes in Yusuf Ali, and the other Sources once.
   **Done on 2026-12-30,** after five rounds of review. The light worker uses it, and the way through engine1-fork is gone (`docs/engine.md`, "`render`, as it is now").
   - The fast set, in all 13 Sources (2026-12-29): the whole caption files of 170 recordings are engine1-fork's, 2,831 captions in each Source, no field different. The other 4 of the 174 have nothing to render: both engines refuse them, as they must (`empty`, `film-without-sound`, `not-a-sound`, `too-short`).
   - The census too, in Yusuf Ali, against engine1-fork's results themselves (2026-12-29): 514 recordings, 11,385 captions, the same texts, Arabic, repeats, surahs and reasons for a review. The percent of recitation differs by up to 0.1 in 21, by rounding. One caption is another on purpose (below).
   - And 312 made-up recitations, in all 13 Sources (2026-12-30): 156 of the whole Quran, and 156 of nothing but the verses that engine1-fork cuts off (below), once and twice, whole and in part. No field is different in any of the 430,027 captions, real and made up.
   - The comparison showed a fault that both engines had: a few very short verses lost the end of their translation, 102:1 in Yusuf Ali among them. Mended in ours, in a commit of its own (`docs/engine.md`); engine1-fork, given that end as well, has the same captions as ours to the letter, and without it the same as ours with the fault put back: 68:20 ends in "(whose fruit had been gathered)" now, and not in "(whose fruit had…)".
   - `make check`: every part passed on the last commit, but not in one run. The server was so short of processor time that seven tests ran out of time in it; run again by themselves they passed (2026-12-30).
   - The whole path: `--drill path` sent four recordings as a caller does, through the real listening engine and this `render`, and they had the reference's words and times (2026-12-30).
   - What the reviews found, each now with a test: the mend made a caption poorer when a recitation stops before the last word of such a verse; parts of how the tables are read could be broken without a quick test noticing; the comparison left out the text of the captions it should have looked at most; the Quran's text was read by two programs. And two conditions that had been taken out as idle decide something where the tables end before the translation does.
6. **The checkpoint:** the move is shown to be correct, and the package takes the place of the stand-in behind the CPU node. The check is made on a GPU and not by a large run on a CPU (the owner, 2027-01-01, R42). It has three parts, and all three are done (2027-01-02): **the move is correct.** It was shown with engine1-fork's own tables (the set `projectq-engine-models-3`), and for recordings of up to 18 minutes; longer ones were never compared (`docs/engine.md`, "Whole results, as they are now").
   - **Our code, done (2026-12-31):** with the models' answers of engine1-fork in the place of the models, the same words, times and finding pass after every step in all 688 recordings (above, step 4).
   - **Our code with our own models, on a GPU, done (2027-01-01): it does what engine1-fork does there.** The base run, 362 recordings (the fast set's 174 and 188 of the census), held against engine1-fork's results by the classes of R41: 304 the same, 4 with other ends only, 54 structural. The 54 hold 306 differences, each with a verdict and its reason in `tests/parity/verdicts.toml`: 69 better, 165 as good, 72 worse. In nine recordings a viewer sees something worse, and none of them is one of the 101 real videos. But that comparison changes two things at once, the code and the machine. So engine1-fork itself, the frozen copy, heard on the same kind of GPU all 58 recordings that differ: **it gives the same as our engine in all 58,** in every step, the main model's numbers to the bit, and `compare` finds nothing to judge. R41 lets no difference be worse; held against engine1-fork on the same machine, none is. So none of the 306 comes from our code, and nothing in it is to be mended; what a GPU does worse is a matter of M2 (`plans/later.md`). More: `docs/engine.md`, "On a GPU".
     No new run of the whole is needed: only the list of libraries and some docstrings have changed in the engine since, and six recordings heard again on a GPU with the next build were the same in everything.
   - **What only a CPU does, done (2027-01-02): all six recordings are the same as engine1-fork's,** the main model's numbers to the bit, the words after every step, and all 161 captions of four of them; in the other two (`video-f8f8b9a9`, `under-a-second`) neither engine finds a word. Two of the halls have the right verse, and the third shows nothing where a GPU has 29:45. Not compared: whether it searched once or twice, in four of them, because the reference does not say. 24 minutes of sound, on this server, whose kind of processor the reference was made on. On a CPU the main model is compiled and the reading model computes in whole numbers (`int8`); on a GPU neither is so. The second model is `int8` on the processor in both modes, but the GPU's machines have another kind of processor. Held against engine1-fork's results with `steps` and `compare`; to the bit for the main model. It costs nothing but hours of this server.

     | Recording | Length | Why this one |
     |---|---|---|
     | `minshawi-luqman-4min` | 4:00 | a hall; 31:5 on a GPU where engine1-fork on the CPU has 31:6, from a near-tie in the search |
     | `fatir-b4` | 4:00 | a hall; 35:22 on a GPU for 35:21. A clearer copy is made and heard, and both `int8` models gave other texts in it on other processors |
     | `prayer-baqarah-yasin` | 12:33 | a hall; 29:45 four times on a GPU where the CPU has nothing. And the long recording: the memory with all four models was never measured on one. It runs in a process of its own for that |
     | `video-f8f8b9a9` | 0:37 | a real video; the second model wrote another text in it on another processor, and then a second search and a clearer copy depend on it |
     | `luhaidan-haqqah` | 2:25 | the reading model in `int8`: 9 of its 26 readings were other texts on another processor |
     | `under-a-second` | 0:01 | the main model is compiled again for so short a sound, and nothing else of the sample reaches that |

     The long one, which was searched twice and needed no clearer copy, held 4.3 GB at the most; the two of 4 minutes 4.5 GB. Count with more: on 2026-12-31 a run of short ones held 5.06 GB (`docs/engine.md`, "What changes, and in which order", row 1), and a long one with a clearer copy was never measured. The times on the clock say nothing: the server was far too busy.
   - **Left of this step: the package takes the place.** Before it: a node that is warm before it says so, and that asks whether there is room (both in `plans/later.md`); and how fast it is on a CPU beside engine1-fork on the same machine, which nobody has measured with the models (on a GPU they are about as fast: `docs/engine.md`, "On a GPU"). What the six took here proves nothing, but it does not rule out that ours is slower.
7. **The clean-up,** step by step (`docs/engine.md`, "What changes, and in which order"), each checked with the fast set.
8. **The replacements** of data with unclear terms (`docs/licences.md`, "To replace before launch"), one at a time, each compared as the page says, on Modal (R42; `docs/engine.md`, "Where the tests run").
   **Under way.** In use since 2027-01-01: both spellings from Tanzil (`tests/parity/free_tables.py`), which change no caption, and the marks of which verbs belong with the next word, from MASAQ's grammar: 27 of 305 recordings are cut elsewhere, most of them better, and six verses in part worse, which the owner accepted (`docs/licences.md`). Since 2027-01-02: Yusuf Ali and Pickthall as printed (`data/translations/`), with tables of their own (`tests/parity/learn_tables.py`). To do: the inner English reference, the model of cuts, the word by word meanings, and the names of the surahs. The main listening model stays (the owner, 2027-01-01; `docs/licences.md`).
   - `make check` (2027-01-01, load 80 to 150): all parts passed but one test of the path, in which a node had not taken up its work within 40 s; its log shows that it did 12 s later. Run again, that one passed and `test_from_a_recording_to_its_captions` failed, which had passed before; its message was not kept, so the cause is not known. The third time all five passed together. Nothing of this part touches that code.
   - `make check` for the two spellings in use (2027-01-01, load 120): all parts passed but one test of `prepare`, which took 41 s where 30 are allowed; by itself it passed, with its 18 neighbours. Four rounds of review; they found that a program of ours could have written through a link into engine1-fork's own file, which never happened.
   - `make check` for the marks of the verbs and the printed Yusuf Ali together (2027-01-01, load 75 to 145, waits six times as long: `PATIENCE=6`, `tests/local.py`): all parts passed but two tests, one in Go (a verdict remembered while another node tries, 149 s) and one of the runner for Modal, whose stand-in for an engine has 3 s; neither touches what was changed, and each passed by itself. Without the longer waits 15 tests with real workers had been red before, all because a worker had not started in time.
   - `make check` for the two printed texts with their tables (2027-01-02, load 110, `PATIENCE=6`): every test passed, 2,270 in Python and all in Go; the types had three errors in a new test, mended and run again. Two reviews by fresh subagents. The first found that the changed captions had been judged without their Arabic; a control then found the fault in engine1-fork's dictionary program (`docs/licences.md`, "The two printed texts are in").

### Our engine on a GPU, and its tests on Modal

**Done on 2027-01-01,** before step 6, because the licence replacements (`docs/licences.md`) are compared with it. What was measured, with the numbers: `docs/engine.md`, "On a GPU".

- **The engine hears on a GPU** (`Engine(models, "gpu", build)`), with the settings of engine1-fork's GPU mode. One lockfile has the libraries for both modes.
- **The runner for Modal is in the repository** (`tests/parity/on_modal.py`). It says the price first, and nothing stays there. With `--engine1` it runs the frozen engine1-fork on a GPU, for the same comparisons.
- **`compare` and `steps` take a run of our own engine as the reference.** So a change is held against the run before it, GPU against GPU.
- **The base run:** the fast set and 188 recordings of the census, with the tables as they were, build 253c09a. A GPU repeats itself to the bit. Held against engine1-fork's results on the CPU: 304 of 362 with the same captions, 343 of 358 with the same words; in three hall recordings another verse is shown than on the CPU, one of them because the search stands between two verses there.
- **The first licence replacements held against it,** each alone: `spelling.json` is the same table word for word, so nothing was run; `read_as.json` changes nothing in the 172 recordings heard with it; `bound.json` changes no word and cuts 8 of 218 recordings elsewhere, in 7 places, of which three read worse (a verb torn from what is said, or from its object). The licence session mended it (sha256 a0606559ab47), and it was run again on 305 recordings: no word and no time is other, the three bad cuts are gone, and 28 recordings are cut elsewhere, in 17 verses. Read in Arabic only, most were better; the review read the English too. 2:286, worse in both, was mended; what else is worse stays, and the owner accepted it. The verdicts are in `docs/licences.md`, "What the marks of `bound.json` change".
- **Five reviews by fresh subagents.** The first found that `compare` could say "everything was compared" when the translations were not, that the runner could lose what was paid for and told too low a price, and rules without a test. The second found a third recording with another verse, that an engine which the system ends left no trace, and that `compare` was silent when a run does not say on what machine it was made. The third, short, found two mends without a test and that a machine could run out of memory with finished results on it. The fourth, of the run of engine1-fork there, found that `steps` named a wrong place when that run is the newer side, and three rules without a test; a fifth, short, that the mend did the same to our own earliest runs. All mended, each with a test.

**Left:** something is to be done about the nine recordings in which a GPU is worse, before it works for users (`plans/later.md`). A new table is compared like this: a folder of models with that one file exchanged, `on_modal` with it, and `compare` and `steps` against the base run.

**Outside git, on this server:** the runs in `/home/ubuntu/projectq-engine-new/gpu-*` (the base: `gpu-base-253c09a` and `gpu-base-253c09a-census`; engine1-fork on a GPU: `gpu-engine1-6948987` and `-census`), the models in `/home/ubuntu/projectq-engine-models-5` (never fetch the main one anew: `docs/licences.md`), and those of the base run in `projectq-engine-models-3`, and the older Modal scripts and notes of December in `modal-scripts/` there. **In Modal's storage** (profile `second`, private volume `projectq-parity`): what `on_modal.py` says. `/models` and `/models-reading` there are older and incomplete. The recordings are other people's and stay private. The volume `quran-engine-models` and the apps `quran-engine-*`, `qreel-*` and `quranp-*` belong to others.

## M4: ready to go live

The setup per machine with HTTPS (`docs/deployment.md`), backups with one restore rehearsed, the checks and alerts and the drills of `docs/operations.md`. And the container for `prepare` (rule 2 of `docs/security.md`): before that, no stranger may send us a file. And `/readyz` of the light worker says whether it can prepare: today an image without ffmpeg, prlimit or numpy would take uploads and fail each.

## Later on purpose

What is known to be needed but not now, each with the moment it must be done by: `plans/later.md`.
