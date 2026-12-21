"""Validated access to the official, general-purpose BrainBro MCP API."""

from datetime import datetime
from uuid import UUID

from .client import BrainBroError, ErrorCode

READ = {"search_items", "get_item", "get_items", "list_collections", "list_collection_items"}
WRITE = {"capture", "edit_note", "archive"}
HISTORY = {"list_revisions", "get_revision"}
WHOLE_ACCOUNT = {"list_inbox", "list_boards", "publish_note", "list_blogs"}


def invalid():
    return BrainBroError("Invalid BrainBro response.", code=ErrorCode.INVALID_RESPONSE)


def conflict():
    return BrainBroError(
        "Memory operation requires administrator reconciliation.",
        code=ErrorCode.RECONCILIATION_REQUIRED,
    )


def uuid(value):
    try:
        return str(UUID(value))
    except (ValueError, TypeError, AttributeError):
        raise invalid() from None


def rows(result, key, limit=None):
    values = result.get(key)
    if (
        not isinstance(values, list)
        or (limit is not None and len(values) > limit)
        or any(not isinstance(value, dict) for value in values)
    ):
        raise invalid()
    return values


def revision_summary(row):
    summary = {"id": uuid(row.get("id"))}
    for key, limit in (
        ("title", 500),
        ("by", 200),
        ("via", 32),
        ("saved_at", 64),
        ("started_at", 64),
    ):
        value = row.get(key)
        if not isinstance(value, str) or len(value) > limit:
            raise invalid()
        if key.endswith("_at"):
            try:
                if datetime.fromisoformat(value).tzinfo is None:
                    raise invalid()
            except ValueError:
                raise invalid() from None
        summary[key] = value
    if row.get("restored_from") is not None:
        summary["restored_from"] = uuid(row["restored_from"])
    return summary


class OfficialAPI:
    def __init__(self, client):
        self.client = client
        self.root = client.settings.collection_id

    def _collections(self):
        names = self.client.tools()
        if names & WHOLE_ACCOUNT:
            raise BrainBroError(
                "Limit the connection to the intended collections in BrainBro.",
                code=ErrorCode.UNSCOPED_CREDENTIAL,
            )
        if not READ <= names:
            raise BrainBroError(
                "BrainBro does not expose the required official MCP tools.",
                code=ErrorCode.UNSUPPORTED_FEATURE,
            )
        collections = rows(self.client.call("list_collections", {}), "collections")
        parents = {}
        for collection in collections:
            key = uuid(collection.get("id"))
            parent = collection.get("parent")
            if key in parents:
                raise invalid()
            parents[key] = uuid(parent) if parent is not None else None
        # The visible collection hierarchy can have several roots. A parent
        # outside the reachable set is valid for a token scoped to a child.
        for key in parents:
            seen = set()
            current = key
            while current in parents:
                if current in seen:
                    raise invalid()
                seen.add(current)
                parent = parents[current]
                if parent is None:
                    break
                current = parent
        return parents, names, collections

    def discover_default(self):
        parents, _, _ = self._collections()
        roots = sorted(key for key, parent in parents.items() if parent not in parents)
        if not roots:
            raise BrainBroError(
                "The connection reaches no collections.", code=ErrorCode.COLLECTION_MISMATCH
            )
        return roots[0]

    def verified_collections(self):
        parents, names, collections = self._collections()
        if self.root not in parents:
            raise BrainBroError(
                "The default collection is not accessible.", code=ErrorCode.COLLECTION_MISMATCH
            )
        return parents, names, collections

    def verify(self, *, for_write=False):
        parents, names, _ = self.verified_collections()
        writable = WRITE <= names
        if not for_write:
            return frozenset(parents), writable
        # Managed mutations stay inside the default subtree, even when the
        # token also permits reading other collections.
        scope = set()
        for key in parents:
            current = key
            while current in parents:
                if current == self.root:
                    scope.add(key)
                    break
                parent = parents[current]
                if parent is None:
                    break
                current = parent
        return frozenset(scope), writable

    def catalog(self):
        parents, names, collections = self.verified_collections()
        result = []
        for collection in collections:
            key = uuid(collection["id"])
            name = collection.get("name")
            kind = collection.get("kind")
            count = collection.get("item_count")
            if (
                not isinstance(name, str)
                or not 1 <= len(name) <= 120
                or kind not in ("project", "area", "resource")
                or type(count) is not int
                or count < 0
            ):
                raise invalid()
            result.append(
                {
                    "id": key,
                    "name": name,
                    "kind": kind,
                    "parent": parents[key] if parents[key] in parents else None,
                    "item_count": count,
                }
            )
        return result, names

    def member_ids(self, item):
        return {uuid(row.get("id")) for row in rows(item, "collections")}

    def visible_note(self, item, scope):
        if not isinstance(item, dict):
            raise invalid()
        uuid(item.get("id"))
        return (
            item.get("kind") == "note"
            and item.get("status") == "organized"
            and bool(self.member_ids(item) & scope)
        )

    def get(self, item_id, scope, *, mutation=False):
        item = self.client.call("get_item", {"id": item_id})
        if uuid(item.get("id")) != item_id or not self.visible_note(item, scope):
            raise conflict()
        if mutation and (
            not self.member_ids(item) <= scope or item.get("published_at") is not None
        ):
            # Archiving/rewriting a shared or public note has wider consequences.
            raise conflict()
        if not isinstance(item.get("body"), str) or not isinstance(item.get("title"), str):
            raise invalid()
        return item

    def page(self, offset, limit, collection_id=None):
        collection_id = collection_id or self.root
        result = self.client.call(
            "list_collection_items",
            {"collection_id": collection_id, "offset": offset, "limit": limit},
        )
        collection = result.get("collection")
        total = result.get("total")
        if (
            not isinstance(collection, dict)
            or uuid(collection.get("id")) != collection_id
            or type(total) is not int
            or total < 0
        ):
            raise invalid()
        return rows(result, "items", limit), total

    def revisions(self, note_id, offset, limit):
        result = self.client.call(
            "list_revisions", {"id": note_id, "offset": offset, "limit": limit}
        )
        revisions = [revision_summary(row) for row in rows(result, "revisions", limit)]
        total = result.get("total")
        if (
            type(total) is not int
            or total < len(revisions)
            or len({row["id"] for row in revisions}) != len(revisions)
        ):
            raise invalid()
        return {
            "revisions": revisions,
            "total": total,
            "next_offset": offset + limit if offset + limit < total else None,
        }

    def revision(self, note_id, revision_id):
        result = self.client.call("get_revision", {"revision_id": revision_id})
        summary = revision_summary(result)
        body = result.get("body")
        if (
            summary["id"] != revision_id
            or uuid(result.get("note_id")) != note_id
            or not isinstance(body, str)
        ):
            raise invalid()
        return {
            **summary,
            "note_id": note_id,
            "body": body[:100000],
            "truncated": len(body) > 100000,
        }
