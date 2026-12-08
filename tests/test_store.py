import tempfile
import threading
import unittest
from types import SimpleNamespace
from uuid import uuid4

from brainbro_memory.client import BrainBroError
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
                raise BrainBroError("offline")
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
        self.assertTrue(self.store.status()["ready"])
        self.assertEqual(self.store.status()["pending"], 0)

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
        self.client.failed = False
        restored.replay()
        self.assertEqual(self.client.calls[-1][1]["operation_id"], first)
        self.assertEqual(restored.outbox.pending(), 0)
        self.assertEqual(restored.search("uv"), [])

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
            self.store.forget("memory", "Uses uv")
            self.assertEqual(self.store.search("uv"), [])
            self.assertEqual(self.store.outbox.pending(), 2)
        finally:
            release.set()
            worker.join(5)
        self.assertFalse(worker.is_alive())
        self.assertEqual(self.store.search("uv"), [])
        self.assertEqual(self.store.outbox.pending(), 1)


    def test_status_unavailable_and_empty_query(self):
        original = self.client.call

        def unavailable(name, args):
            if name == "memory_status":
                raise BrainBroError("offline")
            return original(name, args)

        self.client.call = unavailable
        self.assertFalse(self.store.status()["connected"])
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
