import json
import sqlite3
import time
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import ANY, Mock, call
from uuid import uuid4

import pytest

from brainbro_memory import register
from brainbro_memory.client import BrainBroClient, BrainBroError, ErrorCode
from brainbro_memory.official import READ, WRITE
from brainbro_memory.outbox import fingerprint, item_key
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
    root = hermes.env["BRAINBRO_DEFAULT_COLLECTION_ID"]
    remote = Mock(return_value={"collections": [{"id": root, "parent": None}]})
    remote.tools = Mock(return_value=READ | WRITE)
    remote.root = root
    monkeypatch.setattr(BrainBroClient, "call", remote)
    monkeypatch.setattr(BrainBroClient, "tools", remote.tools)
    return remote


def note(remote, **fields):
    return {
        "id": str(uuid4()),
        "kind": "note",
        "status": "organized",
        "collections": [{"id": remote.root}],
        "title": "A note",
        "excerpt": "Excerpt",
        "body": "Full content",
        "published_at": None,
        **fields,
    }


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
    remote.tools.assert_not_called()
    status = desktop_rpc("status")["status"]
    assert status["connected"] and status["server_writable"]
    assert "collection_id" not in status
    remote.assert_called_once_with("list_collections", {})


def test_retry_applies_only_the_head_of_the_queue(desktop_rpc, remote, queued_store):
    queued_store.remember("memory", "Second queued note")
    remote.side_effect = [remote.return_value, remote.return_value, note(remote)]
    result = desktop_rpc("retry_sync", confirm=True)
    assert result["success"] and result["applied"]
    assert result["sync"]["pending"] == 1
    assert remote.call_args_list == [
        call("list_collections", {}),
        call("list_collections", {}),
        call(
            "capture",
            {
                "collection_id": remote.root,
                "idempotency_key": ANY,
                "kind": "note",
                "title": "First queued note",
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
    result = desktop_rpc("retry_sync", confirm=True)
    assert result["code"] == "connection_unverified"
    assert result["error_code"] == "connection_failed" and "offline" not in str(result)
    remote.side_effect = None
    remote.tools.return_value = READ
    assert desktop_rpc("retry_sync", confirm=True)["code"] == "read_only_token"
    assert remote.call_args_list == [call("list_collections", {}), call("list_collections", {})]
    assert queued_store.sync_status()["pending"] == 1


def test_retry_stops_if_profile_settings_change(hermes, desktop_rpc, remote, queued_store):
    def rotate_token(name, args):
        hermes.env["BRAINBRO_API_TOKEN"] = "rotated-token"
        return remote.return_value

    remote.side_effect = rotate_token
    assert desktop_rpc("retry_sync", confirm=True)["code"] == "configuration_changed"
    remote.assert_called_once_with("list_collections", {})
    assert queued_store.sync_status()["pending"] == 1


def test_expired_capture_reports_the_block_without_retrying(desktop_rpc, remote, queued_store):
    remote.side_effect = [remote.return_value, BrainBroError("lost", code=ErrorCode.TIMEOUT)]
    assert not queued_store.replay()
    with queued_store.outbox.transaction() as db:
        db.execute("UPDATE attempt SET started=?", (time.time() - 24 * 3600,))
    remote.reset_mock()
    result = desktop_rpc("retry_sync", confirm=True)
    assert result["success"] and not result["applied"]
    assert result["sync"]["pending_head"]["blocked_reason"] == "capture_expired"
    assert result["sync"]["pending_head"]["attempt_count"] == 1
    remote.assert_not_called()


def test_desktop_reports_unavailable_queue(hermes, desktop_rpc, remote):
    (hermes.home / "brainbro-memory").touch()
    for method in ("status", "sync_status", "retry_sync"):
        result = desktop_rpc(method, confirm=True)
        assert not result["success"] and result["code"] == "local_state_unavailable"
    remote.assert_not_called()


def test_official_browsing_rpc_validates_scope_and_preserves_guard(
    desktop_rpc, remote, queued_store
):
    item = note(remote)
    note_id = item["id"]

    def respond(name, args):
        if name == "list_collections":
            return remote.return_value
        if name == "list_collection_items":
            assert args["collection_id"] == remote.root
            return {"collection": {"id": remote.root}, "items": [item], "total": 1}
        if name == "get_item":
            assert args["id"] == note_id
            return item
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
    assert desktop_rpc("stats")["remote_organized_items"] == 1
    remote.tools.return_value = {"search_items"}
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
    def rotate(name, args):
        if name == "list_collections":
            return remote.return_value
        hermes.env["BRAINBRO_API_TOKEN"] = "changed"
        return {"collection": {"id": remote.root}, "items": [], "total": 0}

    remote.side_effect = rotate
    assert desktop_rpc("list")["code"] == "configuration_changed"


def test_search_rejects_unscoped_token(desktop_rpc, remote):
    remote.tools.return_value = READ | WRITE | {"list_inbox"}
    assert desktop_rpc("search", query="secret")["code"] == "unscoped_credential"
    remote.assert_not_called()


@pytest.fixture
def notebook(hermes, remote):
    second = str(uuid4())
    item = note(remote, version="v1")
    catalog = {
        "collections": [
            {
                "id": remote.root,
                "name": "Default",
                "kind": "resource",
                "parent": None,
                "item_count": 1,
            },
            {
                "id": second,
                "name": "Other",
                "kind": "project",
                "parent": None,
                "item_count": 0,
            },
        ]
    }
    remote.tools.return_value = READ | WRITE | {"create_collection", "organize", "import_file"}
    remote.return_value = catalog
    created = str(uuid4())

    def respond(name, args):
        if name == "list_collections":
            return catalog
        if name == "get_item":
            assert args == {"id": item["id"]}
            return item
        if name == "list_collection_items":
            return {
                "collection": {"id": args["collection_id"]},
                "items": [item],
                "total": 1,
            }
        if name == "create_collection":
            return {**args, "parent": args["parent_id"], "id": created}
        if name == "import_file":
            src = f"attachments/{created}.mp4"
            return {
                "id": created,
                "kind": "video",
                "filename": "demo [1].mp4",
                "size": 123456,
                "src": src,
                "markdown": rf"![demo \[1\].mp4]({src})",
                "source_url": args["url"],
            }
        if name == "capture":
            return note(
                remote,
                id=created,
                title=args["title"],
                body=args["text"],
                collections=[{"id": args["collection_id"]}],
            )
        if name == "edit_note":
            assert args["version"] == item["version"]
            return {**item, "title": args["title"], "body": args["body"]}
        if name == "organize":
            return {"items": [{**item, "collections": [{"id": remote.root}, {"id": second}]}]}
        if name == "archive":
            return {"archived": [item["id"]]}
        raise AssertionError(name)

    remote.side_effect = respond
    return SimpleNamespace(
        item=item, second=second, created=created, catalog=catalog, respond=respond
    )


def test_agent_uses_the_same_notebook_permissions_and_versions(hermes, remote, notebook):
    provider = hermes.provider.BrainBroMemoryProvider()
    provider.initialize("test", agent_context="primary")

    def ask(action, **params):
        return json.loads(provider.handle_tool_call("brainbro_" + action, params))

    names = {entry["name"] for entry in provider.get_tool_schemas()}
    assert "brainbro_create_note" in names and "brainbro_archive_note" in names
    assert len(ask("list_collections")["collections"]) == 2
    assert ask("list_notes", collection_id=remote.root, limit=0)["code"] == "invalid_arguments"
    note_id = ask("list_notes", collection_id=remote.root)["items"][0]["id"]
    version = ask("get_note", id=note_id)["version"]
    assert ask("create_collection", parent_id=remote.root, name="Work")["id"] == notebook.created
    params = {"title": "Plan", "body": "Draft", "collection_id": notebook.second}
    remote.side_effect = [notebook.catalog, BrainBroError("lost response")]
    lost = ask("create_note", **params)
    assert "error" in lost and "lost response" not in lost["error"]
    remote.side_effect = notebook.respond
    assert ask("create_note", **params, operation_id=lost["operation_id"])["id"] == notebook.created
    remote.assert_called_with(
        "capture",
        {
            "kind": "note",
            "title": "Plan",
            "text": "Draft",
            "collection_id": notebook.second,
            "idempotency_key": lost["operation_id"],
        },
    )
    assert (
        ask("edit_note", id=note_id, version="stale", title="New", body="")["code"]
        == "version_conflict"
    )
    item = {"id": note_id, "version": version}
    assert ask("edit_note", **item, title="New", body="Edited")["id"] == note_id
    assert ask("organize_note", **item, collection_id=notebook.second)["id"] == note_id
    assert ask("archive_note", **item)["code"] == "confirmation_required"
    remote.tools.return_value = READ
    assert ask("archive_note", **item, confirm=True)["code"] == "permission_denied"
    assert "brainbro_archive_note" not in {entry["name"] for entry in provider.get_tool_schemas()}
    assert not ask("status")["pending"]


def test_notebook_catalog_and_selected_browsing(desktop_rpc, remote, notebook, hermes):
    result = desktop_rpc("collections")
    assert result["default_collection_id"] == remote.root
    assert len(result["collections"]) == 2
    assert all(result["capabilities"].values())
    assert desktop_rpc("list", collection_id=notebook.second)["items"] == []
    remote.assert_called_with(
        "list_collection_items", {"collection_id": notebook.second, "offset": 0, "limit": 10}
    )
    assert desktop_rpc("stats", collection_id=notebook.second)["remote_organized_items"] == 1
    assert desktop_rpc("list", collection_id="bad")["code"] == "invalid_arguments"
    assert desktop_rpc("list", collection_id=str(uuid4()))["code"] == "collection_mismatch"
    assert desktop_rpc("stats", collection_id=str(uuid4()))["code"] == "collection_mismatch"
    details = desktop_rpc("detail", id=notebook.item["id"])
    assert details["editable"] and details["version"] == "v1"
    assert details["collections"] == [remote.root]
    hermes.env["BRAINBRO_MODE"] = "recall-only"
    assert not any(desktop_rpc("collections")["capabilities"].values())


def test_history_is_read_only_and_bound_to_visible_note(desktop_rpc, notebook, remote, hermes):
    hermes.env["BRAINBRO_MODE"] = "recall-only"
    note_id = notebook.item["id"]
    assert not desktop_rpc("detail", id=note_id)["history_available"]
    assert desktop_rpc("revisions", id=note_id)["code"] == "unsupported_feature"
    remote.tools.return_value = READ | {"list_revisions", "get_revision"}
    stamp = "2026-12-20T15:02:00Z"
    summary = {
        "id": str(uuid4()),
        "title": "Old title",
        "saved_at": stamp,
        "started_at": stamp,
        "by": "user",
        "via": "web",
        "restored_from": str(uuid4()),
    }
    revision = {**summary, "body": "Previous text", "note_id": note_id}

    def respond(name, args):
        if name == "list_revisions":
            assert args == {"id": note_id, "offset": 0, "limit": 1}
            return {"total": 2, "revisions": [{**summary, "secret": "hidden"}]}
        if name == "get_revision":
            assert args == {"revision_id": summary["id"]}
            return revision
        return notebook.respond(name, args)

    remote.side_effect = respond
    provider = hermes.provider.BrainBroMemoryProvider()
    provider.initialize("test", agent_context="primary")
    names = {schema["name"] for schema in provider.get_tool_schemas()}
    assert {"brainbro_list_revisions", "brainbro_get_revision"} <= names
    assert "brainbro_edit_note" not in names
    params = {"id": note_id, "limit": 1}
    listing = desktop_rpc("revisions", **params)
    assert listing == {"success": True, "total": 2, "next_offset": 1, "revisions": [summary]}
    assert json.loads(provider.handle_tool_call("brainbro_list_revisions", params))[
        "revisions"
    ] == [summary]
    args = {"id": note_id, "revision_id": summary["id"]}
    assert (
        json.loads(provider.handle_tool_call("brainbro_get_revision", args))["body"]
        == revision["body"]
    )
    assert desktop_rpc("revision", **args)["body"] == revision["body"]
    revision["note_id"] = str(uuid4())
    assert desktop_rpc("revision", **args)["code"] == "invalid_response"
    summary["saved_at"] = "bad"
    assert desktop_rpc("revisions", **params)["code"] == "invalid_response"
    store = MemoryStore(
        BrainBroClient(hermes.profile.profile_settings(hermes.home)), hermes.home, primary=False
    )
    revision["note_id"] = note_id
    with store.outbox.transaction() as db:
        db.execute("INSERT INTO tombstone VALUES (?, 1)", (fingerprint(revision["title"]),))
    assert desktop_rpc("revision", **args)["code"] == "recall_blocked"
    with store.outbox.transaction() as db:
        db.execute("INSERT INTO tombstone VALUES (?, 1)", (item_key(note_id),))
    remote.reset_mock()
    assert desktop_rpc("revision", **args)["code"] == "recall_blocked"
    assert not any(c.args[0] == "get_revision" for c in remote.call_args_list)


def test_notebook_explicit_writes_and_receipts(desktop_rpc, notebook, remote, queued_store):
    def manage(action, **params):
        return desktop_rpc("manage", action=action, **params)

    assert manage("create_collection", parent_id=notebook.second, name=" New ", kind="area") == {
        "success": True,
        "id": notebook.created,
    }
    remote.assert_called_with(
        "create_collection", {"parent_id": notebook.second, "name": "New", "kind": "area"}
    )
    operation = str(uuid4())
    assert manage(
        "create_note",
        title="A new note",
        body="**Markdown**",
        collection_id=notebook.second,
        operation_id=operation,
    ) == {"success": True, "id": notebook.created}
    remote.assert_called_with(
        "capture",
        {
            "kind": "note",
            "title": "A new note",
            "text": "**Markdown**",
            "collection_id": notebook.second,
            "idempotency_key": operation,
        },
    )
    item = {"id": notebook.item["id"], "version": "v1"}
    assert manage("edit_note", **item, title="Edited", body="")["success"]
    remote.assert_called_with("edit_note", {**item, "title": "Edited", "body": ""})
    assert manage("organize_note", **item, collection_id=notebook.second)["success"]
    assert manage("archive_note", **item, confirm=True)["success"]
    remote.assert_called_with("archive", {"item_ids": [item["id"]]})
    assert queued_store.sync_status()["pending"] == 1


def test_import_only_returns_a_draft_link_and_respects_server_capabilities(
    desktop_rpc, notebook, remote, queued_store
):
    url = "https://files.example/demo%20%5B1%5D.mp4?download=1&version=2"
    result = desktop_rpc("manage", action="import_file", url=url)
    assert result == {
        "success": True,
        "id": notebook.created,
        "kind": "video",
        "filename": "demo [1].mp4",
        "size": 123456,
        "markdown": rf"![demo \[1\].mp4](attachments/{notebook.created}.mp4)",
    }
    assert remote.call_args_list == [
        call("list_collections", {}),
        call("import_file", {"url": url}),
    ]
    assert queued_store.sync_status()["pending"] == 1
    remote.reset_mock()
    remote.tools.return_value = READ | WRITE | {"import_image"}
    assert not desktop_rpc("collections")["capabilities"]["import_file"]
    assert desktop_rpc("manage", action="import_file", url=url)["code"] == "permission_denied"
    assert all(entry.args[0] == "list_collections" for entry in remote.call_args_list)


@pytest.mark.parametrize(
    "url",
    [
        "file:///private.txt",
        "https://user:secret@files.example/file.pdf",
        "https://files.example:99999/file",
        "https://files.example/file\nname",
        "http://127.0.0.1/file",
        "http://localhost/file",
        "https://files.example/file?download=1&X-Amz-Signature=private",
        "https://files.example/file?X-Goog-Credential=private",
        "https://files.example/file?sig=private",
        "https://files.example/file?Key-Pair-Id=private",
        "https://files.example/file?GoogleAccessId=private",
        "https://files.example/file?api%5FKeY=private",
        "https://files.example/file?%2574oken=private",
        "https://files.example/file?next=https%3A%2F%2Fcdn.example%2Fx%3Faccess_token%3Dprivate",
    ],
)
def test_import_rejects_invalid_urls(desktop_rpc, notebook, remote, url):
    result = desktop_rpc("manage", action="import_file", url=url)
    assert result["code"] == "invalid_arguments" and url not in str(result)
    remote.assert_not_called()


def test_import_discovery_timeout_uses_normal_timeout(desktop_rpc, notebook, remote):
    remote.side_effect = BrainBroError("private", code=ErrorCode.TIMEOUT)
    result = desktop_rpc("manage", action="import_file", url="https://files.example/guide.pdf")
    assert result["code"] == "timeout" and not result["during_import"]
    assert "request timeout" in result["error"]
    remote.assert_called_once_with("list_collections", {})


def test_import_timeout_is_redacted_and_not_retried(desktop_rpc, notebook, remote):
    url = "https://files.example/guide.pdf"
    remote.side_effect = [
        notebook.respond("list_collections", {}),
        BrainBroError(url, code=ErrorCode.TIMEOUT),
    ]
    result = desktop_rpc("manage", action="import_file", url=url)
    assert result["code"] == "timeout" and "Check BrainBro before retrying" in result["error"]
    assert result["during_import"]
    assert url not in str(result)
    assert remote.call_args_list == [
        call("list_collections", {}),
        call("import_file", {"url": url}),
    ]


@pytest.mark.parametrize("field", ["id", "src", "markdown", "source_url", "size"])
def test_import_checks_the_attachment_and_never_passes_through_arbitrary_markdown(
    desktop_rpc, notebook, remote, field
):
    def respond(name, args):
        result = notebook.respond(name, args)
        if name == "import_file":
            result[field] = str(uuid4()) if field == "id" else "![private](https://other.example)"
        return result

    remote.side_effect = respond
    result = desktop_rpc("manage", action="import_file", url="https://files.example/video.mp4")
    assert result["code"] == "invalid_response" and "private" not in str(result)


def test_notebook_rejects_untrusted_operations(desktop_rpc, notebook, remote, hermes):
    def manage(action, **params):
        return desktop_rpc("manage", action=action, **params)

    assert manage("delete")["code"] == "invalid_arguments"
    assert manage(None)["code"] == "invalid_arguments"
    assert manage("create_note", profile="beta")["code"] == "profile_scope"
    assert manage("create_collection", parent_id=str(uuid4()), name="x")["code"] == (
        "collection_mismatch"
    )
    assert manage("create_collection", parent_id="bad", name="x")["code"] == "invalid_arguments"
    assert (
        manage("create_collection", parent_id=remote.root, name=" ")["code"] == "invalid_arguments"
    )
    assert (
        manage("create_collection", parent_id=remote.root, name="x", kind="invalid")["code"]
        == "invalid_arguments"
    )
    item = {"id": notebook.item["id"], "version": "v1"}
    assert manage("archive_note", **item)["code"] == "confirmation_required"
    assert manage("edit_note", id=item["id"], version="stale", title="x", body="x")["code"] == (
        "version_conflict"
    )
    notebook.item["published_at"] = "now"
    assert manage("archive_note", **item, confirm=True)["code"] == "reconciliation_required"
    notebook.item["published_at"] = None
    notebook.item["collections"].append({"id": str(uuid4())})
    assert manage("edit_note", **item, title="x", body="x")["code"] == "reconciliation_required"
    remote.tools.return_value = READ
    assert manage("create_note")["code"] == "permission_denied"
    hermes.env["BRAINBRO_MODE"] = "recall-only"
    assert manage("create_note")["code"] == "recall_only"
    assert all(call.args[0] in {"list_collections", "get_item"} for call in remote.call_args_list)


def test_notebook_rejects_blocked_or_changed_profile(
    desktop_rpc, notebook, queued_store, remote, hermes
):
    def rotate(name, args):
        result = notebook.respond(name, args)
        hermes.env["BRAINBRO_API_TOKEN"] = "new-token"
        return result

    remote.side_effect = rotate
    assert desktop_rpc("manage", action="create_note")["code"] == "configuration_changed"
    assert desktop_rpc("collections", profile="other")["code"] == "profile_scope"
    queued_store.block_recall()
    assert desktop_rpc("collections")["code"] == "recall_blocked"
    assert desktop_rpc("manage", action="create_note")["code"] == "recall_blocked"


@pytest.mark.parametrize(
    ("action", "params", "tool", "receipt"),
    [
        ("create_collection", {"name": "New", "kind": "area"}, "create_collection", {}),
        ("create_note", {"title": "New", "body": "Body"}, "capture", {}),
        ("edit_note", {"title": "New", "body": "Body"}, "edit_note", {}),
        ("organize_note", {}, "organize", {"items": []}),
        ("archive_note", {"confirm": True}, "archive", {"archived": []}),
    ],
)
def test_notebook_never_claims_success_without_receipt(
    desktop_rpc, notebook, remote, action, params, tool, receipt
):
    def respond(name, args):
        return receipt if name == tool else notebook.respond(name, args)

    remote.side_effect = respond
    result = desktop_rpc(
        "manage",
        action=action,
        collection_id=notebook.second,
        parent_id=remote.root,
        operation_id=str(uuid4()),
        id=notebook.item["id"],
        version="v1",
        **params,
    )
    assert not result["success"] and result["code"] == "invalid_response"


def _manual_capture_params(notebook):
    return {
        "action": "create_note",
        "title": "Private manual title",
        "body": "Private manual Markdown body",
        "collection_id": notebook.second,
        "operation_id": str(uuid4()),
    }


def test_manual_capture_retry_reuses_original_key(desktop_rpc, notebook, remote, hermes):
    params = _manual_capture_params(notebook)
    attempts = []

    def respond(name, args):
        result = notebook.respond(name, args)
        if name == "capture":
            attempts.append(args.copy())
            if len(attempts) == 1:
                raise BrainBroError("Lost response", code=ErrorCode.CONNECTION_FAILED)
        return result

    remote.side_effect = respond
    assert desktop_rpc("manage", **params)["code"] == "connection_failed"
    # A new RPC constructs a new store. The same credential can retry the key.
    assert desktop_rpc("manage", **params) == {"success": True, "id": notebook.created}
    assert len(attempts) == 2 and attempts[0] == attempts[1]
    assert attempts[0]["idempotency_key"] == params["operation_id"]
    journal = hermes.home / "brainbro-memory" / "manual-captures.db"
    assert journal.stat().st_mode & 0o077 == 0
    data = journal.read_bytes()
    for value in (hermes.env["BRAINBRO_API_TOKEN"], params["title"], params["body"]):
        assert value.encode() not in data


@pytest.mark.parametrize(
    "change",
    ["token", "endpoint", "default_and_token", "title", "body", "destination", "expired", "clock"],
)
def test_manual_capture_refuses_unsafe_retry(desktop_rpc, notebook, remote, hermes, change):
    params = _manual_capture_params(notebook)

    def respond(name, args):
        result = notebook.respond(name, args)
        if name == "capture":
            raise BrainBroError("Lost response", code=ErrorCode.CONNECTION_FAILED)
        return result

    remote.side_effect = respond
    assert desktop_rpc("manage", **params)["code"] == "connection_failed"
    remote.side_effect = notebook.respond
    match change:
        case "token":
            hermes.env["BRAINBRO_API_TOKEN"] = "rotated-token"
        case "endpoint":
            hermes.env["BRAINBRO_MCP_URL"] = "https://replacement.example.invalid/api/mcp"
        case "default_and_token":
            hermes.env["BRAINBRO_DEFAULT_COLLECTION_ID"] = notebook.second
            hermes.env["BRAINBRO_API_TOKEN"] = "rotated-token"
        case "title" | "body":
            params[change] = "Changed draft"
        case "destination":
            params["collection_id"] = remote.root
        case "expired" | "clock":
            journal = hermes.home / "brainbro-memory" / "manual-captures.db"
            started = time.time() - 24 * 3600 if change == "expired" else time.time() + 60
            with closing(sqlite3.connect(journal)) as db, db:
                db.execute("UPDATE capture_attempt SET started=?", (started,))

    result = desktop_rpc("manage", **params)
    assert not result["success"] and result["code"] == "reconciliation_required"
    assert len([entry for entry in remote.call_args_list if entry.args[0] == "capture"]) == 1
    assert "rotated-token" not in str(result)


def test_manual_capture_requires_private_journal(
    desktop_rpc, notebook, remote, hermes, queued_store
):
    path = hermes.home / "brainbro-memory" / "manual-captures.db"
    path.symlink_to(hermes.home / "unrelated")
    result = desktop_rpc("manage", **_manual_capture_params(notebook))
    assert result["code"] == "local_state_unavailable"
    assert not any(entry.args[0] == "capture" for entry in remote.call_args_list)
