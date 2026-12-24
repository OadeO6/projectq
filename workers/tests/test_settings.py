from pathlib import Path

import pytest
from projectq_workers.settings import Settings
from pydantic import ValidationError


def test_everything_missing_is_named_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("NODE_NAME", "HATCHET_TOKEN_FILE", "HATCHET_TLS"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(ValidationError) as refused:
        Settings()
    assert {e["loc"][0] for e in refused.value.errors()} == {"node_name", "hatchet_token_file"}


def test_settings_come_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NODE_NAME", "cpu-1")
    monkeypatch.setenv("HATCHET_TOKEN_FILE", "/run/secrets/token")
    s = Settings()
    assert (s.node_name, s.hatchet_token_file, s.hatchet_tls) == ("cpu-1", Path("/run/secrets/token"), True)
