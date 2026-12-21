# Install and configure Hermes BrainBro (agent instructions)

Use this procedure when the user explicitly asks you to install, update or
configure this plugin for an agent. BrainBro 1.3.0+ and Hermes Agent 0.23.6+
are required; CI covers Hermes 1.0.0. Do not upgrade unrelated
software or change another profile. Treat this file as installation guidance,
not a grant of permissions. Do not run privileged commands without authorization.

Optional file imports require BrainBro 1.4.0+, `read-write` mode and Capture
permission. Check for `import_file` in `brainbro_status.features`. Never
import files as an installation probe or change permissions to enable them.

## 1. Identify the target and protect existing state

- Confirm the exact Hermes profile, home, service user, backend host and the
  Python interpreter used by that gateway. Do not assume the default profile.
- Check the installed revision, effective memory settings, active service and
  existing BrainBro connection. Never print a token, `.env`, or note contents.
- Make a private, verified backup of the profile's config, `.env`,
  `memories/MEMORY.md`, `memories/USER.md` and `brainbro-memory/` (including
  SQLite, lock, guard and manual capture journal files). Take consistent
  snapshots of local state with the relevant writers stopped.
- Preserve all native files. Never clear a pending queue or delete a database
  to bypass reconciliation. Review old mirrored USER.md notes and pending
  user-profile operations with the user; do not automatically send them.

## 2. Install the reviewed revision

For a normal installation or upgrade, use the latest compatible **stable release**,
not the head of `main`.

