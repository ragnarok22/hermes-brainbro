"""BrainBro 1.4 public OAuth client. Only the profile backend handles tokens."""

import base64
import fcntl
import hashlib
import json
import os
import secrets
import stat
import time
from contextlib import contextmanager
from dataclasses import dataclass, replace
from http.client import HTTPException
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import ProxyHandler, Request, build_opener
from uuid import UUID, uuid4

from .client import BrainBroClient, BrainBroError, ErrorCode, NoRedirect
from .config import SettingsError
from .official import OfficialAPI
from .outbox import open_private

LIMIT = 64 * 1024


class OAuthRequired(SettingsError):
    """OAuth is configured, but this profile has no usable grant."""


def _invalid():
    return BrainBroError("Invalid OAuth response.", code=ErrorCode.INVALID_RESPONSE)


def _reconnect():
    return BrainBroError("Reconnect BrainBro.", code=ErrorCode.OAUTH_REQUIRED)


def _request(url, timeout, data=None, *, register=False, revoke=False):
    headers = {"Accept": "application/json"}
    body = None
    if data is not None:
        if register:
            headers["Content-Type"] = "application/json"
            body = json.dumps(data).encode()
        else:
            body = urlencode(data).encode()
    try:
        request = Request(url, data=body, headers=headers)
        opener = build_opener(ProxyHandler({}), NoRedirect())
        with opener.open(request, timeout=timeout) as response:
            if revoke and response.status == 200:
                return {}
            if response.status != (201 if register else 200):
                raise _invalid()
            raw = response.read(LIMIT + 1)
            result = json.loads(raw)
            if len(raw) > LIMIT or not isinstance(result, dict):
                raise _invalid()
            return result
    except HTTPError as error:
        if error.code in (400, 401, 403):
            raise _reconnect() from None
        code = ErrorCode.RATE_LIMITED if error.code == 429 else ErrorCode.HTTP_ERROR
        raise BrainBroError("OAuth request refused.", code=code) from None
    except (HTTPException, OSError):
        raise BrainBroError("OAuth connection failed.", code=ErrorCode.CONNECTION_FAILED) from None
    except (ValueError, RecursionError):
        raise _invalid() from None


def _token(value):
    if (
        not isinstance(value, str)
        or not 1 <= len(value) <= 4096
        or not all(33 <= ord(char) <= 126 for char in value)
    ):
        raise _invalid()
    return value


