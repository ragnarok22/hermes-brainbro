"""Profile-routed, read-only BrainBro search for Hermes Desktop."""

from hermes_constants import profile_name_for_home

from .client import BrainBroClient, BrainBroError
from .profile import ProfileError, active_profile_home, profile_settings
from .store import MemoryStore


def search_rpc(params: dict, *, session_id: str | None = None) -> dict:
    query = params.get("query")
    profile = params.get("profile")
    if (
        not isinstance(query, str)
        or not 1 <= len(query) <= 500
        or not query.strip()
        or not isinstance(profile, str)
        or not profile
    ):
        return {
            "success": False,
            "code": "invalid_arguments",
            "error": "Enter a search query of 1–500 characters.",
        }

    try:
        home = active_profile_home()
        # Hermes routes the request. The parameter can only assert its destination.
        if profile_name_for_home(home) != profile:
            raise ProfileError("Hermes profile identity mismatch.")
    except ProfileError:
        return {
            "success": False,
            "code": "profile_scope",
            "error": "This Hermes profile could not be verified.",
        }

    try:
        settings = profile_settings(home)
    except ValueError:
        return {
            "success": False,
            "code": "configuration",
            "error": "Configure BrainBro in this profile's .env.",
        }

    try:
        store = MemoryStore(BrainBroClient(settings), home, primary=False)
        return {"success": True, "items": store.search(query)}
    except BrainBroError:
        return {
            "success": False,
            "code": "search_failed",
            "error": "BrainBro search failed. Check the connection and token.",
        }
