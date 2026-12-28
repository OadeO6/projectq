"""The light worker's two tasks, from files behind addresses to files behind addresses. With ENGINE1_ROOT set, also with
the real engine1-fork."""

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
from projectq_contracts.captions import CaptionFile
from projectq_contracts.recognition import Recognition
from projectq_workers import preparing
from projectq_workers.attempt import Stopped, carry_out
from projectq_workers.engine1 import link
from projectq_workers.engine1.link import Engine1, Renderer
from projectq_workers.fault import Fault
from projectq_workers.light import RENDERING, Light

from tests.plane import ATTEMPT, DISPATCH, Plane, Task

ROOT = Path(__file__).parents[2]
EXAMPLES = ROOT / "packages/contracts/examples"
RECOGNITION = "019b4a10-7c00-7a01-8000-000000000001"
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


@pytest.mark.parametrize("track", ["audio/mp4", None])  # None: no video, or a sound that cannot be copied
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


def test_a_real_video(plane: Plane, tmp_path: Path) -> None:
    picture = ["-f", "lavfi", "-i", "color=size=64x64:duration=2", "-c:v", "libx264", "-c:a", "aac"]
    to_prepare(plane, sound(tmp_path / "in.mp4", *picture))
    carry_out(Task(), plane.control, DISPATCH, lambda _: 60, Light(preparing.prepare, nothing, "0").prepare)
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
        carry_out(Task(), plane.control, DISPATCH, lambda _: 60, Light(preparing.prepare, nothing, "0").prepare)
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


def test_a_renderer_that_hangs_costs_its_worker_its_work_and_not_the_job_its_tries() -> None:
    """The run is given back once the worker has ended, and before its own time is over."""
    assert link.RENDERER_LOADING + link.GONE + link.LONGER < RENDERING - 30
