"""Copied into BrainBro's Django test tree by CI; exercises real loopback HTTP."""

from dataclasses import replace
from io import StringIO

import pytest
from apps.accounts.models import ApiToken
from apps.items.models import Collection, Item, MemoryOperation
from django.core.management import call_command

from brainbro_memory.client import BrainBroClient, BrainBroError
from brainbro_memory.config import Settings
from brainbro_memory.store import MemoryStore


def credential(user, collection, *, write=False):
    output = StringIO()
    call_command(
        "issue_memory_token",
        user.username,
        str(collection.id),
        write=write,
        stdout=output,
    )
    return output.getvalue().strip()


@pytest.mark.django_db(transaction=True)
def test_real_http_contract(live_server, user, tmp_path):
    collection = Collection.objects.create(owner=user, name="Hermes integration")
    other = Collection.objects.create(owner=user, name="Unrelated")
    token = credential(user, collection, write=True)
    settings = Settings(
        url=live_server.url + "/api/mcp",
        token=token,
        collection_id=str(collection.id),
        mode="read-write",
        timeout=5,
    )
    client = BrainBroClient(settings)
    store = MemoryStore(client, tmp_path, primary=True)
    status = store.status()
    assert status["ready"] and status["authenticated"] and status["collection_verified"], status
    assert status["collection_id"] == str(collection.id)
    assert status["reachable"] and status["latency_ms"] >= 0
    original = client.call

    def lost_response(name, arguments):
        result = original(name, arguments)
        if name == "memory_apply":
            raise BrainBroError("synthetic lost acknowledgement")
        return result

    client.call = lost_response
    assert store.remember("memory", "Synthetic distinctive fact", explicit=True)["queued"]
    assert MemoryOperation.objects.filter(collection=collection).count() == 1
    assert Item.objects.filter(collections=collection).count() == 1

    restored = MemoryStore(BrainBroClient(settings), tmp_path, primary=True)
    assert restored.status()["last_sync_error"] == "request_failed"
    restored.replay()
    status = restored.status()
    assert status["pending"] == 0 and status["last_sync_error"] is None
    assert MemoryOperation.objects.filter(collection=collection).count() == 1
    assert Item.objects.filter(collections=collection).count() == 1
    assert restored.search("distinctive")[0]["body"].startswith("Synthetic distinctive fact")

    assert restored.remember("memory", "Synthetic distinctive fact", explicit=True)["synced"]
    assert MemoryOperation.objects.filter(collection=collection).count() == 2
    assert Item.objects.filter(collections=collection).count() == 1

    restored.replace("memory", "Synthetic distinctive fact", "Synthetic replacement fact")
    assert all("distinctive" not in item["body"] for item in restored.search("distinctive"))
    restored.replay()
    replacement = restored.search("replacement")[0]
    assert replacement["body"].startswith("Synthetic replacement fact")
    page = restored.browse(offset=0, limit=1)
    assert page["items"][0]["id"] == replacement["id"]
    assert restored.detail(replacement["id"])["body"].startswith("Synthetic replacement fact")
    assert restored.stats()["remote_organized_notes"] == 1
    restored.forget("memory", "Synthetic replacement fact")
    assert restored.search("replacement") == []
    assert restored.browse(offset=0, limit=10)["items"] == []
    with pytest.raises(BrainBroError):
        restored.detail(replacement["id"])
    restored.replay()
    assert Item.objects.get(pk=replacement["id"]).status == Item.Status.ARCHIVED
    assert not Item.objects.filter(collections=collection).exists()

    reader = credential(user, collection)
    read_settings = Settings(
        url=settings.url,
        token=reader,
        collection_id=str(collection.id),
        timeout=5,
    )
    reader_home = tmp_path / "reader"
    reader_home.mkdir()
    read_only = MemoryStore(BrainBroClient(read_settings), reader_home, primary=True)
    assert read_only.status()["server_writable"] is False
    with pytest.raises(BrainBroError):
        read_only.remember("memory", "Synthetic read-only write", explicit=True)
    wrong = BrainBroClient(
        Settings(url=settings.url, token=reader, collection_id=str(other.id), timeout=5)
    )
    status = MemoryStore(wrong, tmp_path, primary=True).status()
    assert status["reachable"] and status["authenticated"]
    assert status["collection_id"] == str(other.id)
    assert not status["collection_verified"] and not status["ready"]
    assert status["error_code"] == "tool_refused"
    with pytest.raises(BrainBroError):
        wrong.call("memory_search", {"collection_id": str(other.id), "query": "test"})

    invalid = BrainBroClient(replace(settings, token="unrecognized-token"))
    status = MemoryStore(invalid, tmp_path, primary=True).status()
    assert status["reachable"] and status["authenticated"] is False
    assert not status["collection_verified"]
    assert status["error_code"] == "authentication_rejected" and status["http_status"] == 401

    _, personal = ApiToken.issue(user, "Personal test token")
    with pytest.raises(BrainBroError):
        BrainBroClient(
            Settings(url=settings.url, token=personal, collection_id=str(collection.id))
        ).call("memory_status", {"collection_id": str(collection.id)})