@dataclass(frozen=True)
class OAuthSession:
    home: Path
    url: str
    grant: str

    @property
    def origin(self):
        parsed = urlsplit(self.url)
        return f"{parsed.scheme}://{parsed.netloc}"

    @property
    def path(self):
        return self.home / "brainbro-memory" / "oauth.json"

    @contextmanager
    def _lock(self):
        try:
            directory = self.path.parent
            directory.mkdir(mode=0o700, exist_ok=True)
            info = directory.lstat()
            if not stat.S_ISDIR(info.st_mode) or info.st_mode & 0o077 or info.st_uid != os.getuid():
                raise _reconnect()
            with os.fdopen(open_private(directory / "oauth.lock"), "r+") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                yield
        except OSError:
            raise BrainBroError(
                "Private OAuth state unavailable.", code=ErrorCode.LOCAL_STATE_UNAVAILABLE
            ) from None

    def _read(self):
        try:
            with os.fdopen(open_private(self.path, create=False), "rb") as source:
                data = json.loads(source.read(LIMIT + 1))
            if (
                not isinstance(data, dict)
                or data["home"] != str(self.home)
                or data["url"] != self.url
            ):
                raise _reconnect()
            grant = str(UUID(data["grant"]))
            if self.grant and grant != self.grant:
                raise _reconnect()
            for field in ("client_id", "access_token", "refresh_token"):
                _token(data[field])
            if type(data["expires"]) not in (float, int):
                raise _reconnect()
            return data
        except (KeyError, ValueError, TypeError, AttributeError, RecursionError):
            raise _reconnect() from None

    @classmethod
    def current(cls, home, url):
        session = cls(home, url, "")
        try:
            with session._lock():
                return replace(session, grant=session._read()["grant"])
        except BrainBroError:
            raise OAuthRequired(
                "Check this profile's OAuth connection on the agent host. "
                "Run python -m brainbro_memory.auth login --home PROFILE_HOME to sign in."
            ) from None

    def _save(self, data):
        with NamedTemporaryFile(dir=self.path.parent, delete=False) as staged:
            try:
                staged.write(json.dumps(data).encode())
                staged.flush()
                os.fsync(staged.fileno())
                staged.close()
                os.replace(staged.name, self.path)
            finally:
                Path(staged.name).unlink(missing_ok=True)

    def _exchange(self, client_id, timeout, **params):
        start = time.time()
        result = _request(
            self.origin + "/api/auth/oauth/token/",
            timeout,
            {"client_id": client_id, "resource": self.url.rstrip("/"), **params},
        )
        ttl = result.get("expires_in")
        if (
            result.get("token_type") != "Bearer"
            or result.get("scope") != "brainbro"
            or type(ttl) is not int
            or not 0 < ttl <= 86400
        ):
            raise _invalid()
        return {
            "home": str(self.home),
            "url": self.url,
            "grant": self.grant,
            "client_id": client_id,
            "access_token": _token(result.get("access_token")),
            "refresh_token": _token(result.get("refresh_token")),
            "expires": start + ttl,
        }

    def bearer(self, timeout, *, rejected=None):
        # The refresh token is single-use. Re-read after locking: another
        # session (or a Desktop RPC) may have rotated the pair already.
        with self._lock():
            data = self._read()
            if data["access_token"] == rejected or data["expires"] <= time.time() + 60:
                data = self._exchange(
                    data["client_id"],
                    timeout,
                    grant_type="refresh_token",
                    refresh_token=data["refresh_token"],
                )
                self._save(data)
            return data["access_token"]

    def _revoke(self, data, timeout):
        _request(
            self.origin + "/api/auth/oauth/revoke/",
            timeout,
            {
                "client_id": data["client_id"],
                "token": data["refresh_token"],
                "token_type_hint": "refresh_token",
            },
            revoke=True,
        )

    def logout(self, timeout):
        with self._lock():
            self._revoke(self._read(), timeout)
            self.path.unlink()

    def _register(self, redirect, timeout):
        origin = self.origin
        resource = _request(origin + "/.well-known/oauth-protected-resource/api/mcp", timeout)
        server = _request(origin + "/.well-known/oauth-authorization-server", timeout)
        # BrainBro publishes fixed same-origin paths. Never send credentials
        # or direct the browser to arbitrary locations from metadata.
        endpoints = {
            "issuer": origin,
            "authorization_endpoint": origin + "/oauth/authorize",
            "registration_endpoint": origin + "/api/auth/oauth/register/",
            "token_endpoint": origin + "/api/auth/oauth/token/",
            "revocation_endpoint": origin + "/api/auth/oauth/revoke/",
        }
        if (
            resource.get("resource") != self.url.rstrip("/")
            or resource.get("authorization_servers") != [origin]
            or any(server.get(k) != v for k, v in endpoints.items())
            or server.get("code_challenge_methods_supported") != ["S256"]
        ):
            raise _invalid()
        registration = _request(
            endpoints["registration_endpoint"],
            timeout,
            {
                "client_name": "Hermes BrainBro",
                "redirect_uris": [redirect],
                "token_endpoint_auth_method": "none",
            },
            register=True,
        )
        if registration.get("redirect_uris") != [redirect]:
            raise _invalid()
        return _token(registration.get("client_id"))

    @classmethod
    def login(cls, home, settings, redirect, authorize):
        session = cls(home, settings.url, str(uuid4()))
        timeout = settings.timeout
        with session._lock():
            if session.path.exists():
                raise SettingsError("Log out the existing BrainBro connection first.")
        client_id = session._register(redirect, timeout)
        verifier = secrets.token_urlsafe(48)
        state = secrets.token_urlsafe(32)
        digest = hashlib.sha256(verifier.encode()).digest()
        query = urlencode(
            {
                "response_type": "code",
                "client_id": client_id,
                "redirect_uri": redirect,
                "code_challenge": base64.urlsafe_b64encode(digest).rstrip(b"=").decode(),
                "code_challenge_method": "S256",
                "state": state,
                "scope": "brainbro",
                "resource": settings.url.rstrip("/"),
            }
        )
        callback = authorize(session.origin + "/oauth/authorize?" + query)
        if not callback.startswith(redirect + "?") or "#" in callback:
            raise _reconnect()
        response = parse_qs(callback[len(redirect) + 1 :], keep_blank_values=True)
        codes = response.get("code", [])
        if (
            response.get("iss") != [session.origin]
            or response.get("state") != [state]
            or "error" in response
            or len(codes) != 1
        ):
            raise _reconnect()
        data = session._exchange(
            client_id,
            timeout,
            grant_type="authorization_code",
            code=_token(codes[0]),
            code_verifier=verifier,
            redirect_uri=redirect,
        )
        try:
            # Verify the scoped connection before it becomes available to Hermes.
            api = OfficialAPI(
                BrainBroClient(
                    replace(settings, auth="token", token=data["access_token"], oauth=None)
                )
            )
            if settings.collection_id:
                api.verified_collections()
            else:
                api.discover_default()
            with session._lock():
                if session.path.exists():
                    raise SettingsError("Another session signed in first.")
                session._save(data)
        except (BrainBroError, SettingsError):
            session._revoke(data, timeout)
            raise
        return session
