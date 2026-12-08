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
