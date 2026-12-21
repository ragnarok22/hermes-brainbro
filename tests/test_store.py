import json
import sqlite3
import threading
import time
from contextlib import closing, contextmanager
from dataclasses import replace
from unittest.mock import patch
from uuid import uuid4

import pytest

from brainbro_memory.client import BrainBroError, ErrorCode
from brainbro_memory.config import Settings
from brainbro_memory.official import READ, WRITE
from brainbro_memory.outbox import fact_key, fingerprint
from brainbro_memory.recovery import recover
from brainbro_memory.store import MemoryStore

COLLECTION = str(uuid4())
OTHER = str(uuid4())
NOTE = str(uuid4())


class FakeClient:
    def __init__(self, mode="read-write"):
        self.settings = Settings("https://brainbro.invalid/api/mcp", "test", COLLECTION, mode=mode)
        self.calls = []
        self.fail = None
        self.lose = None
        self.notes = {}
        self.receipts = {}
        self.names = READ | WRITE
        self.collections = [{"id": COLLECTION, "parent": None}]

    def tools(self):
        return self.names

    def note(self, body, **fields):
        item_id = fields.get("id", str(uuid4()))
        item = {
            "id": item_id,
            "title": body,
            "body": body,
            "excerpt": body[:300],
            "kind": "note",
            "status": "organized",
            "collections": [{"id": COLLECTION}],
            "published_at": None,
            "version": str(uuid4()),
            "score": 1.0,
            **fields,
        }
        self.notes[item_id] = item
        return item

    def call(self, name, args):
        self.calls.append((name, args))
        if name == self.fail:
            raise BrainBroError("offline", code=ErrorCode.CONNECTION_FAILED)
        if name == "list_collections":
            return {"collections": self.collections}
        if name == "search_items":
            return {"items": list(self.notes.values())[: args["limit"]]}
        if name == "get_items":
            return {
                "items": [dict(self.notes[i]) for i in args["ids"] if i in self.notes],
                "missing": [i for i in args["ids"] if i not in self.notes],
            }
        if name == "get_item":
            item = self.notes.get(args["id"])
            if not item or item["status"] != "organized":
                raise BrainBroError("private error", code=ErrorCode.TOOL_REFUSED)
            return dict(item)
        if name == "list_collection_items":
            visible = [
                item
                for item in self.notes.values()
                if item["status"] == "organized" and {"id": COLLECTION} in item["collections"]
            ]
            start = args["offset"]
            return {
                "collection": {"id": COLLECTION},
                "items": visible[start : start + args["limit"]],
                "total": len(visible),
            }
        if name == "capture":
            key = args["idempotency_key"]
            if key not in self.receipts:
                self.receipts[key] = self.note(args["text"], title=args["title"])["id"]
            result = dict(self.notes[self.receipts[key]])
        elif name == "edit_note":
            item = self.notes[args["id"]]
            assert args["version"] == item["version"]
            for change in args["replace"]:
                item["body"] = item["body"].replace(change["old_text"], change["new_text"], 1)
            if "title" in args:
                item["title"] = args["title"].strip()
            item["excerpt"] = item["body"][:300]
            item["version"] = str(uuid4())
            result = dict(item)
        elif name == "archive":
            for item_id in args["item_ids"]:
                self.notes[item_id].update(status="archived", collections=[])
            result = {"archived": args["item_ids"]}
        else:
            raise AssertionError(name)
        if self.lose == name:
            self.lose = None
            raise BrainBroError("lost acknowledgement")
        return result


@pytest.fixture
def pair(tmp_path):
    client = FakeClient()
    return client, MemoryStore(client, tmp_path, primary=True)


def save(store, text="Uses uv"):
    assert store.remember("memory", text, explicit=True)["synced"]
    return store.outbox.mapped(fact_key("memory", text))


def error_code(store, code):
    assert store.sync_status()["last_sync_error"] == code.value


