# Changelog

## Unreleased

- Support BrainBro 1.4.0 file imports from public URLs through
  `brainbro_import_file` and the Desktop note editor. Keep BrainBro 1.3.0
  compatible for memory and notebook operations.
- Verify file imports and attachment retention against the pinned BrainBro
  1.4.0 backend with PostgreSQL.
- Give file imports a separate 30-second timeout, reject common signed links
  and expose the import tool only when the server and profile support it.
- Report the installed plugin version during MCP initialization.
- Show the first pending change, attempt history, retry window and reasons
  for blocked sync in the agent and Desktop. Preserve existing queues.
  Distinguish timeouts, rate limits and access errors without exposing server text.
- Update Ruff, ty, PyYAML, Biome, TypeScript, jsdom and Desktop test dependencies.

## [0.2.0] — 2026-12-10

- Support BrainBro as primary agent memory, keeping USER.md local and preserving
  hybrid mode. Add direct managed memory updates and a verified cutover utility.
- Add agent-led installation instructions, gateway reload checks and safe
  configuration diagnostics. Keep existing native files and pending state.

- Add a Desktop collection selector, subcollection creation and explicit note
  creation, version-aware editing, organization and confirmed archival.
- Keep manual notebook operations separate from automatic memory synchronization.

- Replace the mandatory collection setting with optional `BRAINBRO_DEFAULT_COLLECTION_ID`;
  discover and persist a stable default on first connection. This is a breaking
  configuration change; the previous variable is not read.
- Search all token-authorized collections while keeping automatic writes and
  managed mutations bound to the saved default collection and its subtree.

- Replace the experimental fork contract with the official BrainBro MCP API.
- Verify collection reach, filter scored recall, map managed memories to UUIDs,
  and preserve human edits with version-aware partial replacements.
- Persist mutation intents, bound uncertain capture retries to the official key
  lifetime and credential, and support explicit offline reconciliation.
- Preserve legacy state without automatically replaying old protocol writes.
- Test the official backend directly; count organized collection items in Desktop.

- Persist a shared recall guard across failed mutations, with offline administrator recovery.
- Require a new token when changing the configured endpoint.
- Inspect pending operation metadata and optionally browse, open and count collection-scoped notes from Desktop.

- Enforce collection-scoped MCP credentials and recall-only by default.
- Add durable FIFO synchronization with bounded batches, idempotent mutation retries,
  persistent sync errors and local tombstones.
- Add `brainbro_status` diagnostics for connectivity, authentication, collection access,
  latency and pending writes, with real BrainBro/PostgreSQL integration tests.

- Search the configured BrainBro collection from a read-only panel in Hermes Desktop.
- Install from Git with the Hermes CLI or Hermes Market, and check tracked Git
  installs against the stable release feed.
- Keep BrainBro settings in each profile's own `.env`; missing or shared
  credentials no longer fall back to the launch environment.

- Live acceptance (2026-12-10): primary-memory activation, natural memory
  writes, direct updates with a stable UUID, archival, local USER.md isolation,
  migration without duplicates and an empty synchronization queue were
  verified in the maintainer's Plugin Testers profile. Ten independent fresh
  sessions recovered distinct synthetic memories automatically without tool
  calls, including concurrent turns. An earlier recall omission was not
  reproduced and its cause remains undetermined.

## 0.1.0

- Added the BrainBro memory provider for Hermes: recall relevant notes before
  turns, mirror successful native memory changes, and search, save or archive
  notes explicitly.
- Limit recall and mutations to the configured collection and keep native
  Hermes memory available during BrainBro outages.
