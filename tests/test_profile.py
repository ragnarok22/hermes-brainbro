import codecs
import sys
from contextlib import nullcontext
from io import StringIO
from stat import S_IMODE
from types import ModuleType
from unittest.mock import Mock

import pytest
from dotenv import dotenv_values

from brainbro_memory.client import BrainBroError, ErrorCode

NATIVE_VALUES = {
    "mcp_url": "https://brainbro.example/api/mcp",
    "api_token": 'token-with-#-and-\\\\"',
    "default_collection_id": "00000000-0000-0000-0000-000000000001",
}


@pytest.fixture
def native(hermes, monkeypatch):
    def load_env_file(path):
        try:
            raw = path.read_bytes().removeprefix(codecs.BOM_UTF8)
        except FileNotFoundError:
            return {}
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = raw.decode("latin-1")
        return {
            key: value
            for key, value in dotenv_values(stream=StringIO(text), interpolate=False).items()
            if value is not None
        }

    hermes.secrets.load_env_file.side_effect = load_env_file
    hermes.secrets.build_profile_secret_scope.side_effect = lambda home, **_: load_env_file(
        home / ".env"
    )
    config = ModuleType("hermes_cli.config")
    config.__dict__.update(
        _env_write_lock=nullcontext,
        invalidate_env_cache=Mock(),
        normalize_env_value_for_write=lambda key, value: value.replace("\n", ""),
        require_env_writable=Mock(),
    )
    monkeypatch.setitem(sys.modules, "hermes_cli", ModuleType("hermes_cli"))
    monkeypatch.setitem(sys.modules, "hermes_cli.config", config)
    return hermes, config


def test_profile_identity_and_routed_scope(hermes):
    assert hermes.profile.active_profile_home() == hermes.home.resolve()
    hermes.secrets.serves_routed_profile.return_value = True
    with pytest.raises(hermes.profile.ProfileError, match="No active"):
        hermes.profile.active_profile_home()
    hermes.constants.get_hermes_home_override.return_value = str(hermes.home)
    assert hermes.profile.active_profile_home() == hermes.home.resolve()
    other = hermes.home / "beta"
    other.mkdir()
    hermes.secrets.current_secret_scope_home.return_value = str(other)
    with pytest.raises(hermes.profile.ProfileError, match="mismatch"):
        hermes.profile.active_profile_home()
    hermes.constants.get_hermes_home.return_value = str(other / "missing")
    with pytest.raises(hermes.profile.ProfileError, match="Cannot resolve"):
        hermes.profile.active_profile_home()


def test_reject_shared_settings(hermes):
    assert hermes.profile.profile_settings(hermes.home).token == "fake-token"
    hermes.secrets.build_profile_secret_scope.side_effect = [
        {**hermes.env, "BRAINBRO_API_TOKEN": "managed-token"},
    ]
    with pytest.raises(ValueError, match="Shared or overridden"):
        hermes.profile.profile_settings(hermes.home)
    hermes.env["BRAINBRO_API_TOKEN"] = "${SHARED}"
    hermes.secrets.build_profile_secret_scope.side_effect = lambda *args, **kwargs: dict(hermes.env)
    with pytest.raises(ValueError, match="Shared or overridden"):
        hermes.profile.profile_settings(hermes.home)
    (hermes.home / ".env").symlink_to(hermes.home / "shared")
    with pytest.raises(hermes.profile.ProfileError, match="profile's own"):
        hermes.profile.profile_settings(hermes.home)


