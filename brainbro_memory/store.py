"""Scoped BrainBro contract; native Hermes memory remains authoritative."""

import hashlib
import logging
import time
from uuid import UUID

from .client import BrainBroError, ErrorCode
from .outbox import Outbox, fingerprint

logger = logging.getLogger(__name__)
MAX_MEMORY_CHARS = 4000
MAX_RECALL_CHARS = 6000
PROVENANCE = "\n\nSaved from a conversation in Hermes Agent."

STATUS_ERRORS = {
    ErrorCode.CONNECTION_FAILED: "Could not connect to BrainBro.",
    ErrorCode.AUTHENTICATION_REJECTED: "BrainBro rejected the credential.",
    ErrorCode.ACCESS_DENIED: "The BrainBro endpoint denied access.",
    ErrorCode.SERVER_ERROR: "BrainBro returned a server error.",
    ErrorCode.INVALID_RESPONSE: "BrainBro returned an unsupported status response.",
    ErrorCode.TOOL_REFUSED: "BrainBro refused to verify access to the configured collection.",
    ErrorCode.COLLECTION_MISMATCH: "BrainBro returned a different collection than configured.",
}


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
        self._local_sync_failed = False

    def _call(self, name, arguments):
        return self.client.call(name, {"collection_id": self.settings.collection_id, **arguments})

    def sync_status(self) -> dict:
        """Read just the queue summary, including the current head's persisted error."""
        try:
            pending, last_error = self.outbox.sync_status()
        except BrainBroError:
            pending, last_error = None, ErrorCode.LOCAL_STATE_UNAVAILABLE.value
        if self._local_sync_failed:
            last_error = ErrorCode.LOCAL_STATE_UNAVAILABLE.value
        return {
            "mode": self.settings.mode,
            "writes_enabled": self.writable,
            "pending": pending,
            "local_queue_available": pending is not None,
            "last_sync_failed": last_error is not None,
            "last_sync_error": last_error,
        }

    def status(self):
        local = self.sync_status()
        local["collection_id"] = self.settings.collection_id
        start = time.monotonic()
        try:
            remote = self._call("memory_status", {})
            contract = remote.get("contract")
            if (
                type(contract) is not int
                or contract != 1
                or not isinstance(remote.get("writable"), bool)
            ):
                raise BrainBroError(
                    "Unsupported scoped memory contract.", code=ErrorCode.INVALID_RESPONSE
                )
            if remote.get("collection_id") != self.settings.collection_id:
                raise BrainBroError("Unexpected collection ID.", code=ErrorCode.COLLECTION_MISMATCH)
        except BrainBroError as exc:
            # Contract v1 only refuses memory_status at the tool level after authenticating.
            return {
                **local,
                "connected": False,
                "reachable": {
                    ErrorCode.CONNECTION_FAILED: False,
                    ErrorCode.REQUEST_FAILED: None,
                }.get(exc.code, True),
                "authenticated": {
                    ErrorCode.AUTHENTICATION_REJECTED: False,
                    ErrorCode.TOOL_REFUSED: True,
                }.get(exc.code),
                "collection_verified": False,
                "server_writable": None,
                "ready": False,
                "latency_ms": round((time.monotonic() - start) * 1000),
                "error_code": exc.code.value,
                "http_status": exc.http_status,
                "error": STATUS_ERRORS.get(
                    exc.code, "BrainBro could not verify scoped memory access."
                ),
            }
        return {
            **local,
            "connected": True,
            "reachable": True,
            "authenticated": True,
            "collection_verified": True,
            "server_writable": remote["writable"],
            "ready": local["local_queue_available"] and (not self.writable or remote["writable"]),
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
            raise BrainBroError(
                "Memory operation not acknowledged.", code=ErrorCode.INVALID_RESPONSE
            )
        if payload["action"] != "remove":
            try:
                UUID(result["id"])
            except (KeyError, ValueError, TypeError, AttributeError):
                raise BrainBroError(
                    "Memory operation has no verified item ID.", code=ErrorCode.INVALID_RESPONSE
                ) from None
        elif not isinstance(result.get("archived"), bool):
            raise BrainBroError("Memory removal not verified.", code=ErrorCode.INVALID_RESPONSE)
        return result

    def replay(self) -> bool:
        if not self.writable:
            return False
        try:
            applied = self.outbox.replay_one(self._send)
        except BrainBroError as exc:
            self._local_sync_failed = exc.code is ErrorCode.LOCAL_STATE_UNAVAILABLE
            logger.warning("BrainBro sync deferred; pending operations preserved.")
            return False
        if applied:
            self._local_sync_failed = False
        return applied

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
