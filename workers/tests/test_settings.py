import base64
import json
from pathlib import Path

import pytest
from projectq_workers.cpu import CpuSettings
from projectq_workers.light import LightSettings
from projectq_workers.settings import Settings
from pydantic import ValidationError


def test_everything_missing_is_named_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("NODE_NAME", "HATCHET_TOKEN_FILE", "HATCHET_TLS", "LISTEN_INTERNAL"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(ValidationError) as refused:
        Settings()
    assert {e["loc"][0] for e in refused.value.errors()} == {"node_name", "hatchet_token_file", "listen_internal"}


def test_settings_come_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NODE_NAME", "cpu-1")
    monkeypatch.setenv("HATCHET_TOKEN_FILE", "/run/secrets/token")
    monkeypatch.setenv("HATCHET_TLS", "")  # empty is not set
    monkeypatch.setenv("LISTEN_INTERNAL", "127.0.0.1:9000")
    s = Settings()
    assert (s.listen_internal, s.build, s.traces_endpoint) == ("127.0.0.1:9000", "unknown", None)
    assert (s.node_name, s.hatchet_token_file, s.hatchet_tls) == ("cpu-1", Path("/run/secrets/token"), True)


@pytest.mark.parametrize(("tls", "strategy"), [(True, "tls"), (False, "none")])
def test_the_hatchet_client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, tls: bool, strategy: str) -> None:
    claims = {
        "sub": "707d0855-80ab-4e1f-a156-f1c4546cbf52",
        "server_url": "http://127.0.0.1:1",
        "grpc_broadcast_address": "127.0.0.1:2",
        "exp": 4102444800,
    }
    monkeypatch.chdir(tmp_path)
    stray = [
        "HATCHET_CLIENT_HOST_PORT=elsewhere:1",
        "HATCHET_CLIENT_TLS_ROOT_CA_FILE=/tmp/theirs.pem",
        "HATCHET_CLIENT_TLS_SERVER_NAME=elsewhere",
        "HATCHET_CLIENT_TENACITY_MAX_ATTEMPTS=1",
        "HATCHET_CLIENT_WORKER_HEALTHCHECK_ENABLED=true",
        "HATCHET_CLIENT_OPENTELEMETRY_INCLUDE_TASK_NAME_IN_SPAN_NAME=true",
    ]
    (tmp_path / ".env").write_text("\n".join(stray))
    token = tmp_path / "token"
    token.write_text(
        "eyJhbGciOiJFUzI1NiJ9." + base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=") + ".c2ln\n"
    )
    settings = Settings(node_name="cpu-1", hatchet_token_file=token, hatchet_tls=tls, listen_internal="127.0.0.1:0")
    config = settings.hatchet().config
    assert (config.host_port, config.tls_config.strategy) == ("127.0.0.1:2", strategy)
    assert config.disable_log_capture
    assert "theirs" not in repr(config) and "elsewhere" not in repr(config)
    assert not config.otel.include_task_name_in_span_name
    assert not config.healthcheck.enabled and config.tenacity.max_attempts != 1


@pytest.mark.parametrize(
    "name", ["HATCHET_CLIENT_HOST_PORT", "hatchet_client_host_port", "OTEL_EXPORTER_OTLP_ENDPOINT"]
)
def test_variables_a_library_would_follow_are_refused(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.setenv(name, "elsewhere:1")
    with pytest.raises(ValidationError, match=name):
        Settings(node_name="cpu-1", hatchet_token_file=Path("x"), listen_internal="127.0.0.1:0")


@pytest.mark.parametrize("address", [":9000", "localhost", "[::1]:9000", "127.0.0.1:x"])
def test_an_address_needs_a_host_and_a_port(address: str) -> None:
    with pytest.raises(ValidationError, match="listen_internal"):
        Settings(node_name="cpu-1", hatchet_token_file=Path("x"), listen_internal=address)


def test_the_receiver_of_traces_is_a_whole_address() -> None:
    with pytest.raises(ValidationError, match="traces_endpoint"):
        Settings(
            node_name="cpu-1",
            hatchet_token_file=Path("x"),
            listen_internal="127.0.0.1:0",
            traces_endpoint="127.0.0.1:4318",
        )


@pytest.mark.parametrize("settings", [CpuSettings, LightSettings])
def test_a_worker_says_which_commit_it_is(monkeypatch: pytest.MonkeyPatch, settings: type[Settings]) -> None:
    """Every Attempt names it (R12): an unknown one is refused at the start."""
    monkeypatch.delenv("BUILD", raising=False)
    with pytest.raises(ValidationError) as refused:
        settings()
    assert "build" in {e["loc"][0] for e in refused.value.errors()}
