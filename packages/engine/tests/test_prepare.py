"""`prepare`, on files made here with ffmpeg. That it gives what engine1-fork gave, on real recordings, is shown by
`python -m tests.parity prepare` (docs/engine.md)."""

import hashlib
import os
import struct
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import get_args

import numpy as np
import pytest
from numpy.typing import NDArray
from projectq_contracts.node import FileCode
from projectq_engine import EngineError, Prepared, prepare
from projectq_engine.preparing import tools

HOUR = 3_600_000
VOICE = "0.3*sin(2500*t)*sin(4*t)"
PICTURE = ("-f", "lavfi", "-i", "color=size=64x64:duration=2:rate=5")
VIDEO = (*PICTURE, "-c:v", "mpeg4", "-c:a", "aac")


def make(file: Path, *options: str, voice: str = VOICE, seconds: float = 2) -> Path:
    """A file with a made-up voice. options: ffmpeg's, for more of them and for how it is written."""
    sound = ["-f", "lavfi", "-i", f"aevalsrc={voice}:duration={seconds}:sample_rate=44100"]
    subprocess.run(["ffmpeg", "-v", "error", "-y", *sound, *options, str(file)], check=True)
    return file


def prepared(file: Path, longest: int = HOUR) -> Prepared:
    return prepare(file, file.with_name("sound"), file.with_name("track"), longest)


def late_video(file: Path, seconds: str, voice: str = VOICE) -> Path:
    late = ("-itsoffset", seconds, "-f", "lavfi", "-i", f"aevalsrc={voice}:duration=2:sample_rate=44100")
    return make(file, *PICTURE, *late, "-map", "1:v", "-map", "2:a", "-c:v", "mpeg4", "-c:a", "aac")


def refusal(file: Path, longest: int = HOUR) -> EngineError:
    with pytest.raises(EngineError) as failed:
        prepared(file, longest)
    return failed.value


def samples(file: Path) -> NDArray[np.int16]:
    read = ["ffmpeg", "-v", "error", "-i", str(file), "-f", "s16le", "-"]
    return np.frombuffer(subprocess.run(read, check=True, capture_output=True).stdout, "<i2")


def packets(file: Path) -> bytes:
    """A checksum of the sound as it is encoded."""
    copy = ["ffmpeg", "-v", "error", "-i", str(file), "-map", "0:a", "-c", "copy", "-f", "md5", "-"]
    return subprocess.run(copy, check=True, capture_output=True).stdout


def declared_length(file: Path) -> float:
    ask = ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(file)]
    return float(subprocess.run(ask, check=True, capture_output=True, text=True).stdout)


# What comes out


def test_a_video_gives_the_sound_that_is_heard_and_its_own_untouched(tmp_path: Path) -> None:
    video = make(tmp_path / "video.mp4", *VIDEO)
    made = prepared(video)
    heard = samples(tmp_path / "sound")
    assert hashlib.sha256(heard.tobytes()).hexdigest() == made.sound_hash, "of the samples, not of the FLAC file"
    assert made.duration == round(len(heard) / 16) and abs(made.duration - 2000) < 30, "milliseconds at 16 kHz"
    assert packets(tmp_path / "track") == packets(video)
    assert (made.track, made.warnings) == ("audio/mp4", ())
    assert made.decoder.startswith("ffmpeg 6.1.1"), "another version may give other samples (record 0008)"


@pytest.mark.parametrize(
    ("name", "codec", "kind"),
    [
        ("video.mkv", "libmp3lame", "audio/mpeg"),
        ("video.webm", "libopus", "audio/ogg"),
        ("video.mkv", "flac", "audio/flac"),
        ("video.mov", "pcm_s16be", "audio/x-matroska"),
    ],
)
def test_the_sound_of_a_video_is_copied_whatever_its_codec(tmp_path: Path, name: str, codec: str, kind: str) -> None:
    pictures = "libvpx" if name.endswith("webm") else "mpeg4"
    video = make(tmp_path / name, *PICTURE, "-c:v", pictures, "-c:a", codec)
    assert prepared(video).track == kind and packets(tmp_path / "track") == packets(video)


