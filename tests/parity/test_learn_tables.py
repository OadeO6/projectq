"""The copy of engine1-fork in which the tables of the printed texts are learned. The learning itself is its own."""

import json
from pathlib import Path

import pytest

from tests.parity.learn_tables import LARGE, PRINTED, copy_tree, credits_offered, printed


@pytest.fixture
def reference(tmp_path: Path) -> Path:
    """The frozen tree keeps its data elsewhere, behind a link, and some of that is a link again."""
    data, tree = tmp_path / "theirs", tmp_path / "reference/tree"
    learned = [
        "ibm_{}.pkl",
        "ibm_{}_atoms.pkl",
        "pivot/{}__sahih_international.npz",
        "chunks/{}.json",
        "stamps/{}.json",
    ]
    for name in [*PRINTED, "french_hamidullah"]:
        for file in [*learned, "translations/{}.json"]:
            (data / file.format(name)).parent.mkdir(parents=True, exist_ok=True)
            (data / file.format(name)).write_text("theirs")
    for name in PRINTED:
        held = {"id": name, "insert": ["(", ")"], "basmala": "former", "verses": dict.fromkeys(printed(name), "former")}
        (data / f"translations/{name}.json").write_text(json.dumps(held))
    sources = [{"id": name, "credit": "former"} for name in [*PRINTED, "french_hamidullah"]]
    (data / "translation_sources.json").write_text(json.dumps({"default": "yusuf_ali", "sources": sources}))
    (data / "models").mkdir()
    (data / "models/vocab.json").write_text("letters")
    with (data / "models/weights").open("wb") as file:
        file.truncate(LARGE)  # it takes no room on the disk
    (data / "linked.json").symlink_to(data / "chunks/french_hamidullah.json")
    (tree / "tools").mkdir(parents=True)
    (tree / "tools/modal_chunks.py").write_text("pip_install('stanza==1.15.1','torch')")
    (tree / "data").symlink_to(data)
    (tmp_path / "reference/commit.txt").write_text("6948987\n")
    return tmp_path / "reference"


def test_the_copy_has_the_printed_texts_and_nothing_learned_from_the_former_ones(
    reference: Path, tmp_path: Path
) -> None:
    copy = tmp_path / "copy"
    copy_tree(reference, copy)
    data = copy / "tree/data"
    for name in PRINTED:
        assert [f.relative_to(data).as_posix() for f in data.rglob(f"*{name}*")] == [f"translations/{name}.json"]
        held = json.loads((data / f"translations/{name}.json").read_text(encoding="utf-8"))
        assert held["verses"] == printed(name) and len(held["verses"]) == 6236
        assert held["basmala"] == held["verses"]["1:1"] and held["insert"] == ["(", ")"]
    assert printed("yusuf_ali")["1:1"] == "In the name of God, Most Gracious, Most Merciful."
    assert (data / "ibm_french_hamidullah.pkl").exists() and [f.name for f in (data / "models").iterdir()] == [
        "vocab.json"
    ]
    listed = json.loads((data / "translation_sources.json").read_text(encoding="utf-8"))
    credit = {source["id"]: source["credit"] for source in listed["sources"]}
    assert credit == credits_offered() | {"french_hamidullah": "former"} and "1938" in credit["yusuf_ali"]
    assert listed["default"] == "yusuf_ali"
    assert (copy / "tree/tools/modal_chunks.py").read_text() == "pip_install('stanza==1.15.1','torch==2.15.0')"
    assert (copy / "commit.txt").read_text() == "6948987 with yusuf-ali-1938.txt, pickthall-1930.txt\n"


def test_nobody_can_write_through_the_copy_into_the_frozen_tree(reference: Path, tmp_path: Path) -> None:
    copy_tree(reference, tmp_path / "copy")
    assert not [file for file in (tmp_path / "copy").rglob("*") if file.is_symlink()]
    (tmp_path / "copy/tree/data/linked.json").write_text("ours")
    assert (tmp_path / "theirs/chunks/french_hamidullah.json").read_text() == "theirs"


def test_a_text_with_other_verses_is_refused(reference: Path, tmp_path: Path) -> None:
    entry = tmp_path / "theirs/translations/pickthall.json"
    entry.write_text(json.dumps({"verses": {"1:1": "former"}}))
    with pytest.raises(SystemExit, match="other verses"):
        copy_tree(reference, tmp_path / "copy")
    assert not (tmp_path / "copy").exists()
