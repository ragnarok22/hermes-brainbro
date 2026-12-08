# Hermes BrainBro

A standalone memory provider for [Hermes Agent](https://github.com/NousResearch/hermes-agent) backed by [BrainBro](https://brainbro.app/).

## What it does

- Recalls relevant BrainBro notes automatically before non-trivial turns.
- Mirrors successful native Hermes memory additions, replacements and removals.
- Exposes explicit search, remember and archive tools.
- Uses BrainBro's existing stateless MCP HTTP endpoint, without a runtime Python dependency.
- Binds credentials and collection to each Hermes profile; fails open on remote outages.

This is an initial integration, not an independent LLM-based conversation extraction service. Hermes decides which durable facts to remember through its memory tool. It does not automatically export full turns.

## Installation

Use a recent Hermes version supporting external memory providers, `register(ctx)`, scoped environment settings and `on_memory_write` metadata.

In BrainBro, create a dedicated collection and a personal token with read, capture and edit permissions. Obtain the collection UUID (for example, using the MCP `list_collections` tool). Do not grant publishing permissions.

Clone the repository under the **active profile's** Hermes home:

```bash
HERMES_HOME="${HERMES_HOME:-$HOME/.hermes}"
mkdir -p "$HERMES_HOME/plugins"
git clone https://github.com/ragnarok22/hermes-brainbro.git "$HERMES_HOME/plugins/brainbro"
hermes memory setup
```

Select `brainbro` in the setup wizard. Enter the full MCP endpoint, collection UUID and token. Alternatively, set these in the profile's `.env` (do not commit this file):

```dotenv
BRAINBRO_MCP_URL=https://brainbro.example.com/api/mcp
BRAINBRO_API_TOKEN=your-personal-token
BRAINBRO_COLLECTION_ID=00000000-0000-0000-0000-000000000000
BRAINBRO_TIMEOUT=3
BRAINBRO_RECALL_LIMIT=5
```

Set the active provider in the profile's `config.yaml`:

```yaml
memory:
  provider: brainbro
```

Restart the agent/gateway or start a new session. If your Hermes installation blocks untrusted plugins, review and approve the plugin using its plugin management controls first. Directory installation requires no package installation into the Hermes interpreter. The Python package also declares the Hermes memory-provider entry point for environments using package-based discovery.

## Design and limitations

BrainBro currently searches all notes owned by the token. The adapter filters by the configured collection both before and after loading full notes. This is an application-level filter, **not an authorization boundary**. Use distinct BrainBro accounts/tokens for mutually untrusted profiles. Search results outside the collection can crowd out results until server-side filtering is available.

Only private notes written by this plugin with an exact matching title and body are edited or archived. Edits use the BrainBro version from a fresh read. Archive is not permanent deletion; BrainBro retains history, and its global search still finds archived items. The provider excludes archived notes from recall. Permanent removal must be done in BrainBro.

Deduplication is best effort: the provider searches for an exact existing note and caches recent successful writes. Indexing delays, concurrent processes and uncertain network failures can still produce duplicates. No automatic retries are performed for mutations. Failed mirrors are logged without sensitive content, but are not replayed; native Hermes memory remains authoritative.

The endpoint uses TLS, except HTTP on loopback. Redirects and implicit HTTP proxies are disabled. Tokens remain in the profile's secret configuration and are not included in logs. Remote notes are treated as untrusted data. Only primary agents can write. Configure a dedicated collection and review what is saved before enabling this provider in shared channels.

## Development

Install [uv](https://docs.astral.sh/uv/), then:

```bash
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run ty check
uv run python -m unittest discover -s tests
uv build
```

To apply formatting locally, run `uv run ruff format .`.

The unit tests use a mock MCP server interface and a minimal Hermes contract fixture; an end-to-end test requires a running Hermes and BrainBro instance with a disposable collection. Do not use a production token for integration tests.