def test_of_several_tracks_the_one_that_is_heard_is_copied(tmp_path: Path) -> None:
    both = ("-f", "lavfi", "-i", "sine=duration=2", "-map", "1:v", "-map", "2:a", "-map", "0:a", "-c:v", "mpeg4")
    second = ("-disposition:a:0", "0", "-disposition:a:1", "default", "-c:a", "flac")
    video = make(tmp_path / "video.mkv", *PICTURE, *both, *second)
    made = prepared(video)
    alone = prepare(tmp_path / "track", tmp_path / "again", tmp_path / "none", HOUR)
    assert (made.track, alone.track) == ("audio/x-matroska", None) and alone.sound_hash == made.sound_hash


def test_a_cover_makes_no_video(tmp_path: Path) -> None:
    cover = ("-f", "lavfi", "-i", "color=size=64x64:duration=1:rate=1", "-map", "0:a", "-map", "1:v")
    song = make(tmp_path / "song.mp3", *cover, "-c:v", "mjpeg", "-disposition:v", "attached_pic")
    assert prepared(song).track is None and not (tmp_path / "track").exists()


def test_sound_that_begins_late_is_heard_when_it_is_played(tmp_path: Path) -> None:
    """ffmpeg leaves the silence out, and each word would come 1.5 s too early."""
    begins = []
    for late in ("0", "1.5"):
        assert prepared(late_video(tmp_path / "video.mp4", late)).warnings == ()
        begins.append(int(np.argmax(np.abs(samples(tmp_path / "sound")) > 1000)))
    assert abs(begins[1] - begins[0] - 24_000) <= 16, "a video counts in milliseconds"


def test_only_what_the_edit_list_plays_is_heard(tmp_path: Path) -> None:
    prepared(late_video(tmp_path / "video.mp4", "0"))
    whole = samples(tmp_path / "sound")
    video = late_video(tmp_path / "video.mp4", "1")
    data = bytearray(video.read_bytes())
    entries = data.index(b"elst", data.index(b"soun") - 300) + 12
    lead_in = 1024  # samples that the encoder puts before every sound
    second_of_silence, from_half_a_second_on = (1000, -1, 1 << 16), (1000, lead_in + 22_050, 1 << 16)
    struct.pack_into(">IiIIiI", data, entries, *second_of_silence, *from_half_a_second_on)
    video.write_bytes(data)
    assert prepared(video).duration == 2000
    heard = samples(tmp_path / "sound")
    edge = 100  # where the sound is cut, the resampler knows no neighbours
    assert not heard[:16_000].any() and np.array_equal(
        heard[16_000 + edge : -edge], whole[8_000 + edge : 24_000 - edge]
    )


def test_a_voice_that_two_channels_cancel_is_heard(tmp_path: Path) -> None:
    turned = make(tmp_path / "turned.wav", voice=f"{VOICE}|-{VOICE}")
    assert prepared(turned).warnings == ("stereo_out_of_phase",)
    heard = samples(tmp_path / "sound")
    assert not prepared(make(tmp_path / "plain.wav")).warnings
    assert np.abs(heard.astype(int) - samples(tmp_path / "sound")).max() <= 1


@pytest.mark.parametrize(
    "voice",
    [
        f"{VOICE}|{VOICE}",
        f"{VOICE}|0",
        f"{VOICE}|0.3*sin(3100*t)",  # two sounds that have nothing to do with each other
        f"{VOICE}|-0.083*{VOICE}+0.0685*sin(3100*t)",  # a trace of the voice, turned, under something else
        "0.00005*sin(2500*t)|-0.00005*sin(2500*t)",  # as good as silent
    ],
)
def test_other_stereo_is_mixed_as_it_is(tmp_path: Path, voice: str) -> None:
    assert prepared(make(tmp_path / "stereo.wav", voice=voice)).warnings == ()


# What is said of a file


