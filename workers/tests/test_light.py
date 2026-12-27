"""The light worker's two tasks, from files behind addresses to files behind addresses. With ENGINE1_ROOT set, also with
the real engine1-fork."""

import gzip
import hashlib
import json
import os
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from threading import Event
from typing import Any

import pytest
from hatchet_sdk import NonRetryableError
from projectq_contracts.captions import CaptionFile
from projectq_contracts.recognition import Recognition
from projectq_workers.attempt import carry_out
from projectq_workers.engine1.link import Engine1, Renderer
from projectq_workers.fault import Fault
from projectq_workers.light import Light

from tests.plane import ATTEMPT, DISPATCH, Plane, Task

ROOT = Path(__file__).parents[2]
EXAMPLES = ROOT / "packages/contracts/examples"
RECOGNITION = "019b4a10-7c00-7a01-8000-000000000001"
PLAYLIST = """<?xml version="1.0"?>
<MPD xmlns="urn:mpeg:dash:schema:mpd:2011" type="static" mediaPresentationDuration="PT2S"
 profiles="urn:mpeg:dash:profile:isoff-on-demand:2011"><Period><AdaptationSet mimeType="audio/mp4">
<Representation id="1" bandwidth="64000" codecs="mp4a.40.2"><BaseURL>file://{}</BaseURL><SegmentBase/></Representation>
</AdaptationSet></Period></MPD>"""
real = pytest.mark.skipif("ENGINE1_ROOT" not in os.environ, reason="needs engine1-fork: set ENGINE1_ROOT")


@pytest.fixture
def plane(tmp_path: Path) -> Iterator[Plane]:
    made = Plane(tmp_path)
    yield made
    made.close()


@pytest.fixture(scope="module")
def engine() -> Engine1:
    return Engine1(Path(os.environ["ENGINE1_ROOT"]), "/usr/bin/python3", ROOT / "data/quran/tanzil-uthmani-1.1.txt")


def _nothing(*_: Any) -> dict[str, Any]:
    raise AssertionError("not asked for")


nothing: Any = _nothing


def to_prepare(plane: Plane, upload: bytes, longest: int = 3_600_000) -> None:
    plane.order = {
        "step": "prepare",
        "attempt": ATTEMPT,
        "longest": longest,
        "read": plane.file("upload", upload),
        "write_sound": plane.file("sound", kind="audio/flac"),
        "write_track": plane.file("track"),
    }


def to_render(plane: Plane, recognition: bytes, source: str = "pickthall") -> None:
    plane.order = {
        "step": "render",
        "attempt": ATTEMPT,
        "recognition": RECOGNITION,
        "source": source,
        "read": plane.file("recognition", recognition),
        "write": plane.file("captions", kind="application/json"),
    }


def prepared(track: str | None) -> Callable[..., dict[str, Any]]:
    def prepares(file: Path, sound: Path, kept: Path, longest: int, stop: Event) -> dict[str, Any]:
        assert (file.read_bytes(), longest) == (b"a video", 3_600_000)
        sound.write_bytes(b"flac")
        if track:
            kept.write_bytes(b"its own sound")
        return {"sound_hash": "0a" * 32, "duration": 61_000, "decoder": "ffmpeg 6", "track": track, "warnings": []}

    return prepares


@pytest.mark.parametrize("track", ["audio/mp4", None])
def test_prepare_stores_the_sound_and_a_videos_own(plane: Plane, track: str | None) -> None:
    to_prepare(plane, b"a video")
    light = Light(prepared(track), nothing, "0")
    assert carry_out(Task(), plane.control, DISPATCH, lambda _: 60, light.prepare).outcome == "accepted"
    (said,) = plane.said("result")
    assert (said["sound_hash"], said["duration"], said["decoder"]) == ("0a" * 32, 61_000, "ffmpeg 6")
    assert (plane.files["/sound"], plane.types["/sound"]) == (b"flac", "audio/flac")
    if track:
        assert said["track"] == {"type": track, "bytes": len(b"its own sound")}
        assert (plane.files["/track"], plane.types["/track"]) == (b"its own sound", track)
    else:
        assert "track" not in said and "/track" not in plane.files
    assert [p["stage"] for p in plane.said("progress")] == ["read", "decode", "write"]


