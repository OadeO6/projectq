# Data model

What we store and the rules that keep it right. Read it before writing anything that touches the database. **[built]** since M1 step 1, and tested under concurrency (below): the tables in `../backend/internal/db/migrations/00002_jobs.sql`, the rules in `../backend/internal/processing/internal/jobs/`. Parts marked **[proposed]** are not.

## The shape

```
Upload ──► Audio ◄────────────── Recognition ──► Rendering (one per Source and options)
             ▲                        ▲
             │                        │ the first accepted result
Job ──► Job output ──waits on──► Work ──► Dispatch ──► Attempt on a node
 (one per caller's request)      (one per Audio and kind of output)
```

The piece in the middle, **Work**, is what makes the rest simple. A job never owns the processing; it *waits on* a Work, and any number of jobs may wait on the same one. The spike tied results straight to jobs, which cannot express two jobs sharing one Audio.

| Record | One per | Holds | Notes |
|---|---|---|---|
| Upload | file received | its key, bytes, type, what storage calls its content (only that is read from then on: `storage.md`), its Audio, warnings about the file (it was cut short, ...); for a video also where its sound is | Kept, and a video's sound beside it (R25, R29) |
| Audio | distinct sound | hash of the decoded sound, length, what decoded it, the upload it was last prepared from, key of the normalised copy | Unique on the hash. Shared by all products |
| Work | piece of processing | Audio, kind (`recognition`, later classifiers), state; if it failed, the code and the build it failed on | At most **one open** per Audio and kind, enforced by the database. Its mode and priority are those of its Dispatches under way: kept once, they cannot disagree |
| Dispatch | time we sent a step to Hatchet | the step and what it is for, exactly one of: a job's Upload (`prepare`), a Work with its mode (`recognize`), a Rendering (`render`); priority, Hatchet's run id, when it was sent, whether it was stopped and whether its run is still to be cancelled, how often its start failed, how many Dispatches for the same thing came before it, when it is due, the trace it was caused in (`traceparent`, `operations.md`) | Several per Upload, Work or Rendering: sent again, or sent better placed. A prepare belongs to one job, because the Audio, and so any sharing, is only known after it |
| Attempt | `start` of a Dispatch with a new key | the key, the node, the build, its reports | Several per Dispatch: Hatchet tried again, or handed it to two nodes |
| Provider call (with M2) | paid call to a provider | its id at the provider, the Dispatch and the Attempt that made it, the most it can cost, what it used | Unique on provider and id: this is what the day's spending is counted from (R30). The newest one of a Dispatch still under way is what the next Attempt collects. [proposed: not in the tested spike, and its table comes with M2] |
| Recognition | accepted result | Audio, Work, build, mode, node, key of the file | Never changed once written |
| Rendering | caption file | Recognition, Source, renderer version, state, key of the file, what a job shows of it (percent, surahs, review) | The row exists from the moment the file is wanted. Can always be remade |
| Job | caller's request | product, its reference, idempotency key, mode, priority, state, error | |
| Job output | thing a job asked for | kind, its Sources, the Work it waits on, the Recognition it got, state | `pending` (its Audio is not known), `waiting` (on Work), `rendering`, then how it ended. A job completes when all of them have |
| Event | change | the job or the Attempt, stage, both times | Only appended. An Attempt leads to its node, its Dispatch and so its Work |
| Engine build | build | version, model checksum, `accepted` or `replaced` | R12. The row is made when a node first starts a recognize with it. Releasing a build may write it earlier, and should: until the new build is known, a sound that crashed the old one is refused |

## The rules

**Every change to an Audio's Work, Recognitions or Renderings first locks that Audio's row.** Starting, joining, finishing, failing and cancelling on one Audio therefore happen one after the other; different Audios do not wait for each other. The order is always the same: the Audio, then the job, then the Attempt. While a job's Audio is not known, the job's own row is the lock; if it becomes known while a cancel waits for that row, the cancel starts over and takes the Audio first. In the test the same code without the lock left 22 of 2 400 jobs waiting forever on work that had already finished, and processed one Audio twice.