def test_a_download_that_broke_off_is_told(tmp_path: Path) -> None:
    for name in ("song.mp3", "song.m4a"):
        whole = make(tmp_path / name, "-movflags", "faststart", seconds=10)
        assert prepared(whole).warnings == ()
        whole.write_bytes(whole.read_bytes()[: whole.stat().st_size // 2])
        made = prepared(whole)
        assert made.warnings == ("audio_shorter_than_declared",) and 3000 < made.duration < 7000, name


def test_so_is_one_whose_length_can_only_be_guessed(tmp_path: Path) -> None:
    """An MP3 may say how large it is, and not how long. Then its length is guessed, here twice too long."""
    song = make(tmp_path / "song.mp3", "-q:a", "4", voice="if(lt(t\\,5)\\,0\\,random(0)-0.5)", seconds=20)
    data = bytearray(song.read_bytes())
    said = data.index(b"Xing") + 4
    _, _, size = struct.unpack_from(">III", data, said)
    struct.pack_into(">II", data, said, 2, size)
    song.write_bytes(data)
    assert declared_length(song) > 35 and prepared(song).warnings == ()
    song.write_bytes(data[: len(data) // 2])
    assert prepared(song).warnings == ("audio_shorter_than_declared",)


def test_so_is_an_mp4_that_holds_less_than_its_track_says(tmp_path: Path) -> None:
    song = make(tmp_path / "song.m4a", "-use_editlist", "0")
    data = bytearray(song.read_bytes())
    clock = data.index(b"mdhd") + 16
    struct.pack_into(">I", data, clock + 4, 5 * 44_100)
    song.write_bytes(data)
    assert prepared(song).warnings == ("audio_shorter_than_declared",)


def test_a_video_that_outlasts_its_sound_is_whole(tmp_path: Path) -> None:
    picture = ("-f", "lavfi", "-i", "color=size=64x64:duration=20:rate=1", "-c:v", "mpeg4")
    assert prepared(make(tmp_path / "video.mkv", *picture)).warnings == ()


def test_less_than_a_second_is_told(tmp_path: Path) -> None:
    assert prepared(make(tmp_path / "short.wav", seconds=0.9)).warnings == ("audio_very_short",)


def test_what_is_wrong_with_a_file_is_said_for_good(tmp_path: Path) -> None:
    upload = tmp_path / "upload"
    upload.touch()
    files = {
        "empty_file": upload,
        "no_audio_stream": make(tmp_path / "silent.mp4", *PICTURE, "-map", "1:v"),
        "audio_too_short": make(tmp_path / "click.wav", seconds=0.09),
        "no_audio_samples": make(tmp_path / "nothing.wav", "-frames:a", "0"),
    }
    broken = make(tmp_path / "broken.m4a")
    data = broken.read_bytes()
    begins, size = data.index(b"mdat") + 4, int.from_bytes(data[data.index(b"mdat") - 4 : data.index(b"mdat")], "big")
    broken.write_bytes(data[:begins] + bytes(size - 8) + data[begins + size - 8 :])
    (tmp_path / "text.mp3").write_text("no sound at all")
    for code, file in (files | {"decode_failed": broken, "not_audio": tmp_path / "text.mp3"}).items():
        failed = refusal(file)
        assert (failed.code, failed.retryable) == (code, False), failed
        assert code in get_args(FileCode), "the callers know it"


# Rule 1 of docs/security.md: a list of formats, at every call


@pytest.mark.parametrize("name", ["upload", "upload.m3u8"])
def test_a_list_does_not_lead_to_the_files_of_others(tmp_path: Path, name: str) -> None:
    other = make(tmp_path / "other.mp4")
    lists = {
        "DASH": '<?xml version="1.0"?><MPD xmlns="urn:mpeg:dash:schema:mpd:2011" type="static" '
        'mediaPresentationDuration="PT2S" profiles="urn:mpeg:dash:profile:isoff-on-demand:2011"><Period>'
        '<AdaptationSet mimeType="audio/mp4"><Representation id="1" bandwidth="64000" codecs="mp4a.40.2">'
        f"<BaseURL>file://{other}</BaseURL><SegmentBase/></Representation></AdaptationSet></Period></MPD>",
        "HLS": f"#EXTM3U\n#EXT-X-TARGETDURATION:2\n#EXTINF:2,\nfile://{other}\n#EXT-X-ENDLIST\n",
        "concat": f"ffconcat version 1.0\nfile {other.name}\n",
    }
    followed = []
    for kind, text in lists.items():
        upload = tmp_path / name
        upload.write_text(text)
        assert refusal(upload).code == "not_audio", kind
        alone = subprocess.run(["ffprobe", "-v", "error", "-show_streams", str(upload)], capture_output=True)
        followed += [kind] if b"codec_type=audio" in alone.stdout else []
    assert "DASH" in followed and "concat" in followed, "ffmpeg by itself follows them"


Wrapped = Callable[..., list[str]]


@pytest.fixture
def wrapped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Wrapped:
    """Puts itself before both tools: writes down each call and, at the call of that number, does something else."""
    calls = tmp_path / "calls"

    def wrap(at: int = 0, does: str = "") -> list[str]:
        for name in ("ffmpeg", "ffprobe"):
            script = tmp_path / "bin" / name
            script.parent.mkdir(exist_ok=True)
            count = f'echo "{name} $*" >> {calls}\n[ $(wc -l < {calls}) != {at} ] || {{ {does or ":"}; }}'
            script.write_text(f'#!/bin/sh\n{count}\nexec /usr/bin/{name} "$@"\n')
            script.chmod(0o755)
        monkeypatch.setenv("PATH", f"{tmp_path}/bin:{os.environ['PATH']}")
        return calls.read_text().splitlines() if calls.exists() else []

    return wrap


@pytest.fixture(scope="module")
def most_calls(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A video for which every call is made: in stereo, and with a sound that begins late."""
    return late_video(tmp_path_factory.mktemp("video") / "video.mp4", "1", voice=f"{VOICE}|{VOICE}")


CALLS = ("probe", "both channels", "decode", "decode by the edit list", "store", "version", "copy the track")


def test_every_look_into_an_upload_has_the_list(most_calls: Path, wrapped: Wrapped) -> None:
    wrapped()
    assert abs(prepared(most_calls).duration - 3000) < 2
    calls = wrapped()
    looks = [call for call in calls if most_calls.name in call]
    assert (len(calls), len(looks)) == (len(CALLS), 5), calls
    for call in looks:
        before = call.split(" -i ")[0]  # ffprobe has no -i
        assert "-protocol_whitelist file -format_whitelist mov,mp4," in before, call


# Rule 2: a file is not blamed for what went wrong here

ENDS = {
    "is killed": "kill -9 $$",
    "is asked to stop": "exit 255",
    "is not there": "exit 127",
    "has no memory": "echo 'Error: Cannot allocate memory' >&2; exit 1",
    "has no memory and goes on": "echo 'Error: Cannot allocate memory' >&2",
    "breaks off its answer": "echo '{'; exit 1",  # ffprobe with too little memory, and not a word of that
    "has no thread and waits": "echo 'pthread_create failed: Resource temporarily unavailable' >&2; exec sleep 60",
}


@pytest.mark.parametrize(
    ("call", "ends"),
    [(call, "is killed") for call in CALLS]
    + [("probe", "breaks off its answer")]
    + [("decode", ends) for ends in ENDS if ends not in ("is killed", "breaks off its answer")],
)
def test_a_tool_that_does_not_end_by_itself_is_our_trouble(
    most_calls: Path, wrapped: Wrapped, call: str, ends: str
) -> None:
    wrapped(CALLS.index(call) + 1, ENDS[ends])
    began = time.monotonic()
    failed = refusal(most_calls)
    assert (failed.code, failed.retryable) == ("internal", True), failed
    assert time.monotonic() - began < 30, "nobody waits for what does not come"


def test_so_is_a_place_that_cannot_be_read_or_written(tmp_path: Path) -> None:
    song, there = make(tmp_path / "song.mp3"), tmp_path / "sound"
    full, nowhere, missing = Path("/dev/full"), tmp_path / "no folder" / "sound", tmp_path / "missing"
    for file, sound in ((song, full), (song, nowhere), (missing, there), (tmp_path, there)):
        with pytest.raises(EngineError) as failed:
            prepare(file, sound, tmp_path / "track", HOUR)
        assert (failed.value.code, failed.value.retryable) == ("internal", True), (file, sound, failed.value)


def test_a_tool_gets_no_more_memory_than_it_may_have(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    song = make(tmp_path / "song.mp3")
    monkeypatch.setattr(tools, "_MEMORY", 100_000_000)  # less than it needs to begin
    assert refusal(song).code == "internal"


def test_limits_that_cannot_be_set_are_our_trouble_too(tmp_path: Path) -> None:
    song = make(tmp_path / "song.mp3")
    begin = "import sys; from pathlib import Path; from projectq_engine import prepare; "
    call = begin + "prepare(*map(Path, sys.argv[1:]), longest=9)"
    tight = ["prlimit", "--as=3000000000", sys.executable, "-c", call, str(song), "x", "x"]  # less than a tool gets
    assert "EngineError: internal: ffprobe" in subprocess.run(tight, capture_output=True, text=True).stderr


# Rule 3: what a file holds decides, and not what it declares; and rule 4


def test_a_recording_may_be_as_long_as_the_longest(tmp_path: Path) -> None:
    song = make(tmp_path / "song.wav")
    assert prepared(song, longest=2000).duration == 2000
    failed = refusal(song, longest=1999)
    assert (failed.code, failed.retryable) == ("too_long", False)


def test_a_length_that_is_only_guessed_refuses_nobody_and_warns_nobody(tmp_path: Path) -> None:
    quiet_first = "if(lt(t\\,20)\\,0\\,random(0)-0.5)"
    song = make(tmp_path / "song.aac", "-b:a", "192k", voice=quiet_first, seconds=40)
    assert declared_length(song) > 61, "a program guesses it from how the file begins"
    made = prepared(song, longest=60_000)
    assert abs(made.duration - 40_000) < 100 and made.warnings == ()


def test_more_sound_than_accepted_is_neither_written_nor_kept(tmp_path: Path) -> None:
    long = make(tmp_path / "long.aac", "-b:a", "192k", voice="if(lt(t\\,2)\\,random(0)-0.5\\,0)", seconds=100)
    assert declared_length(long) < 30, "it says that it is short"
    assert refusal(long, longest=30_000).code == "too_long" and not (tmp_path / "sound").exists()
    assert len(tools.decode(long, 1000)) == 2 * 1000, "no more is taken than was asked for"


def test_silence_that_is_only_declared_is_never_made(tmp_path: Path) -> None:
    video = late_video(tmp_path / "video.mp4", "4000000")
    assert video.stat().st_size < 100_000, "and it asks for 128 GB of silence"
    assert refusal(video).code == "too_long"


def test_a_track_that_a_file_repeats_does_not_fill_the_disk(tmp_path: Path) -> None:
    """The table of an MP4 can name one piece of sound again and again."""
    picture = ("-f", "lavfi", "-i", "color=size=64x64:duration=60:rate=2", "-c:v", "mpeg4")
    video = make(tmp_path / "video.mov", *picture, "-c:a", "pcm_s16le", "-movflags", "faststart", seconds=60)
    data = bytearray(video.read_bytes())
    sound = data.index(b"soun")
    chunks = data.index(b"stco", sound) + 4
    count = int.from_bytes(data[chunks + 4 : chunks + 8], "big")
    first = data[chunks + 8 : chunks + 12]
    data[chunks + 8 : chunks + 8 + 4 * count] = first * count
    video.write_bytes(data[: int.from_bytes(first, "big") + 100_000])  # its first second, and the table
    assert refusal(video).code == "decode_failed"
    assert (tmp_path / "track").stat().st_size < 2_000_000
