"""A worker's settings: environment variables, read once at start into one typed object (docs/code-structure.md,
Conventions). Secrets are files, and the settings name them.

Nothing else of ours reads the environment. Hatchet's SDK does, and would follow it past these settings, to another
server with our token: hatchet() refuses to start with its variables set, and keeps it from reading .env files.
"""

import os
from pathlib import Path

from hatchet_sdk import ClientConfig, Hatchet
from hatchet_sdk.config import ClientTLSConfig, HealthcheckConfig, OpenTelemetryConfig, TenacityConfig
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """What every worker needs. A worker with settings of its own extends this."""

    model_config = SettingsConfigDict(frozen=True, extra="ignore", env_ignore_empty=True)

    node_name: str
    """What Hatchet's dashboard, our logs and every result call this worker."""
    hatchet_token_file: Path
    hatchet_tls: bool = True
    """Off only where everything is on one machine."""

    def hatchet(self) -> Hatchet:
        """A client with this worker's token. Hatchet's addresses are written in the token."""
        if theirs := [name for name in os.environ if name.upper().startswith("HATCHET_CLIENT_")]:
            raise ValueError(f"unset {', '.join(theirs)}: Hatchet's SDK would follow it past our settings")
        return Hatchet(
            config=ClientConfig(
                _env_file=None,  # each part of the SDK's settings reads the files by itself
                healthcheck=HealthcheckConfig(_env_file=None),
                otel=OpenTelemetryConfig(_env_file=None),
                tenacity=TenacityConfig(_env_file=None),
                token=self.hatchet_token_file.read_text().strip(),
                tls_config=ClientTLSConfig(_env_file=None, strategy="tls" if self.hatchet_tls else "none"),
                # The SDK would send every line a task logs to Hatchet, where any node's token can read it.
                disable_log_capture=True,
            )
        )
