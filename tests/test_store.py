import unittest
from types import SimpleNamespace

from brainbro_memory.client import BrainBroError
from brainbro_memory.store import MemoryStore, memory_body, memory_title

COLLECTION = "00000000-0000-0000-0000-000000000001"
OTHER = "00000000-0000-0000-0000-000000000002"
NOTE = "00000000-0000-0000-0000-000000000003"


def note(text="Uses uv", collection=COLLECTION, status="organized"):
    return {
        "id": NOTE,
        "kind": "note",
        "status": status,
        "title": memory_title("memory", text),
        "body": memory_body(text),
        "collections": [{"id": collection}],
        "version": "v1",
    }


class FakeClient:
    settings = SimpleNamespace(collection_id=COLLECTION, limit=5)

    def __init__(self, items=None):
        self.items = items or []
        self.calls = []

    def call(self, name, args):
        self.calls.append((name, args))
        if name == "search_items":
            return {"items": self.items}
        if name == "get_items":
            items = [item for item in self.items if item["id"] in args["ids"]]
            found = {item["id"] for item in items}
            return {"items": items, "missing": [id_ for id_ in args["ids"] if id_ not in found]}
        if name == "get_item":
            return self.items[0]
        if name == "capture":
            created = note(args["text"].removesuffix(memory_body("")))
            created.update(title=args["title"], body=args["text"])
            self.items.append(created)
            return created
        if name == "edit_note":
            item = self.items[0]
            item.update(title=args["title"], body=args["body"], version="v2")
            return item
        if name == "archive":
            self.items[0]["status"] = "archived"
            return {"items": [self.items[0]]}
        raise AssertionError(name)


class StoreTests(unittest.TestCase):
    def test_scope_and_archive(self):
        client = FakeClient([note(collection=OTHER), note(status="archived")])
        self.assertEqual(MemoryStore(client).search("uv"), [])
        self.assertEqual([name for name, _ in client.calls], ["search_items"])

    def test_recheck_scope_on_full_read(self):
        client = FakeClient([note()])
        original = client.call

        def call(name, args):
            if name == "get_items":
                return {"items": [note(collection=OTHER)]}
            return original(name, args)

        client.call = call
        self.assertEqual(MemoryStore(client).search("uv"), [])

    def test_recall_and_bounded_query(self):
        client = FakeClient([note()])
        items = MemoryStore(client).search("x" * 700)
        self.assertEqual(items[0]["id"], NOTE)
        self.assertEqual(len(client.calls[0][1]["query"]), 500)

    def test_remember_deduplicates(self):
        client = FakeClient()
        store = MemoryStore(client)
        self.assertEqual(store.remember("memory", "Uses uv"), NOTE)
        self.assertEqual(store.remember("memory", "Uses uv"), NOTE)
        self.assertEqual(sum(name == "capture" for name, _ in client.calls), 1)

    def test_deleted_cached_note_can_be_saved_again(self):
        client = FakeClient()
        store = MemoryStore(client)
        store.remember("memory", "Uses uv")
        client.items.clear()
        original = client.call

        def call(name, args):
            result = original(name, args)
            if name == "capture":
                result["id"] = "00000000-0000-0000-0000-000000000004"
            return result

        client.call = call
        self.assertEqual(
            store.remember("memory", "Uses uv"), "00000000-0000-0000-0000-000000000004"
        )
        self.assertEqual(sum(name == "capture" for name, _ in client.calls), 2)

    def test_cached_note_remote_error_does_not_capture(self):
        client = FakeClient()
        store = MemoryStore(client)
        store.remember("memory", "Uses uv")
        original = client.call

        def call(name, args):
            if name == "get_items":
                raise BrainBroError("BrainBro rejected get_items.")
            return original(name, args)

        client.call = call
        with self.assertRaises(BrainBroError):
            store.remember("memory", "Uses uv")
        self.assertEqual(sum(name == "capture" for name, _ in client.calls), 1)
        client.call = original
        self.assertEqual(store.remember("memory", "Uses uv"), NOTE)
        self.assertEqual(sum(name == "capture" for name, _ in client.calls), 1)

    def test_malformed_cached_note_response_does_not_capture(self):
        client = FakeClient()
        store = MemoryStore(client)
        store.remember("memory", "Uses uv")
        original = client.call

        def call(name, args):
            if name == "get_items":
                return {"items": [], "missing": []}
            return original(name, args)

        client.call = call
        with self.assertRaises(BrainBroError):
            store.remember("memory", "Uses uv")
        self.assertEqual(sum(name == "capture" for name, _ in client.calls), 1)

    def test_replace_uses_version(self):
        client = FakeClient([note()])
        MemoryStore(client).replace("memory", "Uses uv", "Uses Ruff")
        edit = next(args for name, args in client.calls if name == "edit_note")
        self.assertEqual(edit["version"], "v1")
        self.assertEqual(edit["body"], memory_body("Uses Ruff"))

    def test_forget_archives(self):
        client = FakeClient([note()])
        store = MemoryStore(client)
        self.assertTrue(store.forget("memory", "Uses uv"))
        self.assertEqual(store.search("uv"), [])

    def test_never_edits_published_note(self):
        item = note()
        item["published_at"] = "2026-01-01"
        client = FakeClient([item])
        self.assertFalse(MemoryStore(client).forget("memory", "Uses uv"))
        self.assertNotIn("archive", [name for name, _ in client.calls])