def test_native_first_save_and_partial_update(native):
    hermes, config = native
    from brainbro_memory import BrainBroMemoryProvider

    provider = BrainBroMemoryProvider()
    path = hermes.home / ".env"
    home = str(hermes.home)
    assert provider.read_config_fields(home) == {"values": {}}
    provider.write_config_fields({**NATIVE_VALUES, "timeout": 0.5, "recall_limit": 6}, home)
    assert S_IMODE(path.stat().st_mode) == 0o600
    assert provider.read_config_fields(home)["values"] == {
        **NATIVE_VALUES,
        "api_token": True,
        "timeout": "0.5",
        "recall_limit": "6",
    }
    provider.write_config_fields({"api_token": "", "recall_limit": None}, home)
    settings = hermes.profile.profile_settings(hermes.home)
    assert settings.token == NATIVE_VALUES["api_token"]
    assert (settings.limit, settings.timeout) == (5, 0.5)
    config.require_env_writable.assert_called_with("BRAINBRO_RECALL_LIMIT", "remove")
    assert config.invalidate_env_cache.call_count == 2
    before = path.read_bytes()
    provider.write_config_fields({"api_token": ""}, home)
    assert path.read_bytes() == before


def test_native_update_preserves_legacy_env(native):
    hermes, _ = native
    provider = hermes.provider.BrainBroMemoryProvider()
    path = hermes.home / ".env"
    home = str(hermes.home)
    unrelated = (
        b"\xef\xbb\xbf# Caf\xe9\r\n"
        b"OTHER='first\r\n"
        b"BRAINBRO_RECALL_LIMIT=part of another value\r\n"
        b"last'\r\n"
    )
    path.write_bytes(unrelated + b"export BRAINBRO_RECALL_LIMIT=7\r\n'BRAINBRO_RECALL_LIMIT'=8")
    provider.write_config_fields({**NATIVE_VALUES, "recall_limit": 9}, home)
    updated = path.read_bytes()
    assert updated.startswith(unrelated)
    assert updated.count(b"BRAINBRO_RECALL_LIMIT=") == 2  # One inside OTHER, one assignment.
    assert "'BRAINBRO_RECALL_LIMIT'=" not in updated.decode("latin-1")
    assert hermes.profile.profile_settings(hermes.home).limit == 9

    with pytest.raises(ValueError, match="UTF-8"):
        provider.write_config_fields(
            {"mcp_url": "https://brainbro.example/mémoires/雪", "api_token": "new-token"}, home
        )
    assert path.read_bytes() == updated


@pytest.mark.parametrize(
    ("changes", "error"),
    [
        ({"mcp_url": "https://brainbro.example:invalid/api/mcp"}, "endpoint"),
        ({"mcp_url": "https://brainbro.example/api/\nmcp"}, "single-line"),
        ({"default_collection_id": "not-a-uuid"}, "collection UUID"),
        ({"timeout": "invalid"}, "Timeout"),
        ({"recall_limit": 11}, "recall limit"),
        ({"api_token": "${SHARED_TOKEN}"}, "literal"),
    ],
)
def test_native_invalid_save_preserves_existing_config(native, changes, error):
    hermes, config = native
    home = str(hermes.home)
    path = hermes.home / ".env"
    provider = hermes.provider.BrainBroMemoryProvider()
    provider.write_config_fields(NATIVE_VALUES, home)
    original = path.read_bytes()
    with pytest.raises(ValueError, match=error):
        provider.write_config_fields({"mode": "read-write", **changes}, home)
    assert path.read_bytes() == original
    config.invalidate_env_cache.assert_called_once_with()


def test_native_checks_routed_home_and_writes_only_local_env(native):
    hermes, config = native
    provider = hermes.provider.BrainBroMemoryProvider()
    home = str(hermes.home)
    other = hermes.home / "other"
    other.mkdir()
    hermes.secrets.serves_routed_profile.return_value = True
    hermes.secrets.current_secret_scope_home.return_value = home
    with pytest.raises(ValueError, match="mismatch"):
        provider.write_config_fields(NATIVE_VALUES, str(other))
    assert not (hermes.home / ".env").exists()
    assert not (other / ".env").exists()

    provider.write_config_fields(NATIVE_VALUES, home)  # The stamped launch profile has no override.
    path = hermes.home / ".env"
    shared = other / ".env"
    path.rename(shared)
    path.symlink_to(shared)
    before = shared.read_bytes()
    with pytest.raises(ValueError, match="profile's own"):
        provider.write_config_fields({"mode": "read-write"}, home)
    assert shared.read_bytes() == before
    config.invalidate_env_cache.assert_called_once_with()