def test_status_and_scope(pair):
    client, store = pair
    status = store.status()
    assert status["ready"] and status["authenticated"] and status["collection_verified"]
    assert status["pending"] == 0 and status["collection_id"] == COLLECTION
    client.names = READ
    assert not store.status()["server_writable"]
    client.names = READ | {"list_inbox"}
    assert store.status()["error_code"] == "unscoped_credential"
    client.names = {"search_items"}
    assert store.status()["error_code"] == "unsupported_feature"
    client.names = READ | WRITE
    client.collections = []
    assert store.status()["error_code"] == "collection_mismatch"
    client.collections = [{"id": COLLECTION, "parent": None}, {"id": OTHER, "parent": None}]
    assert store.status()["ready"]
    client.collections[1]["parent"] = COLLECTION
    assert store.status()["ready"]
    client.collections[0]["parent"] = OTHER
    assert store.status()["error_code"] == "invalid_response"


def test_scope_and_bounded_query(pair):
    client, store = pair
    item = client.note("Uses uv", id=NOTE)
    client.note("Archived", status="archived")
    client.note("Weak", score=0.2)
    client.note("Link", kind="link")
    client.note("Other", collections=[{"id": OTHER}])
    assert store.search("x" * 700) == [{"id": NOTE, "title": item["title"], "body": item["body"]}]
    args = next(args for name, args in client.calls if name == "search_items")
    assert "collection_id" not in args and len(args["query"]) == 500
    assert client.calls[-1] == ("get_items", {"ids": [NOTE]})
    assert store.search("   ") == []


def test_capture_is_idempotent_and_readable(pair, tmp_path):
    client, store = pair
    client.lose = "capture"
    result = store.remember("memory", "Uses uv", explicit=True)
    assert result["queued"] and result["pending"] == 1 and result["sync_guidance"]
    assert len(client.notes) == 1
    restored = MemoryStore(client, tmp_path, primary=True)
    sync = restored.sync_status()
    head = sync["pending_head"]
    assert head["operation_id"] == result["operation_id"]
    assert head["attempt_count"] == 1
    assert 0 <= head["last_attempt_seconds_ago"] <= head["age_seconds"]
    assert 0 < head["capture_retry_seconds"] <= 23 * 3600
    assert head["blocked_reason"] is None
    assert "Uses uv" not in json.dumps(sync)
    assert fingerprint("credential\n" + client.settings.token) not in json.dumps(sync)
    offline = recover(tmp_path, client.settings.url, COLLECTION)
    assert offline["pending_head"]["operation_id"] == result["operation_id"]
    assert offline["pending_head"]["blocked_reason"] is None
    assert restored.replay()
    assert restored.sync_status()["pending_head"] is None
    item_id = restored.outbox.mapped(fact_key("memory", "Uses uv"))
    assert client.notes[item_id]["title"] == "Uses uv"
    assert client.notes[item_id]["body"] == "Uses uv"
    assert restored.remember("memory", "Uses uv", explicit=True)["synced"]
    captures = [args for name, args in client.calls if name == "capture"]
    assert len(captures) == 2 and captures[0]["idempotency_key"] == captures[1]["idempotency_key"]
    assert len(client.notes) == 1


@pytest.mark.parametrize("change", ["expired", "rotation", "clock"])
def test_ambiguous_capture_needs_reconciliation(pair, tmp_path, change):
    client, store = pair
    client.lose = "capture"
    assert store.remember("memory", "Uses uv", explicit=True)["queued"]
    with store.outbox.transaction() as db:
        if change == "expired":
            db.execute("UPDATE attempt SET started=?", (time.time() - 24 * 3600,))
        elif change == "clock":
            db.execute("UPDATE attempt SET started=?", (time.time() + 60,))
    if change == "rotation":
        client.settings = replace(client.settings, token="rotated")
    restored = MemoryStore(client, tmp_path, primary=True)
    sync = restored.sync_status()
    assert (
        sync["pending_head"]["blocked_reason"]
        == {
            "expired": "capture_expired",
            "clock": "clock_changed",
            "rotation": "credential_changed",
        }[change]
    )
    assert sync["pending_head"]["capture_retry_seconds"] is None
    assert sync["sync_guidance"]
    with patch.object(client, "tools") as tools:
        assert not restored.replay()
        tools.assert_not_called()
    error_code(restored, ErrorCode.RECONCILIATION_REQUIRED)
    assert len([args for name, args in client.calls if name == "capture"]) == 1
    operation = restored.queue_page(offset=0, limit=1)["items"][0]["operation_id"]
    with pytest.raises(BrainBroError):
        recover(tmp_path, client.settings.url, COLLECTION, acknowledge=operation)
    recover(
        tmp_path,
        client.settings.url,
        COLLECTION,
        confirm_reconciled=True,
        acknowledge=operation,
        item_id=next(iter(client.notes)),
    )
    assert restored.outbox.pending() == 0


