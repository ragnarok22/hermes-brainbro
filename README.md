# Hermes BrainBro

A standalone memory provider for [Hermes Agent](https://github.com/NousResearch/hermes-agent) backed by [BrainBro](https://brainbro.app/).

## What it does

- Recalls relevant BrainBro notes automatically before non-trivial turns.
- In read-write mode, can replace native agent memory (MEMORY.md) or mirror it in hybrid mode; USER.md stays local.
- Exposes search and status tools. Remember, update and archive tools are shown
  only to primary agents in read-write mode.
- Uses the official BrainBro MCP API with collection-restricted credentials and no extra runtime Python dependency.
- Binds credentials and a default write collection to each Hermes profile; fails open on remote outages.
- Adds collection browsing and an explicit notebook manager in Hermes Desktop.

This is an initial integration, not an independent LLM-based conversation extraction service. Hermes decides which durable facts to remember through its native memory tool or BrainBro's direct tools. It does not automatically export full turns.

## Install

### Install with your agent

Copy and paste this prompt into your Hermes agent:

```text
Install and configure Hermes BrainBro as your primary memory, keeping USER.md local.
Follow https://raw.githubusercontent.com/ragnarok22/hermes-brainbro/main/INSTRUCTION.md and verify the setup.
```

### Manual installation

Requires **Hermes Agent 0.23.6 or newer**. CI tests both **0.23.6** and **1.0.0**.
For the CLI, use the full commit SHA of the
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

Requires BrainBro **v1.3.0 or later**, with official collection restrictions, scored search, capture idempotency and archival receipts. CI pins the [v1.3.0 release commit](https://github.com/TheBrainBro/brainbro/tree/599d3d03b97799c5a0d6b6b02ba6c6ce97dc9564). Older releases and the experimental fork contract are not supported. Create a personal API token restricted to one or more intended collections in **Settings → Personal tokens** (do not select whole-account access). Personal tokens currently have all permissions within their server-side reach; this plugin defaults to local `recall-only` mode. Direct OAuth sign-in/refresh is not implemented by the memory provider yet. The provider uses POSIX file locking (Linux/macOS).

In Hermes Desktop, open settings for the agent or profile you want to configure.
Under **Memory**, select **BrainBro** as the provider and open **Full config…**.
Enter the MCP endpoint and scoped token, then save. **Default collection (optional)**
chooses where new memories are written. Leave it blank to discover the first
accessible root (ordered by UUID) and persist it in the profile's own .env on
first successful connection. When editing an existing configuration, leave the
token and default collection fields blank to keep their saved values.
Changing the MCP endpoint requires a different token. When editing .env or using the CLI directly, rotate the token explicitly as well.

You can also select `brainbro` in `hermes memory setup`. Both setup paths use the
profile's own `.env` (typically `~/.hermes/.env` or `~/.hermes/profiles/my-profile/.env`).
To configure it by hand, add:

```dotenv
BRAINBRO_MCP_URL=https://brainbro.example.com/api/mcp
BRAINBRO_API_TOKEN=your-collection-scoped-token
BRAINBRO_MODE=recall-only
# Optional: auto-discovered and saved on first connection.
# BRAINBRO_DEFAULT_COLLECTION_ID=00000000-0000-0000-0000-000000000000
BRAINBRO_TIMEOUT=3
BRAINBRO_RECALL_LIMIT=5
BRAINBRO_MIN_SCORE=0.5
```

If configuring by hand, select the provider in the same profile's `config.yaml`:

```yaml
memory:
  provider: brainbro
```

The token determines the readable collections, including reachable descendants.
The default collection is the write destination, not a search filter. An empty
scope or a revoked default fails closed; the plugin never silently picks a
replacement. Managed edits and archival remain constrained to the default
subtree. To change the default intentionally, first reconcile pending operations
and local suppressions in the previous collection. For an existing installation,
set the previous destination explicitly using the new variable before restarting;
the previous configuration key is not supported.

After installing or updating plugin code, restart the gateway/plugin host so the
running process actually loads the new revision. Start a fresh real agent
session after setup or credential changes; a separate CLI diagnosis can load
new code while an older gateway remains in memory.
Each profile needs its own literal settings. Shell exports are ignored, and
symlinked `.env` files, template references and shared overrides are rejected. Ask the agent to run `brainbro_status` to verify the remote contract, collection permission and pending writes. Do not enable `read-write` until the read-only smoke test passes.

### BrainBro as primary agent memory

The recommended read-write setup disables native MEMORY.md after a successful
live gateway smoke test, keeping USER.md local. See [INSTRUCTION.md](INSTRUCTION.md)
for the staged activation command. Existing MEMORY.md is preserved and its
entries must be verified remotely or explicitly retained locally before
cutover. Selecting the provider or saving settings alone does not disable the
native store; this prevents silent memory loss during an upgrade.

```yaml
memory:
  provider: brainbro
  memory_enabled: false
  user_profile_enabled: true
```

Both supported Hermes versions implement these independent flags. BrainBro
automatically adapts its session instructions and exposes direct memory tools
in read-write mode. Keep MEMORY.md enabled for hybrid or recall-only use.
Restore native memory before disabling/uninstalling BrainBro or switching a
primary-memory profile to recall-only. Historical USER.md mirrors are not
automatically removed; previously queued user writes are retained and blocked
for explicit reconciliation, not silently sent.

## Hermes Desktop

1. Install, enable and configure the Agent half on the backend/profile you want
   to search.
2. In **Hermes Market → Install from Git**, enter `ragnarok22/hermes-brainbro`
   and select **Desktop**. For a remote agent, install this half on the machine
   running Desktop. Review the source revision in the install dialog.
3. Enable the Desktop half and open **BrainBro** in the sidebar. Choose a Hermes
   agent from the menu (grouped by machine), then search for a topic or detail.
   Use **Show more** to expand a longer excerpt from the agent's authorized collections.

Searches run only when submitted. The panel uses Hermes' profile-routed RPC for
local and remote agents, clears results when the route changes, and keeps tokens
on the backend.

Use **Connection and sync** in the BrainBro panel, or **Settings → Plugins →
BrainBro**, to test the selected agent’s saved settings and verify its
collection permissions. **Refresh queue** checks pending operations and the
last sync error without contacting BrainBro. In read-write mode with a writable
collection token, **Retry sync** asks for confirmation and attempts one existing
queued operation. **Inspect pending operations** shows only action, target, sequence and error metadata. The notebook browser is read-only unless the profile is in `read-write` mode and the token allows the selected action.

**Load collections** discovers the authorized hierarchy. Select a collection to
browse its notes and statistics; search still spans every authorized collection.
In read-write mode, the notebook manager can create subcollections, create notes
in a selected destination, edit Markdown with a version precondition, add a note
to another authorized collection, or archive a note after confirmation. Organize
adds membership; it does not move or remove existing memberships. A scoped token
cannot create a new root. Public notes and notes shared outside the token's
scope cannot be modified from this panel. Explicit manual changes affect
BrainBro, not Hermes native memory; later automatic sync may require
reconciliation if a managed note was changed or archived. Manual writes are
never automatically retried; verify an uncertain result before retrying. Manual
capture retries keep their original operation UUID, endpoint, credential and
payload binding in a private profile-wide journal. Retries with a changed
connection or draft, an expired receipt window (23 hours), or a backward clock
are refused. Retain and back up `brainbro-memory/manual-captures.db`; if local
state is lost or restored, reconcile outstanding drafts before resubmitting. The count includes non-note items and is before local suppression; displayed pages include notes only and can contain fewer results. Update the Agent and Desktop halves together. Open in BrainBro opens the configured server's note route only on request and still requires the user's normal web session.

## Migrating from the experimental fork

Prefer a new disposable collection and restricted token for the first official deployment. Back up the old profile state and remote notes before upgrading. Previous queue rows and tombstones are retained; used legacy state blocks automatic recall and replay until reconciled. The old generated titles cannot reliably identify notes after user edits. Do not delete SQLite to bypass this check. If keeping the same collection, manually reconcile old notes and any pending operations first; see the recovery procedure below. No automatic legacy note adoption or database migration on the BrainBro server is performed by this plugin.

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

## Behavior

- `brainbro_search`: bounded search across the token's authorized collections. Only organized notes with an adequate official relevance score are recalled; the minimum score defaults to 0.5 and can be adjusted.
- `brainbro_status`: reports endpoint reachability, authentication when verified,
  the default collection and its permissions, and the probe latency in
  milliseconds. It also shows the pending count and any saved error on the first
  queued operation. In an agent session it also reports the native memory flags,
  primary-memory support and actual write backend. It does not expose credentials or note bodies.
- `brainbro_remember`, `brainbro_update`, `brainbro_forget`: primary-agent, read-write operations. Update takes the exact previous managed fact and the new fact; it never creates an unrelated note when the old fact is unmapped. A queued initial save must synchronize before it can be updated. An accepted local queue entry is not a successful remote write. Forget archives only a UUID managed by this profile, and only if the note still contains exactly the original fact and is not shared outside the scope or public. It does not delete history. Unmapped facts do not trigger an archive of someone else's note.
- Native MEMORY.md add/replace/remove operations are queued in hybrid mode. USER.md writes are never forwarded. Direct BrainBro memory writes use the same durable queue. After a completed primary turn
  in `read-write` mode the provider replays up to five pending mutations in order,
  stopping on the first failure. The queue and the error on its first pending
  operation survive a restart.
  Capture retries reuse the operation UUID as the official idempotency key. An uncertain capture stops automatically if 23 hours have elapsed, the clock moves backward, or the credential changes. Edits use the returned note version and a partial replacement. An unchanged generated title is updated with the new fact; user-selected titles are preserved. A retry must match both the planned title and body, otherwise conflicts need manual reconciliation. Archive requires the official `archived` receipt containing the requested item UUID; a lost archive response with an inaccessible note is ambiguous. The queue lives in `brainbro-memory/` under the profile home,
  separated by endpoint and collection. In `recall-only`, native remove/replace
  still suppress mapped note UUIDs locally, including renamed notes.
- If a permanent conflict stalls the FIFO, inspect the server and pending count; do not delete the state database to clear an error. It contains pending text and tombstones. A user may explicitly re-add a fact in read-write mode; the tombstone clears only after acknowledged remote mutation, never before a later queued remove.
- Each profile must own its URL, token and saved default collection. Shared, interpolated or ambient credentials are refused. Use distinct collections for agents with different data access. No automatic publication or full transcript upload.

### Recall recovery (host administrator)

A persistent guard blocks external recall across agent sessions and Desktop if a local remove/replace cannot commit, or the previous content is unavailable. The queue remains intact. Retry existing operations with the approved sync action; compare native and remote memory, manually reconcile missing changes, and stop the Hermes gateway and all other processes for the profile before clearing the guard. Never use this command simply to bypass a failure.

From the installed plugin directory (or a wheel installation) using the Hermes Python interpreter:

```sh
python -m brainbro_memory.recovery --home PROFILE_HOME --endpoint MCP_URL --collection COLLECTION_UUID
# Only after manual reconciliation and an empty queue:
python -m brainbro_memory.recovery --home PROFILE_HOME --endpoint MCP_URL --collection COLLECTION_UUID --confirm-reconciled
```

No token is needed. A nonempty queue prevents clearing. After manually verifying the remote outcome of the current FIFO head, an administrator may explicitly acknowledge it with `--confirm-reconciled --acknowledge-operation OPERATION_UUID --item-id REMOTE_ITEM_UUID` (the item ID is required for add/replace; include it for remove if known). This records the verified mapping or suppression and advances only that head; it never sends a remote request. Use a separate `--confirm-reconciled` after the entire queue and legacy notes are reconciled. The utility never discards pending operations automatically. Back up the private SQLite, lock and guard files together. If the entire filesystem was unwritable, a crash occurred before Hermes called the hook, or the state was lost/restored, keep recall disabled until manual reconciliation; no local marker can prove those cases safe.

Before rollback, restore native memory with the activation utility, disable the external provider, and retain the private state and backup. Revoking the scoped token prevents further remote use. Do not delete an outbox containing unacknowledged operations.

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

CI verifies Python 3.11–3.14 and audits locked dependencies. On Hermes Agent
0.23.6 and 1.0.0, it exercises the Git installers, memory loading, native settings,
Desktop RPC and the update feed using disposable profiles and a simulated
BrainBro endpoint. CI also exercises the pinned official BrainBro backend and PostgreSQL
through loopback HTTP.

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