def example(name: str) -> tuple[bytes, dict[str, Any]]:
    heard = (EXAMPLES / "recognition/good" / name).read_bytes()
    return gzip.compress(heard), json.loads((EXAMPLES / "captions/good" / name).read_bytes())


def body_of(captions: dict[str, Any]) -> dict[str, Any]:
    return {name: value for name, value in captions.items() if name not in ("format", "recognition", "renderer")}


def test_render_stores_the_caption_file_and_what_the_job_shows(plane: Plane) -> None:
    heard, want = example("repeated-verse.json")
    to_render(plane, heard)
    light = Light(nothing, lambda recognised, source, stop: body_of(want), "7")
    carry_out(Task(), plane.control, DISPATCH, lambda _: 60, light.render)
    body, (said,) = plane.files["/captions"], plane.said("result")
    assert (said["bytes"], said["sha256"]) == (len(body), hashlib.sha256(body).hexdigest())
    assert json.loads(body) == want | {"renderer": "7", "recognition": RECOGNITION}
    assert (said["surahs"], said["review"]) == (want["surahs"], want["review"])


@pytest.mark.parametrize("read", [b"no gzip", gzip.compress(b"{}"), gzip.compress(b"[")])
def test_what_is_no_recognition_is_not_tried_again(plane: Plane, read: bytes) -> None:
    to_render(plane, read)
    with pytest.raises(NonRetryableError, match="^render_failed$"):
        carry_out(Task(), plane.control, DISPATCH, lambda _: 60, Light(nothing, nothing, "0").render)
    assert "/captions" not in plane.files


def test_a_wrong_caption_file_is_never_stored(plane: Plane) -> None:
    heard, want = example("repeated-verse.json")
    want["captions"][0]["end"] = want["duration"] + 1
    to_render(plane, heard)
    with pytest.raises(NonRetryableError, match="^render_failed$"):
        carry_out(Task(), plane.control, DISPATCH, lambda _: 60, Light(nothing, lambda *_: body_of(want), "0").render)
    assert "/captions" not in plane.files and "ends after the recording" in plane.said("failure")[0]["detail"]


def sound(path: Path, *options: str) -> bytes:
    made = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=300:duration=2", *options, str(path)]
    subprocess.run(made, check=True)
    return path.read_bytes()


def declared(path: Path) -> float:
    ask = ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)]
    return float(subprocess.run(ask, capture_output=True, text=True).stdout)


def more_than_it_declares(path: Path, seconds: int = 200) -> bytes:
    """Of its length a program sees less than 60 s: it guesses that of such a file from how it begins."""
    made = sound(
        path, "-f", "lavfi", "-i", f"anoisesrc=duration=2,apad=whole_dur={seconds}", "-map", "1:a", "-b:a", "192k"
    )
    assert declared(path) < 60
    return made


@real
def test_a_file_that_lies_does_not_fill_the_disk(engine: Engine1, tmp_path: Path) -> None:
    more_than_it_declares(tmp_path / "in.aac", 600)
    with pytest.raises(Fault, match="too_long"):
        engine.prepare(tmp_path / "in.aac", tmp_path / "sound", tmp_path / "track", 60_000, Event())
    written = sum(f.stat().st_size for f in tmp_path.iterdir() if f.name != "in.aac")
    assert 0 < written < 10_000_000, "its 600 s are 19 MB"


@real
def test_a_length_that_is_only_guessed_refuses_nobody(engine: Engine1, tmp_path: Path) -> None:
    quiet_first = "aevalsrc=if(lt(t\\,20)\\,0\\,random(0)-0.5):d=40:s=44100"
    made = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", quiet_first, "-b:a", "192k", str(tmp_path / "in.aac")]
    subprocess.run(made, check=True)
    assert declared(tmp_path / "in.aac") > 61, "a program guesses that it is too long"
    found = engine.prepare(tmp_path / "in.aac", tmp_path / "sound", tmp_path / "track", 60_000, Event())
    assert abs(found["duration"] - 40_000) < 100


