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

1. **The reference is frozen:** engine1-fork at commit `6948987`, copied out of git's reach to `/home/ubuntu/projectq-engine-reference/`, with its results. The README there says how it was made and how to run it again.
2. **First what a comparison needs on the new side:** the runner, the way in for saved output, and the table that takes the place of the translations inside `listen` ("Before the first comparison", below).
3. **Move the runtime behind the three calls, as it is,** `prepare` first, then `listen`, then `render`. "What moves, and where" says what that is. Nothing is improved on the way: whatever comes out differently is a mistake of the move, and is found while the two are still alike. Two things change already now, because without them a difference could come from the machine and not from the code: the third model is always there, and a pass that fails is seen (rows 1 and 2 of "What changes").
4. **Then clean up, one step at a time** (R18), in the order of "What changes, and in which order". Each step is checked with the fast set.
5. **Acceptance: no recording worse** (R41). A result can differ and still be correct: another processor, the int8 path or a cleanup can move an end by a few milliseconds, or choose a cut that is just as right. So every difference is classified, as engine1-fork's replays do (`engine1-fork/docs/WORKING_AGREEMENTS.md`, rules 8 and 10):
   - **same**;
   - **timing only:** beginnings stay exact; an end may move by up to 0.1 s, as long as the text does not vanish before its word is finished;
   - **structural:** another verse, word, cut or flag, or a beginning that moved. Each one is read against the audio, and listened to, and judged better, as good, or worse. One worse is a failure.
6. **Models and tables become versioned, checksummed files** in object storage.

Accuracy work follows the owner's rules in `engine1-fork/docs/WORKING_AGREEMENTS.md`, wherever the code lives.

### How the two are compared

`tests/parity/`: `python -m tests.parity compare REFERENCE NEW` turns both results into Recognitions and lists every difference with its class, its place in the sound and its Arabic. Compared are: words, cuts, times, flags, notes and figures; the hash of the sound `prepare` made, what it says of the file, or why it refused it; the translation of each caption, and whether its Arabic is that of its words; and, when the main model ran, its numbers, which must be equal. **Not yet:** what `render` says beside the texts (whether a review is needed and why, repeats, surahs, how much is recitation). The conversion drops it; it is compared as soon as `render` is here and writes caption files.

The answer is PASSES only when nothing is missing, every recording of the reference counts, all new results are of one build and one set of models on the CPU, and no difference is worse or unjudged. What was not compared stands in the same line; when something was left out on request (some recordings, the texts, the main model) the answer is PASSES IN PART, with an exit code of its own (3). The lists say how long they are, so that none grows shorter unnoticed.

A structural difference needs a verdict in `verdicts.toml`: who gave it and when, which seconds were listened to (all of the place), and why. It is given to that one difference, as the report shows it: when anything about it changes, it is judged anew, and the report shows what is new. Captions with other words or another cut are judged together, with all a viewer would see of them.

Runs are chosen, not repeated (R41), and both sides come from this server (R32). Heavy ones go at low priority, preferably overnight; nobody takes timings meanwhile.

| Recordings | When | From |
|---|---|---|
| **The fast set** (`fast_set.toml` says which and why: 174 recordings, 4.8 hours of sound: the 101 real videos, 18 from real halls, 46 for the hard classes, 9 small files for `prepare`) | after each step | the saved output of the main model, which is two thirds of the time, when the step touches neither sound nor models; else from the file |
| **The census** (514 more recordings, 19 hours; `--census`) | when the move is complete, and after each licence replacement (`licences.md`) | the saved output of the main model |

`render` is compared in Yusuf Ali, the source engine1-fork's results are written in, in every run. The other Sources are compared once, when it moves, against engine1-fork's own rendering of the same results.

### Before the first comparison [proposed]

- **The runner,** `tests/parity/run_package.py`: the package over a list of recordings, resuming like the reference's. For each it keeps what `results.py` reads: the engine's commit (a tree with uncommitted changes is refused), the Recognition or the error, the hash of the sound, the warnings, the captions, the main model's numbers.
- **What each pass did.** It also writes `passes.json` in the reference's form: what each pass changed, and the words after each. The first pass after which the words differ is where the move went wrong; without it, a wrong word at the end is searched through 35 passes. The one file that says in which order the passes run keeps this when it is asked to; the public `listen` does not ask.
- **The way in for saved output.** `listen` is two halves in `listening/`: from the sound to the main model's numbers, and from the sound and those numbers to the Recognition. The public call joins them; the runner may call the second alone, with the numbers the reference kept. Then a comparison of the passes takes a third of the time, and the first half is proven by itself, number by number.
- **Two facts about each word of the Quran instead of the translations inside `listen`:** which punctuation of the inner English reference follows it, and whether it has English of its own. Made once from engine1-fork's tables by a script, into a file that stands with the models (versioned, with a checksum, not in git): it comes from a translation whose rights are not cleared, and is made anew when that one is replaced (`licences.md`).

