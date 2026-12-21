"""Small JSON-RPC client for BrainBro's stateless MCP HTTP endpoint."""

import json
import threading
import tomllib
from enum import StrEnum
from functools import cache
from http.client import HTTPException
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from uuid import uuid4

from .config import Settings

MAX_RESPONSE_BYTES = 4 * 1024 * 1024
PROTOCOL_VERSION = "2025-11-25"
SUPPORTED_VERSIONS = {"2025-11-25", "2025-06-18", "2025-03-26"}


@cache
def client_version():
    # A Hermes Git install can coexist with a different wheel in the host interpreter.
    project = Path(__file__).resolve().parents[1] / "pyproject.toml"
    if project.is_file() and project.with_name("plugin.yaml").is_file():
        return tomllib.loads(project.read_text(encoding="utf-8"))["project"]["version"]
    try:
        return version("hermes-brainbro")
    except PackageNotFoundError:
        return "unknown"


class ErrorCode(StrEnum):
    REQUEST_FAILED = "request_failed"
    CONNECTION_FAILED = "connection_failed"
    TIMEOUT = "timeout"
    RATE_LIMITED = "rate_limited"
    AUTHENTICATION_REJECTED = "authentication_rejected"
    OAUTH_REQUIRED = "oauth_required"
    ACCESS_DENIED = "access_denied"
    SERVER_ERROR = "server_error"
    HTTP_ERROR = "http_error"
    RPC_ERROR = "rpc_error"
    INVALID_RESPONSE = "invalid_response"
    TOOL_REFUSED = "tool_refused"
    COLLECTION_MISMATCH = "collection_mismatch"
    LOCAL_STATE_UNAVAILABLE = "local_state_unavailable"
    RECALL_BLOCKED = "recall_blocked"
    UNSUPPORTED_FEATURE = "unsupported_feature"
    UNSCOPED_CREDENTIAL = "unscoped_credential"
    RECONCILIATION_REQUIRED = "reconciliation_required"
    UNMANAGED_MEMORY = "unmanaged_memory"


# Only these local messages may leave the backend. MCP errors can include private data.
ERROR_MESSAGES = {
    ErrorCode.REQUEST_FAILED: "BrainBro request failed. Run brainbro_status before retrying.",
    ErrorCode.CONNECTION_FAILED: "Cannot reach BrainBro. Check the MCP endpoint, TLS and network.",
    ErrorCode.TIMEOUT: "BrainBro timed out. Check the connection and request timeout.",
    ErrorCode.RATE_LIMITED: "BrainBro is rate limiting requests. Wait before retrying.",
    ErrorCode.AUTHENTICATION_REJECTED: "BrainBro rejected the token. Check this profile’s saved token.",
    ErrorCode.OAUTH_REQUIRED: "BrainBro authorization expired or was revoked. Reconnect on the agent host.",
    ErrorCode.ACCESS_DENIED: "Access denied. Check the token’s collection access and permissions.",
    ErrorCode.SERVER_ERROR: "BrainBro reported a server error. Check server health before retrying.",
    ErrorCode.HTTP_ERROR: "Check the MCP endpoint path and reverse proxy configuration.",
    ErrorCode.RPC_ERROR: "BrainBro rejected the MCP request. Check server compatibility.",
    ErrorCode.INVALID_RESPONSE: "Unexpected BrainBro response. Verify the server and any pending write.",
    ErrorCode.TOOL_REFUSED: "BrainBro refused the operation. Check permissions and the current note.",
    ErrorCode.COLLECTION_MISMATCH: "Restore access to the saved default collection before syncing.",
    ErrorCode.LOCAL_STATE_UNAVAILABLE: "Check disk space and private permissions on brainbro-memory/. Preserve the queue.",
    ErrorCode.RECALL_BLOCKED: "Recall is blocked. Check pending changes and reconcile local memory.",
    ErrorCode.UNSCOPED_CREDENTIAL: "Use a token restricted to the intended BrainBro collections.",
    ErrorCode.UNSUPPORTED_FEATURE: "Check the BrainBro version and the token’s MCP permissions.",
    ErrorCode.RECONCILIATION_REQUIRED: "Compare the queued operation with BrainBro before retrying. Preserve the queue.",
    ErrorCode.UNMANAGED_MEMORY: "Supply the exact previous synced fact and different replacement text. Check pending writes first.",
}


