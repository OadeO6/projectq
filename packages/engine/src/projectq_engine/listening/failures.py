"""What happens when something fails in `listen`: the attempt ends, or only the part that failed is left out."""

import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager

from projectq_engine.failure import EngineError, trouble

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


@contextmanager
def trouble_if_it_fails(what: str) -> Iterator[None]:
    """For the models, and what else is reckoned with torch. No sound is known on which it fails. It fails when it gets
    no memory, and its library says that with an error of its own (torch with a RuntimeError), which would be taken for
    a mistake of ours. The words without its answer would be others, so the attempt ends."""
    try:
        yield
    except Exception as e:
        raise trouble(f"{what} failed: {type(e).__name__}: {e}") from e
