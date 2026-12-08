"""Use the actual Hermes loader and profile resolver; no live credentials."""

import importlib
import os
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
COLLECTION = "00000000-0000-0000-0000-000000000001"


def main():
    constants = importlib.import_module("hermes_constants")
    secrets = importlib.import_module("agent.secret_scope")
    memory = importlib.import_module("plugins.memory")
    with TemporaryDirectory() as tmp:
        homes = [Path(tmp) / "claudio", Path(tmp) / "hephaestus"]
        for index, home in enumerate(homes):
            (home / "plugins").mkdir(parents=True)
            shutil.copytree(
                ROOT,
                home / "plugins" / "brainbro",
                ignore=shutil.ignore_patterns(".git", ".venv", "hermes-upstream", "__pycache__"),
            )
            (home / ".env").write_text(
                f"BRAINBRO_MCP_URL=https://profile-{index}.invalid/api/mcp\n"
                f"BRAINBRO_API_TOKEN=fake-profile-{index}\n"
                f"BRAINBRO_COLLECTION_ID={COLLECTION}\n"
            )
        with patch.dict(
            os.environ, {"HERMES_HOME": str(homes[0]), "BRAINBRO_API_TOKEN": "ambient"}
        ):
            secrets.set_multiplex_active(True)
            try:
                providers = []
                for index, home in enumerate(homes):
                    scope = constants.set_hermes_home_override(str(home))
                    try:
                        provider = memory.load_memory_provider("brainbro", register_skills=False)
                        assert provider is not None and provider.is_available()
                        provider.initialize(
                            "session", hermes_home=str(home), agent_context="primary"
                        )
                        assert provider._store.settings.token == f"fake-profile-{index}"
                        assert (
                            provider._store.settings.url
                            == f"https://profile-{index}.invalid/api/mcp"
                        )
                        assert not provider._writable
                        providers.append(provider)
                    finally:
                        constants.reset_hermes_home_override(scope)
                assert providers[0] is not providers[1]
                (homes[1] / ".env").write_text(
                    "BRAINBRO_MCP_URL=https://profile-1.invalid/api/mcp\n"
                    f"BRAINBRO_COLLECTION_ID={COLLECTION}\n"
                )
                scope = constants.set_hermes_home_override(str(homes[1]))
                try:
                    missing = memory.load_memory_provider("brainbro", register_skills=False)
                    assert missing is not None and not missing.is_available()
                finally:
                    constants.reset_hermes_home_override(scope)
            finally:
                secrets.set_multiplex_active(False)
    print("PASS: real Hermes provider loading and profile isolation.")


if __name__ == "__main__":
    main()