@real
def test_silence_that_is_only_declared_does_not_fill_the_memory(engine: Engine1, tmp_path: Path) -> None:
    late = ["-itsoffset", "4000", "-f", "lavfi", "-i", "sine=duration=2", "-map", "0:v", "-map", "1:a", "-c:a", "aac"]
    picture = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=size=64x64:duration=2:rate=1"]
    subprocess.run([*picture, *late, str(tmp_path / "in.mp4")], check=True)
    assert (tmp_path / "in.mp4").stat().st_size < 100_000
    with pytest.raises(Fault, match="too_long: with the silence"):
        engine.prepare(tmp_path / "in.mp4", tmp_path / "sound", tmp_path / "track", 60_000, Event())


def tool(folder: Path, name: str, does: str) -> None:
    folder.mkdir(exist_ok=True)
    (folder / name).write_text(f"#!/bin/sh\n{does}\n")
    (folder / name).chmod(0o755)


@real
@pytest.mark.parametrize("what", ["ffprobe is killed", "ffmpeg is killed", "no ffmpeg", "nowhere to write"])
def test_our_own_trouble_is_no_verdict_on_the_file(tmp_path: Path, what: str) -> None:
    """A job ends for good with what is wrong with its file. That a node has no memory is not wrong with the file."""
    sound(tmp_path / "in.mp3")
    ours, folder = Engine1(Path(os.environ["ENGINE1_ROOT"]), "/usr/bin/python3", Path("none")), tmp_path
    if what == "nowhere to write":
        folder = tmp_path / "not there"
    else:
        ends = "echo setpriv: failed to execute >&2; exit 127" if what == "no ffmpeg" else "kill -9 $$"
        tool(tmp_path / "bin", "ffprobe" if "ffprobe" in what else "ffmpeg", ends)
        ours._environment["PATH"] = f"{tmp_path}/bin:{os.environ['PATH']}"
    with pytest.raises(Fault) as failed:
        ours.prepare(tmp_path / "in.mp3", folder / "sound", folder / "track", 60_000, Event())
    assert (failed.value.code, failed.value.retryable) == ("internal", True), failed.value.message


