"""Load and update settings owned by the active Hermes profile."""

import codecs
import json
import os
from dataclasses import replace
from io import StringIO
from pathlib import Path
from tempfile import NamedTemporaryFile

from agent.secret_scope import (
    build_profile_secret_scope,
    current_secret_scope_home,
    load_env_file,
    serves_routed_profile,
)
from dotenv.parser import parse_stream
from hermes_constants import get_hermes_home, get_hermes_home_override

from .client import BrainBroClient, BrainBroError, ErrorCode
from .config import Settings, schema
from .oauth import OAuthSession
from .official import OfficialAPI
from .outbox import fingerprint

ENV_BY_FIELD = {field["key"]: field["env_var"] for field in schema()}


class ProfileError(ValueError):
    """Hermes did not provide a safe, unambiguous profile scope."""


def active_profile_home(*, expected_home: str | None = None) -> Path:
    stamped = current_secret_scope_home()
    # The native config routes can bind the launch profile by stamp alone, even
    # on a multiplexed backend. Require it to agree with the hook's explicit home.
    if (
        serves_routed_profile()
        and not get_hermes_home_override()
        and not (expected_home and stamped)
    ):
        raise ProfileError("No active Hermes profile scope.")
    try:
        home = Path(get_hermes_home()).resolve(strict=True)
        stamped_home = Path(stamped).resolve(strict=True) if stamped else home
        requested_home = Path(expected_home).resolve(strict=True) if expected_home else home
    except (OSError, RuntimeError, ValueError):
        raise ProfileError("Cannot resolve the active Hermes profile.") from None
    if stamped_home != home or requested_home != home:
        raise ProfileError("Hermes profile identity mismatch.")
    return home


def _profile_env(home: Path) -> dict[str, str]:
    env_path = home / ".env"
    try:
        if env_path.is_symlink():
            raise ProfileError("Use the profile's own BrainBro .env file.")
        owned = load_env_file(env_path)
        scoped = build_profile_secret_scope(home, process_home=False)
    except (OSError, RuntimeError):
        raise ProfileError("Cannot read the active Hermes profile settings.") from None
    for name in ENV_BY_FIELD.values():
        value = owned.get(name)
        if (value is not None and "${" in value) or scoped.get(name) != value:
            raise ProfileError("Shared or overridden BrainBro profile settings are not supported.")
    return owned


def profile_settings(home: Path) -> Settings:
    """Use Hermes' dotenv parser and reject ambient, shared and aliased values."""
    return _bound_settings(home, _profile_env(home))


def _bound_settings(home, values):
    settings = Settings.from_reader(values.get)
    if settings.auth == "oauth":
        return replace(settings, oauth=OAuthSession.current(home, settings.url))
    return settings


def resolve_profile_settings(home: Path) -> Settings:
    """Discover and persist a default once, before opening any local queue."""
    settings = profile_settings(home)
    if settings.collection_id:
        return settings

    from hermes_cli.config import _env_write_lock, invalidate_env_cache, require_env_writable

    path = home / ".env"
    name = "BRAINBRO_DEFAULT_COLLECTION_ID"
    try:
        with _env_write_lock(path):
            # Another session or the administrator may have set it already.
            owned = _profile_env(home)
            settings = _bound_settings(home, owned)
            if settings.collection_id:
                return settings
            selected = OfficialAPI(BrainBroClient(settings)).discover_default()
            if (
                active_profile_home(expected_home=str(home)) != home
                or _profile_env(home) != owned
                or profile_settings(home) != settings
            ):
                raise ProfileError("BrainBro settings changed during collection discovery.")
            # Do not silently select a different destination for a profile
            # that already has queue or recall-guard state.
            directory = home / "brainbro-memory"
            scope = fingerprint(settings.url + "\n" + selected)
            existing = list(directory.glob("*.sqlite3")) + list(directory.glob("*.guard"))
            if any(item.stem != scope for item in existing):
                raise BrainBroError(
                    "Set the previous default collection explicitly and reconcile local state.",
                    code=ErrorCode.RECONCILIATION_REQUIRED,
                )
            require_env_writable(name, "set")
            _replace_env_fields(path, {name: selected}, {**owned, name: selected})
            invalidate_env_cache()
            return replace(settings, collection_id=selected)
    except OSError:
        raise BrainBroError(
            "Could not save the default BrainBro collection.",
            code=ErrorCode.LOCAL_STATE_UNAVAILABLE,
        ) from None


