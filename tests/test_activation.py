import json
import sys
from contextlib import nullcontext
from importlib import import_module
from types import ModuleType
from unittest.mock import Mock, patch

import pytest

from brainbro_memory.client import BrainBroError


@pytest.fixture
def activation(hermes, monkeypatch):
    effective = {"memory": {"provider": "brainbro"}, "unrelated": {"keep": 1}}
    config = ModuleType("hermes_cli.config")

    def save_config(update, *, merge_existing):
        assert merge_existing
        effective["memory"].update(update["memory"])

    config.__dict__.update(
        load_config_readonly=Mock(return_value=effective),
        save_config=Mock(side_effect=save_config),
    )
    backend = ModuleType("hermes_cli.config_backend")
    backend.__dict__["CONFIG_MUTATION_LOCK"] = nullcontext()
    monkeypatch.setitem(sys.modules, "hermes_cli.config", config)
    monkeypatch.setitem(sys.modules, "hermes_cli.config_backend", backend)
    hermes.builtin.get_builtin_memory_store_flags.side_effect = lambda cfg: (
        cfg["memory"].get("memory_enabled", True),
        cfg["memory"].get("user_profile_enabled", True),
    )
    module = import_module("brainbro_memory.activation")
    with patch.object(module, "MemoryStore") as factory:
        store = factory.return_value
        store.status.return_value = {"ready": True, "server_writable": True, "pending": 0}
        store.outbox.pending.return_value = 0
        store.outbox.mapped.return_value = None
        store.api.verify.return_value = ({hermes.env["BRAINBRO_DEFAULT_COLLECTION_ID"]}, True)
        store.outbox.filter_visible.side_effect = lambda items: items
        yield module, config, effective, store


def test_activate_and_restore(hermes, activation):
    module, config, effective, store = activation
    result = module.activate_primary(str(hermes.home), confirmed_live_session=True)
    assert result == {
        "provider": "brainbro",
        "native_memory_enabled": False,
        "native_user_profile_enabled": True,
        "local_memory_preserved": True,
    }
    store.outbox.ensure_recall.assert_called_once()
    assert effective["unrelated"] == {"keep": 1}
    assert module.restore_native(str(hermes.home))["native_memory_enabled"]
    assert effective["memory"]["provider"] == "builtin"
    assert config.save_config.call_count == 2


def test_activation_requires_live_verified_writable_provider(hermes, activation):
    module, config, effective, store = activation

    def activate():
        return module.activate_primary(str(hermes.home), confirmed_live_session=True)

    with pytest.raises(module.ActivationError, match="gateway session"):
        module.activate_primary(str(hermes.home))
    effective["memory"]["provider"] = "builtin"
    with pytest.raises(module.ActivationError, match="Select BrainBro"):
        activate()
    effective["memory"]["provider"] = "brainbro"
    hermes.env["BRAINBRO_MODE"] = "recall-only"
    with pytest.raises(module.ActivationError, match="read-write"):
        activate()
    hermes.env["BRAINBRO_MODE"] = "read-write"
    store.status.return_value["pending"] = 1
    with pytest.raises(module.ActivationError, match="empty sync queue"):
        activate()
    config.save_config.assert_not_called()


def test_activation_preserves_unverified_native_memory(hermes, activation):
    module, config, _, store = activation
    path = hermes.home / "memories" / "MEMORY.md"
    path.parent.mkdir()
    path.write_text("Private local fact\n§\nSecond local fact")
    before = path.read_bytes()
    with pytest.raises(module.ActivationError, match="2 native memory entries"):
        module.activate_primary(str(hermes.home), confirmed_live_session=True)
    config.save_config.assert_not_called()
    store.outbox.mapped.return_value = "note-id"
    store.api.get.return_value = {"body": "Private local fact"}
    with pytest.raises(module.ActivationError, match="1 native memory entries"):
        module.activate_primary(str(hermes.home), confirmed_live_session=True)
    result = module.activate_primary(
        str(hermes.home), confirmed_live_session=True, retain_local=True
    )
    assert result["local_memory_preserved"] and path.read_bytes() == before


def test_activation_accepts_verified_entries(hermes, activation):
    module, config, _, store = activation
    path = hermes.home / "memories" / "MEMORY.md"
    path.parent.mkdir()
    path.write_text("Verified fact")
    store.outbox.mapped.return_value = "note-id"
    store.api.get.return_value = {"body": "Verified fact"}
    assert module.activate_primary(str(hermes.home), confirmed_live_session=True)
    assert config.save_config.call_count == 1
    assert path.read_text() == "Verified fact"


def test_activation_refuses_changed_or_linked_memory(hermes, activation):
    module, config, _, store = activation
    path = hermes.home / "memories" / "MEMORY.md"
    path.parent.mkdir()
    path.symlink_to(hermes.home / "elsewhere")
    with pytest.raises(module.ActivationError, match="linked"):
        module.activate_primary(str(hermes.home), confirmed_live_session=True)
    path.unlink()
    path.write_text("Old fact")
    store.outbox.mapped.return_value = "note-id"

    def change(*args, **kwargs):
        path.write_text("Changed while verifying")
        return {"body": "Old fact"}

    store.api.get.side_effect = change
    with pytest.raises(module.ActivationError, match="changed"):
        module.activate_primary(str(hermes.home), confirmed_live_session=True)
    config.save_config.assert_not_called()


def test_activation_refuses_drift_and_unavailable_backend(hermes, activation):
    module, config, effective, store = activation
    store.outbox.ensure_recall.side_effect = BrainBroError("Blocked")
    with pytest.raises(BrainBroError):
        module.activate_primary(str(hermes.home), confirmed_live_session=True)
    config.save_config.assert_not_called()
    store.outbox.ensure_recall.side_effect = None
    config.save_config.side_effect = None
    with pytest.raises(module.ActivationError, match="effective memory configuration"):
        module.activate_primary(str(hermes.home), confirmed_live_session=True)
    effective["memory"]["provider"] = "another-provider"
    with pytest.raises(module.ActivationError, match="different memory provider"):
        module.restore_native(str(hermes.home))


def test_activation_cli_reports_safe_result(hermes, activation, monkeypatch, capsys):
    module, _, _, _ = activation
    monkeypatch.setattr(
        sys, "argv", ["activation", "--home", str(hermes.home), "--confirm-live-session"]
    )
    module.main()
    assert json.loads(capsys.readouterr().out)["native_memory_enabled"] is False
    monkeypatch.setattr(sys, "argv", ["activation", "--home", str(hermes.home), "--restore-native"])
    module.main()
    assert json.loads(capsys.readouterr().out)["native_memory_enabled"] is True
