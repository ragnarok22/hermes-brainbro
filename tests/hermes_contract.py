"""Exercise Hermes' Git Market installers, memory discovery and Desktop RPC."""

import json
import os
import shutil
import subprocess
import sys
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
from unittest.mock import patch

RPC = "plugin.brainbro.desktop.search"
COLLECTIONS = {
    "alpha": "00000000-0000-0000-0000-000000000001",
    "beta": "00000000-0000-0000-0000-000000000002",
}


def git(directory: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(directory), *args], text=True).strip()


@contextmanager
def serving(home: Path):
    constants = import_module("hermes_constants")
    secrets = import_module("agent.secret_scope")
    override = constants.set_hermes_home_override(str(home))
    scope = secrets.set_secret_scope(
        secrets.build_profile_secret_scope(home), profile_home=str(home)
    )
    try:
        yield
    finally:
        secrets.reset_secret_scope(scope)
        constants.reset_hermes_home_override(override)


@contextmanager
def fake_brainbro():
    requests: list[tuple[str, str | None, str]] = []

    class MCP(BaseHTTPRequestHandler):
        def do_POST(self):
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            method = request["method"]
            profile = self.path.removeprefix("/")
            authorization = self.headers.get("Authorization")
            requests.append((self.path, authorization, method))
            if profile not in COLLECTIONS or authorization != f"Bearer fake-{profile}":
                self.send_error(401)
                return
            if method == "notifications/initialized":
                self.send_response(202)
                self.end_headers()
                return
            if method == "initialize":
                result = {"protocolVersion": "2025-11-25"}
            else:
                assert method == "tools/call"
                assert request["params"]["name"] == "memory_search"
                assert request["params"]["arguments"]["collection_id"] == COLLECTIONS[profile]
                note = {
                    "id": "00000000-0000-0000-0000-000000000003",
                    "kind": "note",
                    "collections": [{"id": COLLECTIONS[profile]}],
                    "title": f"{profile} note",
                    "body": f"{profile} excerpt",
                }
                result = {"structuredContent": {"items": [note]}}
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(
                json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": result}).encode()
            )

        def log_request(self, *args, **kwargs):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), MCP) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", requests
        finally:
            server.shutdown()
            thread.join()


def install_from_git(source: Path, home: Path, revision: str) -> None:
    inspect = import_module("hermes_cli.plugins_cmd_inspect").inspect_plugin_source
    desktop_install = import_module("hermes_cli.desktop_plugin_install").install_desktop_plugin
    agent_install = import_module("hermes_cli.plugins_cmd").dashboard_install_plugin

    identifier = source.as_uri()
    inspected = inspect(identifier)
    assert inspected["ok"] and inspected["agent"] and inspected["desktop"], inspected
    assert inspected["sha"] == revision and inspected["agent_name"] == "brainbro", inspected
    desktop = desktop_install(identifier, ref=revision)
    assert desktop["ok"] and desktop["sha"] == revision, desktop
    assert (Path(desktop["path"]) / "plugin.js").read_bytes() == (
        source / "desktop/plugin.js"
    ).read_bytes()

    for profile in COLLECTIONS:
        profile_home = home / "profiles" / profile
        with serving(profile_home):
            installed = agent_install(
                identifier, force=False, enable=True, ref=revision, inspected_sha=revision
            )
            assert installed["ok"] and installed["enabled"], installed
            assert git(profile_home / "plugins/brainbro", "rev-parse", "HEAD") == revision


