"""Where two engines part, on results made up here in the reference's form and in the package's."""

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from projectq_engine.listening.words import Word

from tests.parity.__main__ import main
from tests.parity.names import traced
from tests.parity.recordings import Recording
from tests.parity.results import KEPT, OWN
from tests.parity.steps import OF_COPY, OTHER_MODES, TAKEN, UNKNOWN_ROUNDS, Followed, Together, follow

WORDS = [[10, 0.5, 1.0, "q"], [11, 1.0, 1.5, "q"]]
TRACE = [["decode", WORDS], ["D", WORDS], ["clamp", WORDS], ["J", WORDS[:1]], ["clamp", WORDS[:1]]]
NUMBERS = np.arange(12, dtype=np.float32).reshape(4, 3)
HEARD: dict[str, Any] = {"words": []}  # what a Recognition holds is `compare`'s business
NAME = "under-a-second"


def reference(
    root: Path,
    trace: Any = TRACE,
    numbers: Any = NUMBERS,
    error: str | None = None,
    name: str = NAME,
    of_copy: Any = None,
    warnings: Sequence[str] = (),
    **made_by: str,
) -> Path:
    folder = root / "reference" / name
    folder.mkdir(parents=True)
    summary = {"summary": {"warnings": [{"code": code} for code in warnings]}}
    said = {"error": {"code": error}} if error else summary
    about = {} if error else {"sound": "ab", "key": "key"}
    (folder / "result.json").write_text(json.dumps({"json": said, "about": about} | made_by))
    (folder / "passes.json").write_text(json.dumps({"diag": None if error else [], "trace": None if error else trace}))
    if numbers is not None and not error:
        np.save(folder / "logprobs-main.npy", numbers)
    if of_copy is not None:
        np.save(folder / "logprobs-enhanced.npy", of_copy)
    return folder.parent


def package(
    root: Path,
    trace: Any = None,
    numbers: Any = NUMBERS,
    name: str = NAME,
    numbers_of: str = OWN,
    of_copy: Any = None,
    **result: Any,
) -> Path:
    folder = root / "new" / name
    folder.mkdir(parents=True)
    made: dict[str, Any] = {
        "build": "0123456",
        "models": "ab" * 6,
        "sound": "ab",
        "error": None,
        "recognition": HEARD if "error" not in result else None,
        "warnings": [],
        "numbers": numbers_of,
        "copy": of_copy is not None,
        "rounds": 1,
    }
    (folder / "result.json").write_text(json.dumps(made | result))
    if numbers is not None:
        np.save(folder / "logprobs-main.npy", numbers)
    if of_copy is not None:
        np.save(folder / "logprobs-enhanced.npy", of_copy)
    if trace is not None:
        (folder / "passes.json").write_text(json.dumps({"trace": trace}))
    return folder.parent


def followed(root: Path, *names: str) -> Followed:
    recordings = [Recording(name, root / "none", "made") for name in names or (NAME,)]
    return follow(recordings, root / "reference", root / "new")


def on_one(root: Path) -> Together:
    return followed(root).found[NAME]


def changed(at: int, words: list[Any]) -> list[Any]:
    return [[name, words if n == at else before] for n, (name, before) in enumerate(TRACE)]


def test_every_step(tmp_path: Path) -> None:
    reference(tmp_path)
    package(tmp_path, TRACE)
    assert on_one(tmp_path) == Together(8, "clamp again")
    assert followed(tmp_path).answer.startswith("THE SAME IN EVERY STEP, on 1 recordings")


def test_a_result_without_a_recognition_is_of_no_finished_engine(tmp_path: Path) -> None:
    reference(tmp_path)
    package(tmp_path, TRACE, recognition=None)
    with pytest.raises(ValueError, match="has no Recognition: run it again"):
        followed(tmp_path)


def test_what_prepare_told_of_the_file_is_compared(tmp_path: Path) -> None:
    """Notes of the reference are not about the file."""
    reference(tmp_path, warnings=["words_missing", "stereo_out_of_phase", "audio_very_short"])
    package(tmp_path / "same", TRACE, warnings=["audio_very_short", "stereo_out_of_phase"])
    package(tmp_path, TRACE, warnings=["audio_very_short"])
    assert on_one(tmp_path).parts_at == "prepare: ab audio_very_short stereo_out_of_phase, now ab audio_very_short"
    recordings = [Recording(NAME, tmp_path / "none", "made")]
    assert not follow(recordings, tmp_path / "reference", tmp_path / "same/new").parted


