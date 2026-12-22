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

## 2. Install or update a stable release

Use a **tracked Git install** for new profiles so Hermes can check for
releases. Keep existing pins unless the user approves a change. Examples
use `-p PROFILE`; omit it for the default profile. Set `PROFILE_HOME` to
the absolute path confirmed in step 1. Check `--help` on the installed
Hermes version before using these commands.

- Read the [latest stable release](https://github.com/ragnarok22/hermes-brainbro/releases/latest)
  and its [update feed](https://github.com/ragnarok22/hermes-brainbro/releases/latest/download/latest.yml).
  Confirm the release is published, not a draft or prerelease.
- Check `version`, `min_hermes` and `artifacts.git` against the release tag's
  **commit** (peel annotated tags) and its `plugin.yaml`. Verify Hermes meets
  the minimum. The manifest's `update_url` must be exactly
  `https://github.com/ragnarok22/hermes-brainbro/releases/latest/download/latest.yml`.
  Use the full commit SHA as `REVIEWED_SHA`. Stop on missing or inconsistent
  evidence. Never silently downgrade or install unreleased code.
- Run `hermes -p PROFILE plugins list --user --plain` and
  `hermes -p PROFILE plugins auto-update`. If automatic installation is on,
  pause and explain that `hermes -p PROFILE plugins auto-update off` requires
  approval because it affects every plugin in the profile. A check interval
  of zero disables scheduled checks. Manual checks remain available.

### New tracked install

Compare `git ls-remote https://github.com/ragnarok22/hermes-brainbro.git HEAD`
with `REVIEWED_SHA`. If they differ, [install from the release tag](#install-from-a-release-tag).
If they match, install without `--ref` and leave the plugin disabled for verification:

```sh
hermes -p PROFILE plugins install ragnarok22/hermes-brainbro --no-enable
hermes -p PROFILE plugins check-updates --json
```

For `brainbro`, verify `current`, `latest` and the output of
`git -C "$PROFILE_HOME/plugins/brainbro" rev-parse HEAD` all equal `REVIEWED_SHA`.
Stop on a mismatch, `needs_fixing` or any error. Only after verification
run `hermes -p PROFILE plugins enable brainbro`.

### Install from a release tag

For a fresh install when the default branch differs, clone the verified tag
into a private staging directory outside `plugins/`. Replace `RELEASE_TAG`
with the stable tag:

```sh
STAGE=$(mktemp -d)
git clone --depth 1 --branch RELEASE_TAG https://github.com/ragnarok22/hermes-brainbro.git "$STAGE/brainbro"
git -C "$STAGE/brainbro" rev-parse HEAD
```

Verify the SHA and `update_url` before running
`hermes -p PROFILE plugins validate "$STAGE/brainbro"`. Review any warnings
and stop on failure. Move the verified checkout, including `.git`, into the
vacant `$PROFILE_HOME/plugins/brainbro` path. With the user's approval of
the official feed, run:

```sh
hermes -p PROFILE plugins adopt brainbro
hermes -p PROFILE plugins trust-update-url brainbro
hermes -p PROFILE plugins check-updates --json
```

Apply the same checks and enable step as in [New tracked install](#new-tracked-install).

### Update a tracked install

Run `hermes -p PROFILE plugins check-updates --json`. If the feed needs
trust, inspect the installed `update_url` first. Only with an exact match
and user approval run `hermes -p PROFILE plugins trust-update-url brainbro`
and check again. Stop on errors, local edits, an unexpected source or a
`latest` SHA different from `REVIEWED_SHA`. If already current, skip the update.

Review the release with the user. After approval, run
`hermes -p PROFILE plugins update brainbro`. Repeat the SHA and feed checks
above. Keep Agent and Desktop revisions aligned; update a separate Desktop
installation on its host only when requested. Preserve existing settings
and verify the running agent in step 4.

### Pinned installs

`git pinned@…` means Hermes skips update checks for this plugin. For an
explicit pin or rollback, verify the requested release's own tag, feed and
compatibility. Use `hermes -p PROFILE plugins install ragnarok22/hermes-brainbro --ref REVIEWED_SHA --no-enable`
for a new pin. To move an existing pin, use `--force --ref REVIEWED_SHA`
after approval. Verify the checkout's full SHA directly; enable new installs
and validate the running agent as below.

### Switch from a pin to tracked updates

Hermes 1.0.0 retains the pin on a forced reinstall without `--ref`. Only
migrate with explicit permission to remove and reinstall. Never edit Hermes'
install metadata by hand.

1. Complete step 1, save local plugin files and record the old SHA, provider
   and memory flags. Verify the new release and plan the reinstall first.
2. Pause writes. If BrainBro is primary, [restore native memory](#7-acceptance-and-rollback)
   before removal. Stop the target gateway during the switch.
3. Run `hermes -p PROFILE plugins remove brainbro`. This removes the plugin
   directory and can reset `memory.provider`. Preserve `brainbro-memory/`,
   `.env` and the native files.
4. Follow [New tracked install](#new-tracked-install). Recheck the provider,
   credentials and permissions, restart the gateway and validate in a fresh
   session. Restore primary mode only after verification. If migration fails,
   keep native memory available and offer to reinstall the saved revision.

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
