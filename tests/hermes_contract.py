"""Exercise Hermes' Git installers, memory discovery, native config and Desktop RPC."""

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
CONFIG_URL = "/api/memory/providers/brainbro/config"
OTHER_ENV = (
    "# Unrelated settings\n"
    "OTHER_VALUE='first line\n"
    "BRAINBRO_RECALL_LIMIT=part of the unrelated value\n"
    "last line'\n"
)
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
    writable: set[str] = set()
    attempts: list[str] = []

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
            note = {
                "id": "00000000-0000-0000-0000-000000000003",
                "kind": "note",
                "status": "organized",
                "collections": [{"id": COLLECTIONS[profile]}],
                "title": f"{profile} note",
                "body": f"{profile} excerpt",
                "score": 1.0,
            }
            if method == "initialize":
                result = {"protocolVersion": "2025-11-25"}
            elif method == "tools/list":
                names = {
                    "search_items",
                    "get_item",
                    "get_items",
                    "list_collections",
                    "list_collection_items",
                }
                if profile in writable:
                    names.update(("capture", "edit_note", "archive", "import_file"))
                result = {"tools": [{"name": name} for name in names]}
            else:
                assert method == "tools/call"
                tool = request["params"]["name"]
                arguments = request["params"]["arguments"]
                match tool:
                    case "list_collections":
                        assert arguments == {}
                        result = {
                            "structuredContent": {
                                "collections": [{"id": COLLECTIONS[profile], "parent": None}]
                            }
                        }
                    case "capture":
                        assert arguments["collection_id"] == COLLECTIONS[profile]
                        assert profile in writable and arguments["text"] == "Queued fixture"
                        attempts.append(arguments["idempotency_key"])
                        result = (
                            {"isError": True, "content": [{"text": "private server error"}]}
                            if len(attempts) == 1
                            else {"structuredContent": {**note, "body": arguments["text"]}}
                        )
                    case "search_items":
                        assert "collection_id" not in arguments
                        result = {"structuredContent": {"items": [note]}}
                    case "get_items":
                        assert arguments["ids"] == [note["id"]]
                        result = {"structuredContent": {"items": [note], "missing": []}}
                    case _:
                        raise AssertionError(f"Unexpected MCP tool: {tool}")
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
            yield f"http://127.0.0.1:{server.server_port}", requests, writable, attempts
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


def verify_profiles(home: Path, requests: list, writable: set, attempts: list) -> None:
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
                expected_tools = {
                    "brainbro_status",
                    "brainbro_search",
                    "brainbro_list_collections",
                    "brainbro_list_notes",
                    "brainbro_get_note",
                }
                if profile == "beta":
                    expected_tools.update(
                        (
                            "brainbro_remember",
                            "brainbro_update",
                            "brainbro_forget",
                        )
                    )
                    assert manager.has_tool("brainbro_remember")
                    assert manager.has_tool("brainbro_update")
                    assert manager.has_tool("brainbro_forget")
                    # Registered for dispatch but hidden from the model without Capture.
                    assert manager.has_tool("brainbro_import_file")
                    assert manager.has_tool("brainbro_edit_note")
                assert {tool["function"]["name"] for tool in agent.tools} == expected_tools
                assert f"{profile} excerpt" in provider.prefetch("package managers")
                assert provider.recall_status().count == 1
                providers[profile] = provider
                verify_desktop_sync(profile, provider, lookup_rpc, requests, writable, attempts)
                if profile == "beta":
                    verify_primary_memory(profile_home, provider)
        assert {call[:2] for call in requests} == {
            ("/alpha", "Bearer fake-alpha"),
            ("/beta", "Bearer fake-beta"),
        }

        before = len(requests)
        with serving(beta):
            search = lookup_rpc(RPC)
            error = search({"profile": "alpha", "query": "notes"}, session_id=None)
            assert not error["success"] and error["code"] == "profile_scope"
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
            error = search({"profile": "beta", "query": "notes"}, session_id=None)
            assert not error["success"] and error["code"] == "configuration"
            assert not providers["beta"].is_available()
            assert providers["beta"].prefetch("package managers") == ""
        assert len(requests) == before, "A refused profile made an MCP request"
        for profile, profile_home in (("alpha", alpha), ("beta", beta)):
            with serving(profile_home):
                providers[profile].shutdown()
    finally:
        secrets.reset_multiplex_context(multiplex)