def test_native_failed_replace_leaves_no_staged_secrets(native, monkeypatch):
    hermes, config = native
    home = str(hermes.home)
    provider = hermes.provider.BrainBroMemoryProvider()
    provider.write_config_fields(NATIVE_VALUES, home)
    path = hermes.home / ".env"
    before = path.read_bytes()
    replace = Mock(side_effect=OSError("rename failed"))
    monkeypatch.setattr(hermes.profile.os, "replace", replace)
    with pytest.raises(OSError, match="rename failed"):
        provider.write_config_fields({"api_token": "replacement"}, home)
    assert path.read_bytes() == before
    assert list(hermes.home.glob(".env_*")) == []
    config.invalidate_env_cache.assert_called_once_with()


def test_endpoint_change_requires_new_token_and_private_env(native):
    hermes, _ = native
    provider = hermes.provider.BrainBroMemoryProvider()
    home = str(hermes.home)
    path = hermes.home / ".env"
    provider.write_config_fields(NATIVE_VALUES, home)
    original = path.read_bytes()
    for token in ("", NATIVE_VALUES["api_token"]):
        with pytest.raises(ValueError, match="new API token"):
            provider.write_config_fields(
                {"mcp_url": "https://other.invalid/api/mcp", "api_token": token}, home
            )
        assert path.read_bytes() == original
    path.chmod(0o644)
    provider.write_config_fields(
        {"mcp_url": "https://other.invalid/api/mcp", "api_token": "new-token"}, home
    )
    settings = hermes.profile.profile_settings(hermes.home)
    assert settings.url == "https://other.invalid/api/mcp" and settings.token == "new-token"
    assert S_IMODE(path.stat().st_mode) == 0o600


def test_default_collection_discovered_and_saved_once(native, monkeypatch):
    hermes, config = native
    profile = hermes.profile
    home = str(hermes.home)
    values = {key: value for key, value in NATIVE_VALUES.items() if key != "default_collection_id"}
    profile.write_profile_config(values, home)
    assert not profile.profile_settings(hermes.home).collection_id
    selected = NATIVE_VALUES["default_collection_id"]
    discover = Mock(return_value=selected)
    monkeypatch.setattr(profile.OfficialAPI, "discover_default", discover)
    assert profile.resolve_profile_settings(hermes.home).collection_id == selected
    assert profile.read_profile_config(home)["values"]["default_collection_id"] == selected
    assert S_IMODE((hermes.home / ".env").stat().st_mode) == 0o600
    profile.write_profile_config({"default_collection_id": ""}, home)
    assert profile.resolve_profile_settings(hermes.home).collection_id == selected
    discover.assert_called_once_with()
    assert config.invalidate_env_cache.call_count == 2


def test_failed_discovery_does_not_save_or_select_another_collection(native, monkeypatch):
    hermes, _ = native
    profile = hermes.profile
    values = {key: value for key, value in NATIVE_VALUES.items() if key != "default_collection_id"}
    profile.write_profile_config(values, str(hermes.home))
    path = hermes.home / ".env"
    before = path.read_bytes()
    discover = Mock(side_effect=BrainBroError("offline", code=ErrorCode.CONNECTION_FAILED))
    monkeypatch.setattr(profile.OfficialAPI, "discover_default", discover)
    with pytest.raises(BrainBroError):
        profile.resolve_profile_settings(hermes.home)
    assert path.read_bytes() == before
    discover.side_effect = None
    discover.return_value = NATIVE_VALUES["default_collection_id"]
    directory = hermes.home / "brainbro-memory"
    directory.mkdir()
    (directory / "unreconciled.guard").touch()
    with pytest.raises(BrainBroError) as error:
        profile.resolve_profile_settings(hermes.home)
    assert error.value.code == ErrorCode.RECONCILIATION_REQUIRED
    assert path.read_bytes() == before
