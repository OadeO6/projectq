"""A folder of files that the engine works with, the models or the Sources: is it whole, and what is it called?"""

import hashlib
import json
from pathlib import Path

LIST = "models.json"
"""In the folder of models: the sha256 of every other file in it."""


def checked(folder: Path, list_: str = LIST) -> str:
    """The name of this set of files, for `made_by.models` of a Recognition. Under one name they are the same to the
    bit. Every file is read for that: one that is damaged is loaded without a word, and hears other words.

    list_: the file in the folder that has the sums of the others.
    """
    listed: dict[str, str] = json.loads((folder / list_).read_text(encoding="utf-8"))
    there = {str(file.relative_to(folder)) for file in folder.rglob("*") if file.is_file()} - {list_}
    if there != listed.keys():
        raise ValueError(f"{folder} does not hold what its {list_} says: {', '.join(sorted(there ^ listed.keys()))}")
    for name, expected in listed.items():
        with (folder / name).open("rb") as file:
            if hashlib.file_digest(file, "sha256").hexdigest() != expected:
                raise ValueError(f"{folder / name} is not the file that {list_} names")
    return named(folder, list_)


def named(folder: Path, list_: str = LIST) -> str:
    """The name alone. Whether the files are those of the list, `checked` says."""
    return hashlib.sha256((folder / list_).read_bytes()).hexdigest()[:12]
