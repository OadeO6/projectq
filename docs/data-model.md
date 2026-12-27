# Data model

What we store and the rules that keep it right. Read it before writing anything that touches the database. The core was **[tested]** under concurrency (below); parts marked **[proposed]** were not.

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
| Upload | file received | its key, bytes, type, its Audio, warnings about the file (it was cut short, ...); for a video also where its sound is | Kept, and a video's sound beside it (R25, R29) |
| Audio | distinct sound | hash of the decoded sound, length, key of the normalised copy | Unique on the hash. Shared by all products |
| Work | piece of processing | Audio, kind (`recognition`, later classifiers), engine build, mode, priority, state | At most **one open** per Audio and kind, enforced by the database |
| Dispatch | time we sent a step to Hatchet | the step and what it is for, exactly one of: a job's Upload (`prepare`), a Work with its mode (`recognize`), a Rendering (`render`); priority, Hatchet's run id, when it was sent, whether it was stopped, how often its start failed, how many Dispatches for the same thing came before it, when it is due, the trace it was caused in (`traceparent`, `operations.md`) | Several per Upload, Work or Rendering: sent again, or sent better placed. A prepare belongs to one job, because the Audio, and so any sharing, is only known after it |
| Attempt | `start` of a Dispatch with a new key | the key, the node, the build, its reports | Several per Dispatch: Hatchet tried again, or handed it to two nodes |
| Provider call | paid call to a provider | its id at the provider, the Dispatch and the Attempt that made it, the most it can cost, what it used | Unique on provider and id: this is what the day's spending is counted from (R30). The newest one of a Dispatch still under way is what the next Attempt collects. [proposed: not in the tested spike] |
| Recognition | accepted result | Audio, Work, build, mode, node, key of the file | Never changed once written |
| Rendering | caption file | Recognition, Source, options, renderer version, state, key of the file | The row exists from the moment the file is wanted. Can always be remade |
| Job | caller's request | product, its reference, idempotency key, mode, priority, state, error | |
| Job output | thing a job asked for | kind, options, the Work it waits on, the result it got | A job completes when all of them have |
| Event | change | job or Work, stage, node, attempt, both times | Only appended |
| Engine build | build | version, model checksum, `accepted` or `replaced` | R12 |

## The rules

**Every change to an Audio's Work first locks that Audio's row.** Starting, joining, finishing, failing and cancelling on one Audio therefore happen one after the other; different Audios do not wait for each other. In the test the same code without the lock left 22 of 2 400 jobs waiting forever on work that had already finished, and processed one Audio twice.

**A job arrives and its Audio is known.** In this order:
1. A person's corrected Recognition, else the newest one from an accepted build: done at once, whichever mode made it (R11).
2. This build has crashed on this very sound before: the job fails at once with that code, instead of crashing three more engines. A new build tries again.
3. Open Work for it: join. If the newcomer is more urgent, or wants `gpu` where the Work is on `cpu`, the Work is **sent again** better placed. Whichever copy finishes first counts, and the other is stopped.
4. Otherwise: new Work.

`force` skips 1 and 2.

**A result arrives.** The first closes the Work, completes every job waiting on it, and writes their notices, all in one transaction. Later copies are refused. A result for Work that was cancelled meanwhile is kept as a Recognition: it has been paid for, and the next job for that sound gets it.

**A job is cancelled.** It stops waiting. The Work stops only if nobody waits for it any more.

**Notices to callers are rows, written in the same transaction as the change they announce.** A sender delivers them afterwards. A crash can delay a notice; it cannot lose one or announce something that did not happen.

**Sending to Hatchet happens after the commit**, by the rules of the next section.

## Sending, and what gets lost on the way

A run starts by a call to Hatchet, which saves it in a transaction of its own. So it can never be part of ours, whichever database Hatchet uses, and the Dispatch row is what remembers the work (record 0003). [proposed, for M1, unless marked]

**One Dispatch, one run.** The Dispatch's id is the run's key in Hatchet: every task is declared with the idempotency key `input.dispatch`, kept for a day. A second start with the same key is refused and names the run that exists, and the sender takes that as its answer [tested: `spikes/hatchet`, 15]. Hatchet stores the key and the run in one transaction (read in its source), so a start that failed gives the key back. So sending again is always safe: after a lost answer, a crash before the run id was written, two senders for a moment, or a call that went on by itself. What must run again on purpose gets a new Dispatch. In Go the refusal is `*client.IdempotencyViolationErr`; the documented helper `IsIdempotencyCollisionError` does not know it.

