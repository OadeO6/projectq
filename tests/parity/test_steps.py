"""Where two engines part, on results made up here in the reference's form and in the package's."""

import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from tests.parity.__main__ import main
from tests.parity.steps import together

WORDS = [[10, 0.5, 1.0, "q"], [11, 1.0, 1.5, "q"]]
TRACE = [["decode", WORDS], ["D", WORDS], ["clamp", WORDS], ["J", WORDS[:1]], ["clamp", WORDS[:1]]]
NUMBERS = np.arange(12, dtype=np.float32).reshape(4, 3)


def reference(folder: Path, trace: list[Any] | None = None, numbers: Any = NUMBERS, sound: str | None = "ab") -> Path:
    folder.mkdir(parents=True)
    said = {} if sound else {"error": {"code": "empty_file"}}
    (folder / "result.json").write_text(json.dumps({"json": said, "about": {"sound": sound} if sound else {}}))
    (folder / "passes.json").write_text(json.dumps({"diag": [], "trace": (trace or TRACE) if sound else None}))
    if sound and numbers is not None:
        np.save(folder / "logprobs-main.npy", numbers)
    return folder


def package(
    folder: Path, trace: list[Any] | None = None, numbers: Any = NUMBERS, sound: str | None = "ab", error: Any = None
) -> Path:
    folder.mkdir(parents=True)
    (folder / "result.json").write_text(json.dumps({"sound": sound, "error": error}))
    if numbers is not None:
        np.save(folder / "logprobs-main.npy", numbers)
    if trace is not None:
        (folder / "passes.json").write_text(json.dumps({"trace": trace}))
    return folder


def changed(at: int, words: list[Any]) -> list[Any]:
    return [[name, words if n == at else before] for n, (name, before) in enumerate(TRACE)]


def test_all_of_the_way(tmp_path: Path) -> None:
    found = together(reference(tmp_path / "a"), package(tmp_path / "b", TRACE))
    assert (found.steps, found.until, found.parts_at, found.whole) == (7, "clamp again", "", True)


def test_a_new_engine_that_is_not_finished_is_followed_as_far_as_it_goes(tmp_path: Path) -> None:
    one = reference(tmp_path / "a")
    for name, trace, steps, until in (("b", None, 2, "main model"), ("c", TRACE[:2], 4, "D")):
        found = together(one, package(tmp_path / name, trace))
        assert (found.steps, found.until, found.parts_at, found.whole) == (steps, until, "", False)


@pytest.mark.parametrize(
    ("new", "steps", "says"),
    [
        ({"sound": "cd"}, 0, "prepare: ab, now cd"),
        ({"sound": None, "error": "not_audio", "numbers": None}, 0, "prepare: ab, now not_audio"),
        ({"numbers": NUMBERS[:3]}, 1, "main model: float32 (4, 3), now float32 (3, 3)"),
        ({"numbers": NUMBERS.astype(np.float64)}, 1, "main model: float32 (4, 3), now float64 (4, 3)"),
        (
            {"numbers": NUMBERS + np.array([[0], [0], [1e-3], [0]], np.float32)},
            1,
            "1 of 4 rows differ, by up to 0.001, the first at",
        ),
        ({"trace": changed(1, [[10, 0.5, 1.0, "q"], [12, 1.0, 1.5, "q"]])}, 3, "D: 1 words gone, 1 new, the first at"),
        ({"trace": changed(1, [[10, 0.5, 1.0, "q"], [11, 1.0, 1.52, "q"]])}, 3, "D: 1 words gone, 1 new"),
        ({"trace": changed(1, [[10, 0.5, 1.0, "q"], [11, 1.0, 1.5, "D"]])}, 3, "D: 1 words gone, 1 new"),
        ({"trace": changed(1, WORDS[::-1])}, 3, "D: the same words in another order"),
        ({"trace": changed(4, WORDS)}, 6, "clamp again: 0 words gone, 1 new"),
        ({"trace": [TRACE[0], *TRACE[2:]]}, 3, "D, where the new engine has clamp"),
        ({"trace": [*TRACE, ["more", WORDS]]}, 7, "the end, where the new engine has more"),
    ],
)
def test_the_first_step_that_differs_is_named(tmp_path: Path, new: dict[str, Any], steps: int, says: str) -> None:
    made: dict[str, Any] = {"trace": TRACE} | new
    found = together(reference(tmp_path / "a"), package(tmp_path / "b", **made))
    assert found.steps == steps and says in found.parts_at and not found.whole, found


def test_a_refused_file_is_the_whole_way(tmp_path: Path) -> None:
    one = reference(tmp_path / "a", sound=None)
    assert together(one, package(tmp_path / "b", sound=None, error="empty_file", numbers=None)).whole
    assert "prepare: empty_file, now" in together(one, package(tmp_path / "c", numbers=None)).parts_at


def test_numbers_that_one_side_did_not_keep_are_not_compared_and_that_is_said(tmp_path: Path) -> None:
    """The census was heard once before: the reference has no numbers of it here."""
    found = together(reference(tmp_path / "a", numbers=None), package(tmp_path / "b", TRACE))
    assert found.whole and found.without_numbers and "numbers were not compared" in str(found)


@pytest.mark.parametrize(
    ("new", "code", "ends"),
    [
        ({"trace": TRACE}, 0, "the whole way: 1"),
        ({}, 3, "as far as main model: 1"),
        ({"sound": "cd"}, 1, "parts: 1"),
        (None, 3, "missing: 1"),
    ],
)
def test_the_answer_for_a_list(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], new: Any, code: int, ends: str
) -> None:
    reference(tmp_path / "a/under-a-second")
    if new is not None:
        package(tmp_path / "b/under-a-second", **new)
    ask = ["parity", "--only", "under-a-second", "steps", str(tmp_path / "a"), str(tmp_path / "b")]
    monkeypatch.setattr("sys.argv", ask)
    assert main() == code and capsys.readouterr().out.splitlines()[-1] == ends
