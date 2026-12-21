"""Run with the official BrainBro backend and real loopback HTTP."""

from dataclasses import replace
from urllib.parse import parse_qsl, urlsplit
from uuid import uuid4

import pytest
from apps.accounts.models import ApiToken, OAuthClient, Permission
from apps.items.models import Collection, Item, NoteImage
from apps.items.safe_http import Fetched
from apps.mcp.models import CaptureKey
from django.test import Client

from brainbro_memory.client import BrainBroClient, BrainBroError, ErrorCode
from brainbro_memory.config import Settings
from brainbro_memory.management import NotebookManager
from brainbro_memory.oauth import OAuthSession
from brainbro_memory.official import OfficialAPI
from brainbro_memory.outbox import fact_key
from brainbro_memory.store import MemoryStore


@pytest.mark.django_db(transaction=True)
def test_oauth_http_contract(live_server, user, tmp_path):
    collection = Collection.objects.create(owner=user, name="Authorized")
    browser = Client()
    browser.force_login(user)
    config = Settings(live_server.url + "/api/mcp", "", str(collection.id), auth="oauth", timeout=5)

    def consent(url):
        parts = urlsplit(url)
        answer = browser.post(
            "/api/auth/oauth/authorize/",
            {
                **dict(parse_qsl(parts.query)),
                "allow": True,
                "permissions": ["read"],
                "collection_ids": [str(collection.id)],
            },
            HTTP_HOST=parts.netloc,
            content_type="application/json",
        )
        assert answer.status_code == 200
        return answer.json()["redirect_to"]

    session = OAuthSession.login(tmp_path, config, "http://127.0.0.1:8901/callback", consent)
    store = MemoryStore(BrainBroClient(replace(config, oauth=session)), tmp_path, primary=True)
    assert store.status()["ready"]
    first = session.bearer(5)
    assert session.bearer(5, rejected=first) != first
    assert store.status()["ready"]
    session.logout(5)
    assert not ApiToken.objects.filter(owner=user, client__name="Hermes BrainBro").exists()


def credential(user, collection, *, write=True):
    # Match the scopes created by the upstream settings UI and OAuth consent.
    client = OAuthClient.objects.create(name="Hermes contract")
    token, key = ApiToken.issue(
        user, "Hermes contract", client=client, collection_ids=[str(collection.id)]
    )
    token.permissions = [Permission.READ]
    if write:
        token.permissions += [Permission.CAPTURE, Permission.EDIT]
    token.save(update_fields=["permissions"])
    return token, key


