"""`prepare`, on files made here with ffmpeg. That it gives what engine1-fork gave, on real recordings, is shown by
`python -m tests.parity prepare` (docs/engine.md)."""

import errno
import hashlib
import json
import os
import re
import struct
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path, PosixPath
from typing import IO, Any, get_args

import numpy as np
import pytest
from numpy.typing import NDArray
from projectq_contracts.node import FileCode
from projectq_engine import EngineError, Prepared, prepare
from projectq_engine.preparing import tools
from projectq_engine.preparing.declared import look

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


def late_video(file: Path, seconds: str, voice: str = VOICE, *how: str) -> Path:
    late = ("-itsoffset", seconds, "-f", "lavfi", "-i", f"aevalsrc={voice}:duration=2:sample_rate=44100")
    codecs = ("-c:v", "libvpx", "-c:a", "libopus") if file.suffix == ".webm" else ("-c:v", "mpeg4", "-c:a", "aac")
    return make(file, *PICTURE, *late, "-map", "1:v", "-map", "2:a", *codecs, *how)


def begins(file: Path) -> int:
    """Where the voice in what the engine hears of a file begins, in samples."""
    prepared(file)
    return int(np.argmax(np.abs(samples(file.with_name("sound"))) > 1000))


def with_its_clock(file: Path, time: str) -> Path:
    """6 s of a voice in 300 packets, with another time on each: ffmpeg's formula for it, where N is the packet's number
    and PTS its time by now."""
    return make(file, "-c:a", "libopus", "-bsf:a", f"setts=pts='{time}':dts='{time}'", seconds=6)


def refusal(file: Path, longest: int = HOUR) -> EngineError:
    with pytest.raises(EngineError) as failed:
        prepared(file, longest)
    return failed.value


def samples(file: Path, *which: str) -> NDArray[np.int16]:
    """What ffmpeg by itself makes of a file, as the engine hears it."""
    read = ["ffmpeg", "-v", "error", "-i", str(file), *which, "-ac", "1", "-ar", "16000", "-f", "s16le", "-"]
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
    assert np.array_equal(heard, samples(video)), "ffmpeg's own decoding, where it has followed the edit list"
    assert packets(tmp_path / "track") == packets(video)
    assert (made.track, made.warnings) == ("audio/mp4", ())
    assert made.decoder.startswith("ffmpeg 6.1.1"), "another version may give other samples (record 0008)"


@pytest.mark.parametrize(
    ("name", "codec", "kind"),
    [
        ("video.mp4", "aac", "audio/mp4"),
        ("video.mp4", "libmp3lame", "audio/mp4"),
        ("video.mkv", "flac", "audio/mp4"),
        ("video.webm", "libopus", "audio/mp4"),  # a WebM by itself would not say that it begins late
        ("video.mkv", "libvorbis", "audio/ogg"),
        ("video.mov", "pcm_s16le", "audio/quicktime"),
        ("video.mov", "pcm_s8", "audio/quicktime"),  # Matroska cannot hold it
        ("video.mp4", "ac3", "audio/quicktime"),
        ("video.mkv", "wavpack", "audio/x-matroska"),  # nothing else can
    ],
)
def test_the_sound_of_a_video_is_copied_and_nothing_else(tmp_path: Path, name: str, codec: str, kind: str) -> None:
    """Whatever its codec, with its late start, and with no word of what else the video tells: where it was taken,
    for example."""
    (tmp_path / "told").write_text(
        ";FFMETADATA1\ntitle=SECRET\ncomment=SECRET\nlocation=+21.4225+039.8262/SECRET\n"
        "[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=2000\ntitle=SECRET\n"
    )
    (tmp_path / "words.srt").write_text("1\n00:00:00,000 --> 00:00:02,000\nSECRET\n")
    pictures, words = {"webm": ("libvpx", "webvtt"), "mkv": ("mpeg4", "srt")}.get(
        name[-4:].strip("."), ("mpeg4", "mov_text")
    )
    late = ("-itsoffset", "1.5", "-f", "lavfi", "-i", f"aevalsrc={VOICE}:duration=2:sample_rate=48000")
    more = (
        "-i",
        str(tmp_path / "words.srt"),
        "-i",
        str(tmp_path / "told"),
        "-map",
        "1:v",
        "-map",
        "2:a",
        "-map",
        "3:s",
    )
    told = ("-map_metadata", "4", "-map_chapters", "4", "-metadata:s:a", "title=SECRET", "-c:s", words)
    video = make(tmp_path / name, *PICTURE, *late, *more, *told, "-c:v", pictures, "-c:a", codec, "-strict", "-2")
    assert video.read_bytes().count(b"SECRET") >= 5
    assert prepared(video).track == kind and packets(tmp_path / "track") == packets(video)
    assert b"SECRET" not in (tmp_path / "track").read_bytes()
    ask = ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,start_time:chapter=id", "-of", "json"]
    held = json.loads(subprocess.run([*ask, str(tmp_path / "track")], check=True, capture_output=True).stdout)
    [stream] = held["streams"]
    assert stream["codec_type"] == "audio" and abs(float(stream["start_time"]) - 1.5) < 0.03
    assert not held["chapters"]


@pytest.mark.parametrize(
    ("name", "codec", "kind"), [("v.webm", "libopus", "audio/webm"), ("v.mp4", "ac3", "audio/x-matroska")]
)
def test_a_sound_that_begins_with_its_video_goes_into_a_file_of_its_own_kind(
    tmp_path: Path, name: str, codec: str, kind: str
) -> None:
    pictures = "libvpx" if name.endswith("webm") else "mpeg4"
    assert prepared(make(tmp_path / name, *PICTURE, "-c:v", pictures, "-c:a", codec)).track == kind


