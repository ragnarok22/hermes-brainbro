"""Configuration is resolved inside the active Hermes profile."""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING
from urllib.parse import urlsplit
from uuid import UUID

if TYPE_CHECKING:
    from .oauth import OAuthSession


class SettingsError(ValueError):
    """A safe configuration validation message, without credential values."""


@dataclass(frozen=True)
class Settings:
    url: str
    token: str = field(repr=False)
    collection_id: str = ""
    timeout: float = 3.0
    limit: int = 5
    mode: str = "recall-only"
    min_score: float = 0.5
    import_timeout: float = 30.0
    auth: str = "token"
    oauth: "OAuthSession | None" = field(default=None, repr=False)

    @property
    def credential(self):
        # Preserve existing token fingerprints and separate OAuth grants from
        # access keys, which rotate within a single idempotency namespace.
        if self.auth == "oauth":
            if self.oauth is None:
                raise SettingsError("Sign in to BrainBro for this profile.")
            return "oauth\n" + self.oauth.grant
        return self.token

    @classmethod
    def from_reader(cls, read):
        url = (read("BRAINBRO_MCP_URL") or "").strip()
        token = (read("BRAINBRO_API_TOKEN") or "").strip()
        collection = (read("BRAINBRO_DEFAULT_COLLECTION_ID") or "").strip()
        auth = (read("BRAINBRO_AUTH") or "token").strip()
        if auth not in {"token", "oauth"}:
            raise SettingsError("Choose token or oauth for BrainBro authentication.")
        if not url or (auth == "token" and not token):
            raise SettingsError(
                "Configure BRAINBRO_MCP_URL and BRAINBRO_API_TOKEN in the profile's .env."
            )
        if "\n" in url or "\r" in url:
            raise SettingsError("Use a single-line MCP endpoint.")
        try:
            parsed = urlsplit(url)
            _ = parsed.port  # Validate an explicit port before the client uses it.
        except ValueError:
            raise SettingsError("Invalid BrainBro MCP endpoint.") from None
        loopback = parsed.hostname in {"localhost", "127.0.0.1", "::1"}
        if (
            not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
            or not parsed.path
            or "\\" in url
            or any(char.isspace() or not char.isprintable() for char in url)
            or (auth == "oauth" and parsed.path not in ("/api/mcp", "/api/mcp/"))
            or (parsed.scheme != "https" and not (parsed.scheme == "http" and loopback))
        ):
            raise SettingsError("Use an HTTPS MCP endpoint (HTTP is allowed only on loopback).")
        if any(ord(char) < 33 or ord(char) > 126 for char in token):
            raise SettingsError("Invalid BrainBro token.")
        try:
            timeout = float(read("BRAINBRO_TIMEOUT") or "3")
            limit = int(read("BRAINBRO_RECALL_LIMIT") or "5")
            if not 0.25 <= timeout <= 15 or not 1 <= limit <= 10:
                raise ValueError
        except ValueError:
            raise SettingsError(
                "Timeout must be 0.25–15 seconds; recall limit must be a whole number from 1 to 10."
            ) from None
        try:
            import_timeout = float(read("BRAINBRO_IMPORT_TIMEOUT") or "30")
            if not 1 <= import_timeout <= 60:
                raise ValueError
        except ValueError:
            raise SettingsError("File import timeout must be 1–60 seconds.") from None
        try:
            min_score = float(read("BRAINBRO_MIN_SCORE") or "0.5")
            if not 0 <= min_score <= 1:
                raise ValueError
        except ValueError:
            raise SettingsError("Minimum relevance score must be between 0 and 1.") from None
        mode = (read("BRAINBRO_MODE") or "recall-only").strip()
        if mode not in {"recall-only", "read-write"}:
            raise SettingsError("Invalid BrainBro mode.")
        try:
            collection_id = str(UUID(collection)) if collection else ""
        except ValueError:
            raise SettingsError("Invalid BrainBro collection UUID.") from None
        return cls(url, token, collection_id, timeout, limit, mode, min_score, import_timeout, auth)


def schema():
    return [
        {
            "key": "mode",
            "description": "Memory access mode (recall-only or read-write)",
            "env_var": "BRAINBRO_MODE",
            "default": "recall-only",
        },
        {
            "key": "mcp_url",
            "description": "BrainBro MCP endpoint (https://your-server/api/mcp)",
            "env_var": "BRAINBRO_MCP_URL",
            "required": True,
        },
        {
            "key": "auth",
            "description": "Authentication: token or oauth (sign in on the agent host)",
            "env_var": "BRAINBRO_AUTH",
            "default": "token",
        },
        {
            "key": "api_token",
            "description": "Collection-scoped MCP-only BrainBro token",
            "env_var": "BRAINBRO_API_TOKEN",
            "secret": True,
            "required": False,
        },
        {
            "key": "default_collection_id",
            "description": "Default collection UUID (optional; discovered and saved on first use)",
            "env_var": "BRAINBRO_DEFAULT_COLLECTION_ID",
            "required": False,
        },
        {
            "key": "timeout",
            "description": "Request timeout in seconds, except file imports (0.25–15)",
            "env_var": "BRAINBRO_TIMEOUT",
            "default": "3",
        },
        {
            "key": "import_timeout",
            "description": "File import timeout in seconds (1–60)",
            "env_var": "BRAINBRO_IMPORT_TIMEOUT",
            "default": "30",
        },
        {
            "key": "min_score",
            "description": "Minimum automatic recall relevance (0–1)",
            "env_var": "BRAINBRO_MIN_SCORE",
            "default": "0.5",
        },
        {
            "key": "recall_limit",
            "description": "Maximum recalled notes (1–10)",
            "env_var": "BRAINBRO_RECALL_LIMIT",
            "default": "5",
        },
    ]