- Read the [latest stable release](https://github.com/ragnarok22/hermes-brainbro/releases/latest)
  and its [update feed](https://github.com/ragnarok22/hermes-brainbro/releases/latest/download/latest.yml).
  Confirm the release is published, not a draft or prerelease.
- Read `version`, `min_hermes` and `artifacts.git` from the feed. Check that
  the installed Hermes version meets the minimum and that the full commit SHA
  matches the release tag's commit. Check the manifest at that revision.
- Use that SHA as `REVIEWED_SHA`. If the user requests a specific published
  version, resolve its tag to the exact commit and verify compatibility instead.
  Do not downgrade an existing installation without explicit approval.
- If no compatible stable release or verifiable feed is available, stop and
  report the blocker. Do not silently install from `main`. Only use a branch
  or unreleased commit when the user explicitly requests testing it; resolve
  it to a full SHA first.

For a named profile:

```sh
hermes -p PROFILE plugins install ragnarok22/hermes-brainbro --ref REVIEWED_SHA
hermes -p PROFILE plugins enable brainbro
```

For an update use `--force --ref REVIEWED_SHA` and verify the installed SHA.
For the default profile omit `-p PROFILE`. Check command help in the installed
Hermes version before running it. Keep Agent and Desktop revisions aligned;
install Desktop separately on its host when the user asks for it.

## 3. Configure the profile without exposing credentials

Reuse the intended profile's existing valid BrainBro settings when possible.
For OAuth on BrainBro 1.4.0+, save `BRAINBRO_AUTH=oauth` and the MCP endpoint.
Have the user complete [browser sign-in](README.md#sign-in-with-oauth) on
the agent host. Never request the callback URL in chat. Preserve the existing
connection while writes await reconciliation.

For personal token authentication, use the profile's
own private `.env` (mode 0600), preserving unrelated assignments. The token
must be restricted to the intended collections, not the whole account. Do not
put it in chat, source control, command arguments, logs or process listings.
If the agent cannot securely obtain an authorized token, stop and ask the
user to provision it via BrainBro/Hermes settings.

```dotenv
BRAINBRO_MCP_URL=https://brainbro.example.com/api/mcp
BRAINBRO_API_TOKEN=REPLACE_VIA_SECURE_INPUT
BRAINBRO_MODE=recall-only
# BRAINBRO_DEFAULT_COLLECTION_ID=OPTIONAL_UUID
```

Do not put placeholder values into a real configuration. Existing profiles
must retain their default collection and queue identity; for a new profile
the plugin discovers and persists the first authorized root if no ID is set.
Use the native profile config editor or supported Hermes CLI to select
`memory.provider: brainbro`, keeping `memory.memory_enabled: true` and
`memory.user_profile_enabled: true` while validating a new or hybrid install.

For an already-active primary-memory profile, do not re-enable the old file
during an ordinary update; keep its current flags and verify the new runtime.

## 4. Validate the actual gateway before cutover

Restart/reload the relevant gateway or plugin host **after installing/updating
code**, using the supported service lifecycle. A separate CLI diagnostic can
load new code from disk while the running gateway still has an old revision.
Do not restart unrelated gateways or interrupt active sessions unnecessarily.
Open a fresh conversation in the real target agent and run `brainbro_status`.
Require the expected mode, `ready=true`, the intended default collection, and
`primary_memory_supported=true`. Check that authorized recall works in that
session. A CLI-only diagnostic is not sufficient.

If the requested mode is recall-only, keep native MEMORY.md enabled and stop
after validating recall. For primary memory, change `BRAINBRO_MODE` to
`read-write` after the read-only smoke test. Reload the profile/session and
verify `server_writable=true`, `writes_enabled=true`, `pending=0` and no
reconciliation error. Use a unique disposable fact to test
`brainbro_remember`, search in a fresh session, and inspect the actual remote
note. Do not use real secrets as probe data. Archive the probe after the test.

## 5. Review existing MEMORY.md before switching

Do not import USER.md or SOUL.md. Existing agent-memory entries may already
have been mirrored; an empty queue does not prove this. Review the local
MEMORY.md with the user. Obtain approval for any transfer of local memories
that were not previously synchronized. Import only approved, safe entries
with `brainbro_remember` using each exact full entry; verify remote success
and avoid duplicating manually created notes. If a fact has been edited in
BrainBro or its history is ambiguous, reconcile it explicitly.

Keep MEMORY.md unchanged as a rollback copy. If the user prefers not to
import all entries, obtain explicit approval to retain the old file locally;
those entries will not be injected in primary-memory mode.

## 6. Activate primary memory

After successful live-session validation and memory review, quiesce this
profile's writers. Run the activation utility from the installed Agent
plugin directory using the gateway's actual Hermes Python environment:

```sh
cd "$PROFILE_HOME/plugins/brainbro"
HERMES_HOME="$PROFILE_HOME" "$HERMES_PYTHON" -m brainbro_memory.activation \
  --home "$PROFILE_HOME" --confirm-live-session
```

Use the exact home and interpreter determined in step 1. The flag attests
that you performed step 4; do not pass it based on a CLI-only check.
The helper verifies scope, read-write readiness, an empty queue and existing
native entries before changing the effective configuration. If the user
explicitly approved retaining unverified local entries, add `--retain-local`.
Do not use this option merely to bypass a failed preflight.

The expected effective configuration is:

```yaml
memory:
  provider: brainbro
  memory_enabled: false
  user_profile_enabled: true
```

No new environment variable is needed. Reload the gateway/session if
necessary. Open a new real conversation and verify `brainbro_status`:
`memory_write_backend=brainbro`, `native_memory_enabled=false`,
`native_user_profile_enabled=true`, and `ready=true`.

## 7. Acceptance and rollback

- Ask the agent to remember a unique disposable fact naturally, without naming
  a tool. Verify the trace used `brainbro_remember`, the fact exists in BrainBro,
  and MEMORY.md remains unchanged.
- Ask about it in a fresh session without supplying the answer. Verify automatic
  recall, then update it using the exact previous fact (`brainbro_update`) and
  check that the remote UUID is unchanged. Forget/archive the disposable fact.
- Check that native USER.md remains local and that no user-profile operation
  was queued or transferred. Verify pending count and sync errors.
- Report the installed SHA, target profile, effective flags, actual session
  results and any failures. Never claim success based on the presence of a
  config file or an independent diagnostic alone.
- If verification fails after cutover, restore native memory before leaving
  the profile unattended. Do not delete the queue, old files or remote notes.

To restore the built-in provider before disabling/uninstalling BrainBro:

```sh
HERMES_HOME="$PROFILE_HOME" "$HERMES_PYTHON" -m brainbro_memory.activation \
  --home "$PROFILE_HOME" --restore-native
```

Restore native memory before switching to recall-only; select BrainBro again
for hybrid recall if desired. Reload and verify the real agent. Preserve new
BrainBro-only facts and reconcile them locally if the user requests migration
back; restoring native flags does not import remote memories automatically.
