"""The runner of the reference, with a made-up engine1-fork: what it keeps, and what must not count."""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from tests.parity.run_engine1 import HEAD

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
import numpy as np
LAST_EXTRACT, _CTC, _EAGER = [{"method": "legacy"}], [None], [None]
def get_ctc_model(): _EAGER[0] = "plain"; _CTC[0] = "compiled"
def ctc_logprobs(wav): return np.full((3, 2), 2.0 if wav == "enhanced copy" else 1.0)
""",
    "repair": "_UCACHE, _WCACHE, _SCACHE = {}, {}, {}",
    "pipeline2": """
import os, analysis2, audio_extract, ear2, quran_timeline as QT
def run(src, out_json, preview, stages, verbose):
    what = open(src).read()
    if what == "refused": raise audio_extract.AudioInputError("not_audio")
    if what == "crashes": raise RuntimeError("bang")
    J, an = run_wav("a.wav", what=what)
    return J
def run_wav(wav, what, lp=None):
    given = lp is not None
    lp = lp if given else QT.ctc_logprobs(wav)
    diag, skipped = [], None
    for step in (ear2.logprobs, analysis2._enhance_fill):
        try: step(what)
        except Exception: pass  # as engine1-fork does
    if what == "enhanced": QT.ctc_logprobs("enhanced copy")
    if what == "a pass fails": diag = [{"p": "skip-error", "error": "KeyError: 3"}]
    if what == "no third model": skipped = True
    QT._CTC[0] = "plain" if what == "not compiled" else "compiled"
    if what == "not compiled": QT._CTC[0] = QT._EAGER[0]
    seen = sorted(k for k in os.environ if k.startswith("QURAN_"))
    result = {"segments": [], "heard": float(lp[0, 0]), "switches": seen}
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


def run(reference: Path, *recordings: str, options: tuple[str, ...] = ()) -> subprocess.CompletedProcess[str]:
    lines = []
    for n, what in enumerate(recordings):
        (reference / f"{n}.wav").write_text(what)
        lines.append(f"{what.replace(' ', '-')}\t{reference}/{n}.wav")
    (reference / "list.tsv").write_text("\n".join(lines))
    runner = Path(__file__).with_name("run_engine1.py")
    env = os.environ | {"QURAN_TAIL": "0", "PYTHONDONTWRITEBYTECODE": "1"}
    command = [sys.executable, str(runner), str(reference), str(reference / "list.tsv"), *options]
    return subprocess.run(command, env=env, capture_output=True, text=True, timeout=60)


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

    (results / "plain/result.json").write_text("kept")
    assert "3 recordings, 0 to run" in run(reference, "plain", "enhanced", "refused").stdout
    assert (results / "plain/result.json").read_text() == "kept"


def test_with_the_main_models_output_saved(reference: Path) -> None:
    (reference / "saved").mkdir()
    for n in range(2):
        np.save(reference / f"saved/{n}.wav.npy", np.full((3, 2), 7.0, "float16"))
    ended = run(reference, "plain", "enhanced", options=("--logprobs", str(reference / "saved")))
    assert ended.returncode == 0, ended.stdout + ended.stderr
    assert json.loads((reference / "results/plain/result.json").read_text())["json"]["heard"] == 7.0
    assert not list((reference / "results/plain").glob("*.npy"))
    assert [f.name for f in (reference / "results/enhanced").glob("*.npy")] == ["logprobs-enhanced.npy"]


@pytest.mark.parametrize(
    ("what", "why"),
    [
        ("second model fails", "ear2.logprobs: MemoryError: no room"),
        ("enhancement fails", "analysis2._enhance_fill: ValueError: no spectrum"),
        ("a pass fails", "pass skip-error: KeyError: 3"),
        ("no third model", "the third model was left out"),
        ("not compiled", "the compiled main model failed"),
        ("crashes", "bang"),
    ],
)
def test_what_does_not_count(reference: Path, what: str, why: str) -> None:
    ended = run(reference, what, "plain")
    assert ended.returncode != 0
    assert ended.stdout.count(why) >= 3  # tried three times
    assert [f.parent.name for f in (reference / "results").glob("*/result.json")] == ["plain"]


@pytest.mark.parametrize(("file", "text"), [("tree/data/table.json", "{1}"), ("commit.txt", "another")])
def test_another_engine_or_other_tables_are_refused(reference: Path, file: str, text: str) -> None:
    (reference / file).write_text(text)
    ended = run(reference, "plain")
    assert ended.returncode != 0
    assert not (reference / "results").exists()