def test_the_comments_inside_a_vorbis_header_are_not_copied(tmp_path: Path) -> None:
    video = make(tmp_path / "video.mkv", *PICTURE, "-c:v", "mpeg4", "-c:a", "libvorbis")
    data = bytearray(video.read_bytes())
    maker = data.index(b"\x03vorbis") + 7 + 4  # the first of the comments: which program wrote them
    data[maker : maker + 6] = b"SECRET"
    video.write_bytes(data)
    assert prepared(video).track == "audio/ogg" and b"SECRET" not in (tmp_path / "track").read_bytes()


@pytest.mark.parametrize(("name", "words"), [("video.mkv", "srt"), ("video.mp4", "ttml")])
def test_of_several_sounds_one_is_heard_measured_and_copied(tmp_path: Path, name: str, words: str) -> None:
    """The one that is marked as the default, here the second. Subtitles that ffmpeg cannot read do not disturb it."""
    (tmp_path / "words.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nword\n")
    late = ("-itsoffset", "1.5", "-f", "lavfi", "-i", f"aevalsrc={VOICE}:duration=2:sample_rate=44100")
    more = ("-i", str(tmp_path / "words.srt"), "-map", "1:v", "-map", "0:a", "-map", "2:a", "-map", "3:s")
    second = ("-disposition:a:0", "0", "-disposition:a:1", "default", "-c:v", "mpeg4", "-c:a", "aac", "-c:s", words)
    video = make(tmp_path / name, *PICTURE, *late, *more, *second, "-strict", "-2", voice="0.1*sin(900*t)")
    made = prepared(video)
    tracks = samples(video, "-map", "0:a:1"), samples(tmp_path / "track")
    assert made.track == "audio/mp4" and np.array_equal(*tracks)
    assert np.abs(tracks[0]).max() > 5000 and np.abs(samples(tmp_path / "sound")).max() > 5000, "the first is soft"
    assert abs(made.duration - 3500) < 50


OTHER = "0.1*sin(900*t)"
SOUNDS = {
    "the voice, marked as the default": ((OTHER, "0", ()), (VOICE, "default", ())),
    "a default that is empty": ((VOICE, "default", ("empty",)), (OTHER, "0", ())),
    "a default that is empty for long": ((VOICE, "default", ("-itsoffset", "10")), (OTHER, "0", ())),
    "a longer one before the default": ((OTHER, "0", ("-stream_loop", "4")), (VOICE, "default", ())),
    "a stereo comment beside a voice in six channels": (
        (f"{OTHER}|{OTHER}", "comment", ()),
        (f"{OTHER}|{OTHER}|{VOICE}|0|0|0", "0", ()),
    ),
}


def several(video: Path, sounds: str, *how: str) -> Path:
    """A video with these sounds. how: ffmpeg's options for it."""
    inputs: list[str] = []
    marks: list[str] = []
    for number, (samples_of, mark, reading) in enumerate(SOUNDS[sounds]):
        one = make(video.with_name(f"{number}.mka"), "-c:a", "aac", voice=samples_of)
        empty = "empty" in reading
        inputs += [*(() if empty else reading), "-i", str(one)]
        marks += ["-map", f"{number + 1}:a", f"-disposition:a:{number}", mark]
        marks += [f"-bsf:a:{number}", "noise=drop=1"] if empty else []
    made = [*PICTURE, *inputs, "-map", "0:v", *marks, "-c:v", "mpeg4", "-c:a", "copy", *how, str(video)]
    subprocess.run(["ffmpeg", "-v", "error", "-y", *made], check=True)
    return video


@pytest.mark.parametrize("sounds", SOUNDS)
def test_of_several_sounds_the_one_that_ffmpeg_takes_is_heard(tmp_path: Path, sounds: str) -> None:
    """And measured, and copied."""
    video = several(tmp_path / "video.mkv", sounds)
    made = prepared(video)
    heard, by_itself = samples(tmp_path / "sound"), samples(video)
    late = 160_000 if "for long" in sounds else 0  # ffmpeg by itself leaves out the silence before it
    assert not heard[:late].any() and np.array_equal(heard[late:], by_itself)
    assert np.array_equal(by_itself, samples(tmp_path / "track"))
    assert made.warnings == () and np.abs(heard).max() > 1000


def test_a_file_does_not_say_itself_which_sound_is_heard(tmp_path: Path) -> None:
    """ffmpeg prints the language of the sound it takes as it stands, with line breaks: here like a line of its own."""
    video = several(tmp_path / "video.mkv", "the voice, marked as the default")
    lie = ["-metadata:s:a:1", "language=eng\n  Stream #0:1 -> #0:0 (copy)", str(tmp_path / "lie.mkv")]
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-map", "0", "-c", "copy", *lie], check=True)
    assert prepared(tmp_path / "lie.mkv") == prepared(video)


@pytest.mark.parametrize(
    ("name", "tag"), [("song.mp3", "lyrics"), ("song.m4a", "description"), ("song.mka", "comment")]
)
def test_a_recitation_may_bring_all_its_words(tmp_path: Path, name: str, tag: str) -> None:
    (tmp_path / "words").write_text(f";FFMETADATA1\n{tag}=" + "\\\n".join(f"verse {n}" for n in range(1500)) + "\n")
    song = make(tmp_path / name, "-i", str(tmp_path / "words"), "-map_metadata", "1")
    shown = subprocess.run(["ffmpeg", "-i", str(song)], capture_output=True, text=True).stderr
    assert "verse 1499" in shown, "it is there, on lines of its own"
    assert abs(prepared(song).duration - 2000) < 80


@pytest.mark.parametrize("sounds", ["a default that is empty", "a longer one before the default"])
def test_so_it_is_in_an_mp4_that_is_written_in_pieces(tmp_path: Path, sounds: str) -> None:
    """Its table names each sound, before any of it is there."""
    video = several(tmp_path / "video.mp4", sounds, "-movflags", "frag_keyframe+empty_moov")
    assert prepared(video).warnings == () and np.array_equal(samples(tmp_path / "sound"), samples(video))


