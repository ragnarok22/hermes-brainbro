import importlib
import sys
import types
from dataclasses import dataclass
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest


@dataclass
class RecallStatus:
    provider_label: str
    count: int


@pytest.fixture
def hermes(tmp_path):
    """Simulate the host API; a separate contract runs with the real Hermes loader."""
    memory = types.ModuleType("agent.memory_provider")
    memory.__dict__.update(
        MemoryProvider=type("MemoryProvider", (), {}),
        RecallStatus=RecallStatus,
        is_trivial_prompt=lambda query: not query or query == "hi",
    )
    env = {
        "BRAINBRO_MCP_URL": "https://alpha.example.invalid/api/mcp",
        "BRAINBRO_API_TOKEN": "fake-token",
        "BRAINBRO_MODE": "read-write",
        "BRAINBRO_DEFAULT_COLLECTION_ID": "00000000-0000-0000-0000-000000000001",
    }
    secrets = types.ModuleType("agent.secret_scope")
    secrets.__dict__.update(
        build_profile_secret_scope=Mock(side_effect=lambda *args, **kwargs: dict(env)),
        current_secret_scope_home=Mock(return_value=None),
        load_env_file=Mock(side_effect=lambda path: dict(env)),
        serves_routed_profile=Mock(return_value=False),
    )
    builtin = types.ModuleType("tools.memory_tool")
    builtin.__dict__.update(
        get_builtin_memory_store_flags=Mock(return_value=(True, True)),
        ENTRY_DELIMITER="\n§\n",
    )
    constants = types.ModuleType("hermes_constants")
    constants.__dict__.update(
        get_hermes_home=Mock(return_value=str(tmp_path)),
        get_hermes_home_override=Mock(return_value=None),
        profile_name_for_home=Mock(return_value="alpha"),
    )
    with patch.dict(
        sys.modules,
        {
            "agent": types.ModuleType("agent"),
            "agent.memory_provider": memory,
            "agent.secret_scope": secrets,
            "hermes_constants": constants,
            "tools.memory_tool": builtin,
        },
    ):
        yield SimpleNamespace(
            home=tmp_path,
            env=env,
            secrets=secrets,
            constants=constants,
            builtin=builtin,
            provider=importlib.import_module("brainbro_memory.provider"),
            desktop=importlib.import_module("brainbro_memory.desktop"),
            profile=importlib.import_module("brainbro_memory.profile"),
        )
