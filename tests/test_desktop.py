from types import SimpleNamespace
from unittest.mock import ANY, Mock, call
from uuid import uuid4

import pytest

from brainbro_memory import register
from brainbro_memory.client import BrainBroClient, BrainBroError, ErrorCode
from brainbro_memory.store import MemoryStore


@pytest.fixture
def desktop_rpc(hermes):
    handlers = {}
    register(SimpleNamespace(register_memory_provider=Mock(), register_rpc=handlers.__setitem__))

    def dispatch(method, **params):
        return handlers[f"desktop.{method}"]({"profile": "alpha", **params})

    return dispatch


@pytest.fixture
def remote(hermes, monkeypatch):
    remote = Mock(
        return_value={
            "contract": 1,
            "collection_id": hermes.env["BRAINBRO_COLLECTION_ID"],
            "writable": True,
        }
    )
    monkeypatch.setattr(BrainBroClient, "call", remote)
    return remote


@pytest.fixture
def queued_store(hermes):
    settings = hermes.profile.profile_settings(hermes.home)
    store = MemoryStore(BrainBroClient(settings), hermes.home, primary=True)
    store.remember("memory", "First queued note")
    return store


def test_status_and_empty_queue(desktop_rpc, remote):
    sync = desktop_rpc("sync_status")["sync"]
    assert sync["local_queue_available"] and sync["pending"] == 0
    assert desktop_rpc("retry_sync", confirm=True) == {
        "success": True,
        "applied": False,
        "sync": sync,
    }
    remote.assert_not_called()

    status = desktop_rpc("status")["status"]
    assert status["connected"] and status["server_writable"]
    assert "collection_id" not in status
    remote.assert_called_once_with(
        "memory_status", {"collection_id": remote.return_value["collection_id"]}
    )


def test_retry_applies_only_the_head_of_the_queue(desktop_rpc, remote, queued_store):
    queued_store.remember("memory", "Second queued note")
    remote.side_effect = [remote.return_value, {"applied": True, "id": str(uuid4())}]

    result = desktop_rpc("retry_sync", confirm=True)
    assert result["success"] and result["applied"]
    assert result["sync"]["pending"] == 1
    collection = {"collection_id": queued_store.settings.collection_id}
    assert remote.call_args_list == [
        call("memory_status", collection),
        call(
            "memory_apply",
            {
                **collection,
                "operation_id": ANY,
                "action": "add",
                "target": "memory",
                "text": "First queued note",
            },
        ),
    ]


def test_retry_checks_confirmation_profile_and_mode(hermes, desktop_rpc, remote, queued_store):
    assert desktop_rpc("retry_sync", confirm=1)["code"] == "confirmation_required"
    assert desktop_rpc("retry_sync", confirm=True, profile="")["code"] == "invalid_arguments"
    assert desktop_rpc("retry_sync", confirm=True, profile="beta")["code"] == "profile_scope"
    hermes.env["BRAINBRO_MODE"] = "recall-only"
    assert desktop_rpc("retry_sync", confirm=True)["code"] == "recall_only"
    remote.assert_not_called()
    assert queued_store.sync_status()["pending"] == 1


def test_retry_preserves_queue_without_verified_write_access(desktop_rpc, remote, queued_store):
    remote.side_effect = BrainBroError("offline", code=ErrorCode.CONNECTION_FAILED)
    assert desktop_rpc("retry_sync", confirm=True)["code"] == "connection_unverified"

    remote.side_effect = None
    remote.return_value["writable"] = False
    assert desktop_rpc("retry_sync", confirm=True)["code"] == "read_only_token"
    status_request = call("memory_status", {"collection_id": queued_store.settings.collection_id})
    assert remote.call_args_list == [status_request, status_request]
    assert queued_store.sync_status()["pending"] == 1


def test_retry_stops_if_profile_settings_change(hermes, desktop_rpc, remote, queued_store):
    def rotate_token(name, args):
        hermes.env["BRAINBRO_API_TOKEN"] = "rotated-token"
        return remote.return_value

    remote.side_effect = rotate_token
    assert desktop_rpc("retry_sync", confirm=True)["code"] == "configuration_changed"
    remote.assert_called_once_with(
        "memory_status", {"collection_id": queued_store.settings.collection_id}
    )
    assert queued_store.sync_status()["pending"] == 1


def test_desktop_reports_unavailable_queue(hermes, desktop_rpc, remote):
    (hermes.home / "brainbro-memory").touch()
    for method in ("status", "sync_status", "retry_sync"):
        result = desktop_rpc(method, confirm=True)
        assert not result["success"] and result["code"] == "local_state_unavailable"
    remote.assert_not_called()


def test_optional_browsing_rpc_validates_scope_and_preserves_tombstones(
    hermes, desktop_rpc, remote, queued_store
):
    note_id = str(uuid4())
    remote.return_value["features"] = ["browse", "detail", "stats"]
    note = {"id": note_id, "title": "A note", "body": "Full content"}
    original = remote.return_value

    def respond(name, args):
        assert args["collection_id"] == queued_store.settings.collection_id
        if name == "memory_status":
            return original
        if name == "memory_list":
            return {"items": [note], "next_offset": None}
        if name == "memory_detail":
            return {**note, "truncated": False}
        if name == "memory_stats":
            return {"organized_notes": 1}
        raise AssertionError(name)

    remote.side_effect = respond
    assert desktop_rpc("list", profile="beta")["code"] == "profile_scope"
    assert desktop_rpc("list", offset=-1)["code"] == "invalid_arguments"
    assert desktop_rpc("detail", id="bad")["code"] == "invalid_arguments"
    remote.assert_not_called()
    result = desktop_rpc("list", limit=2)
    assert result["success"] and result["next_offset"] is None
    assert result["items"][0]["id"] == note_id
    detail = desktop_rpc("detail", id=note_id)
    assert detail["body"] == "Full content" and not detail["truncated"]
    assert detail["url"] == f"https://alpha.example.invalid/notes/{note_id}"
    assert desktop_rpc("stats")["remote_organized_notes"] == 1
    original["features"] = []
    assert desktop_rpc("list")["code"] == "unsupported_feature"

    queued_store.block_recall()
    before = remote.call_count
    for method, params in (
        ("search", {"query": "note"}),
        ("list", {}),
        ("detail", {"id": note_id}),
        ("stats", {}),
    ):
        assert desktop_rpc(method, **params)["code"] == "recall_blocked"
    assert remote.call_count == before
    assert desktop_rpc("sync_status")["sync"]["recall_blocked"]
    assert desktop_rpc("queue_page")["items"][0]["action"] == "add"
    assert "First queued note" not in str(desktop_rpc("queue_page"))


def test_browsing_discards_changed_config(hermes, desktop_rpc, remote):
    status = {**remote.return_value, "features": ["browse"]}

    def rotate(name, args):
        if name == "memory_status":
            return status
        hermes.env["BRAINBRO_API_TOKEN"] = "changed"
        return {"items": [], "next_offset": None}

    remote.side_effect = rotate
    assert desktop_rpc("list")["code"] == "configuration_changed"