@pytest.mark.parametrize(
    "sounds", ["the voice, marked as the default", "a stereo comment beside a voice in six channels"]
)
def test_damaged_pictures_do_not_change_which_sound_is_heard(tmp_path: Path, sounds: str) -> None:
    """ffprobe gives no answer then, because it opens the pictures too. Nor does it matter how much the video tells."""
    hevc = ("-c:v", "libx265", "-x265-params", "log-level=none")
    long = "comment=" + "\n".join(f"verse {n}" for n in range(1500))
    video = several(tmp_path / "video.mkv", sounds, *hevc, "-metadata", long)
    whole = prepared(video)
    data = bytearray(video.read_bytes())
    header = data.index(b"\x63\xa2", data.index(b"V_MPEGH/ISO/HEVC")) + 4
    data[header + 26] ^= 0xFF
    video.write_bytes(data)
    alone = subprocess.run(["ffprobe", "-v", "error", "-show_streams", str(video)], capture_output=True)
    assert alone.returncode and prepared(video) == doubted(whole)


def doubted(made: Prepared) -> Prepared:
    """The same, but the clock could not be read: whether the captions fit is not certain, and that is told."""
    return replace(made, warnings=(*made.warnings, "sound_out_of_step"))


def test_neither_do_they_change_what_is_heard_of_it(tmp_path: Path) -> None:
    """That it begins late, and that its channels cancel each other."""
    late = ("-itsoffset", "1.5", "-f", "lavfi", "-i", f"aevalsrc={VOICE}|-{VOICE}:duration=2:sample_rate=44100")
    first = ("-f", "lavfi", "-i", f"aevalsrc={OTHER}:duration=2:sample_rate=44100")
    second = ("-map", "1:v", "-map", "2:a", "-map", "3:a", "-disposition:a:0", "0", "-disposition:a:1", "default")
    pictures = ("-c:v", "libx265", "-x265-params", "log-level=none", "-c:a", "aac")
    video = make(tmp_path / "video.mp4", *PICTURE, *first, *late, *second, *pictures)
    whole = prepared(video)
    assert whole.warnings == ("stereo_out_of_phase",) and abs(whole.duration - 3500) < 50
    assert prepared(damaged(video, b"hvcC", at=26)) == doubted(whole)


def test_a_film_without_sound_is_that_also_with_damaged_pictures(tmp_path: Path) -> None:
    film = tmp_path / "film.mkv"
    hevc = ["-c:v", "libx265", "-x265-params", "log-level=none", str(film)]
    subprocess.run(["ffmpeg", "-v", "error", *PICTURE, *hevc], check=True)
    data = bytearray(film.read_bytes())
    data[data.index(b"\x63\xa2", data.index(b"V_MPEGH/ISO/HEVC")) + 30] ^= 0xFF
    film.write_bytes(data)
    assert refusal(film).code == "no_audio_stream"