**A job arrives and its Audio is known.** In this order:
1. A person's corrected Recognition, else the newest one from an accepted build: done at once, whichever mode made it (R11).
2. This build has crashed on this very sound before: the job fails at once with that code, instead of crashing three more engines. A new build tries again. An engine that the kernel killed for want of memory has not crashed on it (`engine_failed`); one that its own watchdog ended, because it alone had 90 % of the machine's memory, has.
3. Open Work for it: join. If that places it better, the Work is **sent again**:
   - the newcomer wants `gpu` and the Work is only on `cpu`: a copy for the GPU goes out beside the one there is. Whichever finishes first counts, and the other is stopped;
   - the newcomer is more urgent, and no node has begun: a more urgent copy takes the place of the one there is. When a node is at work already, nothing is sent: a second copy would do the same work beside the first and end later.
4. Otherwise: new Work, on the mode the job asked for. While nothing serves the GPU (`PROCESSING_GPU`, until M2) a job that allows the other mode runs on the CPU, and one that does not is refused when it is made.

`force` skips 1 and 2. Renderings go by the same rules: one there is is used, one under way is waited for.

**A job names an Audio instead of a file.** The same, except that nothing was uploaded for it just now, and storage removes the normalised copy after 7 days. If that copy is older than 6 days and new Work is needed, the upload the Audio came from is prepared once more first. A newer decoder may then give another sound, and the job goes on with that one.

**A result arrives.** The first closes the Work and moves every job on that waits for it, all in one transaction: their Sources are rendered, and a job whose files are all there is complete, with its notice. Later copies are refused (`late`). When its Work was cancelled or has failed meanwhile, the result has still been paid for: it closes new Work that was begun for the same sound, if there is any (`accepted`: somebody cancelled and asked again) and its build was not replaced meanwhile; otherwise it is kept as a Recognition for the next job, unless we have one of the same build (`kept`). For a prepare it is the same: the upload's Audio is noted although its job was cancelled. The answer is stored with the Attempt, so a result that is sent again is told the same.

**What a result must be** is checked before it counts: the build that was started, the mode that was ordered, the length of the Audio to within 0.1 s (engines round). Anything else is refused, and the Attempt stays open.

**A file never comes.** The address of a job works for an hour. A loop looks every 30 s for files that nobody has told us about, and after 90 minutes the job expires: a large file that began to come at the last moment has half an hour left. While storage does not answer nothing expires. [tested: `internal/uploads`]

**Somebody asks for captions in another Source.** One question makes the Rendering, and the others find it under way. One that could not be made is tried again a minute later at the earliest, not at every question.

**A job is cancelled.** It stops waiting. The Work stops only if nobody waits for it any more. A Rendering goes on: it takes a moment, and the next who asks for that Source has its file.

**A failure** that another try could mend changes nothing here: Hatchet tries again. One that no try can mend ends its Dispatch. While another copy of the same is under way, that goes on: a GPU copy that has nothing left to spend must not end what a CPU is working on. Without one, the Work or the Rendering has failed, and every job that waits for it. A file that is no good ends its job at once. The caller sees what is wrong with a file as it is, and everything else as `processing_failed`; our own code stays on the Work, the Attempt and the event.

**Rows made one after the other say so.** Times are `clock_timestamp()` and `statement_timestamp()`, never `now()`: that is when a transaction began, and it may have waited for a lock since. "The newest Recognition" would then not be the newest.

**Notices to callers are rows, written in the same transaction as the change they announce.** A sender delivers them afterwards. A crash can delay a notice; it cannot lose one or announce something that did not happen.

**Sending to Hatchet happens after the commit**, by the rules of the next section.

## Sending, and what gets lost on the way

