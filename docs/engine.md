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
Engine(models, device).listen(sound, on_progress) -> Recognition    # the models; loaded once, many calls, one at a time
render(recognition, Sources(folder)[id]) -> Captions  # texts and tables only; about 10 ms
```

- **`prepare` writes two files:** `sound`, the normalised sound as FLAC, and `track`, a video's own sound, copied as it is (R29). It makes both because both open what a stranger sent, and the rules for that stand in one place (below, "`prepare`, as it is now"). A track that cannot be copied is no failure, because the video itself is kept: then there is no file, and a warning. `longest` is the longest accepted recording in milliseconds (R26).
- **`prepare` belongs to the engine** although it needs no model: how a file is decoded changes what is heard (edit lists, inverted stereo), and the hash is taken from its output (record 0008).
- **`listen` takes no options** (record 0011). One Audio and one build give one Recognition. Following the stop signs of the mushaf, which engine1-fork offers as a switch, would be a `style` of `render`: it gets that argument when somebody asks for a second one.
- **`on_progress(stage, part)`** is called while it works. The engine knows the size of its work: the sound is heard in windows of 40 s, and about 35 checking passes follow. Today it reports only at the end.
- **Failures** are one error type, `EngineError`, with a code and `retryable`. Codes a caller may see are in `api.md`. What went wrong on this machine is `internal` and retryable, and never a verdict on the file: a verdict ends the job for good.
- **Stopping** is killing its process, with all that it has started (its process group). It keeps nothing that a kill could damage, and it starts nothing in a session of its own: that would outlive the kill, and hold its pipes open.
- **Repeatable:** the same sound, build and mode give the same Recognition. Reuse and the parity test both rest on it.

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

The answer is PASSES only when nothing is missing, every recording of the reference counts, all new results are of one build and one set of models on the CPU, and no difference is worse or unjudged. What was not compared stands in the same line; when something was left out on request (some recordings, the texts, the main model) the answer is PASSES IN PART, with an exit code of its own (3). The lists say how long they are, so that none grows shorter unnoticed.

A structural difference needs a verdict in `verdicts.toml`: who gave it and when, which seconds were listened to (all of the place), and why. It is given to that one difference, as the report shows it: when anything about it changes, it is judged anew, and the report shows what is new. Captions with other words or another cut are judged together, with all a viewer would see of them.

Runs are chosen, not repeated (R41), and both sides come from this server (R32). Heavy ones go at low priority, preferably overnight; nobody takes timings meanwhile.

| Recordings | When | From |
|---|---|---|
| **The fast set** (`fast_set.toml` says which and why: 174 recordings, 4.8 hours of sound: the 101 real videos, 18 from real halls, 46 for the hard classes, 9 small files for `prepare`) | after each step | the saved output of the main model, which is two thirds of the time, when the step touches neither sound nor models; else from the file |
| **The census** (514 more recordings, 19 hours; `--census`) | when the move is complete, and after each licence replacement (`licences.md`) | the saved output of the main model |

`render` is compared by itself, because it needs no model: `python -m tests.parity captions` gives it the Recognitions of the reference and holds whole caption files against those that engine1-fork makes of the same ones (`tests/parity/render_engine1.py`), in every Source. Nothing may differ. In Yusuf Ali, the Source the reference's results are written in, they are held against the results themselves as well. To the recordings come 156 made-up recitations, which take every verse of the Quran in captions of one word to thirty, and go back, leave words out and cross from verse to verse more often than any reciter; and short ones of the 15 verses that engine1-fork cuts off (below), each verse in every way in which it can be recited, whole or in part. It is run again when `rendering/` or the tables change. Its quick sister is `packages/engine/tests/test_divisions_kept.py`: 118 small recitations made by chance, with the captions they had when all of this was the same. Of 407 small changes to the code they notice 351; of the rest, those that can change a caption are noticed by `test_dividing.py`. How the tables are read and put together is held by `test_render.py`.

`prepare` can be compared alone, because it needs no model: `python -m tests.parity prepare REFERENCE` runs it over the files now, 7 minutes at low priority beside the census, and holds the sound, the warnings and the error codes against the reference's.

While `listen` is being moved, `python -m tests.parity steps REFERENCE NEW` follows both engines on each recording, step by step: what `prepare` made, the main model's numbers, and the words after each of the 45 steps after it. It names the first step that differs, and how; whatever comes after it only follows from it. An engine that is not finished is followed as far as it goes, and that is no pass: the last line says what was not compared, with the exit code 3. Something that the new engine must have made and that is not there is a difference (1). Only when every step of every recording was compared and is the same it ends with 0.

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

**Mended, after the move had been compared:** engine1-fork gives an Arabic word 8 words of a translation at most, so the end of a very short verse with a long translation was shown nowhere. In Yusuf Ali all of 102:1 read "The mutual rivalry for piling", and 68:20 ended in "(whose fruit had…)", which stands so in a result of the census. Here the last word of a verse goes along with all that is left, in each recitation that has that word (`Known.recited_to`). In one that stops before it, engine1-fork's division is the better one and stands: with that end kept for the missing word, 85:3 in Persian showed only "…" for its first word. It concerns 15 verses, in six of the 13 Sources: 68:20 and 102:1 in Yusuf Ali; 81:7, 83:9, 83:20, 89:10, 94:7 and 101:9 in Russian; 55:64, 85:3, 92:7 and 92:10 in Persian; 56:10 in French, 77:4 in Hindi and 26:60 in Spanish. For some of them nothing at all stood there, or only "…". `python -m tests.parity captions` finds them by the cause, and is wrong when they are others than these 15. For a caption that shows one, engine1-fork's text must be, to the letter, what `render` gives with the fault put back. Ours is held by a rule (`wrongly_mended`): a recitation of the whole verse shows all of its translation, once; one that begins later shows its end; one that stops earlier has engine1-fork's texts. Not held by it is a caption that goes on into a part of such a verse, or comes from one: it may lose words, as the next paragraph says. engine1-fork still has the fault.

Seen, and kept as it is: a caption that shows the end of one verse and the beginning of the next keeps its first division when only one of both verses was divided anew, so that a word may stand in two captions or in none (made up from 2:29 and 2:30 in Yusuf Ali: "and of" of "and of all things He hath perfect knowledge" is shown nowhere). None of the 14,247 captions of the fast set and the census is one. The repair is small: `passes.py` would keep the new division of every part, also where it is the old one.

### The main model, as it is now [tested 2026-12-27]

`listening/models/main.py`. 21 recordings of 0.6 s to 18 minutes give the reference's numbers to the bit.

- **They do so only as the reference ran, compiled and with two threads.** With four threads nearly every row differs, by up to 0.004. The plain model differs by up to 0.05, with one, two or four threads (five recordings; the most likely letter was the same in every row). engine1-fork has seen differences of 0.001 turn a close decision. So neither is a setting: the threads are set each time it hears, and where torch would go on uncompiled without a word, the engine fails.
- **It is compiled for ranges of length, five in all,** each when the first sound of that length comes: from 1.28 s up (as is every window of a longer recording), from 0.42 s, from 0.21 s, from 0.105 s, and below that. That needs a C++ compiler. Torch keeps the result in a cache on the disk (21 MB, in `/tmp` unless `TORCHINDUCTOR_CACHE_DIR` says otherwise). Measured on this shared server at low priority:

  | | from 1.28 s up | each shorter range |
  |---|---|---|
  | on a machine that has never done it | 130 s | 70 to 75 s |
  | in a new process, with the cache | 40 s | 12 to 14 s |

  So on a node that starts fresh the first recording waits two minutes longer, and the first sound under 1.28 s, which hardly holds a word, once more. **For the node (M3 step 6 and M4) [proposed]:** it lets the main model hear a made-up sound of 2 s before it says that it is ready, and the cache lies on a volume that outlives the container.
- **Another processor: not known.** All of this was measured on one kind (Intel Xeon 8259CL). Intel's library is told to use the AVX-512 instructions without the newer ones for whole numbers, as in engine1-fork. Nothing checks whether a processor has them, what it does without them was not tried, and the compiled code is made for the processor it runs on. So before a new kind of machine takes work, some recordings go through it and are compared with `steps`. The setting is read once, at the library's first product: a program that has used torch before it imports `listening` comes too late with it.
- **The process gets an environment of its own,** as for `prepare`: torch and the libraries around it follow dozens of variables.

### Before the first comparison

- **The runner** [built], `tests/parity/run_package.py`: the package over a list of recordings, one process, resuming like the reference's. For each it keeps what `results.py` reads. The engine's commit is the last one that changed the engine or its libraries; a tree in which they are changed and not committed is refused, and so are a folder with results of another commit or other models, an engine imported from elsewhere, and libraries in other versions than `uv.lock` names. Switches for the libraries in somebody's shell do not reach them. A failure of the engine is no result: the others go on, and it is tried again at the next start.
- **The first half of `listen`** [built], from the sound to the main model's numbers: below, "The main model, as it is now".
- **The models are a folder** [built] with names of our own, `models.json` with the checksum of each file, and that file's own checksum as the name of the set (`made_by.models`). The name is given only after every file was read and is the one listed (5 s for the main model): a damaged one is loaded without a word. `tests/parity/make_models.py` makes it from the frozen engine1-fork; here it is `/home/ubuntu/projectq-engine-models`, with links to engine1-fork's files. It grows with each part that is moved.
- **Two facts about each word of the Quran instead of the translations inside `listen`** [made]: which punctuation of the inner English reference follows it, and whether it has English of its own. They are `words.json` in that folder, 285 KB, made by the same script. Not in git: it comes from Saheeh International, which is in copyright (`licences.md`), and is made anew when that one is replaced. Tried on the frozen engine1-fork: thirteen recordings, 272 captions, with nothing but this table in the place of the inner reference and with another translation on show, gave the same words, cuts, times, doubts and notes as the reference (tested 12-27). So `listen` takes nothing else from a translation.
- **The way in for saved output** [proposed]. The second half of `listen` takes the sound and the main model's numbers and gives the Recognition. The public call joins both; the runner may call the second alone, with the numbers the reference kept. Then a comparison of the steps takes a third of the time.
- **What each pass did** [proposed]. The runner writes `passes.json` in the reference's form as well: what each pass changed, and the words after each, for `steps`. The one file that says in which order the passes run keeps this when it is asked to; the public `listen` does not ask.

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
| `rendering/` | from `sahih_split2` the division of a verse and the repairs of its cuts, and from `qjson2`: dividing a translation among the captions, closing brackets and quotes, and what is counted from the finished captions (repeats, surahs, how much is recitation, whether a review is needed). What `translation`, `sahih_split`, `chunks`, `langprofile`, `pivot` and `neural_align` compute is in the Sources' tables (above) |
| `runtime/` | `device`, `threads`, the loading of the models |

Not moved: `sentences` and the stop-sign mode, two options nobody has asked of this system; `memguard`, `backend`, `stage_input`, Modal and the preview, because where an engine runs and how much memory it gets is the node's business; `analyze_video`'s and `analysis2`'s older entry points; every builder of tables, which run once and stay in engine1-fork until a licence replacement needs one.

**What each half needs.** `prepare` needs numpy and ffmpeg, `render` numpy and the contracts' types; neither needs a model library. `listen` needs torch, transformers, onnxruntime, faster-whisper, numba, scipy and soundfile: the package's extra `listen`, at the reference's exact versions, 1.4 GB on the disk (measured), and once for all worktrees of a machine. scikit-learn would be needed only to read one pickled model of 300 trees, which become plain arrays; it is not installed. `listen` needs no translation: the two facts above are all it takes from one.

### What changes, and in which order [proposed]

| | Now | Then | Why |
|---|---|---|---|
| 1 | The third model is left out when less than 2.9 GB of memory is free at that moment, and always on a machine or in a container with less than 10 GB | it is loaded with the others and stays. Whether there is room is decided when a node starts: without it the engine does not start | the same sound, build and mode must give the same Recognition; without that model one of four short recordings had other words (12-27). It costs 2.4 GB that engine1-fork gives back after each recording: two engines on 16 GB are measured with it |
| 2 | A pass that fails is skipped, and only the diagnostics say so; the same when a model fails at certain places | the words stay as they were, the log has the error, and a note asks for a review. In a comparison it is an error | a broken pass would show as slightly worse captions, on some recordings, unexplained |
| 3 | Sound that begins late in an MKV, a WebM or an MP4 written in pieces was heard as if it began at once, and so was what comes after a missing piece | **done 2026-12-29,** before the others: silence is put in where the clock of the file has it (above, "`prepare`, as it is now", also for what is not done) | captions at the wrong time, without a warning (R4): this could not wait for the end of the move |
| 4 | Some rows of the main model's numbers are given by no window: one at each joint of two, every 36 s, and the last one or two of a recording. Such a row is all zeros, which reads as "every letter is certain" | at a joint, the window before gives one row more; at the end, the numbers are as long as what the model gave | whatever is fitted there gets that moment for nothing, and a letter in it is not read. Of the 173 recordings whose numbers the reference kept, 130 have such joints, 378 in all, and 190 of these stand within 60 ms of a letter (`badri-mid4`: rows 1899, 3699, ..., at 38.0 s, 74.0 s, ...). At the end one row is missing in 125 recordings and two in 48; seven end within 60 ms of a letter. What it does to words is not known |
| 5 | 38 module globals that change while it runs, some of them a recording's state, and caches named by the hash of the sound | one object per recording; read-only tables stay shared | two recordings in one process cannot disturb each other |
| 6 | 118 environment switches read in the runtime | constants with the values in use; the code behind other values goes. One is left as an argument: the device | they were trials; a deployment cannot change a result by accident. The number of threads was to be a second argument, and is a constant (2) since it was tested: with four the main model gives slightly other numbers |
| 7 | An MP4 is decoded, and decoded again when ffmpeg has not followed its edit list | one decode, always by our reading of the edit list | 22 s for an hour of sound; one rule instead of two |
| 8 | Tables and the tree model as Python pickles (`render`'s are plain already) | plain arrays and JSON | loading a pickle runs whatever is in it, and ties it to a library's version |
| 9 | Progress at the end only | a call after each window of 40 s and after each pass | R13 |
| 10 | One file of 3 200 lines, lines of several hundred characters, passes named by a letter | a file per pass, typed, with the reason of each threshold beside it | R18 |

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
