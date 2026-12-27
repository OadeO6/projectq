"""Runs in engine1-fork's own Python, started by link.py: python inside.py ROOT prepare|render TEXT

prepare: one request on stdin, one answer on stdout, then it ends. render: answers line after line, because the tables
of a translation take seconds to load. Nothing of projectq is imported here.
"""

# mypy: ignore-errors
import hashlib
import json
import os
import resource
import signal
import subprocess
import sys

ANSWERS = os.fdopen(os.dup(1), "w", encoding="utf-8")
os.dup2(2, 1)  # what the engine prints must not end up between the answers
ROOT = sys.argv[1]
sys.path[:0] = [ROOT + "/tools", ROOT]

FORMATS = "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,mp3,ogg,wav,flac,aac"
SAFE = [
    "-protocol_whitelist",
    "file",
    "-format_whitelist",
    FORMATS,
]  # a disguised playlist is refused (docs/security.md)
TRACKS = {
    "aac": ("ipod", "audio/mp4"),
    "alac": ("ipod", "audio/mp4"),
    "mp3": ("mp3", "audio/mpeg"),
    "opus": ("ogg", "audio/ogg"),
    "vorbis": ("ogg", "audio/ogg"),
    "flac": ("flac", "audio/flac"),
}


OURS = ("Cannot allocate memory", "Too many open files")
MEMORY = 4 << 30  # of addresses, for this process and each tool: until prepare has a container of its own
NOT_STARTED = (126, 127)  # setpriv found no such program
VERDICTS = ("empty_file", "not_audio", "no_audio_stream", "no_audio_samples", "audio_too_short", "decode_failed")


# These two are no Exceptions: engine1-fork catches every Exception in places, and goes on with a poorer sound.
class No(BaseException):
    """What is wrong with the file. Its job ends with it, whichever node looks: so only what is certain is said."""

    def __init__(self, code, why=""):
        super().__init__(code)
        self.code, self.why = code, why


class Ours(BaseException):
    """What went wrong here, and says nothing about the file: it is tried again."""


def answer(**what):
    ANSWERS.write(json.dumps(what, ensure_ascii=False) + "\n")
    ANSWERS.flush()


def run(command, limit=1200, **how):
    """A media tool, which ends when this process ends."""
    how = {"stdin": subprocess.DEVNULL, "capture_output": True, "text": True, "timeout": limit} | how
    made = subprocess.run(["setpriv", "--pdeathsig", "KILL", *command], check=False, **how)
    if made.returncode == -signal.SIGXFSZ:
        raise No("too_long", "it holds more sound than the longest accepted recording")
    said = made.stderr if isinstance(made.stderr, str) else (made.stderr or b"").decode(errors="replace")
    if (
        made.returncode < 0
        or made.returncode in NOT_STARTED
        or (made.returncode and any(words in said for words in OURS))
    ):
        raise Ours(f"{command[0]} ended with {made.returncode}: {said[-300:]}")
    return made


class Guarded:
    """Stands in the place of `subprocess` in engine1-fork's extraction: each ffmpeg and ffprobe gets our list of
    formats (rule 1 of docs/security.md), and an end that is not the file's fault is told apart from one that is."""

    def __getattr__(self, name):
        return getattr(subprocess, name)

    def run(self, command, **how):
        if os.path.basename(command[0]) in ("ffmpeg", "ffprobe") and "-version" not in command:
            at = command.index("-i") if "-i" in command else 1
            command = [*command[:at], *SAFE, *command[at:]]
        limit = how.pop("timeout", 1200)
        return run(command, limit, **how)


