"""Our side of engine1-fork, against a small program that speaks its protocol: loaded once, killed, started again."""

import hashlib
import json
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from threading import Event, Thread, Timer
from typing import Any

import pytest
from projectq_contracts.recognition import Recognition
from projectq_workers import kept
from projectq_workers.attempt import Stopped
from projectq_workers.engine1 import link
from projectq_workers.engine1.link import Engine1, Listener, Renderer
from projectq_workers.engine1.recognition import TEXT, recognition
from projectq_workers.fault import Fault

from tests.local import Started, beside, ends_of

# Says who it is at each start, and does what the name of the sound tells it to.
FAKE = """
import json, os, subprocess, sys, time
open("starts", "a").write(f"{os.getpid()}\\n")
print("noise that is no answer", flush=True)
print(json.dumps({"event": "loading"}), flush=True)
print(json.dumps({"event": "ready", "startup": {}}), flush=True)
for line in sys.stdin:
    asked = json.loads(line)
    what = os.path.basename(asked["src"]).split(".")[0]
    open("asked", "a").write(what + "\\n")
    if what == "crash":
        os._exit(9)
    if what == "chatty":  # what an engine prints beside its answers
        print("12.5", flush=True)
        print(json.dumps({"event": "done", "id": asked["id"] - 1}), flush=True)
        time.sleep(0.5)
        os.write(1, b"\\xff\\xfe not even text\\n")
    if what == "child":
        child = subprocess.Popen(["sleep", "60"])
        open("child", "w").write(str(child.pid))
        time.sleep(60)
    if what == "slow":
        time.sleep(60)
    if what == "guard":  # against running out of memory: it says so, and takes its time to end
        print(json.dumps({"event": "error", "id": asked["id"], "error": "memory", "fatal": True}), flush=True)
        time.sleep(60)
    if what == "killed":
        os.kill(os.getpid(), 9)
    if what == "internal_error" or what == "audio_too_long" and not os.path.exists("room"):
        print(json.dumps({"event": "error", "id": asked["id"], "code": what, "error": what}), flush=True)
        continue
    json.dump(json.load(open("result")), open(asked["out"], "w"))
    print(json.dumps({"event": "done", "id": asked["id"]}), flush=True)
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
            {"code": "audio_very_short", "seconds": 7.0},
        ],
    },
}
MADE_BY = {"engine": "0", "build": "6948987", "models": "m", "mode": "cpu"}


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine1]:
    (tmp_path / "COMMIT").write_text("6948987e7d098282\n")
    (tmp_path / "quran_worker.py").write_text(FAKE)
    (tmp_path / "result").write_text(json.dumps(FOUND))
    made = Engine1(tmp_path, sys.executable, tmp_path / "none")
    with Started() as started:
        made.begin = started.by(made.begin)  # type: ignore[method-assign]
        yield made


def starts(engine: Engine1) -> int:
    file = engine.root / "starts"
    return len(file.read_text().splitlines()) if file.exists() else 0


def hear(listener: Listener, sound: Path, stop: Event | None = None) -> Recognition:
    """One that never answers fails its test, and does not hold it up."""
    return beside(lambda: listener.listen(sound, stop or Event())).result(600)


def soon(true: Callable[[], bool], seconds: float = 600) -> None:
    """The limit is for what never comes: on a busy machine a program may need 10 s to start."""
    end = time.monotonic() + seconds
    while not true():
        assert time.monotonic() < end, "not in time"
        time.sleep(0.02)


def test_a_recognition_keeps_what_came_from_the_sound() -> None:
    """Held against what is written here: the comparison of the engines uses the same conversion, and is blind to it."""
    made = recognition(FOUND, MADE_BY).model_dump(exclude_none=True)
    assert [w["ref"] for w in made["words"]] == [
        *(f"basmala:{n}" for n in (1, 2, 3, 4)),
        *("112:3:1", "112:3:2", "112:3:3", "112:3:4", "112:4:1", "112:4:2"),
    ]
    first, second = made["captions"]
    assert (first["first"], first["last"], second["first"], second["last"]) == (0, 3, 4, 9)
    assert (second["start"], second["end"], second["doubt"], second["quoted"]) == (2500, 6000, ["weak_evidence"], True)
    assert [(w["start"], w["end"]) for w in made["words"]] == [
        *((0, 500), (500, 1000), (1000, 1500), (1500, 2000)),
        *((2500, 3000), (3000, 3500), (3500, 4000), (4000, 4500), (4600, 5000), (5000, 6000)),
    ]
    assert (first["start"], first["end"]) == (0, 2000) and not {"doubt", "quoted"} & first.keys()
    assert (made["duration"], made["sound"], made["unexplained"]) == (7000, 5500, 250)
    assert (made["format"], made["made_by"]) == (1, MADE_BY)
    assert made["notes"] == [
        {"code": "unidentified_recitation", "start": 6100, "end": 6400},
        {"code": "words_not_heard", "start": 5000, "end": 6000, "words": ["112:4:3"]},
    ]


def test_every_kind_of_note_that_engine1_makes() -> None:
    """The kinds of its 691 results on the server, with other numbers. What it says of the file is no note."""
    warnings: list[dict[str, Any]] = [
        {"code": "a", "ranges": [[1.0, 2.5], [3.0, 4.0]]},
        {"code": "b", "voiced_s": 12.3456},
        {"code": "c", "missing": [[2, 255, 7], [2, 255, 8]], "from_s": 1.0, "to_s": 1.5},
        {"code": "d", "words": [[2, 255, 9]], "probably_recited": True},
        *({"code": code} for code in ("audio_shorter_than_declared", "audio_very_short", "stereo_out_of_phase")),
    ]
    found = FOUND | {"summary": FOUND["summary"] | {"warnings": warnings}}
    assert recognition(found, MADE_BY).model_dump(exclude_none=True)["notes"] == [
        {"code": "a", "start": 1000, "end": 2500},
        {"code": "a", "start": 3000, "end": 4000},
        {"code": "b", "voiced": 12346},
        {"code": "c", "start": 1000, "end": 1500, "words": ["2:255:7", "2:255:8"]},
        {"code": "d", "words": ["2:255:9"], "probably_recited": True},
    ]


def test_the_text_it_names_is_the_one_we_have() -> None:
    text = Path(__file__).parents[2] / "data/quran/tanzil-uthmani-1.1.txt"
    assert hashlib.sha256(text.read_bytes()).hexdigest()[:12] == TEXT["checksum"]


def test_words_without_times_are_refused() -> None:
    broken = {"segments": [FOUND["segments"][0], FOUND["segments"][1] | {"words": [[2.5, 3]]}]}
    with pytest.raises(ValueError, match="6 words and 1 times"):
        recognition(FOUND | broken, MADE_BY)


def test_it_is_loaded_once_for_many_recordings(engine: Engine1, tmp_path: Path) -> None:
    listener, stop = Listener(engine), Event()
    for name in ("one", "two", "three"):
        heard = hear(listener, tmp_path / f"{name}.flac", stop)
        assert (heard.duration, heard.made_by.build) == (7000, "6948987")
    assert starts(engine) == 1


def test_too_little_memory_is_said_loudly(engine: Engine1, tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    warned = FOUND["summary"] | {"warnings": [{"code": "third_ear_skipped_low_memory", "message": "for people"}]}
    (tmp_path / "result").write_text(json.dumps(FOUND | {"summary": warned}))
    heard = hear(Listener(engine), tmp_path / "one.flac")
    assert [note.code for note in heard.notes] == ["third_ear_skipped_low_memory"]
    assert "too little memory" in caplog.text


def test_a_stop_kills_it_and_the_next_recording_finds_a_new_one(engine: Engine1, tmp_path: Path) -> None:
    listener, stop = Listener(engine), Event()
    soon(listener.loaded)
    listener._process._pause = 300  # what one that never came would wait; this one is loaded again at once
    heard = beside(lambda: listener.listen(tmp_path / "slow.flac", stop))
    try:
        soon((tmp_path / "asked").exists)
    finally:
        stop.set()
    begin = time.monotonic()
    with pytest.raises(Stopped):
        heard.result(600)
    assert time.monotonic() - begin < 20, "it would have taken 60 s"
    soon(lambda: starts(engine) == 2)
    assert hear(listener, tmp_path / "one.flac").duration == 7000
    assert starts(engine) == 2


def test_one_that_ends_itself_is_blamed_on_its_recording_and_on_no_other(engine: Engine1, tmp_path: Path) -> None:
    listener = Listener(engine)
    with pytest.raises(Fault, match="memory") as crashed:
        hear(listener, tmp_path / "guard.flac")
    assert crashed.value.code == "engine_crashed" and crashed.value.retryable
    heard = hear(listener, tmp_path / "one.flac")
    assert heard.duration == 7000 and starts(engine) == 2


def alive(pid: int) -> bool:
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except (FileNotFoundError, ProcessLookupError):  # it was gone before, or went while this was read
        return False


def test_only_its_answer_is_taken_for_its_answer(engine: Engine1, tmp_path: Path) -> None:
    listener = Listener(engine)
    for name in ("chatty", "one", "chatty"):
        assert hear(listener, tmp_path / f"{name}.flac").duration == 7000
    assert starts(engine) == 1


def test_a_stop_reaches_one_that_waits_for_its_turn(engine: Engine1, tmp_path: Path) -> None:
    listener, first, second = Listener(engine), Event(), Event()
    slow = beside(lambda: listener.listen(tmp_path / "slow.flac", first))
    soon((tmp_path / "asked").exists)
    Timer(0.2, second.set).start()
    begin = time.monotonic()
    with pytest.raises(Stopped):
        hear(listener, tmp_path / "one.flac", second)
    assert time.monotonic() - begin < 20, "its turn would have come after 60 s"
    first.set()
    with pytest.raises(Stopped):
        slow.result(600)


def test_what_the_engine_started_ends_with_it(engine: Engine1, tmp_path: Path) -> None:
    listener, stop = Listener(engine), Event()

    def end() -> None:
        soon((tmp_path / "child").exists)
        time.sleep(0.2)
        stop.set()

    Thread(target=end).start()
    with pytest.raises(Stopped):
        hear(listener, tmp_path / "child.flac", stop)
    child = int((tmp_path / "child").read_text())
    soon(lambda: not alive(child), 20)  # by itself it ends after 60 s


def test_an_engine_does_not_outlive_its_node(engine: Engine1, tmp_path: Path) -> None:
    # In the middle of a recording it does not notice that nobody is there any more.
    (engine.root / "quran_worker.py").write_text(
        FAKE.replace("for line in sys.stdin:", "time.sleep(60)\nfor line in []:")
    )
    node = (
        "import sys, time; from pathlib import Path; from projectq_workers.engine1.link import Engine1, Listener; "
        "here = Path(sys.argv[1]); Listener(Engine1(here, sys.executable, here)); time.sleep(60)"
    )
    process = subprocess.Popen([sys.executable, "-c", node, str(tmp_path)])
    try:
        soon(lambda: starts(engine) == 1 and (tmp_path / "starts").read_text().endswith("\n"))
        pid = int((tmp_path / "starts").read_text())
        assert alive(pid)
    finally:
        process.kill()
        process.wait()
    soon(lambda: not alive(pid), 20)  # by itself it ends after 60 s


def test_it_is_started_again_whatever_went_wrong(
    engine: Engine1, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    begin, errors = engine.begin, iter([OSError("Cannot allocate memory")])

    def scarce(*arguments: str) -> Any:
        if error := next(errors, None):
            raise error
        return begin(*arguments)

    monkeypatch.setattr(engine, "begin", scarce)
    (engine.root / "quran_worker.py").write_text(FAKE.replace('print("noise', 'print("[1, 2]"); print("noise'))
    soon(Listener(engine).loaded)
    assert "could not be kept" in caplog.text


def test_why_it_ended_is_in_the_log(
    engine: Engine1, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(kept, "ENDING", 600)
    # Its output closes a moment before it has ended, as when a program with large libraries stops.
    ends = "import os, time; os.write(2, b'no such model'); os.close(1); time.sleep(0.3); os._exit(3)"
    (engine.root / "quran_worker.py").write_text(ends)
    Listener(engine, "one that ends")
    soon(lambda: ends_of("one that ends", caplog) != [])
    end, *_ = ends_of("one that ends", caplog)  # it is started again, and ends again
    assert (end["status"], end["loaded"], end["said"]) == (3, False, ["no such model"])


def test_a_path_from_where_the_worker_was_started(engine: Engine1, tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "text").touch()
    named = Engine1(Path("."), sys.executable, Path("text"))
    assert (named.root, named.quran) == (tmp_path.resolve(), (tmp_path / "text").resolve())
    with pytest.raises(FileNotFoundError):
        Renderer(engine)


@pytest.mark.parametrize(("how", "code"), [("crash", "engine_crashed"), ("killed", "engine_failed")])
def test_a_crash_is_said_and_costs_only_this_recording(
    engine: Engine1, tmp_path: Path, how: str, code: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """After the last try with engine_crashed the backend refuses this sound until there is another build. The kernel
    kills for want of memory, whatever was being heard."""
    monkeypatch.setattr(kept, "ENDING", 600)
    listener, stop = Listener(engine), Event()
    with pytest.raises(Fault) as crashed:
        hear(listener, tmp_path / f"{how}.flac", stop)
    assert (crashed.value.code, crashed.value.retryable) == (code, True)
    assert hear(listener, tmp_path / "one.flac", stop).duration == 7000


def test_one_for_which_there_is_too_little_memory_waits_for_some(
    engine: Engine1, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The engine says so at once: its three tries would be over in a moment, and those of all that waits behind it."""
    monkeypatch.setattr(link, "AGAIN", 0.05)
    listener = Listener(engine)
    heard = beside(lambda: listener.listen(tmp_path / "audio_too_long.flac", Event()))
    asked = tmp_path / "asked"
    soon(lambda: heard.done() or asked.exists() and len(asked.read_text().splitlines()) > 2)
    (tmp_path / "room").touch()
    assert heard.result(600).duration == 7000 and starts(engine) == 1
    [said] = [r for r in caplog.records if "too little memory" in r.getMessage()]
    assert said.levelname == "ERROR" and said.__dict__["cause"] == "audio_too_long"