def test_edit_preserves_user_changes_and_recovers_lost_reply(pair):
    client, store = pair
    item_id = save(store)
    item = client.notes[item_id]
    item.update(title="User's title", body="Intro\nUses uv\nOutro", version="human-edit")
    client.lose = "edit_note"
    store.replace("memory", "Uses uv", "Uses Ruff")
    assert store.search("uv") == []
    assert not store.replay()
    assert item["body"] == "Intro\nUses Ruff\nOutro"
    assert store.replay()
    assert store.outbox.mapped(fact_key("memory", "Uses Ruff")) == item_id
    assert store.outbox.mapped(fact_key("memory", "Uses uv")) is None
    assert item["title"] == "User's title"
    edits = [args for name, args in client.calls if name == "edit_note"]
    assert len(edits) == 1 and "title" not in edits[0]
    assert store.detail(item_id)["body"] == item["body"]


@pytest.mark.parametrize("lost_reply", [False, True])
def test_replace_updates_generated_title(pair, tmp_path, lost_reply):
    client, store = pair
    item_id = save(store, "Lives in Paris")
    if lost_reply:
        client.lose = "edit_note"
    store.replace("memory", "Lives in Paris", "Lives in Rome")
    assert store.search("Paris") == []
    if lost_reply:
        assert not store.replay()
        assert store.outbox.pending() == 1
        assert store.search("Paris") == []
        store = MemoryStore(client, tmp_path, primary=True)
    assert store.replay()
    assert store.outbox.pending() == 0
    assert store.outbox.mapped(fact_key("memory", "Lives in Rome")) == item_id
    assert store.search("Rome") == [
        {"id": item_id, "title": "Lives in Rome", "body": "Lives in Rome"}
    ]
    assert store.detail(item_id)["title"] == "Lives in Rome"
    assert store.browse(offset=0, limit=1)["items"][0]["title"] == "Lives in Rome"
    edits = [args for name, args in client.calls if name == "edit_note"]
    assert len(edits) == 1 and edits[0]["title"] == "Lives in Rome"


def test_replace_matches_truncated_normalized_title(pair):
    client, store = pair
    old = "x" * 99 + "   old fact"
    new = "Corrected\n\n   fact"
    item_id = save(store, old)
    assert client.notes[item_id]["title"] == "x" * 99
    store.replace("memory", old, new)
    assert store.replay()
    assert client.notes[item_id]["title"] == "Corrected fact"
    assert client.notes[item_id]["body"] == new


def test_edit_cannot_acknowledge_body_without_title(pair):
    client, store = pair
    item_id = save(store, "Lives in Paris")
    original = client.call

    def partial_edit(name, args):
        if name == "edit_note":
            args = {key: value for key, value in args.items() if key != "title"}
        return original(name, args)

    client.call = partial_edit
    store.replace("memory", "Lives in Paris", "Lives in Rome")
    assert not store.replay()
    error_code(store, ErrorCode.RECONCILIATION_REQUIRED)
    assert client.notes[item_id]["body"] == "Lives in Rome"
    assert client.notes[item_id]["title"] == "Lives in Paris"
    assert not store.replay()
    assert store.outbox.pending() == 1
    assert store.search("Paris") == []
    assert len([args for name, args in client.calls if name == "edit_note"]) == 1


def test_lost_edit_reply_does_not_overwrite_later_title(pair, tmp_path):
    client, store = pair
    item_id = save(store)
    client.lose = "edit_note"
    store.replace("memory", "Uses uv", "Uses Ruff")
    assert not store.replay()
    client.notes[item_id].update(title="Renamed by user", version="human-edit")
    restored = MemoryStore(client, tmp_path, primary=True)
    assert not restored.replay()
    error_code(restored, ErrorCode.RECONCILIATION_REQUIRED)
    assert restored.outbox.pending() == 1
    assert client.notes[item_id]["title"] == "Renamed by user"
    assert len([args for name, args in client.calls if name == "edit_note"]) == 1


