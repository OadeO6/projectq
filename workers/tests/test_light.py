"""The light worker's two tasks, from files behind addresses to files behind addresses. With SOURCES set, also with real
translations."""

import gzip
import hashlib
import json
import os
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from threading import Event, Thread
from typing import Any

import pytest
from hatchet_sdk import NonRetryableError
from projectq_contracts.captions import CaptionFile, Captions
from projectq_contracts.recognition import Recognition
from projectq_engine import EngineError, Sources, render
from projectq_workers import preparing
from projectq_workers.attempt import Stopped, carry_out
from projectq_workers.fault import Fault
from projectq_workers.light import RENDERER, RENDERING, Light

from tests.plane import ATTEMPT, DISPATCH, Plane, Task

ROOT = Path(__file__).parents[2]
EXAMPLES = ROOT / "packages/contracts/examples"
RECOGNITION = "019b4a10-7c00-7a01-8000-000000000001"
real = pytest.mark.skipif("SOURCES" not in os.environ, reason="needs the translations' tables: set SOURCES")


@pytest.fixture
def plane(tmp_path: Path) -> Iterator[Plane]:
    made = Plane(tmp_path)
    yield made
    made.close()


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


@pytest.mark.parametrize("track", ["audio/mp4", None])  # None: no video, or a sound that cannot be copied
def test_prepare_stores_the_sound_and_a_videos_own(plane: Plane, track: str | None) -> None:
    to_prepare(plane, b"a video")
    light = Light(prepared(track), nothing, "0")
    assert carry_out(Task(), plane.control, DISPATCH, lambda _: RENDERING, light.prepare).outcome == "accepted"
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
    asked = []

    def renders(recognised: Recognition, source: str) -> Captions:
        asked.append((recognised.duration, source))
        return Captions.model_validate(want)

    light = Light(nothing, renders, "7")
    carry_out(Task(), plane.control, DISPATCH, lambda _: RENDERING, light.render)
    body, (said,) = plane.files["/captions"], plane.said("result")
    assert (said["bytes"], said["sha256"]) == (len(body), hashlib.sha256(body).hexdigest())
    CaptionFile.model_validate_json(body)
    assert json.loads(body) == want | {"renderer": "7", "recognition": RECOGNITION}
    assert body.startswith(b'{"format":"captions/1",') and asked == [(want["duration"], "pickthall")]
    assert (said["surahs"], said["review"]) == (want["surahs"], want["review"])


DAMAGED = bytearray(gzip.compress(b"{}" * 99))
DAMAGED[10] ^= 0xFF  # the first byte after the head


@pytest.mark.parametrize("read", [b"no gzip", gzip.compress(b"{}"), gzip.compress(b"["), bytes(DAMAGED)])
def test_what_is_no_recognition_is_not_tried_again(plane: Plane, read: bytes) -> None:
    to_render(plane, read)
    with pytest.raises(NonRetryableError, match="^render_failed$"):
        carry_out(Task(), plane.control, DISPATCH, lambda _: RENDERING, Light(nothing, nothing, "0").render)
    assert "/captions" not in plane.files


@pytest.mark.parametrize("retryable", [True, False])
def test_what_the_engine_says_of_a_failure(plane: Plane, retryable: bool) -> None:
    """Tried again only when that may help: what it makes of a Recognition is the same each time."""

    def fails(recognised: Recognition, source: str) -> Captions:
        raise EngineError("internal" if retryable else "render_failed", "why", retryable=retryable)

    to_render(plane, example("repeated-verse.json")[0])
    with pytest.raises(RuntimeError if retryable else NonRetryableError):  # Hatchet tries only the first one again
        carry_out(Task(), plane.control, DISPATCH, lambda _: RENDERING, Light(nothing, fails, "0").render)
    (said,) = plane.said("failure")
    assert (said["code"], said["retryable"]) == ("internal" if retryable else "render_failed", retryable)
    assert said["detail"].endswith("why")
    assert "/captions" not in plane.files


def sound(path: Path, *options: str) -> bytes:
    made = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=300:duration=2", *options, str(path)]
    subprocess.run(made, check=True)
    return path.read_bytes()


def test_a_real_video(plane: Plane, tmp_path: Path) -> None:
    picture = ["-f", "lavfi", "-i", "color=size=64x64:duration=2", "-c:v", "libx264", "-c:a", "aac"]
    to_prepare(plane, sound(tmp_path / "in.mp4", *picture))
    carry_out(Task(), plane.control, DISPATCH, lambda _: RENDERING, Light(preparing.prepare, nothing, "0").prepare)
    (said,) = plane.said("result")
    assert abs(said["duration"] - 2000) < 30 and said["track"]["type"] == plane.types["/track"] == "audio/mp4"
    for name in ("sound", "track"):
        (tmp_path / name).write_bytes(plane.files["/" + name])
    raw = ["ffmpeg", "-v", "error", "-i", str(tmp_path / "sound"), "-f", "s16le", "-"]
    samples = subprocess.run(raw, check=True, capture_output=True).stdout
    assert hashlib.sha256(samples).hexdigest() == said["sound_hash"], "the hash is of the samples, not of the file"


def test_an_upload_that_is_no_good_is_refused_for_good(plane: Plane) -> None:
    """What else is no good, and what is not: packages/engine/tests/test_prepare.py."""
    to_prepare(plane, b"no sound at all")
    with pytest.raises(NonRetryableError, match="^not_audio$"):
        carry_out(Task(), plane.control, DISPATCH, lambda _: RENDERING, Light(preparing.prepare, nothing, "0").prepare)
    (failure,) = plane.said("failure")
    assert (failure["code"], failure["retryable"]) == ("not_audio", False) and "/sound" not in plane.files