def prepare(file, sound, track, longest):
    """file: the upload. sound, track: where to write the normalised sound, and a video's own. longest: milliseconds."""
    if os.path.getsize(file) == 0:
        raise No("empty_file")
    # Whatever the file claims of itself: hardly more than the longest accepted sound is ever written (R26). The 8 MB
    # are for the two minutes of stereo that engine1-fork looks at first.
    most = max(longest * 32, 8_000_000, os.path.getsize(file)) + (1 << 20)  # 16,000 samples of 2 bytes a second
    resource.setrlimit(resource.RLIMIT_FSIZE, (most, most))
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))
    show = "stream=codec_type,codec_name:stream_disposition=attached_pic"
    seen = run(["ffprobe", "-v", "error", *SAFE, "-show_entries", show, "-of", "json", "file:" + file], 60)
    if seen.returncode:
        raise No("not_audio", seen.stderr[-300:])
    streams = json.loads(seen.stdout).get("streams", [])
    sounds = [s for s in streams if s.get("codec_type") == "audio"]
    pictures = [
        s for s in streams if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")
    ]
    if not sounds:
        raise No("no_audio_stream")
    # The length it declares is not asked for: of many files it is only guessed, and may be several times too long.

    import audio_extract
    import soundfile

    audio_extract.subprocess = Guarded()
    pad = audio_extract._pad_front

    def short_pad(path, samples):  # a file may declare hours of silence before its sound, made in memory
        if (audio_extract._frames(path) + samples) * 1000 / audio_extract.SR > longest:
            raise No("too_long", "with the silence that it declares before its sound")
        pad(path, samples)

    audio_extract._pad_front = short_pad
    wav = sound + ".wav"
    try:
        found = audio_extract.extract(file, wav)
    except audio_extract.AudioInputError as error:
        if error.code not in VERDICTS:
            raise Ours(f"{error.code}: {error}") from error
        if error.code == "decode_failed" and decodes(file):
            raise Ours(f"it can be decoded, but was not written: {error}") from error
        raise No(error.code, str(error)) from error
    samples, rate = soundfile.read(wav, dtype="int16")
    duration = round(len(samples) * 1000 / rate)
    if duration > longest:
        raise No("too_long", f"{duration} ms")
    made = run(["ffmpeg", "-v", "error", "-y", "-i", wav, "-c:a", "flac", "-f", "flac", sound])
    if made.returncode:
        raise Ours("flac: " + made.stderr[-300:])
    kind = None
    if pictures:  # the video stays as it is, and its sound is kept beside it, copied unchanged (R29)
        form, kind = TRACKS.get(sounds[0].get("codec_name"), ("matroska", "audio/x-matroska"))
        copy = ["-map", "0:a:0", "-vn", "-c:a", "copy", "-f", form, track]
        copied = run(["ffmpeg", "-v", "error", "-y", *SAFE, "-i", "file:" + file, *copy])
        if copied.returncode:
            raise Ours("track: " + copied.stderr[-300:])
    return {
        "sound_hash": hashlib.sha256(samples.tobytes()).hexdigest(),
        "duration": duration,
        "decoder": "ffmpeg " + audio_extract.ffmpeg_version(),
        "track": kind,
        "warnings": sorted({w["code"] for w in audio_extract.json_warnings(found, duration / 1000)}),
    }


def decodes(file):
    """Can its sound be decoded when nothing is written? Then it is not the file that is broken."""
    return run(["ffmpeg", "-v", "error", *SAFE, "-i", "file:" + file, "-vn", "-f", "null", "-"]).returncode == 0


def ms(seconds):
    return round(seconds * 1000)