def test_old_body_only_attempt_requires_reconciliation(pair):
    client, store = pair
    save(store)
    client.fail = "edit_note"
    store.replace("memory", "Uses uv", "Uses Ruff")
    assert not store.replay()
    with store.outbox.transaction() as db:
        raw = db.execute("SELECT plan FROM attempt").fetchone()[0]
        plan = json.loads(raw)
        for key in ("before_title", "after_title", "update_title"):
            del plan[key]
        db.execute("UPDATE attempt SET plan=?", (json.dumps(plan),))
    client.fail = None
    assert not store.replay()
    error_code(store, ErrorCode.RECONCILIATION_REQUIRED)
    assert store.outbox.pending() == 1


@pytest.mark.parametrize("change", ["rewritten", "published", "shared"])
def test_refuses_conflicting_edit(pair, change):
    client, store = pair
    item_id = save(store)
    item = client.notes[item_id]
    if change == "rewritten":
        item["body"] = "Human replaced it"
    elif change == "published":
        item["published_at"] = "today"
    else:
        item["collections"].append({"id": OTHER})
    store.replace("memory", "Uses uv", "Uses Ruff")
    assert not store.replay()
    error_code(store, ErrorCode.RECONCILIATION_REQUIRED)
    assert not any(name == "edit_note" for name, _ in client.calls)


def test_conflict_after_first_edit_attempt(pair):
    client, store = pair
    item_id = save(store)
    client.fail = "edit_note"
    store.replace("memory", "Uses uv", "Uses Ruff")
    assert not store.replay()
    client.fail = None
    client.notes[item_id].update(body="Uses uv and another detail", version="new")
    assert not store.replay()
    error_code(store, ErrorCode.RECONCILIATION_REQUIRED)
    assert client.notes[item_id]["body"] == "Uses uv and another detail"


def test_outage_remove_survives_restart(pair, tmp_path):
    client, store = pair
    item_id = save(store)
    client.fail = "archive"
    assert store.forget("memory", "Uses uv", explicit=True)["queued"]
    client.notes[item_id]["title"] = "Renamed after forget"
    restored = MemoryStore(client, tmp_path, primary=True)
    assert restored.search("uv") == []
    assert restored.browse(offset=0, limit=10)["items"] == []
    with pytest.raises(BrainBroError):
        restored.detail(item_id)
    error_code(restored, ErrorCode.CONNECTION_FAILED)
    client.fail = None
    assert restored.replay()
    assert client.notes[item_id]["status"] == "archived"
    assert restored.outbox.pending() == 0
    assert restored.search("uv") == []


def test_archive_lost_reply_is_not_assumed_success(pair, tmp_path):
    client, store = pair
    item_id = save(store)
    client.lose = "archive"
    assert store.forget("memory", "Uses uv", explicit=True)["queued"]
    assert not store.replay()
    error_code(store, ErrorCode.RECONCILIATION_REQUIRED)
    operation = store.queue_page(offset=0, limit=1)["items"][0]["operation_id"]
    with pytest.raises(BrainBroError):
        recover(tmp_path, client.settings.url, COLLECTION, confirm_reconciled=True)
    recover(
        tmp_path,
        client.settings.url,
        COLLECTION,
        confirm_reconciled=True,
        acknowledge=operation,
        item_id=item_id,
    )
    assert store.outbox.pending() == 0
    assert store.search("uv") == []


def test_empty_archive_response_is_not_an_acknowledgement(pair):
    client, store = pair
    item_id = save(store)
    original = client.call

    def ambiguous(name, args):
        if name == "archive":
            client.notes[item_id]["collections"] = []
            return {"items": []}
        return original(name, args)

    client.call = ambiguous
    assert store.forget("memory", "Uses uv", explicit=True)["queued"]
    assert client.notes[item_id]["status"] == "organized"
    assert store.outbox.pending() == 1
    error_code(store, ErrorCode.RECONCILIATION_REQUIRED)
    assert store.search("uv") == []


@pytest.mark.parametrize("receipt", [[], ["other"], ["duplicate", "duplicate"], None, True])
def test_archive_requires_exact_receipt(pair, receipt):
    client, store = pair
    item_id = save(store)
    original = client.call

    def bad_receipt(name, args):
        if name == "archive":
            return {"archived": receipt}
        return original(name, args)

    client.call = bad_receipt
    assert store.forget("memory", "Uses uv", explicit=True)["queued"]
    assert store.outbox.pending() == 1
    error_code(store, ErrorCode.INVALID_RESPONSE)
    assert store.search("uv") == []
    assert client.notes[item_id]["status"] == "organized"


