import unittest

from brainbro_memory.config import Settings


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.values = {
            "BRAINBRO_MCP_URL": "https://brainbro.example/api/mcp",
            "BRAINBRO_API_TOKEN": "test-secret-token",
            "BRAINBRO_DEFAULT_COLLECTION_ID": "00000000-0000-0000-0000-000000000001",
        }

    def test_settings(self):
        settings = Settings.from_reader(self.values.get)
        self.assertEqual(settings.limit, 5)
        self.assertEqual(settings.import_timeout, 30)
        self.assertEqual(settings.mode, "recall-only")
        self.assertNotIn(self.values["BRAINBRO_API_TOKEN"], repr(settings))

    def test_import_timeout_is_bounded_separately(self):
        self.values["BRAINBRO_IMPORT_TIMEOUT"] = "60"
        settings = Settings.from_reader(self.values.get)
        self.assertEqual((settings.timeout, settings.import_timeout), (3, 60))
        for invalid in ("0", "61", "nan", "private"):
            self.values["BRAINBRO_IMPORT_TIMEOUT"] = invalid
            with self.assertRaisesRegex(ValueError, "File import timeout"):
                Settings.from_reader(self.values.get)

    def test_missing_collection(self):
        self.values.pop("BRAINBRO_DEFAULT_COLLECTION_ID")
        self.assertEqual(Settings.from_reader(self.values.get).collection_id, "")

    def test_insecure_remote_rejected(self):
        self.values["BRAINBRO_MCP_URL"] = "http://192.168.1.10/api/mcp"
        with self.assertRaises(ValueError):
            Settings.from_reader(self.values.get)

    def test_loopback_allowed(self):
        self.values["BRAINBRO_MCP_URL"] = "http://127.0.0.1:8000/api/mcp"
        self.assertTrue(Settings.from_reader(self.values.get).url.startswith("http://"))

    def test_invalid_mode(self):
        self.values["BRAINBRO_MODE"] = "write"
        with self.assertRaises(ValueError):
            Settings.from_reader(self.values.get)

    def test_relevance_score(self):
        self.assertEqual(Settings.from_reader(self.values.get).min_score, 0.5)
        self.values["BRAINBRO_MIN_SCORE"] = "0.75"
        self.assertEqual(Settings.from_reader(self.values.get).min_score, 0.75)
        for value in ("-0.1", "1.1", "nan", "invalid"):
            self.values["BRAINBRO_MIN_SCORE"] = value
            with self.assertRaises(ValueError):
                Settings.from_reader(self.values.get)