@pytest.mark.django_db(transaction=True)
def test_real_http_contract(live_server, user, tmp_path):
    collection = Collection.objects.create(owner=user, name="Hermes integration")
    other = Collection.objects.create(owner=user, name="Unrelated")
    token, key = ApiToken.issue(user, "Hermes test", collection_ids=[str(collection.id)])
    settings = Settings(
        url=live_server.url + "/api/mcp",
        token=key,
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
        if name == "capture":
            raise BrainBroError("synthetic lost acknowledgement")
        return result

    client.call = lost_response
    assert store.remember("memory", "Synthetic distinctive fact", explicit=True)["queued"]
    assert CaptureKey.objects.filter(token=token).count() == 1
    assert Item.objects.filter(collections=collection).count() == 1

    restored = MemoryStore(BrainBroClient(settings), tmp_path, primary=True)
    assert restored.status()["last_sync_error"] == "request_failed"
    assert restored.replay()
    assert restored.status()["pending"] == 0
    assert CaptureKey.objects.filter(token=token).count() == 1
    assert Item.objects.filter(collections=collection).count() == 1
    item_id = restored.outbox.mapped(fact_key("memory", "Synthetic distinctive fact"))
    assert restored.search("distinctive")[0]["id"] == item_id
    assert restored.remember("memory", "Synthetic distinctive fact", explicit=True)["synced"]
    assert CaptureKey.objects.filter(token=token).count() == 1

    # Generated titles must not retain a replaced fact.
    restored.replace("memory", "Synthetic distinctive fact", "Synthetic intermediate fact")
    assert restored.search("distinctive") == []
    assert restored.replay()
    assert Item.objects.get(pk=item_id).title == "Synthetic intermediate fact"
    assert restored.search("intermediate")[0]["title"] == "Synthetic intermediate fact"
    assert restored.detail(item_id)["title"] == "Synthetic intermediate fact"

    # A user may rename a note and add their own text. Replace only our fact.
    Item.objects.filter(pk=item_id).update(
        title="User title", body="Synthetic intermediate fact\nUser addition"
    )
    restored.replace("memory", "Synthetic intermediate fact", "Synthetic replacement fact")
    assert restored.search("intermediate") == []
    assert restored.replay()
    item = Item.objects.get(pk=item_id)
    assert item.title == "User title"
    assert item.body == "Synthetic replacement fact\nUser addition"
    assert restored.detail(item_id)["body"] == item.body
    assert restored.browse(offset=0, limit=1)["items"][0]["id"] == item_id
    assert restored.stats()["remote_organized_items"] == 1

    # A separate unmodified fact can be archived. The user's additions stay intact.
    assert restored.remember("memory", "Temporary archive fixture", explicit=True)["synced"]
    archived_id = restored.outbox.mapped(fact_key("memory", "Temporary archive fixture"))
    restored.forget("memory", "Temporary archive fixture")
    assert all(item["id"] != archived_id for item in restored.search("archive fixture"))
    applied = restored.replay()
    assert Item.objects.get(pk=archived_id).status == Item.Status.ARCHIVED
    assert applied
    assert Item.objects.filter(collections=collection).count() == 1

    _, reader = credential(user, collection, write=False)
    reader_home = tmp_path / "reader"
    reader_home.mkdir()
    read_only = MemoryStore(
        BrainBroClient(replace(settings, token=reader, mode="recall-only")),
        reader_home,
        primary=True,
    )
    assert read_only.status()["server_writable"] is False
    with pytest.raises(BrainBroError):
        read_only.remember("memory", "Synthetic read-only write", explicit=True)
    assert read_only.search("replacement")[0]["id"] == item_id
    wrong = BrainBroClient(replace(settings, token=reader, collection_id=str(other.id)))
    status = MemoryStore(wrong, tmp_path, primary=True).status()
    assert status["reachable"] and status["authenticated"]
    assert not status["collection_verified"] and not status["ready"]
    assert status["error_code"] == "collection_mismatch"
    with pytest.raises(BrainBroError):
        wrong.call("search_items", {"collection_id": str(other.id), "query": "test"})

    invalid = BrainBroClient(replace(settings, token="unrecognized-token"))
    status = MemoryStore(invalid, tmp_path, primary=True).status()
    assert status["reachable"] and status["authenticated"] is False
    assert not status["collection_verified"]
    assert status["error_code"] == "authentication_rejected" and status["http_status"] == 401

    _, personal = ApiToken.issue(user, "Unrestricted personal token")
    unscoped = MemoryStore(
        BrainBroClient(replace(settings, token=personal)), tmp_path, primary=True
    )
    assert unscoped.status()["error_code"] == "unscoped_credential"
    with pytest.raises(BrainBroError):
        unscoped.search("replacement")


@pytest.mark.django_db(transaction=True)
def test_multi_collection_http_contract(live_server, user, tmp_path):
    first = Collection.objects.create(owner=user, name="Default memories")
    second = Collection.objects.create(owner=user, name="Shared context")
    hidden = Collection.objects.create(owner=user, name="Private context")
    _, token = ApiToken.issue(
        user, "Multiple collections", collection_ids=[str(first.id), str(second.id)]
    )
    settings = Settings(
        url=live_server.url + "/api/mcp",
        token=token,
        mode="read-write",
        timeout=5,
        min_score=0,
    )
    assert OfficialAPI(BrainBroClient(settings)).discover_default() == min(
        str(first.id), str(second.id)
    )
    client = BrainBroClient(replace(settings, collection_id=str(first.id)))
    store = MemoryStore(client, tmp_path, primary=True)
    other_note = client.call(
        "capture",
        {
            "kind": "note",
            "title": "Shared distinctive context",
            "text": "Shared distinctive context",
            "collection_id": str(second.id),
        },
    )
    assert store.status()["ready"]
    assert other_note["id"] in {item["id"] for item in store.search("distinctive context")}
    assert store.remember("memory", "Default distinctive context", explicit=True)["synced"]
    item_id = store.outbox.mapped(fact_key("memory", "Default distinctive context"))
    assert Item.objects.filter(pk=item_id, collections=first).exists()
    assert not Item.objects.filter(pk=item_id, collections=second).exists()
    with pytest.raises(BrainBroError):
        client.call("search_items", {"query": "context", "collection_id": str(hidden.id)})


@pytest.mark.django_db(transaction=True)
def test_manual_notebook_http_contract(live_server, user, tmp_path):
    first = Collection.objects.create(owner=user, name="Memory")
    second = Collection.objects.create(owner=user, name="Projects")
    _, token = ApiToken.issue(
        user, "Notebook manager", collection_ids=[str(first.id), str(second.id)]
    )
    settings = Settings(
        url=live_server.url + "/api/mcp",
        token=token,
        collection_id=str(first.id),
        mode="read-write",
        timeout=5,
    )
    store = MemoryStore(BrainBroClient(settings), tmp_path, primary=True)
    manager = NotebookManager(store, lambda: None)
    catalog = manager.catalog()
    assert len(catalog["collections"]) == 2
    for action in (
        "create_collection",
        "create_note",
        "edit_note",
        "organize_note",
        "archive_note",
    ):
        assert catalog["capabilities"][action]
    child = manager.mutate(
        "create_collection", {"parent_id": str(second.id), "name": "Work", "kind": "project"}
    )["id"]
    params = {
        "title": "Notebook note",
        "body": "Original Markdown",
        "collection_id": child,
        "operation_id": str(uuid4()),
    }
    note_id = manager.mutate("create_note", params)["id"]
    assert manager.mutate("create_note", params)["id"] == note_id
    detail = store.detail(note_id)
    assert detail["editable"]
    manager.mutate(
        "edit_note",
        {
            "id": note_id,
            "version": detail["version"],
            "title": "Edited note",
            "body": "**Updated**",
        },
    )
    detail = store.detail(note_id)
    assert detail["body"] == "**Updated**"
    assert detail["history_available"]
    latest = store.history(note_id, offset=0, limit=1)["revisions"][0]
    assert store.history(note_id, revision_id=latest["id"])["body"] == detail["body"]
    manager.mutate(
        "organize_note",
        {"id": note_id, "version": detail["version"], "collection_id": str(first.id)},
    )
    detail = store.detail(note_id)
    assert set(detail["collections"]) == {child, str(first.id)}
    assert store.browse(offset=0, limit=10, collection_id=child)["items"][0]["id"] == note_id
    manager.mutate("archive_note", {"id": note_id, "version": detail["version"], "confirm": True})
    assert Item.objects.get(pk=note_id).status == Item.Status.ARCHIVED
    assert store.sync_status()["pending"] == 0


@pytest.mark.django_db(transaction=True)
def test_file_import_http_contract(live_server, user, tmp_path, settings, monkeypatch):
    settings.MEDIA_ROOT = tmp_path / "media"
    collection = Collection.objects.create(owner=user, name="Files")
    _, token = credential(user, collection)
    config = Settings(
        url=live_server.url + "/api/mcp",
        token=token,
        collection_id=str(collection.id),
        mode="read-write",
        timeout=5,
    )
    store = MemoryStore(BrainBroClient(config), tmp_path, primary=True)
    manager = NotebookManager(store, lambda: None)
    assert "import_file" in store.status()["features"]
    assert manager.catalog()["capabilities"]["import_file"]
    url = "https://files.example/notes%20%5Bdraft%5D.txt"

    # Only the external download is stubbed. BrainBro inspects and stores the file.
    def fetch(source, **kwargs):
        assert source == url
        return Fetched(url=source, content_type="text/plain", charset=None, content=b"Fixture")

    monkeypatch.setattr("apps.mcp.tools.fetch", fetch)
    receipt = manager.mutate("import_file", {"url": url})
    attachment = NoteImage.objects.get(pk=receipt["id"])
    assert attachment.note_id is None and attachment.unused_since
    assert receipt["kind"] == "file"
    assert receipt["filename"] == "notes [draft].txt"
    assert receipt["size"] == len(b"Fixture")
    assert receipt["markdown"] == rf"![notes \[draft\].txt]({attachment.src})"
    assert url not in str(receipt)
    assert store.sync_status()["pending"] == 0

    body = "Reference material\n\n" + receipt["markdown"]
    assert store.remember("memory", body, explicit=True)["synced"]
    attachment.refresh_from_db()
    assert attachment.unused_since is None
    assert store.detail(str(attachment.note_id))["body"] == body
    _, reader = credential(user, collection, write=False)
    read_only = MemoryStore(BrainBroClient(replace(config, token=reader)), tmp_path, primary=True)
    assert "import_file" not in read_only.status()["features"]
    assert not NotebookManager(read_only, lambda: None).catalog()["capabilities"]["import_file"]


@pytest.mark.django_db(transaction=True)
def test_manual_capture_retry_is_bound_to_original_connection(live_server, user, tmp_path):
    collection = Collection.objects.create(owner=user, name="Notebook")
    _, token = ApiToken.issue(user, "Original", collection_ids=[str(collection.id)])
    settings = Settings(
        url=live_server.url + "/api/mcp",
        token=token,
        collection_id=str(collection.id),
        mode="read-write",
        timeout=5,
    )
    client = BrainBroClient(settings)
    original = client.call

    def lost_response(name, arguments):
        result = original(name, arguments)
        if name == "capture":
            raise BrainBroError("Synthetic lost acknowledgement")
        return result

    client.call = lost_response
    manager = NotebookManager(MemoryStore(client, tmp_path, primary=True), lambda: None)
    params = {
        "title": "Manual retry",
        "body": "A distinctive note",
        "collection_id": str(collection.id),
        "operation_id": str(uuid4()),
    }
    with pytest.raises(BrainBroError):
        manager.mutate("create_note", params)
    assert Item.objects.filter(collections=collection).count() == 1

    _, rotated = ApiToken.issue(user, "Rotated", collection_ids=[str(collection.id)])
    rotated_store = MemoryStore(
        BrainBroClient(replace(settings, token=rotated)), tmp_path, primary=True
    )
    with pytest.raises(BrainBroError) as error:
        NotebookManager(rotated_store, lambda: None).mutate("create_note", params)
    assert error.value.code == ErrorCode.RECONCILIATION_REQUIRED
    assert Item.objects.filter(collections=collection).count() == 1

    original_store = MemoryStore(BrainBroClient(settings), tmp_path, primary=True)
    note_id = NotebookManager(original_store, lambda: None).mutate("create_note", params)["id"]
    assert str(Item.objects.get(collections=collection).id) == note_id
    assert Item.objects.filter(collections=collection).count() == 1
