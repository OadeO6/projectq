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
| Dispatch | time we sent a step to Hatchet | the step and what it is for, exactly one of: a job's Upload (`prepare`), a Work with its mode (`recognize`), a Rendering (`render`); priority, Hatchet's run id, how often sending failed and when to try next, the trace it was caused in (`traceparent`, `operations.md`) | Several per Upload, Work or Rendering: sent again, or sent better placed. A prepare belongs to one job, because the Audio, and so any sharing, is only known after it |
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

**Sending to Hatchet happens after the commit.** A Dispatch without a run id was not sent; the next section says who sends it, and when.

## Sending, and what gets lost on the way

A run starts by a call to Hatchet, which saves it in a transaction of its own. So it can never be part of ours, whichever database Hatchet uses, and the Dispatch row is what remembers the work (record 0003). [proposed, for M1, unless marked]

- **The commit wakes the sender.** The transaction that stores a Dispatch also says `NOTIFY`, which Postgres delivers when it commits and drops when it is rolled back. The sender listens on the connection that holds its lock, so a job accepted by any copy of the backend wakes the one that sends [both tried on Postgres 18, 2026-12-26]. It also looks by itself every 10 s: that is the safety net, for a signal that came while it was reconnecting, not the usual way.
- **A run id means sent, not done.** Until the Upload, Work or Rendering it is for has ended, the reconciler goes on comparing it with Hatchet, which can accept a run and then lose it [tested].
- **The first result counts, not the newest.** For Work that is the rule above [tested]; prepare and render follow it too. Every change of a state names the state it expects (`UPDATE ... WHERE state = ...`), and when no row changed, somebody else was first.
- **While Hatchet is away, nothing is sent.** The sender asks the engine's health check before each round. What waits goes out in the first round after Hatchet is back. Otherwise every try would leave a call behind: Hatchet's SDK does not stop when we stop waiting, and goes on for up to 5 tries of 30 s (51 s measured, with a refused connection).
- **When one Dispatch fails although Hatchet answers**, it is tried again after 3 minutes, longer than the SDK can still be at it by itself, then after twice as long each time, up to 30 minutes. The third failure in a row is an alert. A run that Hatchet does not know is sent again at once the first time, then with the same waits. A run sent twice does no harm to the result, but two nodes may work on it at once.
- **Rows stay when they are done**: they say what ran, when and for what cost. An index over only the rows without a run id keeps the sender's question cheap however many there are.
- **No transaction waits for anything outside the database**: no call to Hatchet, storage or a provider inside one. An open transaction keeps its Audio locked, and keeps Postgres from cleaning up in every table. As a net under this, the backend's connections set `transaction_timeout` to 10 s: Postgres then ends the connection, for a transaction left open as for a statement that is too slow, and leaves idle connections alone, the listening one too [tried, as above]. Migrations and backups set their own.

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
