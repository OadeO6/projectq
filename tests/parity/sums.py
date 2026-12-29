"""Closes a folder of files that the engine works with: the models, or the translations with their tables."""

import hashlib
import json
from pathlib import Path


def write_sums(folder: Path, list_: str) -> None:
    """Writes `list_` in the folder, the sha256 of each other file. projectq_engine.runtime.models reads it."""
    sums = {}
    for name in sorted(str(file.relative_to(folder)) for file in folder.rglob("*") if file.is_file()):
        if name != list_:
            with (folder / name).open("rb") as file:
                sums[name] = hashlib.file_digest(file, "sha256").hexdigest()
    (folder / list_).write_text(json.dumps(sums, indent=1) + "\n")
