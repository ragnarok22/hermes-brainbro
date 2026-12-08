"""Profile-routed BrainBro operations requested by Hermes Desktop."""

from pathlib import Path

from hermes_constants import profile_name_for_home

from .client import BrainBroClient, BrainBroError
from .profile import ProfileError, active_profile_home, profile_settings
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
        settings = profile_settings(home)
    except ValueError:
        raise DesktopError("configuration", "Configure BrainBro in this profile's .env.") from None
    return home, MemoryStore(BrainBroClient(settings), home, primary=primary)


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
        _, store = _profile_store(params.get("profile"), primary=False)
        return {"success": True, "items": store.search(query)}
    except DesktopError as error:
        return _failed(error)
    except BrainBroError:
        return _failed(
            DesktopError("search_failed", "BrainBro search failed. Check the connection and token.")
        )


def status_rpc(params: dict, *, session_id: str | None = None) -> dict:
    try:
        _, store = _profile_store(params.get("profile"), primary=True)
        status = store.status()
        status.pop("collection_id")
        return {"success": True, "status": status}
    except DesktopError as error:
        return _failed(error)
    except BrainBroError:
        return _local_state_unavailable()


def sync_status_rpc(params: dict, *, session_id: str | None = None) -> dict:
    try:
        _, store = _profile_store(params.get("profile"), primary=True)
        return {"success": True, "sync": store.sync_status()}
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
        try:
            if profile_settings(home) != store.settings:
                raise ValueError
        except ValueError:
            return _failed(DesktopError("configuration_changed", "BrainBro settings changed."))

        applied = store.replay()
        return {"success": True, "applied": applied, "sync": store.sync_status()}
    except DesktopError as error:
        return _failed(error)
    except BrainBroError:
        return _local_state_unavailable()