def read_profile_config(hermes_home: str) -> dict:
    owned = _profile_env(active_profile_home(expected_home=hermes_home))
    values = {}
    for field, name in ENV_BY_FIELD.items():
        value = owned.get(name, "").strip()
        if value:
            values[field] = True if field == "api_token" else value
    return {"values": values}


def write_profile_config(values: dict, hermes_home: str) -> None:
    from hermes_cli.config import (
        _env_write_lock,
        invalidate_env_cache,
        normalize_env_value_for_write,
        require_env_writable,
    )

    home = active_profile_home(expected_home=hermes_home)
    path = home / ".env"
    updates = {}
    for field, name in ENV_BY_FIELD.items():
        if field not in values:
            continue
        value = "" if values[field] is None else str(values[field]).strip()
        if field in {"api_token", "default_collection_id"} and not value:
            continue
        updates[name] = value

    # Take the same lock as Hermes' CLI and other .env writers, including during validation.
    with _env_write_lock(path):
        owned = _profile_env(home)
        candidate = Settings.from_reader((owned | updates).get)
        previous_url = owned.get("BRAINBRO_MCP_URL", "").strip()
        previous_token = owned.get("BRAINBRO_API_TOKEN", "").strip()
        for name, value in updates.items():
            if "${" in value or normalize_env_value_for_write(name, value) != value:
                raise ValueError(f"{name} must be a literal single-line value.")
            require_env_writable(name, "set" if value else "remove")
        if (
            previous_url
            and candidate.url != previous_url
            and previous_token
            and previous_token == candidate.token
        ):
            raise ValueError("Changing the MCP endpoint requires a new API token.")
        if updates:
            expected = {name: value for name, value in owned.items() if name not in updates}
            expected.update((name, value) for name, value in updates.items() if value)
            _replace_env_fields(path, updates, expected)
            invalidate_env_cache()


def _replace_env_fields(path: Path, updates: dict[str, str], expected: dict[str, str]) -> None:
    try:
        with open(
            path, "rb", opener=lambda name, flags: os.open(name, flags | os.O_NOFOLLOW)
        ) as env:
            original = env.read()
            mode = 0o600
    except FileNotFoundError:
        original = b""
        mode = 0o600

    bom = codecs.BOM_UTF8 if original.startswith(codecs.BOM_UTF8) else b""
    raw = original.removeprefix(bom)
    encoding = "utf-8"
    try:
        text = raw.decode(encoding)
    except UnicodeDecodeError:
        encoding = "latin-1"
        text = raw.decode(encoding)

    # Edit whole assignments and remove duplicates without touching multiline
    # values and comments belonging to other settings.
    kept = "".join(
        binding.original.string
        for binding in parse_stream(StringIO(text))
        if binding.error or binding.key not in updates
    )
    if kept and not kept.endswith("\n"):
        kept += "\n"
    new_lines = "".join(
        f"{key}={json.dumps(value, ensure_ascii=False)}\n"
        for key, value in updates.items()
        if value
    )
    try:
        updated = bom + (kept + new_lines).encode(encoding)
    except UnicodeEncodeError:
        raise ValueError("Save the profile's .env as UTF-8 before adding this value.") from None

    with NamedTemporaryFile(dir=path.parent, prefix=".env_", delete=False) as staged:
        try:
            staged.write(updated)
            staged.flush()
            os.fchmod(staged.fileno(), mode)
            os.fsync(staged.fileno())
            staged.close()
            if load_env_file(Path(staged.name)) != expected:
                raise ProfileError("Could not preserve this profile's .env settings.")
            if path.is_symlink():
                raise ProfileError("Use the profile's own BrainBro .env file.")
            os.replace(staged.name, path)
        finally:
            Path(staged.name).unlink(missing_ok=True)