def test_a_second_search_is_compared_as_far_as_the_reference_says_it(tmp_path: Path) -> None:
    """It keeps the texts that it read for one, and not whether it then searched again."""
    reference(tmp_path)
    package(tmp_path, TRACE, rounds=2)
    assert on_one(tmp_path).parts_at == "rounds: 1, now 2"
    read = tmp_path / "tree/work/whisper_verses"
    read.mkdir(parents=True)
    (read / "key.json").write_text("{}")
    assert on_one(tmp_path).parts_at == "rounds: 1, now 2"
    (read / "key.json").write_text(json.dumps({"1.00-9.00": "a text"}))
    found = on_one(tmp_path)
    assert not found.parts_at and found.not_compared == (UNKNOWN_ROUNDS,)


@pytest.mark.parametrize(
    ("new", "steps", "says"),
    [
        ({"sound": "cd"}, 0, "prepare: ab, now cd"),
        ({"sound": None, "error": "not_audio", "numbers": None}, 0, "prepare: ab, now refused as not_audio"),
        ({"numbers": NUMBERS[:3]}, 1, "main model: float32 (4, 3), now float32 (3, 3)"),
        ({"numbers": NUMBERS.astype(np.float64)}, 1, "main model: float32 (4, 3), now float64 (4, 3)"),
        (
            {"numbers": NUMBERS + np.array([[0], [0], [1e-3], [0]], np.float32)},
            1,
            "1 of 4 rows differ, by up to 0.001, the first at",
        ),
        ({"trace": changed(1, [[10, 0.5, 1.0, "q"], [12, 1.0, 1.5, "q"]])}, 4, "D: 1 words gone, 1 new, the first at"),
        ({"trace": changed(1, [[10, 0.5, 1.0, "q"], [11, 1.0, 1.52, "q"]])}, 4, "D: 1 words gone, 1 new"),
        ({"trace": changed(1, [[10, 0.5, 1.0, "q"], [11, 1.0, 1.5051, "q"]])}, 4, "D: 1 words gone, 1 new"),
        ({"trace": changed(1, [[10, 0.5, 1.0, "q"], [11, 0.9949, 1.5, "q"]])}, 4, "D: 1 words gone, 1 new"),
        ({"trace": changed(1, [[10, 0.5, 1.0, "q"], [11, 1.0, 1.5, "D"]])}, 4, "D: 1 words gone, 1 new"),
        ({"trace": changed(1, [*WORDS, WORDS[1]])}, 4, "D: 0 words gone, 1 new"),
        ({"trace": changed(1, WORDS[::-1])}, 4, "D: the same words in another order"),
        ({"trace": changed(4, WORDS)}, 7, "clamp again: 0 words gone, 1 new"),
        ({"trace": [TRACE[0], *TRACE[2:]]}, 4, "D, where the new engine has clamp"),
        ({"trace": [*TRACE, ["more", WORDS]]}, 8, "the end, where the new engine has more"),
    ],
)
def test_the_first_step_that_differs_is_named(tmp_path: Path, new: dict[str, Any], steps: int, says: str) -> None:
    reference(tmp_path)
    made: dict[str, Any] = {"trace": TRACE}
    package(tmp_path, **made | new)
    assert on_one(tmp_path).steps == steps and says in on_one(tmp_path).parts_at, on_one(tmp_path)
    assert followed(tmp_path).answer.startswith("THEY PART on 1 recordings")


@pytest.mark.parametrize(("kept_there", "same"), [(217.29, True), (217.3, True), (217.28, False), (217.31, False)])
def test_a_time_may_be_rounded_up_or_down_there(tmp_path: Path, kept_there: float, same: bool) -> None:
    """217.295 is a little less in binary. Python rounds it down; numpy, of which engine1-fork has some times, up."""
    reference(tmp_path, [["B", [[9, 217, kept_there, "q"], [10, kept_there, 218, "q"]]]])
    package(tmp_path, [["B", traced([Word(10, 217.295, 218), Word(9, 217, 217.295)])]])
    assert (on_one(tmp_path).parts_at == "") is same


