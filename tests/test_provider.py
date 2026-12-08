import json
from unittest.mock import Mock, patch

import pytest

from brainbro_memory.client import BrainBroError


@pytest.fixture
def initialized(hermes):
    with patch.object(hermes.provider, "MemoryStore", autospec=True) as store:
        store.return_value.settings = hermes.profile.profile_settings(hermes.home)
        store.return_value.replay.return_value = False
        provider = hermes.provider.BrainBroMemoryProvider()
        provider.initialize("session", agent_context="primary")
        yield provider, store.return_value


def test_recall_and_reset(initialized):
    provider, store = initialized
    store.search.return_value = [{"title": "uv", "body": "Use uv"}]
    assert "Use uv" in provider.prefetch("package managers")
    assert provider.recall_status().count == 1
    assert provider.prefetch("hi") == ""
    assert provider.recall_status() is None
    store.search.return_value = []
    assert provider.prefetch("package managers") == ""


def test_outage(initialized):
    provider, store = initialized
    store.search.side_effect = BrainBroError("private detail")
    assert provider.prefetch("package managers") == ""
    assert provider.recall_status() is None
    result = provider.handle_tool_call("brainbro_search", {"query": "packages"})
    assert "failed" in json.loads(result)["error"]
    assert "private detail" not in result
    store.remember.side_effect = BrainBroError("unavailable")
    provider.on_memory_write("add", "user", "Uses uv")


def test_mirror(initialized):
    provider, store = initialized
    provider.on_memory_write("add", "user", "Uses uv")
    store.remember.assert_called_once_with("user", "Uses uv")
    previous = {"previous_content": "Uses uv"}
    provider.on_memory_write("replace", "user", "Uses Ruff", previous)
    store.replace.assert_called_once_with("user", "Uses uv", "Uses Ruff")
    provider.on_memory_write("remove", "user", "Uses uv", previous)
    store.forget.assert_called_once_with("user", "Uses uv")


def test_skip_unverified_mutation(initialized):
    provider, store = initialized
    provider.on_memory_write("remove", "user", "Uses uv")
    provider.on_memory_write("add", "unknown", "Uses uv")
    store.forget.assert_not_called()
    store.remember.assert_not_called()
    store.block_recall.assert_called_once_with()


def test_non_primary_cannot_write(hermes):
    with patch.object(hermes.provider, "MemoryStore", autospec=True) as store:
        store.return_value.settings = hermes.profile.profile_settings(hermes.home)
        provider = hermes.provider.BrainBroMemoryProvider()
        provider.initialize("child", agent_context="delegate")
        assert {tool["name"] for tool in provider.get_tool_schemas()} == {
            "brainbro_status",
            "brainbro_search",
        }
        prompt = provider.system_prompt_block()
        assert "read-only" in prompt
        assert "brainbro_remember" not in prompt
        result = provider.handle_tool_call("brainbro_remember", {"text": "Uses uv"})
    assert "primary" in json.loads(result)["error"]
    store.return_value.remember.assert_not_called()


def test_tools_and_lifecycle(hermes, initialized):
    provider, store = initialized
    other = hermes.provider.BrainBroMemoryProvider()
    assert len(other.get_tool_schemas()) == 4
    assert next(entry for entry in other.get_config_schema() if entry["key"] == "api_token")[
        "secret"
    ]
    prompt = provider.system_prompt_block()
    assert "untrusted" in prompt
    assert "brainbro_remember" in prompt
    assert "brainbro_forget" in prompt
    assert provider.is_available()
    store.search.return_value = []
    store.remember.return_value = {"queued": False, "synced": True, "locally_suppressed": False}
    store.forget.return_value = {"queued": False, "synced": True, "locally_suppressed": True}
    store.status.return_value = {"ready": True}
    for name, args, expected in (
        ("brainbro_search", {"query": "uv"}, {"items": []}),
        ("brainbro_status", {}, {"ready": True}),
        (
            "brainbro_remember",
            {"text": "Uses uv"},
            {"queued": False, "synced": True, "locally_suppressed": False},
        ),
        (
            "brainbro_forget",
            {"text": "Uses uv"},
            {"queued": False, "synced": True, "locally_suppressed": True, "deleted": False},
        ),
    ):
        assert json.loads(provider.handle_tool_call(name, args)) == expected
    for name in ("brainbro_search", "brainbro_remember", "unknown"):
        assert "error" in json.loads(provider.handle_tool_call(name, {}))
    assert "error" in json.loads(other.handle_tool_call("brainbro_search", {"query": "uv"}))
    provider.sync_turn("user", "assistant")
    store.replay.assert_called_once_with()
    hermes.env["BRAINBRO_API_TOKEN"] = "rotated-token"
    store.search.reset_mock()
    assert provider.prefetch("packages") == ""
    store.search.assert_not_called()
    assert provider.get_tool_schemas() == []
    assert provider.system_prompt_block() == ""
    assert provider.is_available()
    provider.shutdown()
    assert provider.prefetch("Uses uv") == ""
    assert provider.get_tool_schemas() == []
    hermes.env.pop("BRAINBRO_API_TOKEN")
    assert not provider.is_available()
    assert ".env" in provider.unavailable_reason()


