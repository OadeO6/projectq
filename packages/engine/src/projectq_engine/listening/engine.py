"""The second of the engine's calls."""

from pathlib import Path

from projectq_contracts.recognition import MadeBy, Mode, Recognition

from projectq_engine.failure import trouble_if_it_fails
from projectq_engine.listening.listener import Listener
from projectq_engine.listening.models.loaded import Loaded
from projectq_engine.listening.recited import OnProgress
from projectq_engine.listening.sound import read
from projectq_engine.runtime.models import checked

VERSION = "0"
"""Until the first official deployment (R12). The build tells one engine from another."""


class Engine:
    """The models and tables, loaded once. It hears one recording at a time."""

    def __init__(self, models: Path, mode: Mode, build: str) -> None:
        """models: the folder that tests/parity/make_models.py makes. mode: where it hears. build: the
        commit of this engine, which it cannot know itself.

        Raises when anything is missing or damaged, when there is no GPU for `gpu`, and when there is no memory for all
        of it: 5 GB, with the first recording. Then it is no engine, and whoever starts it looks for the cause."""
        made_by = MadeBy(engine=VERSION, build=build, models=checked(models), mode=mode)
        self._listener = Listener(models, made_by)
        self._models = Loaded(models, self._listener.writing.symbols, mode)
        self._models.load()

    @trouble_if_it_fails("listening")
    def listen(self, sound: Path, on_progress: OnProgress) -> Recognition:
        """What was recited, and when. sound: the file that `prepare` wrote. on_progress: is told the stage, and how
        much of it is done, from 0 to 1 or None (`Listener.listen`). It must not raise: that would be taken for a
        failure of the engine. Whoever wants it to stop kills its process.

        Raises EngineError, always worth another try: `prepare` has said already whether the file is a recording. The
        same sound gives the same Recognition, on the same kind of processor (docs/engine.md)."""
        samples = read(sound)
        return self._listener.listen(samples, self._models.on(samples), on_progress)
