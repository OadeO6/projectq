"""What is made for the folder of models, and not only linked."""

import json
from pathlib import Path

from tests.parity.make_models import QURAN, bound, remove_old, write_texts


def test_only_a_verb_before_its_subject_is_marked() -> None:
    assert bound({"4:102": "..A...B.A", "1:1": "C.D"}) == {"4:102": "0000001000", "1:1": "0000"}


def test_our_own_texts_take_the_place_of_links_and_not_of_the_files_behind_them(tmp_path: Path) -> None:
    theirs, models = tmp_path / "theirs", tmp_path / "models"
    theirs.write_text("theirs")
    (models / "main").mkdir(parents=True)
    for name in ("main/vocab.json", "spelling.json", "read_as.json", "tanzil.txt", "quran.txt", "bound.json"):
        (models / name).symlink_to(theirs)
    remove_old(models)
    write_texts(models)
    assert theirs.read_text() == "theirs"
    assert (models / "main/vocab.json").is_symlink() and not (models / "bound.json").exists()
    spelling, read_as = (
        json.loads((models / name).read_text(encoding="utf-8")) for name in ("spelling.json", "read_as.json")
    )
    assert len(spelling) == len(read_as) == 6236
    assert "۞" in read_as["2:26"][0] and "۞" not in spelling["2:26"][0]  # the sign of a section
    assert "tanzil.net" in (models / "tanzil.txt").read_text(encoding="utf-8")
    assert (models / "quran.txt").read_bytes() == QURAN.read_bytes()
