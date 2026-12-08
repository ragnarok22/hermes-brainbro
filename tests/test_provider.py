import importlib
import sys
import types
import unittest
from dataclasses import dataclass
from unittest.mock import MagicMock, patch

from brainbro_memory.client import BrainBroError


@dataclass
class RecallStatus:
    provider_label: str
    count: int


class ProviderTests(unittest.TestCase):
    def setUp(self):
        # Minimal Hermes contract: no live Hermes install needed for unit tests.
        agent = types.ModuleType("agent")
        memory = types.ModuleType("agent.memory_provider")
        memory.__dict__.update(
            MemoryProvider=type("MemoryProvider", (), {}),
            RecallStatus=RecallStatus,
            is_trivial_prompt=lambda query: not query or query == "hi",
        )
        cli = types.ModuleType("hermes_cli")
        config = types.ModuleType("hermes_cli.config")
        config.__dict__.update(get_env_value=lambda key: None)
        self.modules = patch.dict(
            sys.modules,
            {
                "agent": agent,
                "agent.memory_provider": memory,
                "hermes_cli": cli,
                "hermes_cli.config": config,
            },
        )
        self.modules.start()
        self.addCleanup(self.modules.stop)
        self.module = importlib.import_module("brainbro_memory.provider")
        self.provider = self.module.BrainBroMemoryProvider()
        self.provider._store = MagicMock()
        self.provider._writable = True
        self.provider._primary = True

    def test_recall_and_reset(self):
        self.provider._store.search.return_value = [{"title": "uv", "body": "Use uv"}]
        self.assertIn("Use uv", self.provider.prefetch("package managers"))
        self.assertEqual(self.provider.recall_status().count, 1)
        self.assertEqual(self.provider.prefetch("hi"), "")
        self.assertIsNone(self.provider.recall_status())

    def test_outage(self):
        self.provider._store.search.side_effect = BrainBroError("unavailable")
        self.assertEqual(self.provider.prefetch("package managers"), "")
        self.assertIsNone(self.provider.recall_status())

    def test_mirror(self):
        self.provider.on_memory_write("add", "user", "Uses uv")
        self.provider._store.remember.assert_called_once_with("user", "Uses uv")
        self.provider.on_memory_write(
            "replace", "user", "Uses Ruff", {"previous_content": "Uses uv"}
        )
        self.provider._store.replace.assert_called_once_with("user", "Uses uv", "Uses Ruff")

    def test_skip_unverified_mutation(self):
        self.provider.on_memory_write("remove", "user", "Uses uv")
        self.provider._store.forget.assert_not_called()

    def test_non_primary_cannot_write(self):
        self.provider._writable = False
        result = self.provider.handle_tool_call("brainbro_remember", {"text": "Uses uv"})
        self.assertIn("error", result)
        self.provider._store.remember.assert_not_called()

    def test_schemas_available_before_initialize(self):
        other = self.module.BrainBroMemoryProvider()
        self.assertEqual(len(other.get_tool_schemas()), 4)

    def test_instances_not_shared(self):
        other = self.module.BrainBroMemoryProvider()
        self.assertIsNone(other._store)
