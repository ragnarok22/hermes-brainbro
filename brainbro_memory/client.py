"""Small JSON-RPC client for BrainBro's stateless MCP HTTP endpoint."""

import json
import threading
from enum import StrEnum
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from uuid import uuid4

from .config import Settings

MAX_RESPONSE_BYTES = 4 * 1024 * 1024
PROTOCOL_VERSION = "2025-11-25"
SUPPORTED_VERSIONS = {"2025-11-25", "2025-06-18", "2025-03-26"}


class ErrorCode(StrEnum):
    REQUEST_FAILED = "request_failed"
    CONNECTION_FAILED = "connection_failed"
    AUTHENTICATION_REJECTED = "authentication_rejected"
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

    def _post(self, message, *, notification=False):
        headers = {
            "Authorization": f"Bearer {self.settings.token}",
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
            with self._opener.open(request, timeout=self.settings.timeout) as response:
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
            }.get(exc.code, ErrorCode.SERVER_ERROR if exc.code >= 500 else ErrorCode.HTTP_ERROR)
            raise BrainBroError(
                f"BrainBro HTTP error ({exc.code}).", code=code, http_status=exc.code
            ) from None
        except (URLError, OSError, HTTPException, ValueError):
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

    def _rpc(self, method, params):
        return self._post(
            {"jsonrpc": "2.0", "id": str(uuid4()), "method": method, "params": params}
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
                    "clientInfo": {"name": "hermes-brainbro", "version": "0.1.0"},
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
        result = self._rpc("tools/call", {"name": name, "arguments": arguments})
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
