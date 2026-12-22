# Hermes BrainBro

Give [Hermes Agent](https://github.com/NousResearch/hermes-agent) access to your
[BrainBro](https://brainbro.app/) notes. Hermes automatically recalls relevant
notes before substantive turns. You can also mirror new memories to BrainBro or
use it as your agent's primary memory.

[Quick start](#quick-start) · [Memory modes](#memory-modes) ·
[Hermes Desktop](#hermes-desktop) · [Updates](#updates) ·
[Troubleshooting](#troubleshooting) · [Development](#development)

Hermes decides what to remember through its native memory tool or the BrainBro
tools. The plugin does not upload full conversations, and `USER.md` stays local.

## Quick start

**Requirements:** Hermes Agent **0.23.6+**, BrainBro **1.3.0+** and a Linux or
macOS agent host. The plugin uses the official BrainBro MCP API and needs no
additional Python runtime dependencies. CI tests Hermes **1.0.0**.
OAuth, note history and importing files from URLs require BrainBro **1.4.0+**.

### Install the plugin

**With your agent:** paste this prompt into Hermes and follow its setup flow:

```text
Install the latest stable Hermes BrainBro with update checks. Ask before applying updates. Follow https://raw.githubusercontent.com/ragnarok22/hermes-brainbro/main/INSTRUCTION.md
```

**From the CLI:** use a tracked Git install so Hermes can tell you about new
stable releases. For a named profile, put `-p my-profile` immediately after
`hermes` in every command. Already installed? See [Updates](#updates).

1. Check the [latest stable release][stable-release] and its [update feed][update-feed].
   Confirm the tag points to the full commit in `artifacts.git` and your
   Hermes version meets `min_hermes`.
2. Run `hermes plugins auto-update`. On Hermes 1.0.0, the gateway checks
   every 24 hours by default. To review each update, leave automatic
   installation **off**. `hermes plugins auto-update off` applies to every
   plugin in this profile.
3. The installer starts from the default branch. Compare its commit with
   `artifacts.git`:

```bash
git ls-remote https://github.com/ragnarok22/hermes-brainbro.git HEAD
```

If they differ, use [the verified tag procedure](INSTRUCTION.md#install-from-a-release-tag)
to keep update checks without installing unreleased code. If they match, run:

```bash
hermes plugins install ragnarok22/hermes-brainbro --no-enable
hermes plugins check-updates --json
```

For `brainbro`, verify that `current` and `latest` both match `artifacts.git`
and `needs_fixing` is empty. Stop if they differ or the check fails. Then run
`hermes plugins enable brainbro` and [set up the profile](#set-up-a-profile).

<details>
<summary>Install from Hermes Market or a local directory</summary>

In **Hermes Market → Install from Git**, enter `ragnarok22/hermes-brainbro`
and select **Agent** on the backend that will run the plugin. Confirm the
reviewed commit matches the stable feed before installing.

For a directory install, clone a reviewed revision into `plugins/brainbro`
under the active profile's Hermes home. No Python package installation is
needed for that layout. The optional wheel also declares a Hermes
memory-provider entry point.

</details>

### Set up a profile

Choose a personal token (default) or [OAuth](#sign-in-with-oauth) for each profile.

1. In BrainBro, go to **Settings → Personal tokens** and create a token
   restricted to the collections you want Hermes to access.
2. In the target Hermes profile's settings, open **Memory**, select
   **BrainBro**, then choose **Full config…**. Enter your MCP endpoint and
   token, leave the mode at **Recall only**, and save. From the CLI, you can
   select `brainbro` in `hermes memory setup`.

The **default collection** is the destination for automatic writes. If left
unset, the plugin picks the first accessible root by UUID and saves it in the
profile's `.env` on the first successful connection. Search spans all
collections the token can access, including descendants.

When editing saved settings in **Full config…**, leave the token and collection
fields blank to keep their values. Use a different token if you change the
endpoint, including when editing `.env` directly.

<details>
<summary>Configure the profile manually</summary>

In the target profile's own `.env` (usually `~/.hermes/.env` or
`~/.hermes/profiles/my-profile/.env`), add your endpoint and scoped token:

```dotenv
BRAINBRO_MCP_URL=https://brainbro.example.com/api/mcp
BRAINBRO_API_TOKEN=your-collection-scoped-token
BRAINBRO_MODE=recall-only
```

In that profile's `config.yaml`, select the provider and keep native memory
enabled for initial validation:

```yaml
memory:
  provider: brainbro
  memory_enabled: true
  user_profile_enabled: true
```

| Optional `.env` setting | Default | Purpose |
| --- | --- | --- |
| `BRAINBRO_MODE` | `recall-only` | Allows recall only or enables remote writes with `read-write`. |
| `BRAINBRO_DEFAULT_COLLECTION_ID` | Discovered on first connection | UUID of the collection for automatic writes. |
| `BRAINBRO_TIMEOUT` | `3` | Timeout in seconds for ordinary MCP requests, including permission checks (`0.25`–`15`). |
| `BRAINBRO_IMPORT_TIMEOUT` | `30` | Timeout in seconds for the `import_file` request (`1`–`60`). |
| `BRAINBRO_RECALL_LIMIT` | `5` | Maximum notes per automatic recall (`1`–`10`). |
| `BRAINBRO_MIN_SCORE` | `0.5` | Minimum relevance score for automatic recall (`0`–`1`). |

Use literal values in each profile's own `.env`. The plugin requires HTTPS
except on loopback and does not read shell exports, symlinks, template
references or shared overrides.

</details>

### Sign in with OAuth

With BrainBro 1.4.0+, save the MCP URL (`https://your-host/api/mcp`) and
choose **OAuth** under **Memory → BrainBro → Full config…**. Alternatively,
set `BRAINBRO_AUTH=oauth` and `BRAINBRO_MCP_URL` in the profile's `.env`.
OAuth ignores `BRAINBRO_API_TOKEN`. Reconcile pending writes before switching.

On the agent host, use Hermes' Python interpreter in the installed plugin
directory. Replace `PROFILE_HOME` with the profile's absolute path:

```sh
python -m brainbro_memory.auth login --home PROFILE_HOME
```

In the browser, grant Read and select specific collections. For writes also
grant Capture and Edit. Whole-account access is refused. For a remote agent,
add `--manual` and open the printed URL on your computer. Copy the final
localhost address from the browser (a connection error is expected) into the
hidden terminal prompt. Keep that URL out of chat and logs.

Tokens refresh automatically before expiry or after one authentication
rejection. To disconnect, run `python -m brainbro_memory.auth logout --home PROFILE_HOME`
before changing the endpoint or authentication method. This revokes the
connection and clears its local tokens. If BrainBro already revoked access,
log out locally and sign in again. Verify in a fresh agent conversation.
If revocation fails, the profile keeps its tokens so you can retry logout.
Desktop reports a missing or expired OAuth connection under **Connection & sync**.

### Verify the connection

Restart the gateway or plugin host after installing or updating the plugin.
After setup or credential changes, open a **new conversation in the target
agent** and ask it to run `brainbro_status`. Check that it reports
`ready=true`, the intended collection, `recall-only` mode for a new setup,
and no sync errors. Ask about a known note to confirm recall works.

A standalone CLI check can load newer code than the running gateway. Verify
the live session before enabling writes.

## Memory modes

| Setup | `BRAINBRO_MODE` | Native `MEMORY.md` | Where Hermes saves new memories |
| --- | --- | --- | --- |
| **Recall only** (default) | `recall-only` | Enabled | Locally; BrainBro supplies recall. |
| **Hybrid** | `read-write` | Enabled | Native memory changes are queued for BrainBro; direct BrainBro writes also work. |
| **Primary memory** | `read-write` | Disabled | BrainBro is the agent's write backend. |

All three setups keep `USER.md` local. Remote writes also require permission
from BrainBro; recall-only mode does not change the token's server-side permissions.

- **Hybrid:** enable `read-write` after recall works, then
  [test writes in the live agent](INSTRUCTION.md#4-validate-the-actual-gateway-before-cutover).
- **Primary memory:** after the write test, follow the
  [cutover steps](INSTRUCTION.md#5-review-existing-memorymd-before-switching).
  Verify existing `MEMORY.md` entries in BrainBro or explicitly retain them
  in the local rollback copy. The activation utility disables `MEMORY.md`
  while keeping `USER.md` enabled.

### Agent tools

| Tool | Purpose |
| --- | --- |
| `brainbro_search` | Search the token's authorized collections. Automatic recall uses organized notes that meet the minimum relevance score. |
| `brainbro_status` | Check connectivity, collection permissions, active write backend, and the pending queue without exposing credentials or note bodies. |
| `brainbro_remember` | Queue a new fact for BrainBro. |
| `brainbro_update` | Update a fact already managed by this profile, using the exact previous text. |
| `brainbro_forget` | Archive a managed note if its content and sharing still permit it. |
| `brainbro_import_file` | Ask BrainBro to download a file from a public URL and return its attachment Markdown. |

The last four tools require a primary agent in `read-write` mode.
A queued write is only confirmed once it syncs to BrainBro.

Primary agents also have direct notebook tools. These operate independently
of managed memories and the sync queue. Ask for a specific destination,
for example: “Create a Project notes subcollection under Work, and save a
note there with the meeting agenda.”

| Tool | Purpose |
| --- | --- |
| `brainbro_list_collections` | Discover authorized collections, parents, counts and available actions. |
| `brainbro_list_notes` / `brainbro_get_note` | Browse one collection or read a note and its current version. |
| `brainbro_list_revisions` / `brainbro_get_revision` | Review a visible note's history or read a saved version by note and revision ID (BrainBro 1.4.0+). |
| `brainbro_create_collection` / `brainbro_create_note` | Create a subcollection or a Markdown note at a chosen destination. |
| `brainbro_edit_note` / `brainbro_organize_note` | Edit a versioned note or add another collection membership. |
| `brainbro_archive_note` | Archive a versioned note with explicit confirmation. |

Direct changes require `read-write` and the corresponding server permission.
After an uncertain create, verify the note in BrainBro. Reuse `operation_id`
with the same draft for a safe retry. Refresh permissions with `brainbro_status`.

### Attach a file

Hermes offers `brainbro_import_file` when the scoped server advertises it
(BrainBro 1.4.0+ with Capture permission). If permissions change or the server
was offline, run `brainbro_status` to refresh `features`. Start a new conversation
if Hermes still shows the previous tool list.

Ask Hermes to import a public file and save it
with a fact. For example: “Import the PDF at `https://example.org/guide.pdf`
and remember it as the project setup guide.”

BrainBro downloads the file and stores its source URL. Use a direct HTTP(S)
link without credentials, signed parameters or other secrets. The plugin
rejects common token and signature parameters, including encoded names.
Check the entire URL for private data before sending it to Hermes.

Importing alone leaves the file unattached. Include the returned `markdown`
unchanged in a note (`brainbro_create_note` or `brainbro_edit_note`), a managed
memory (`brainbro_remember` or `brainbro_update`), or a Desktop draft and save
it. BrainBro removes unused files after seven days. Imports
are never queued or automatically retried. A timeout can leave the download
running on the server. Check BrainBro before retrying. For slow downloads,
adjust **File import timeout** in the profile's Memory settings.
On 1.3.0, memory and notebook
operations remain available without file import.

## Hermes Desktop

1. Set up the **Agent** component on the backend and profile you want to use.
2. In **Hermes Market → Install from Git**, enter `ragnarok22/hermes-brainbro`
   and install **Desktop** on the machine running the app. Use the same
   reviewed revision for both components and update them together.
3. Enable the Desktop component, open **BrainBro** in the sidebar, and
   select an agent.

| To… | Use… |
| --- | --- |
| Find a note | Open **Search** to search the agent's authorized collections. Use **Show more** to expand an excerpt. |
| Browse the notebook | Open **Collections → Load collections**. Expand a branch and select a collection to browse its notes. Use the path above the tree to return to an ancestor. |
| Compare revisions | Choose **Read full note → View history**. Select a saved version to compare it with the note as opened. History is read-only; use **Open in BrainBro** to restore a revision. |
| Edit the notebook | In **Collections**, an agent in `read-write` mode with the required permissions can create subcollections and notes, edit Markdown, add notes to collections, or archive notes. |
| Attach a file | In a new or existing note, expand **Attach a file from a URL**, enter the public link and choose **Import file**. Review the Markdown and choose **Save note**. |
| View an attachment | Choose **Read full note** and use the attachment card to open the note in BrainBro. Desktop does not download files or render remote images. |
| Check the connection or queue | Open **Connection & sync** in the panel or **Settings → Plugins → BrainBro**. **Refresh queue** shows the first pending change. **Inspect pending operations** lists IDs, age, sync attempts and any retry restrictions. |
| Retry a pending write | In read-write mode with a writable token, use **Retry sync** to confirm and attempt one queued operation. |

Search runs through the selected agent, local or remote. Results and drafts
stay in place as you switch sections and clear when you switch agents. The
token stays on the backend.

Attachment cards recognize BrainBro's inline `![name](attachments/UUID.ext)`
links. Desktop keeps the last 50 import receipts in memory for the selected
agent to show original filenames and sizes. When only the note Markdown is
available, cards show the link label and file format. Unnamed images get a
numbered label.

<details>
<summary>Notebook editing, counts, and manual retries</summary>

- Edits use version checks and archival requires confirmation.
  Save or cancel an open draft before changing collections or archiving a note.
  **Add to collection** keeps existing memberships. Scoped tokens cannot create
  roots or modify public notes or notes shared outside their scope.
- The collection count includes other item types and locally suppressed items.
  Selecting a collection expands its path and keeps other branches as you left them.
  Pages show notes only and may contain fewer results than the count suggests.
  **Open in BrainBro** uses your usual web session on the configured server.
- Manual edits affect BrainBro directly. If a managed note changes, automatic
  sync may need reconciliation. Check uncertain writes on the server before
  retrying: manual writes are never retried automatically.
- Manual capture retries use the same operation UUID and are tied to the
  original endpoint, credential and draft. A change to any of these, a
  backward clock or an expired 23-hour window blocks the retry. Back up the
  profile's `brainbro-memory/manual-captures.db` and reconcile outstanding
  drafts before retrying if the journal is lost or restored.

</details>

## Updates

Run `hermes plugins list --user --plain` on the agent host to check the
source of `brainbro`. Use the same profile as for installation.

**Tracked Git (`git`).** Run `hermes plugins check-updates --json`. If
Hermes reports a missing or changed feed, verify `update_url` in the installed
`plugin.yaml` matches the [official feed][update-feed] exactly before running
`hermes plugins trust-update-url brainbro`. Then repeat the check.

When `update_available` is true, confirm `latest` matches the feed's
`artifacts.git` and review the [release][stable-release]. To apply it:

```bash
hermes plugins update brainbro
hermes plugins check-updates --json
```

Confirm `current` matches the approved commit.

**Pinned Git (`git pinned@…`).** Hermes skips release checks for installs
made with `--ref`. To keep the pin and move it to a reviewed release, use
`hermes plugins install ragnarok22/hermes-brainbro --force --ref RELEASE_SHA`
with its full commit SHA. To receive update notices instead, follow the
[migration steps](INSTRUCTION.md#switch-from-a-pin-to-tracked-updates).
Reinstalling with `--force` alone keeps the pin. Removing the plugin can
reset the memory provider, so back up the profile first.

After any update, bring a separate [Desktop install](#hermes-desktop) to the
same revision through Hermes Market. Restart the plugin host and
[verify in a fresh agent session](#verify-the-connection).

## Troubleshooting

Start with `brainbro_status` in a live conversation. Hermes can keep responding
during a BrainBro outage. If the default collection becomes inaccessible or
the scope is empty, the plugin blocks access rather than picking a replacement.

<details>
<summary>Pending writes, conflicts, and collection changes</summary>

- Native `MEMORY.md` changes in hybrid mode and managed memory writes share
  a durable queue under the profile's `brainbro-memory/` directory. After each
  completed primary turn in read-write mode, up to five operations replay in
  order and stop on the first failure. The queue and first error survive restarts.
- Check `pending_head` and `sync_guidance` in `brainbro_status` before retrying.
  `pending_head` identifies the first operation, which can differ from the
  `operation_id` returned for a later queued write. `attempt_count` includes
  sync attempts that failed during preflight. Older entries may lack timing
  data and count only attempts since the upgrade. No note text is included.
- If `blocked_reason` is set, resolve the cause before retrying. For example,
  `credential_changed` means the original write used another token, and
  `capture_expired` means the safe retry window has ended. Compare the remote
  note with the pending change before using the offline recovery procedure.
- An uncertain capture reuses its operation UUID and stops retrying after
  23 hours, a backward clock, or a credential change. Updates require the
  original fact to have synced and use the note's version. They preserve
  user-edited titles; a retry must match both the planned title and body.
  Archive requires an official receipt for the requested note UUID. A note
  becoming inaccessible after a lost response does not prove archival.
- Native removes and replacements can suppress mapped note UUIDs locally even
  in recall-only mode. Re-adding a fact clears its suppression only after
  BrainBro acknowledges the write, subject to later queued removals.
  Historical `USER.md` mirrors remain, and old queued user-profile writes are
  blocked for explicit reconciliation.
- Automatic writes and managed changes are bound to the saved default collection
  and its subtree. Reconcile pending writes and local suppressions before
  changing the default. Never delete the state database to clear a conflict:
  it contains pending facts and suppression records.

</details>

<details>
<summary>Recover blocked recall or restore native memory</summary>

A persistent guard blocks external recall across agent sessions and Desktop
if a local remove or replace cannot be recorded or its previous text is
unavailable. Keep the queue intact.
Compare native and remote memory, use the approved retry action for existing
operations, and reconcile missing changes. Stop the gateway and all other
processes for the profile before clearing the guard.

From the installed plugin directory (or with the wheel installed), use the
Hermes Python interpreter. The first command inspects the state; the second
clears the guard after manual reconciliation and only when the queue is empty.
Offline inspection includes the first pending operation when present. It uses
no token, so only the running agent can check for a changed credential.

```bash
python -m brainbro_memory.recovery --home PROFILE_HOME --endpoint MCP_URL \
  --collection COLLECTION_UUID
python -m brainbro_memory.recovery --home PROFILE_HOME --endpoint MCP_URL \
  --collection COLLECTION_UUID --confirm-reconciled
```

To acknowledge a verified queue head, add `--acknowledge-operation OPERATION_UUID`
to the confirmation command. Include `--item-id REMOTE_ITEM_UUID` for add or
replace, or for remove if known. This records only the verified outcome and
advances one operation without contacting BrainBro. Run a separate confirmation
after the full queue and any legacy notes are reconciled.

Back up the private SQLite, lock and guard files together. If the profile
filesystem was unwritable, Hermes crashed before recording a change, or local
state was lost or restored, keep recall disabled until you reconcile manually.

Before disabling or uninstalling BrainBro, or switching a primary-memory
profile to recall-only, [restore native memory](INSTRUCTION.md#7-acceptance-and-rollback)
and retain the private state and backup. Restoring native memory does not import
BrainBro-only facts.

</details>

<details>
<summary>Migrate from the experimental fork or the previous collection setting</summary>

If your profile uses the previous collection setting, set the same destination
with `BRAINBRO_DEFAULT_COLLECTION_ID` before restarting. The plugin no longer
reads the old setting.

For the experimental fork, back up the profile state and remote notes first.
Start with a disposable collection and a restricted token for the official API.
Used legacy state blocks automatic recall and replay until reconciled. If you
reuse the collection, verify old notes and pending operations manually; generated
titles cannot reliably identify edited notes. The plugin preserves legacy state
and does not adopt old notes or migrate the BrainBro server database.

</details>

## Development

<details>
<summary>Python checks and build</summary>

Install [uv](https://docs.astral.sh/uv/), then run:

```bash
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run ty check
uv run pytest --cov --cov-fail-under=90
uv run --no-sync uv build --no-build-isolation
```

Use `uv run ruff format .` to apply formatting. [CI](.github/workflows/ci.yml)
checks Python 3.11–3.14, audits dependencies, and tests the plugin against
Hermes 1.0.0 and the [pinned BrainBro v1.4.0 backend][brainbro-pin] with
PostgreSQL. The Hermes job uses the host's YAML parser to verify that the
update feed and manifest agree on the minimum supported version.

</details>

<details>
<summary>Desktop checks and build</summary>

Use Node.js 24.15+:

```bash
cd desktop
npm ci
npm run typecheck
npm run lint
npm test
npm run build
```

Commit the regenerated `desktop/plugin.js` alongside changes to `desktop/src/`.
Hermes loads this bundle without installing Node dependencies.

</details>

To release, align `pyproject.toml`, `plugin.yaml`, `uv.lock`,
`desktop/package.json`, `desktop/package-lock.json` and `CHANGELOG.md`, then
push the matching `vMAJOR.MINOR.PATCH` tag from `main`. After CI passes, GitHub
Actions publishes the release, Python distributions and `latest.yml`.

[Releases](https://github.com/ragnarok22/hermes-brainbro/releases) ·
[Changelog](CHANGELOG.md) · [Security](SECURITY.md) · [MIT License](LICENSE)

[stable-release]: https://github.com/ragnarok22/hermes-brainbro/releases/latest
[update-feed]: https://github.com/ragnarok22/hermes-brainbro/releases/latest/download/latest.yml
[brainbro-pin]: https://github.com/TheBrainBro/brainbro/tree/adbf7472a9b22ea871fd2a0d688bc34a700621d5
