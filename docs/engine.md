# The engine: what it imposes, and how it moves here

Read this before touching anything that runs the engine or brings its code over. The reference implementation is `/home/ubuntu/quran_exp/engine1-fork` (its own `AGENTS.md` explains it). It keeps being improved there; check `git log` before relying on a number below.

## What it imposes on the platform

Measured in engine1-fork (`docs/CONCURRENCY.md`, `docs/TIMING.md`, `docs/PLATFORMS.md`) unless marked otherwise.

| Fact | Number | Consequence |
|---|---|---|
| Size of one loaded engine | about 4.5 GB on disk; 3–4 GB RAM on CPU, 6 GB at the peak of a 58-minute file; about 5 GB of GPU memory | Engines stay loaded. Loading per job is never acceptable |
| Memory for all of its models | engine1-fork leaves its third model out, for hard places only, when less than 2.9 GB is free at that moment, and always when its machine or container has less than 10 GB (read). Then the result can have other words: one of four short recordings did under a limit of 4.5 GB, and none without it (12-27) | The same sound must not give other captions because of what else ran on the machine. Until M3 a CPU node gets no limit under 10 GB for each engine; a result made without the model says so in its notes (`third_ear_skipped_low_memory`), and the node in its log. **For M3:** whether the model is there is decided when a node starts, not in the middle of a recording, and two engines on 16 GB are measured with it |
| Start | about 70 s on CPU; on Modal 8–13 s for a whole short job when a snapshot is restored, 37–56 s when it is not (projectq spike, 12-21; engine1-fork quotes 7–9 s) | A new CPU node takes minutes to be useful. On Modal the start is the user's wait: see "How fast it is" in `system-design.md` |
| CPU speed, 4 vCPU | 3 min of audio in 50–67 s; 20 min in about 9.5 min | |
| GPU speed, A10G | 3 min in about 6 s; 20 min in about 47 s | |
| Jobs per process | one: per-job state lives in module globals | One slot = one engine process |
| Best packing | 2 engines per 4 vCPU / 16 GB; 2 per A10G container | |
| Hard recordings | can take several times what their length suggests | Limits scale with length and leave room |
| CPU against GPU | identical on every recording compared directly; rare ones can differ over the whole corpus | Every Recognition says where it was made |
| Burstable servers | a t3 lost 30–60 % of its CPU to throttling | CPU nodes need steady CPU |
| Cost | about $0.04 per hour of audio on Modal at 2 jobs per container, in batch; a container up all day about $34 | A rented CPU server comes to about the same per hour of audio only while it is busy, and is some 10 times slower. CPU nodes pay off because the servers are there anyway (R6) |

## The contract

Three calls, and nothing else crosses the border. The engine knows no job, user, queue, database or cloud.

```python
prepare(file, out)                  -> Prepared       # ffmpeg only: the normalised sound, its hash, length, warnings
Engine(models, device).listen(sound, on_progress) -> Recognition    # the models; loaded once, many calls, one at a time
render(recognition, source, style)  -> Captions       # texts and tables only; about 10 ms
```

- **`prepare` decodes once.** engine1-fork decodes a file in full twice, by two methods (one honours the file's edit list): 22 s each for an hour of audio. Decide from the probe which one applies, then decode.
- **`prepare` belongs to the engine** although it needs no model: how a file is decoded changes what is heard (edit lists, inverted stereo), and the hash is taken from its output (record 0008).
- **`listen` takes no options** (record 0011). One Audio and one build give one Recognition. Following the stop signs of the mushaf, which engine1-fork offers as a switch, would be a `style` of `render`.
- **`on_progress(stage, part)`** is called while it works. The engine knows the size of its work: the sound is heard in windows of 40 s, and about 35 checking passes follow. Today it reports only at the end.
- **Failures** are one error type with a code and `retryable`. Codes a caller may see are in `api.md`.
- **Stopping** is killing its process. It keeps nothing that a kill could damage.
- **Repeatable:** the same sound, build and mode give the same Recognition. Reuse and the parity test both rest on it.

Formats of `Recognition` and `Captions`: `recognition-format.md`.

That rendering apart from listening is sound was checked twice: a result re-rendered from Yusuf Ali to Pickthall was identical to a direct run (one recording), and 102 results stripped of their translation rendered the same in three Sources. The first use of a Source loads its tables in 1.5–2.4 s; three Sources held about 0.9 GB.

## Moving it

1. Freeze engine1-fork at a tag. It is the reference.
2. Move only the runtime (about 60 of its 230 modules) behind these three calls.
3. **Acceptance: no recording worse.** A result can differ and still be correct (R41): another processor, the int8 path or a cleanup can move an end by a few milliseconds, or choose a cut that is just as right. So every difference is classified, as engine1-fork's replays do (`engine1-fork/docs/WORKING_AGREEMENTS.md`, rules 8 and 10), compared through the conversion in `../spikes/recognition-format/`:
   - **same**;
   - **timing only:** beginnings stay exact; small differences at an end are fine, as long as the text does not vanish before its word is finished;
   - **structural:** another verse, word, cut or flag. Each one is read against the audio, and listened to, and judged better, as good, or worse. One worse is a failure.
4. **Selective, not exhaustive** (R41). The experiment already did the heavy lifting, so runs are chosen, not repeated:
   - **while working, a fast set:** the 101 real videos, the QAB excerpts, and the census recordings that cover the classes engine1-fork found hard (`engine1-fork/docs/ISSUES.md`), a few hours;
   - **the full census only at checkpoints:** once when the move is complete, and after each licence replacement;
   - **on this server** (R32): the reference engine is run here once and its results kept, because both sides of a comparison must come from the same machine. Heavy runs go at low priority, preferably overnight, and nobody takes timings meanwhile.
   Then clean up one step at a time, each step checked with the fast set.
5. Models become versioned, checksummed files in object storage.

Accuracy work follows the owner's rules in `engine1-fork/docs/WORKING_AGREEMENTS.md`, wherever the code lives.

## What stays behind

| In engine1-fork | Here |
|---|---|
| Dozens of environment variables as settings | One typed options object per call |
| Per-job state in module globals | State in a job object; separate processes only to contain crashes |
| The engine decides where it runs (`backend.py`, Modal and server code inside it) | The engine computes. Placement belongs to the control plane |
| Translation written while the captions are built | `render`, separate |
| Audio extraction and the preview video inside the engine | Extraction is its own step; there is no preview |
| Hidden caches on disk | Explicit caches with explicit keys |
| One JSON line on stdin / stdout | A typed function call inside the node worker |
