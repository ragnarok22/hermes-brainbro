"""Small JSON-RPC client for BrainBro's stateless MCP HTTP endpoint."""

import json
import threading
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from uuid import uuid4

from .config import Settings

MAX_RESPONSE_BYTES = 4 * 1024 * 1024
PROTOCOL_VERSION = "2025-11-25"
SUPPORTED_VERSIONS = {"2025-11-25", "2025-06-18", "2025-03-26"}


class BrainBroError(RuntimeError):
    """Safe transport/protocol error; never includes request or response content."""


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
                        raise BrainBroError("Unexpected MCP notification response.")
                    return None
                raw = response.read(MAX_RESPONSE_BYTES + 1)
        except HTTPError as exc:
            raise BrainBroError(f"BrainBro HTTP error ({exc.code}).") from None
        except (URLError, OSError, ValueError):
            raise BrainBroError("BrainBro connection failed.") from None
        if len(raw) > MAX_RESPONSE_BYTES:
            raise BrainBroError("BrainBro response exceeded the size limit.")
        try:
            payload = json.loads(raw)
        except (ValueError, UnicodeError):
            raise BrainBroError("Invalid BrainBro JSON response.") from None
        if (
            not isinstance(payload, dict)
            or payload.get("jsonrpc") != "2.0"
            or payload.get("id") != message["id"]
            or "error" in payload
            or not isinstance(payload.get("result"), dict)
        ):
            raise BrainBroError("BrainBro JSON-RPC request failed.")
        return payload["result"]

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
            if version not in SUPPORTED_VERSIONS:
                raise BrainBroError("Unsupported BrainBro MCP protocol version.")
            self._version = version
            try:
                self._post(
                    {"jsonrpc": "2.0", "method": "notifications/initialized"},
                    notification=True,
                )
            except BrainBroError:
                self._version = None
                raise

    def call(self, name, arguments):
        self.initialize()
        result = self._rpc("tools/call", {"name": name, "arguments": arguments})
        if result.get("isError"):
            raise BrainBroError(f"BrainBro rejected {name}.")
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
        raise BrainBroError("BrainBro tool returned no JSON object.")