A run starts by a call to Hatchet, which saves it in a transaction of its own. So it can never be part of ours, whichever database Hatchet uses, and the Dispatch row is what remembers the work (record 0003). **[built]** since M1 step 2: `../backend/internal/processing/internal/dispatch/` (sender, reconciler) and `jobs/sending.go` (their moves), and tested against the real Hatchet, except where a line says otherwise.

**One Dispatch, one run.** The Dispatch's id is the run's key in Hatchet: every task is declared with the idempotency key `input.dispatch`, kept for a day. A second start with the same key is refused and names the run that exists, and the sender takes that as its answer [tested: `spikes/hatchet`, 15]. Hatchet stores the key and the run in one transaction (read in its source), so a start that failed gives the key back. So sending again is always safe: after a lost answer, a crash before the run id was written, two senders for a moment, or a call that went on by itself. What must run again on purpose gets a new Dispatch. In Go the refusal is `*client.IdempotencyViolationErr`; the documented helper `IsIdempotencyCollisionError` does not know it. **A key that cannot be made is not refused:** with an expression that does not fit the input, Hatchet starts the run without a key, and a second one beside it [tested]. So each real task is started twice in a test (M1 step 4).

**The sender** sends what is *to be sent*: a Dispatch without a run id that is not stopped and is due. The metric and the alarm count from the moment it became due; for one whose start has failed, from when it was made, because each failure moves the due time on.
- **Stopping** ends the sending and nothing else: whatever ends, fails or cancels the thing it is for stops it in the same transaction [tested in the trial for done and cancelled; its `fail()` forgets it], and an Attempt that is already at work stays wanted for as long as somebody waits. A run that nobody wants any more is cancelled in Hatchet by the sender too, after the commit, also one that started while its Dispatch was being stopped. While Hatchet's API is away that waits, and does not hold up the sending: the worker hears `unwanted` from us in any case.
- **The commit wakes it.** The transaction that stores a Dispatch, or stops one whose run is to be cancelled, also says `NOTIFY`, which Postgres delivers when it commits and drops when it is rolled back [tested]. A round every 10 s is the net under this, not the usual way. Its cost: Postgres lets transactions that say it commit one after the other, 484 a second on our busy server instead of 1,770 (16 at once, measured 12-27). The most we plan for, 60 uploads a second at a peak (`research/orchestrator.md`), is about 300 such transactions, at our estimate of five for a job. Should it ever be too few: say it after the commit, in a statement of its own, and a crash in between costs up to 10 s.
- **Each round first asks whether Hatchet's engine answers, and a failure ends the round.** Eight starts go out at once: 47 a second instead of 12 on our busy server (a start takes about 70 ms there). The next round comes after 1, 2, 4, 8, then every 10 s, and a signal does not bring it forward for as long as nobody answers. When Hatchet did answer, and refused one Dispatch, whoever comes next does not wait for it, and runs are cancelled as always. The wait is the sender's, not each Dispatch's: everything goes out in the first round that succeeds.
- **A Dispatch whose start failed goes behind the others**, so one bad one cannot hold them up. If others went out since and it fails again, the fault is its own: it is due again after a minute, and after the fifth time what it is for fails with `processing_failed`. A start that only got no answer in time counts just as little against it, for its first hour: a slow Hatchet lets some through and not others. After that hour it counts too, or the job would never end: some refusals (`INTERNAL`, `RESOURCE_EXHAUSTED`) Hatchet's SDK takes for a trouble that passes and tries again by itself, and all we ever see of them is that our 10 s are over. Alone in the line, it keeps the alarm ringing. (Tested with a stand-in: we found nothing of ours that the real one refuses.)
- **A start gets 10 s.** Hatchet's SDK does not stop when we do: it goes on for up to 225 s, 5 tries of 30 s and the waits between them (read; 51 s measured with a refused connection). The key makes that harmless, and ending the round keeps it to eight calls a round. Its retries can be switched off only by an environment variable, which we refuse (`code-structure.md`, Settings).
- **One new client after an outage.** The SDK's connection waits up to 2 minutes before it looks again (read; timed with a stand-in). So while Hatchet is away a round only tries to open a connection of its own. When that succeeds, one new client is made, and the reconciler and `/readyz` use it too. The connection has to be a gRPC one: Docker's proxy takes connections for a container that is still starting. This is in the check itself (`CheckEngine`), so a copy of the backend that does not send finds its way back as well, by its `/readyz`. Never one for each round: the SDK cannot close a client, and every one left behind connects again (tried).

