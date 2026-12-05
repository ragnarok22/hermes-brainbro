import io
import json
import unittest

from brainbro_memory.client import BrainBroClient, BrainBroError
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

    def test_legacy_text(self):
        self.opener.text_only = True
        self.assertEqual(self.client.call("search_items", {}), {"items": []})

    def test_tool_error_is_redacted(self):
        self.opener.error = True
        with self.assertRaises(BrainBroError) as context:
            self.client.call("search_items", {})
        self.assertNotIn("private", str(context.exception))
