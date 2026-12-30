"""The list of a folder of models or Sources, as it is written here and read in the engine package."""

from pathlib import Path

import pytest
from projectq_engine.runtime.models import checked

from tests.parity.sums import write_sums


def test_what_was_there_keeps_its_sum(tmp_path: Path) -> None:
    """Or a file that was damaged since would be the right one from now on."""
    for name in ("shared", "one/about", "two/about"):
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text(name)
    write_sums(tmp_path, "list.json")
    first = checked(tmp_path, "list.json")
    (tmp_path / "two/about").write_text("made anew")
    write_sums(tmp_path, "list.json", made="two")
    assert checked(tmp_path, "list.json") != first
    (tmp_path / "one/about").write_text("damaged")
    (tmp_path / "three").write_text("three")
    write_sums(tmp_path, "list.json", made="three")
    with pytest.raises(ValueError, match="one/about is not the file"):
        checked(tmp_path, "list.json")


def test_a_file_that_is_gone_leaves_the_list(tmp_path: Path) -> None:
    for name in ("one", "two"):
        (tmp_path / name).write_text(name)
    write_sums(tmp_path, "list.json")
    (tmp_path / "one").unlink()
    write_sums(tmp_path, "list.json", made="two")
    checked(tmp_path, "list.json")
