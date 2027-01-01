"""The runner of the reference and the queue around it, with a made-up engine1-fork: what is kept, what must not count,
and what goes on after a failure."""

import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from tests.parity.run_engine1 import HEAD, NOT_DONE, check_disk, machine

HANGS = 600
"""Seconds after which a program of these tests counts as hung. Some start six others in a row, each a second on a quiet
server: 30 s were too few at a load of 130."""

FAKE = {
    "audio_extract": """
class AudioInputError(Exception):
    def __init__(self, code): self.code = self.message = code
def error_json(name, code, message): return {"error": {"code": code}, "input": {"file": name}}
""",
    "soundfile": "import numpy as np\ndef read(wav, dtype): return np.ones(16000, dtype), 16000",
    "ear2": """
def available(): return True
def logprobs(what):
    if what == "second model fails": raise MemoryError("no room")
def read_text(what): pass
""",
    "ear3": "def available(): return True\ndef logprobs(what): pass",
    "analysis2": """
def _enhance_fill(what):
    if what == "enhancement fails": raise ValueError("no spectrum")
""",
    "quran_timeline": """
import os
import numpy as np
LAST_EXTRACT, _CTC, _EAGER = [{"method": "legacy"}], [None], [None]
def get_ctc_model():
    _EAGER[0] = "plain"; _CTC[0] = "compiled" if os.environ["QURAN_CTC_ACCEL"] == "compile" else "plain"
def ctc_logprobs(wav, compiled_fails=False):
    if compiled_fails and _CTC[0] == "compiled": _CTC[0] = _EAGER[0]  # and it never goes back, as in engine1-fork
    return np.full((3, 2), 2.0 if wav == "enhanced copy" else 1.0)
""",
    "analyze_video": """
def read_window(what):
    if what == "sound cannot be read": raise OSError("no such window")
""",
    "repair": """
import analyze_video
_UCACHE, _WCACHE, _SCACHE = {}, {}, {}
def whisper_text(what):
    if what == "reading model fails": raise OSError("no space left")
def reader_view(what):
    for reader in (analyze_video.read_window, whisper_text):
        try: reader(what)
        except Exception: pass
""",
    "torch": """
from types import SimpleNamespace
cuda = SimpleNamespace(get_device_name=lambda: "NVIDIA A10")
""",
    "pipeline2": """
import os, analysis2, audio_extract, ear2, repair, quran_timeline as QT
if os.path.exists(f"{os.path.dirname(__file__)}/no-card"): os.environ["QURAN_DEVICE"] = "cpu"  # as device.py does
def run(src, out_json, preview, stages, verbose):
    what = open(src).read()
    if what == "refused": raise audio_extract.AudioInputError("not_audio")
    if what == "crashes": raise RuntimeError("bang")
    if what == "takes the process with it": os.kill(os.getpid(), 9)
    J, an = run_wav("a.wav", what=what)
    return J
def run_wav(wav, what, lp=None):
    given = lp is not None
    if not given: lp = QT.ctc_logprobs(wav, compiled_fails=what == "not compiled")
    diag, skipped = [], None
    repair.reader_view(what)
    for step in (ear2.logprobs, analysis2._enhance_fill):
        try: step(what)
        except Exception: pass  # as engine1-fork does
    if what == "enhanced": QT.ctc_logprobs("enhanced copy")
    if what == "a pass fails": diag = [{"p": "skip-error", "error": "KeyError: 3"}]
    if what == "no third model": skipped = True
    seen = sorted(k for k in os.environ if k.startswith("QURAN_"))
    result = {"segments": [], "heard": float(lp[0, 0]), "switches": seen, "main": QT._CTC[0]}
    return result, {"diag": diag, "trace": [], "ear3_skipped": skipped}
""",
}


@pytest.fixture
def reference(tmp_path: Path) -> Path:
    (tmp_path / "tree/tools").mkdir(parents=True)
    (tmp_path / "tree/data").mkdir()
    for name, code in FAKE.items():
        (tmp_path / f"tree/tools/{name}.py").write_text(code)
    (tmp_path / "commit.txt").write_text(HEAD + "\n")
    (tmp_path / "tree/data/table.json").write_text("{}")
    (tmp_path / "data.sha256").write_text(hashlib.sha256(b"{}").hexdigest() + "  table.json\n")
    return tmp_path


RUNNER = Path(__file__).with_name("run_engine1.py")


