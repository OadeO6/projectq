"""The folder of models, made up here."""

import json
from hashlib import sha256
from pathlib import Path

import pytest
from projectq_engine.runtime.models import checked


@pytest.fixture
def models(tmp_path: Path) -> Path:
    files = {"main/config.json": b"{}", "main/model": b"numbers", "words.json": b"[]"}
    folder, elsewhere = tmp_path / "models", tmp_path / "elsewhere"
    (folder / "main").mkdir(parents=True)
    elsewhere.write_bytes(files.pop("main/model"))
    (folder / "main/model").symlink_to(elsewhere)
    for name, data in files.items():
        (folder / name).write_bytes(data)
    sums = {name: sha256((folder / name).read_bytes()).hexdigest() for name in (*files, "main/model")}
    (folder / "models.json").write_text(json.dumps(sums))
    return folder


def test_a_set_is_called_by_all_that_is_in_it(models: Path) -> None:
    name = checked(models)
    assert len(name) == 12 and name == checked(models)
    (models / "words.json").write_bytes(b"[1]")
    sums = json.loads((models / "models.json").read_text()) | {"words.json": sha256(b"[1]").hexdigest()}
    (models / "models.json").write_text(json.dumps(sums))
    assert checked(models) != name


def test_a_file_that_is_not_the_one_listed_is_no_model(models: Path) -> None:
    (models / "../elsewhere").resolve().write_bytes(b"numberz")  # what the link leads to
    with pytest.raises(ValueError, match="main/model is not the file that models.json names"):
        checked(models)


def test_one_too_few_or_too_many_is_told(models: Path) -> None:
    (models / "main/adapter_config.json").touch()  # the library of the models would follow it
    with pytest.raises(ValueError, match="models.json says: main/adapter_config.json"):
        checked(models)
    (models / "main/adapter_config.json").rename(models.parent / "away")
    (models / "words.json").unlink()
    with pytest.raises(ValueError, match="models.json says: words.json"):
        checked(models)
