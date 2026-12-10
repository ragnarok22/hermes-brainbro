"""Profile-routed BrainBro operations requested by Hermes Desktop."""

from pathlib import Path
from uuid import UUID

from hermes_constants import profile_name_for_home

from .client import BrainBroClient, BrainBroError, ErrorCode
from .management import NotebookError, NotebookManager, checked_id
from .profile import ProfileError, active_profile_home, profile_settings, resolve_profile_settings
from .store import MemoryStore


class DesktopError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _profile_store(profile: object, *, primary: bool) -> tuple[Path, MemoryStore]:
    if not isinstance(profile, str) or not profile:
        raise DesktopError("invalid_arguments", "Choose a Hermes agent.")
    try:
        home = active_profile_home()
        # The parameter only asserts where Hermes routed the request.
        if profile_name_for_home(home) != profile:
            raise ProfileError("Hermes profile identity mismatch.")
    except ProfileError:
        raise DesktopError("profile_scope", "This Hermes profile could not be verified.") from None
    try:
        settings = resolve_profile_settings(home)
    except BrainBroError as error:
        raise DesktopError(error.code.value, "Could not discover the default collection.") from None
    except ValueError:
        raise DesktopError("configuration", "Configure BrainBro in this profile's .env.") from None
    return home, MemoryStore(BrainBroClient(settings), home, primary=primary)


def _assert_current(home, store):
    try:
        if active_profile_home() == home and profile_settings(home) == store.settings:
            return
    except ValueError:
        pass
    raise DesktopError("configuration_changed", "BrainBro settings changed.")


def _failed(error: DesktopError) -> dict:
    return {"success": False, "code": error.code, "error": str(error)}


def _local_state_unavailable() -> dict:
    return _failed(DesktopError("local_state_unavailable", "The BrainBro queue is unavailable."))


def search_rpc(params: dict, *, session_id: str | None = None) -> dict:
    query = params.get("query")
    if not isinstance(query, str) or not 1 <= len(query) <= 500 or not query.strip():
        return _failed(
            DesktopError("invalid_arguments", "Enter a search query of 1–500 characters.")
        )
    try:
        home, store = _profile_store(params.get("profile"), primary=False)
        items = store.search(query)
        _assert_current(home, store)
        return {"success": True, "items": items}
    except DesktopError as error:
        return _failed(error)
    except BrainBroError as error:
        return _search_failure(error)


def _search_failure(error):
    match error.code:
        case ErrorCode.RECALL_BLOCKED | ErrorCode.RECONCILIATION_REQUIRED:
            return _failed(
                DesktopError("recall_blocked", "Memory requires administrator reconciliation.")
            )
        case (
            ErrorCode.UNSCOPED_CREDENTIAL
            | ErrorCode.COLLECTION_MISMATCH
            | ErrorCode.UNSUPPORTED_FEATURE
        ):
            return _failed(DesktopError(error.code.value, "Check BrainBro collection access."))
        case _:
            return _failed(
                DesktopError(
                    "search_failed", "BrainBro search failed. Check the connection and token."
                )
            )


def status_rpc(params: dict, *, session_id: str | None = None) -> dict:
    try:
        home, store = _profile_store(params.get("profile"), primary=True)
        status = store.status()
        _assert_current(home, store)
        status.pop("collection_id")
        return {"success": True, "status": status}
    except DesktopError as error:
        return _failed(error)
    except BrainBroError:
        return _local_state_unavailable()


def sync_status_rpc(params: dict, *, session_id: str | None = None) -> dict:
    try:
        home, store = _profile_store(params.get("profile"), primary=True)
        sync = store.sync_status()
        _assert_current(home, store)
        return {"success": True, "sync": sync}
    except DesktopError as error:
        return _failed(error)
    except BrainBroError:
        return _local_state_unavailable()


