"""What is made for the folder of models, and not only linked."""

import json
import sys
from pathlib import Path

import pytest
from projectq_engine.runtime.models import LIST

from tests.parity import make_models
from tests.parity.make_models import LINKED, TOKENS, bound
from tests.parity.quran import TEXT


def test_only_a_verb_before_its_subject_is_marked() -> None:
    assert bound({"4:102": "..A...B.A", "1:1": "C.D"}) == {"4:102": "0000001000", "1:1": "0000"}


@pytest.fixture
def reference(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Of engine1-fork as much as is opened here, without what its own programs say of each word, and its trees."""
    kept = tmp_path / "kept/one/tokenizer.json"
    for file in [tmp_path / "tree/data" / name for name in LINKED.values()] + [kept]:
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("theirs")
    (tmp_path / "tree/data/morph").mkdir()
    (tmp_path / "tree/data/morph/tight.json").write_text('{"1:1": "B.."}')
    monkeypatch.setattr(make_models, "TOKENS_KEPT", tmp_path / "kept")
    monkeypatch.setattr(make_models, "word_facts", lambda tree: {"1:1": ["0000", "0000"]})
    monkeypatch.setattr(make_models, "write", lambda reference, models: (models / "cuts.npz").write_text("trees"))
    return tmp_path


def make(monkeypatch: pytest.MonkeyPatch, reference: Path, models: Path) -> None:
    monkeypatch.setattr(sys, "argv", ["make_models", str(reference), str(models)])
    make_models.main()


def test_an_older_folder_is_made_anew_and_the_files_behind_its_links_stay(
    reference: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    theirs, models = reference / "theirs", reference / "models"
    theirs.write_text("theirs")
    (models / "reading").mkdir(parents=True)
    ours = ["spelling.json", "read_as.json", "tanzil.txt", "quran.txt", "bound.json", "words.json", "cuts.npz"]
    for name in [*ours, TOKENS, "left-over.json"]:
        (models / name).symlink_to(theirs)
    (models / "main").symlink_to((reference / "tree/data" / LINKED["main/vocab.json"]).parent)
    (models / LIST).write_text("{}")
    with pytest.raises(FileNotFoundError):
        make(monkeypatch, reference / "elsewhere", models)
    assert (models / LIST).exists()  # a wrong REFERENCE costs nothing
    make(monkeypatch, reference, models)
    assert all((reference / "tree/data" / file).read_text() == "theirs" for file in LINKED.values())
    assert theirs.read_text() == "theirs"
    assert not any((models / name).is_symlink() for name in [*ours, TOKENS])
    assert all((models / name).is_symlink() for name in LINKED)
    assert json.loads((models / LIST).read_text()).keys() == {*ours, *LINKED, TOKENS}
    spelling, read_as = (
        json.loads((models / name).read_text(encoding="utf-8")) for name in ("spelling.json", "read_as.json")
    )
    assert len(spelling) == len(read_as) == 6236
    assert "۞" in read_as["2:26"][0] and "۞" not in spelling["2:26"][0]  # the sign of a section
    assert "tanzil.net" in (models / "tanzil.txt").read_text(encoding="utf-8")
    assert (models / "quran.txt").read_bytes() == TEXT.read_bytes()


def test_a_folder_of_something_else_is_not_touched(reference: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder = reference / "letters"
    folder.mkdir()
    (folder / "letter.txt").write_text("mine")
    with pytest.raises(SystemExit, match="not touched"):
        make(monkeypatch, reference, folder)
    assert [file.name for file in folder.iterdir()] == ["letter.txt"]