@pytest.mark.parametrize(
    ("new", "says"),
    [
        ({"numbers": None, "trace": None, "rounds": None}, "main model, where the new engine has kept nothing"),
        ({"numbers": None, "trace": TRACE}, "main model, where the new engine has rounds"),
        ({"trace": None}, "decode, where the new engine has kept nothing"),
        ({"trace": TRACE[:2]}, "clamp, where the new engine has kept nothing"),
    ],
)
def test_what_the_new_engine_must_have_made_and_is_not_there_is_a_difference(
    tmp_path: Path, new: dict[str, Any], says: str
) -> None:
    reference(tmp_path)
    package(tmp_path, **new)
    assert says in on_one(tmp_path).parts_at and followed(tmp_path).parted == 1


@pytest.mark.parametrize("theirs", [NUMBERS, None])
def test_numbers_that_the_reference_did_not_keep_are_not_compared_and_that_is_said(tmp_path: Path, theirs: Any) -> None:
    """The census was heard once before: the reference has no numbers of it here."""
    reference(tmp_path, numbers=None)
    package(tmp_path, TRACE, theirs)
    assert on_one(tmp_path) == Together(
        7, "clamp again", "", ("the main model's numbers, which the reference did not keep",)
    )
    assert followed(tmp_path).answer.startswith("NOT ALL COMPARED.")


@pytest.mark.parametrize("trace", [None, []])
def test_so_are_the_words_after_each_step(tmp_path: Path, trace: Any) -> None:
    reference(tmp_path, trace)
    package(tmp_path, TRACE)
    found = on_one(tmp_path)
    assert (found.steps, found.parts_at) == (3, "") and "the words after each step" in found.not_compared[0]


def test_numbers_that_were_taken_from_the_reference_do_not_count_as_compared(tmp_path: Path) -> None:
    reference(tmp_path)
    package(tmp_path, TRACE, numbers=None, numbers_of=KEPT)
    lacking = (TAKEN,)
    assert on_one(tmp_path) == Together(7, "clamp again", "", lacking)
    assert followed(tmp_path).answer.startswith("NOT ALL COMPARED. 1 recordings (1 up to clamp again)")


@pytest.mark.parametrize(
    ("theirs", "ours", "steps", "says"),
    [
        (NUMBERS, NUMBERS, 9, ""),
        (NUMBERS, NUMBERS + np.float32(1), 2, "clearer copy: 4 of 4 rows differ, by up to 1"),
        (NUMBERS, None, 2, "clearer copy, where the new engine has rounds"),
        (None, NUMBERS, 2, "rounds, where the new engine has clearer copy"),
    ],
)
def test_the_clearer_copy_is_a_step_of_its_own(tmp_path: Path, theirs: Any, ours: Any, steps: int, says: str) -> None:
    reference(tmp_path, of_copy=theirs)
    package(tmp_path, TRACE, of_copy=ours)
    found = on_one(tmp_path)
    assert (found.steps, found.not_compared) == (steps, ()) and found.parts_at.startswith(says)
    assert bool(found.parts_at) is bool(says)


def test_a_copy_whose_numbers_the_new_engine_did_not_keep_is_a_difference(tmp_path: Path) -> None:
    reference(tmp_path, of_copy=NUMBERS)
    package(tmp_path, TRACE, copy=True)
    assert on_one(tmp_path).parts_at == "clearer copy: numbers, now made, and its numbers not kept"


def test_a_copy_whose_numbers_are_lost_on_either_side_is_a_difference(tmp_path: Path) -> None:
    before = package(tmp_path, TRACE, copy=True)
    after = package(tmp_path / "later", TRACE, of_copy=NUMBERS)
    found = follow([Recording(NAME, tmp_path, "made")], before, after).found[NAME]
    assert found.parts_at == "clearer copy: made, and its numbers not kept, now numbers"
    again = package(tmp_path / "again", TRACE, copy=True)
    assert follow([Recording(NAME, tmp_path, "made")], before, again).found[NAME].not_compared == (OF_COPY,)


def test_with_numbers_of_the_reference_only_that_both_made_a_copy_is_compared(tmp_path: Path) -> None:
    for name, theirs, ours in (("both", NUMBERS, True), ("only-there", NUMBERS, False), ("only-here", None, True)):
        reference(tmp_path, of_copy=theirs, name=name)
        package(tmp_path, TRACE, numbers=None, numbers_of=KEPT, copy=ours, name=name)
    found = followed(tmp_path, "both", "only-there", "only-here")
    lacking = "the samples of the clearer copy and the main model's numbers for it"
    assert lacking in found.found["both"].not_compared and f"{lacking} (1 recordings)" in found.not_compared
    assert not found.found["both"].parts_at
    assert found.found["only-there"].parts_at == "clearer copy, where the new engine has rounds"
    assert found.found["only-here"].parts_at == "rounds, where the new engine has clearer copy"


