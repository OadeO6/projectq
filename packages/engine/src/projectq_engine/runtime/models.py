"""The folder of models: is it whole, and what is it called?"""

import hashlib
import json
from pathlib import Path

LIST = "models.json"
"""In that folder: the sha256 of every other file in it."""


def checked(models: Path) -> str:
    """The name of this set of models, for `made_by.models` of a Recognition. Under one name they are the same to the
    bit. Every file is read for that: one that is damaged is loaded without a word, and hears other words.
    """
    listed: dict[str, str] = json.loads((models / LIST).read_text(encoding="utf-8"))
    there = {str(file.relative_to(models)) for file in models.rglob("*") if file.is_file()} - {LIST}
    if there != listed.keys():
        raise ValueError(f"{models} does not hold what its {LIST} says: {', '.join(sorted(there ^ listed.keys()))}")
    for name, expected in listed.items():
        with (models / name).open("rb") as file:
            if hashlib.file_digest(file, "sha256").hexdigest() != expected:
                raise ValueError(f"{models / name} is not the file that {LIST} names")
    return hashlib.sha256((models / LIST).read_bytes()).hexdigest()[:12]