def run(reference: Path, *recordings: str, options: tuple[str, ...] = ()) -> subprocess.CompletedProcess[str]:
    lines = []
    for n, what in enumerate(recordings):
        (reference / f"{n}.wav").write_text(what)
        lines.append(f"{what.replace(' ', '-')}\t{reference}/{n}.wav")
    (reference / "list.tsv").write_text("\n".join(lines))
    env = os.environ | {"QURAN_TAIL": "0", "PYTHONDONTWRITEBYTECODE": "1"}
    command = [sys.executable, str(RUNNER), str(reference), str(reference / "list.tsv"), *options]
    return subprocess.run(command, env=env, capture_output=True, text=True, timeout=HANGS)


def test_what_is_kept(reference: Path) -> None:
    ended = run(reference, "plain", "enhanced", "refused")
    assert (ended.returncode, "REFERENCE_DONE" in ended.stdout) == (0, True), ended.stdout + ended.stderr
    results = reference / "results"
    plain = json.loads((results / "plain/result.json").read_text())
    assert plain["json"]["heard"] == 1.0
    assert "QURAN_TAIL" not in plain["json"]["switches"]  # it was on in the caller's shell
    assert plain["about"]["sound"] == hashlib.sha256(np.ones(16000, "int16").tobytes()).hexdigest()
    assert sorted(f.name for f in (results / "enhanced").glob("*.npy")) == [
        "logprobs-enhanced.npy",
        "logprobs-main.npy",
    ]
    assert np.load(results / "enhanced/logprobs-main.npy")[0, 0] == 1.0
    assert json.loads((results / "refused/result.json").read_text())["json"]["error"] == {"code": "not_audio"}
    assert (plain["mode"], plain["machine"], plain["json"]["main"]) == ("cpu", machine("cpu"), "compiled")

    before = (results / "plain/result.json").stat().st_mtime_ns
    assert "3 recordings, 0 to run" in run(reference, "plain", "enhanced", "refused").stdout
    assert (results / "plain/result.json").stat().st_mtime_ns == before


@pytest.mark.parametrize(
    ("file", "text", "why"),
    [
        (
            "passes.json",
            '{"diag": [{"p": "B"}, {"p": "skip-error", "error": "KeyError: 3"}]}',
            "pass skip-error: KeyError",
        ),
        ("result.json", '{"about": {"ear3_skipped": true}}', "the third model was left out"),
        ("result.json", "", "it cannot be read: JSONDecodeError"),
        ("result.json", "{}", "it cannot be read: KeyError"),
        ("result.json", "null", "it cannot be read: TypeError"),
        ("result.json", '{"about": null}', "it cannot be read: AttributeError"),
        ("passes.json", '{"diag": [{}]}', "it cannot be read: KeyError"),
        ("passes.json", None, "it cannot be read: FileNotFoundError"),
    ],
)
def test_a_result_kept_earlier_is_held_to_the_same(reference: Path, file: str, text: str | None, why: str) -> None:
    run(reference, "plain", "enhanced")
    kept = reference / "results/plain" / file
    kept.unlink() if text is None else kept.write_text(text)
    ended = run(reference, "plain", "enhanced")
    assert "2 recordings, 1 to run" in ended.stdout
    assert f"plain: what is there does not count, and is set aside: {why}" in ended.stdout
    assert "2 recordings, 0 to run" in run(reference, "plain", "enhanced").stdout
    [aside] = (reference / "set-aside").iterdir()
    assert (aside / file).read_text() == text if text is not None else not (aside / file).exists()


