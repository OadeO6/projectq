"""A worker's settings: environment variables, read once at start into one typed object (docs/code-structure.md,
Conventions). Secrets are files, and the settings name them.

Nothing else of ours reads the environment. Two libraries do, Hatchet's SDK and OpenTelemetry, and would follow it past
these settings, to another server with our token: a worker refuses to start with their variables set. hatchet() also
keeps the SDK from reading .env files.
"""

import os
from pathlib import Path
from typing import Self

from hatchet_sdk import ClientConfig, Hatchet
from hatchet_sdk.config import ClientTLSConfig, HealthcheckConfig, OpenTelemetryConfig, TenacityConfig
from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """What every worker needs. A worker with settings of its own extends this."""

    model_config = SettingsConfigDict(frozen=True, extra="ignore", env_ignore_empty=True)

    node_name: str
    """What Hatchet's dashboard, our logs and every result call this worker."""
    hatchet_token_file: Path
    hatchet_tls: bool = True
    """Off only where everything is on one machine."""
    listen_internal: str = Field(pattern=r"^[^:\s]+:[0-9]+$")
    """host:port of /metrics: localhost, later the private network. Never reachable from outside."""
    build: str = "unknown"
    """The commit this worker was built from. Its image sets it."""
    traces_endpoint: str | None = Field(None, pattern=r"^https?://")
    """An OTLP receiver over HTTP, the whole address: http://127.0.0.1:4318/v1/traces. Without it nothing is sent."""

    @model_validator(mode="after")
    def _alone_with_the_environment(self) -> Self:
        if theirs := [name for name in os.environ if name.upper().startswith(("HATCHET_CLIENT_", "OTEL_"))]:
            raise ValueError(f"unset {', '.join(theirs)}: a library would follow it past our settings")
        return self

    def hatchet(self, health: int | None = None) -> Hatchet:
        """A client with this worker's token. Hatchet's addresses are written in the token.

        health: the port on localhost where the SDK's helper process says whether it is connected (node.py)."""
        return Hatchet(
            config=ClientConfig(
                _env_file=None,  # each part of the SDK's settings reads the files by itself
                healthcheck=HealthcheckConfig(
                    _env_file=None, enabled=health is not None, port=health or 0, bind_address="127.0.0.1"
                ),
                otel=OpenTelemetryConfig(_env_file=None),
                tenacity=TenacityConfig(_env_file=None),
                token=self.hatchet_token_file.read_text().strip(),
                tls_config=ClientTLSConfig(_env_file=None, strategy="tls" if self.hatchet_tls else "none"),
                # The SDK would send every line a task logs to Hatchet, where any node's token can read it.
                disable_log_capture=True,
            )
        )