def test_a_copy_that_only_the_new_engine_made_is_seen_without_the_words_of_the_reference(tmp_path: Path) -> None:
    reference(tmp_path, trace=None)
    package(tmp_path, TRACE, of_copy=NUMBERS)
    assert on_one(tmp_path).parts_at == "rounds, where the new engine has clearer copy"


def test_a_result_that_does_not_say_whether_there_was_a_copy_is_refused(tmp_path: Path) -> None:
    reference(tmp_path)
    result = package(tmp_path, TRACE[:1]) / NAME / "result.json"
    result.write_text(json.dumps({k: v for k, v in json.loads(result.read_text()).items() if k != "copy"}))
    with pytest.raises(ValueError, match="does not say whether a clearer copy was made"):
        followed(tmp_path)


def test_a_refused_file_has_no_way_beyond_that(tmp_path: Path) -> None:
    reference(tmp_path, error="empty_file")
    package(tmp_path, numbers=None, sound=None, error="empty_file")
    assert on_one(tmp_path) == Together(1, "prepare") and "THE SAME IN EVERY STEP" in followed(tmp_path).answer


def test_a_refused_file_that_is_heard_now_is_a_difference(tmp_path: Path) -> None:
    reference(tmp_path, error="empty_file")
    package(tmp_path)
    assert on_one(tmp_path).parts_at == "prepare: refused as empty_file, now ab"


def test_recordings_that_one_side_does_not_have(tmp_path: Path) -> None:
    reference(tmp_path)
    reference(tmp_path, name="only-there")
    package(tmp_path, TRACE)
    package(tmp_path, name="only-here")
    reference(tmp_path, name="half")  # one that does not count
    (tmp_path / "reference/half/passes.json").unlink()
    package(tmp_path, name="half")
    found = followed(tmp_path, NAME, "only-there", "only-here", "half")
    assert list(found.absent) == ["only-there"] and set(found.no_reference) == {"only-here", "half"}
    assert found.answer.startswith("THEY PART on 1 recordings, and 1 of them have no new result")
    assert "2 recordings that the reference does not have" in found.not_compared
    assert followed(tmp_path, "only-here").answer.startswith("NOT ALL COMPARED. 0 recordings are the same")


@pytest.mark.parametrize("other", [{"build": "7654321"}, {"models": "cd" * 6}, {"mode": "gpu"}])
def test_results_of_several_engines_are_no_answer(tmp_path: Path, other: dict[str, str]) -> None:
    for name, made_by in ((NAME, {}), ("b", other)):
        reference(tmp_path, name=name)
        package(tmp_path, name=name, **made_by)
    with pytest.raises(ValueError, match="the new results are of several engines"):
        followed(tmp_path, NAME, "b")
    recordings = [Recording(name, tmp_path, "made") for name in (NAME, "b")]
    package(tmp_path / "later", name=NAME)
    with pytest.raises(ValueError, match="the reference's results are of several engines"):
        follow(recordings, tmp_path / "new", package(tmp_path / "later", name="b"))


def test_an_earlier_run_of_the_package_can_be_the_reference(tmp_path: Path) -> None:
    recordings = [Recording(NAME, tmp_path, "made")]
    before = package(tmp_path, TRACE, of_copy=NUMBERS)
    after = package(tmp_path / "later", TRACE, of_copy=NUMBERS, build="7654321")
    assert follow(recordings, before, after).answer.startswith("THE SAME IN EVERY STEP")
    other = package(tmp_path / "other", changed(1, WORDS[:1]), of_copy=NUMBERS, rounds=2)
    assert follow(recordings, before, other).found[NAME].parts_at == "rounds: 1, now 2"
    assert follow(recordings, before, tmp_path / "nothing").absent.keys() == {NAME}


