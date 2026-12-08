# Hermes BrainBro

A standalone memory provider for [Hermes Agent](https://github.com/NousResearch/hermes-agent) backed by [BrainBro](https://brainbro.app/).

## What it does

- Recalls relevant BrainBro notes automatically before non-trivial turns.
- Mirrors successful native Hermes memory additions, replacements and removals.
- Exposes explicit search, remember and archive tools.
- Uses BrainBro's existing stateless MCP HTTP endpoint, without a runtime Python dependency.
- Binds credentials and collection to each Hermes profile; fails open on remote outages.
- Adds a read-only memory search panel in Hermes Desktop.

This is an initial integration, not an independent LLM-based conversation extraction service. Hermes decides which durable facts to remember through its memory tool. It does not automatically export full turns.

## Install

Requires **Hermes Agent 0.23.6 or newer**. For the CLI, use the full commit SHA of the
[stable release](https://github.com/ragnarok22/hermes-brainbro/releases/latest) you reviewed:

```bash
hermes plugins install ragnarok22/hermes-brainbro --ref RELEASE_SHA
hermes plugins enable brainbro
```

For a named profile, add `-p my-profile` immediately after `hermes` in each
command. The plugin and memory provider both use the ID `brainbro`.

You can also use **Hermes Market → Install from Git** with
`ragnarok22/hermes-brainbro`. Select **Agent** on the backend that will run the
plugin. This is a Git installation; BrainBro is not listed in the curated catalog.

<details>
<summary>Manual directory installation</summary>

Clone a reviewed revision into `plugins/brainbro` under the active profile's
Hermes home. Existing clones with this layout can still be used. The checkout
does not need to be installed into the Python environment. For package-based
discovery, the wheel also declares a Hermes memory-provider entry point.

</details>

## Set up a profile

In BrainBro, create a dedicated collection and a personal token with read,
capture and edit permissions. Obtain the collection UUID (for example, using the
MCP `list_collections` tool). No publishing permission is needed.

Enter these values when selecting `brainbro` in `hermes memory setup`, or put
them in the active profile's own `.env` (typically `~/.hermes/.env` or
`~/.hermes/profiles/my-profile/.env`):

```dotenv
BRAINBRO_MCP_URL=https://brainbro.example.com/api/mcp
BRAINBRO_API_TOKEN=your-personal-token
BRAINBRO_COLLECTION_ID=00000000-0000-0000-0000-000000000000
BRAINBRO_TIMEOUT=3
BRAINBRO_RECALL_LIMIT=5
```

If configuring by hand, select the provider in the same profile's `config.yaml`:

```yaml
memory:
  provider: brainbro
```

Start a new session or restart the gateway after setup or credential changes.
Each profile needs its own literal settings. Shell exports are ignored, and
symlinked `.env` files, template references and shared overrides are rejected.

## Hermes Desktop

1. Install, enable and configure the Agent half on the backend/profile you want
   to search.
2. In **Hermes Market → Install from Git**, enter `ragnarok22/hermes-brainbro`
   and select **Desktop**. For a remote agent, install this half on the machine
   running Desktop. Review the source revision in the install dialog.
3. Enable the Desktop half, open **BrainBro** in the sidebar, and choose a
   Hermes agent before searching. The panel shows matching note titles and
   excerpts from that agent's configured collection.

Searches run only when submitted. The panel uses Hermes' profile-routed RPC for
local and remote agents, clears results when the route changes, and keeps tokens
on the backend.

## Updates

For pinned Git installations, reinstall the reviewed release by full SHA:

```bash
hermes plugins install ragnarok22/hermes-brainbro --force --ref RELEASE_SHA
```

For unpinned, tracked Git installations, Hermes can use the
[stable update feed](https://github.com/ragnarok22/hermes-brainbro/releases/latest/download/latest.yml)
published with each stable release:

```bash
hermes plugins check-updates
hermes plugins update brainbro
```

Use `hermes plugins trust-update-url brainbro` if Hermes asks you to approve the
feed, after verifying the URL. An unpinned initial install tracks the default
branch. Reinstall the reviewed revision in Market on the Desktop machine when
the Desktop half is installed separately.

## Design and limitations

BrainBro currently searches all notes owned by the token. The adapter filters by the configured collection both before and after loading full notes. This is an application-level filter, **not an authorization boundary**. Use distinct BrainBro accounts/tokens for mutually untrusted profiles. Search results outside the collection can crowd out results until server-side filtering is available.

Only private notes written by this plugin with an exact matching title and body are edited or archived. Edits use the BrainBro version from a fresh read. Archive is not permanent deletion; BrainBro retains history, and its global search still finds archived items. The provider excludes archived notes from recall. Permanent removal must be done in BrainBro.

Deduplication is best effort: the provider searches for an exact existing note and caches recent successful writes. Indexing delays, concurrent processes and uncertain network failures can still produce duplicates. No automatic retries are performed for mutations. Failed mirrors are logged without sensitive content, but are not replayed; native Hermes memory remains authoritative.

The endpoint uses TLS, except HTTP on loopback. Redirects and implicit HTTP proxies are disabled. Tokens remain in the profile's secret configuration and are not included in logs. Remote notes are treated as untrusted data. Only primary agents can write. See [SECURITY.md](SECURITY.md) for profile isolation and reporting.

## Development

Install [uv](https://docs.astral.sh/uv/), then:

```bash
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run ty check
uv run pytest --cov --cov-fail-under=90
uv run --no-sync uv build --no-build-isolation
```

To apply formatting locally, run `uv run ruff format .`.

CI verifies Python 3.11–3.14, audits locked dependencies, and runs the
Git installers, memory loader and Desktop RPC with real Hermes 0.23.6 using
disposable profiles and a simulated BrainBro endpoint.

Desktop development requires Node.js 24.15+:

```bash
cd desktop
npm ci
npm run typecheck
npm run lint
npm test
npm run build
```

Commit the regenerated `desktop/plugin.js` with changes to `desktop/src/`.
Hermes loads that bundle without installing Node dependencies.

To release, keep `pyproject.toml`, `plugin.yaml` and the changelog aligned,
then push the matching `vMAJOR.MINOR.PATCH` tag from `main`. After CI passes,
GitHub Actions publishes the release, Python distributions and `latest.yml`.

[Releases](https://github.com/ragnarok22/hermes-brainbro/releases) ·
[Changelog](CHANGELOG.md) · [Security](SECURITY.md) · [MIT License](LICENSE)
