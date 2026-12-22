# Changelog

## Unreleased

### Changed

- Recommend tracked Git installs so Hermes can check for stable releases.
  Explain how to review updates before applying them and how to migrate
  existing pinned installs.

## [0.4.0] — 2026-12-22

### Added

- Connect a profile to BrainBro 1.4.0+ with OAuth on the agent host. Sign in
  through a browser or over SSH, refresh automatically and revoke on logout.
  Existing personal tokens remain the default.
- Ask a primary agent to browse collections, create subcollections and notes,
  edit and organize notes, or archive a note with confirmation. Direct changes
  require read-write mode and the corresponding BrainBro permissions.
- Explore nested collections in Desktop with expandable branches, counts,
  breadcrumbs and a default collection indicator.
- Review note history with the agent or compare revisions in Desktop on
  BrainBro 1.4.0+. Restore revisions in BrainBro.
- Show attachment cards in drafts and saved notes, including filenames, file
  types and sizes when available. Open the parent note in BrainBro to view files.

### Fixed

- Distinguish permission-check timeouts from file download timeouts.
- Check blocked sync attempts before contacting BrainBro.
- Show sign-in instructions in Desktop when a profile's OAuth connection
  is missing or expired.
- Withhold note history when a previous title matches a local suppression.
- Preserve collapsed branches and prevent other note actions from discarding
  an open edit in Desktop.

### Changed

- Run the Hermes contract in CI against Hermes 1.0.0 only. The declared
  minimum remains 0.23.6.
- Verify the minimum Hermes version in the update feed against the plugin
  manifest using Hermes' bundled YAML parser.

## [0.3.0] — 2026-12-21

### Added

- Import files from public URLs with `brainbro_import_file` or the Desktop
  note editor. Imports require BrainBro 1.4.0+ and Capture permission.
  Memory and notebook operations remain compatible with BrainBro 1.3.0.
- Navigate between Desktop notebook sections using a collapsible sidebar.
- Inspect the first pending change, sync attempts, retry window and reasons
  for blocked sync in the agent and Desktop. Existing queues are preserved.

### Fixed

- Give file imports a separate 30-second timeout, configurable with
  `BRAINBRO_IMPORT_TIMEOUT`. Reject common signed URLs and hide the import
  tool when the server or profile does not support it.
- Distinguish timeouts, rate limits and access errors without exposing server text.
- Report the installed plugin version during MCP initialization.

### Changed

- Prefer verified stable releases in the agent installation instructions.
- Verify file imports and attachment retention against the pinned BrainBro
  1.4.0 backend with PostgreSQL.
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
