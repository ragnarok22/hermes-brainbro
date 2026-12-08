"""Resolve credentials from the active profile only (UniFi policy)."""

from importlib import import_module
from pathlib import Path

from .config import Settings

KEYS = (
    "BRAINBRO_MCP_URL",
    "BRAINBRO_API_TOKEN",
    "BRAINBRO_COLLECTION_ID",
    "BRAINBRO_MODE",
    "BRAINBRO_TIMEOUT",
    "BRAINBRO_RECALL_LIMIT",
)


def profile_settings(expected_home=None):
    try:
        constants = import_module("hermes_constants")
        secrets = import_module("agent.secret_scope")
        override = constants.get_hermes_home_override()
        if secrets.serves_routed_profile() and not override:
            raise ValueError("Missing active profile.")
        home = Path(constants.get_hermes_home()).resolve(strict=True)
        if expected_home and Path(expected_home).resolve(strict=True) != home:
            raise ValueError("Profile mismatch.")
        stamped = secrets.current_secret_scope_home()
        if stamped and Path(stamped).resolve(strict=True) != home:
            raise ValueError("Secret scope mismatch.")
        env_path = home / ".env"
        if env_path.is_symlink() or env_path.resolve().parent != home:
            raise ValueError("Shared credentials refused.")
        owned = secrets.load_env_file(env_path)
        scoped = secrets.build_profile_secret_scope(home, process_home=False)
        for name in KEYS:
            value = owned.get(name)
            if (value is not None and "${" in value) or scoped.get(name) != value:
                raise ValueError("Shared or overridden credentials refused.")
        settings = Settings.from_reader(owned.get)
        return home, settings
    except Exception:
        raise ValueError("BrainBro requires explicit, valid profile-owned settings.") from None
