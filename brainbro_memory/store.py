"""Collection-scoped memory operations using existing BrainBro MCP tools."""

import hashlib
import threading
from collections import OrderedDict
from uuid import UUID

from .client import BrainBroError

MAX_MEMORY_CHARS = 4000
MAX_RECALL_CHARS = 6000
SEARCH_LIMIT = 50
PROVENANCE = "\n\nSaved from a conversation in Hermes Agent."
PREFIX = "Hermes memory"


def normalize_query(query):
    return " ".join(query.split())[:500]


def memory_body(text):
    return text.strip() + PROVENANCE


def memory_title(target, text):
    digest = hashlib.sha256(text.strip().encode("utf-8")).hexdigest()[:16]
    snippet = " ".join(text.split())[:75]
    return f"{PREFIX} ({target}, {digest}): {snippet}"


def valid_id(value):
    try:
        return str(UUID(value))
    except (AttributeError, ValueError, TypeError):
        return None


class MemoryStore:
    def __init__(self, client):
        self.client = client
        self.settings = client.settings
        self._write_lock = threading.Lock()
        self._recent = OrderedDict()

    def _allowed(self, item):
        return (
            isinstance(item, dict)
            and item.get("kind") == "note"
            and item.get("status") != "archived"
            and valid_id(item.get("id")) is not None
            and isinstance(item.get("collections"), list)
            and any(
                isinstance(collection, dict)
                and collection.get("id") == self.settings.collection_id
                for collection in item.get("collections", [])
            )
        )

    def _candidates(self, query):
        query = normalize_query(query)
        if not query:
            return []
        result = self.client.call("search_items", {"query": query, "limit": SEARCH_LIMIT})
        return [item for item in result.get("items", []) if self._allowed(item)]

    def search(self, query):
        candidates = self._candidates(query)[: self.settings.limit]
        if not candidates:
            return []
        result = self.client.call("get_items", {"ids": [item["id"] for item in candidates]})
        output = []
        remaining = MAX_RECALL_CHARS
        for item in result.get("items", []):
            if not self._allowed(item):
                continue
            title = str(item.get("title") or "")[:200]
            body = str(item.get("body") or "")[: min(2000, max(0, remaining - len(title)))]
            remaining -= len(title) + len(body)
            output.append({"id": item["id"], "title": title, "body": body})
            if remaining <= 200:
                break
        return output

    def _find(self, target, text):
        title = memory_title(target, text)
        body = memory_body(text)
        cached = self._recent.get(title)
        if cached:
            # get_items reports missing IDs explicitly. Unlike get_item, it lets
            # us distinguish a deleted note from a permission or transport error.
            result = self.client.call("get_items", {"ids": [cached]})
            items = result.get("items")
            missing = result.get("missing")
            if not isinstance(items, list) or not isinstance(missing, list):
                raise BrainBroError("Invalid BrainBro cached-note response.")
            if missing == [cached] and not items:
                self._recent.pop(title, None)
            elif (
                not missing
                and len(items) == 1
                and isinstance(items[0], dict)
                and items[0].get("id") == cached
            ):
                if self._matches(items[0], title, body):
                    return items[0]
                self._recent.pop(title, None)
            else:
                raise BrainBroError("Invalid BrainBro cached-note response.")
        candidates = [item for item in self._candidates(title) if item.get("title") == title]
        if not candidates:
            return None
        result = self.client.call("get_items", {"ids": [item["id"] for item in candidates]})
        matches = [item for item in result.get("items", []) if self._matches(item, title, body)]
        if len(matches) > 1:
            raise BrainBroError("Ambiguous BrainBro memory; resolve duplicates in the app.")
        return matches[0] if matches else None

    def _matches(self, item, title, body):
        return (
            self._allowed(item)
            and not item.get("published_at")
            and item.get("title") == title
            and item.get("body") == body
        )

    def _cache(self, title, item):
        self._recent[title] = item["id"]
        self._recent.move_to_end(title)
        if len(self._recent) > 256:
            self._recent.popitem(last=False)

    def remember(self, target, text):
        text = text.strip()
        if not text or len(text) > MAX_MEMORY_CHARS:
            raise BrainBroError("Memory must contain 1–4000 characters.")
        with self._write_lock:
            existing = self._find(target, text)
            if existing:
                return existing["id"]
            title = memory_title(target, text)
            item = self.client.call(
                "capture",
                {
                    "kind": "note",
                    "title": title,
                    "text": memory_body(text),
                    "collection_id": self.settings.collection_id,
                },
            )
            if not self._matches(item, title, memory_body(text)):
                raise BrainBroError("BrainBro capture could not be verified.")
            self._cache(title, item)
            return item["id"]

    def replace(self, target, previous, text):
        if not text.strip() or len(text.strip()) > MAX_MEMORY_CHARS:
            raise BrainBroError("Memory must contain 1–4000 characters.")
        with self._write_lock:
            item = self._find(target, previous)
            if not item or not item.get("version"):
                raise BrainBroError("Previous memory could not be verified.")
            title = memory_title(target, text)
            updated = self.client.call(
                "edit_note",
                {
                    "id": item["id"],
                    "version": item["version"],
                    "title": title,
                    "body": memory_body(text),
                },
            )
            if not self._matches(updated, title, memory_body(text)):
                raise BrainBroError("BrainBro edit could not be verified.")
            self._recent.pop(memory_title(target, previous), None)
            self._cache(title, updated)

    def forget(self, target, text):
        with self._write_lock:
            item = self._find(target, text)
            if not item:
                return False
            # Archive is not deletion; archived notes never enter recall.
            result = self.client.call("archive", {"item_ids": [item["id"]]})
            if not any(
                isinstance(note, dict)
                and note.get("id") == item["id"]
                and note.get("status") == "archived"
                for note in result.get("items", [])
            ):
                raise BrainBroError("BrainBro archive could not be verified.")
            self._recent.pop(memory_title(target, text), None)
            return True
