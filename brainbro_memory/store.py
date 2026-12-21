"""Hermes memory on BrainBro’s official, collection-scoped MCP API."""

import logging
import time
from urllib.parse import urlsplit, urlunsplit

from .client import BrainBroError, ErrorCode, error_message
from .management import ACTIONS
from .official import HISTORY, WRITE, OfficialAPI, conflict, invalid, rows, uuid
from .outbox import Outbox, fact_key, fingerprint, reconciliation

logger = logging.getLogger(__name__)
MAX_MEMORY_CHARS = 4000
MAX_RECALL_CHARS = 6000

SYNC_BLOCKS = {
    "credential_changed": "The token changed after a write attempt. Verify the original outcome before reconciliation.",
    "clock_changed": "The clock moved backwards. Check the host clock and verify the write in BrainBro.",
    "capture_expired": "The 23-hour retry window ended. Check BrainBro for the note before reconciling.",
    "legacy_protocol": "Reconcile the previous plugin’s pending writes offline before syncing.",
    "user_profile": "USER.md stays local. Reconcile this old user-profile write offline.",
}


def normalize_query(query):
    return " ".join(query.split())[:500]


def generated_title(text):
    # Match the server's whitespace trimming even when the 100-character
    # boundary falls on a space.
    return " ".join(text.split())[:100].rstrip()


def checked_text(text):
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= MAX_MEMORY_CHARS:
        raise BrainBroError("Memory must contain 1–4000 characters.")
    return text.strip()


