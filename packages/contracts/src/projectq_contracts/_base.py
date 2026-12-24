"""The shapes the other modules share: schemas/common.schema.json in Python."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints


class Model(BaseModel):
    """A document, or a part of one.

    Strict, as the schemas are: "520" is not a number. Unknown fields are ignored, because a contract grows by new
    fields and the other side may be newer. A field that is None is absent: it is not written, and a null is read as
    absent.

    The message of a refusal does not repeat the document, which may hold a signed address. ValidationError.errors()
    does: do not log that.
    """

    model_config = ConfigDict(
        strict=True,
        frozen=True,
        extra="ignore",
        validate_by_name=True,
        validate_by_alias=True,
        hide_input_in_errors=True,
    )

    def to_json(self) -> str:
        return self.model_dump_json(by_alias=True, exclude_none=True)


Id = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")]


def _exists(moment: str) -> str:
    datetime.fromisoformat(moment)  # the pattern alone would take the 31st of February
    return moment


Time = Annotated[
    str,
    StringConstraints(
        pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])"
        r"T([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]\.[0-9]{3}Z$"
    ),
    AfterValidator(_exists),
    Field(json_schema_extra={"format": "date-time"}),
]
Ms = Annotated[int, Field(ge=0)]
Percent = Annotated[float, Field(ge=0, le=100)]
Mode = Literal["cpu", "gpu"]
SourceId = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*$")]
Language = Annotated[str, StringConstraints(pattern=r"^[a-z]{2,3}(-[A-Za-z0-9]+)*$")]
Code = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*$")]


def _once_each(codes: list[str]) -> list[str]:
    if len(set(codes)) != len(codes):
        raise ValueError("a code appears twice")
    return codes


Codes = Annotated[list[Code], AfterValidator(_once_each), Field(json_schema_extra={"uniqueItems": True})]
Url = Annotated[str, StringConstraints(pattern=r"^https?://")]
Sha256 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
Text = Annotated[str, StringConstraints(min_length=1)]
Surah = Annotated[int, Field(ge=1, le=114)]
Ayah = Annotated[int, Field(ge=1, le=286)]
WordRef = Annotated[
    str,
    StringConstraints(
        pattern=r"^(([1-9]|[1-9][0-9]|10[0-9]|11[0-4]):[1-9][0-9]{0,2}:[1-9][0-9]{0,2}|basmala:[1-4]|istiadha:[1-5])$"
    ),
]


class Error(Model):
    """What went wrong, for programs. `message` is for developers."""

    code: Code
    message: str
    retryable: bool


class Review(Model):
    """Should a person look before this is published, and why."""

    needed: bool
    reasons: Codes


class SurahRecited(Model):
    surah: Surah
    name: Text
    ayahs: Annotated[list[Ayah], Field(min_length=2, max_length=2)]
    """The first and the last ayah recited."""


class Source(Model):
    """A translation as a reader must see it named. `credit` has to be shown wherever its text is (R15)."""

    id: SourceId
    language: Language
    direction: Literal["ltr", "rtl"]
    translator: Text
    credit: Text