def retry_sync_rpc(params: dict, *, session_id: str | None = None) -> dict:
    """Retry the head of the existing queue; accept no note or operation data."""
    if params.get("confirm") is not True:
        return _failed(DesktopError("confirmation_required", "Confirm before retrying sync."))
    try:
        home, store = _profile_store(params.get("profile"), primary=True)
        if not store.writable:
            return _failed(DesktopError("recall_only", "This profile is set to recall only."))
        diagnostics = store.sync_status()
        if not diagnostics["local_queue_available"]:
            return _local_state_unavailable()
        if diagnostics["pending"] == 0:
            return {"success": True, "applied": False, "sync": diagnostics}

        status = store.status()
        if not status["connected"]:
            return _failed(
                DesktopError(
                    "connection_unverified", "BrainBro could not verify collection access."
                )
            )
        if status["server_writable"] is not True:
            return _failed(DesktopError("read_only_token", "The collection token is read only."))
        _assert_current(home, store)
        applied = store.replay()
        _assert_current(home, store)
        return {"success": True, "applied": applied, "sync": store.sync_status()}
    except DesktopError as error:
        return _failed(error)
    except BrainBroError:
        return _local_state_unavailable()


def _page(params):
    offset, limit = params.get("offset", 0), params.get("limit", 10)
    if (
        type(offset) is not int
        or type(limit) is not int
        or not 0 <= offset <= 100000
        or not 1 <= limit <= 20
    ):
        raise DesktopError("invalid_arguments", "Use a bounded page offset and limit.")
    return {"offset": offset, "limit": limit}


def _selected_collection(params):
    selected = params.get("collection_id")
    return checked_id(selected) if selected is not None else None


def _note_id(params):
    try:
        return str(UUID(params.get("id")))
    except (TypeError, ValueError, AttributeError):
        raise DesktopError("invalid_arguments", "Choose a valid note ID.") from None


def _read_operation(store, params, operation):
    match operation:
        case "queue_page":
            return store.queue_page(**_page(params))
        case "list":
            return store.browse(**_page(params), collection_id=_selected_collection(params))
        case "detail":
            return store.detail(_note_id(params))
        case "stats":
            return store.stats(_selected_collection(params))
        case _:
            raise DesktopError("invalid_arguments", "Unknown notebook read operation.")


def _read_rpc(params, operation):
    try:
        home, store = _profile_store(params.get("profile"), primary=False)
        result = _read_operation(store, params, operation)
        # Refuse results if an administrator changed the profile during the request.
        _assert_current(home, store)
        return {"success": True, **result}
    except (DesktopError, NotebookError) as error:
        return {"success": False, "code": error.code, "error": str(error)}
    except BrainBroError as error:
        return _failed(
            DesktopError(
                error.code.value, "BrainBro read failed; check saved settings and backend support."
            )
        )


def list_rpc(params: dict, *, session_id: str | None = None) -> dict:
    return _read_rpc(params, "list")


def detail_rpc(params: dict, *, session_id: str | None = None) -> dict:
    return _read_rpc(params, "detail")


def stats_rpc(params: dict, *, session_id: str | None = None) -> dict:
    return _read_rpc(params, "stats")


def queue_page_rpc(params: dict, *, session_id: str | None = None) -> dict:
    return _read_rpc(params, "queue_page")


def collections_rpc(params: dict, *, session_id: str | None = None) -> dict:
    try:
        home, store = _profile_store(params.get("profile"), primary=True)
        manager = NotebookManager(store, lambda: _assert_current(home, store))
        return {"success": True, **manager.catalog()}
    except DesktopError as error:
        return _failed(error)
    except BrainBroError as error:
        return _failed(DesktopError(error.code.value, "Could not load authorized collections."))


def manage_rpc(params: dict, *, session_id: str | None = None) -> dict:
    try:
        home, store = _profile_store(params.get("profile"), primary=True)
        manager = NotebookManager(store, lambda: _assert_current(home, store))
        action = params.get("action")
        if not isinstance(action, str):
            raise NotebookError("invalid_arguments", "Choose a notebook action.")
        return {"success": True, **manager.mutate(action, params)}
    except (DesktopError, NotebookError) as error:
        return {"success": False, "code": error.code, "error": str(error)}
    except BrainBroError as error:
        # Never forward upstream text (it can contain private note/collection data).
        # Mutations are never automatically retried.
        return _failed(
            DesktopError(error.code.value, "Action not verified. Refresh before retrying.")
        )