@real
def test_every_look_into_a_file_is_guarded(engine: Engine1, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule 1 of docs/security.md, for engine1-fork's own calls as well."""
    for name in ("ffmpeg", "ffprobe"):
        tool(tmp_path / "bin", name, f'echo "{name} $*" >> {tmp_path}/calls; exec /usr/bin/{name} "$@"')
    monkeypatch.setitem(engine._environment, "PATH", f"{tmp_path}/bin:{os.environ['PATH']}")
    sound(tmp_path / "in.mp4", "-f", "lavfi", "-i", "color=size=64x64:duration=2", "-ac", "2", "-c:a", "aac")
    engine.prepare(tmp_path / "in.mp4", tmp_path / "sound", tmp_path / "track", 60_000, Event())
    looks = [call for call in (tmp_path / "calls").read_text().splitlines() if "in.mp4" in call]
    assert len(looks) >= 6, looks
    for call in looks:
        before = call.split(" -i ")[0] if call.startswith("ffmpeg") else call
        assert "-protocol_whitelist file -format_whitelist mov," in before, call


@real
def test_a_real_video(plane: Plane, engine: Engine1, tmp_path: Path) -> None:
    picture = ["-f", "lavfi", "-i", "color=size=64x64:duration=2", "-c:v", "libx264", "-c:a", "aac"]
    to_prepare(plane, sound(tmp_path / "in.mp4", *picture))
    carry_out(Task(), plane.control, DISPATCH, lambda _: 60, Light(engine.prepare, nothing, "0").prepare)
    (said,) = plane.said("result")
    assert abs(said["duration"] - 2000) < 30 and said["track"]["type"] == plane.types["/track"] == "audio/mp4"
    for name in ("sound", "track"):
        (tmp_path / name).write_bytes(plane.files["/" + name])
    raw = ["ffmpeg", "-v", "error", "-i", str(tmp_path / "sound"), "-f", "s16le", "-"]
    samples = subprocess.run(raw, check=True, capture_output=True).stdout
    assert hashlib.sha256(samples).hexdigest() == said["sound_hash"], "the hash is of the samples, not of the file"


@real
@pytest.mark.parametrize(
    ("upload", "longest", "code"),
    [
        (b"", 3_600_000, "empty_file"),
        (b"no sound at all", 3_600_000, "not_audio"),
        ("a playlist", 3_600_000, "not_audio"),
        ("sound", 500, "too_long"),
        ("sound", 1_500, "too_long"),  # what it declares passes, being only an estimate: what it holds does not
        ("more than it declares", 60_000, "too_long"),
        ("film", 3_600_000, "no_audio_stream"),
    ],
)
def test_uploads_that_are_refused(
    plane: Plane, engine: Engine1, tmp_path: Path, upload: bytes | str, longest: int, code: str
) -> None:
    if upload == "sound":
        upload = sound(tmp_path / "in.mp3")
    elif upload == "a playlist":  # it names somebody else's recording on this machine, which would become this upload
        sound(tmp_path / "other.mp4", "-c:a", "aac")
        upload = PLAYLIST.format(tmp_path / "other.mp4").encode()
        (tmp_path / "in").write_bytes(upload)
        followed = subprocess.run(
            ["ffprobe", "-v", "error", "-show_streams", str(tmp_path / "in")], capture_output=True
        )
        assert b"codec_name=aac" in followed.stdout, "ffmpeg by itself follows it"
    elif upload == "more than it declares":
        upload = more_than_it_declares(tmp_path / "in.aac")
    elif upload == "film":
        upload = sound(tmp_path / "in.mp4", "-f", "lavfi", "-i", "color=size=64x64:duration=1", "-map", "1:v")
    assert isinstance(upload, bytes)
    to_prepare(plane, upload, longest)
    with pytest.raises(NonRetryableError, match=f"^{code}$"):
        carry_out(Task(), plane.control, DISPATCH, lambda _: 60, Light(engine.prepare, nothing, "0").prepare)
    (failure,) = plane.said("failure")
    assert (failure["code"], failure["retryable"]) == (code, False) and "/sound" not in plane.files


@real
def test_real_captions_are_those_of_the_contract(plane: Plane, engine: Engine1) -> None:
    light = Light(nothing, Renderer(engine).render, "1")
    for file in sorted((EXAMPLES / "captions/good").glob("*.json")):
        heard, want = example(file.name)
        to_render(plane, heard)
        plane.order |= {"recognition": want["recognition"]}
        carry_out(Task(), plane.control, DISPATCH, lambda _: 60, light.render)
        CaptionFile.model_validate_json(plane.files["/captions"])
        assert json.loads(plane.files["/captions"]) == want, file.name


def test_captions_are_made_only_for_the_text_they_were_heard_with(tmp_path: Path) -> None:
    (tmp_path / "COMMIT").write_text("6948987\n")
    (tmp_path / "text").touch()
    heard = json.loads((EXAMPLES / "recognition/good/repeated-verse.json").read_bytes())
    heard["text"]["checksum"] = "0" * 12
    with pytest.raises(Fault, match="another text"):
        Renderer(Engine1(tmp_path, sys.executable, tmp_path / "text")).render(
            Recognition.model_validate_json(json.dumps(heard)), "pickthall", Event()
        )


@real
def test_a_source_nobody_has_harms_only_its_own_rendering(plane: Plane, engine: Engine1) -> None:
    renderer = Renderer(engine)
    heard = Recognition.model_validate_json((EXAMPLES / "recognition/good/repeated-verse.json").read_bytes())
    to_render(plane, gzip.compress(heard.to_json().encode()), source="nobody")
    with pytest.raises(NonRetryableError, match="^render_failed$"):
        carry_out(Task(), plane.control, DISPATCH, lambda _: 60, Light(nothing, renderer.render, "0").render)
    assert renderer.render(heard, "pickthall", Event())["captions"]
