"""What was heard in an Audio, and nothing that can be looked up: format 1 (docs/recognition-format.md, record 0011)."""

from typing import Annotated, Literal, Self

from pydantic import Field, StringConstraints, model_validator

from projectq_contracts._base import Code, Codes, Model, Ms, Text, WordRef
from projectq_contracts._base import Mode as Mode  # the engine is told its mode in these words


class TextEdition(Model):
    edition: Text
    checksum: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{12}$")]


class MadeBy(Model):
    engine: Text
    build: Text
    models: Text
    mode: Mode


class Word(Model):
    ref: WordRef
    start: Ms
    end: Ms
    break_: Annotated[float, Field(ge=0, le=1)] | None = Field(None, alias="break")
    """How likely a caption should end after this word; 1 = always."""


class Cut(Model):
    """One caption: the words `first` to `last`, included, counted from 0."""

    first: Ms
    last: Ms
    start: Ms
    end: Ms
    doubt: Annotated[Codes, Field(min_length=1)] | None = None
    quoted: Literal[True] | None = None


class Note(Model):
    """Where something may be missing or was inferred."""

    code: Code
    start: Ms | None = None
    end: Ms | None = None
    voiced: Ms | None = None
    words: Annotated[list[WordRef], Field(min_length=1)] | None = None
    probably_recited: bool | None = None

    @model_validator(mode="after")
    def _a_place_has_both_ends(self) -> Self:
        if (self.start is None) != (self.end is None):
            raise ValueError("a note has a start and an end, or neither")
        return self


PADDING = 1000
"""The models hear the end of a recording padded, so a word or a note may end a little after it. At most 0.92 s, in 20
of 707 real results. A caption never does."""


class Recognition(Model):
    format: Literal[1]
    text: TextEdition
    made_by: MadeBy
    duration: Ms
    sound: Ms
    unexplained: Ms
    words: list[Word]
    captions: list[Cut]
    notes: list[Note]

    @model_validator(mode="after")
    def _rules(self) -> Self:
        """What the schema cannot say. The backend checks the same: backend/internal/contract/recognition.go."""
        if not self.unexplained <= self.sound <= self.duration:
            raise ValueError("unexplained <= sound <= duration does not hold")
        said = 0
        for i, w in enumerate(self.words):
            if w.start < said:
                raise ValueError(f"word {i} starts before the word in front of it")
            if not self._holds(w.start, w.end):
                raise ValueError(f"word {i} ends before it starts, or lies after the recording")
            said = w.start
        following = 0
        for i, c in enumerate(self.captions):
            if c.first != following or not c.first <= c.last < len(self.words):
                raise ValueError(f"caption {i} does not take the words that follow")
            if not c.start <= c.end <= self.duration:
                raise ValueError(f"caption {i} ends before it starts, or after the recording")
            following = c.last + 1
        if following != len(self.words):
            raise ValueError(f"word {following} is in no caption")
        for i, n in enumerate(self.notes):
            if n.start is not None and n.end is not None and not self._holds(n.start, n.end):
                raise ValueError(f"note {i} ends before it starts, or lies after the recording")
        return self

    def _holds(self, start: int, end: int) -> bool:
        return start <= end and start <= self.duration and end <= self.duration + PADDING