def test_archive_preserves_human_additions(pair):
    client, store = pair
    item_id = save(store)
    client.notes[item_id]["body"] = "Uses uv and my personal note"
    store.forget("memory", "Uses uv")
    assert not store.replay()
    error_code(store, ErrorCode.RECONCILIATION_REQUIRED)
    assert client.notes[item_id]["status"] == "organized"
    assert store.search("uv") == []


def test_readd_does_not_restore_old_archived_identity(pair):
    client, store = pair
    old_id = save(store)
    assert store.forget("memory", "Uses uv", explicit=True)["synced"]
    new_id = save(store)
    assert new_id != old_id
    client.notes[old_id].update(status="organized", collections=[{"id": COLLECTION}])
    assert [item["id"] for item in store.search("uv")] == [new_id]


def test_readonly_suppresses_known_id(pair, tmp_path):
    client, store = pair
    item_id = save(store)
    client.settings = replace(client.settings, mode="recall-only")
    readonly = MemoryStore(client, tmp_path, primary=True)
    before = len(client.calls)
    assert not readonly.remember("memory", "Other")["synced"]
    with pytest.raises(BrainBroError):
        readonly.remember("memory", "Other", explicit=True)
    readonly.replace("memory", "Uses uv", "Uses Ruff")
    assert not readonly.replay()
    assert readonly.search("uv") == []
    assert not any(name in WRITE for name, _ in client.calls[before:])
    assert client.notes[item_id]["status"] == "organized"


def test_unmapped_forget_never_archives_arbitrary_user_note(pair):
    client, store = pair
    item = client.note("Uses uv")
    assert store.forget("memory", "Uses uv", explicit=True)["synced"]
    assert item["status"] == "organized"
    assert not any(name == "archive" for name, _ in client.calls)


def test_pending_create_and_forget_hide_until_id_is_known(pair, tmp_path):
    client, store = pair
    store.remember("memory", "Uses uv")
    other = MemoryStore(client, tmp_path, primary=True)
    started, release = threading.Event(), threading.Event()
    original = client.call

    def delayed(name, args):
        if name == "capture":
            started.set()
            assert release.wait(5)
        return original(name, args)

    client.call = delayed
    worker = threading.Thread(target=store.replay)
    worker.start()
    try:
        assert started.wait(5)
        assert not other.replay()
        store.forget("memory", "Uses uv")
        with pytest.raises(BrainBroError):
            store.search("uv")
    finally:
        release.set()
        worker.join(5)
    assert not worker.is_alive()
    assert store.search("uv") == []
    assert store.replay()
    assert store.outbox.pending() == 0


def test_readonly_forget_during_unacknowledged_capture(pair, tmp_path):
    client, store = pair
    client.lose = "capture"
    store.remember("memory", "Uses uv", explicit=True)
    client.settings = replace(client.settings, mode="recall-only")
    reader = MemoryStore(client, tmp_path, primary=True)
    reader.forget("memory", "Uses uv")
    with pytest.raises(BrainBroError):
        reader.search("uv")
    assert store.replay()
    assert reader.search("uv") == []


def test_legacy_queue_preserved_not_replayed(pair, tmp_path):
    client, _ = pair
    home = tmp_path / "legacy"
    directory = home / "brainbro-memory"
    directory.mkdir(parents=True, mode=0o700)
    scope = fingerprint(client.settings.url + "\n" + COLLECTION)
    path = directory / (scope + ".sqlite3")
    operation = str(uuid4())
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            "CREATE TABLE queue (seq INTEGER PRIMARY KEY AUTOINCREMENT, "
            "operation TEXT UNIQUE NOT NULL, payload TEXT NOT NULL, unhide TEXT)"
        )
        payload = {"action": "add", "target": "memory", "text": "Legacy fact"}
        db.execute("INSERT INTO queue VALUES (1, ?, ?, NULL)", (operation, json.dumps(payload)))
    path.chmod(0o600)
    migrated = MemoryStore(client, home, primary=True)
    assert migrated.sync_status()["migration_required"]
    head = migrated.sync_status()["pending_head"]
    assert head["blocked_reason"] == "legacy_protocol" and head["age_seconds"] is None
    assert head["attempt_count"] is None
    assert not migrated.replay()
    assert not client.calls
    with pytest.raises(BrainBroError):
        migrated.search("legacy")
    assert migrated.queue_page(offset=0, limit=1)["items"][0]["operation_id"] == operation
    remote_id = client.note("Legacy fact")["id"]
    recover(
        home,
        client.settings.url,
        COLLECTION,
        confirm_reconciled=True,
        acknowledge=operation,
        item_id=remote_id,
    )
    assert recover(home, client.settings.url, COLLECTION, confirm_reconciled=True)["pending"] == 0
    assert migrated.outbox.mapped(fact_key("memory", "Legacy fact")) == remote_id