def test_a_copy_that_cannot_be_heard_is_not_kept(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """ffmpeg puts this codec into a MOV file, says that all is well, and cannot read it."""
    video = make(tmp_path / "video.mkv", *PICTURE, "-c:v", "mpeg4", "-c:a", "wmav2")
    for files, kind in ((tools._FILES_FOR_ANY, "audio/x-matroska"), (tools._FILES_FOR_ANY[1:], None)):
        monkeypatch.setattr(tools, "_FILES_FOR_ANY", files)
        made = prepared(video)
        assert (made.track, made.warnings) == (kind, () if kind else ("track_not_copied",))
        if kind:  # its decoder gives nothing for the first 92 ms, and the clock of the file says so
            track, heard = samples(tmp_path / "track"), samples(tmp_path / "sound")
            assert np.array_equal(track, heard[-len(track) :]) and not heard[: -len(track)].any()


def test_a_file_may_begin_at_any_moment(tmp_path: Path) -> None:
    """A sample after 0, for example. ffmpeg does not take a number that is written as 2.1e-05."""
    video = make(tmp_path / "video.mp4", *VIDEO)
    assert tools.copy_track(video, look(video).sound, tmp_path / "track", 1 / 48_000, False, False) == "audio/mp4"


def test_a_track_that_nothing_can_hold_does_not_fail_the_video(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tools, "_FILES_FOR_ANY", ())
    made = prepared(make(tmp_path / "video.mov", *PICTURE, "-c:v", "mpeg4", "-c:a", "pcm_s16le"))
    assert (made.track, made.warnings, made.duration) == (None, ("track_not_copied",), 2000)
    assert not (tmp_path / "track").exists()


def test_neither_does_one_that_would_fill_the_disk(tmp_path: Path) -> None:
    """The table of an MP4 can name one piece of sound again and again."""
    picture = ("-f", "lavfi", "-i", "color=size=64x64:duration=60:rate=2", "-c:v", "mpeg4")
    video = make(tmp_path / "video.mov", *picture, "-c:a", "pcm_s16le", "-movflags", "faststart", seconds=60)
    data = bytearray(video.read_bytes())
    chunks = data.index(b"stco", data.index(b"soun")) + 4
    count = int.from_bytes(data[chunks + 4 : chunks + 8], "big")
    first = data[chunks + 8 : chunks + 12]
    data[chunks + 8 : chunks + 8 + 4 * count] = first * count
    video.write_bytes(data[: int.from_bytes(first, "big") + 100_000])  # its first second, and the table
    made = prepared(video)
    assert (made.track, made.warnings) == (None, ("track_not_copied",)) and made.duration > 50_000
    assert not (tmp_path / "track").exists()


def test_a_cover_makes_no_video(tmp_path: Path) -> None:
    cover = ("-f", "lavfi", "-i", "color=size=64x64:duration=1:rate=1", "-map", "0:a", "-map", "1:v")
    song = make(tmp_path / "song.mp3", *cover, "-c:v", "mjpeg", "-disposition:v", "attached_pic")
    assert prepared(song).track is None and not (tmp_path / "track").exists()


IN_PIECES = ("-movflags", "frag_keyframe+empty_moov")


BLOCK = 380
"""Samples of silence that the encoder of AAC puts before a sound: 23 ms. A plain MP4 says that they are none of it;
other files play them when the sound begins at once."""
PRESKIP = 110
"""The same for Opus, 6.5 ms: they are left out, and the clock begins with them."""


@pytest.mark.parametrize(
    ("name", "how", "off"),
    [("v.mp4", (), 32), ("v.mp4", IN_PIECES, BLOCK), ("v.mkv", (), BLOCK), ("v.webm", (), PRESKIP)],
)
def test_sound_that_begins_late_is_heard_when_it_is_played(
    tmp_path: Path, name: str, how: tuple[str, ...], off: int
) -> None:
    """ffmpeg leaves the silence out, and each word would come too early."""
    at_once = begins(make(tmp_path / "voice.wav"))
    for late in (0, 0.2, 1.5):
        found = begins(late_video(tmp_path / name, str(late), VOICE, *how))
        assert abs(found - at_once - late * 16_000) <= off, f"{late} s late"


def test_so_it_is_in_a_file_that_does_not_begin_at_0(tmp_path: Path) -> None:
    video = late_video(tmp_path / "video.mkv", "1.5")
    whole = prepared(video)
    assert prepared(late_video(tmp_path / "video.mkv", "1.5", VOICE, "-output_ts_offset", "100")) == whole


@pytest.mark.parametrize(
    ("name", "codec"),
    [("s.webm", "libopus"), ("s.mkv", "aac"), ("s.mkv", "libmp3lame"), ("s.mkv", "libvorbis"), ("s.mp4", "aac")],
)
def test_a_piece_that_is_missing_is_silent_where_it_is_missing(tmp_path: Path, name: str, codec: str) -> None:
    """A recorder that was interrupted: after 40 s there is nothing for 2. The lengths that these files give of their
    packets are rounded, and added up they are off by most of a second here."""
    gap = "if(gte(PTS*TB,40),PTS+2/TB,PTS)"
    how = ("-ar", "48000", "-c:a", codec, "-bsf:a", f"setts=pts='{gap}':dts='{gap}'")
    made = prepared(make(tmp_path / name, *how, voice="0.3*sin(2500*t)", seconds=44))
    assert abs(made.duration - 46_000) <= 60 and made.warnings == ("audio_shorter_than_declared",), "and it is told"
    loud = np.array([part.max() > 1000 for part in np.array_split(np.abs(samples(tmp_path / "sound")), 460)])
    assert loud[:399].all() and not loud[402:419].any() and loud[422:458].all(), "in tenths of a second"


@pytest.mark.parametrize("seconds", [30, 30.05])
def test_so_it_is_when_the_edit_list_ends_within_a_block(tmp_path: Path, seconds: float) -> None:
    """ffmpeg gives the whole of the last block, here 128 ms. Taken for a list that ffmpeg has not followed, the gap was
    lost, and nothing was told of it."""
    gap = "if(gte(PTS*TB,20),PTS+1.5/TB,PTS)"
    how = ("-ar", "8000", "-c:a", "aac", "-bsf:a", f"setts=pts='{gap}':dts='{gap}'")
    song = make(tmp_path / "song.m4a", *how, voice="0.3*sin(2500*t)", seconds=seconds)
    assert abs(prepared(song).duration - seconds * 1000 - 1500) <= 130
    loud = np.array([part.max() > 1000 for part in np.split(np.abs(samples(tmp_path / "sound"))[: 31 * 16_000], 310)])
    assert loud[2:198].all() and not loud[203:213].any() and loud[218:].all(), "in tenths of a second"


def test_so_it_is_in_an_mp4_that_broke_off(tmp_path: Path) -> None:
    gap = "if(gte(PTS*TB,6),PTS+2/TB,PTS)"
    how = ("-c:a", "aac", "-bsf:a", f"setts=pts='{gap}':dts='{gap}'", "-movflags", "faststart")
    song = make(tmp_path / "song.m4a", *how, voice="0.3*sin(2500*t)", seconds=20)
    song.write_bytes(song.read_bytes()[: song.stat().st_size * 3 // 4])
    made, heard = prepared(song), np.abs(samples(tmp_path / "sound"))
    assert made.duration > 10_000 and made.warnings == ("audio_shorter_than_declared",)
    assert not heard[int(6.1 * 16_000) : int(7.9 * 16_000)].any() and heard[int(8.1 * 16_000) :][:1600].max() > 1000


def test_an_edit_list_counts_also_when_ffmpeg_does_not_follow_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """And the sound has a gap, 1 s after it begins, that is played as well. Here ffmpeg is told not to follow any."""
    gap = "if(gte(PTS*TB,2),PTS+0.5/TB,PTS)"
    video = late_video(tmp_path / "video.mp4", "1", VOICE, "-bsf:a", f"setts=pts='{gap}':dts='{gap}'")
    at_once = begins(make(tmp_path / "voice.wav"))
    monkeypatch.setattr(tools, "_LISTED", [*tools._LISTED, "-ignore_editlist", "1"])
    assert abs(begins(video) - at_once - 16_000) <= BLOCK and abs(prepared(video).duration - 3500) <= 50


def test_an_ogg_file_is_heard_as_ffmpeg_reads_it(tmp_path: Path) -> None:
    """It may hold several recordings, each with a clock that begins anywhere, and says of none that it is another. So
    a gap is told, and not put in."""
    song = with_its_clock(tmp_path / "song.ogg", "if(gte(N,100),PTS+12/TB,PTS)")
    made = prepared(song)
    assert made.duration == 6000 and "sound_out_of_step" in made.warnings
    assert np.array_equal(samples(tmp_path / "sound"), samples(song))
    began_at_30 = prepared(with_its_clock(tmp_path / "song.ogg", "PTS+30/TB"))
    assert "sound_out_of_step" not in began_at_30.warnings, "it begins anywhere"


def test_an_ogg_file_with_pictures_is_told(tmp_path: Path) -> None:
    """Its sound may begin after them, and that cannot be told from a clock that begins anywhere."""
    how = ("-c:v", "libtheora", "-c:a", "libopus")
    assert "sound_out_of_step" in prepared(make(tmp_path / "video.ogv", *PICTURE, *how)).warnings


def test_an_edit_list_that_plays_several_pieces_is_told(tmp_path: Path) -> None:
    """ffmpeg follows it, and the copied sound of a video may not be what is heard."""
    video = late_video(tmp_path / "video.mp4", "1")
    data = bytearray(video.read_bytes())
    entries = data.index(b"elst", data.index(b"soun") - 300) + 12
    struct.pack_into(">IiIIiI", data, entries, 500, 1024, 1 << 16, 500, 1024 + 44_100, 1 << 16)
    video.write_bytes(data)
    assert "sound_out_of_step" in prepared(video).warnings


@pytest.mark.parametrize("name", ["video.webm", "video.mkv", "video.mp4"])
def test_the_copied_sound_begins_as_late_as_what_is_heard(tmp_path: Path, name: str) -> None:
    how = IN_PIECES if name.endswith("mp4") else ()
    made = prepared(late_video(tmp_path / name, "1.5", VOICE, *how))
    heard = samples(tmp_path / "sound")
    (tmp_path / "alone").mkdir()
    alone = (tmp_path / "track").rename(tmp_path / "alone/video.mp4")
    assert made.track == "audio/mp4" and abs(prepared(alone).duration - made.duration) <= 50
    first, again = (int(np.argmax(np.abs(s) > 1000)) for s in (heard, samples(tmp_path / "alone/sound")))
    assert abs(first - again) <= BLOCK


@pytest.mark.parametrize(("codec", "late"), [("aac", 1), ("flac", 1), ("pcm_s16le", 0)])
def test_the_copied_sound_has_the_gaps_that_are_heard(tmp_path: Path, codec: str, late: int) -> None:
    """ffmpeg writes plain samples into a MOV one after the other: there the copy lost them."""
    time = f"PTS+{late}/TB+if(gte(PTS*TB,1),2/TB,0)"
    made = prepared(make(tmp_path / "video.mkv", *PICTURE, "-c:a", codec, "-bsf:a", f"setts=pts='{time}':dts='{time}'"))
    (tmp_path / "alone").mkdir()
    alone = (tmp_path / "track").rename(tmp_path / "alone/video")
    assert abs(made.duration - 4000 - late * 1000) <= 50 and abs(prepared(alone).duration - made.duration) <= 50


@pytest.mark.parametrize("pieces", [(), ("-movflags", "frag_keyframe+empty_moov+delay_moov")])
def test_so_it_does_when_the_pictures_begin_late_as_well(tmp_path: Path, pieces: tuple[str, ...]) -> None:
    """An MP4 counts from its own zero, and ffmpeg from what comes first: the copy began 1.5 s before the captions."""
    video = late_video(tmp_path / "late.mp4", "0")
    both = make(tmp_path / "video.mp4", "-itsoffset", "1.5", "-i", str(video), "-map", "1", "-c", "copy", *pieces)
    made, heard = prepared(both), begins(both)
    (tmp_path / "alone").mkdir()
    alone = (tmp_path / "track").rename(tmp_path / "alone/video.mp4")
    assert made.track == "audio/mp4" and heard > 1.4 * 16_000 and abs(begins(alone) - heard) <= BLOCK


@pytest.mark.parametrize(
    "pieces", ["frag_keyframe", "frag_keyframe+empty_moov", "frag_keyframe+empty_moov+delay_moov", "dash"]
)
def test_silence_that_is_right_raises_no_doubt(tmp_path: Path, pieces: str) -> None:
    """An MP4 in pieces may state the length of its first one, or leave out the silence between them."""
    time = "PTS+3/TB+if(gte(PTS*TB,4),2/TB,0)"
    picture = ("-f", "lavfi", "-i", "color=size=64x64:duration=6:rate=5", "-c:v", "mpeg4", "-g", "5")
    how = ("-c:a", "aac", "-bsf:a", f"setts=pts='{time}':dts='{time}'", "-movflags", pieces)
    made = prepared(make(tmp_path / "video.mp4", *picture, *how, seconds=6))
    assert abs(made.duration - 11_000) <= 50 and "sound_out_of_step" not in made.warnings


def test_neither_does_a_length_that_is_wrong_itself(tmp_path: Path) -> None:
    """It says 0.9 s, and there are 2 s of sound: a recorder that never came back to write the end."""
    video = late_video(tmp_path / "video.mkv", "1.5")
    data = bytearray(video.read_bytes())
    struct.pack_into(">d", data, data.index(b"\x44\x89\x88") + 3, 900.0)
    video.write_bytes(data)
    assert declared_length(video) == 0.9 and prepared(video).warnings == ()


def test_a_clip_that_was_cut_out_after_a_gap(tmp_path: Path) -> None:
    """The sound from before the cut is still in it, with its gap of 2 s. The list counts by the clock, so what it
    leaves out holds 2 s less sound: cut by samples as if there were no gap, every word came 2 s early."""
    gap = "if(gte(PTS*TB,3),PTS+2/TB,PTS)"
    how = ("-ar", "8000", "-c:v", "mpeg4", "-g", "99", "-c:a", "aac", "-bsf:a", f"setts=pts='{gap}':dts='{gap}'")
    picture = ("-f", "lavfi", "-i", "color=size=64x64:duration=16:rate=1", "-map", "1:v", "-map", "0:a")
    long = make(tmp_path / "long.mp4", *picture, *how, voice="0.3*sin(2500*t)*gte(t\\,10)", seconds=14)
    clip = tmp_path / "clip.mp4"
    copy = ["ffmpeg", "-v", "error", "-y", "-ss", "8", "-i", str(long), "-map", "0", "-c", "copy", str(clip)]
    subprocess.run(copy, check=True)
    assert clip.stat().st_size > 0.8 * long.stat().st_size, "all of the sound is in it"
    assert abs(begins(clip) - 4 * 16_000) <= 0.13 * 16_000, "played after 12 s, cut at 8"
    assert abs(prepared(clip).duration - 8000) <= 130


def test_a_clip_that_ends_before_its_sound_does(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Its list plays 5 s from 1 s on, and 2 s of these are a gap: so 3 s of sound, and not the next 2 as well. ffmpeg
    does not follow it here, and all of the sound is longer than what is accepted."""
    gap = "if(gte(PTS*TB,3),PTS+2/TB,PTS)"
    how = ("-c:a", "aac", "-bsf:a", f"setts=pts='{gap}':dts='{gap}'")
    song = make(tmp_path / "song.m4a", *how, voice="0.3*sin(2500*t)", seconds=10)
    data = bytearray(song.read_bytes())
    struct.pack_into(">Ii", data, data.index(b"elst") + 12, 5000, 1024 + 44_100)
    song.write_bytes(data)
    monkeypatch.setattr(tools, "_LISTED", [*tools._LISTED, "-ignore_editlist", "1"])
    assert abs(prepared(song, longest=6000).duration - 5000) <= 1
    loud = np.array([part.max() > 1000 for part in np.array_split(np.abs(samples(tmp_path / "sound")), 50)])
    assert loud[:19].all() and not loud[21:39].any() and loud[41:].all(), "in tenths of a second"


def test_a_clock_that_leaves_its_sound_is_told(tmp_path: Path) -> None:
    """Nothing is taken away for it, so the words come late from there on."""
    for back, warnings in ((2.5, ("sound_out_of_step",)), (0.5, ())):
        song = with_its_clock(tmp_path / "song.mkv", f"if(gte(N,150),PTS-{back}/TB,PTS)")
        assert prepared(song).warnings == warnings, back


@pytest.mark.parametrize("rate", [0.95, 1.05])
def test_so_it_is_in_an_mp4_and_none_of_its_sound_is_lost(tmp_path: Path, rate: float) -> None:
    """Its edit list ends where the clock says: with a slow one that is before the sound does."""
    song = make(tmp_path / "song.m4a", "-c:a", "aac", "-bsf:a", f"setts=pts='PTS*{rate}':dts='PTS*{rate}'", seconds=30)
    made = prepared(song)
    assert "sound_out_of_step" in made.warnings and abs(made.duration - 30_000) <= 50


@pytest.mark.parametrize("pictures", [(), ("-f", "lavfi", "-i", "color=size=64x64:duration=12:rate=5")])
def test_so_is_more_silence_than_the_file_is_long(tmp_path: Path, pictures: tuple[str, ...]) -> None:
    """One damaged byte in the time of the last whole cluster: nothing after it takes the jump back."""
    how = (*pictures, "-g", "5", "-c:a", "libopus", "-cluster_time_limit", "5000")
    song = make(tmp_path / "song.webm", *how, seconds=12)
    data = bytearray(song.read_bytes())
    data[[found.start(1) for found in re.finditer(IN_WEBM["of a cluster"], data, re.DOTALL)][-1]] ^= 0x40
    song.write_bytes(data)
    made = prepared(song)
    assert made.duration > 20_000 and made.warnings == ("sound_out_of_step",)


@pytest.mark.parametrize("codec", ["mp3", "vorbis"])
def test_a_sound_that_changes_its_form_stays_where_it_is(tmp_path: Path, codec: str) -> None:
    """One channel, and then two: ffmpeg begins its filters anew there. It is also what a damaged byte can look like."""
    kind, how = ("mp3", "libmp3lame") if codec == "mp3" else ("ogg", "libvorbis")
    one = make(tmp_path / f"1.{kind}", "-ac", "1", "-c:a", how)
    two = make(tmp_path / f"2.{kind}", "-ac", "2", "-c:a", how)
    both = tmp_path / f"both.{kind}"
    both.write_bytes(one.read_bytes() + two.read_bytes())
    prepared(both)
    assert np.array_equal(samples(tmp_path / "sound"), samples(both))


@pytest.mark.parametrize(
    "time",
    [
        "PTS+mod(N,3)*0.004/TB",  # it trembles, as that of a browser's recorder does
        "if(gte(N,150),PTS-2.5/TB,PTS)",  # it is set back in the middle
        "PTS*0.9",  # it is slower than the sound
        "PTS*1.005",  # it is faster
        "if(eq(N,150),PTS+7200/TB,PTS)",  # it jumps two hours ahead, and there it stops: ffmpeg's muxer sees to that
    ],
)
def test_a_clock_that_is_wrong_takes_nothing_away(tmp_path: Path, time: str) -> None:
    file = with_its_clock(tmp_path / "song.mkv", time)
    assert prepared(file).duration == 6000
    assert np.array_equal(samples(tmp_path / "sound"), samples(file)), "just what ffmpeg makes of it by itself"


IN_WEBM = {
    "of a packet": rb"\xa3[\x40-\xff].?\x81(..)\x80",
    "of a cluster": rb"\x1f\x43\xb6\x75.{1,8}?\xe7\x82(.)",
}
"""Where a time stands."""


@pytest.mark.parametrize("time", IN_WEBM.values(), ids=IN_WEBM)
def test_a_damaged_byte_in_the_clock_moves_nothing(tmp_path: Path, time: bytes) -> None:
    """The time stands once for a whole cluster, of 5 s: many packets after it follow on from the wrong one."""
    song = make(tmp_path / "song.webm", "-c:a", "libopus", "-cluster_time_limit", "5000", seconds=22)
    data = bytearray(song.read_bytes())
    times = [found.start(1) for found in re.finditer(time, data, re.DOTALL)]
    assert len(times) >= 3
    data[times[len(times) // 2]] ^= 0x40  # 16 s later than it was, or earlier
    song.write_bytes(data)
    assert prepared(song).duration == 22_000 and np.array_equal(samples(tmp_path / "sound"), samples(song))


def test_blocks_of_other_lengths_are_no_silence(tmp_path: Path) -> None:
    """A recorder may change them on the way: here from 20 ms to 120 and back."""
    parts = [
        make(tmp_path / f"{n}.webm", "-c:a", "libopus", "-frame_duration", ms)
        for n, ms in enumerate(("20", "120", "20"))
    ]
    (tmp_path / "parts").write_text("".join(f"file '{part}'\n" for part in parts))
    song = tmp_path / "song.webm"
    join = [
        "ffmpeg",
        "-v",
        "error",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(tmp_path / "parts"),
        "-c",
        "copy",
        str(song),
    ]
    subprocess.run(join, check=True)
    prepared(song)
    assert np.array_equal(samples(tmp_path / "sound"), samples(song))


def test_a_file_of_nothing_but_tiny_blocks_is_heard_without_its_clock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It could make us hold a list of any length."""
    monkeypatch.setattr(tools, "_BLOCKS", 1)
    song = with_its_clock(tmp_path / "song.webm", "if(gte(N,100),PTS+2/TB,PTS)")
    made = prepared(song)
    assert made.duration == 6000 and "sound_out_of_step" in made.warnings, "nobody knows, and that is told"


def test_so_it_is_in_a_file_that_broke_off_at_its_very_end(tmp_path: Path) -> None:
    video = late_video(tmp_path / "video.mp4", "1.5")
    whole = prepared(video)
    data = video.read_bytes()
    for lost in (1, 60):
        video.write_bytes(data[:-lost])
        assert prepared(video) == whole, lost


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


def test_so_it_is_when_the_channels_hold_a_mix_of_more(tmp_path: Path) -> None:
    """ffmpeg has another name for such a pair: a WAV file can say it in its header."""
    plain = make(tmp_path / "plain.wav", "-f", "s16le", voice=f"{VOICE}|-{VOICE}").read_bytes()
    a_mix, plain_samples = 0x6000_0000, bytes.fromhex("0100000000001000800000aa00389b71")
    form = struct.pack("<HHIIHHHHI", 0xFFFE, 2, 44_100, 4 * 44_100, 4, 16, 22, 16, a_mix) + plain_samples
    parts = b"WAVE" + b"fmt " + struct.pack("<I", len(form)) + form + b"data" + struct.pack("<I", len(plain)) + plain
    (tmp_path / "mix.wav").write_bytes(b"RIFF" + struct.pack("<I", len(parts)) + parts)
    assert prepared(tmp_path / "mix.wav").warnings == ("stereo_out_of_phase",)


def test_less_than_a_second_is_too_little_to_judge_two_channels(tmp_path: Path) -> None:
    short = make(tmp_path / "short.wav", voice=f"{VOICE}|-{VOICE}", seconds=0.9)
    assert prepared(short).warnings == ("audio_very_short",)


def test_only_two_channels_are_compared(tmp_path: Path) -> None:
    """In front they cancel each other, and there is a voice in the middle: other rules mix six channels into one."""
    around = make(tmp_path / "around.wav", voice=f"0.1*sin(900*t)|-0.1*sin(900*t)|0.02*{VOICE}|0|0|0")
    assert prepared(around).warnings == () and np.array_equal(samples(tmp_path / "sound"), samples(around))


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


def test_a_missing_tenth_is_told_and_a_missing_moment_is_not(tmp_path: Path) -> None:
    song = make(tmp_path / "song.m4a", "-movflags", "faststart", seconds=40)
    data = song.read_bytes()
    for part, warnings in ((0.9, ("audio_shorter_than_declared",)), (0.985, ())):
        song.write_bytes(data[: int(len(data) * part)])
        assert prepared(song).warnings == warnings, part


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
    late = make(tmp_path / "late.mkv", *VIDEO, "-af", "atrim=end=0.5,asetpts=PTS+1.2/TB")
    made = prepared(late)
    assert made.duration > 1500 and made.warnings == ("audio_very_short",), "the silence before it is no sound"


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


def damaged(file: Path, box: bytes, at: int) -> Path:
    """The same file with one other byte, so many after a name in it."""
    data = bytearray(file.read_bytes())
    data[data.index(box) + len(box) + at] ^= 0xFF
    file.write_bytes(data)
    return file


def test_a_damaged_sound_is_the_files_fault(tmp_path: Path) -> None:
    """ffprobe breaks off here as well, and the decoding says why."""
    song = damaged(make(tmp_path / "song.mka", "-c:a", "libvorbis"), b"\x05vorbis", at=2)
    failed = refusal(song)
    assert (failed.code, failed.retryable) == ("decode_failed", False), failed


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


CALLS = (
    "probe",
    "which sound",
    "both channels",
    "decode",
    "read the clock",
    "decode by the edit list",
    "store",
    "copy the track",
    "hear the track",
    "version",
)


def test_every_look_into_an_upload_has_the_list(most_calls: Path, wrapped: Wrapped) -> None:
    wrapped()
    assert abs(prepared(most_calls).duration - 3000) < 2
    calls = wrapped()
    looks = [call for call in calls if most_calls.name in call]
    assert (len(calls), len(looks)) == (len(CALLS), 7), calls
    for call in looks:
        before = call.split(" -i ")[0]  # ffprobe has no -i
        assert "-protocol_whitelist file -format_whitelist mov,mp4," in before, call


# Rule 2: a file is not blamed for what went wrong here

ENDS = {
    "is killed": "kill -9 $$",
    "is asked to stop": "exit 255",
    "is not there": "exit 127",
    "may not be started": "exit 126",
    "has no memory": "echo 'Error: Cannot allocate memory' >&2; exit 1",
    "has no room for its file": "echo 'Error writing trailer: No space left on device' >&2; exit 1",
    "has no memory and goes on": "echo 'Error: Cannot allocate memory' >&2",
    "breaks off its answer": "echo '{'; exit 1",  # ffprobe with too little memory, and not a word of that
    "has no thread and waits": "echo 'pthread_create failed: Resource temporarily unavailable' >&2; exec sleep 60",
}


@pytest.mark.parametrize(
    ("call", "ends"),
    [(call, "is killed") for call in CALLS]
    + [("probe", "breaks off its answer"), ("copy the track", "has no room for its file")]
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
    video, there = make(tmp_path / "video.mp4", *VIDEO), tmp_path / "there"
    full, nowhere = Path("/dev/full"), tmp_path / "no folder" / "file"
    for file in (tmp_path / "missing", tmp_path):
        assert refusal(file).code == "internal", file
    for sound, track in ((full, there), (nowhere, there), (there, full), (there, nowhere)):
        with pytest.raises(EngineError) as failed:
            prepare(video, sound, track, HOUR)
        assert (failed.value.code, failed.value.retryable) == ("internal", True), (sound, track, failed.value)


class HalfAFile:
    def __init__(self, whole: IO[bytes], half: int) -> None:
        self._whole, self._half = whole, half

    def __enter__(self) -> "HalfAFile":
        return self

    def __exit__(self, *_: object) -> None:
        self._whole.close()

    def read(self, size: int) -> bytes:
        if self._whole.tell() >= self._half:
            raise OSError(errno.EIO, os.strerror(errno.EIO))
        return self._whole.read(min(size, self._half))


class FailsHalfway(PosixPath):
    """A file on a disk that has lost the second half of it."""

    def open(self, *args: Any, **how: Any) -> Any:
        return HalfAFile(super().open(*args, **how), self.stat().st_size // 2)


def test_a_disk_that_fails_halfway_does_not_give_half_the_sound(tmp_path: Path) -> None:
    """ffmpeg takes it for the end of an Ogg file, and says nothing."""
    song = make(tmp_path / "song.ogg")
    failed = refusal(FailsHalfway(song))
    assert (failed.code, failed.retryable) == ("internal", True) and "Input/output" in failed.message


@pytest.mark.parametrize(
    ("call", "says"),
    [
        ("probe", "echo '[]'"),
        ("probe", """echo '{"streams": [{"codec_type": "audio"}]}'"""),
        ("decode", "head -c 9999 /dev/zero"),
        ("read the clock", ":"),
        ("read the clock", "echo 0.0"),
        ("read the clock", "echo soon; echo 1024"),
        ("read the clock", "echo 0.0; echo 1024; exit 1"),
        ("version", ":"),
    ],
)
def test_so_is_nonsense_from_a_tool(most_calls: Path, wrapped: Wrapped, call: str, says: str) -> None:
    wrapped(CALLS.index(call) + 1, f"{says}; exit 0")
    failed = refusal(most_calls)
    assert (failed.code, failed.retryable) == ("internal", True), failed


def test_the_tools_end_with_the_process_that_called(most_calls: Path, wrapped: Wrapped, tmp_path: Path) -> None:
    """Killing it is the only way to stop it."""
    wrapped(CALLS.index("decode") + 1, f"echo $$ > {tmp_path}/tool; exec sleep 60")
    begin = "import sys; from pathlib import Path; from projectq_engine import prepare; "
    call = begin + "prepare(*map(Path, sys.argv[1:]), longest=9)"
    outputs = (str(tmp_path / "sound"), str(tmp_path / "track"))
    with subprocess.Popen([sys.executable, "-c", call, str(most_calls), *outputs]) as process:
        until(lambda: (tmp_path / "tool").exists() and (tmp_path / "tool").read_text().strip() != "")
        tool = int((tmp_path / "tool").read_text())
        os.kill(tool, 0)  # it is there
        process.kill()
    until(lambda: not running(tool))


def until(comes: Callable[[], bool]) -> None:
    end = time.monotonic() + 20
    while not comes():
        assert time.monotonic() < end, "it does not come"
        time.sleep(0.02)


def running(process: int) -> bool:
    try:
        return "sleep" in Path(f"/proc/{process}/cmdline").read_text()
    except OSError:
        return False


def test_what_a_file_is_called_is_not_taken_for_trouble(tmp_path: Path) -> None:
    song = make(tmp_path / "song.mp3", "-metadata", "title=No space left on device", "-metadata", "comment=setpriv: x")
    assert prepared(song).warnings == ()


def test_a_refusal_does_not_repeat_what_a_file_tells(most_calls: Path, wrapped: Wrapped) -> None:
    says = "echo '    location : SECRET' >&2; echo 'Error opening output' >&2; exit 1"
    wrapped(CALLS.index("which sound") + 1, says)
    failed = refusal(most_calls)
    assert (failed.code, failed.message) == ("decode_failed", "Error opening output")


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
    assert len(tools.decode(long, 0, 1000)) == 2 * 1000, "no more is taken than was asked for"


def test_a_short_file_asks_for_no_more_memory_than_its_sound(tmp_path: Path) -> None:
    assert prepared(make(tmp_path / "song.wav"), longest=10**12).duration == 2000


@pytest.mark.parametrize("name", ["video.mp4", "video.mkv"])
def test_silence_that_is_only_declared_is_never_made(tmp_path: Path, name: str) -> None:
    video = late_video(tmp_path / name, "4000000")
    assert video.stat().st_size < 100_000, "and it asks for 128 GB of silence"
    assert refusal(video).code == "too_long"


def test_nor_when_it_is_declared_again_and_again(tmp_path: Path) -> None:
    file = with_its_clock(tmp_path / "song.mkv", "PTS+floor(N/50)*1000/TB")
    assert refusal(file, longest=600_000).code == "too_long"
