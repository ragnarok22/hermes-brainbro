"""Validated access to the official, general-purpose BrainBro MCP API."""

from uuid import UUID

from .client import BrainBroError, ErrorCode

READ = {"search_items", "get_item", "get_items", "list_collections", "list_collection_items"}
WRITE = {"capture", "edit_note", "archive"}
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


class OfficialAPI:
    def __init__(self, client):
        self.client = client
        self.root = client.settings.collection_id

    def verify(self):
        names = self.client.tools()
        if names & WHOLE_ACCOUNT:
            raise BrainBroError(
                "Limit the connection to the configured collection in BrainBro.",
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
        if self.root not in parents:
            raise BrainBroError(
                "The configured collection is not accessible.", code=ErrorCode.COLLECTION_MISMATCH
            )
        # A scoped connection may see children of the chosen root, never siblings
        # or ancestors. Fail closed even for a token limited to several roots.
        for key in parents:
            seen = set()
            while key != self.root:
                if key in seen or key not in parents:
                    raise BrainBroError(
                        "Connection reaches another collection.",
                        code=ErrorCode.UNSCOPED_CREDENTIAL,
                    )
                seen.add(key)
                key = parents[key]
        if parents[self.root] in parents:
            raise invalid()
        return frozenset(parents), WRITE <= names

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

    def page(self, offset, limit):
        result = self.client.call(
            "list_collection_items",
            {"collection_id": self.root, "offset": offset, "limit": limit},
        )
        collection = result.get("collection")
        total = result.get("total")
        if (
            not isinstance(collection, dict)
            or uuid(collection.get("id")) != self.root
            or type(total) is not int
            or total < 0
        ):
            raise invalid()
        return rows(result, "items", limit), total