def test_nonprimary_does_not_replay(pair, tmp_path):
    client, store = pair
    store.remember("memory", "Uses uv")
    child = MemoryStore(client, tmp_path, primary=False)
    assert not child.replay()
    assert child.outbox.pending() == 1 and not client.calls


def test_status_unavailable_and_invalid_memory(pair):
    client, store = pair
    client.fail = "list_collections"
    status = store.status()
    assert not status["connected"] and not status["reachable"]
    assert status["authenticated"] is None
    assert status["latency_ms"] >= 0 and "offline" not in json.dumps(status)
    with pytest.raises(BrainBroError):
        store.remember("memory", "")
    with pytest.raises(BrainBroError):
        store.remember("unknown", "valid text")


@pytest.mark.parametrize("fields", [{"id": "bad"}, {"title": None}, {"score": float("nan")}])
def test_malformed_search_response(pair, fields):
    client, store = pair
    client.note("Broken", **fields)
    with pytest.raises(BrainBroError):
        store.search("bad")


def test_browse_detail_stats(pair):
    client, store = pair
    note = client.note("x" * 500)
    client.note("Link", kind="link")
    page = store.browse(offset=0, limit=1)
    assert page["next_offset"] == 1 and page["items"][0]["body"] == "x" * 300
    assert store.browse(offset=1, limit=1)["items"] == []
    assert store.detail(note["id"])["body"] == note["body"]
    assert store.stats()["remote_organized_items"] == 2
    with pytest.raises(BrainBroError):
        store.detail(str(uuid4()))


def test_failed_local_remove_blocks_recall_across_instances(pair, tmp_path):
    client, store = pair

    @contextmanager
    def failed_transaction():
        raise BrainBroError("disk full", code=ErrorCode.LOCAL_STATE_UNAVAILABLE)
        yield

    with patch.object(store.outbox, "transaction", failed_transaction):
        with pytest.raises(BrainBroError):
            store.forget("memory", "Uses uv")
    restored = MemoryStore(client, tmp_path, primary=False)
    assert restored.sync_status()["recall_blocked"] and not restored.status()["ready"]
    before = len(client.calls)
    with pytest.raises(BrainBroError):
        restored.search("uv")
    assert len(client.calls) == before
    store.forget("memory", "Uses uv")
    args = (tmp_path, client.settings.url, COLLECTION)
    with pytest.raises(BrainBroError):
        recover(*args, confirm_reconciled=True)
    assert store.replay()
    assert recover(*args) == {"recall_blocked": True, "pending": 0}
    assert recover(*args, confirm_reconciled=True) == {"recall_blocked": False, "pending": 0}


def test_missing_or_malformed_guard_fails_closed(pair, tmp_path):
    client, store = pair
    store.outbox.guard_path.write_bytes(b"invalid")
    with pytest.raises(BrainBroError):
        store.search("uv")
    store.outbox.guard_path.unlink()
    restored = MemoryStore(client, tmp_path, primary=False)
    assert restored.sync_status()["recall_blocked"]
    with pytest.raises(BrainBroError):
        restored.search("uv")
    with pytest.raises(BrainBroError):
        recover(tmp_path, client.settings.url, COLLECTION)


def test_guard_blocks_in_flight_response(pair):
    client, store = pair
    original = client.call

    def block(name, args):
        response = original(name, args)
        if name == "search_items":
            store.block_recall()
        return response

    client.call = block
    with pytest.raises(BrainBroError):
        store.search("uv")


def test_queue_metadata_and_pagination(pair):
    _, store = pair
    store.remember("memory", "First private value")
    store.forget("user", "Second private value")
    page = store.queue_page(offset=0, limit=1)
    assert page["next_offset"] == 1 and page["items"][0]["action"] == "add"
    assert "private value" not in json.dumps(page)
    page = store.queue_page(offset=1, limit=1)
    assert page["items"][0]["target"] == "user" and page["next_offset"] is None
    assert page["items"][0]["blocked_reason"] == "user_profile"


