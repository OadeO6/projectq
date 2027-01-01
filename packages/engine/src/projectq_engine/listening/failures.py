"""What happens when something fails in `listen`: the attempt ends, or only the part that failed is left out."""

import logging
from collections.abc import Callable

from projectq_engine.failure import EngineError

log = logging.getLogger(__name__)


class Failures:
    """For one recording: the parts that only improve the words, and failed, by name. Its captions then need a look."""

    def __init__(self) -> None:
        self.of: list[str] = []

    def unless_it_fails[T](self, name: str, before: T, part: Callable[[], T]) -> T:
        """What the part gives, or what there was before it.

        Trouble of the machine is another matter: another try may give the right words, and the same sound should not
        have others because memory was short. So that ends the attempt.
        """
        try:
            return part()
        except (MemoryError, OSError, EngineError):
            raise
        except Exception:
            log.exception("a part of listening failed, and the words stay as they were before it: %s", name)
            self.of.append(name)
            return before
