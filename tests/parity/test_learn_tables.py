"""The copy of engine1-fork in which the tables of the printed texts are learned. The learning itself is its own."""

import json
import os
import subprocess
from pathlib import Path

import pytest

from tests.parity import on_modal
from tests.parity.learn_tables import MENDED, PRINTED, TEXTS, belongs, copy_tree, credits_offered, learn
from tests.parity.on_modal import LARGE
from tests.parity.printed import kept


def printed(name: str) -> dict[str, str]:
    return kept(TEXTS / PRINTED[name])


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
    with (data / "models/weights").open("wb") as weights:
        weights.truncate(LARGE)  # it takes no room on the disk
    (data / "linked.json").symlink_to(data / "chunks/french_hamidullah.json")
    (tree / "tools").mkdir(parents=True)
    for name, (theirs, _) in MENDED.items():
        (tree / "tools" / name).write_text(f"before {theirs} after")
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
    for name, (_, ours) in MENDED.items():
        assert (copy / "tree/tools" / name).read_text() == f"before {ours} after"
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


def test_a_program_that_cannot_be_mended_is_refused(reference: Path, tmp_path: Path) -> None:
    (reference / "tree/tools/modal_chunks.py").write_text("pip_install('stanza')")
    with pytest.raises(SystemExit, match="does not have once: 'torch'"):
        copy_tree(reference, tmp_path / "copy")


def test_a_copy_of_other_texts_credits_or_programs_is_noticed(reference: Path, tmp_path: Path) -> None:
    """And the frozen tree itself, when somebody gives it for the copy."""
    copy = tmp_path / "copy"
    copy_tree(reference, copy)
    assert belongs(copy) and not belongs(reference)
    for file, one, other in (
        ("data/translation_sources.json", "1938", "1934"),
        ("data/translations/pickthall.json", "Owner", "Master"),
        ("tools/sahih_split2.py", *reversed(MENDED["sahih_split2.py"])),
    ):
        path = copy / "tree" / file
        right = path.read_text(encoding="utf-8")
        path.write_text(right.replace(one, other, 1), encoding="utf-8")
        assert not belongs(copy), file
        path.write_text(right, encoding="utf-8")


def test_only_what_is_missing_or_half_written_is_learned(
    reference: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "account.json").write_text('{"profile": "ours"}')
    monkeypatch.setattr(on_modal, "ACCOUNT", tmp_path / "account.json")
    monkeypatch.setenv("MODAL_TOKEN_ID", "of another account")
    monkeypatch.setenv("MODAL_PROFILE", "another")
    copy, ran = tmp_path / "copy", list[str]()
    copy_tree(reference, copy)
    tree = copy / "tree"

    def program(command: list[str], cwd: Path, check: bool) -> None:
        """Writes what the real one does."""
        assert cwd == tree and check
        ran.append(" ".join(command[command.index("-B") + 1 :] if "-B" in command else command))
        name = command[-1]
        made = {"modal": f"work/chunks_out/{name}.json", "build": f"data/stamps/{name}.json"}
        made["chunks"] = f"data/chunks/{name}.json"
        step = "modal" if command[0] == "modal" else Path(command[2]).stem.partition("_")[0]
        if step == "modal":
            assert os.environ["MODAL_PROFILE"] == "ours" and "MODAL_TOKEN_ID" not in os.environ
        if step in made:
            (tree / made[step]).parent.mkdir(parents=True, exist_ok=True)
            (tree / made[step]).write_text("{}")

    monkeypatch.setattr(subprocess, "run", program)
    learn(copy, ["one", "two"])
    steps = ["tools/build_translation.py {}", "modal run tools/modal_chunks.py --ids {}", "tools/chunks.py convert {}"]
    assert ran == [step.format(name) for step in steps for name in ("one", "two")] + ["tools/check_data.py one two"]
    ran.clear()
    (tree / "work/chunks_out/two.json").write_text('{"parses": [')
    learn(copy, ["one", "two"])
    assert ran == [steps[1].format("two"), "tools/check_data.py one two"]
