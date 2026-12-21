"""Explicit notebook operations, independent from automatic memory synchronization."""

import re
from ipaddress import ip_address
from urllib.parse import unquote_plus, urlsplit

from .client import BrainBroError
from .official import invalid, rows, uuid

ACTIONS = {
    "create_collection": "create_collection",
    "create_note": "capture",
    "import_file": "import_file",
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


def _public_host(host):
    # BrainBro resolves DNS and checks the actual peer, including redirects.
    host = host.rstrip(".")
    try:
        address = ip_address(host)
    except ValueError:
        return "." in host and not host.endswith((".localhost", ".local"))
    return address.is_global and not address.is_multicast


# Keep Desktop's preflight in sync. Normalize parameter names before matching.
_PRIVATE_PARAM = re.compile(
    r"^(?:xamz|xgoog)|^(?:key|code|pass|sas)$|"
    r"(?:token|apikey|accesskey|authkey|secretkey|keyid|keypairid|googleaccessid|"
    r"secret|password|passwd|pwd|authorization|auth|credential|signature|sig|jwt|"
    r"session|sessionid|policy|expires|hmac|bearer)$"
)


def _sensitive_query(query):
    # BrainBro retains source_url. Check encoded names, common cloud signing
    # schemes and embedded links without resolving the host or logging the URL.
    for _ in range(3):
        if re.search(r"://[^/?#]*@", query):
            return True
        for field in re.split(r"[?&;]", query):
            key = re.sub(r"[^a-z0-9]", "", field.partition("=")[0].lower())
            if _PRIVATE_PARAM.search(key):
                return True
        decoded = unquote_plus(query, errors="strict")
        if decoded == query:
            return False
        query = decoded
    return True


def file_url(value):
    url = text(value, 2048, trim=True)
    try:
        parsed = urlsplit(url)
        host = parsed.hostname
        if (
            parsed.scheme not in ("http", "https")
            or not host
            or not _public_host(host)
            or parsed.username is not None
            or parsed.port == 0
            or _sensitive_query(parsed.query)
            or "#" in url
            or "\\" in url
            or not url.isprintable()
            or any(char.isspace() for char in url)
        ):
            raise ValueError
    except ValueError:
        raise NotebookError(
            "invalid_arguments",
            "Use a public HTTP(S) file URL without credentials, signed parameters or a fragment.",
        ) from None
    return url


def file_receipt(result, url):
    """Accept only a single BrainBro attachment, never arbitrary server Markdown."""
    file_id = uuid(result.get("id"))
    src, kind = result.get("src"), result.get("kind")
    filename = result.get("filename")
    if (
        result.get("source_url") != url
        or kind not in ("image", "video", "audio", "file")
        or not isinstance(src, str)
        or not re.fullmatch(rf"attachments/{file_id}\.[a-z0-9]{{1,5}}", src)
        or not isinstance(filename, str)
        or not 1 <= len(filename) <= 255
        or not filename.isprintable()
    ):
        raise invalid()
    alt = "" if kind == "image" else re.sub(r"([\\\[\]])", r"\\\1", filename)
    markdown = f"![{alt}]({src})"
    if result.get("markdown") != markdown:
        raise invalid()
    receipt = {"id": file_id, "kind": kind, "markdown": markdown, "filename": filename}
    size = result.get("size")
    if size is not None:
        if type(size) is not int or not 0 <= size < 2**53:
            raise invalid()
        receipt["size"] = size
    return receipt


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

    def _collection_arguments(self, params, scope):
        parent = self._destination(params, "parent_id", scope)
        name = text(params.get("name"), 120, trim=True)
        kind = params.get("kind", "resource")
        if kind not in ("project", "area", "resource"):
            raise NotebookError("invalid_arguments", "Choose a collection type.")
        return {"name": name, "kind": kind, "parent_id": parent}

    def _capture_arguments(self, params, scope):
        destination = self._destination(params, "collection_id", scope)
        return {
            "kind": "note",
            "title": text(params.get("title"), 500, trim=True),
            "text": text(params.get("body"), 100000),
            "collection_id": destination,
            "idempotency_key": checked_id(params.get("operation_id")),
        }

    def _edit_arguments(self, params, scope):
        note = self._note_for_write(params, scope)
        if len(note["body"]) > 100000:
            raise NotebookError("note_too_large", "Open this note in BrainBro to edit it.")
        return {
            "id": uuid(note["id"]),
            "version": note["version"],
            "title": text(params.get("title"), 500, trim=True),
            "body": text(params.get("body"), 100000, blank=True),
        }

    def _organize_arguments(self, params, scope):
        note = self._note_for_write(params, scope)
        destination = self._destination(params, "collection_id", scope)
        return {"item_ids": [uuid(note["id"])], "collection_ids": [destination]}

    def _archive_arguments(self, params, scope):
        note = self._note_for_write(params, scope)
        if params.get("confirm") is not True:
            raise NotebookError("confirmation_required", "Confirm the archive action.")
        return {"item_ids": [uuid(note["id"])]}

    def _arguments(self, action, params, scope):
        # Existing-note operations all use the same scoped, version-checked read.
        match action:
            case "create_collection":
                return self._collection_arguments(params, scope)
            case "create_note":
                return self._capture_arguments(params, scope)
            case "edit_note":
                return self._edit_arguments(params, scope)
            case "organize_note":
                return self._organize_arguments(params, scope)
            case "archive_note":
                return self._archive_arguments(params, scope)
            case _:
                raise NotebookError("invalid_arguments", "Unknown notebook action.")

    @staticmethod
    def _collection_receipt(result, arguments):
        if (
            uuid(result.get("parent")) != arguments["parent_id"]
            or result.get("name") != arguments["name"]
            or result.get("kind") != arguments["kind"]
        ):
            raise invalid()
        return uuid(result.get("id"))

    @staticmethod
    def _archive_receipt(result, arguments):
        if result.get("archived") != arguments["item_ids"]:
            raise invalid()
        return arguments["item_ids"][0]

    def _organize_receipt(self, result, arguments, scope):
        items = rows(result, "items", 1)
        if (
            len(items) != 1
            or uuid(items[0].get("id")) != arguments["item_ids"][0]
            or not self.api.visible_note(items[0], scope)
            or arguments["collection_ids"][0] not in self.api.member_ids(items[0])
        ):
            raise invalid()
        return arguments["item_ids"][0]

    def _capture_receipt(self, result, arguments, scope):
        if (
            not self.api.visible_note(result, scope)
            or arguments["collection_id"] not in self.api.member_ids(result)
            or result.get("title") != arguments["title"]
            or result.get("body") != arguments["text"]
        ):
            raise invalid()
        return uuid(result.get("id"))

    def _edit_receipt(self, result, arguments, scope):
        if (
            not self.api.visible_note(result, scope)
            or uuid(result.get("id")) != arguments["id"]
            or result.get("title") != arguments["title"]
            or result.get("body") != arguments["body"]
        ):
            raise invalid()
        return uuid(result.get("id"))

    def _receipt(self, action, result, arguments, scope):
        match action:
            case "create_collection":
                return self._collection_receipt(result, arguments)
            case "archive_note":
                return self._archive_receipt(result, arguments)
            case "organize_note":
                return self._organize_receipt(result, arguments, scope)
            case "create_note":
                return self._capture_receipt(result, arguments, scope)
            case "edit_note":
                return self._edit_receipt(result, arguments, scope)
            case _:
                raise invalid()

    def mutate(self, action, params):
        if action not in ACTIONS:
            raise NotebookError("invalid_arguments", "Unknown notebook action.")
        if not self.store.writable:
            raise NotebookError("recall_only", "This profile is set to recall only.")
        # Reject private links before discovering tools or collections.
        url = file_url(params.get("url")) if action == "import_file" else None
        catalog = self.catalog()
        if not catalog["capabilities"][action]:
            if action == "import_file":
                raise NotebookError(
                    "permission_denied",
                    "File import requires BrainBro 1.4+ and Capture permission.",
                )
            raise NotebookError("permission_denied", "BrainBro does not allow this action.")
        scope = {collection["id"] for collection in catalog["collections"]}
        arguments = {"url": url} if url else self._arguments(action, params, scope)

        # Do not send a mutation after profile settings or local recall state changed.
        self.store.outbox.ensure_recall()
        self.check_current()
        if action == "create_note":
            self.store.outbox.begin_manual_capture(self.store.settings, arguments)
        self.check_current()
        try:
            result = self.client.call(ACTIONS[action], arguments)
        except BrainBroError as error:
            error.during_import = action == "import_file"
            raise
        self.check_current()
        if action == "import_file":
            return file_receipt(result, arguments["url"])
        return {"id": self._receipt(action, result, arguments, scope)}
