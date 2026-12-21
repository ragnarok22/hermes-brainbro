"""Native settings shown by Hermes Desktop for the BrainBro memory provider."""

from plugins.memory.config_schema import (
    KIND_NUMBER,
    KIND_SECRET,
    KIND_SELECT,
    STORAGE_PROVIDER,
    ProviderConfigSchema,
    ProviderField,
    ProviderFieldOption,
)

CONFIG_SCHEMA = ProviderConfigSchema(
    name="brainbro",
    label="BrainBro",
    storage=STORAGE_PROVIDER,
    docs_url="https://github.com/ragnarok22/hermes-brainbro#set-up-a-profile",
    fields=(
        ProviderField(
            key="mcp_url",
            label="MCP endpoint",
            description="HTTPS is required except on loopback.",
            placeholder="https://brainbro.example.com/api/mcp",
            group="Connection",
        ),
        ProviderField(
            key="default_collection_id",
            label="Default collection (optional)",
            description="Write destination. Leave blank to discover and save an accessible collection.",
            group="Connection",
        ),
        ProviderField(
            key="auth",
            label="Authentication",
            kind=KIND_SELECT,
            default="token",
            options=(
                ProviderFieldOption("token", "Personal token"),
                ProviderFieldOption("oauth", "OAuth"),
            ),
            description="For OAuth, save first, then run python -m brainbro_memory.auth login on the agent host.",
            group="Connection",
        ),
        ProviderField(
            key="api_token",
            label="API token",
            kind=KIND_SECRET,
            description="For personal token mode only. Limit access to the desired collections. Leave blank to keep it.",
            group="Connection",
            # The provider writes the token in the same .env update as the other fields.
        ),
        ProviderField(
            key="mode",
            label="Memory access",
            kind=KIND_SELECT,
            default="recall-only",
            options=(
                ProviderFieldOption("recall-only", "Recall only"),
                ProviderFieldOption("read-write", "Read and write"),
            ),
            description="Read and write also requires a write-enabled collection token.",
            group="Behavior",
        ),
        ProviderField(
            key="timeout",
            label="Request timeout",
            kind=KIND_NUMBER,
            default="3",
            description="Seconds per request, except file imports (0.25–15).",
            group="Behavior",
        ),
        ProviderField(
            key="import_timeout",
            label="File import timeout",
            kind=KIND_NUMBER,
            default="30",
            description="Seconds to wait while BrainBro downloads a file (1–60).",
            group="Behavior",
        ),
        ProviderField(
            key="min_score",
            label="Minimum relevance",
            kind=KIND_NUMBER,
            default="0.5",
            description="Minimum search relevance score (0–1).",
            group="Behavior",
        ),
        ProviderField(
            key="recall_limit",
            label="Recall limit",
            kind=KIND_NUMBER,
            default="5",
            description="Maximum number of notes recalled per search (1–10).",
            group="Behavior",
        ),
    ),
)