def verify_desktop_sync(profile, provider, lookup, requests, writable, attempts):
    def desktop(method, **params):
        handler = lookup(f"plugin.brainbro.desktop.{method}")
        assert callable(handler)
        return handler({"profile": profile, **params}, session_id=None)

    status = desktop("status")["status"]
    assert status["connected"] and status["collection_verified"] and not status["server_writable"]
    assert "collection_id" not in status and f"fake-{profile}" not in json.dumps(status)
    before = len(requests)
    assert desktop("retry_sync", profile="other", confirm=True)["code"] == "profile_scope"
    assert desktop("retry_sync", confirm=1)["code"] == "confirmation_required"
    assert len(requests) == before
    if profile == "alpha":
        assert desktop("retry_sync", confirm=True)["code"] == "recall_only"
        assert len(requests) == before
        return

    provider.on_memory_write("add", "user", "Local user profile fixture")
    assert desktop("sync_status")["sync"]["pending"] == 0
    provider.on_memory_write("add", "memory", "Queued fixture")
    assert desktop("sync_status")["sync"]["pending"] == 1
    assert len(requests) == before
    assert desktop("retry_sync", confirm=True)["code"] == "read_only_token"
    assert not attempts

    writable.add(profile)
    rejected = desktop("retry_sync", confirm=True)
    assert rejected["success"] and not rejected["applied"]
    assert rejected["sync"]["pending"] == 1
    assert rejected["sync"]["last_sync_error"] == "tool_refused"
    assert "private server error" not in json.dumps(rejected)
    result = desktop("retry_sync", confirm=True)
    assert result["success"] and result["applied"]
    assert result["sync"]["pending"] == 0 and result["sync"]["last_sync_error"] is None
    assert len(attempts) == 2 and attempts[0] == attempts[1]


def verify_primary_memory(profile_home, provider):
    package = type(provider).__module__.rsplit(".", 1)[0]
    activation = import_module(f"{package}.activation")
    flags = import_module("tools.memory_tool").get_builtin_memory_store_flags
    assert flags() == (True, True)
    result = activation.activate_primary(str(profile_home), confirmed_live_session=True)
    assert result["native_memory_enabled"] is False
    assert flags() == (False, True)
    # A newly initialized provider must observe the actual host flags.
    fresh = type(provider)()
    fresh.initialize("primary-memory", agent_context="primary", hermes_home=str(profile_home))
    assert "brainbro_import_file" in {tool["name"] for tool in fresh.get_tool_schemas()}
    assert "primary store" in fresh.system_prompt_block()
    status = json.loads(fresh.handle_tool_call("brainbro_status", {}))
    assert status["primary_memory_supported"] and status["memory_write_backend"] == "brainbro"
    assert status["native_user_profile_enabled"] and not status["native_memory_enabled"]
    assert status["ready"] and status["pending"] == 0
    fresh.shutdown()
    activation.restore_native(str(profile_home))
    assert flags() == (True, True)


