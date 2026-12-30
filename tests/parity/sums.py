"""The list of a folder of files that the engine works with: the models, or the translations with their tables."""

import hashlib
import json
from pathlib import Path


def write_sums(folder: Path, list_: str, made: str | None = None) -> None:
    """Writes `list_` in the folder, the sha256 of each other file. projectq_engine.runtime.models reads it.

    made: the one file or folder in it that is new. All others keep the sum that they have in the list: a file that was
    damaged since does not get a new one, and whoever reads the folder notices it."""
    known: dict[str, str] = json.loads((folder / list_).read_text(encoding="utf-8")) if made else {}
    sums = {}
    for name in sorted(str(file.relative_to(folder)) for file in folder.rglob("*") if file.is_file()):
        if name == list_:
            continue
        if name in known and made not in (name, name.partition("/")[0]):
            sums[name] = known[name]
            continue
        with (folder / name).open("rb") as file:
            sums[name] = hashlib.file_digest(file, "sha256").hexdigest()
    (folder / list_).write_text(json.dumps(sums, indent=1) + "\n")