class MemoryStore:
    def __init__(self, client, home, *, primary):
        self.client = client
        self.settings = client.settings
        if not self.settings.collection_id:
            raise BrainBroError(
                "The default collection has not been resolved.",
                code=ErrorCode.COLLECTION_MISMATCH,
            )
        self.writable = primary and self.settings.mode == "read-write"
        self.outbox = Outbox(home, self.settings)
        self.api = OfficialAPI(client)
        self._local_sync_failed = False

    def block_recall(self):
        self.outbox.block_recall()

    def sync_status(self) -> dict:
        """Read just the queue summary, including the current head's persisted error."""
        try:
            pending, head = self.outbox.sync_status()
            last_error = head["last_error"] if head else None
            migration_required = self.outbox.migration_required()
            if migration_required:
                last_error = ErrorCode.RECONCILIATION_REQUIRED.value
        except BrainBroError:
            pending, head, last_error = None, None, ErrorCode.LOCAL_STATE_UNAVAILABLE.value
            migration_required = None
        if self._local_sync_failed:
            last_error = ErrorCode.LOCAL_STATE_UNAVAILABLE.value
        blocked = "legacy_protocol" if migration_required else head and head["blocked_reason"]
        guidance = SYNC_BLOCKS.get(blocked) if blocked else None
        if not guidance and last_error:
            guidance = error_message(last_error)
        if not guidance and pending:
            guidance = (
                "Operations sync in order. Retry the first operation after checking the connection."
                if self.writable
                else "Sync is paused. Only a primary agent in read-write mode can replay pending writes."
            )
        return {
            "mode": self.settings.mode,
            "writes_enabled": self.writable,
            "pending": pending,
            "pending_head": head,
            "sync_guidance": guidance,
            "local_queue_available": pending is not None,
            "last_sync_failed": last_error is not None,
            "last_sync_error": last_error,
            "migration_required": migration_required,
            "recall_blocked": self.outbox.recall_blocked(),
        }

    def status(self):
        local = self.sync_status()
        local["auth"] = self.settings.auth
        local["collection_id"] = self.settings.collection_id
        start = time.monotonic()
        try:
            _, names, _ = self.api.verified_collections()
        except BrainBroError as exc:
            # Scope/capability errors occur after an authenticated response.
            return {
                **local,
                "connected": False,
                "reachable": {
                    ErrorCode.CONNECTION_FAILED: False,
                    ErrorCode.TIMEOUT: None,
                    ErrorCode.REQUEST_FAILED: None,
                }.get(exc.code, True),
                "authenticated": {
                    ErrorCode.AUTHENTICATION_REJECTED: False,
                    ErrorCode.OAUTH_REQUIRED: False,
                    ErrorCode.TOOL_REFUSED: True,
                    ErrorCode.COLLECTION_MISMATCH: True,
                    ErrorCode.UNSCOPED_CREDENTIAL: True,
                    ErrorCode.UNSUPPORTED_FEATURE: True,
                }.get(exc.code),
                "collection_verified": False,
                "server_writable": None,
                "ready": False,
                "features": [],
                "latency_ms": round((time.monotonic() - start) * 1000),
                "error_code": exc.code.value,
                "http_status": exc.http_status,
                "error": error_message(exc.code),
            }
        writable = WRITE <= names
        features = ["browse", "detail", "stats"]
        if HISTORY <= names and not local["recall_blocked"]:
            features.extend(sorted(HISTORY))
        if self.writable and not local["recall_blocked"]:
            features.extend(action for action, tool in ACTIONS.items() if tool in names)
        return {
            **local,
            "connected": True,
            "reachable": True,
            "authenticated": True,
            "collection_verified": True,
            "server_writable": writable,
            "ready": (
                local["local_queue_available"]
                and not local["recall_blocked"]
                and not (local["pending_head"] and local["pending_head"]["blocked_reason"])
                and local["last_sync_error"] != ErrorCode.RECONCILIATION_REQUIRED.value
                and (not self.writable or writable)
            ),
            "features": features,
            "latency_ms": round((time.monotonic() - start) * 1000),
        }

    def search(self, query):
        query = normalize_query(query)
        if not query:
            return []
        self.outbox.ensure_recall()
        scope, _ = self.api.verify()
        limit = min(100, self.settings.limit * 3)
        result = self.client.call(
            "search_items",
            {"query": query, "limit": limit},
        )
        candidates = []
        for item in rows(result, "items", limit):
            score = item.get("score")
            if type(score) not in (int, float) or not 0 <= score <= 1:
                raise invalid()
            if score >= self.settings.min_score and self.api.visible_note(item, scope):
                candidates.append(uuid(item["id"]))
        ids = list(dict.fromkeys(candidates))[: self.settings.limit]
        notes = []
        if ids:
            response = self.client.call("get_items", {"ids": ids})
            found = {}
            for item in rows(response, "items", len(ids)):
                item_id = uuid(item.get("id"))
                if item_id not in ids or item_id in found:
                    raise invalid()
                found[item_id] = item
            missing = response.get("missing")
            if not isinstance(missing, list) or set(map(uuid, missing)) != set(ids) - found.keys():
                raise invalid()
            for item_id in ids:
                item = found.get(item_id)
                if item and self.api.visible_note(item, scope):
                    notes.append(self._note(item, "body"))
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

    def _note(self, item, body_field):
        note_id = uuid(item.get("id"))
        title = item.get("title")
        body = item.get(body_field, "" if body_field == "excerpt" else None)
        if not isinstance(title, str) or not isinstance(body, str):
            raise invalid()
        endpoint = urlsplit(self.settings.url)
        url = urlunsplit((endpoint.scheme, endpoint.netloc, f"/notes/{note_id}", "", ""))
        return {"id": note_id, "title": title, "body": body, "url": url}

    def browse(self, *, offset, limit, collection_id=None):
        self.outbox.ensure_recall()
        scope, _ = self.api.verify()
        selected = collection_id or self.settings.collection_id
        if selected not in scope:
            raise BrainBroError("Collection is not accessible.", code=ErrorCode.COLLECTION_MISMATCH)
        items, total = self.api.page(offset, limit, selected)
        notes = [
            self._note(item, "excerpt") for item in items if self.api.visible_note(item, {selected})
        ]
        next_offset = offset + limit if offset + limit < total else None
        return {"items": self.outbox.filter_visible(notes), "next_offset": next_offset}

    def detail(self, note_id):
        self.outbox.ensure_recall()
        parents, names, _ = self.api.verified_collections()
        scope = frozenset(parents)
        item = self.api.get(note_id, scope)
        note = self._note(item, "body")
        if not self.outbox.filter_visible([note]):
            raise BrainBroError("This note is suppressed locally.", code=ErrorCode.RECALL_BLOCKED)
        body = note["body"]
        version = item.get("version")
        members = self.api.member_ids(item)
        return {
            **note,
            "body": body[:100000],
            "truncated": len(body) > 100000,
            "version": version if isinstance(version, str) and 1 <= len(version) <= 64 else None,
            "collections": sorted(members & scope),
            "history_available": HISTORY <= names,
            "editable": (
                members <= scope and item.get("published_at") is None and len(body) <= 100000
            ),
        }

    def history(self, note_id, *, revision_id=None, offset=0, limit=10):
        # get_revision only takes a revision UUID. Bind it to a currently
        # visible note and recheck local suppressions after the network call.
        note = self.detail(note_id)
        if not note["history_available"]:
            raise BrainBroError("History unavailable.", code=ErrorCode.UNSUPPORTED_FEATURE)
        result = (
            self.api.revision(note_id, revision_id)
            if revision_id
            else self.api.revisions(note_id, offset, limit)
        )
        snapshots = [result] if revision_id else result["revisions"]
        identities = [note, *({"id": note_id, "title": row["title"]} for row in snapshots)]
        if len(self.outbox.filter_visible(identities)) != len(identities):
            raise BrainBroError("Note suppressed.", code=ErrorCode.RECALL_BLOCKED)
        return result

    def stats(self, collection_id=None):
        self.outbox.ensure_recall()
        scope, _ = self.api.verify()
        selected = collection_id or self.settings.collection_id
        if selected not in scope:
            raise BrainBroError("Collection is not accessible.", code=ErrorCode.COLLECTION_MISMATCH)
        _, count = self.api.page(0, 1, selected)
        self.outbox.ensure_recall()
        return {"remote_organized_items": count, "pending": self.outbox.pending()}

    def queue_page(self, *, offset, limit):
        return self.outbox.queue_summary(offset=offset, limit=limit)

    def _get_managed(self, item_id, scope):
        try:
            return self.api.get(item_id, scope, mutation=True)
        except BrainBroError as exc:
            if exc.code == ErrorCode.TOOL_REFUSED:
                raise reconciliation() from None
            raise

    @staticmethod
    def _version(item):
        value = item.get("version")
        if not isinstance(value, str) or not value or len(value) > 64:
            raise invalid()
        return value

    def _make_plan(self, payload, scope):
        action = payload["action"]
        identity = payload["identity"]
        existing_id = self.outbox.mapped(identity)
        if action == "add" and existing_id:
            # A user may have renamed or edited the mapped note. Never make
            # a duplicate or overwrite it just because Hermes repeats a fact.
            self.api.get(existing_id, scope)
            return {"kind": "existing", "id": existing_id}
        previous = payload.get("hide")
        item_id = self.outbox.mapped(previous) if previous else None
        if action == "remove" and not item_id:
            # Only archive a UUID created/bound by this profile.
            return {"kind": "absent"}
        if action == "replace" and existing_id and item_id != existing_id:
            raise conflict()
        if not item_id and payload.get("require_existing"):
            raise conflict()
        if not item_id:
            return {"kind": "capture"}
        item = self._get_managed(item_id, scope)
        body = item["body"]
        version = self._version(item)
        if action == "remove":
            # Archiving a user's expanded/rewritten note requires a human.
            if body != payload["text"]:
                raise conflict()
            return {"kind": "archive", "id": item_id, "version": version}
        old = payload["previous"]
        if body.count(old) != 1:
            raise conflict()
        updated = body.replace(old, payload["text"], 1)
        title = item["title"]
        # Rename only a title that still matches the one generated for this
        # fact. Preserve titles chosen independently by the user.
        new_title = generated_title(payload["text"]) if title == generated_title(old) else title
        return {
            "kind": "edit",
            "id": item_id,
            "version": version,
            "before": fingerprint(body),
            "after": fingerprint(updated),
            "before_title": fingerprint(title),
            "after_title": fingerprint(new_title),
            "update_title": new_title != title,
        }

    @staticmethod
    def _matches_edit(item, plan, phase):
        body, title = item.get("body"), item.get("title")
        return (
            isinstance(body, str)
            and isinstance(title, str)
            and fingerprint(body) == plan[phase]
            and fingerprint(title) == plan[f"{phase}_title"]
        )

    def _send(self, operation, payload):
        # Do not transmit old USER.md operations after the local-only policy
        # changes. Keep their queue records for explicit reconciliation.
        if self.outbox.migration_required() or payload.get("target") == "user":
            raise reconciliation()
        previous_attempt = self.outbox.attempted(operation)
        scope, writable = self.api.verify(for_write=True)
        if not writable:
            raise BrainBroError("BrainBro refused writes.", code=ErrorCode.TOOL_REFUSED)
        plan = previous_attempt or self._make_plan(payload, scope)
        kind = plan["kind"]
        if kind == "existing":
            return {"applied": True, "id": plan["id"]}
        if kind == "absent":
            return {"applied": True}
        # The stable operation UUID is the official capture idempotency key.
        # All mutating intents are committed before making the remote call.
        plan = self.outbox.begin_attempt(operation, plan)
        if kind == "capture":
            item = self.client.call(
                "capture",
                {
                    "kind": "note",
                    "title": generated_title(payload["text"]),
                    "text": payload["text"],
                    "collection_id": self.settings.collection_id,
                    "idempotency_key": operation,
                },
            )
            if not self.api.visible_note(
                item, scope
            ) or self.settings.collection_id not in self.api.member_ids(item):
                raise conflict()
            return {"applied": True, "id": uuid(item["id"])}
        item_id = plan["id"]
        item = self._get_managed(item_id, scope)
        if kind == "edit":
            # Older in-flight plans did not record titles. We cannot prove
            # their outcome, so keep them queued for manual reconciliation.
            if not {"before_title", "after_title", "update_title"} <= plan.keys():
                raise reconciliation()
            # A lost response is acknowledged only if both planned fields
            # match. Never replay over an intervening user edit.
            if self._matches_edit(item, plan, "after"):
                return {"applied": True, "id": item_id}
            if self._version(item) != plan["version"] or not self._matches_edit(
                item, plan, "before"
            ):
                raise conflict()
            arguments = {
                "id": item_id,
                "version": plan["version"],
                "replace": [{"old_text": payload["previous"], "new_text": payload["text"]}],
            }
            if plan["update_title"]:
                arguments["title"] = generated_title(payload["text"])
            updated = self.client.call("edit_note", arguments)
            if (
                uuid(updated.get("id")) != item_id
                or not self.api.visible_note(updated, scope)
                or not self._matches_edit(updated, plan, "after")
            ):
                raise conflict()
            return {"applied": True, "id": item_id}
        if kind != "archive" or self._version(item) != plan["version"]:
            raise conflict()
        result = self.client.call("archive", {"item_ids": [item_id]})
        # BrainBro acknowledges archival with IDs because the scoped
        # connection can no longer read archived items. Never treat an empty
        # or unrelated receipt (or the older items response) as success.
        if "archived" not in result:
            raise reconciliation()
        if result["archived"] != [item_id]:
            raise invalid()
        return {"applied": True, "id": item_id}

    def replay(self) -> bool:
        if not self.writable:
            return False
        try:
            applied = self.outbox.replay_one(self._send)
        except BrainBroError as exc:
            self._local_sync_failed = exc.code is ErrorCode.LOCAL_STATE_UNAVAILABLE
            logger.warning(
                "BrainBro sync deferred (%s); pending operations preserved.", exc.code.value
            )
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
        identity = fact_key(target, text)
        payload = {
            "protocol": 2,
            "action": action,
            "target": target,
            "text": text,
            "identity": identity,
        }
        hide = None
        if action == "remove":
            hide = identity
        elif action == "replace":
            previous = checked_text(previous)
            payload["previous"] = previous
            hide = fact_key(target, previous)
            if explicit:
                if previous == text or not self.outbox.mapped(hide):
                    raise BrainBroError(
                        "An update requires an existing, different managed fact.",
                        code=ErrorCode.UNMANAGED_MEMORY,
                    )
                payload["require_existing"] = True
        if not self.writable and hide is None:
            return {"queued": False, "synced": False}
        payload["hide"] = hide
        unhide = identity if action != "remove" else None
        operation = self.outbox.enqueue(payload, hide=hide, unhide=unhide, remote=self.writable)
        if explicit:
            self.replay()
        pending = self.writable and self.outbox.has(operation)
        result = {
            "queued": pending,
            "synced": self.writable and not pending,
            "locally_suppressed": hide is not None,
        }
        if explicit and pending:
            sync = self.sync_status()
            result.update(
                operation_id=operation,
                pending=sync["pending"],
                last_sync_error=sync["last_sync_error"],
                sync_guidance=sync["sync_guidance"],
            )
        return result

    def remember(self, target, text, *, explicit=False):
        return self._queue("add", target, text, explicit=explicit)

    def replace(self, target, previous, text, *, explicit=False):
        return self._queue("replace", target, text, previous, explicit=explicit)

    def forget(self, target, text, *, explicit=False):
        return self._queue("remove", target, text, explicit=explicit)
