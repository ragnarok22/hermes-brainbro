import base64
import hashlib
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import ProxyHandler, build_opener
from uuid import uuid4

import pytest

from brainbro_memory import auth
from brainbro_memory.client import BrainBroClient, BrainBroError, ErrorCode
from brainbro_memory.config import Settings, SettingsError
from brainbro_memory.oauth import OAuthSession
from brainbro_memory.official import READ, WRITE
from brainbro_memory.outbox import Outbox


@pytest.fixture
def server(hermes):
    state = SimpleNamespace(
        rotations=0,
        revoked=False,
        challenge="",
        reject=False,
        extra=set(),
        invalid=False,
        metadata={},
        offline=False,
    )

    class Handler(BaseHTTPRequestHandler):
        def answer(self, result, status=200):
            self.send_response(status)
            self.end_headers()
            self.wfile.write(json.dumps(result).encode())

        def do_GET(self):
            if self.path.endswith("/api/mcp"):
                self.answer({"authorization_servers": [origin], "resource": origin + "/api/mcp"})
            else:
                self.answer(
                    {
                        "issuer": origin,
                        "authorization_endpoint": origin + "/oauth/authorize",
                        "token_endpoint": origin + "/api/auth/oauth/token/",
                        "registration_endpoint": origin + "/api/auth/oauth/register/",
                        "revocation_endpoint": origin + "/api/auth/oauth/revoke/",
                        "code_challenge_methods_supported": ["S256"],
                        **state.metadata,
                    }
                )

        def do_POST(self):
            raw = self.rfile.read(int(self.headers["Content-Length"]))
            if self.path == "/api/mcp":
                if state.reject:
                    state.reject = False
                    self.answer({}, 401)
                    return
                assert self.headers["Authorization"] == f"Bearer access-{state.rotations}"
                message = json.loads(raw)
                if message["method"] == "notifications/initialized":
                    self.answer({}, 202)
                    return
                result = {
                    "initialize": {"protocolVersion": "2025-11-25"},
                    "tools/list": {"tools": [{"name": n} for n in READ | WRITE | state.extra]},
                    "tools/call": {"structuredContent": {"collections": [{"id": collection}]}},
                }[message["method"]]
                self.answer({"jsonrpc": "2.0", "id": message["id"], "result": result})
                return
            assert "Authorization" not in self.headers
            if self.path.endswith("/register/"):
                body = json.loads(raw)
                assert body["token_endpoint_auth_method"] == "none"
                self.answer({**body, "client_id": "app"}, 201)
                return
            params = parse_qs(raw.decode())
            assert params["client_id"] == ["app"]
            if self.path.endswith("/revoke/"):
                if state.offline:
                    self.answer({"error": "private detail"}, 503)
                    return
                assert params["token"] == [f"refresh-{state.rotations}"]
                state.revoked = True
                self.answer({})
                return
            if state.invalid:
                self.answer({"error": "private detail"}, 400)
                return
            if params["grant_type"] == ["authorization_code"]:
                verifier = params["code_verifier"][0]
                digest = hashlib.sha256(verifier.encode()).digest()
                assert base64.urlsafe_b64encode(digest).decode().rstrip("=") == state.challenge
            else:
                assert params["refresh_token"] == [f"refresh-{state.rotations}"]
                state.rotations += 1
            self.answer(
                {
                    "token_type": "Bearer",
                    "scope": "brainbro",
                    "expires_in": 3600,
                    "access_token": f"access-{state.rotations}",
                    "refresh_token": f"refresh-{state.rotations}",
                }
            )

    def authorize(url):
        args = parse_qs(urlsplit(url).query)
        state.challenge = args["code_challenge"][0]
        return (
            args["redirect_uri"][0]
            + "?"
            + urlencode(
                {
                    "iss": origin,
                    "code": "once",
                    "state": args["state"][0],
                }
            )
        )

    collection = hermes.env["BRAINBRO_DEFAULT_COLLECTION_ID"]
    with HTTPServer(("127.0.0.1", 0), Handler) as http:
        origin = f"http://127.0.0.1:{http.server_port}"
        hermes.env.update(BRAINBRO_MCP_URL=origin + "/api/mcp", BRAINBRO_AUTH="oauth")
        hermes.env.pop("BRAINBRO_API_TOKEN")
        state.settings = Settings.from_reader(hermes.env.get)
        state.authorize = authorize
        thread = threading.Thread(target=http.serve_forever, args=(0.02,))
        thread.start()
        try:
            yield state
        finally:
            http.shutdown()
            thread.join()


