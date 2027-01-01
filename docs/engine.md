# The engine: what it imposes, and how it moves here

Read this before touching anything that runs the engine or brings its code over. The reference implementation is `/home/ubuntu/quran_exp/engine1-fork` (its own `AGENTS.md` explains it). It keeps being improved there; check `git log` before relying on a number below.

## What it imposes on the platform

Measured in engine1-fork (`docs/CONCURRENCY.md`, `docs/TIMING.md`, `docs/PLATFORMS.md`) unless marked otherwise.

| Fact | Number | Consequence |
|---|---|---|
| Size of one loaded engine | about 4.5 GB on disk; 3–4 GB RAM on CPU, 6 GB at the peak of a 58-minute file; about 5 GB of GPU memory | Engines stay loaded. Loading per job is never acceptable |
| Memory for all of its models | engine1-fork leaves its third model out, for hard places only, when less than 2.9 GB is free at that moment, and always when its machine or container has less than 10 GB (read). Then the result can have other words: one of four short recordings did under a limit of 4.5 GB, and none without it (12-27) | The same sound must not give other captions because of what else ran on the machine. Until M3 a CPU node gets no limit under 10 GB for each engine; a result made without the model says so in its notes (`third_ear_skipped_low_memory`), and the node in its log. **For M3:** whether the model is there is decided when a node starts, not in the middle of a recording, and two engines on 16 GB are measured with it |
| Memory to begin a recording | engine1-fork refuses one, once it has decoded the sound and before any listening, when the recording needs more in all, the engine's own share included, than what is free at that moment and what the engine has in memory (`tools/memguard.py`: 1.15 × (3.3 GB + 0.7 + 0.025 a minute)). For an engine that is wholly in memory that means 1.3 GB free for 30 s of sound, 1.9 for 20 minutes and 3.0 for an hour. Of one that was swapped out, that much more must be free: on 2026-12-29 3.1 GB were not enough for 12 s of sound (it needed 4.6, and had these and 1.4 of its own). It calls that `audio_too_long` | It says nothing of the recording. The CPU node says "this node has too little memory: a recording waits for some" in its log, asks again every 30 s for 10 minutes, and then the Attempt fails as `engine_failed` and is tried again. Only after three of these does the job fail, as `processing_failed`. One that has waited may still be heard without the third model: that one needs 2.9 GB (the row above) |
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
prepare(file, sound, track, longest) -> Prepared      # ffmpeg only: the normalised sound, its hash, length, warnings
Engine(models, mode, build).listen(sound, on_progress) -> Recognition  # the models; loaded once, many calls, one at a time
render(recognition, Sources(folder)[id]) -> Captions  # texts and tables only; about 10 ms
```

- **`prepare` writes two files:** `sound`, the normalised sound as FLAC, and `track`, a video's own sound, copied as it is (R29). It makes both because both open what a stranger sent, and the rules for that stand in one place (below, "`prepare`, as it is now"). A track that cannot be copied is no failure, because the video itself is kept: then there is no file, and a warning. `longest` is the longest accepted recording in milliseconds (R26).
- **`prepare` belongs to the engine** although it needs no model: how a file is decoded changes what is heard (edit lists, inverted stereo), and the hash is taken from its output (record 0008).
- **`Engine` is loaded once, and is whole or not there.** `models` is the folder with its list of checksums, `mode` is `cpu` or `gpu` (below, "On a GPU"), and `build` is the commit of the engine, for `made_by`: the package cannot know it, and the worker does. All four models are loaded at once. If a file is missing or damaged, or there is no memory for one, the engine does not start. It needs the package's extra `listen`, or `listen-gpu`, and is imported when somebody asks for it, so the light worker does without those libraries (1.4 GB).
- **`listen` takes no options** (record 0011). One Audio and one build give one Recognition. Following the stop signs of the mushaf, which engine1-fork offers as a switch, would be a `style` of `render`: it gets that argument when somebody asks for a second one.
- **`on_progress(stage, part)`** is called while it works, from the same thread. `part` goes from 0 to 1, or is `None` where nobody knows it. The stages: `acoustic`, the main model on the whole sound, two thirds of the time, told after each window of 40 s; `decode_repair`, the search for the first words, without a part, and then the 42 passes, told after each; `captions`. They are the contract's names (`known_stage` in `node.schema.json`). When the passes find a verse that nobody had looked for, `decode_repair` begins again, once. Whoever is told must not raise an exception: it would be taken for a failure of the engine.
- **Failures** are one error type, `EngineError`, with a code and `retryable`. Codes a caller may see are in `api.md`. What went wrong on this machine is `internal` and retryable, and never a verdict on the file: a verdict ends the job for good.
- **Stopping** is killing its process, with all that it has started (its process group). It keeps nothing that a kill could damage, and it starts nothing in a session of its own: that would outlive the kill, and hold its pipes open.
- **Repeatable:** the same sound, build and mode give the same Recognition, on processors of one kind. Reuse and the parity test both rest on it. Between kinds it is nearly true [measured on 2026-12-31]: on Modal's processors, most of them without AVX-512, 424 of 1,875 answers of the reading model were other texts than on this server. Of the 93 recordings concerned 84 had the same final words and times, 7 only other times (three of them by 0.5 to 1.2 s), and 2 one word less. The second model (`int8`) matters in three of the 688 recordings, as far as is known, and only on AMD: `prayer-baqarah-yasin` (family 25, model 1, which most of Modal's machines are, and model 17) and `video-f8f8b9a9` (model 17), where a pass then asks the reading model about sound that it does not ask about here, and `fatir-b4` (model 17), where the second model's text lets a pass put in three words of 35:16 that it leaves to a later one here, and they get other times, by up to 1.2 s [`fatir-b4` on 24 machines, 2027-01-01: the same on AMD model 1 and on three kinds of Intel; builds ca699e1 and 0d373fe]. These three were found with the reading model's answers taken from the reference, so the two counts are of different things; `fatir-b4` is in both. With `--kept` the second model answers by itself, so a comparison on other processors can show this. Nothing of the kind is known of our own code. Family and model do not say everything: this server (Intel family 6 model 85) does not offer the VNNI instructions for whole numbers, and Modal's machines of the same model do [read on 2027-01-01, on 11 of them]; whether a text depends on that is not known. Of 120 of Modal's ordinary machines 11 had this model, and it cannot be asked for. So all servers of one role have one kind of processor, and the models are only held against the reference on this server (`deployment.md`, "One kind of processor per engine role").

Formats of `Recognition` and `Captions`: `recognition-format.md`.

That rendering apart from listening is sound was checked twice: a result re-rendered from Yusuf Ali to Pickthall was identical to a direct run (one recording), and 102 results stripped of their translation rendered the same in three Sources. Now that it is moved, every caption file of the fast set is the same (below, "`render`, as it is now").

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

`tests/parity/`: `python -m tests.parity compare REFERENCE NEW` turns both results into Recognitions and lists every difference with its class, its place in the sound and its Arabic. Compared are: words, cuts, times, flags, notes and figures; the hash of the sound `prepare` made, what it says of the file, or why it refused it; the translation of each caption, and whether its Arabic is that of its words; and, when the main model ran, its numbers, which must be equal. What a caption file says beside the texts (whether a review is needed and why, repeats, surahs, how much is recitation) is not in its answer: `render` makes that of nothing but the words, cuts, doubts and notes compared here, and that it does so as engine1-fork does is held by `captions`, below.

The answer is PASSES only when nothing is missing, every recording of the reference counts, the results of each side are of one build and one set of models in one mode, and no difference is worse or unjudged. What was not compared stands in the same line; when something was left out on request (some recordings, the texts, the main model) the answer is PASSES IN PART, with an exit code of its own (3). The lists say how long they are, so that none grows shorter unnoticed.

**The reference may also be an earlier run of our own engine,** for `compare` and for `steps`: then the question is what a change to it did, a licence replacement for example. Nothing is excused then, `break` is looked at too (told, not judged: no caption shows it), and the two runs are of one mode. Across modes the main model's numbers are not compared, because a GPU and a processor never give the same ones to the bit, and the answer says so; all else is.

A structural difference needs a verdict in `verdicts.toml`: who gave it and when, which seconds were listened to (all of the place), and why. It is given to that one difference, as the report shows it: when anything about it changes, it is judged anew, and the report shows what is new. Captions with other words or another cut are judged together, with all a viewer would see of them.

Runs are chosen, not repeated (R41).

**Where the tests run [the owner's instruction, 2027-01-01, R42]: on Modal, on a GPU.** That holds for the comparison after each licence replacement and for the fast set with our own models. It takes the place of "never run whole-corpus sets on Modal" (rule 15 of engine1-fork's working agreements) for these tests.
- **On this server only what needs the CPU itself:** how a CPU node behaves, or whether int8 on the CPU gives the same. That means a few chosen recordings, and never a whole set (R42). Such a run goes alone and in the background; nobody takes timings meanwhile.
- **Only the Modal profile in `engine1-fork/modal_settings.json`** (`second`).
- **At most $10 a day, all runs together** (R30). Say before each run what it will cost, and after it what it did. A full run of about 700 recordings on a GPU was about $1.60 to $2.
- **No container stays up between runs** (R27). Deploying what the tests need is covered by the instruction; anything else on Modal is asked first.
- **A GPU may answer a little differently than a CPU.** Such differences are judged by the classes above (R41), like all others. The program for it, and what it costs: "On a GPU", below.

| Recordings | When | From |
|---|---|---|
| **The fast set** (`fast_set.toml` says which and why: 174 recordings, 4.8 hours of sound: the 101 real videos, 18 from real halls, 46 for the hard classes, 9 small files for `prepare`) | after each step | the saved output of the main model, which is two thirds of the time, when the step touches neither sound nor models; else from the file |
| **The census** (514 more recordings, 19 hours; `--census`) | when the move is complete. After a licence replacement those recordings that it can touch: `licences.md` says for each which | the saved output of the main model |

`render` is compared by itself, because it needs no model: `python -m tests.parity captions` gives it the Recognitions of the reference and holds whole caption files against those that engine1-fork makes of the same ones (`tests/parity/render_engine1.py`), in every Source. Nothing may differ. In Yusuf Ali, the Source the reference's results are written in, they are held against the results themselves as well. To the recordings come 156 made-up recitations, which take every verse of the Quran in captions of one word to thirty, and go back, leave words out and cross from verse to verse more often than any reciter; and others of nothing but the 15 verses that engine1-fork cuts off (below), each recited once or twice, whole or in part, in every way without a gap inside a caption. It is run again when `rendering/` or the tables change. Its quick sister is `packages/engine/tests/test_divisions_kept.py`: 118 small recitations made by chance, with the captions they had when all of this was the same. Of 407 small changes to the code they notice 351; of the rest, those that can change a caption are noticed by `test_dividing.py`. How the tables are read and put together is held by `test_render.py`.

`prepare` can be compared alone, because it needs no model: `python -m tests.parity prepare REFERENCE` runs it over the files now, 7 minutes at low priority beside the census, and holds the sound, the warnings and the error codes against the reference's.

`python -m tests.parity steps REFERENCE NEW` follows both engines on each recording, step by step: what `prepare` made and told of the file, the main model's numbers for it and for the clearer copy, whether it was searched a second time, and the words after each of the 45 steps after them. It names the first step that differs, and how; whatever comes after it only follows from it. A step that the new engine did not keep is a difference (1), also the last one. What the reference cannot say is named in the answer, with the exit code 3: the numbers that it did not keep, and for the recordings where it read the sound that its words left over, whether it then searched again. Only when every step of every recording was compared and is the same it ends with 0. What comes after the last step (the passages, cuts, times, doubts and notes) is for `compare`.

### `prepare`, as it is now [tested 2026-12-27]

All 174 files of the fast set give the hash, the warnings or the error code of engine1-fork. It is written anew, with the four rules for strangers' files (`security.md`) in its structure instead of around it:

- **Every call that opens an upload has the list of formats and protocols.** Only one module starts ffmpeg and ffprobe, and it has no way to open an upload without the list.
- **A file is blamed only for what is certain.** A tool that is killed, missing, asked to stop, or without memory or room on the disk is our trouble, and so is anything unforeseen. Found with ffmpeg 6.1.1: asked to stop, it ends with 255, like after an error; without memory for a thread it can end like after a broken file, or wait for ever; and ffprobe, with a few narrow amounts of memory, breaks off its answer without a word of why, or blames the codec. So what a tool says is read while it works, it is ended at the first word of such trouble, and half an answer is none; where the codec is blamed, ffmpeg is asked, which needs more memory than ffprobe and says so when it has too little. Given less and less memory, 1 MB at a time through the whole range in which it matters (278 to 460 MB, 182 steps), a video gave the right sound 108 times and `internal` 74 times, and nothing else.
- **The upload is read through once before a tool opens it.** When a disk fails in the middle, ffmpeg takes that for the end of an Ogg or AAC file: 17 and 32 s of 60 came out, without a word (tested with a `read` that fails halfway). It costs the time of one reading, and what was read stays in memory for the tools.
- **What a file holds decides, not what it declares.** The samples come through a pipe and are counted: one more than the longest accepted recording has, and ffmpeg is ended. Nothing is written before that. A video's own sound may not come out larger than twice the video and 1 MB: a table can name one piece again and again.
- **A sound is heard when the file says that it is played,** as in a player. ffmpeg by itself leaves out the silence before a sound that begins late, and that of a piece that is missing in the middle, and every caption after it would come too early by as much. So `prepare` reads the clock of the file (`preparing/clock.py`) and puts the silence in after the decoding, from 50 ms on. The decoding is not touched: where there is nothing to put in, the samples are ffmpeg's own.
  - **It asks when each decoded block is played, and counts its samples.** The lengths that a file gives of its packets are rounded to a millisecond in Matroska, and made up in other files: added up, they put a silence 4.4 s too early after 280 s of AAC, and made 16 s of silence out of an Opus file whose blocks change their length.
  - **There is never more silence than the clock is ahead of the sound.** At a jump the sound catches up with the clock, and so with what was lost little by little before it. The jumps are not added up: a recorder that counts whole milliseconds falls behind and sets itself right, again and again, and that would have made 34 s of silence in an hour.
  - **A jump that is taken back was none.** One damaged byte can set a single packet hours ahead, or a whole cluster of 5 s of a WebM, for which the time stands once. Of the last cluster nothing after it says that it was wrong: a silence that never was is put in before the last seconds, or the file is refused as too long. In an MKV or a WebM the silence is told when the file says how long it is; an MP4 says that only by the same times, and nothing is told. A clock that is set back takes nothing away, and one that stands still, races, or runs more than 5 % off is not believed: nothing is put in for it, also no late start and no pause.
  - **An edit list is followed here, and not by ffmpeg,** when it holds one stretch of sound, perhaps after a silence, and ffmpeg gave another amount of sound than it says. (A longer list is left to ffmpeg, and told.) The list says by the clock of its track when to begin and when to end, and the piece is cut out by samples: a gap before the cut holds none, and one that the cut goes through counts for what is left of it. Where the clock runs slow, the list ends before the sound does, and the rest is heard all the same: no word is lost for a clock. (To look whether ffmpeg had followed the list, and else to cut by samples alone, put a clip 2 s early that was cut out after a gap of 2 s.)
  - **What it is not sure of it says, instead of handling it** (the owner's bar of 2026-12-29: no viewer sees captions that are shifted without a warning; not that every file's clock is followed exactly). What the clock and the sound are apart is counted for every block, also where the clock is not believed. From 1 s on it is told as `sound_out_of_step`, unless it is taken back within 6 s, which is a damaged piece of the file; and the backend marks the job for review (`api.md`). Not looked at is the clock of a plain MP4 whose edit list is as long as its sound: that is nearly every MP4, and it would cost one more reading of each. So are files whose clock is not read with confidence, whatever it says: an edit list with more in it than a silence and one stretch, an Ogg with pictures, pictures so damaged that ffprobe gives up, and over 500 blocks a second. Some of these files are right all the same, and told without need. Which files these are, and when they are to be handled: `plans/later.md`.
  - **Left as it is, below 1 s:** a clock that runs a little faster or slower than the sound is followed until the next gap, and no word is torn for it. So the words come early where single packets were lost, by 2 % when it is 1 in 50, as they always did; early by the pauses of less than 50 ms between clips that were joined (0.6 s after 20 of 30 ms); and late where each clip's sound is a little longer than its pictures (0.3 s after 24 clips).
  - **An Ogg file is taken as ffmpeg reads it,** because it may hold several recordings, each with a clock that begins anywhere. Its clock is read, and a gap is told but not put in. MP3, and AAC, FLAC and WAV by themselves, have no clock.
  - **A missing piece is told all the same** (`audio_shorter_than_declared`), as far as the file says how long it is.
  - Tried first and given up: ffmpeg's own filters for this (`aresample=async=1:first_pts=0`). They begin anew wherever a sound changes its form, and filled again from zero: two joined MP3s came out twice as long, and so did one with a single damaged byte. They also believed every jump. Found by the review, on files that were right before.
- **Declared silence is counted before it is made.**
- **Of several sounds ffmpeg takes one, and `prepare` asks it which.** That stream, by its number, is measured, compared, decoded and copied. We choose nothing: a rule of our own that imitated ffmpeg's (the default, then the most channels) was tried and refused good videos whose default sound is empty, because ffmpeg looks first at which of them holds anything. ffmpeg's answer does not depend on the pictures, so it also holds when these are damaged and ffprobe gives up. Tried on 247 made files with two or three sounds, their channels, marks, late starts and emptiness mixed at random, 139 of them with one damaged byte: where plain ffmpeg gives a sound, `prepare` gives the same one (with the silence before it that an edit list declares), and where it refuses, ffmpeg gives none either (since then one MKV with a damaged structure was found that ffmpeg decodes and both engines refuse). The text in which ffmpeg says it also quotes the file, and a language or a tag's name may imitate ffmpeg's lines: only the last such line counts, and nothing is quoted after it.
- **The copied track holds the sound and nothing else that the video tells:** no title, no comment, no place, no chapters, no subtitles. It keeps its late start, or the captions would not fit it; for that MP3 and FLAC are put into an MP4, because their own files cannot say it, and so is Opus that begins late; other codecs go into a QuickTime file then. Vorbis has only Ogg, where a player that hears it alone may begin with its first packet and pass over a gap. Plain samples (PCM) with a gap go into an MKV, because ffmpeg loses it in a MOV; when they begin late as well, a player that hears the MKV alone may begin with the first packet. It is kept only when it can be heard: ffmpeg puts some codecs into a MOV file, says that all is well, and cannot read them again.

It warns with these codes: `audio_shorter_than_declared`, `audio_very_short`, `stereo_out_of_phase`, and two which engine1-fork has not: `track_not_copied` and `sound_out_of_step`.

**What it asks of whoever calls it:**

- **A process of its own.** It has no limit on its own time, and killing the process is the way to stop it. The tools end with it: the kernel kills them when the thread that started them ends. What is left is what stands half written under `sound` and `track`: the caller gives them a folder and removes it.
- **`prlimit` and `setpriv`** (util-linux) in the image beside `ffmpeg` and `ffprobe`, all found through `PATH`.
- **Limits of the caller hold for the tools too, and must not be tighter than theirs.** Each tool gets 4 GB of addresses, and the one that copies a track as large a file as said above. When a hard limit of the caller is lower (`RLIMIT_AS`, `RLIMIT_FSIZE`), the tool cannot be started and every such file ends as `internal`, whatever is in it. A caller that wants less memory uses a container's limit: a tool that is killed by it is `internal` too, and tried again. `prepare` holds the sound in memory once, and twice while silence is put into it: its process needed 142 MB for an hour of it, without silence. Reading the clock comes on top: 15 MB for an hour of AAC, 135 for one of the shortest blocks that Opus has, and 365 for the worst file that is still read, with a jump after every third block (measured 2026-12-29).

**Kept on purpose:** one damaged byte in the table of an MP4 (`stts`) can make ffmpeg ask for absurdly much memory, and say "Cannot allocate memory" at every try. That cannot be told from a full machine, so such a file ends as `internal` after its tries, and not as `not_audio`.

Where it answers otherwise than engine1-fork, on purpose. No file of the fast set is among them. Such files were made and given to both; what engine1-fork does without ffmpeg or without memory was read in its code:

| File or moment | engine1-fork | Here |
|---|---|---|
| A format that is not on the list (AVI, WMA, AIFF, MPEG-TS, a playlist) | its sound | `not_audio` |
| Longer than the longest accepted recording | its sound | `too_long` |
| No such file, a folder, no ffmpeg, a probe of over 2 minutes | `file_not_found`, `not_audio`, `tool_missing`, `probe_timeout` | `internal`, retryable; for the time, the caller's limit |
| ffmpeg is killed or without memory while it compares the two channels, or looks into the file | goes on: as if the channels were in order, or the file no audio | `internal`, retryable |
| A video whose pictures are so damaged that they cannot be opened | `not_audio` | its sound |
| A sound so damaged that it cannot be opened | `not_audio` | `decode_failed` |
| A table that asks for absurdly much memory | `not_audio` | `internal`, retryable (above) |
| A video with several sounds, where the one that is heard is not the first | the first is measured: whether its channels cancel each other, and whether something is missing | the one that is heard |
| Sound that begins late in an MKV, a WebM or an MP4 written in pieces; a piece of sound that is missing in the middle of one of these, or of a plain MP4 | every word after it comes too early by as much | the silence is there, and the words come in time |
| An MP4 whose sound track has a clock of 0 units a second | a crash | what ffmpeg makes of it |
| An MP4 whose sound begins late, and that begins with a rare box (`uuid`), or lost so much of its end that its last track is cut, or has several sounds, or has an edit list that claims more entries than it has | the words come too early: its edit list is not read | they come in time |

Seen, and kept as it is:
- A track that says "length unknown" by the largest number is taken at its word, and warned of as broken off.
- A file whose language or tag names hold the words of a trouble of ours ("Cannot allocate memory") on a line of their own ends as `internal`. Nobody writes that by accident, and it costs three short looks.
- Of some damaged AAC files ffmpeg gives slightly other samples every time. Such a file is another Audio each time it is prepared: its Recognition is not reused, and nothing worse.

### `render`, as it is now [tested 2026-12-29]

`rendering/`. All 170 recordings of the fast set that were not refused give engine1-fork's caption files, field by field, in Yusuf Ali and in the other Sources (`plans/README.md`, M3 step 5, has the numbers).

- **What does not depend on the captions is computed once, for every verse, before anything is rendered.** To divide a verse, engine1-fork computes how well each Arabic word explains each word of the translation: from a dictionary that it learned from the whole translation, from word by word meanings, from a second translation that lies along the Arabic already, from what a parser says of the sentence, for some languages from a language model. It does so when a verse is first shown, from 250 MB of pickled tables for each Source. But no caption changes any of it. So `tests/parity/make_sources.py` lets engine1-fork's own functions compute it for all 6,236 verses, and `render` finds plain numbers. Everything that looks at the captions, which is what decides a cut, was moved as it is.

  | For each Source | engine1-fork | Here |
  |---|---|---|
  | Memory | about 250 MB | 3 MB, and what is looked at of a 50 MB file |
  | To load it | 1.5 to 2.4 s | 0.1 s |
  | A recording of a minute or so | about 13 ms | about 8 ms |

  All of these of processor time. The light worker reads the text of the Quran (4 s) and all Sources (0.1 s each) once, at its start, and checks the sums of all files (7 s for the 625 MB of 13 Sources). With its libraries that is about 17 s; on a server that is short of processor time it took over two minutes.
- **The Sources are a folder**, made like that of the models and checked by the same function: `sources.json` with the checksum of each file, and its own checksum as the name of the set. Here it is `/home/ubuntu/projectq-engine-sources`; what is in it says `make_sources.py`. A Source that is there keeps its sums when another one is added, so that damage is noticed; tables of another reference or another version of the maker do not go into the same folder (`made_by.json`). It is not in git, because of the rights in the translations (`licences.md`). It holds the 13 Sources that engine1-fork may show without asking (its `translation_sources.json`); which of them a caller may ask for is the backend's `sources.json`.
- **No language has code of its own.** What is known of a language, such as which words cannot end a caption, is in the Source's `about.json`.
- **A new Source, or one of the replacements of `licences.md`, is a new folder of tables.** The programs that learn them are still engine1-fork's (`tools/build_translation.py`), and run there first.
- **A caption file says `renderer: "1"`** (`RENDERER` in `light.py`), and its name in storage too, so that none is taken for one of engine1-fork's (`0`). It goes up when the same Recognition would give another file, whether the code changed or a table.

**Mended, after the move had been compared:** engine1-fork gives an Arabic word 8 words of a translation at most, so the end of a very short verse with a long translation was shown nowhere. In Yusuf Ali all of 102:1 read "The mutual rivalry for piling", and 68:20 ended in "(whose fruit had…)", which stands so in a result of the census. Here the last word of a verse goes along with all that is left, in each recitation that has that word (`Known.recited_to`). In one that stops before it, engine1-fork's division is the better one and stands: with that end kept for the missing word, 85:3 in Persian showed only "…" for its first word. It concerns 15 verses, in six of the 13 Sources: 68:20 and 102:1 in Yusuf Ali; 81:7, 83:9, 83:20, 89:10, 94:7 and 101:9 in Russian; 55:64, 85:3, 92:7 and 92:10 in Persian; 56:10 in French, 77:4 in Hindi and 26:60 in Spanish. For some of them nothing at all stood there, or only "…". The comparison gives engine1-fork that end too, in the same recitations (`to_the_end` in `tests/parity/render_engine1.py`, one function; all else in it is as it is), and then its captions are ours to the letter there as well. `python -m tests.parity captions` finds the verses by the cause, and is wrong when they are others than these 15. engine1-fork still has the fault.

Seen, and kept as it is: a caption that shows the end of one verse and the beginning of the next keeps its first division when only one of both verses was divided anew, so that words may stand in two captions or in none, in one of the 15 short verses a whole clause (made up from 2:29 and 2:30 in Yusuf Ali: "and of" of "and of all things He hath perfect knowledge" is shown nowhere). None of the more than 14,000 captions of the fast set and the census is one. The repair is small: `passes.py` would keep the new division of every part, also where it is the old one.

### The main model, as it is now [tested 2026-12-27]

`listening/models/main.py`. 21 recordings of 0.6 s to 18 minutes give the reference's numbers to the bit.

- **They do so only as the reference ran, compiled and with two threads.** With four threads nearly every row differs, by up to 0.004. The plain model differs by up to 0.05, with one, two or four threads (five recordings; the most likely letter was the same in every row). engine1-fork has seen differences of 0.001 turn a close decision. So neither is a setting: the threads are set each time it hears, and where torch would go on uncompiled without a word, the engine fails.
- **It is compiled for ranges of length, five in all,** each when the first sound of that length comes: from 1.28 s up (as is every window of a longer recording), from 0.42 s, from 0.21 s, from 0.105 s, and below that. That needs a C++ compiler. Torch keeps the result in a cache on the disk (21 MB, in `/tmp` unless `TORCHINDUCTOR_CACHE_DIR` says otherwise). Measured on this shared server at low priority:

  | | from 1.28 s up | each shorter range |
  |---|---|---|
  | on a machine that has never done it | 130 s | 70 to 75 s |
  | in a new process, with the cache | 40 s | 12 to 14 s |

  So on a node that starts fresh the first recording waits two minutes longer, and the first sound under 1.28 s, which hardly holds a word, once more. **For the node (M3 step 6 and M4) [proposed]:** it lets the main model hear a made-up sound of 2 s before it says that it is ready, and the cache lies on a volume that outlives the container.
- **Another processor gives slightly other numbers,** and two of the models then write other texts in places ("Repeatable", above). All of this was measured on one kind (Intel Xeon 8259CL). Intel's library is told to use the AVX-512 instructions without the newer ones for whole numbers, as in engine1-fork. Nothing checks whether a processor has them, and the compiled code is made for the processor it runs on. So before a new kind of machine takes work, the six recordings of M3 step 6 go through it (`plans/README.md`; `deployment.md`, "One kind of processor per engine role"). The setting is read once, at the library's first product: a program that has used torch before it imports `listening` comes too late with it.
- **The process gets an environment of its own,** as for `prepare`: torch and the libraries around it follow dozens of variables.

### The third model, as it is now [tested 2026-12-30]

`listening/models/third.py`, 2.4 GB. It hears words in halls with loudspeakers that the other two do not, and takes about a second for each second of sound. So it is asked only about parts of a recording, by a few passes after the last round, and never about a whole one: `with_early_words_later` and `with_missing_words`, to find words, and `without_what_was_never_said`, `without_more_that_was_never_said` and `with_words_only_read`, to share a stretch among words of which it is known that they are there (`share_time`). They ask about 240 s in ten minutes of sound at most, and not where the main model writes four letters a second or more, because it hears well there.

- **It is loaded with the other models and stays** (row 1 below).
- **One second more on both sides** of what it is asked about, in times of 0.1 s, and windows of 30 s with 28 s from one to the next, as for the second model (`models/windows.py`).
- **Its numbers are rounded to 16 bits,** as engine1-fork kept and used them.
- **One function of the library is replaced:** its own builds a table of all pairs of rows in each layer. If a later version of the library places the rows in another way, the engine does not start.
- **Tested without its weights,** beside engine1-fork's own code (`ear3`), with a made-up net in both: thirteen made-up sounds of 0.5 to 95 s gave the same measures of the sound and the same numbers, to the bit, and the rows are placed the same.
- **And with them,** on this server (`heard_again`, 2026-12-30): all 21 stretches about which the reference asked it in five recordings (`luhaidan-haqqah`, `section_1`, `video-newr4f5d`, `r28_held_2__pa_mosque`, `ho2__repabab_dev_01__pa_mosque`) have the same numbers, to the bit. Those runs took up to 3.7 GB.

### On a GPU [tested 2027-01-01, on an A10]

With `mode="gpu"` the models run as in engine1-fork's GPU mode (`listening/models/device.py`, `loaded.py`):

| Model | On a GPU | Why |
|---|---|---|
| main, third | there, in 32 bits, not compiled, one window at a time | newer cards reckon with fewer bits by themselves (TF32); with that a noisy recording got another caption (engine1-fork, round 24) |
| reading | there, as `float32` | with 16 bits it wrote other texts on one kind of card than on another, and lost words (engine1-fork) |
| second | on the processor, as `int8`, as in the other mode | on a GPU it changed the words of 3 of 729 recordings for the worse (engine1-fork) |

Without a GPU the engine does not start: the processor in its place would give other numbers under the name of the GPU. Otherwise than in engine1-fork, how well letters fit a stretch is still reckoned on the processor, with the same code as in the other mode.

- **It repeats itself to the bit.** The fast set ran twice, on other machines of the same kind (A10, Intel family 6 model 106), the second time with the new `read_as.json`, which changes nothing in it: all 170 recordings that can be heard had the same numbers of the main model, and the same after every step. So between two runs on a GPU every difference comes from what was changed. On another kind of processor the second model may still write other texts ("Repeatable", above), so each result names its card and its processor, and `compare` tells when they are of two kinds, or when one side does not say.
- **The main model is the same as on the CPU, but for the last digits:** in 864,373 rows of 170 recordings none has another letter as the likeliest, and no probability is off by more than 0.005.
- **The words are nearly the same as engine1-fork's on the CPU.** Of 358 recordings (170 of the fast set and 188 of the census) 343 have the same words in the same order, 33,860 words for 33,868. The captions are the same in 304 of the 362, with the 4 that are refused; in 4 only ends moved a little, and 54 differ in more: mostly another cut, or a word that begins elsewhere. Most of them part where the reading model is asked, which writes other texts in 32 bits than as `int8`. engine1-fork saw the same with that setting, in seven hall recordings by name; all seven are among ours.
- **Three hall recordings show another verse than the CPU does** (read, not yet listened to): `minshawi-luqman-4min`, 105.8 to 111.2 s, 31:5 in the place of the end of 31:6; `fatir-b4`, 220.5 to 227.2 s, 35:22 where the CPU has 35:21; and `prayer-baqarah-yasin`, four times 29:45:16-17 ("of Allah is the greatest") where the CPU has nothing, probably the "Allahu akbar" of the prayer. In three noisy copies of one recording (`dev__s_abdul_basit_murattal_051__noise5`, `__noise10` and `__reverb_light`, at 60.2 s) 51:19 stands for 1 to 2 s where the CPU has 51:20 already; there the GPU looks right by the text. In one more, `dev__s_abdul_basit_murattal_023__talk_bg`, 23:63 stays up from 140.6 to 144.3 s, where the CPU goes on to 23:64. Before a GPU works for users, these are to be judged by ear (`plans/later.md`).
- **The first of them is no fault of the GPU's code but a near-tie in the search:** our engine on the CPU, given the main model's numbers of the GPU and all else of the reference, finds 31:5 there too; with the reference's own numbers 31:6 (`first_search.py` and its output, in `/home/ubuntu/projectq-engine-new/near-ties`). The two sets of numbers differ by 0.002 at most. So in such a place any small change may turn the verse, on a CPU as well. The others were not looked into.
- **How fast, and what it costs:** three engines side by side on one A10; they keep 7 to 8 cores busy. Four such machines heard the fast set, 4.8 hours, in 1,029 s of their time together, and were billed at $0.54; three heard 7.7 hours of the census in 909 s, for about $0.45. A fifth of the bill or less is for the time before they begin.

### The first words, as they are now [tested 2026-12-27]

`listening/decoding`; `first.py` says in which order. What comes out is all that the sound says clearly by itself. The passes that follow complete and correct it.

1. **Which verses could it be?** The main model's letters are looked up in the whole Quran, once by consonants (`retrieval.py`) and once by all letters (`candidates.py`). The two formulas before a recitation are found here too, and hidden from what follows.
2. **What was recited, if it was of these?** The numbers are read again as if only these verses existed (`search.py`), and the result becomes passages with times (`stretches.py`).
3. **Which surah is it?** If nearly all words are of one, the search is made again among its verses. Where the two readings differ, the sound decides, and where it cannot, the surah (`prior.py`, `compared.py`). Whole verses are looked for in sound that no word explains (`spotted.py`). Here the second model is asked, where the main one is not sure (`likelihood/evidence.py`).
4. **Was much of it not understood?** Then the main model hears a copy without echo and noise, unless the sound is plainly talk (`again.py`, `sound/enhanced.py`).
5. **Times and places:** no word goes on into a pause or is held longer than anybody holds it (`times.py`); a verse that stands in several places of the Quran is the one that its neighbours show (`labels.py`).

**Compared** from the main model's numbers that the reference kept, over the whole fast set (build 2702637): on all 149 recordings that can be compared there are the same words, with the same times (`steps`). In 4 of the 149 neither engine finds a word. Not compared are the 21 recordings that engine1-fork may have decoded a second time (16 of these are the same all the same). 4 files are refused, with the same codes. The second model's numbers were the same to the bit on the 15 recordings where they were compared. It took 29 minutes for 288 minutes of sound, without the main model, at low priority on a busy server. The code changed after that build in names, in a condition that could never hold, and in what the review asked for: no input is known on which it would give other words, and the next run says so or not.

**What `steps` cannot show** is for `tests/parity/side_by_side.py`, which runs parts of engine1-fork beside ours on the same input. It needs no model. It ends with 0 only when nothing differs and every part had something to do:

| Call | What | State |
|---|---|---|
| `words` | the rules for times and places, the passages and the likely surah, on made-up words, half of them from verses that sound alike | no difference in 5,000 cases, each of the six rules with 306 to 3,931 of them to change (12-28) |
| `readings` | one reading of two, whole verses, and the words of a clearer copy, on real readings with words lost and exchanged at random | no difference in 1,427 to 1,440 cases for each of the four, 226 to 1,186 of them changed (12-28) |
| `passes` | each pass, on such readings and made-up answers of the models that write words | the first ten: no difference in 500 cases (seeds 21 and 22, 12-29), of which D changed 32, B 386, W 262, U 239, S 27, O 40, R 96, G 85, LF 2 and E 207. The first twenty-one: none in 100 (seed 41, 12-30), where C changed 12, K 3, H 16, X 1, Q 12, V 0, F 47, M 35, T 20, N 19 and NP 2. All forty-two and the passages: none in 40 (seed 61, 12-30), where FR changed 14, F2 1, Qv 2, J 1, Y 1, L 22, alike 3, Z0 3, P 1, RA 1, foreign 4, SW 12, Ls 2, skip 2, readers 3, QW 1 and the passages 2, and GB, Z, FV, inside-word and surah-open had nothing to change. The 48 measures between two words, the captions and the notes: the same in 38 of these 40. In the other two the comparison had handed the two engines different passages; that is mended, and 30 more (seeds 71 to 73, 12-31) showed no difference in any of 47 kinds |
| `rounds` | whole recordings from what the reference kept, up to the first words and through each pass: for the 21 recordings with a second round and all with a clearer copy. Also the samples of the copy, and all that is measured of the sound | not run yet in this form. Its forerunner was ended in the eleventh of 23 recordings, because the server was short of memory: in the ten before it the first words and the measures of the sound were the same, and the copy in two of four (below) |

**Four differences that all these runs had missed** were found by a review that read both engines side by side and ran them on cases made for one line each (12-30). All four are mended, each with its case as a test: K at exactly 0.12 s for a word (942 of 3,988 cases near that limit differed, now none), S and GB where a word gets time back, and F where two words begin in one pause (32 of 59, now none). Since then `passes` also compares what a word carries for later passes: the time that it gave and took, and a breath inside it.

`readings` ran on a tree with changes that were not committed yet, `words` on build 2f50962.

**The clearer copy differed in the sign of zeros [found and mended 12-28].** For `video-1624e6bb` and `video-4b2a04d8` it had other bytes than engine1-fork's. No sample had another value: where a recording is silent, the copy has zeros, and some of ours were `-0.0` (890 of 42,937, and 206 of 51,887). engine1-fork writes the copy to a file of 16 bits and reads it again, and there is no `-0.0` there. With the sign gone both are the same to the byte. No word can have depended on it.

Each threshold stands beside its reason where engine1-fork's code or documents give one, and where nobody knows it, that is said.

Otherwise than in engine1-fork, on purpose:

- **What fails is known.** There, an error in the second model or while the clearer copy is made was written to the log, and the recording went on without it. Here trouble of the machine (no memory, no file, a model that gives no answer, or torch while it measures a sound) ends the attempt: the same sound must give the same words, whether memory was short or not. Any other error in the clearer copy or in a pass leaves the words as they were before it, is written to the log, and is kept by its name (`failures.py`), so that a sound on which it always fails still has its captions. The result then has the note `correction_failed`, which asks for a review and does not say what failed: that is in the log. In a comparison it is an error.
- **The reading model never draws a text at random** [12-31]. Where its first text goes round in circles, or it is not sure of it, its library throws that away and draws others at random, up to five times. engine1-fork lets it, and nobody sets a seed, so its own text of such a place is chance: `luhaidan-haqqah`, 29.88 to 54.72 s, read five times in one process, gave five texts. A seed is no help, because the library uses it once for each of its threads: set before each of three readings, it gave three texts. So ours keeps the first text (`temperature=0`). Over all 688 recordings 33 of 7,865 readings had drawn, in 25 recordings. With the first text in the place of each, 24 of the 25 had the same words and times at last; in `luhaidan-fatir-4min` one word begins 0.58 s later, and it did so with the drawn texts too, on that kind of processor. 18 of the 33 first texts repeat themselves, and no pass believed one. (Run on Modal, build 4b61631.) `heard_again` differs where the kept text was drawn.
- **The second model is a part of the engine,** not an option that is off when a file is missing.
- **The tables are made from the text when the engine starts** (3 s), not read from pickles. They were the same, entry by entry.
- **The Arabic is Tanzil's** (decision 0012), in the folder of models as `quran.txt`, so that its checksum is part of the set's name. All 77,429 words have the letters that engine1-fork's text gave them, and all verses the same twins.

**What it asks of the node:** the search and the likelihoods are compiled at their first use (numba, 23 s) and kept in `NUMBA_CACHE_DIR`, which belongs on the volume beside the cache of the compiled main model. The sound beside the words, which three passes ask for up to eleven times a round, is found in one sweep: 0.14 s of processor time for three hours of sound (19,636 words, 6,866 stretches), where engine1-fork needs 19 s each time and ours needed 59 s until 12-30.

### The passes, as they are now [the first round compared 2026-12-30]

`listening/passes`; `order.py` says which there are and in which order they run. Each has one kind of mistake to look for. The first twenty-one run once for each round of listening, and the others once at the end. The last column is of engine1-fork, over the whole fast set:

| Pass | In engine1-fork | What it is for | Recordings it changes |
|---|---|---|---|
| `without_leaps` | D | a short leap back without a breath: the words that were missed there | 3 |
| `with_words_in_gaps` | B | sound without a word: a repetition, a new beginning, words that were lost | 77 |
| `with_read_words` | W | sung sound without a word: what the reading model writes of it | 47 |
| `with_whole_units` | U | the first or last word of what is said in one breath | 62 |
| `with_joined_words_split` | S | one long word through a pause that is two | 8 |
| `with_words_alone` | O | one to three words alone between two breaths | 3 |
| `with_half_read_words` | R | a word that is half read, where there is room for it | 11 |
| `with_sung_words` | G | a long sung stretch, by how far the right words stand out | 17 |
| `without_lone_fatiha` | LF | `al-hamdu` after a basmala that was the name of letters | 2 |
| `with_edges_complete` | E | words between two passages and beyond their edges | 24 |
| `with_openings` | C | what is said before a recitation: the isti'adha, the basmala, the letters that open a surah | 16 |
| `with_words_passed_over` | K | one to three words that are missing in one flow | 11 |
| `with_lost_edges` | H | the first or last words of a chain, by how much likelier they make the sound | 15 |
| `with_cut_words` | X | a word that the beginning or the end of the recording cuts in half | 4 |
| `without_words_too_fast` | Q | words that are there faster than anybody recites | 14 |
| `without_leaps_on` | V | a leap on in a verse and back again: the words that were misread | 1 |
| `without_speech` | F | speech that shares phrases with the Quran | 11 |
| `without_doubles` | M | one word that is there twice | 49 |
| `with_own_sound` | T | a word that was left hardly any time | 51 |
| `without_overlaps` | N | two words over one sound | 6 |
| `at_likely_places` | NP | a phrase that sounds the same in several places of the Quran | 3 |
| `with_time_given_back` | GB | the time that a new word took from the one beside it, when the new one is gone again | 2 |
| `without_unproven_fragments` | FR | a few words of a verse that stand alone and are not heard | 5 |
| `without_words_in_formulas` | F2 | words in the sound of the basmala or the isti'adha; and phrases once more, by the words that follow them now | 2 |
| `with_quoted_verses` | Qv | a verse that somebody quotes in a talk, by the letters that the main model writes | 3 |
| `with_early_words_later` | J | words that were laid too early, squeezed before a long sound without any | 1 |
| `with_surahs_from_the_first_word` | Y | the first words of a surah after its basmala | 3 |
| `with_missing_words` | L | words that are missing in a verse and that the second or the third model hears | 19 |
| `without_look_alikes` | alike | a word between two others that is not the one the text has there, but sounds like it | 0 |
| `without_what_was_never_said` | Z0 | words that are too fast, or lie where no word can be, and that nobody hears | 7 |
| `with_repeats` | P | a clause that is said again, found by its sound | 2 |
| `without_more_that_was_never_said` | Z | as Z0, once the words are held to the pauses | 1 |
| `with_joins_read_again` | RA | words of a verse that are not in order, where words were left out or a recording was cut | 4 |
| `without_words_of_other_surahs` | foreign | a few words of another surah in a recitation of one surah | 2 |
| `with_swallowed_words` | SW | three to twelve words that the one beside them was laid over | 3 |
| `with_words_by_room` | Ls | one to four words that nobody hears, where the sound has room for just them. They get a note | 3 |
| `with_words_left_out` | skip | one or two words that the reciter left out. They are shown, with a note | 6 |
| `with_words_only_read` | readers | words that the main model does not hear at all and both models that write words write | 2 |
| `without_unheard_quotations` | QW | words that were added to a quotation in a talk and are not heard | 2 |
| `with_formulas_in_verses` | FV | the end of 16:98 or 27:30, which was taken for a formula | 3 |
| `without_words_in_words` | inside-word | a word inside the sound of another one | 2 |
| `without_unannounced_surahs` | surah-open | the beginning of a surah that a pass added where no basmala is said | 1 |

What they share is written once: `recording.py` (what is known of the recording and what several passes ask of its words), `runs.py` (which words, one after the other, stand in a stretch), `readings.py` (what the two models that write words made of a part, each part read once), `texts.py` (a written text among the words of the Quran), `likelihood/spots.py` and `likelihood/fit.py` (how well letters fit a stretch), `likelihood/leaping.py` (which of some words a stretch holds, when words may be left out), `judged.py` (how likely the reading model finds given words beside known ones), `hearing.py` (how well given words stand out in what the main, the second or the third model hears of a stretch, and where they are), `retrieved.py` (the passages that the letters of the whole recording show), `whole_verses.py` one folder up (which verse a text is, if it is a whole one).

**The second round** (`recited.py`, `named.py`). When the first round is over, its words are held to the pauses, and what is left of the sound without a word is looked at. Of each stretch of 2 s or more in which the main model hears letters, the reading model writes the text. If that is a verse, or a few that resemble it, and one of them was not among those that the words were looked for, the whole recording is searched again with these added, and all passes run again on what comes out. Only the last round counts. What was learned of the recording stays: the surah, whether it is talk, the clearer copy, and what the models wrote of its parts. In the fast set 21 recordings were looked at like that. The passes at the end get the words as `at_likely_places` left them, not held to the pauses (engine1-fork's `clamp`, our `outside_pauses`): that is done again after them.

`with_whole_units` notes what time it takes from the word beside a new one (`Given`), and `with_time_given_back` needs it.

**How they are compared.** `steps` follows each of them in `passes.json`. Where there was a second round, both engines keep the steps of that one only. A time of the reference may be ours rounded up or down: numpy rounds 217.295 up, and Python rounds it down. `run_package --kept REFERENCE` puts what the models said for the reference in the place of the models, so it needs none of them but in one case: what the second model reads for a doubt (LF, and E from three missing words on) was never kept. With `--without-models` such a recording counts as failed, and does not ask. `side_by_side.py passes` and `rounds` give each pass of both engines the words that engine1-fork's pass before it left.

**All forty-two, over all 688 recordings** (2026-12-31, build a93954b, and again 4b61631): the same words, with the same times and found by the same pass, after every step, in the 684 that can be heard. The other 4 are refused, with the same codes. engine1-fork's numbers and texts stood in the place of the models. With `temperature=0` (408fdbf) it is the same but for `prayer-baqarah-yasin`, which cannot be compared on the processors that it ran on (above, "Repeatable"). From the files with only our own models, nothing from the reference: `video-bfa92a09` and `section_1`, the same after every step, with the same numbers of the main model.

And with the models themselves, asked again about the very parts that the passes ask about (`heard_again`): the second model and the reading model wrote and judged the same for `video-c9fa606b`, `video-5000a54a`, `video-newr4f5d`, `ho2__s_ghamadi_062__mp3_24k` and `t__x_diban-sad_0`, 92 answers of all kinds, none of them different.

**What is left at last** is made into passages (`recited.py`, `passages_of`). A single word that is too short goes. A basmala is the first verse of the first surah where that goes on, and the end of 27:30 after its other words. And a passage that the search missed is put in if the letters that the main model wrote show it, one after the other (`rescued.py`). That is for somebody who holds every word for seconds.

`without_look_alikes` changes nothing in the fast set; for it there are only made-up words.

**Less to go by** [from the reference, 688 recordings]. Four passes changed one recording each:

| Pass | The recording | What it did |
|---|---|---|
| `V` (a leap on and back) | `dev__s_abdul_basit_murattal_051__talk_bg`, 146.0 to 147.6 s | three words of 51:25 became the one that was missed there |
| `J` (words read, laid anew over a held stretch) | `fresh__mujawwad_dev_01`, 47.4 to 55.1 s | the same three words, up to 3.4 s later |
| `Z` | `taraweeh-mid4`, 150.8 to 155.2 s | three words of the first surah went |
| `surah-open` (a surah that begins without its beginning) | `prayer-baqarah-yasin`, 245.5 to 260.1 s | six words that G had put in went |

Each gets made-up words that give it more to do, as the others. And three functions that never ran in the fast set:

- `skel_ambiguous` is called from nowhere in engine1-fork, only from a script for a trial. It does not move.
- `held_ends` runs only when a pass of `complete.py` has refused the copies of a verse that is said many times. It is moved (`_with_held_ends` in `repeats.py`), and no test holds it yet.
- `rescue_keeps` runs only when the search has found next to nothing and a whole verse is laid over the sound. The same.

### Whole results, as they are now [compared 2027-01-01]

All that `listen` says of a recording, and the texts that `render` makes of it in Yusuf Ali, are engine1-fork's on all 688 recordings of the fast set and the census, 4 of which both refuse: words, cuts, the times of captions and words, doubts, quotations, notes, figures, Arabic and English (`run_package --kept --sources`, then `compare`; build 315ef6a, and 0d373fe for `prayer-baqarah-yasin`). Nothing differs but one text on purpose, that of 68:20 in `t__x_badri-juz-tabarak_0`, whose end engine1-fork loses ("`render`, as it is now"). It was held together a second time, on build ca699e1, by a script that shares nothing with `tests/parity`: the same in 683 recordings with 14,166 captions, 62,874 words, 369 doubts and 100 quotations, but for that text.

- **Where:** on Modal, on AMD processors and a few of Intel, and on this server the three that depend on the processor ("Repeatable", above): there they are the same. On AMD `prayer-baqarah-yasin` cannot be compared.
- **What it does not cover:** the models, whose answers were the reference's ("How they are compared", above, says what is known of them); recordings longer than 18 minutes; and other Sources than Yusuf Ali on our own Recognitions (`render` was compared in all 13 on those of the reference).

- **How time and memory grow with the length** (2027-01-01, build 0d373fe, one machine of Modal with two cores, made-up recitations with the models' answers made up too, so this is our own work without the models): 18.8 minutes took 46 s, and 88 minutes 169 s. Most of the time grows with the length. Eight passes still grow with its square, `without_overlaps` most (0.9 s, then 20 s); together they took 43 s of the 169, which would be about three minutes of a three-hour recording. The memory was 1.1 GB from the start, 1.3 to 1.5 GB with 18.8 minutes and 3.2 GB with 88: it grows as fast as the length or faster. So three hours, which have not been run, may take 5 GB or more beside the 5 GB of the models (`plans/later.md`, on room for a recording).

### The captions, as they are now [compared 2027-01-01]

`listening/captions`, from the passages to all that `listen` says of a recording (`captioned.py`), still with the engine's own numbers of the words. `listening/recognised.py` makes a Recognition of it: names for the numbers, and whole milliseconds, in steps of 10 as engine1-fork writes them. `duration` is that of the main model's rows of 20 ms, as there. `listening/listener.py` is the way from the sound and the models' answers to there, and `listening/engine.py` puts the real models and a file in front of it.

- **Where a caption ends** (`cuts.py`). Always at the end of a verse or a formula, at a leap, at a pause of 0.9 s and between two words that are 5 s apart. At a pause of 0.5 s too, unless one word would be left alone, and so where a word begins suddenly after a dip that is no pause (`attack.py`: a recording that was pressed together, or a held vowel that is taken up again). A gap of 1.5 s between two words is mostly a held vowel, and ends a caption only where the trees say so too. Between these the cuts are chosen together, so that the whole is most likely. Two things speak for a cut: 300 trees that learned where people cut (`likely.py`), from 48 measures of the voice and the text between two words (`between.py`), and how many words the captions of people have.
- **What the English says of it:** the trees ask which punctuation follows a word, and a caption whose words all lack English of their own is avoided. Both come from `words.json`, no text.
- **How likely a caption ends after each word** is kept with it (`break`, `recognition-format.md`), so that captions can be cut again without the sound: 1 where one always ends, and else what the trees say, less between a verb and the noun that belongs to it, 0.999 at most. engine1-fork reckons the same and does not write it; `side_by_side` holds the two together.
- **When a word and a caption are on the screen** (`edges.py`, `times.py`). A caption stays until its last vowel is over, and for half of the pause after it, 0.6 s at most.
- **Doubts** (`doubts.py`): letters that hardly fit the sound, a short piece that stands elsewhere in the Quran too, and words that are faster than anybody recites.
- **Notes** (`notes.py`): words that are missing between two captions or at the edge of a verse, sound without a caption, words that were inferred or left out, quotations.

**What holds the rules.** Each rule for where a caption ends and how long it stays has a test in `test_captions.py` that fails without it, and so has each limit that decides between two outcomes there; for the quotations they are in `test_quotations.py`. The many single limits that only shift a bar a little (in the doubts, the notes, the likeness of two sounds and most passes) have none: `side_by_side` holds them against engine1-fork as long as that is there. After that a change to one of them has to be held against our own accepted results: the reference's kept answers of the models, replayed by `run_package --kept` with the old build and the new one, and compared by `steps` and `compare` [proposed].

The trees are `cuts.npz` in the folder of models: plain arrays, made by `tests/parity/make_models.py` from engine1-fork's pickle. They give its answers to the last digits (`cut_model.py`): on 20,000 made-up rows at the very limits that they ask about, and on the real measures of 55 recordings (2,306 places).

**A verb is not torn from the next word when they belong together,** unless the trees are sure of a cut or the reciter breathes there (`is_bound`): its subject, its object, or after a verb of saying the noun that is said. The pairs are `bound.json` in the folder of models, one mark for each word, from MASAQ's grammar since 2027-01-01 (`data/grammar/README.md`; what it changed: `licences.md`, "The replacements of three tables"). **What was tried and refused:** marks before subjects alone (three captions of 218 recordings read worse), and a mark after every verb of saying ("if they desist not from what they say" / "a grievous penalty will befall", 5:73, and "bear with what they say" / "and remember", 38:17, lost a good cut). Before, the pairs came from engine1-fork's table of Arabic grammar, subjects only. That table has no licence for us, so it was tried whether the rule can go [counted 2026-12-30]. engine1-fork was made to cut again without it (its own switch `QURAN_TIGHT=0`, on the kept words, no model). 119 recordings of the fast set have such a pair in a verse. In 63 of them, the shorter ones (691 captions, 119 pairs), two captions end elsewhere. Two agents read both and found both worse; no person has looked at them, nor listened. So the rule stays, and the count was ended there:

| Recording | With the rule | Without it |
|---|---|---|
| `jaber-nisa`, 26.0 to 32.7 s, 4:102 | `… لَهُمُ ٱلصَّلَوٰةَ` / `فَلْتَقُمْ طَآئِفَةٌ مِّنْهُم …` | `… لَهُمُ ٱلصَّلَوٰةَ فَلْتَقُمْ` / `طَآئِفَةٌ مِّنْهُم …`: "let stand" / "a party of them" |
| `t__s_alafasy_059__tempo150`, 0.1 to 10.2 s, 59:18 | `… وَلْتَنظُرْ نَفْسٌ` / `مَّا قَدَّمَتْ لِغَدٍ …` | `… وَلْتَنظُرْ` / `نَفْسٌ مَّا قَدَّمَتْ لِغَدٍ …`: "and let look" / "a soul to what it sent ahead" |

### Before the first comparison

- **The runner on a GPU** [built 2027-01-01], `tests/parity/on_modal.py`: the one below, on rented machines of Modal, with the results brought here. It says the price first and begins only with `--go`; it refuses a run that could cost more than $10 or that its machines could not finish; a machine ends its engines before its own time is up, so that what is done is not lost; nothing stays there afterwards. The code is the last commit, and the small files of the folder of models go along, so that another table needs no upload. What lies in Modal's storage says its docstring.
- **The runner** [built], `tests/parity/run_package.py`: the package over a list of recordings, one process, resuming like the reference's. It goes through the package's own `listen` (`Listener`). For each recording it keeps what `results.py` reads: the Recognition, and with `--sources` the texts of its captions in Yusuf Ali, as `render` gives them. `compare` lets our text be longer in the verses whose end engine1-fork loses (above, "`render`, as it is now"). The engine's commit is the last one that changed the engine or its libraries; a tree in which they are changed and not committed is refused, and so are a folder with results of another commit or other models, an engine imported from elsewhere, and libraries in other versions than `uv.lock` names. Switches for the libraries in somebody's shell do not reach them, but for the one that says where numba keeps its compiled code. A failure of the engine is no result: the others go on, and it is tried again at the next start.
- **The first half of `listen`** [built], from the sound to the main model's numbers: above, "The main model, as it is now".
- **The models are a folder** [built] with names of our own, `models.json` with the checksum of each file, and that file's own checksum as the name of the set (`made_by.models`). The name is given only after every file was read and is the one listed (5 s for the main model): a damaged one is loaded without a word. `tests/parity/make_models.py` makes it; here it is `/home/ubuntu/projectq-engine-models-5`. The four models (`main`, `second`, `third`, `reading`) are links to engine1-fork's files. From projectq's own copies of Tanzil's texts come `quran.txt`, the two spellings `spelling.json` and `read_as.json`, and the notice that belongs beside them, `tanzil.txt`; and of `data/grammar/` the marks `bound.json` with whose they are, `grammar.md`. From the frozen engine1-fork's data, until they are replaced (`licences.md`): `words.json` and `cuts.npz`. An older one, `projectq-engine-models-3`, has both spellings and the marks from engine1-fork; the base run on a GPU was made with it. The reading model needs a list of tokens that engine1-fork does not have beside it: its library takes the one of openai/whisper-tiny, from the network the first time. Here it is a file of the folder, and without it the engine does not start.
- **Two facts about each word of the Quran instead of the translations inside `listen`** [made]: which punctuation of the inner English reference follows it, and whether it has English of its own. They are `words.json` in that folder, 285 KB, made by the same script. Not in git: it comes from Saheeh International, which is in copyright (`licences.md`), and is made anew when that one is replaced. Tried on the frozen engine1-fork: thirteen recordings, 272 captions, with nothing but this table in the place of the inner reference and with another translation on show, gave the same words, cuts, times, doubts and notes as the reference (tested 12-27). So `listen` takes nothing else from a translation.
- **The way in for saved output** [built]. The second half of `listen` takes the sound and the main model's numbers. The runner's `--kept REFERENCE` gives it those that the reference kept, also for the clearer copy, with what the other models said, and `steps` then says that the models were not compared, nor the samples of the copy; only that both engines made one, and that it is as long. Without it the numbers for the copy are kept beside the main ones, and are a step of their own. Results with and without it do not go into one folder.
- **What each pass did** [built as far as the engine goes]. The runner writes `passes.json` in the reference's form: the words after each step, for `steps`. `corrected` in `passes/order.py` shows them to whoever watches; the public `listen` tells only how many are done.

### What moves, and where [proposed]

Of engine1-fork's 238 modules, 61 can be reached from its pipeline; 9 of those are other engines, Modal, the server link and the preview. The other 52 (11 000 lines) are the runtime. Real runs agree: the fast set loads 51 of them, all but `sentences`:

| Here | From engine1-fork |
|---|---|
| `preparing/` | `audio_extract` |
| the call `listen` itself | `pipeline2` |
| `quran.py`: the words, their numbers and letters, verses that sound alike | `qtext`, `twins`, part of `qdecode` |
| `listening/sound`: loudness, pitch, pauses, the enhanced copy, how alike two sounds are | `periodicity`, `voiceflow`, `enhance`, `dtwmatch`, part of `analyze_video` |
| `listening/models`: what each model says of a stretch of sound | `quran_timeline.ctc_logprobs` (main), `ear2` (second), `ear3` (third), the reading model from `analyze_video`, `repair` and `wscore` |
| `listening/likelihood`: how well words fit a stretch | `ctcdec`, `ctcll`, `probe`, `align_spans` |
| `listening/decoding`: from sound to the first words | `retrieve`, `fuzzy`, `qpass`, `qdecode2` to `4`, `analysis2` |
| `listening/passes`: what corrects them, a file per pass, and one that says in which order they run | `repair` (a third of all the code), `complete`, `realign`, `narrative`, `edgecomp`, `quotes`, `slots` |
| `listening/captions`: cuts, times, doubts, notes | `seg2`, `bfeat`, `boundary_data`, `phrases`, `morph`, `tail`, `hf_features`, `dip_features`, and from `qjson2`: the times of captions and words, the doubts, and the audits that become notes |
| `rendering/` | from `sahih_split2` the division of a verse and the repairs of its cuts, and from `qjson2`: dividing a translation among the captions, closing brackets and quotes, and what is counted from the finished captions (repeats, surahs, how much is recitation, whether a review is needed). What `translation`, `sahih_split`, `chunks`, `langprofile`, `pivot` and `neural_align` compute is in the Sources' tables (above) |
| `listening/models/loaded.py`: the four models of a folder | `device`, `threads`, the loading of the models |

Not moved: `sentences` and the stop-sign mode, two options nobody has asked of this system; `memguard`, `backend`, `stage_input`, Modal and the preview, because where an engine runs and how much memory it gets is the node's business; `analyze_video`'s and `analysis2`'s older entry points; every builder of tables, which run once and stay in engine1-fork until a licence replacement needs one.

**What each half needs.** `prepare` needs numpy and ffmpeg, `render` numpy and the contracts' types; neither needs a model library. `listen` needs torch, transformers, onnxruntime, faster-whisper, numba, scipy and soundfile: the package's extra `listen`, at the reference's exact versions, 1.4 GB on the disk (measured), and once for all worktrees of a machine. For a GPU the extra `listen-gpu` takes its place: the same versions, from the same lockfile, with torch as the build for CUDA 12. That one and not the build on PyPI, which is for CUDA 13: ctranslate2 is for CUDA 12, and with both there are two cuDNN in one folder, and which one is there depends on the order in which they were unpacked. scikit-learn would be needed only to read one pickled model of 300 trees, which become plain arrays; it is not installed. `listen` needs no translation: the two facts above are all it takes from one.

### What changes, and in which order [proposed]

| | Now | Then | Why |
|---|---|---|---|
| 1 | The third model is left out when less than 2.9 GB of memory is free at that moment, and always on a machine or in a container with less than 10 GB | it is loaded with the others and stays. Whether there is room is decided when a node starts: without it the engine does not start. Done 12-31: `Engine` loads all four or raises; whether there is room beforehand is for the node to look at. With all four in memory a run held 5.06 GB at most (12-31) | the same sound, build and mode must give the same Recognition; without that model one of four short recordings had other words (12-27). It costs 2.4 GB that engine1-fork gives back after each recording: two engines on 16 GB are measured with it |
| 2 | A pass that fails is skipped, and only the diagnostics say so; the same when a model fails at certain places | a pass that fails leaves the words as they were, the log has the error, and a note asks for a review (`correction_failed`); in a comparison it is an error. **A model that fails ends the attempt,** and it is tried again | a broken pass would show as slightly worse captions, on some recordings, unexplained. A model is known to fail only when it gets no memory. Without its answer the words would be others, and the same sound must give the same Recognition however full the machine was |
| 3 | Sound that begins late in an MKV, a WebM or an MP4 written in pieces was heard as if it began at once, and so was what comes after a missing piece | **done 2026-12-29,** before the others: silence is put in where the clock of the file has it (above, "`prepare`, as it is now", also for what is not done) | captions at the wrong time, without a warning (R4): this could not wait for the end of the move |
| 4 | Some rows of the main model's numbers are given by no window: one at each joint of two, every 36 s, and the last one or two of a recording. Such a row is all zeros, which reads as "every letter is certain" | at a joint, the window before gives one row more; at the end, the numbers are as long as what the model gave | whatever is fitted there gets that moment for nothing, and a letter in it is not read. Of the 173 recordings whose numbers the reference kept, 130 have such joints, 378 in all, and 190 of these stand within 60 ms of a letter (`badri-mid4`: rows 1899, 3699, ..., at 38.0 s, 74.0 s, ...). At the end one row is missing in 125 recordings and two in 48; seven end within 60 ms of a letter. What it does to words is not known |
| 5 | 38 module globals that change while it runs, some of them a recording's state, and caches named by the hash of the sound | one object per recording; read-only tables stay shared | two recordings in one process cannot disturb each other |
| 6 | 118 environment switches read in the runtime | constants with the values in use; the code behind other values goes. One is left as an argument: the device | they were trials; a deployment cannot change a result by accident. The number of threads was to be a second argument, and is a constant (2) since it was tested: with four the main model gives slightly other numbers |
| 7 | An MP4 is decoded, and decoded again when ffmpeg has not followed its edit list | one decode, always by our reading of the edit list | 22 s for an hour of sound; one rule instead of two |
| 8 | Tables and the tree model as Python pickles (`render`'s are plain already) | plain arrays and JSON | loading a pickle runs whatever is in it, and ties it to a library's version |
| 9 | Progress at the end only | a call after each window of 40 s and after each pass | R13 |
| 10 | One file of 3 200 lines, lines of several hundred characters, passes named by a letter | a file per pass, typed, with the reason of each threshold beside it | R18 |
| 11 | A last ya is not looked up when the sign of a pause follows it: a space and the sign count as letters behind it, in 175 words (2:68:8 `هِىَ ۚ` gives `ه`, the same word without a sign `هي`) | signs are taken away first | the search for verses by consonants misses a letter there. Seen when the letters were compared with those of Tanzil's text, which has no such space. Which recordings it changes is not known |
| 12 | The search may leave out the gap after a verse and be in the next verse of its list, for 0.7, also when that is not the next one in the Quran. Any other jump costs 5.5 | only where the text goes on | read in the code. 24:5 with 36:20 right behind it, among these two verses only, came out as one passage (made up). In the 170 recordings of the fast set no way went through there |
| 13 | The clearer copy is rounded as in a file of 16 bits, and the second model's numbers to half precision | not rounded | engine1-fork passed them on in files. Kept only to be the same |
| 14 | 16:98 holds the isti'adha, so it is a candidate only where seven of its words are heard, but only of passages that begin and end inside it are the words counted | counted in any passage | recited without a pause before and after it, all eight of its words are missing from the first words (made up, 16:96 to 16:100, in both engines). With pauses they are found as a whole verse, as in `r28_formula_16_1` |
| 15 | B and G put words into four stretches of a recording at most, however long it is, the earliest first | as many as there are | after the fourth, no repetition is found any more. In 36 of the 688 recordings B stopped there, in 5 of them G: in `luhaidan-fatir` (18 minutes) B's four lie before 4:04 |
| 16 | D takes the words of a wrong passage out by number and time. If a word that it puts in has the same number and begins in the same thousandth of a second, it goes too | the passage's own words | read in the code; no recording is known |
| 17 | What D put in is forgotten by the next pass, and counts as heard by the search | it is remembered | read in the code. Later passes doubt a word by what found it |
| 18 | A word that is cut at the edge of a stretch gets at least 0.06 s: in B and E from the edge on, in G and W from where it was heard, up to 0.02 s earlier | from the edge on | read in the code; it is seen only by who compares both |
| 19 | The search keeps up to 3,000 ways for each row of a recording until it has reached the end: 24 kB a row | **done 2026-12-29:** it keeps what all ways that are still followed have in common once, and gives the rest back as it goes | memory. In `prayer-baqarah-yasin` (12.5 minutes) it was full: 861 MB, of 1,459 MB at the peak without any model (measured 12-29); an hour can take 4 GB for that moment. It decides how many engines fit on a server. The most likely way is the same, row by row, in the 168 recordings of the fast set that have one (`side_by_side.py search`: all but `luhaidan-fatir`, 0 differ). What it holds now has not been measured |
| 20 | C takes out the words that begin in the sound of a formula that it finds. It means to spare those of a recitation, but compares copies of them, so it spares none: when the basmala follows the end of a surah in one breath, the last words of that surah go | they stay | read in the code. No recording is known |
| 21 | H judges the new words at an edge together: how much likelier the sound becomes is divided by all their letters. Two long words that were said carry a third one that was not | each word pays for itself | made up: 36:12:10 is added after 8 and 9 where the voice stops after 9 |
| 22 | C and F spell the two formulas with the alef of the text (`ٱ`), which the main model hardly ever writes: it writes `ا`. So their letters fit less well than they could, and the second word of a basmala begins a letter too early | the letters that the model writes, as in the search | found by `side_by_side.py passes` (seed 31): `ho2__muqattaat2_03__hard_combo`, 147.46 s and not 147.52 s |
| 23 | J moves the words of a squeezed chain from the one on with which it gains most. So the last words may move, and the ones before them stay squeezed | the whole chain is laid again | made up |
| 24 | L takes the longest run of missing first words that is nearly as good as the best. So one or two words of a talk whose letters are like theirs may be added before a verse | each word has to be heard | made up |
| 25 | Z gives words the times at which the third model hears them, and counts its rows from the second that was asked and not from the beginning of the row in which that lies | from the row on | up to 0.02 s too late. Read in the code |
| 26 | J asks the third model also in a recording that is not hard, where it may ask no other but the main one | to be decided with the time it costs | read in the code |
| 27 | RA means not to take out words that both models that write words added, but it leaves out every group with such a word before it asks | the check goes | read in the code: it can never hold |
| 28 | In a silence of about half a minute and more, the middle is no quieter than what is around it, so it counts as sound. A note then says that sound has no caption, and asks for a review | silence is silence | made up: 36 s of silence between two verses |
| 29 | The trees ask whether a word is one that often begins a phrase, or a small word that belongs to the next one. The lists have words with alefs and hamzas, and the letters that are compared have none, so `ان`, `اذا` or `ما` are never found | the lists without them, and trees that learned with that | read in the code. The trees learned with this fault, so it cannot be mended alone |
| 30 | L looks for room between two words of a verse, and takes the time of the isti'adha for free: it asks for the basmala only, where both formulas are meant (`owns_its_sound`). P lets it give way to a repetition in the same way. So words of a verse are laid over an isti'adha that was found | no word is laid over a formula | found on a real recording: in `r28_formula_16_1` the words 4 to 8 of 16:98 are laid over the isti'adha at 61.6 s. There it is right: that verse has these words itself, and `with_formulas_in_verses` keeps them. Elsewhere a wrong caption could come of it |

Rows 1 and 2 come with the move, before the first comparison. The reference has neither trouble: a result of it counts only when the third model was there and nothing failed.

**When our engine is swapped out after its start [proposed].** Row 1 decides about room once, when a node starts. On a machine with other programs the system may move a part of an engine that waits for work out of memory later; it did so with engine1-fork on 2026-12-29 ("Memory to begin a recording", above). What that does to ours:

- **The words stay the same.** Nothing in `listen` looks at how much memory is free. It is slower, because what was moved out is read back from the disk.
- **If there is no room to read it back, the system kills the engine.** The worker takes that for trouble of the machine (`engine_failed`), which is right, and the recording is tried again after a new start of the engine. After three such tries the job fails, though nothing is wrong with the recording. engine1-fork refuses before it listens, and the worker then waits up to 10 minutes for room (`engine1/link.py`, `ROOM`). Ours refuses nothing, so with engine1-fork that wait goes too.

So it needs two things, and both belong to the node, which knows what its engine holds. The engine itself stays without a check. (1) Where a node has a server or a container of its own, its engine is never moved out: the container gets no swap, and its limit has room for the models and for the longest recording that is accepted. (2) Elsewhere, as on this server, the node asks before it hands over a recording: is as much free as was moved out of its engine and as this recording adds? If not, it waits as it does now. What a recording adds is more than engine1-fork counts (25 MB for each minute): before it was changed (row 19), the search alone held up to 69 MB for each minute while it ran, 4 GB for the hour that is accepted now (`PROCESSING_LONGEST`). It is to be measured again. To be done before our engine takes engine1-fork's place (`plans/later.md`).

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