def tool(folder: Path, name: str, does: str) -> None:
    folder.mkdir(exist_ok=True)
    (folder / name).write_text(f"#!/bin/sh\n{does}\n")
    (folder / name).chmod(0o755)


@pytest.mark.parametrize("does", ["kill -9 $PPID; sleep 1", "kill -9 $$"])
def test_our_own_trouble_is_no_verdict_on_the_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, does: str) -> None:
    """The process that prepares is killed, or one of its tools."""
    sound(tmp_path / "in.mp3")
    tool(tmp_path / "bin", "ffmpeg", does)
    monkeypatch.setenv("PATH", f"{tmp_path}/bin:{os.environ['PATH']}")
    with pytest.raises(Fault) as failed:
        preparing.prepare(tmp_path / "in.mp3", tmp_path / "sound", tmp_path / "track", 60_000, Event())
    assert (failed.value.code, failed.value.retryable) == ("internal", True), failed.value.message


def test_a_stop_ends_a_tool_that_hangs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sound(tmp_path / "in.mp3")
    tool(tmp_path / "bin", "ffmpeg", f"echo $$ > {tmp_path}/pid; exec sleep 60")
    monkeypatch.setenv("PATH", f"{tmp_path}/bin:{os.environ['PATH']}")
    stop = Event()

    def when_it_hangs() -> None:
        while not (tmp_path / "pid").exists() or not (tmp_path / "pid").read_text().endswith("\n"):
            time.sleep(0.05)
        stop.set()

    began = time.monotonic()
    Thread(target=when_it_hangs, daemon=True).start()
    with pytest.raises(Stopped):
        preparing.prepare(tmp_path / "in.mp3", tmp_path / "sound", tmp_path / "track", 60_000, stop)
    assert time.monotonic() - began < 40, "it was left to end by itself, after 60 s"
    status = Path("/proc") / (tmp_path / "pid").read_text().strip() / "stat"
    end = time.monotonic() + 20  # by itself it ends after 60 s
    while time.monotonic() < end:
        try:
            if ") Z " in status.read_text():
                return
        except (FileNotFoundError, ProcessLookupError):  # it was gone before, or went while this was read
            return
        time.sleep(0.05)
    pytest.fail("it goes on")


def test_who_opens_a_strangers_file_knows_nothing_of_ours(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HATCHET_TOKEN_FILE", "/run/secrets/token")
    monkeypatch.setenv("CONTROL_PLANE", "http://10.0.0.1:18101")
    sound(tmp_path / "in.mp3")
    tool(tmp_path / "bin", "ffprobe", f'env > {tmp_path}/seen; exec /usr/bin/ffprobe "$@"')
    monkeypatch.setenv("PATH", f"{tmp_path}/bin:{os.environ['PATH']}")
    found = preparing.prepare(tmp_path / "in.mp3", tmp_path / "sound", tmp_path / "track", 60_000, Event())
    assert abs(found["duration"] - 2000) < 60
    names = {line.partition("=")[0] for line in (tmp_path / "seen").read_text().splitlines()}
    assert names <= {"PATH", "PWD", "SHLVL", "_", "OPENBLAS_NUM_THREADS", "LC_CTYPE"}, names


@real
def test_a_source_has_one_name_and_one_credit() -> None:
    """The backend tells callers which Sources there are, and a caption file names its own: from two lists."""
    sources = Sources(Path(os.environ["SOURCES"]))
    enabled = json.loads((ROOT / "backend/internal/processing/sources.json").read_bytes())
    assert enabled["main"] in [one["id"] for one in enabled["sources"]]
    for one in enabled["sources"]:
        assert one == sources[one["id"]].named


@real
def test_real_captions_are_those_of_the_contract(plane: Plane) -> None:
    sources = Sources(Path(os.environ["SOURCES"]))
    light = Light(nothing, lambda recognised, source: render(recognised, sources[source]), RENDERER)
    for file in sorted((EXAMPLES / "captions/good").glob("*.json")):
        heard, want = example(file.name)
        to_render(plane, heard)
        plane.order |= {"recognition": want["recognition"]}
        carry_out(Task(), plane.control, DISPATCH, lambda _: RENDERING, light.render)
        CaptionFile.model_validate_json(plane.files["/captions"])
        assert json.loads(plane.files["/captions"]) == want | {"renderer": RENDERER}, file.name


def test_a_damaged_folder_of_sources_is_said_in_the_log(tmp_path: Path) -> None:
    (tmp_path / "sources.json").write_text('{"quran.txt": "0"}')
    (tmp_path / "token").write_text("a.b.c")
    given = {"SOURCES": str(tmp_path), "NODE_NAME": "n", "BUILD": "b", "LISTEN_INTERNAL": "127.0.0.1:0"}
    given |= {
        "CONTROL_PLANE": "http://127.0.0.1:9",
        "HATCHET_TOKEN_FILE": str(tmp_path / "token"),
        "NODE_TOKEN_FILE": str(tmp_path / "token"),
    }
    ended = subprocess.run(
        [sys.executable, "-m", "projectq_workers.light"],
        env=os.environ | given,
        capture_output=True,
        text=True,
        timeout=300,
    )
    (said,) = [json.loads(line) for line in ended.stdout.splitlines()]
    assert (ended.returncode, said["level"], said["msg"]) == (1, "ERROR", "the Sources cannot be read")
    assert "quran.txt" in said["error"]