class Renderer:
    """from_recognition of spikes/recognition-format/recognition.py and captions_1 of examples.py, which were tested on
    real results there."""

    def __init__(self, text):
        import qjson2
        import translation
        import twins
        from qtext import VERSE_START, WORDS, Q

        self.qj, self.tr, self.twins, self.q, self.verse_start = qjson2, translation, twins, Q, VERSE_START
        self.formula = {
            name: [
                g
                for g, w in enumerate(WORDS)
                if w[0] <= 0 and qjson2.phrase_text([{"g": g, "start": 0, "end": 1}])[0] == name
            ]
            for name in ("basmala", "istiadha")
        }
        self.arabic = tanzil(text)

    def place(self, ref):
        at = ref.split(":")
        if len(at) == 2:
            return self.formula[at[0]][int(at[1]) - 1]
        return self.verse_start[(int(at[0]), int(at[1]))] + int(at[2]) - 1

    def __call__(self, recognition, source):
        r, segments = recognition, []
        for c in r["captions"]:
            words = [
                {"g": self.place(w["ref"]), "start": w["start"], "end": w["end"]}
                for w in r["words"][c["first"] : c["last"] + 1]
            ]
            kind, parts, arabic, text, whole = self.qj.phrase_text(words, source)
            segments.append(
                {"type": kind, "parts": parts, "ar": arabic, "en": text, "ayah_end": whole, "ws": words, "c": c}
                | {"start": round(c["start"] / 1000, 2), "end": round(c["end"] / 1000, 2)}
            )
        self.qj.fill_translations(segments, [source], False)
        captions, covered, surahs, recited = [], [], {}, 0.0
        for s in segments:
            c, parts = s["c"], s["parts"]
            recited += s["end"] - s["start"]
            out = {"start": c["start"], "end": c["end"]}
            if s["type"] == "verse":
                out["verses"] = [{"surah": a, "ayah": b, "words": [x, y]} for a, b, x, y in parts]
                out["arabic"] = " ".join(" ".join(self.arabic[(a, b)][x - 1 : y]) for a, b, x, y in parts)
                first = self.verse_start[tuple(parts[0][:2])] + parts[0][2] - 1
                again = any(a <= first <= b for a, b in covered)
                covered.append((first, self.verse_start[tuple(parts[-1][:2])] + parts[-1][3] - 1))
                for a, b, *_ in parts:
                    surahs.setdefault(a, set()).add(b)
            else:
                out["formula"], again = s["type"], False
                out["arabic"] = " ".join(self.arabic[(1, 1)]) if s["type"] == "basmala" else s["ar"]
            out["text"] = s["en"]
            out["words"] = [[w["start"], w["end"]] for w in s["ws"]]
            for name, on in (("uncertain", c.get("doubt")), ("quoted", c.get("quoted")), ("repeated", again)):
                if on:
                    out[name] = True
            captions.append(out)
        reasons = {n["code"] for n in r["notes"] if n["code"] in self.qj.REVIEW_CODES}
        if any(c.get("doubt") for c in r["captions"]):
            reasons.add("low_confidence")
        about = self.tr.get(source).meta()
        seconds = r["duration"] / 1000
        return {
            "duration": r["duration"],
            "source": {
                "id": about["id"],
                "language": about["language"],
                "direction": "rtl" if about["language"] in ("ar", "fa", "ur") else "ltr",
                "translator": about["translator"],
                "credit": about["credit"],
            },
            "arabic_credit": "Quran text: Tanzil Project, tanzil.net",
            "captions": captions,
            "surahs": [
                {"surah": a, "name": self.q[str(a)]["name_en"], "ayahs": [min(b), max(b)]} for a, b in surahs.items()
            ],
            "recitation_percent": round(min(100.0, 100 * recited / seconds), 1) if seconds else 0.0,
            "review": {"needed": bool(reasons), "reasons": sorted(reasons)},
        }


def tanzil(path):
    """The Arabic of every verse as words, from Tanzil's text: spikes/recognition-format/tanzil.py. In four places the
    text writes two words where the numbering has one (record 0012)."""
    joined, signs, out = {(2, 181): 3, (8, 6): 4, (13, 37): 8, (37, 130): 3}, set("ۖۗۘۙۚۛۜ۞۩"), {}
    with open(path, encoding="utf-8") as file:
        for line in file:
            parts = line.rstrip("\n").split("|")
            if len(parts) != 3 or not parts[0].isdigit():
                continue
            verse, tokens, words, lead = (int(parts[0]), int(parts[1])), parts[2].split(), [], ""
            if verse[1] == 1 and verse[0] not in (1, 9):
                tokens = tokens[4:]  # the basmala in front of a surah's first verse has places of its own
            for token in tokens:
                if token == "۞":
                    lead = token + " "
                elif all(c in signs for c in token):
                    words[-1] += token
                else:
                    words.append(lead + token)
                    lead = ""
            if verse in joined:
                i = joined[verse] - 1
                words[i : i + 2] = [" ".join(words[i : i + 2])]
            out[verse] = words
    return out


def main():
    what, text = sys.argv[2], sys.argv[3]
    if what == "prepare":
        try:
            answer(ok=prepare(**json.loads(sys.stdin.readline())))
        except subprocess.TimeoutExpired as late:
            raise Ours("a media tool did not end") from late
        except No as no:
            answer(no=no.code, why=no.why[:500])
        return
    render = Renderer(text)
    answer(ready=True)
    for line in sys.stdin:
        asked = json.loads(line)
        try:
            answer(id=asked["id"], ok=render(asked["recognition"], asked["source"]))
        except (Exception, SystemExit) as error:  # engine1-fork exits for a Source it does not know: the others go on
            answer(id=asked["id"], error=f"{type(error).__name__}: {error}")


if __name__ == "__main__":
    main()