@pytest.mark.parametrize("kept_there", [True, False])
def test_numbers_that_either_side_took_from_engine1_are_not_compared(tmp_path: Path, kept_there: bool) -> None:
    kept: dict[str, Any] = {"numbers": None, "numbers_of": KEPT, "copy": True}
    own: dict[str, Any] = {"numbers": NUMBERS, "of_copy": NUMBERS}
    there, here = (kept, own) if kept_there else (own, kept)
    before = package(tmp_path, TRACE, **there)
    after = package(tmp_path / "later", TRACE, **here)
    found = follow([Recording(NAME, tmp_path, "made")], before, after).found[NAME]
    assert found.until == "clamp again" and not found.parts_at and found.not_compared[0] == TAKEN


def test_engine1_fork_on_a_gpu_is_compared_with_ours_on_one_and_with_itself(tmp_path: Path) -> None:
    """To the bit, but for the rounds: what its reading model read there is not kept."""
    on_gpu = reference(tmp_path, mode="gpu")
    package(tmp_path, TRACE, mode="gpu", rounds=2)
    assert on_one(tmp_path) == Together(7, "clamp again", "", (UNKNOWN_ROUNDS,))
    on_cpu = reference(tmp_path / "cpu")
    for reference_, new in ((on_cpu, on_gpu), (on_gpu, on_cpu)):
        found = follow([Recording(NAME, tmp_path, "made")], reference_, new).found[NAME]
        assert found == Together(6, "clamp again", "", (OTHER_MODES, UNKNOWN_ROUNDS))
    np.save(tmp_path / "new" / NAME / "logprobs-main.npy", NUMBERS + 1)
    assert on_one(tmp_path).parts_at.startswith("main model: 4 of 4 rows differ")


@pytest.mark.parametrize("rounds", [1, None])
def test_an_early_run_of_ours_does_not_say_the_rounds(tmp_path: Path, rounds: int | None) -> None:
    before = package(tmp_path / "before", TRACE, rounds=None)
    after = package(tmp_path / "after", TRACE, rounds=rounds)
    found = follow([Recording(NAME, tmp_path, "made")], before, after).found[NAME]
    assert found == Together(7, "clamp again", "", (UNKNOWN_ROUNDS,))


def test_the_main_models_numbers_are_compared_within_one_mode_only(tmp_path: Path) -> None:
    recordings = [Recording(NAME, tmp_path, "made")]
    there = reference(tmp_path, of_copy=NUMBERS)
    here = package(tmp_path, TRACE, NUMBERS + 1, of_copy=NUMBERS + 1, mode="gpu")
    copies = "the samples of the clearer copy and the main model's numbers for it"
    found = follow(recordings, there, here).found[NAME]
    assert found == Together(8, "clamp again", "", (OTHER_MODES, copies))
    again = package(tmp_path / "again", TRACE, of_copy=NUMBERS + 1, mode="gpu")
    assert follow(recordings, here, again).found[NAME].parts_at.startswith("main model: 4 of 4 rows differ")


def test_a_folder_is_not_compared_with_itself_nor_the_wrong_way_round(tmp_path: Path) -> None:
    there, here = reference(tmp_path), package(tmp_path)
    recordings = [Recording(NAME, tmp_path, "made")]
    with pytest.raises(ValueError, match="compared with itself"):
        follow(recordings, there, there)
    with pytest.raises(ValueError, match="Are the folders swapped"):
        follow(recordings, here, there)


@pytest.mark.parametrize(
    ("new", "only", "code", "answer"),
    [
        ({"trace": TRACE}, True, 3, "2 other recordings of the list"),
        ({}, True, 1, "THEY PART on 1 recordings"),
        ({"sound": "cd"}, True, 1, "THEY PART on 1 recordings"),
        (None, True, 1, "1 of them have no new result"),
        ({"trace": TRACE}, False, 0, "THE SAME IN EVERY STEP"),
    ],
)
def test_the_answer_for_a_list(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    new: Any,
    only: bool,
    code: int,
    answer: str,
) -> None:
    reference(tmp_path)
    (tmp_path / "new").mkdir(exist_ok=True)
    if new is not None:
        package(tmp_path, **new)
    listed = [Recording(name, tmp_path, "made") for name in ((NAME, "b", "c") if only else (NAME,))]
    monkeypatch.setattr("tests.parity.__main__.fast_set", lambda: listed)
    ask = [*(["--only", NAME] if only else []), "steps", str(tmp_path / "reference"), str(tmp_path / "new")]
    monkeypatch.setattr("sys.argv", ["parity", *ask])
    assert main() == code and answer in capsys.readouterr().out.splitlines()[-1]