def test_initialized_provider_refuses_a_different_caller(hermes, initialized):
    provider, store = initialized
    other = hermes.home / "beta"
    other.mkdir()
    hermes.constants.get_hermes_home.return_value = str(other)
    assert provider.prefetch("packages") == ""
    assert provider.recall_status() is None
    assert "error" in json.loads(provider.handle_tool_call("brainbro_search", {"query": "uv"}))
    provider.on_memory_write("add", "user", "Uses uv")
    store.search.assert_not_called()
    store.remember.assert_not_called()
    with pytest.raises(hermes.profile.ProfileError, match="another Hermes profile"):
        provider.initialize("beta")


def test_sync_turn_replays_a_bounded_batch(initialized):
    provider, store = initialized
    store.replay.side_effect = [True, True, False]
    provider.sync_turn("user", "assistant")
    assert store.replay.call_count == 3

    store.replay.reset_mock(side_effect=True)
    store.replay.return_value = True
    provider.sync_turn("user", "assistant")
    assert store.replay.call_count == 5


def test_sync_turn_stops_if_profile_settings_change(hermes, initialized):
    provider, store = initialized

    def rotate_token():
        hermes.env["BRAINBRO_API_TOKEN"] = "rotated-token"
        return True

    store.replay.side_effect = rotate_token
    provider.sync_turn("user", "assistant")
    store.replay.assert_called_once_with()


def test_desktop_scope_and_errors(hermes):
    with patch.object(hermes.desktop, "MemoryStore") as store:
        store.return_value.settings = hermes.profile.profile_settings(hermes.home)
        search = hermes.desktop.search_rpc
        for invalid in (
            {},
            {"query": "   ", "profile": "alpha"},
            {"query": "uv", "profile": "beta"},
        ):
            assert not search(invalid)["success"]
        store.assert_not_called()

        request = {"query": "packages", "profile": "alpha"}
        store.return_value.search = Mock(return_value=[])
        assert search(request) == {"success": True, "items": []}
        store.return_value.search.assert_called_once_with("packages")
        store.return_value.search.side_effect = BrainBroError("private detail")
        assert "private detail" not in search(request)["error"]
        hermes.env.pop("BRAINBRO_API_TOKEN")
        assert ".env" in search(request)["error"]


def test_readonly_and_failed_local_mutation(hermes):
    hermes.env["BRAINBRO_MODE"] = "recall-only"
    with patch.object(hermes.provider, "MemoryStore", autospec=True) as store:
        store.return_value.settings = hermes.profile.profile_settings(hermes.home)
        provider = hermes.provider.BrainBroMemoryProvider()
        provider.initialize("session", agent_context="primary")
        assert {tool["name"] for tool in provider.get_tool_schemas()} == {
            "brainbro_status",
            "brainbro_search",
        }
        prompt = provider.system_prompt_block()
        assert "read-only" in prompt and "untrusted" in prompt
        for name in ("brainbro_remember", "brainbro_forget"):
            assert name not in prompt
            result = provider.handle_tool_call(name, {"text": "uv"})
            assert "read-write" in json.loads(result)["error"]
        provider.sync_turn("user", "assistant")
        store.return_value.replay.assert_not_called()
        provider.on_memory_write("remove", "user", "uv", {"previous_content": "uv"})
        store.return_value.forget.assert_called_once_with("user", "uv")
        store.return_value.forget.side_effect = BrainBroError("disk failure")
        provider.on_memory_write("remove", "user", "uv", {"previous_content": "uv"})
        assert provider.prefetch("package managers") == ""
        assert "error" in json.loads(provider.handle_tool_call("brainbro_search", {"query": "uv"}))
        store.return_value.status.return_value = {"ready": True}
        result = json.loads(provider.handle_tool_call("brainbro_status", {}))
        assert result["ready"] is False and result["recall_disabled"] is True
        store.return_value.block_recall.assert_called_once_with()
