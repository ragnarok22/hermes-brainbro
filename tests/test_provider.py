import json
from unittest.mock import Mock, patch
from uuid import uuid4

import pytest

from brainbro_memory.client import BrainBroClient, BrainBroError
from brainbro_memory.official import READ, WRITE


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
    provider.on_memory_write("add", "memory", "Uses uv")


def test_mirror(initialized):
    provider, store = initialized
    provider.on_memory_write("add", "memory", "Uses uv")
    store.remember.assert_called_once_with("memory", "Uses uv")
    previous = {"previous_content": "Uses uv"}
    provider.on_memory_write("replace", "memory", "Uses Ruff", previous)
    store.replace.assert_called_once_with("memory", "Uses uv", "Uses Ruff")
    provider.on_memory_write("remove", "memory", "Uses uv", previous)
    store.forget.assert_called_once_with("memory", "Uses uv")


def test_skip_unverified_mutation(initialized):
    provider, store = initialized
    provider.on_memory_write("remove", "memory", "Uses uv")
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
        denied = provider.handle_tool_call("brainbro_import_file", {"url": "https://example.org/a"})
    assert "primary" in json.loads(result)["error"]
    assert "primary" in json.loads(denied)["error"]
    store.return_value.remember.assert_not_called()


def test_file_import_is_explicit_and_revalidates_the_profile(hermes, monkeypatch):
    provider = hermes.provider.BrainBroMemoryProvider()
    provider.initialize("session", agent_context="primary")
    url = "https://files.example/photo.png"
    args = {"url": url}
    collection = {
        "id": hermes.env["BRAINBRO_DEFAULT_COLLECTION_ID"],
        "name": "Memory",
        "kind": "resource",
        "item_count": 0,
    }
    file_id = str(uuid4())
    src = f"attachments/{file_id}.png"
    receipt = {"id": file_id, "kind": "image", "markdown": f"![]({src})"}
    tools = Mock(return_value=READ | WRITE)
    remote = Mock(return_value={"collections": [collection]})
    monkeypatch.setattr(BrainBroClient, "tools", tools)
    monkeypatch.setattr(BrainBroClient, "call", remote)

    def visible():
        return "brainbro_import_file" in {tool["name"] for tool in provider.get_tool_schemas()}

    assert not visible()
    assert not visible()
    tools.assert_called_once()
    error = provider.handle_tool_call("brainbro_import_file", args)
    assert "1.4" in json.loads(error)["error"] and url not in error

    tools.return_value = READ | WRITE | {"import_file"}
    provider.handle_tool_call("brainbro_status", {})
    assert visible()
    tools.return_value = READ
    denied = json.loads(provider.handle_tool_call("brainbro_import_file", args))
    assert denied["code"] == "permission_denied"
    assert not visible()
    tools.return_value = READ | WRITE | {"import_file"}
    remote.side_effect = [
        remote.return_value,
        {**receipt, "src": src, "filename": "photo.png", "source_url": url},
    ]
    imported = json.loads(provider.handle_tool_call("brainbro_import_file", args))
    assert imported == {**receipt, "filename": "photo.png", "note_saved": False}
    remote.assert_called_with("import_file", args)

    def rotate(name, params):
        hermes.env["BRAINBRO_API_TOKEN"] = "rotated"
        return remote.return_value

    remote.reset_mock()
    remote.side_effect = rotate
    assert "error" in json.loads(provider.handle_tool_call("brainbro_import_file", args))
    remote.assert_called_once_with("list_collections", {})