### What moves, and where [proposed]

Of engine1-fork's 238 modules, 61 can be reached from its pipeline; 9 of those are other engines, Modal, the server link and the preview. The other 52 (11 000 lines) are the runtime. Real runs agree: the fast set loads 51 of them, all but `sentences`:

| Here | From engine1-fork |
|---|---|
| `preparing/` | `audio_extract` |
| the call `listen` itself | `pipeline2` |
| `quran.py`: the words, their numbers and letters, verses that sound alike | `qtext`, `twins`, part of `qdecode` |
| `listening/sound`: loudness, pitch, pauses, the enhanced copy | `periodicity`, `voiceflow`, `enhance`, `hf_features`, `dip_features`, part of `analyze_video` |
| `listening/models`: what each model says of a stretch of sound | `quran_timeline.ctc_logprobs` (main), `ear2` (second), `ear3` (third), the reading model from `analyze_video`, `repair` and `wscore` |
| `listening/likelihood`: how well words fit a stretch | `ctcdec`, `ctcll`, `probe`, `align_spans`, `dtwmatch` |
| `listening/decoding`: from sound to the first words | `retrieve`, `fuzzy`, `qpass`, `qdecode2` to `4`, `analysis2` |
| `listening/passes`: what corrects them, a file per pass, and one that says in which order they run | `repair` (a third of all the code), `complete`, `realign`, `narrative`, `edgecomp`, `quotes`, `slots` |
| `listening/captions`: cuts, times, doubts, notes | `seg2`, `bfeat`, `boundary_data`, `phrases`, `morph`, `tail`, and from `qjson2`: the times of captions and words, the doubts, and the audits that become notes |
| `rendering/` | `translation`, `sahih_split`, `sahih_split2`, `chunks`, `langprofile`, `pivot`, the reading half of `neural_align`, and from `qjson2`: dividing a translation among the captions, closing brackets and quotes, and what is counted from the finished captions (repeats, surahs, how much is recitation, whether a review is needed) |
| `runtime/` | `device`, `threads`, the loading of the models |

Not moved: `sentences` and the stop-sign mode, two options nobody has asked of this system; `memguard`, `backend`, `stage_input`, Modal and the preview, because where an engine runs and how much memory it gets is the node's business; `analyze_video`'s and `analysis2`'s older entry points; every builder of tables, which run once and stay in engine1-fork until a licence replacement needs one.

**What each half needs.** `prepare` and `render` need numpy and ffmpeg, no model library. `listen` needs torch, transformers, onnxruntime, faster-whisper, numba and scipy; scikit-learn only to read one pickled model of 300 trees, which become plain arrays. `listen` needs no translation: the two facts above are all it takes from one.

### What changes, and in which order [proposed]

| | Now | Then | Why |
|---|---|---|---|
| 1 | The third model is left out when less than 2.9 GB of memory is free at that moment, and always on a machine or in a container with less than 10 GB | it is loaded with the others and stays. Whether there is room is decided when a node starts: without it the engine does not start | the same sound, build and mode must give the same Recognition; without that model one of four short recordings had other words (12-27). It costs 2.4 GB that engine1-fork gives back after each recording: two engines on 16 GB are measured with it |
| 2 | A pass that fails is skipped, and only the diagnostics say so; the same when a model fails at certain places | the words stay as they were, the log has the error, and a note asks for a review. In a comparison it is an error | a broken pass would show as slightly worse captions, on some recordings, unexplained |
| 3 | 38 module globals that change while it runs, some of them a recording's state, and caches named by the hash of the sound | one object per recording; read-only tables stay shared | two recordings in one process cannot disturb each other |
| 4 | 118 environment switches read in the runtime | constants with the values in use; the code behind other values goes. Two are left as arguments: the device and the number of threads | they were trials; a deployment cannot change a result by accident |
| 5 | The file is decoded, then probed, and decoded again when its length is not what it declares | probe first, decode once | 22 s for an hour of sound |
| 6 | Tables and the tree model as Python pickles | plain arrays and JSON | loading a pickle runs whatever is in it, and ties it to a library's version |
| 7 | Progress at the end only | a call after each window of 40 s and after each pass | R13 |
| 8 | One file of 3 200 lines, lines of several hundred characters, passes named by a letter | a file per pass, typed, with the reason of each threshold beside it | R18 |

Rows 1 and 2 come with the move, before the first comparison. The reference has neither trouble: a result of it counts only when the third model was there and nothing failed.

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
