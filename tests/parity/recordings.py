"""The recordings a comparison runs over."""

import tomllib
from pathlib import Path
from typing import NamedTuple

FAST_SET = Path(__file__).with_name("fast_set.toml")


class Recording(NamedTuple):
    name: str
    file: Path
    kind: str


def fast_set(path: Path = FAST_SET) -> list[Recording]:
    listed = tomllib.loads(path.read_text(encoding="utf-8"))
    found: list[Recording] = []
    for group in listed["group"]:
        folder = Path(listed["folders"][group["folder"]])
        if "every" in group:  # the videos: named by an id of 32 characters, and some are there twice under one id
            once: dict[str, Path] = {}
            for file in sorted(folder.glob(group["every"])):
                once.setdefault(file.name[:32], file)
            found += [Recording(f"video-{key[:8]}", file, group["class"]) for key, file in once.items()]
        else:
            found += [Recording(Path(f).stem, folder / f, group["class"]) for f in group["files"]]
    names = [r.name for r in found]
    if twice := {n for n in names if names.count(n) > 1}:
        raise ValueError(f"two recordings of one name: {sorted(twice)}")
    return found
