"""Learns what engine1-fork divides a translation by, from the printed text (data/translations), in a copy of its tree.

    export PYTHONPATH=packages/engine/src:packages/contracts/src:workers/src
    /usr/bin/python3 -B -m tests.parity.learn_tables REFERENCE COPY

COPY is then a reference from which make_sources.py makes the Sources: `commit.txt` says which engine1-fork it is a copy
of, and that the texts are the printed ones. The translations keep their ids. Nothing in COPY is a link, so nothing is
written into the frozen tree. The weights of the models that listen are left out.

The programs are engine1-fork's own: tools/build_translation.py learns the dictionary, the one through its inner English
text, and the little words; a parser says how each sentence hangs together, on Modal's GPU (some cents); and
tools/check_data.py says whether all of it belongs to the text. When COPY is there already, only what is missing in it
is made.
"""

import argparse
import json
import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from tests.parity.on_modal import LARGE, use_our_account
from tests.parity.printed import kept
from tests.parity.results import ROOT

PRINTED = {"yusuf_ali": "yusuf-ali-1938.txt", "pickthall": "pickthall-1930.txt"}
TEXTS = ROOT / "data/translations"
OFFERED = ROOT / "backend/internal/processing/sources.json"
MENDED = {
    "modal_chunks.py": ("'torch'", "'torch==2.15.0'"),
    "sahih_split2.py": (
        "PF=LP.EnglishProfile() if tr.language=='en' else tr.profile",
        "PF=LP.EnglishPlusProfile.__new__(LP.EnglishPlusProfile) if tr.language=='en' else tr.profile; "
        "tr.language=='en' and LP.EnglishProfile.__init__(PF)",
    ),
}
"""What is other in the programs of the copy. The parser: the tool takes the newest version of its library, and from
2.16 on that refuses the parser's file; this is the one of 2026-11-28, when the other translations were parsed. The
dictionary: since that day it is learned with "enemies" as "enemi" and "Lord's" as "lord'", and looked up with "enemy"
and "lord", so what was learned from these forms is lost. Now both take the words alike. The former Yusuf Ali, learned
hours before that, comes out the same to the bit with this; Pickthall's dictionary had the fault."""
NOT_COPIED = {"onnx", "audio", "stage1", "fonts", "work", ".cache", "__pycache__"}


def credits_offered() -> dict[str, str]:
    """What the backend says of each Source: a caption file says the same."""
    return {source["id"]: source["credit"] for source in _read(OFFERED)["sources"]}


def left_out(folder: str, names: Sequence[str]) -> set[str]:
    """Of the models the small files are needed: engine1-fork reads the main one's letters whatever it does."""
    return {name for name in names if name in NOT_COPIED or (Path(folder) / name).stat().st_size >= LARGE}


def copy_tree(reference: Path, copy: Path) -> None:
    """Of the two translations only the entry itself is taken over, with the printed text in it: what was learned from
    the former text is not."""
    tree, half = reference / "tree", copy.with_name(f"{copy.name}.part")
    shutil.rmtree(half, ignore_errors=True)
    shutil.copytree(tree, half / "tree", ignore=left_out)
    for name in PRINTED:
        for file in (half / "tree/data").rglob(f"*{name}*"):
            if file.parent.name != "translations":
                file.unlink()
        entry = half / f"tree/data/translations/{name}.json"
        held = _read(entry)
        text = kept(TEXTS / PRINTED[name])
        if held["verses"].keys() != text.keys():
            raise SystemExit(f"{PRINTED[name]} has other verses than {entry.name}")
        source = f"data/translations/{PRINTED[name]}"
        held |= {"verses": text, "basmala": text["1:1"], "edition": source, "source": {"name": source}}
        entry.write_text(json.dumps(held, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    registry = half / "tree/data/translation_sources.json"
    listed = _read(registry)
    offered = credits_offered()
    for source in listed["sources"]:
        source["credit"] = offered.get(source["id"], source["credit"])
    registry.write_text(json.dumps(listed, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    for name, (theirs, ours) in MENDED.items():
        tool = half / "tree/tools" / name
        code = tool.read_text(encoding="utf-8")
        if code.count(theirs) != 1:
            raise SystemExit(f"{name} does not have once: {theirs}")
        tool.write_text(code.replace(theirs, ours), encoding="utf-8")
    commit = (reference / "commit.txt").read_text().strip()
    (half / "commit.txt").write_text(f"{commit} with {', '.join(PRINTED.values())}\n")
    half.rename(copy)


def belongs(copy: Path) -> bool:
    """Is it a copy, of the texts and credits that are here now and with the programs mended? What was learned would not
    show it."""
    data, tools = copy / "tree/data", copy / "tree/tools"
    if not all(ours in (tools / name).read_text(encoding="utf-8") for name, (_, ours) in MENDED.items()):
        return False
    credit = {s["id"]: s["credit"] for s in _read(data / "translation_sources.json")["sources"]}
    return credits_offered().items() <= credit.items() and all(
        _read(data / f"translations/{name}.json")["verses"] == kept(TEXTS / file) for name, file in PRINTED.items()
    )


def _read(file: Path) -> Any:
    return json.loads(file.read_text(encoding="utf-8"))


def _whole(file: Path) -> bool:
    """engine1-fork's programs write in place: one that was stopped leaves half a file."""
    try:
        _read(file)
    except (FileNotFoundError, ValueError):
        return False
    return True


def learn(copy: Path, names: Sequence[str]) -> None:
    tree = copy / "tree"

    def tool(name: str, *given: str) -> None:
        subprocess.run([sys.executable, "-B", f"tools/{name}.py", *given], cwd=tree, check=True)

    def missing(what: str) -> list[str]:
        return [name for name in names if not _whole(tree / what.format(name))]

    for name in missing("data/stamps/{}.json"):
        tool("build_translation", name)
    use_our_account()
    for name in missing("work/chunks_out/{}.json"):  # one by one: both would fetch the parser into the same place
        subprocess.run(["modal", "run", "tools/modal_chunks.py", "--ids", name], cwd=tree, check=True)
    for name in missing("data/chunks/{}.json"):
        tool("chunks", "convert", name)
    tool("check_data", *names)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("reference", type=Path)
    parser.add_argument("copy", type=Path)
    asked = parser.parse_args()
    if not asked.copy.exists():
        copy_tree(asked.reference.resolve(), asked.copy.resolve())
    if not belongs(asked.copy):
        raise SystemExit(f"{asked.copy} has other texts, credits or programs than it would get now: make another COPY")
    learn(asked.copy.resolve(), list(PRINTED))


if __name__ == "__main__":
    main()
