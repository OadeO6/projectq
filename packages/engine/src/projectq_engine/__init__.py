"""The engine. Its three calls, prepare, listen and render, are exported here and nowhere else (docs/engine.md).

Everything below this package is private to it: workers import from `projectq_engine` only, and `make check` refuses
anything deeper. It knows nothing of Hatchet, Postgres, R2, Modal or the platform.
"""

from typing import TYPE_CHECKING, Any

from projectq_engine.failure import EngineError
from projectq_engine.preparing.prepare import Prepared, prepare
from projectq_engine.rendering.captions import render
from projectq_engine.rendering.sources import Source, Sources

if TYPE_CHECKING:
    from projectq_engine.listening.engine import Engine

__all__ = ["Engine", "EngineError", "Prepared", "Source", "Sources", "prepare", "render"]


if not TYPE_CHECKING:  # else the type check takes any misspelled name for one that is here

    def __getattr__(name: str) -> Any:
        """Engine is imported when somebody asks for it: it needs the package's extra `listen`, 1.4 GB of libraries,
        which a worker that only prepares and renders does not have."""
        if name == "Engine":
            from projectq_engine.listening.engine import Engine

            return Engine
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