def error_message(code, *, importing=False):
    if importing and code == ErrorCode.TIMEOUT:
        return "File import timed out. Check BrainBro before retrying. For slow downloads, increase the file import timeout."
    if importing and code == ErrorCode.TOOL_REFUSED:
        return "BrainBro refused the file. Check the public link, file size and available storage."
    if importing and code in (ErrorCode.CONNECTION_FAILED, ErrorCode.SERVER_ERROR):
        return f"{ERROR_MESSAGES[code]} Check whether the file was imported before retrying."
    return ERROR_MESSAGES.get(code, ERROR_MESSAGES[ErrorCode.REQUEST_FAILED])


class BrainBroError(RuntimeError):
    """Safe transport/protocol error; never includes request or response content."""

    def __init__(
        self,
        message: str,
        *,
        code: ErrorCode = ErrorCode.REQUEST_FAILED,
        http_status: int | None = None,
    ):
        super().__init__(message)
        self.code = code
        self.http_status = http_status
        self.during_import = False


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Never forward Authorization to a redirect destination.
        return None


class BrainBroClient:
    def __init__(self, settings: Settings, opener=None):
        self.settings = settings
        self._opener = opener or build_opener(ProxyHandler({}), NoRedirect())
        self._version = None
        self._init_lock = threading.Lock()

    def _post(self, message, *, notification=False, timeout=None):
        oauth = self.settings.oauth
        token = self.settings.token
        if self.settings.auth == "oauth":
            if oauth is None or oauth.url != self.settings.url:
                raise BrainBroError("Missing OAuth session.", code=ErrorCode.OAUTH_REQUIRED)
            token = oauth.bearer(self.settings.timeout)
        try:
            return self._send(message, token, notification, timeout)
        except BrainBroError as error:
            # A 401 is rejected before MCP dispatch. Never retry an uncertain write.
            if not oauth or error.http_status != 401:
                raise
            token = oauth.bearer(self.settings.timeout, rejected=token)
            return self._send(message, token, notification, timeout)

    def _send(self, message, token, notification, timeout):
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self._version:
            headers["MCP-Protocol-Version"] = self._version
        request = Request(
            self.settings.url,
            data=json.dumps(message).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with self._opener.open(request, timeout=timeout or self.settings.timeout) as response:
                if notification:
                    if response.status != 202:
                        raise BrainBroError(
                            "Unexpected MCP notification response.", code=ErrorCode.INVALID_RESPONSE
                        )
                    return None
                raw = response.read(MAX_RESPONSE_BYTES + 1)
        except HTTPError as exc:
            code = {
                401: ErrorCode.AUTHENTICATION_REJECTED,
                403: ErrorCode.ACCESS_DENIED,
                408: ErrorCode.TIMEOUT,
                429: ErrorCode.RATE_LIMITED,
                504: ErrorCode.TIMEOUT,
            }.get(exc.code, ErrorCode.SERVER_ERROR if exc.code >= 500 else ErrorCode.HTTP_ERROR)
            raise BrainBroError(
                f"BrainBro HTTP error ({exc.code}).", code=code, http_status=exc.code
            ) from None
        except (URLError, OSError, HTTPException, ValueError) as exc:
            if isinstance(getattr(exc, "reason", exc), TimeoutError):
                raise BrainBroError("BrainBro request timed out.", code=ErrorCode.TIMEOUT) from None
            raise BrainBroError(
                "BrainBro connection failed.", code=ErrorCode.CONNECTION_FAILED
            ) from None
        if len(raw) > MAX_RESPONSE_BYTES:
            raise BrainBroError(
                "BrainBro response exceeded the size limit.", code=ErrorCode.INVALID_RESPONSE
            )
        try:
            payload = json.loads(raw)
        except (ValueError, UnicodeError):
            raise BrainBroError(
                "Invalid BrainBro JSON response.", code=ErrorCode.INVALID_RESPONSE
            ) from None
        if (
            not isinstance(payload, dict)
            or payload.get("jsonrpc") != "2.0"
            or payload.get("id") != message["id"]
        ):
            raise BrainBroError(
                "BrainBro JSON-RPC request failed.", code=ErrorCode.INVALID_RESPONSE
            )
        if "error" in payload:
            error = payload["error"]
            code = (
                ErrorCode.SERVER_ERROR
                if isinstance(error, dict) and error.get("code") == -32603
                else ErrorCode.RPC_ERROR
            )
            raise BrainBroError("BrainBro JSON-RPC request failed.", code=code)
        result = payload.get("result")
        if not isinstance(result, dict):
            raise BrainBroError(
                "BrainBro JSON-RPC request failed.", code=ErrorCode.INVALID_RESPONSE
            )
        return result

    def _rpc(self, method, params, *, timeout=None):
        return self._post(
            {"jsonrpc": "2.0", "id": str(uuid4()), "method": method, "params": params},
            timeout=timeout,
        )

    def initialize(self):
        with self._init_lock:
            if self._version:
                return
            result = self._rpc(
                "initialize",
                {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {"name": "hermes-brainbro", "version": client_version()},
                },
            )
            version = result.get("protocolVersion")
            if not isinstance(version, str) or version not in SUPPORTED_VERSIONS:
                raise BrainBroError(
                    "Unsupported BrainBro MCP protocol version.", code=ErrorCode.INVALID_RESPONSE
                )
            self._version = version
            try:
                self._post(
                    {"jsonrpc": "2.0", "method": "notifications/initialized"},
                    notification=True,
                )
            except BrainBroError:
                self._version = None
                raise

    def tools(self):
        self.initialize()
        result = self._rpc("tools/list", {})
        tools = result.get("tools")
        if not isinstance(tools, list) or result.get("nextCursor"):
            raise BrainBroError("Unsupported MCP tool list.", code=ErrorCode.INVALID_RESPONSE)
        if any(
            not isinstance(tool, dict) or not isinstance(tool.get("name"), str) for tool in tools
        ):
            raise BrainBroError("Invalid MCP tool list.", code=ErrorCode.INVALID_RESPONSE)
        return {tool["name"] for tool in tools}

    def call(self, name, arguments):
        self.initialize()
        result = self._rpc(
            "tools/call",
            {"name": name, "arguments": arguments},
            timeout=self.settings.import_timeout if name == "import_file" else None,
        )
        is_error = result.get("isError", False)
        if is_error is True:
            raise BrainBroError(f"BrainBro rejected {name}.", code=ErrorCode.TOOL_REFUSED)
        if is_error is not False:
            raise BrainBroError(
                "Invalid BrainBro tool error flag.", code=ErrorCode.INVALID_RESPONSE
            )
        structured = result.get("structuredContent")
        if isinstance(structured, dict):
            return structured
        # Older BrainBro versions also return a JSON-encoded text block.
        blocks = result.get("content", [])
        if isinstance(blocks, list):
            for block in blocks:
                if isinstance(block, dict) and block.get("type") == "text":
                    try:
                        value = json.loads(block.get("text", ""))
                    except (TypeError, ValueError):
                        continue
                    if isinstance(value, dict):
                        return value
        raise BrainBroError(
            "BrainBro tool returned no JSON object.", code=ErrorCode.INVALID_RESPONSE
        )
