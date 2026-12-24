"""A worker's settings: environment variables, read once at start into one typed object (docs/code-structure.md,
Conventions). Secrets are files, and the settings name them.

Nothing else of ours reads the environment. Hatchet's SDK does: HATCHET_CLIENT_* variables would override what is set
here, so a worker is started without any.
"""

from pathlib import Path

from hatchet_sdk import ClientConfig, Hatchet
from hatchet_sdk.config import ClientTLSConfig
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
        return Hatchet(
            config=ClientConfig(
                token=self.hatchet_token_file.read_text().strip(),
                tls_config=ClientTLSConfig(strategy="tls" if self.hatchet_tls else "none"),
                # The SDK would send every line a task logs to Hatchet, where any node's token can read it.
                disable_log_capture=True,
            )
        )
