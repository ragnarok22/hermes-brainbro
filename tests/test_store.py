import json
import sqlite3
import tempfile
import threading
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from brainbro_memory.client import BrainBroError, ErrorCode
from brainbro_memory.outbox import fingerprint
from brainbro_memory.recovery import recover
from brainbro_memory.store import MemoryStore, memory_title

COLLECTION = str(uuid4())
NOTE = str(uuid4())


class FakeClient:
    def __init__(self, mode="read-write"):
        self.settings = SimpleNamespace(
            url="https://brainbro.invalid/api/mcp", collection_id=COLLECTION, limit=5, mode=mode
        )
        self.calls = []
        self.failed = False
        self.notes = []
        self.receipts = {}

    def call(self, name, args):
        self.calls.append((name, args))
        if name == "memory_status":
            return {"contract": 1, "collection_id": COLLECTION, "writable": True}
        if name == "memory_search":
            return {"items": self.notes}
        if name == "memory_apply":
            if self.failed:
                raise BrainBroError("offline", code=ErrorCode.CONNECTION_FAILED)
            operation = args["operation_id"]
            self.receipts.setdefault(operation, {"applied": True, "id": NOTE, "archived": True})
            return self.receipts[operation]
        raise AssertionError(name)


class StoreTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = temp.name
        self.client = FakeClient()
        self.store = MemoryStore(self.client, self.home, primary=True)
        self.client.notes = [
            {"id": NOTE, "title": memory_title("memory", "Uses uv"), "body": "Uses uv"}
        ]

    def test_status(self):
        status = self.store.status()
        self.assertTrue(status["ready"])
        self.assertTrue(status["authenticated"])
        self.assertTrue(status["collection_verified"])
        self.assertEqual(status["collection_id"], COLLECTION)
        self.assertEqual(status["pending"], 0)

    def test_scope_and_bounded_query(self):
        self.assertEqual(self.store.search("x" * 700)[0]["id"], NOTE)
        name, args = self.client.calls[-1]
        self.assertEqual(name, "memory_search")
        self.assertEqual(args["collection_id"], COLLECTION)
        self.assertEqual(len(args["query"]), 500)

    def test_outage_remove_survives_restart(self):
        self.client.failed = True
        result = self.store.forget("memory", "Uses uv", explicit=True)
        self.assertTrue(result["queued"])
        self.assertEqual(self.store.search("uv"), [])
        first = self.client.calls[0][1]["operation_id"]
        restored = MemoryStore(self.client, self.home, primary=True)
        self.assertEqual(restored.search("uv"), [])
        status = restored.status()
        self.assertEqual(status["last_sync_error"], "connection_failed")
        self.assertTrue(status["last_sync_failed"])
        self.client.failed = False
        self.assertTrue(restored.replay())
        self.assertEqual(self.client.calls[-1][1]["operation_id"], first)
        status = restored.status()
        self.assertEqual(status["pending"], 0)
        self.assertIsNone(status["last_sync_error"])
        self.assertEqual(restored.search("uv"), [])

    def test_upgrade_preserves_pending_operation_id(self):
        previous_home = Path(self.home) / "previous"
        directory = previous_home / "brainbro-memory"
        directory.mkdir(parents=True, mode=0o700)
        scope = fingerprint(self.client.settings.url + "\n" + COLLECTION)
        path = directory / (scope + ".sqlite3")
        operation = str(uuid4())
        payload = {"action": "add", "target": "memory", "text": "Uses uv"}
        db = sqlite3.connect(path)
        with db:
            db.execute(
                "CREATE TABLE queue (seq INTEGER PRIMARY KEY AUTOINCREMENT, "
                "operation TEXT UNIQUE NOT NULL, payload TEXT NOT NULL, unhide TEXT)"
            )
            db.execute("INSERT INTO queue VALUES (1, ?, ?, NULL)", (operation, json.dumps(payload)))
        db.close()
        path.chmod(0o600)

        restored = MemoryStore(self.client, previous_home, primary=True)
        self.assertTrue(restored.replay())
        self.assertEqual(self.client.calls[-1][1]["operation_id"], operation)
        self.assertEqual(restored.outbox.pending(), 0)

    def test_readd_clears_only_after_ack(self):
        self.store.forget("memory", "Uses uv", explicit=True)
        self.assertEqual(self.store.search("uv"), [])
        self.client.failed = True
        self.store.remember("memory", "Uses uv", explicit=True)
        self.assertEqual(self.store.search("uv"), [])
        self.client.failed = False
        self.store.replay()
        self.assertEqual(len(self.store.search("uv")), 1)

    def test_later_remove_wins(self):
        self.store.remember("memory", "Uses uv")
        self.store.forget("memory", "Uses uv")
        self.store.replay()
        self.assertEqual(self.store.search("uv"), [])
        self.store.replay()
        self.assertEqual(self.store.outbox.pending(), 0)

    def test_readonly(self):
        client = FakeClient("recall-only")
        store = MemoryStore(client, self.home, primary=True)
        client.notes = self.client.notes
        self.assertFalse(store.remember("memory", "Uses uv")["synced"])
        with self.assertRaises(BrainBroError):
            store.remember("memory", "Uses uv", explicit=True)
        store.replace("memory", "Uses uv", "Uses Ruff")
        store.replay()
        self.assertEqual(store.search("uv"), [])
        self.assertFalse(any(name == "memory_apply" for name, _ in client.calls))

    def test_malformed_response_fails_closed(self):
        self.client.notes = [{"id": "bad", "title": "bad", "body": "bad"}]
        with self.assertRaises(BrainBroError):
            self.store.search("bad")

    def test_nonprimary_does_not_replay(self):
        self.store.remember("memory", "Uses uv")
        child = MemoryStore(self.client, self.home, primary=False)
        child.replay()
        self.assertEqual(child.outbox.pending(), 1)
        self.assertEqual(self.client.calls, [])

    def test_native_remove_is_immediate_while_network_is_busy(self):
        self.store.remember("memory", "Uses uv")
        self.client.failed = True
        self.store.replay()
        self.client.failed = False
        other = MemoryStore(self.client, self.home, primary=True)
        started = threading.Event()
        release = threading.Event()
        original = self.client.call

        def delayed(name, args):
            if name == "memory_apply":
                started.set()
                assert release.wait(5)
            return original(name, args)

        self.client.call = delayed
        worker = threading.Thread(target=self.store.replay)
        worker.start()
        try:
            self.assertTrue(started.wait(5))
            self.assertFalse(other.replay())
            self.assertEqual(other.status()["last_sync_error"], "connection_failed")
            self.store.forget("memory", "Uses uv")
            self.assertEqual(self.store.search("uv"), [])
            self.assertEqual(self.store.outbox.pending(), 2)
        finally:
            release.set()
            worker.join(5)
        self.assertFalse(worker.is_alive())
        self.assertEqual(self.store.search("uv"), [])
        self.assertEqual(self.store.outbox.pending(), 1)
        attempts = [
            args["operation_id"] for name, args in self.client.calls if name == "memory_apply"
        ]
        self.assertEqual(len(attempts), 2)
        self.assertEqual(attempts[0], attempts[1])

    def test_status_unavailable_and_empty_query(self):
        original = self.client.call

        def unavailable(name, args):
            if name == "memory_status":
                raise BrainBroError("private detail", code=ErrorCode.CONNECTION_FAILED)
            return original(name, args)

        self.client.call = unavailable
        status = self.store.status()
        self.assertFalse(status["connected"])
        self.assertFalse(status["reachable"])
        self.assertIsNone(status["authenticated"])
        self.assertEqual(status["collection_id"], COLLECTION)
        self.assertGreaterEqual(status["latency_ms"], 0)
        self.assertNotIn("private detail", json.dumps(status))
        self.assertEqual(self.store.search("   "), [])

    def test_reject_invalid_memory(self):
        with self.assertRaises(BrainBroError):
            self.store.remember("memory", "")
        with self.assertRaises(BrainBroError):
            self.store.remember("unknown", "valid text")

    def test_reject_invalid_search_result(self):
        self.client.notes = [None]
        with self.assertRaises(BrainBroError):
            self.store.search("uv")
        self.client.notes = [{"id": NOTE, "title": None, "body": "text"}]
        with self.assertRaises(BrainBroError):
            self.store.search("uv")

    def test_failed_local_remove_blocks_recall_across_instances(self):
        @contextmanager
        def failed_transaction():
            raise BrainBroError("disk full", code=ErrorCode.LOCAL_STATE_UNAVAILABLE)
            yield

        with patch.object(self.store.outbox, "transaction", failed_transaction):
            with self.assertRaises(BrainBroError):
                self.store.forget("memory", "Uses uv")
        restored = MemoryStore(self.client, self.home, primary=False)
        self.assertTrue(restored.sync_status()["recall_blocked"])
        self.assertFalse(restored.status()["ready"])
        before = len(self.client.calls)
        with self.assertRaises(BrainBroError) as error:
            restored.search("uv")
        self.assertEqual(error.exception.code, ErrorCode.RECALL_BLOCKED)
        self.assertEqual(len(self.client.calls), before)
        self.store.block_recall()
        self.store.forget("memory", "Uses uv")
        self.assertTrue(restored.outbox.recall_blocked())
        args = (self.home, self.client.settings.url, COLLECTION)
        with self.assertRaises(BrainBroError):
            recover(*args, confirm_reconciled=True)
        self.store.replay()
        self.assertEqual(recover(*args), {"recall_blocked": True, "pending": 0})
        self.assertEqual(
            recover(*args, confirm_reconciled=True), {"recall_blocked": False, "pending": 0}
        )
        self.assertEqual(restored.search("uv"), [])

    def test_missing_or_malformed_guard_fails_closed(self):
        self.store.outbox.guard_path.write_bytes(b"invalid")
        with self.assertRaises(BrainBroError):
            self.store.search("uv")
        self.store.outbox.guard_path.unlink()
        with self.assertRaises(BrainBroError):
            self.store.search("uv")
        restored = MemoryStore(self.client, self.home, primary=False)
        self.assertTrue(restored.sync_status()["recall_blocked"])
        with self.assertRaises(BrainBroError):
            restored.search("uv")
        with self.assertRaises(BrainBroError):
            recover(self.home, self.client.settings.url, COLLECTION)

    def test_guard_blocks_in_flight_search_response(self):
        original = self.client.call

        def block_during_search(name, args):
            result = original(name, args)
            if name == "memory_search":
                self.store.block_recall()
            return result

        self.client.call = block_during_search
        with self.assertRaises(BrainBroError):
            self.store.search("uv")

    def test_queue_metadata_and_pagination(self):
        self.store.remember("memory", "First private value")
        self.store.forget("user", "Second private value")
        page = self.store.queue_page(offset=0, limit=1)
        self.assertEqual(page["next_offset"], 1)
        self.assertEqual(page["items"][0]["action"], "add")
        self.assertNotIn("private value", json.dumps(page))
        page = self.store.queue_page(offset=1, limit=1)
        self.assertEqual(page["items"][0]["target"], "user")
        self.assertIsNone(page["next_offset"])

    def test_lost_database_with_surviving_guard_blocks_recall(self):
        self.store.forget("memory", "Uses uv")
        self.store.outbox.path.unlink()
        restored = MemoryStore(self.client, self.home, primary=False)
        self.assertTrue(restored.sync_status()["recall_blocked"])
        with self.assertRaises(BrainBroError):
            restored.search("uv")
