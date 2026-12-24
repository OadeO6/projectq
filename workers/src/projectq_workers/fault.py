"""The one error for a step that failed: which job, which step, and whether trying again can help.
The backend has the same: backend/internal/fault.
"""

from projectq_workers.about import current


class Fault(Exception):
    """`code` is stable and for programs: a FileCode or NodeCode of projectq_contracts.node when it ends an Attempt.

    It remembers what it was about, for whoever catches it further up. The error that caused it is chained:
    `raise Fault(...) from error`.
    """

    def __init__(self, step: str, code: str, retryable: bool, message: str = "") -> None:
        super().__init__(step, code, retryable, message)  # all of them: this is how it crosses to another process
        self.step, self.code, self.retryable, self.message = step, code, retryable, message
        self.about = current()

    def __str__(self) -> str:
        return ": ".join(filter(None, (self.step, self.code, self.message)))

    def fields(self) -> dict[str, object]:
        out: dict[str, object] = {"step": self.step, "code": self.code, "retryable": self.retryable}
        cause = self.message or (str(self.__cause__) if self.__cause__ else "")
        return out | ({"cause": cause} if cause else {})
