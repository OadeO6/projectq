"""Our side of engine1-fork, against a small program that speaks its protocol: loaded once, killed, started again."""

import json
import sys
import time
from collections.abc import Callable
from pathlib import Path
from threading import Event, Timer
from typing import Any

import pytest
from projectq_workers.attempt import Stopped
from projectq_workers.engine1.link import Engine1, Listener
from projectq_workers.engine1.recognition import recognition
from projectq_workers.fault import Fault

# Says who it is at each start, and does what the name of the sound tells it to.
FAKE = """
import json, os, sys, time
open("starts", "a").write(f"{os.getpid()}\\n")
print("noise that is no answer", flush=True)
print(json.dumps({"event": "loading"}), flush=True)
print(json.dumps({"event": "ready", "startup": {}}), flush=True)
for line in sys.stdin:
    asked = json.loads(line)
    what = os.path.basename(asked["src"]).split(".")[0]
    if what == "crash":
        os._exit(9)
    if what == "slow":
        time.sleep(60)
    if what in ("audio_too_long", "internal_error"):
        print(json.dumps({"event": "error", "id": 1, "code": what, "error": what}), flush=True)
        continue
    json.dump(json.load(open("result")), open(asked["out"], "w"))
    print(json.dumps({"event": "done", "id": 1}), flush=True)
"""

FOUND: dict[str, Any] = {
    "segments": [
        {"id": 1, "type": "basmala", "start": 0.0, "end": 2.0, "words": [[0, 0.5], [0.5, 1], [1, 1.5], [1.5, 2]]},
        {
            "id": 2,
            "type": "verse",
            "surah": 112,
            "ayah": 3,
            "word_range": [1, 4],
            "continues": [{"surah": 112, "ayah": 4, "word_range": [1, 2]}],
            "start": 2.5,
            "end": 6.0004,
            "doubt": ["weak_evidence"],
            "quoted": True,
            "words": [[2.5, 3], [3, 3.5], [3.5, 4], [4, 4.5], [4.6, 5], [5, 6.0004]],
        },
    ],
    "summary": {
        "duration": 7.0,
        "sound_seconds": 5.5,
        "unexplained_sound_seconds": 0.25,
        "warnings": [
            {"code": "unidentified_recitation", "ranges": [[6.1, 6.4]], "message": "for people"},
            {"code": "words_not_heard", "words": [[112, 4, 3]], "from_s": 5.0, "to_s": 6.0},
        ],
    },
}
MADE_BY = {"engine": "0", "build": "6948987", "models": "m", "mode": "cpu"}


@pytest.fixture
def engine(tmp_path: Path) -> Engine1:
    (tmp_path / "COMMIT").write_text("6948987e7d098282\n")
    (tmp_path / "quran_worker.py").write_text(FAKE)
    (tmp_path / "result").write_text(json.dumps(FOUND))
    return Engine1(tmp_path, sys.executable, tmp_path / "none")


def starts(engine: Engine1) -> int:
    file = engine.root / "starts"
    return len(file.read_text().splitlines()) if file.exists() else 0


def soon(true: Callable[[], bool], seconds: float = 10) -> None:
    end = time.monotonic() + seconds
    while not true():
        assert time.monotonic() < end, "not in time"
        time.sleep(0.02)


def test_a_recognition_keeps_what_came_from_the_sound() -> None:
    made = recognition(FOUND, MADE_BY).model_dump(exclude_none=True)
    assert [w["ref"] for w in made["words"]] == [
        *(f"basmala:{n}" for n in (1, 2, 3, 4)),
        *("112:3:1", "112:3:2", "112:3:3", "112:3:4", "112:4:1", "112:4:2"),
    ]
    first, second = made["captions"]
    assert (first["first"], first["last"], second["first"], second["last"]) == (0, 3, 4, 9)
    assert (second["start"], second["end"], second["doubt"], second["quoted"]) == (2500, 6000, ["weak_evidence"], True)
    assert (made["duration"], made["sound"], made["unexplained"]) == (7000, 5500, 250)
    assert made["notes"] == [
        {"code": "unidentified_recitation", "start": 6100, "end": 6400},
        {"code": "words_not_heard", "start": 5000, "end": 6000, "words": ["112:4:3"]},
    ]


