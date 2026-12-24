"""What the program is working on right now: a job, a Work, an Attempt. Log lines and faults take the ids from here."""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass


@dataclass(frozen=True)
class About:
    job: str | None = None
    work: str | None = None
    attempt: str | None = None

    def ids(self) -> dict[str, str]:
        return {name: value for name, value in vars(self).items() if value is not None}


_NOTHING = About()
_now: ContextVar[About] = ContextVar("about", default=_NOTHING)


def current() -> About:
    return _now.get()


@contextmanager
def about(*, job: str | None = None, work: str | None = None, attempt: str | None = None) -> Iterator[None]:
    """Everything inside is about these ids, and those already known. A new thread starts without them: say it again."""
    known = _now.get()
    token = _now.set(About(job or known.job, work or known.work, attempt or known.attempt))
    try:
        yield
    finally:
        _now.reset(token)