def test_oauth_browser_rotation_and_revoke(server, hermes, monkeypatch, capsys):
    def visit(url):
        callback = server.authorize(url)
        thread = threading.Thread(target=build_opener(ProxyHandler({})).open, args=(callback,))
        thread.start()
        return True

    monkeypatch.setattr(auth.webbrowser, "open", visit)
    monkeypatch.setattr("sys.argv", ["auth", "login", "--home", str(hermes.home)])
    auth.main()
    settings = hermes.profile.profile_settings(hermes.home)
    session = settings.oauth
    assert session and session.path.stat().st_mode & 0o777 == 0o600
    assert "access-" not in repr(settings)
    outbox = Outbox(hermes.home, settings)
    args = {"idempotency_key": str(uuid4())}
    outbox.begin_manual_capture(settings, args)
    outbox.begin_attempt("one", {"kind": "capture"})
    session._save({**session._read(), "expires": 0})
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert list(pool.map(session.bearer, [3] * 4)) == ["access-1"] * 4
    assert server.rotations == 1
    server.reject = True
    assert READ <= BrainBroClient(settings).tools()
    assert server.rotations == 2
    after = hermes.profile.profile_settings(hermes.home)
    assert settings == after
    same = Outbox(hermes.home, after)
    same.begin_manual_capture(after, args)
    assert same.attempted("one") == {"kind": "capture"}
    with pytest.raises(SettingsError):
        OAuthSession.current(hermes.home, "https://other.example/api/mcp")
    with pytest.raises(SettingsError):
        OAuthSession.login(hermes.home, settings, "", server.authorize)
    server.reject = server.invalid = True
    with pytest.raises(BrainBroError) as exc:
        BrainBroClient(settings).tools()
    assert exc.value.code == ErrorCode.OAUTH_REQUIRED and "private" not in str(exc.value)
    monkeypatch.setattr("sys.argv", ["auth", "logout"])
    auth.main()
    assert server.revoked and not session.path.exists()
    assert "refresh-" not in capsys.readouterr().out
    with pytest.raises(SettingsError):
        hermes.profile.profile_settings(hermes.home)
    server.invalid = False
    fresh = OAuthSession.login(hermes.home, settings, "http://127.0.0.1/callback", server.authorize)
    with pytest.raises(BrainBroError):
        session.bearer(3)
    new = replace(settings, oauth=fresh)
    with pytest.raises(BrainBroError):
        Outbox(hermes.home, new).begin_manual_capture(new, args)
    with pytest.raises(BrainBroError):
        Outbox(hermes.home, new).attempted("one")


def test_invalid_callback_and_unscoped_grant_are_never_saved(server, hermes):
    for key in ("state", "iss", "code"):

        def invalid(url):
            return server.authorize(url) + f"&{key}=duplicate"

        with pytest.raises(BrainBroError):
            OAuthSession.login(hermes.home, server.settings, "http://127.0.0.1/callback", invalid)
    server.extra.add("list_inbox")
    with pytest.raises(BrainBroError) as exc:
        OAuthSession.login(
            hermes.home, server.settings, "http://127.0.0.1/callback", server.authorize
        )
    assert exc.value.code == ErrorCode.UNSCOPED_CREDENTIAL
    assert server.revoked
    assert not (hermes.home / "brainbro-memory/oauth.json").exists()


def test_manual_login_is_profile_bound_and_failed_revoke_keeps_tokens(
    server, hermes, monkeypatch, capsys
):
    hermes.env["BRAINBRO_API_TOKEN"] = "unused-personal-token"
    result = hermes.desktop.status_rpc({"profile": "alpha"})
    assert result["code"] == "oauth_required"
    server.metadata["token_endpoint"] = "https://other.invalid/token"
    with pytest.raises(BrainBroError) as exc:
        OAuthSession.login(
            hermes.home, server.settings, "http://127.0.0.1/callback", server.authorize
        )
    assert exc.value.code == ErrorCode.INVALID_RESPONSE
    server.metadata.clear()

    def complete(prompt):
        assert "hidden" in prompt
        url = capsys.readouterr().out.strip().splitlines()[-1]
        assert url.startswith(server.settings.url.removesuffix("/api/mcp") + "/oauth/authorize?")
        return server.authorize(url)

    monkeypatch.setattr(auth, "getpass", complete)
    monkeypatch.setattr("sys.argv", ["auth", "login", "--manual", "--home", str(hermes.home)])
    auth.main()
    result = hermes.desktop.status_rpc({"profile": "alpha"})
    assert result["status"]["auth"] == "oauth"
    assert "unused-personal-token" not in str(result) and "refresh-" not in str(result)
    session = OAuthSession.current(hermes.home, server.settings.url)
    copy = hermes.home / "other" / "brainbro-memory"
    copy.mkdir(mode=0o700, parents=True)
    cloned = copy / "oauth.json"
    cloned.write_bytes(session.path.read_bytes())
    cloned.chmod(0o600)
    with pytest.raises(SettingsError):
        OAuthSession.current(copy.parent, server.settings.url)
    server.offline = True
    monkeypatch.setattr("sys.argv", ["auth", "logout"])
    with pytest.raises(SystemExit, match="1"):
        auth.main()
    assert "private" not in capsys.readouterr().err
    assert session.path.read_bytes() == cloned.read_bytes() and not server.revoked
    server.offline = False
    auth.main()
    assert not session.path.exists() and server.revoked