def test_words_without_times_are_refused() -> None:
    broken = {"segments": [FOUND["segments"][0], FOUND["segments"][1] | {"words": [[2.5, 3]]}]}
    with pytest.raises(ValueError, match="6 words and 1 times"):
        recognition(FOUND | broken, MADE_BY)


def test_it_is_loaded_once_for_many_recordings(engine: Engine1, tmp_path: Path) -> None:
    listener, stop = Listener(engine), Event()
    for name in ("one", "two", "three"):
        heard = listener.listen(tmp_path / f"{name}.flac", stop)
        assert (heard.duration, heard.made_by.build) == (7000, "6948987")
    assert starts(engine) == 1


def test_too_little_memory_is_said_loudly(engine: Engine1, tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    warned = FOUND["summary"] | {"warnings": [{"code": "third_ear_skipped_low_memory", "message": "for people"}]}
    (tmp_path / "result").write_text(json.dumps(FOUND | {"summary": warned}))
    heard = Listener(engine).listen(tmp_path / "one.flac", Event())
    assert [note.code for note in heard.notes] == ["third_ear_skipped_low_memory"]
    assert "too little memory" in caplog.text


def test_a_stop_kills_it_and_the_next_recording_finds_a_new_one(engine: Engine1, tmp_path: Path) -> None:
    listener, stop = Listener(engine), Event()
    soon(listener.loaded)
    Timer(0.3, stop.set).start()
    begin = time.monotonic()
    with pytest.raises(Stopped):
        listener.listen(tmp_path / "slow.flac", stop)
    assert time.monotonic() - begin < 1.5
    begin = time.monotonic()
    assert listener.listen(tmp_path / "one.flac", Event()).duration == 7000
    assert starts(engine) == 2 and time.monotonic() - begin < 1, "it is loaded again at once"


def test_a_crash_is_said_and_costs_only_this_recording(engine: Engine1, tmp_path: Path) -> None:
    listener, stop = Listener(engine), Event()
    with pytest.raises(Fault) as crashed:
        listener.listen(tmp_path / "crash.flac", stop)
    assert (crashed.value.code, crashed.value.retryable) == ("engine_crashed", True)
    assert listener.listen(tmp_path / "one.flac", stop).duration == 7000


@pytest.mark.parametrize(
    ("said", "code", "again"), [("audio_too_long", "too_long", False), ("internal_error", "engine_failed", True)]
)
def test_what_it_refuses(engine: Engine1, tmp_path: Path, said: str, code: str, again: bool) -> None:
    listener = Listener(engine)
    with pytest.raises(Fault) as refused:
        listener.listen(tmp_path / f"{said}.flac", Event())
    assert (refused.value.code, refused.value.retryable) == (code, again)
    assert listener.listen(tmp_path / "one.flac", Event()).duration == 7000 and starts(engine) == 1


def test_one_that_does_not_start_is_not_started_all_the_time(engine: Engine1, tmp_path: Path) -> None:
    (tmp_path / "quran_worker.py").write_text("open('starts', 'a').write('x\\n')")
    listener, stop = Listener(engine), Event()
    Timer(2.5, stop.set).start()
    with pytest.raises(Stopped):
        listener.wait(stop)
    assert not listener.loaded() and starts(engine) <= 3


def test_nothing_of_ours_reaches_it(engine: Engine1, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HATCHET_CLIENT_TOKEN", "secret")
    monkeypatch.setenv("QURAN_CTC_ACCEL", "off")
    (tmp_path / "quran_worker.py").write_text("import json, os; json.dump(dict(os.environ), open('seen', 'w'))")
    Listener(engine)
    soon((tmp_path / "seen").exists)
    time.sleep(0.1)
    seen = json.loads((tmp_path / "seen").read_text())
    assert not {"HATCHET_CLIENT_TOKEN", "QURAN_CTC_ACCEL"} & seen.keys() and seen["QURAN_BACKEND"] == "local"
