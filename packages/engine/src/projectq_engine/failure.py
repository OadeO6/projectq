"""The one error of the engine's calls."""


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