def test_sync_status_redacts_unrecognized_local_data(pair):
    _, store = pair
    store.remember("memory", "private note")
    with store.outbox.transaction() as db:
        db.execute("UPDATE queue SET last_error='private details'")
    assert "private" not in json.dumps(store.sync_status())
    with store.outbox.transaction() as db:
        db.execute("UPDATE queue SET operation='private details'")
    status = store.sync_status()
    assert status["last_sync_error"] == "local_state_unavailable"
    assert status["pending_head"] is None and "private details" not in json.dumps(status)


def test_lost_database_with_surviving_guard_blocks_recall(pair, tmp_path):
    client, store = pair
    store.outbox.path.unlink()
    restored = MemoryStore(client, tmp_path, primary=False)
    assert restored.sync_status()["recall_blocked"]
    with pytest.raises(BrainBroError):
        restored.search("uv")


def test_multi_collection_search_and_fixed_default_destination(pair):
    client, store = pair
    child = str(uuid4())
    client.collections = [
        {"id": OTHER, "parent": None},
        {"id": child, "parent": COLLECTION},
        {"id": COLLECTION, "parent": None},
    ]
    assert store.api.discover_default() == min(COLLECTION, OTHER)
    allowed = client.note("Another authorized collection", collections=[{"id": OTHER}])
    descendant = client.note("Nested collection", collections=[{"id": child}])
    client.note("Outside the token", collections=[{"id": str(uuid4())}])
    assert {item["id"] for item in store.search("collection")} == {allowed["id"], descendant["id"]}
    managed_id = save(store, "Managed fact")
    capture = next(args for name, args in client.calls if name == "capture")
    assert capture["collection_id"] == COLLECTION
    # Do not mutate a managed note shared into another authorized root.
    client.notes[managed_id]["collections"].append({"id": OTHER})
    store.forget("memory", "Managed fact")
    assert not store.replay()
    error_code(store, ErrorCode.RECONCILIATION_REQUIRED)


def test_revoked_default_does_not_redirect_pending_writes(pair):
    client, store = pair
    store.remember("memory", "Pending fact")
    client.collections = [{"id": OTHER, "parent": None}]
    assert store.status()["error_code"] == "collection_mismatch"
    assert not store.replay()
    assert store.sync_status()["pending"] == 1
    assert not any(name == "capture" for name, _ in client.calls)


def test_discovery_requires_scoped_nonempty_collections(pair):
    client, store = pair
    client.collections = []
    with pytest.raises(BrainBroError) as error:
        store.api.discover_default()
    assert error.value.code == ErrorCode.COLLECTION_MISMATCH
    client.names |= {"list_inbox"}
    with pytest.raises(BrainBroError) as error:
        store.api.discover_default()
    assert error.value.code == ErrorCode.UNSCOPED_CREDENTIAL


def test_explicit_update_requires_managed_fact_and_keeps_uuid(pair):
    client, store = pair
    with pytest.raises(BrainBroError):
        store.replace("memory", "Missing fact", "New fact", explicit=True)
    assert store.outbox.pending() == 0
    item_id = save(store)
    with pytest.raises(BrainBroError):
        store.replace("memory", "Uses uv", "Uses uv", explicit=True)
    result = store.replace("memory", "Uses uv", "Uses Ruff", explicit=True)
    assert result["synced"]
    assert store.outbox.mapped(fact_key("memory", "Uses Ruff")) == item_id
    assert client.notes[item_id]["body"] == "Uses Ruff"


def test_explicit_update_stays_queued_offline(pair):
    client, store = pair
    item_id = save(store)
    client.fail = "list_collections"
    result = store.replace("memory", "Uses uv", "Uses Ruff", explicit=True)
    assert result["queued"] and not result["synced"]
    client.fail = None
    assert store.replay()
    assert store.outbox.mapped(fact_key("memory", "Uses Ruff")) == item_id


def test_legacy_user_writes_are_not_replayed(pair):
    client, store = pair
    store.remember("user", "Previously queued private user profile")
    assert not store.replay()
    assert store.outbox.pending() == 1
    error_code(store, ErrorCode.RECONCILIATION_REQUIRED)
    assert not any(name == "capture" for name, _ in client.calls)
