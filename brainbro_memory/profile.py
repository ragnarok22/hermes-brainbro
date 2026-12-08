"""Load settings owned by the active Hermes profile."""

from pathlib import Path

from agent.secret_scope import (
    build_profile_secret_scope,
    current_secret_scope_home,
    load_env_file,
    serves_routed_profile,
)
from hermes_constants import get_hermes_home, get_hermes_home_override

from .config import Settings, schema


class ProfileError(ValueError):
    """Hermes did not provide a safe, unambiguous profile scope."""


def active_profile_home() -> Path:
    if serves_routed_profile() and not get_hermes_home_override():
        raise ProfileError("No active Hermes profile scope.")
    try:
        home = Path(get_hermes_home()).resolve(strict=True)
        stamped = current_secret_scope_home()
        stamped_home = Path(stamped).resolve(strict=True) if stamped else home
    except (OSError, RuntimeError, ValueError):
        raise ProfileError("Cannot resolve the active Hermes profile.") from None
    if stamped_home != home:
        raise ProfileError("Hermes profile identity mismatch.")
    return home


def profile_settings(home: Path) -> Settings:
    """Use Hermes' dotenv parser and reject ambient, shared and aliased values."""
    env_path = home / ".env"
    try:
        if env_path.is_symlink():
            raise ProfileError("Use the profile's own BrainBro .env file.")
        owned = load_env_file(env_path)
        scoped = build_profile_secret_scope(home, process_home=False)
    except (OSError, RuntimeError):
        raise ProfileError("Cannot read the active Hermes profile settings.") from None
    for entry in schema():
        name = entry["env_var"]
        value = owned.get(name)
        if (value is not None and "${" in value) or scoped.get(name) != value:
            raise ValueError("Shared or overridden BrainBro profile settings are not supported.")
    return Settings.from_reader(owned.get)