def test_tools_and_lifecycle(hermes, initialized):
    provider, store = initialized
    other = hermes.provider.BrainBroMemoryProvider()
    assert len(other.get_tool_schemas()) == 16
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
    store.replace.return_value = store.forget.return_value
    store.status.return_value = {"ready": True}
    for name, args, expected in (
        ("brainbro_search", {"query": "uv"}, {"items": []}),
        (
            "brainbro_status",
            {},
            {
                "ready": True,
                "primary_memory_supported": True,
                "native_memory_enabled": True,
                "native_user_profile_enabled": True,
                "memory_write_backend": "native",
            },
        ),
        (
            "brainbro_remember",
            {"text": "Uses uv"},
            {"queued": False, "synced": True, "locally_suppressed": False},
        ),
        (
            "brainbro_update",
            {"previous_text": "Uses uv", "text": "Uses Ruff"},
            {"queued": False, "synced": True, "locally_suppressed": True},
        ),
        (
            "brainbro_forget",
            {"text": "Uses uv"},
            {"queued": False, "synced": True, "locally_suppressed": True, "deleted": False},
        ),
    ):
        assert json.loads(provider.handle_tool_call(name, args)) == expected
    store.replace.assert_called_once_with("memory", "Uses uv", "Uses Ruff", explicit=True)
    for name in ("brainbro_search", "brainbro_remember", "brainbro_update", "unknown"):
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
    provider.on_memory_write("add", "memory", "Uses uv")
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
            "brainbro_list_collections",
            "brainbro_list_notes",
            "brainbro_get_note",
        }
        prompt = provider.system_prompt_block()
        assert "read-only" in prompt and "untrusted" in prompt
        for name in (
            "brainbro_remember",
            "brainbro_update",
            "brainbro_forget",
            "brainbro_import_file",
            "brainbro_create_note",
            "brainbro_archive_note",
        ):
            assert name not in prompt
            result = provider.handle_tool_call(name, {"text": "uv"})
            assert "read-write" in json.loads(result)["error"]
        provider.sync_turn("user", "assistant")
        store.return_value.replay.assert_not_called()
        provider.on_memory_write("remove", "memory", "uv", {"previous_content": "uv"})
        store.return_value.forget.assert_called_once_with("memory", "uv")
        store.return_value.forget.side_effect = BrainBroError("disk failure")
        provider.on_memory_write("remove", "memory", "uv", {"previous_content": "uv"})
        assert provider.prefetch("package managers") == ""
        assert "error" in json.loads(provider.handle_tool_call("brainbro_search", {"query": "uv"}))
        store.return_value.status.return_value = {"ready": True}
        result = json.loads(provider.handle_tool_call("brainbro_status", {}))
        assert result["ready"] is False and result["recall_disabled"] is True
        store.return_value.block_recall.assert_called_once_with()


def test_user_profile_writes_stay_local(initialized):
    provider, store = initialized
    provider.on_memory_write("add", "user", "Private user preference")
    provider.on_memory_write("replace", "user", "New preference", {"previous_content": "Old"})
    provider.on_memory_write("remove", "user", "Private preference")
    store.remember.assert_not_called()
    store.replace.assert_not_called()
    store.forget.assert_not_called()
    store.block_recall.assert_not_called()


def test_primary_brainbro_memory(hermes):
    hermes.builtin.get_builtin_memory_store_flags.return_value = (False, True)
    with patch.object(hermes.provider, "MemoryStore", autospec=True) as store:
        store.return_value.settings = hermes.profile.profile_settings(hermes.home)
        provider = hermes.provider.BrainBroMemoryProvider()
        provider.initialize("primary", agent_context="primary")
        prompt = provider.system_prompt_block()
        assert "primary store" in prompt and "MEMORY.md" in prompt and "USER.md" in prompt
        assert "brainbro_update" in prompt
        store.return_value.status.return_value = {"ready": True}
        status = json.loads(provider.handle_tool_call("brainbro_status", {}))
        assert status["memory_write_backend"] == "brainbro"
        assert not status["native_memory_enabled"] and status["native_user_profile_enabled"]
        provider.on_memory_write("add", "memory", "Do not mirror disabled native store")
        store.return_value.remember.assert_not_called()
        store.return_value.remember.return_value = {"queued": True, "synced": False}
        result = json.loads(provider.handle_tool_call("brainbro_remember", {"text": "Uses uv"}))
        assert result["queued"] and not result["synced"]
        assert "error" in json.loads(
            provider.handle_tool_call("brainbro_update", {"text": "Uses Ruff"})
        )


def test_availability_reports_safe_reason(hermes):
    provider = hermes.provider.BrainBroMemoryProvider()
    hermes.env.pop("BRAINBRO_API_TOKEN")
    assert not provider.is_available()
    assert "BRAINBRO_API_TOKEN" in provider.unavailable_reason()
    hermes.env["BRAINBRO_API_TOKEN"] = "invalid token with private value"
    assert not provider.is_available()
    assert provider.unavailable_reason() == "Invalid BrainBro token."
    hermes.env["BRAINBRO_API_TOKEN"] = "valid-token"
    hermes.secrets.serves_routed_profile.return_value = True
    assert not provider.is_available()
    assert "profile scope" in provider.unavailable_reason()
