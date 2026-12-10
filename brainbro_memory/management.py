"""Explicit notebook operations, independent from automatic memory synchronization."""

from .client import BrainBroError
from .official import invalid, rows, uuid

ACTIONS = {
    "create_collection": "create_collection",
    "create_note": "capture",
    "edit_note": "edit_note",
    "organize_note": "organize",
    "archive_note": "archive",
}


class NotebookError(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def checked_id(value):
    try:
        return uuid(value)
    except BrainBroError:
        raise NotebookError("invalid_arguments", "Choose a valid item or collection.") from None


def text(value, limit, *, blank=False, trim=False):
    if not isinstance(value, str) or len(value) > limit or (not blank and not value.strip()):
        raise NotebookError("invalid_arguments", "Check the text and its length.")
    return value.strip() if trim else value


class NotebookManager:
    """Use only explicitly requested actions and official, profile-scoped MCP tools."""

    def __init__(self, store, check_current):
        self.store = store
        self.api = store.api
        self.client = store.client
        self.check_current = check_current

    def catalog(self):
        self.store.outbox.ensure_recall()
        collections, names = self.api.catalog()
        self.store.outbox.ensure_recall()
        self.check_current()
        return {
            "collections": collections,
            "default_collection_id": self.store.settings.collection_id,
            "capabilities": {
                action: self.store.writable and tool in names for action, tool in ACTIONS.items()
            },
        }

    def _destination(self, params, field, scope):
        collection_id = checked_id(params.get(field))
        if collection_id not in scope:
            raise NotebookError("collection_mismatch", "Collection is not authorized.")
        return collection_id

    def _note_for_write(self, params, scope):
        note_id = checked_id(params.get("id"))
        note = self.api.get(note_id, scope, mutation=True)
        if not self.store.outbox.filter_visible([note]):
            raise NotebookError("recall_blocked", "This note is suppressed by local memory.")
        version = text(params.get("version"), 64)
        if note.get("version") != version:
            raise NotebookError(
                "version_conflict", "The note changed. Open it again before editing."
            )
        return note

    def mutate(self, action, params):
        if action not in ACTIONS:
            raise NotebookError("invalid_arguments", "Unknown notebook action.")
        if not self.store.writable:
            raise NotebookError("recall_only", "This profile is set to recall only.")
        catalog = self.catalog()
        if not catalog["capabilities"][action]:
            raise NotebookError("permission_denied", "BrainBro does not allow this action.")
        scope = {collection["id"] for collection in catalog["collections"]}
        if action == "create_collection":
            parent = self._destination(params, "parent_id", scope)
            name = text(params.get("name"), 120, trim=True)
            kind = params.get("kind", "resource")
            if kind not in ("project", "area", "resource"):
                raise NotebookError("invalid_arguments", "Choose a collection type.")
            arguments = {"name": name, "kind": kind, "parent_id": parent}
        elif action == "create_note":
            destination = self._destination(params, "collection_id", scope)
            arguments = {
                "kind": "note",
                "title": text(params.get("title"), 500, trim=True),
                "text": text(params.get("body"), 100000),
                "collection_id": destination,
                "idempotency_key": checked_id(params.get("operation_id")),
            }
        else:
            # Existing notes may be shared or published; changes to those would
            # have effects outside this connection's authorized collections.
            note = self._note_for_write(params, scope)
            note_id = uuid(note["id"])
            if action == "edit_note":
                arguments = {
                    "id": note_id,
                    "version": note["version"],
                    "title": text(params.get("title"), 500, trim=True),
                    "body": text(params.get("body"), 100000, blank=True),
                }
            elif action == "organize_note":
                destination = self._destination(params, "collection_id", scope)
                arguments = {"item_ids": [note_id], "collection_ids": [destination]}
            else:
                if params.get("confirm") is not True:
                    raise NotebookError("confirmation_required", "Confirm the archive action.")
                arguments = {"item_ids": [note_id]}

        # Do not send a mutation after profile settings or local recall state changed.
        self.store.outbox.ensure_recall()
        self.check_current()
        result = self.client.call(ACTIONS[action], arguments)
        self.check_current()
        if action == "create_collection":
            if (
                uuid(result.get("parent")) != parent
                or result.get("name") != name
                or result.get("kind") != kind
            ):
                raise invalid()
            return {"id": uuid(result.get("id"))}
        if action == "archive_note":
            if result.get("archived") != [note_id]:
                raise invalid()
            return {"id": note_id}
        if action == "organize_note":
            items = rows(result, "items", 1)
            if (
                len(items) != 1
                or uuid(items[0].get("id")) != note_id
                or not self.api.visible_note(items[0], scope)
                or destination not in self.api.member_ids(items[0])
            ):
                raise invalid()
            return {"id": note_id}
        if not self.api.visible_note(result, scope):
            raise invalid()
        result_id = uuid(result.get("id"))
        if action == "create_note":
            if (
                destination not in self.api.member_ids(result)
                or result.get("title") != arguments["title"]
                or result.get("body") != arguments["text"]
            ):
                raise invalid()
        elif (
            result_id != note_id
            or result.get("title") != arguments["title"]
            or (result.get("body") != arguments["body"])
        ):
            raise invalid()
        return {"id": result_id}