**The reconciler** looks every 15 s at each Dispatch that has a run id and is not stopped, and whose Upload, Work or Rendering is still open. A run id means sent, not done: Hatchet can accept a run and then lose it [tested].
- It asks about a run from 30 s after it was sent: right after, Hatchet does not report it yet, which cost the trial 12 needless sends for 5 jobs. It asks for 100 at once, by their keys, which of them are under way. Hatchet's list is read from a copy that lags, so each of the others is asked for by itself (`GetDetails`) before anything is concluded.
- **What it finds:** the run failed for good: what it is for fails, with the code of the last failure that was reported, unless another copy of it is under way. It is unknown, or Hatchet cancelled it, for example because it waited too long in its queue, while somebody still waits: again. (A task that ran too long says so itself, with `timed_out`.) If an Attempt at the same thing is still reporting, nothing, whatever Hatchet says: anything is concluded only when that Attempt has been silent for 2 minutes (a worker reports at least every 30 s: `system-design.md`). Otherwise a lost Hatchet database would have every running job done twice, and every GPU call paid twice (R30).
- **Silence counts only while we could hear.** After the backend or our Postgres was away every node looks silent. So from the first round after a gap of a minute, nothing is concluded from it for 2 minutes.
- **A node that was silent and is back** may work on a Dispatch that was replaced meanwhile. As long as it reports, nothing is sent again and nothing fails, whatever becomes of the newer one; when it falls silent, the newer one is judged, by the last failure that was reported. Only what is wrong with a file ends its job at once: it is wrong for every node. (One gap, left on purpose: when somebody more urgent asks for the same sound in the half minute after an absence of ours, the run of a node at work may be cancelled and done once more.)
- **An error ends the round, and the next goes on behind what brought it.** So a run that can never be asked about keeps nobody else from it, and is asked about again in the round after.
- **Again** means: it stops the Dispatch and stores a new one, due at once the first time, then after 1, 2, 4, 8 minutes, then every 10. The new one knows how many came before it, and after the tenth, about an hour, what it is for fails with `processing_failed`. It never starts a run itself.

**The first result counts, not the newest.** For Work that is the rule above [tested]; prepare and render follow it too. Every change of a state names the state it expects (`UPDATE ... WHERE state = ...`), and when no row changed, somebody else was first.

**Rows stay when they are done**: they say what ran, when and for what cost.

**No transaction waits for anything outside the database**: no call to Hatchet, storage or a provider inside one. An open transaction keeps its Audio locked, and keeps Postgres from cleaning up in every table. As a net under this the backend serves with `transaction_timeout` at 10 s: Postgres then ends the connection, for a transaction left open as for a statement that is too slow, and the pool opens a new one [tested]. `server migrate` opens the database without it: a migration may take longer.

**The loops have connections of their own** (`db.Loop`), beside the pool, whose size is set (`DATABASE_CONNECTIONS`, 20): pgx's default is 4 on a small server. Each loop asks for its lock with `pg_try_advisory_lock` every 5 s, which is also how long a takeover takes (waiting inside `pg_advisory_lock` would run into the time limit). Lock, `LISTEN`, then a first round, in this order, so that nothing stored in between is missed. When the connection ends, the lock goes with it [tested]; an idle one is not touched by the limit [tested]. When the network goes silent and nobody ends it, Postgres does after about 25 s, because these connections ask for it (`tcp_keepalives_*`, and `tcp_user_timeout` for when it was sending a signal): the lock was free 23 s after the cut, 26 s with a signal under way, and without the one or the other still held when we stopped looking [tested]. Its own default is two hours.

