"""Between a worker and the control plane (docs/system-design.md, Tasks and reports)."""

from typing import Annotated, Literal

from pydantic import ConfigDict, Field, StringConstraints, TypeAdapter

from projectq_contracts._base import (
    Code,
    Codes,
    Error,
    Id,
    Mode,
    Model,
    Ms,
    Percent,
    Review,
    Sha256,
    SourceId,
    SurahRecited,
    Text,
    Time,
    Url,
)
from projectq_contracts.recognition import Recognition

Bytes = Annotated[int, Field(ge=1)]


class Address(Model):
    """A signed address for one file. It is a secret while it lasts: never log it."""

    url: Url = Field(repr=False)
    expires: Time
    headers: dict[Annotated[str, StringConstraints(pattern=r"^[a-z0-9-]+$")], str] | None = None
    """To be sent exactly so, when reading too: they are part of the signature."""


class Call(Model):
    """A provider's call that is under way."""

    provider: Text
    id: Text


class Start(Model):
    """A worker begins a task. The same `key` again gives the same Attempt, with fresh addresses."""

    dispatch: Id
    key: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$")]
    node: Annotated[str, StringConstraints(min_length=1, max_length=100)]
    build: Text


class Unwanted(Model):
    """Not to be done, here and now. What happens instead is decided already: end the task without working."""

    step: Literal["none"]


class PrepareOrder(Model):
    step: Literal["prepare"]
    attempt: Id
    read: Address
    longest: Ms
    write_sound: Address
    write_track: Address


class RecognizeOrder(Model):
    step: Literal["recognize"]
    attempt: Id
    mode: Mode
    read: Address
    duration: Ms
    call: Call | None = None


class RenderOrder(Model):
    step: Literal["render"]
    attempt: Id
    recognition: Id
    source: SourceId
    read: Address
    write: Address


Order = Annotated[Unwanted | PrepareOrder | RecognizeOrder | RenderOrder, Field(discriminator="step")]
ORDER: TypeAdapter[Order] = TypeAdapter(Order, config=ConfigDict(hide_input_in_errors=True))
"""Reads the answer to `Start`: ORDER.validate_json(body)."""

Stage = Literal["read", "probe", "decode", "provider", "acoustic", "decode_repair", "captions", "render", "write"]


class Standing(Model):
    """The answer to `Progress` and to `Call`. Not wanted: kill the engine or cancel the call,
    send the failure `cancelled`, and return `unwanted` to Hatchet."""

    wanted: bool


class Refusal(Model):
    """The answer, with a 4xx status, to a message that is not taken."""

    error: Error


class Progress(Model):
    """A stage began, or how far it is. The control plane takes any code as a stage; our workers use these."""

    n: Annotated[int, Field(ge=1)]
    at: Time
    stage: Code
    part: Annotated[float, Field(ge=0, le=1)] | None = None


class Usage(Model):
    """What a provider's call used: sent with a result and with a failure, because both cost money (R30)."""

    call: Call
    """Which call: an Attempt may have collected one that an earlier Attempt made."""
    container: Ms
    cold_start: Ms | None = None


class Track(Model):
    """A video's own sound, copied unchanged and stored beside it (R29). When it could not be copied there is none, and
    the warning `track_not_copied`."""

    type: Annotated[str, StringConstraints(pattern=r"^audio/[a-z0-9.+-]+$")]
    bytes: Bytes


class PrepareResult(Model):
    at: Time
    sound_hash: Sha256
    duration: Ms
    decoder: Text
    track: Track | None = None
    warnings: Codes


class RecognizeResult(Model):
    at: Time
    recognition: Recognition
    usage: Usage | None = None


class RenderResult(Model):
    at: Time
    bytes: Bytes
    sha256: Sha256
    recitation_percent: Percent
    surahs: list[SurahRecited]
    review: Review


FileCode = Literal[
    "empty_file",
    "not_audio",
    "no_audio_stream",
    "no_audio_samples",
    "audio_too_short",
    "decode_failed",
    "too_long",
    "too_big",
]
"""The file is wrong. The caller sees these as they are (docs/api.md)."""

NodeCode = Literal[
    "engine_crashed",
    "engine_failed",
    "timed_out",
    "provider_failed",
    "provider_budget",
    "storage_failed",
    "upload_replaced",
    "render_failed",
    "cancelled",
    "internal",
]
"""We are at fault, or we stopped it ourselves."""


class Failure(Model):
    at: Time
    code: Code
    retryable: bool
    """False: no other try can succeed, so the job fails now. Not looked at for `cancelled`: it never fails a Work."""
    stage: Code | None = None
    detail: Annotated[str, StringConstraints(max_length=4000)] | None = None
    usage: Usage | None = None


class Receipt(Model):
    """The answer to a result and to a failure."""

    outcome: Literal["accepted", "late", "kept"]