**The sender** sends what is *to be sent*: a Dispatch without a run id that is not stopped and is due. The metric and the alarm count from the moment it became due.
- **Stopping** ends the sending and nothing else: whatever ends, fails or cancels the thing it is for stops it in the same transaction [tested in the trial for done and cancelled; its `fail()` forgets it], and an Attempt that is already at work stays wanted for as long as somebody waits. A run that started while its Dispatch was being stopped is cancelled when its id arrives.
- **The commit wakes it.** The transaction that stores a Dispatch also says `NOTIFY`, which Postgres delivers when it commits and drops when it is rolled back [tested]. A round every 10 s is the net under this, not the usual way.
- **Each round first asks whether Hatchet's engine answers, and the first failure ends the round.** The next comes after 1, 2, 4, 8, then every 10 s, and a signal does not bring it forward. The wait is the sender's, not each Dispatch's: everything goes out in the first round that succeeds.
- **A Dispatch whose start failed goes behind the others**, so one bad one cannot hold them up. If others went out since and it fails again, the fault is its own: it is due again after a minute, and after the fifth time what it is for fails with `processing_failed`. Alone in the line, it keeps the alarm ringing.
- **A start gets 10 s.** Hatchet's SDK does not stop when we do: it goes on for up to 225 s, 5 tries of 30 s and the waits between them (read; 51 s measured with a refused connection). The key makes that harmless, and ending the round keeps it to one call a round.
- **One new client after an outage.** The SDK's connection waits up to 2 minutes before it looks again (read; timed with a stand-in). So while Hatchet is away a round only tries to open a connection to its address. When that succeeds, one new client is made, and the reconciler and `/readyz` use it too. Never one for each round: the SDK cannot close a client, and every one left behind connects again (tried).

**The reconciler** looks every 15 s at each Dispatch that has a run id and is not stopped, and whose Upload, Work or Rendering is still open. A run id means sent, not done: Hatchet can accept a run and then lose it [tested].
- It asks about a run from 30 s after it was sent: right after, Hatchet does not report it yet, which cost the trial 12 needless sends for 5 jobs. It asks for many at once, and once more by itself (`GetDetails`) for each that is missing, because Hatchet's list is read from a copy that lags.
- **What it finds:** the run failed for good: what it is for fails. It is unknown, or Hatchet cancelled it, for example because it waited too long in its queue, while somebody still waits: again. (A task that ran too long says so itself, with `timed_out`.) If an Attempt of it is still reporting, nothing: it is sent again only when that Attempt has been silent for 2 minutes (a worker reports at least every 30 s: `system-design.md`). Otherwise a lost Hatchet database would have every running job done twice, and every GPU call paid twice (R30).
- **Again** means: it stops the Dispatch and stores a new one, due at once the first time, then after 1, 2, 4, 8 minutes, then every 10. The new one knows how many came before it, and after the tenth, about an hour, what it is for fails with `processing_failed`. It never starts a run itself.

**The first result counts, not the newest.** For Work that is the rule above [tested]; prepare and render follow it too. Every change of a state names the state it expects (`UPDATE ... WHERE state = ...`), and when no row changed, somebody else was first.

**Rows stay when they are done**: they say what ran, when and for what cost.

**No transaction waits for anything outside the database**: no call to Hatchet, storage or a provider inside one. An open transaction keeps its Audio locked, and keeps Postgres from cleaning up in every table. As a net under this the backend serves with `transaction_timeout` at 10 s: Postgres then ends the connection, for a transaction left open as for a statement that is too slow [tested]. `server migrate` opens the database without it: a migration may take longer.

**The loops have connections of their own**, beside the pool, whose size is set: pgx's default is 4 on a small server. Each loop asks for its lock with `pg_try_advisory_lock` every 5 s, which is also how long a takeover takes (waiting inside `pg_advisory_lock` would run into the time limit). Lock, `LISTEN`, then a first round, in this order, so that nothing stored in between is missed. When the connection ends, the lock goes with it [tested]; an idle one is not touched by the limit [tested].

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

- The normalised copy is **bigger than the original track** and can be remade from it, so it is a working file, removed after a day. What users uploaded is kept (R25).
- Video costs 10–20 times as much to keep as sound. Both are kept all the same (R29); `storage.md` has the bill.
- Events are the fastest-growing table: about 12 rows a job. They are split by month from the start, so that old months can be summarised and moved without touching the rest. [proposed]

## How it was tested

`../spikes/data-model/`: 24 callers and 8 nodes at once, 2 400 jobs on 60 Audios, with repeated requests, cancellations, forced jobs, late and double results, and 5 sounds that always crash. Afterwards seven rules are checked: every job ended, exactly once, with a Recognition of its own Audio; nothing processed twice without `force` or a cancel; nobody waiting on stopped work; no Work cancelled under someone waiting; a crashing sound tried once. Three runs: all held. The rules are in `model.py`, the tables in `schema.sql`. Not covered: Hatchet itself, and several kinds of output in one job.

```
docker run -d --name projectq-model-pg -e POSTGRES_PASSWORD=x -p 127.0.0.1:15436:5432 postgres:18
cd spikes/data-model && python test.py          # needs psycopg; "nolock" shows it breaking
```

Postgres 18: ids are `uuidv7`, which sort by time.
