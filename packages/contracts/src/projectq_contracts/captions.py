"""The caption file a caller reads: captions/1 (docs/recognition-format.md)."""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from projectq_contracts._base import Ayah, Id, Model, Ms, Percent, Review, Source, Surah, SurahRecited, Text

Position = Annotated[int, Field(ge=1)]


class VerseWords(Model):
    surah: Surah
    ayah: Ayah
    words: Annotated[list[Position], Field(min_length=2, max_length=2)]
    """The first and the last word, counted from 1."""


class Caption(Model):
    start: Ms
    end: Ms
    verses: Annotated[list[VerseWords], Field(min_length=1)] | None = None
    formula: Literal["basmala", "istiadha"] | None = None
    arabic: Text
    text: Text
    """The translation; "…" where this Source has no words of its own for the caption."""
    words: Annotated[list[Annotated[list[Ms], Field(min_length=2, max_length=2)]], Field(min_length=1)]
    """Start and end of each Arabic word."""
    uncertain: Literal[True] | None = None
    quoted: Literal[True] | None = None
    repeated: Literal[True] | None = None

    @model_validator(mode="after")
    def _rules(self) -> Self:
        if self.end < self.start:
            raise ValueError("a caption ends before it starts")
        if (self.verses is None) == (self.formula is None):
            raise ValueError("a caption has either verses or a formula")
        if self.verses is not None:
            count = sum(v.words[1] - v.words[0] + 1 for v in self.verses)
            if count != len(self.words):
                raise ValueError(f"{count} words and {len(self.words)} word times")
        return self


class Captions(Model):
    """All of a caption file that comes from its Recognition and its Source."""

    duration: Ms
    source: Source
    arabic_credit: Text
    captions: list[Caption]
    surahs: list[SurahRecited]
    recitation_percent: Percent
    review: Review

    @model_validator(mode="after")
    def _within_the_recording(self) -> Self:
        for i, c in enumerate(self.captions):
            if c.end > self.duration:
                raise ValueError(f"caption {i} ends after the recording")
        return self


class CaptionFile(Captions):
    format: Literal["captions/1"]
    recognition: Id
    renderer: Text
    """The version of what wrote this file."""
