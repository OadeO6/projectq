"""The one error of the engine's calls."""

from collections.abc import Iterator
from contextlib import contextmanager


class EngineError(Exception):
    """`code` is stable and for programs. `retryable`: may the same call succeed another time, or on another machine?

    When it may not, the job ends for good. So a file is blamed only for what is certain. What went wrong here instead
    (no memory, a full disk, a tool that was killed) is `internal`, and is tried again.
    """

    def __init__(self, code: str, message: str = "", *, retryable: bool) -> None:
        super().__init__(f"{code}: {message}" if message else code)
        self.code, self.message, self.retryable = code, message, retryable


def refused(code: str, message: str = "") -> EngineError:
    """The file is wrong."""
    return EngineError(code, message, retryable=False)


def trouble(message: str) -> EngineError:
    """This machine is, or we are."""
    return EngineError("internal", message, retryable=True)


@contextmanager
def trouble_if_it_fails(what: str) -> Iterator[None]:
    """For what does not fail because of the recording: a model, a tool, or a whole call. Libraries say in errors of
    their own that they got no memory (torch with a RuntimeError), and a mistake of ours looks the same. Neither is a
    verdict on anybody's file."""
    try:
        yield
    except EngineError:
        raise
    except Exception as error:
        raise trouble(f"{what} failed: {type(error).__name__}: {error}") from error