def test_a_result_is_there_whole_or_not_at_all(
    reference: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Whatever ends the runner while it writes: nothing of it stands among the results."""
    kill = """
plain = write
def write(path, document):
    plain(path, document)
    os.kill(os.getpid(), 9)

"""
    code = Path(__file__).with_name("run_engine1.py").read_text()
    runner = tmp_path / "dies.py"
    runner.write_text(code.replace("\ndef one(", kill + "\ndef one("))
    monkeypatch.setitem(globals(), "RUNNER", runner)
    assert run(reference, "plain").returncode == -9
    assert (reference / "under-way/result/passes.json").exists()
    assert not list(reference.glob("results/*"))


def test_a_recording_that_takes_the_process_with_it_is_given_up(reference: Path) -> None:
    some = "takes the process with it", "plain"
    for _ in range(3):
        assert run(reference, *some).returncode == -9
        assert not (reference / "results/plain").exists()  # it is never reached
    ended = run(reference, *some)
    assert (ended.returncode, ended.stdout.splitlines()[-1]) == (NOT_DONE, "NOT DONE: takes-the-process-with-it")
    assert (reference / "results/plain").exists()
    assert not (reference / "under-way").exists()


def test_a_start_that_cannot_go_on_leaves_no_name_behind(reference: Path) -> None:
    """Else the queue would take the name for a recording that ended the engine, and start again without end."""
    (reference / "under-way").mkdir()
    (reference / "under-way/name").write_text("plain")
    (reference / "tree/data/table.json").write_text("another")
    assert run(reference, "plain").returncode == 1
    assert not (reference / "under-way").exists()
    assert (reference / "crashes.txt").read_text() == "plain\n"


def test_a_kill_before_the_name_was_written_blocks_nothing(reference: Path) -> None:
    (reference / "under-way/result").mkdir(parents=True)
    assert run(reference, "plain").returncode == 0


@pytest.mark.parametrize(
    ("what", "why"),
    [
        ("second model fails", "ear2.logprobs: MemoryError: no room"),
        ("enhancement fails", "analysis2._enhance_fill: ValueError: no spectrum"),
        ("reading model fails", "repair.whisper_text: OSError: no space left"),
        ("sound cannot be read", "analyze_video.read_window: OSError: no such window"),
        ("a pass fails", "pass skip-error: KeyError: 3"),
        ("no third model", "the third model was left out"),
        ("not compiled", "the compiled main model failed"),
        ("crashes", "bang"),
    ],
)
def test_what_does_not_count(reference: Path, what: str, why: str) -> None:
    ended = run(reference, what, "plain", "enhanced")
    assert ended.returncode == NOT_DONE, ended.stdout + ended.stderr
    assert ended.stdout.endswith(f"NOT DONE: {what.replace(' ', '-')}\n")
    assert ended.stdout.count(f"RuntimeError: {why}") == 3
    # The others are not touched by it: a failure of the compiled model stays in engine1-fork for good.
    assert {f.parent.name for f in (reference / "results").glob("*/result.json")} == {"plain", "enhanced"}


def test_on_a_gpu_the_main_model_is_not_compiled_and_that_counts(reference: Path) -> None:
    ended = run(reference, "plain", options=("--mode", "gpu", "--results", str(reference / "gpu")))
    assert ended.returncode == 0, ended.stdout + ended.stderr
    plain = json.loads((reference / "gpu/plain/result.json").read_text())
    assert (plain["mode"], plain["machine"]) == ("gpu", f"NVIDIA A10 with {machine('cpu')}")
    assert plain["json"]["main"] == "plain"


@pytest.mark.parametrize("more", ["", "--results gpu --logprobs saved", "--results {}/tree/../results"])
def test_what_a_processor_heard_does_not_go_for_a_gpus(reference: Path, more: str) -> None:
    ended = run(reference, "plain", options=("--mode", "gpu", *more.format(reference).split()))
    assert ended.returncode not in (0, NOT_DONE) and "hears everything itself" in ended.stderr


def test_without_a_gpu_engine1_would_take_the_processor_and_that_is_refused(reference: Path) -> None:
    (reference / "tree/tools/no-card").touch()
    ended = run(reference, "plain", options=("--mode", "gpu", "--results", str(reference / "gpu")))
    assert ended.returncode not in (0, NOT_DONE) and "found no GPU" in ended.stderr
    assert not (reference / "gpu").exists()


def test_a_machine_is_named_by_its_card_and_its_processor(monkeypatch: pytest.MonkeyPatch) -> None:
    processor = machine("cpu")
    assert len(processor.split()) == 3 and "?" not in processor
    monkeypatch.setattr("torch.cuda.get_device_name", lambda: "NVIDIA A10")
    assert machine("gpu") == f"NVIDIA A10 with {processor}"


@pytest.mark.parametrize(("file", "text"), [("tree/data/table.json", "{1}"), ("commit.txt", "another")])
def test_another_engine_or_other_tables_are_refused(reference: Path, file: str, text: str) -> None:
    (reference / file).write_text(text)
    ended = run(reference, "plain")
    assert ended.returncode not in (0, NOT_DONE)
    assert not (reference / "results").exists()


def test_it_stops_before_the_disk_is_full(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    disk = SimpleNamespace(used=890, free=110)
    monkeypatch.setattr(shutil, "disk_usage", lambda _: disk)
    check_disk(tmp_path)
    disk.used, disk.free = 891, 109
    with pytest.raises(SystemExit, match="more than 89 % full"):
        check_disk(tmp_path)


ENGINE = """
import os, shutil, sys, time
name = sys.argv[2].removesuffix(".tsv")
print(name, *sys.argv[3:], file=open("ran", "a"))
what = open(sys.argv[2]).read().strip()
if what == "some fail": print("NOT DONE: one two"); sys.exit(3)
if what == "is killed": os.makedirs("under-way"); open("under-way/name", "w").write("one"); os.kill(os.getpid(), 15)
if what == "crashes twice":
    if open("ran").read().count(name) == 3: shutil.rmtree("under-way"); sys.exit()
    os.makedirs("under-way", exist_ok=True); open("under-way/name", "w").write("one"); os.kill(os.getpid(), 9)
if what == "cannot start, and left a name": os.makedirs("under-way"); open("under-way/name", "w").close(); sys.exit(1)
if what == "cannot start": sys.exit("the frozen copy is not the commit this script is for")
if what == "goes on": open("began", "w").close(); time.sleep(600)
"""


@pytest.fixture
def queue(tmp_path: Path) -> Path:
    shutil.copy(Path(__file__).with_name("queue.sh"), tmp_path)
    (tmp_path / "logs").mkdir()
    (tmp_path / "run_watched.py").write_text(ENGINE)
    for part in ("fast_set", "again", "census-1", "census-2"):
        (tmp_path / f"{part}.tsv").write_text("fine")
    return tmp_path


def run_queue(folder: Path) -> tuple[int, str, list[str]]:
    """How it ended, the last line of its log, and which parts it ran."""
    ended = subprocess.run([str(folder / "queue.sh")], capture_output=True, text=True, timeout=HANGS)
    log, ran = folder / "logs/queue.log", folder / "ran"
    said = log.read_text().splitlines()[-1].split(" ", 1)[1] if log.exists() else ended.stderr.strip()
    return ended.returncode, said, [line.split()[0] for line in ran.read_text().splitlines()] if ran.exists() else []


def test_the_queue_goes_on_after_a_part_with_failures(queue: Path) -> None:
    (queue / "fast_set.tsv").write_text("some fail")
    (queue / "census-1.tsv").write_text("some fail")
    every = ["fast_set", "again", "census-1", "census-2"]
    assert run_queue(queue) == (1, "ENDED, all but these are done: fast: one two; census-1: one two", every)
    ran = (queue / "ran").read_text().splitlines()
    assert ran[1:3] == ["again --results results-again", "census-1 --logprobs /home/ubuntu/quran_exp_r25/census/lp"]
    for part in ("fast_set", "census-1"):
        (queue / f"{part}.tsv").write_text("fine")
    assert run_queue(queue) == (0, "ALL DONE", every * 2)


def test_the_queue_starts_the_engine_again_when_a_recording_ended_it(queue: Path) -> None:
    (queue / "fast_set.tsv").write_text("crashes twice")
    assert run_queue(queue) == (0, "ALL DONE", ["fast_set"] * 3 + ["again", "census-1", "census-2"])
    said = "fast: the engine ended with 137 at one, and is started again"
    assert (queue / "logs/queue.log").read_text().count(said) == 2


@pytest.mark.parametrize(
    ("what", "why"),
    [
        ("is killed", "stopped with kill"),
        ("cannot start", "with 1: logs/again.log"),
    ],
)
def test_the_queue_ends_when_its_engine_was_stopped_or_cannot_start(queue: Path, what: str, why: str) -> None:
    (queue / "again.tsv").write_text(what)
    assert run_queue(queue) == (1, f"ENDED: again, {why}", ["fast_set", "again"])
    assert not (queue / "under-way").exists()  # else it would count as a crash of that recording


def test_the_queue_starts_nothing_again_that_was_not_killed(queue: Path) -> None:
    (queue / "again.tsv").write_text("cannot start, and left a name")
    assert run_queue(queue) == (1, "ENDED: again, with 1: logs/again.log", ["fast_set", "again"])


def test_the_queue_stops_when_asked(queue: Path) -> None:
    (queue / "stop").touch()
    assert run_queue(queue) == (1, "ENDED: the file 'stop' is there", [])


def test_there_is_one_queue_and_one_engine(queue: Path) -> None:
    (queue / "fast_set.tsv").write_text("goes on")
    first = subprocess.Popen([str(queue / "queue.sh")])
    until = time.monotonic() + HANGS
    while not (queue / "began").exists():
        assert time.monotonic() < until
        time.sleep(0.05)
    try:
        for _ in range(2):  # also when only the engine of the first one is left
            second = subprocess.run([str(queue / "queue.sh")], capture_output=True, text=True, timeout=HANGS)
            assert (second.returncode, second.stderr) == (1, "a queue, or an engine it started, is at work here\n")
            first.kill()
            first.wait()
    finally:
        os.kill(int((queue / "logs/current.pid").read_text()), signal.SIGKILL)
    assert (queue / "ran").read_text() == "fast_set\n"
