"""What travels through Hatchet: ids only (docs/system-design.md, Tasks and reports)."""

from typing import Literal

from projectq_contracts._base import Id, Model, SourceId


class PrepareInput(Model):
    dispatch: Id
    job: Id
    upload: Id


class RecognizeInput(Model):
    """Tasks recognize-cpu and recognize-gpu. No job: several may wait on one Work."""

    dispatch: Id
    work: Id
    audio: Id


class RenderInput(Model):
    dispatch: Id
    rendering: Id
    recognition: Id
    source: SourceId


class Output(Model):
    """What every task returns to Hatchet, for people looking at the dashboard."""

    attempt: Id | None = None
    outcome: Literal["accepted", "late", "kept", "unwanted"]