def verify_native_config(home: Path, endpoint: str) -> None:
    fastapi = import_module("fastapi")
    router = import_module("hermes_cli.web_routers.memory_providers").router
    app = fastapi.FastAPI()
    app.include_router(router)
    test_client = import_module("starlette.testclient").TestClient
    load_provider = import_module("plugins.memory").load_memory_provider
    alpha_env = home / "profiles/alpha/.env"
    beta = home / "profiles/beta"
    beta_env = beta / ".env"
    alpha_original = alpha_env.read_bytes()
    alpha = {"surface": "declared", "profile": "alpha"}
    beta_params = {"surface": "declared", "profile": "beta"}

    with test_client(app) as client:
        response = client.get(CONFIG_URL, params=alpha)
        assert response.status_code == 200, response.text
        fields = {field["key"]: field for field in response.json()["fields"]}
        assert fields["mcp_url"]["value"] == f"{endpoint}/alpha"
        assert fields["mode"]["value"] == "recall-only"
        assert fields["api_token"]["is_set"] and fields["api_token"]["value"] == ""
        assert "fake-alpha" not in response.text
        with serving(alpha_env.parent):
            wizard = load_provider("brainbro").get_config_schema()
        assert fields.keys() == {field["key"] for field in wizard}
        assert all(
            fields[field["key"]]["value"] == field["default"]
            for field in wizard
            if "default" in field
        )

        response = client.get(CONFIG_URL, params=beta_params)
        assert response.status_code == 200, response.text
        fields = {field["key"]: field for field in response.json()["fields"]}
        assert not fields["api_token"]["is_set"] and not fields["mcp_url"]["is_set"]
        original_config = (beta / "config.yaml").read_bytes()
        response = client.put(CONFIG_URL, params=beta_params, json={"values": {"timeout": "4"}})
        assert response.status_code == 400, response.text
        assert beta_env.read_text() == OTHER_ENV
        assert (beta / "config.yaml").read_bytes() == original_config

        # OAuth profiles can be saved before the operator opens the browser.
        response = client.put(
            CONFIG_URL,
            params=beta_params,
            json={"values": {"mcp_url": f"{endpoint}/api/mcp", "auth": "oauth"}},
        )
        assert response.status_code == 200, response.text
        with serving(beta):
            assert not load_provider("brainbro").is_available()
            handler = import_module("hermes_cli.plugin_rpc").plugin_rpc_handler(
                "plugin.brainbro.desktop.status"
            )
            assert handler({"profile": "beta"}, session_id=None)["code"] == "oauth_required"
        assert "BRAINBRO_API_TOKEN" not in beta_env.read_text()
        values = {
            "mcp_url": f"{endpoint}/beta",
            "auth": "token",
            "default_collection_id": COLLECTIONS["beta"],
            "api_token": "initial-token",
            "mode": "read-write",
            "timeout": 0.5,
            "import_timeout": 45,
            "recall_limit": 6,
        }
        response = client.put(CONFIG_URL, params=beta_params, json={"values": values})
        assert response.status_code == 200, response.text
        with serving(beta):
            config = import_module("hermes_cli.config")
            assert config.load_config()["memory"]["provider"] == "brainbro"
            assert load_provider("brainbro").is_available()

        # Update an already-configured profile. An invalid number must not
        # rotate the token; a blank token must leave the saved one intact.
        before = beta_env.read_bytes()
        response = client.put(
            CONFIG_URL,
            params=beta_params,
            json={"values": {"api_token": "new-token", "recall_limit": 1.5}},
        )
        assert response.status_code == 400, response.text
        assert beta_env.read_bytes() == before
        response = client.put(
            CONFIG_URL, params=beta_params, json={"values": {"api_token": "", "recall_limit": ""}}
        )
        assert response.status_code == 200, response.text
        with serving(beta):
            assert config.load_env()["BRAINBRO_API_TOKEN"] == "initial-token"
        response = client.put(
            CONFIG_URL, params=beta_params, json={"values": {"api_token": "fake-beta"}}
        )
        assert response.status_code == 200, response.text
        response = client.get(CONFIG_URL, params=beta_params)
        assert response.status_code == 200, response.text
        assert "fake-beta" not in response.text
        fields = {field["key"]: field for field in response.json()["fields"]}
        assert fields["recall_limit"]["value"] == "5" and not fields["recall_limit"]["is_set"]
        assert fields["timeout"]["value"] == "0.5"
        assert fields["import_timeout"]["value"] == "45"
        assert fields["api_token"]["is_set"] and fields["api_token"]["value"] == ""
        assert beta_env.read_text().startswith(OTHER_ENV)
        assert alpha_env.read_bytes() == alpha_original


def main():
    source = Path(sys.argv[1]).resolve()
    with (
        TemporaryDirectory() as directory,
        fake_brainbro() as (endpoint, requests, writable, attempts),
    ):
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
            if profile == "alpha":
                (profile_home / ".env").write_text(
                    f"BRAINBRO_MCP_URL={endpoint}/{profile}\n"
                    f"BRAINBRO_API_TOKEN=fake-{profile}\n"
                    f"BRAINBRO_DEFAULT_COLLECTION_ID={collection}\n"
                )
                (profile_home / "config.yaml").write_text("memory:\n  provider: brainbro\n")
            else:
                (profile_home / ".env").write_text(OTHER_ENV)
                (profile_home / "config.yaml").write_text("{}\n")

        # The real Market Git paths read this disposable repository, even for an unpublished PR.
        with patch.dict(
            os.environ,
            {
                "HERMES_HOME": str(home),
                "BRAINBRO_MCP_URL": f"{endpoint}/alpha",
                "BRAINBRO_API_TOKEN": "fake-alpha",
                "BRAINBRO_DEFAULT_COLLECTION_ID": COLLECTIONS["alpha"],
            },
        ):
            install_from_git(repo, home, revision)
            verify_native_config(home, endpoint)
            verify_profiles(home, requests, writable, attempts)
    print("PASS: Hermes Git installers, native memory settings, Desktop RPC and profile isolation.")


if __name__ == "__main__":
    main()