def verify_profiles(home: Path, requests: list) -> None:
    secrets = import_module("agent.secret_scope")
    memory_manager = import_module("agent.memory_manager").MemoryManager
    inject_tools = import_module("agent.memory_manager_tools").inject_memory_provider_tools
    load_provider = import_module("plugins.memory").load_memory_provider
    lookup_rpc = import_module("hermes_cli.plugin_rpc").plugin_rpc_handler
    alpha, beta = (home / "profiles" / profile for profile in COLLECTIONS)

    multiplex = secrets.set_multiplex_context(True)
    try:
        providers = {}
        for profile, profile_home in (("alpha", alpha), ("beta", beta)):
            with serving(profile_home):
                # Market renders the panel before an agent session initializes the provider.
                search = lookup_rpc(RPC)
                assert callable(search), f"Desktop RPC was not registered for {profile}"
                result = search({"profile": profile, "query": "notes"}, session_id=None)
                assert result["success"] and result["items"][0]["body"] == f"{profile} excerpt", (
                    result
                )

                provider = load_provider("brainbro")
                assert provider and provider.name == "brainbro" and provider.is_available()
                manager = memory_manager()
                manager.add_provider(provider)
                manager.initialize_all(f"session-{profile}", agent_context="primary")
                agent = SimpleNamespace(
                    _memory_manager=manager, enabled_toolsets=["memory"], tools=[]
                )
                inject_tools(agent)
                expected_tools = {"brainbro_status", "brainbro_search"}
                if profile == "beta":
                    expected_tools.update(("brainbro_remember", "brainbro_forget"))
                    assert manager.has_tool("brainbro_remember")
                    assert manager.has_tool("brainbro_forget")
                assert {tool["function"]["name"] for tool in agent.tools} == expected_tools
                assert f"{profile} excerpt" in provider.prefetch("package managers")
                assert provider.recall_status().count == 1
                providers[profile] = provider
        assert {call[:2] for call in requests} == {
            ("/alpha", "Bearer fake-alpha"),
            ("/beta", "Bearer fake-beta"),
        }

        before = len(requests)
        with serving(beta):
            search = lookup_rpc(RPC)
            assert not search({"profile": "alpha", "query": "notes"}, session_id=None)["success"]
            assert providers["alpha"].prefetch("package managers") == ""
            assert providers["alpha"].recall_status() is None
        beta_env = beta / ".env"
        beta_env.write_text(
            "\n".join(
                line
                for line in beta_env.read_text().splitlines()
                if not line.startswith("BRAINBRO_API_TOKEN=")
            )
        )
        with serving(beta):
            search = lookup_rpc(RPC)
            assert not search({"profile": "beta", "query": "notes"}, session_id=None)["success"]
            assert not providers["beta"].is_available()
            assert providers["beta"].prefetch("package managers") == ""
        assert len(requests) == before, "A refused profile made an MCP request"
        for profile, profile_home in (("alpha", alpha), ("beta", beta)):
            with serving(profile_home):
                providers[profile].shutdown()
    finally:
        secrets.reset_multiplex_context(multiplex)


def main():
    source = Path(sys.argv[1]).resolve()
    with TemporaryDirectory() as directory, fake_brainbro() as (endpoint, requests):
        root = Path(directory)
        repo = root / "source"
        shutil.copytree(source, repo)
        git(repo, "init", "-q")
        git(repo, "add", ".")
        git(
            repo,
            "-c",
            "user.name=Contract",
            "-c",
            "user.email=ci@example.invalid",
            "commit",
            "-qm",
            "BrainBro contract",
        )
        revision = git(repo, "rev-parse", "HEAD")
        home = root / ".hermes"
        home.mkdir()
        for profile, collection in COLLECTIONS.items():
            profile_home = home / "profiles" / profile
            profile_home.mkdir(parents=True)
            (profile_home / ".env").write_text(
                f"BRAINBRO_MCP_URL={endpoint}/{profile}\n"
                f"BRAINBRO_API_TOKEN=fake-{profile}\n"
                f"BRAINBRO_COLLECTION_ID={collection}\n"
                + ("BRAINBRO_MODE=read-write\n" if profile == "beta" else "")
            )
            (profile_home / "config.yaml").write_text("memory:\n  provider: brainbro\n")

        # The real Market Git paths read this disposable repository, even for an unpublished PR.
        with patch.dict(
            os.environ,
            {
                "HERMES_HOME": str(home),
                "BRAINBRO_MCP_URL": f"{endpoint}/alpha",
                "BRAINBRO_API_TOKEN": "fake-alpha",
                "BRAINBRO_COLLECTION_ID": COLLECTIONS["alpha"],
            },
        ):
            install_from_git(repo, home, revision)
            verify_profiles(home, requests)
    print("PASS: real Hermes Git installers, memory loader, Desktop RPC and profile isolation.")


if __name__ == "__main__":
    main()
