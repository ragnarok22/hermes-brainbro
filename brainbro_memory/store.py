"""Scoped BrainBro contract; native Hermes memory remains authoritative."""

import hashlib
import logging
import time
from uuid import UUID

from .client import BrainBroError
from .outbox import Outbox, fingerprint

logger = logging.getLogger(__name__)
MAX_MEMORY_CHARS = 4000
MAX_RECALL_CHARS = 6000
PROVENANCE = "\n\nSaved from a conversation in Hermes Agent."


def normalize_query(query):
    return " ".join(query.split())[:500]


def memory_title(target, text):
    digest = hashlib.sha256(text.strip().encode("utf-8")).hexdigest()[:16]
    snippet = " ".join(text.split())[:75]
    return f"Hermes memory ({target}, {digest}): {snippet}"


def checked_text(text):
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= MAX_MEMORY_CHARS:
        raise BrainBroError("Memory must contain 1–4000 characters.")
    return text.strip()


class MemoryStore:
    def __init__(self, client, home, *, primary):
        self.client = client
        self.settings = client.settings
        self.writable = primary and self.settings.mode == "read-write"
        self.outbox = Outbox(home, self.settings)
        self.last_sync_failed = False

    def _call(self, name, arguments):
        return self.client.call(name, {"collection_id": self.settings.collection_id, **arguments})

    def status(self):
        start = time.monotonic()
        local = {
            "mode": self.settings.mode,
            "writes_enabled": self.writable,
            "pending": self.outbox.pending(),
            "last_sync_failed": self.last_sync_failed,
        }
        try:
            status = self._call("memory_status", {})
            if (
                status.get("contract") != 1
                or status.get("collection_id") != self.settings.collection_id
                or not isinstance(status.get("writable"), bool)
            ):
                raise BrainBroError("Unsupported scoped memory contract.")
        except BrainBroError:
            return {
                **local,
                "connected": False,
                "error": "Scoped credential or backend unavailable.",
            }
        return {
            **local,
            "connected": True,
            "server_writable": status["writable"],
            "ready": not self.writable or status["writable"],
            "latency_ms": round((time.monotonic() - start) * 1000),
        }

    def search(self, query):
        query = normalize_query(query)
        if not query:
            return []
        result = self._call("memory_search", {"query": query, "limit": self.settings.limit})
        items = result.get("items")
        if not isinstance(items, list) or len(items) > self.settings.limit:
            raise BrainBroError("Invalid scoped search response.")
        notes = []
        for item in items:
            if not isinstance(item, dict):
                raise BrainBroError("Invalid scoped note.")
            try:
                item_id = str(UUID(item["id"]))
                title, body = item["title"], item["body"]
                if not isinstance(title, str) or not isinstance(body, str):
                    raise ValueError
            except (KeyError, TypeError, ValueError, AttributeError):
                raise BrainBroError("Invalid scoped note.") from None
            notes.append({"id": item_id, "title": title, "body": body})
        remaining = MAX_RECALL_CHARS
        output = []
        for note in self.outbox.filter_visible(notes):
            title = note["title"][:200]
            body = note["body"][: min(2000, max(0, remaining - len(title)))]
            remaining -= len(title) + len(body)
            output.append({"id": note["id"], "title": title, "body": body})
            if remaining <= 200:
                break
        return output

    def _send(self, operation, payload):
        result = self._call("memory_apply", {"operation_id": operation, **payload})
        if result.get("applied") is not True:
            raise BrainBroError("Memory operation not acknowledged.")
        if payload["action"] != "remove":
            try:
                UUID(result["id"])
            except (KeyError, ValueError, TypeError, AttributeError):
                raise BrainBroError("Memory operation has no verified item ID.") from None
        elif not isinstance(result.get("archived"), bool):
            raise BrainBroError("Memory removal not verified.")
        return result

    def replay(self):
        if not self.writable:
            return
        try:
            self.outbox.replay_one(self._send)
        except BrainBroError:
            self.last_sync_failed = True
            logger.warning("BrainBro sync deferred; pending operations preserved.")
        else:
            self.last_sync_failed = False

    def _queue(self, action, target, text, previous=None, *, explicit=False):
        text = checked_text(text)
        if target not in {"user", "memory"}:
            raise BrainBroError("Unknown memory target.")
        if explicit and not self.writable:
            raise BrainBroError("BrainBro is in recall-only mode.")
        payload = {"action": action, "target": target, "text": text}
        hide = None
        if action == "remove":
            hide = fingerprint(memory_title(target, text))
        elif action == "replace":
            previous = checked_text(previous)
            payload["previous"] = previous
            hide = fingerprint(memory_title(target, previous))
        if not self.writable and hide is None:
            return {"queued": False, "synced": False}
        unhide = fingerprint(memory_title(target, text)) if action != "remove" else None
        operation = self.outbox.enqueue(payload, hide=hide, unhide=unhide, remote=self.writable)
        if explicit:
            self.replay()
        pending = self.writable and self.outbox.has(operation)
        return {
            "queued": pending,
            "synced": self.writable and not pending,
            "locally_suppressed": hide is not None,
        }

    def remember(self, target, text, *, explicit=False):
        return self._queue("add", target, text, explicit=explicit)

    def replace(self, target, previous, text):
        return self._queue("replace", target, text, previous)

    def forget(self, target, text, *, explicit=False):
        return self._queue("remove", target, text, explicit=explicit)
