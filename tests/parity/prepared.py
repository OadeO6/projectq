"""Does `prepare` make the same sound of a file as engine1-fork did? The samples bit for bit, and what is said of the
file, or why it is refused."""

import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import NamedTuple

from projectq_engine import EngineError, prepare

from tests.parity import results
from tests.parity.recordings import Recording

LONGEST = 4 * 60 * 60 * 1000
"""Milliseconds: engine1-fork has no limit, and no recording here comes near this one."""


class Said(NamedTuple):
    sound: str | None
    warnings: frozenset[str]
    error: str | None


def differences(recordings: list[Recording], reference: Path) -> Iterator[tuple[Recording, str | None]]:
    """For each recording what differs, or None."""
    for recording in recordings:
        there, here = _by_reference(reference / recording.name / "result.json"), _by_package(recording.file)
        differs = [
            f"{part}: {_plain(before)}, now {_plain(now)}"
            for part, before, now in zip(Said._fields, there, here, strict=True)
            if before != now
        ]
        yield recording, "; ".join(differs) or None


def _by_reference(result: Path) -> Said:
    try:
        made = results.read(result)
    except FileNotFoundError:
        return Said(None, frozenset(), "no result of the reference")
    return Said(made.sound, made.warnings, made.error)


def _by_package(file: Path) -> Said:
    with tempfile.TemporaryDirectory() as folder:
        try:
            made = prepare(file, Path(folder) / "sound", Path(folder) / "track", LONGEST)
        except EngineError as refused:
            return Said(None, frozenset(), refused.code)
    return Said(made.sound_hash, frozenset(made.warnings), None)


def _plain(value: str | frozenset[str] | None) -> str:
    return (", ".join(sorted(value)) if isinstance(value, frozenset) else value) or "nothing"
