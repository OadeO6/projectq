"""The recordings a comparison runs over: fast_set.toml says which, and why."""

import json
import tomllib
from pathlib import Path
from typing import Any, NamedTuple

FAST_SET = Path(__file__).with_name("fast_set.toml")


class Recording(NamedTuple):
    name: str
    file: Path
    kind: str


def fast_set(path: Path = FAST_SET) -> list[Recording]:
    listed = _read(path)
    found: list[Recording] = []
    for group in listed["group"]:
        folder = Path(listed["folders"][group["folder"]])
        files = sorted(folder.glob(group["every"])) if "every" in group else [folder / f for f in group["files"]]
        if not files:
            raise ValueError(f"no recordings in {folder}")
        if group["folder"] == "videos":  # named by an id of 32 characters, and some are there twice under one id
            once: dict[str, Path] = {}
            for file in files:
                once.setdefault(file.name[:32], file)
            found += [Recording(f"video-{key[:8]}", file, group["class"]) for key, file in once.items()]
        else:
            found += [Recording(file.stem, file, group["class"]) for file in files]
    names = [r.name for r in found]
    if twice := {n for n in names if names.count(n) > 1}:
        raise ValueError(f"two recordings of one name: {sorted(twice)}")
    return _as_many_as(listed["recordings"], found)


def census(path: Path = FAST_SET) -> list[Recording]:
    """The recordings for the checkpoints: each sound once, and none that the fast set holds."""
    listed = _read(path)
    folder = Path(listed["folders"][listed["census"]["folder"]])
    sounds = {name: key for name, (key, _) in json.loads(Path(listed["census"]["sounds"]).read_text()).items()}
    here = {r.file.name for r in fast_set(path)}
    in_fast_set = {name for name in sounds if name in here or name.startswith(("vid__", "t__vid_", "t__qab_"))}
    seen = {sounds[name] for name in in_fast_set}
    found = []
    for name in Path(listed["census"]["list"]).read_text().split():
        if sounds[name] not in seen:
            seen.add(sounds[name])
            found.append(Recording(Path(name).stem, folder / name, "census"))
    return _as_many_as(listed["census"]["recordings"], found)


def _as_many_as(expected: int, found: list[Recording]) -> list[Recording]:
    """A file that is gone from a folder must not make the list shorter unnoticed."""
    if len(found) != expected:
        raise ValueError(f"{len(found)} recordings, and fast_set.toml says {expected}")
    return found


def _read(path: Path) -> dict[str, Any]:
    return tomllib.loads(path.read_text(encoding="utf-8"))
