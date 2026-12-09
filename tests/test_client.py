import io
import json
import unittest
from http.client import HTTPMessage, IncompleteRead
from urllib.error import HTTPError, URLError

import pytest

from brainbro_memory.client import BrainBroClient, BrainBroError, ErrorCode
from brainbro_memory.config import Settings


class Response(io.BytesIO):
    def __init__(self, body, status=200):
        super().__init__(json.dumps(body).encode())
        self.status = status


class FakeOpener:
    def __init__(self):
        self.messages = []
        self.error = False
        self.text_only = False

    def open(self, request, timeout):
        message = json.loads(request.data)
        self.messages.append(message)
        assert request.get_header("Authorization") == "Bearer test"
        if message["method"] == "notifications/initialized":
            return Response({}, status=202)
        if message["method"] == "initialize":
            result = {"protocolVersion": "2025-11-25"}
        elif message["method"] == "tools/list":
            result = {"tools": [{"name": "search_items"}, {"name": "get_items"}]}
        elif self.error:
            result = {"isError": True, "content": [{"type": "text", "text": "private"}]}
        elif self.text_only:
            result = {"content": [{"type": "text", "text": '{"items": []}'}]}
        else:
            result = {"structuredContent": {"items": []}, "isError": False}
        return Response({"jsonrpc": "2.0", "id": message["id"], "result": result})


class ClientTests(unittest.TestCase):
    def setUp(self):
        settings = Settings(
            "https://brainbro.example/api/mcp",
            "test",
            "00000000-0000-0000-0000-000000000001",
        )
        self.opener = FakeOpener()
        self.client = BrainBroClient(settings, opener=self.opener)

    def test_handshake_once(self):
        self.client.call("search_items", {"query": "uv"})
        self.client.call("search_items", {"query": "ruff"})
        self.assertEqual(
            [message["method"] for message in self.opener.messages],
            ["initialize", "notifications/initialized", "tools/call", "tools/call"],
        )

    def test_tool_discovery(self):
        self.assertEqual(self.client.tools(), {"search_items", "get_items"})
        self.assertEqual(self.opener.messages[-1]["method"], "tools/list")

    def test_legacy_text(self):
        self.opener.text_only = True
        self.assertEqual(self.client.call("search_items", {}), {"items": []})

    def test_tool_error_is_redacted(self):
        self.opener.error = True
        with self.assertRaises(BrainBroError) as context:
            self.client.call("search_items", {})
        self.assertNotIn("private", str(context.exception))
        self.assertIs(context.exception.code, ErrorCode.TOOL_REFUSED)


SETTINGS = Settings(
    "https://brainbro.example.invalid/api/mcp",
    "test",
    "00000000-0000-0000-0000-000000000001",
)


@pytest.mark.parametrize(
    ("response", "message", "code"),
    [
        (
            HTTPError(SETTINGS.url, 401, "private", HTTPMessage(), None),
            "HTTP error",
            ErrorCode.AUTHENTICATION_REJECTED,
        ),
        (
            HTTPError(SETTINGS.url, 403, "private", HTTPMessage(), None),
            "HTTP error",
            ErrorCode.ACCESS_DENIED,
        ),
        (
            HTTPError(SETTINGS.url, 503, "private", HTTPMessage(), None),
            "HTTP error",
            ErrorCode.SERVER_ERROR,
        ),
        (URLError("private"), "connection failed", ErrorCode.CONNECTION_FAILED),
        (IncompleteRead(b"private"), "connection failed", ErrorCode.CONNECTION_FAILED),
        (io.BytesIO(b"private"), "Invalid BrainBro JSON", ErrorCode.INVALID_RESPONSE),
        (
            Response({"jsonrpc": "2.0", "id": "wrong", "result": {}}),
            "JSON-RPC request failed",
            ErrorCode.INVALID_RESPONSE,
        ),
        (
            io.BytesIO(b"x" * (4 * 1024 * 1024 + 1)),
            "exceeded the size limit",
            ErrorCode.INVALID_RESPONSE,
        ),
    ],
)
def test_malformed_or_failed_handshake(response, message, code):
    class Opener:
        def open(self, request, timeout):
            if isinstance(response, Exception):
                raise response
            return response

    with pytest.raises(BrainBroError, match=message) as error:
        BrainBroClient(SETTINGS, opener=Opener()).initialize()
    assert "private" not in str(error.value)
    assert error.value.code is code


def test_failed_notification_retries_the_handshake():
    class BadNotificationOnce(FakeOpener):
        def open(self, request, timeout):
            response = super().open(request, timeout)
            if len(self.messages) == 2:
                return Response({}, status=200)
            return response

    opener = BadNotificationOnce()
    client = BrainBroClient(SETTINGS, opener=opener)
    with pytest.raises(BrainBroError, match="notification"):
        client.initialize()
    assert client.call("search_items", {}) == {"items": []}
    assert [message["method"] for message in opener.messages] == [
        "initialize",
        "notifications/initialized",
        "initialize",
        "notifications/initialized",
        "tools/call",
    ]