## What a Recognition contains

What was heard and nothing that can be looked up: `recognition-format.md`, record 0011. About 2.6 KB per minute of audio, 0.6 KB compressed.

## Versions and corrections

- A better engine does not touch old results. Marking a build `replaced` means its results are no longer reused, so an Audio is redone when someone next asks for it, never all at once.
- To refresh one without uploading again, a job names an existing Audio instead of a file. [proposed]
- **Room for people.** A person's correction is a Recognition too, marked `made_by: person`, and wins over the engine's. Every translation follows from it by itself. Nothing is built for this; the column is there because wrong captions will be reported (R4). [proposed] Format 1 cannot say it yet: its `made_by` asks for an engine, a build and models. Decide how before the first correction is made.

## Sizes, and what follows

Measured on four recordings:

| | per minute |
|---|---|
| A video | 5–14 MB |
| Its audio track | 0.5–1.0 MB |
| Our normalised copy (FLAC, 16 kHz) | 1.0–1.3 MB |
| Recognition | 0.003 MB |

- The normalised copy is **bigger than the original track** and can be remade from it, so it is a working file, removed after 7 days (`storage.md`). What users uploaded is kept (R25).
- Video costs 10–20 times as much to keep as sound. Both are kept all the same (R29); `storage.md` has the bill.
- **Reading events in order** (`GET /v1/events?after=`) cannot go by their id alone: one that is stored a moment later may have a lower id, and a reader who is past it never sees it (tried in the review of step 1). So each event also has its transaction (`xid8`), and only those are shown that are older than every transaction still open [tested: `TestEnds`]. That holds an event back for as long as the longest open transaction in the whole Postgres server: 10 s at most for our own. A database restored from a dump counts its transactions anew: a caller's old place in the list then means nothing, and it reads from the beginning.
- Events are the fastest-growing table: about 12 rows a job. They are one plain table for now. Splitting them by month from the start was the plan until 2026-12-27; it needs something that makes each month's table in time, or nothing can be stored, and it can be had later without a stop: rename this one, make a split one of its name, attach it as the first part. Do it when old months are to be summarised or moved.

## How it was tested

**This code:** `TestManyAtOnce` in `../backend/internal/processing/internal/jobs/together_test.go`. The trial below, with whole jobs: 24 callers and 8 nodes, uploads prepared, recognized and rendered, the same request twice at once, cancels at every moment of a job's life, results sent twice. Afterwards the trial's seven rules and four more. `make check` runs a small one (120 jobs); the size of the trial:

```
cd backend && go test ./internal/processing/internal/jobs -run TestManyAtOnce -trial -count 3 -timeout 60m     # with TEST_DATABASE_URL, as `make go` sets it
```

On 2026-12-27, three runs of that size on this busy server (105 to 145 s each): every rule held. Without the Audio's lock the small one already breaks. What it cannot see, the interleavings that need a hand on the lock, is in `TestWaitingForALock`.

**The trial**, before any of this was built: `../spikes/data-model/`: 24 callers and 8 nodes at once, 2 400 jobs on 60 Audios, with repeated requests, cancellations, forced jobs, late and double results, and 5 sounds that always crash. Afterwards seven rules are checked: every job ended, exactly once, with a Recognition of its own Audio; nothing processed twice without `force` or a cancel; nobody waiting on stopped work; no Work cancelled under someone waiting; a crashing sound tried once. Three runs: all held. The rules are in `model.py`, the tables in `schema.sql`. Not covered: Hatchet itself, and several kinds of output in one job.

```
docker run -d --name projectq-model-pg -e POSTGRES_PASSWORD=x -p 127.0.0.1:15436:5432 postgres:18
cd spikes/data-model && python test.py          # needs psycopg; "nolock" shows it breaking
```

Postgres 18: ids are `uuidv7`, which sort by time.