def test_one_that_waits_for_memory_can_be_stopped(
    engine: Engine1, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """At once, and it costs no engine: that one is not at work on it."""
    monkeypatch.setattr(link, "AGAIN", 3600)
    listener, stop = Listener(engine), Event()
    heard = beside(lambda: listener.listen(tmp_path / "audio_too_long.flac", stop))
    soon(lambda: "a recording waits for some" in caplog.text)
    stop.set()
    with pytest.raises(Stopped):
        heard.result(600)
    assert listener.loaded() and starts(engine) == 1


@pytest.mark.parametrize("said", ["audio_too_long", "internal_error"])
def test_what_it_cannot_hear_now_is_tried_again(
    engine: Engine1, tmp_path: Path, said: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(link, "ROOM", 0.2)
    monkeypatch.setattr(link, "AGAIN", 0.05)
    listener = Listener(engine)
    with pytest.raises(Fault) as refused:
        hear(listener, tmp_path / f"{said}.flac")
    assert (refused.value.code, refused.value.retryable) == ("engine_failed", True)
    assert hear(listener, tmp_path / "one.flac").duration == 7000 and starts(engine) == 1


def test_one_that_does_not_start_is_not_started_all_the_time(engine: Engine1, tmp_path: Path) -> None:
    (tmp_path / "quran_worker.py").write_text("open('starts', 'a').write('x\\n')")
    listener, stop = Listener(engine), Event()
    Timer(2.5, stop.set).start()
    with pytest.raises(Stopped):
        hear(listener, tmp_path / "one.flac", stop)
    assert not listener.loaded() and starts(engine) <= 3


def test_one_that_is_slow_to_load_is_waited_for(
    engine: Engine1, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On a server without processor time to spare. One that hangs is given up in the end."""
    monkeypatch.setattr(kept, "GONE", 0.1)
    monkeypatch.setattr(kept, "LONGER", 0)
    (tmp_path / "quran_worker.py").write_text("import time; time.sleep(3)" + FAKE)
    listener = Listener(engine)
    assert listener.gone_since() is None and hear(listener, tmp_path / "one.flac").duration == 7000

    monkeypatch.setattr(link, "LOADING", 1)
    (tmp_path / "quran_worker.py").write_text("import time; time.sleep(600)")
    with pytest.raises(Fault, match="does not load"):
        hear(Listener(engine), tmp_path / "one.flac")


def test_after_one_load_that_failed_the_next_has_its_time(
    engine: Engine1, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(kept, "GONE", 0.1)
    monkeypatch.setattr(kept, "LONGER", 0)
    fails_once = "import os, time\nif not os.path.exists('tried'): open('tried', 'w'); os._exit(1)\ntime.sleep(2)\n"
    (tmp_path / "quran_worker.py").write_text(fails_once + FAKE)
    assert hear(Listener(engine), tmp_path / "one.flac").duration == 7000


def test_nobody_waits_for_ever_for_one_that_does_not_load(
    engine: Engine1, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(kept, "GONE", 0.5)
    monkeypatch.setattr(kept, "LONGER", 0)
    (tmp_path / "quran_worker.py").write_text("")
    with pytest.raises(Fault, match="does not load") as gone:
        hear(Listener(engine), tmp_path / "one.flac")
    assert gone.value.retryable


STANDS_IN = {
    "qjson2": "def phrase_text(*_): pass\ndef fill_translations(_, sources, __): raise eval(sources[0])('trouble')",
    "translation": "",
    "twins": "",
    "qtext": "VERSE_START, WORDS, Q = {}, [], {}",
}


@pytest.mark.parametrize(
    ("trouble", "again"), [("MemoryError", True), ("OSError", True), ("KeyError", False), ("SystemExit", False)]
)
def test_a_rendering_that_this_machine_failed_is_tried_again(
    engine: Engine1, tmp_path: Path, trouble: str, again: bool
) -> None:
    """What engine1-fork makes of a Recognition is the same each time, but for a trouble of the machine."""
    (tmp_path / "tools").mkdir()
    for name, text in STANDS_IN.items():
        (tmp_path / f"tools/{name}.py").write_text(text)
    engine.quran.touch()
    renderer, nothing = Renderer(engine), recognition(FOUND | {"segments": []}, MADE_BY)
    with pytest.raises(Fault) as failed:
        beside(lambda: renderer.render(nothing, trouble, Event())).result(600)
    assert (failed.value.code, failed.value.retryable) == ("render_failed", again)


def test_nothing_of_ours_reaches_it(engine: Engine1, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HATCHET_CLIENT_TOKEN", "secret")
    monkeypatch.setenv("QURAN_CTC_ACCEL", "off")
    (tmp_path / "quran_worker.py").write_text("import json, os; json.dump(dict(os.environ), open('seen', 'w'))")
    Listener(engine)
    soon((tmp_path / "seen").exists)
    time.sleep(0.1)
    seen = json.loads((tmp_path / "seen").read_text())
    assert not {"HATCHET_CLIENT_TOKEN", "QURAN_CTC_ACCEL"} & seen.keys() and seen["QURAN_BACKEND"] == "local"
