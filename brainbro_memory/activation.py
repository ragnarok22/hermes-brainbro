"""Explicit, staged activation of BrainBro as the primary agent memory.

Run only as the selected profile's administrator, after testing a real gateway
session. Installing/updating a plugin or saving its settings never cuts over
the native memory store.
"""

import argparse
import json

from .client import BrainBroClient, BrainBroError
from .outbox import fact_key
from .profile import active_profile_home, profile_settings, resolve_profile_settings
from .store import MemoryStore


class ActivationError(ValueError):
    """Safe setup error, without credentials or memory contents."""


def _snapshot(home):
    path = home / "memories" / "MEMORY.md"
    if path.is_symlink() or path.parent.is_symlink():
        raise ActivationError("Refusing a linked native memory file. Review it locally.")
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""


def _unverified_count(store, snapshot):
    from tools.memory_tool import ENTRY_DELIMITER

    entries = list(dict.fromkeys(entry.strip() for entry in snapshot.split(ENTRY_DELIMITER)))
    entries = [entry for entry in entries if entry]
    if not entries:
        return 0
    scope, _ = store.api.verify(for_write=True)
    missing = 0
    for entry in entries:
        item_id = store.outbox.mapped(fact_key("memory", entry))
        if item_id is None:
            missing += 1
            continue
        item = store.api.get(item_id, scope, mutation=True)
        if item["body"] != entry or not store.outbox.filter_visible([item]):
            missing += 1
    return missing


def _selected(config):
    memory = config.get("memory")
    return memory.get("provider") if isinstance(memory, dict) else None


def _require_ready(store):
    status = store.status()
    if not status["ready"] or not status["server_writable"] or status["pending"] != 0:
        raise ActivationError("BrainBro must be ready, writable and have an empty sync queue.")


def _save_memory_config(provider, native_enabled):
    from hermes_cli.config import load_config_readonly, save_config
    from tools.memory_tool import get_builtin_memory_store_flags

    save_config(
        {
            "memory": {
                "provider": provider,
                "memory_enabled": native_enabled,
                "user_profile_enabled": True,
            }
        },
        merge_existing=True,
    )
    effective = load_config_readonly()
    if _selected(effective) != provider or get_builtin_memory_store_flags(effective) != (
        native_enabled,
        True,
    ):
        raise ActivationError("The effective memory configuration did not change as requested.")
    return {
        "provider": provider,
        "native_memory_enabled": native_enabled,
        "native_user_profile_enabled": True,
    }


def activate_primary(hermes_home, *, confirmed_live_session=False, retain_local=False):
    """Cut over only after a fresh gateway-session smoke test and reviewed local memory."""
    from hermes_cli.config import load_config_readonly
    from hermes_cli.config_backend import CONFIG_MUTATION_LOCK

    if not confirmed_live_session:
        raise ActivationError("Verify BrainBro in a fresh real gateway session before activation.")
    home = active_profile_home(expected_home=hermes_home)
    if _selected(load_config_readonly()) != "brainbro":
        raise ActivationError("Select BrainBro as this profile's memory provider first.")
    settings = resolve_profile_settings(home)
    if settings.mode != "read-write":
        raise ActivationError("Primary BrainBro memory requires read-write mode.")
    store = MemoryStore(BrainBroClient(settings), home, primary=True)
    _require_ready(store)
    snapshot = _snapshot(home)
    if not retain_local:
        missing = _unverified_count(store, snapshot)
        if missing:
            raise ActivationError(
                f"{missing} native memory entries are not verified in BrainBro. "
                "Review and import them, or explicitly retain the local file."
            )

    # The administrator must quiesce this profile for the cutover. Recheck
    # the snapshot and settings to refuse detected concurrent changes.
    with CONFIG_MUTATION_LOCK:
        active_profile_home(expected_home=str(home))
        if (
            profile_settings(home) != settings
            or _snapshot(home) != snapshot
            or _selected(load_config_readonly()) != "brainbro"
            or store.outbox.pending() != 0
        ):
            raise ActivationError("Profile settings or memory changed. Repeat the preflight.")
        store.outbox.ensure_recall()
        result = _save_memory_config("brainbro", False)
    return {**result, "local_memory_preserved": True}


def restore_native(hermes_home):
    """Explicit rollback before disabling, uninstalling or switching away from BrainBro."""
    from hermes_cli.config import load_config_readonly
    from hermes_cli.config_backend import CONFIG_MUTATION_LOCK

    active_profile_home(expected_home=hermes_home)
    with CONFIG_MUTATION_LOCK:
        if _selected(load_config_readonly()) not in ("brainbro", "builtin"):
            raise ActivationError("A different memory provider is selected. Review it first.")
        return _save_memory_config("builtin", True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", required=True, help="Exact active Hermes profile home.")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--confirm-live-session", action="store_true")
    action.add_argument("--restore-native", action="store_true")
    parser.add_argument(
        "--retain-local",
        action="store_true",
        help="User approved keeping unverified MEMORY.md entries locally without importing them.",
    )
    args = parser.parse_args()
    if args.restore_native and args.retain_local:
        parser.error("--retain-local is only for primary activation")
    try:
        if args.restore_native:
            result = restore_native(args.home)
        else:
            result = activate_primary(
                args.home,
                confirmed_live_session=args.confirm_live_session,
                retain_local=args.retain_local,
            )
    except ActivationError as error:
        parser.exit(1, f"Activation refused: {error}\n")
    except (BrainBroError, ValueError, OSError):
        parser.exit(
            1, "Activation refused. Check the profile, local state and BrainBro connection.\n"
        )
    print(json.dumps(result))


if __name__ == "__main__":
    main()
