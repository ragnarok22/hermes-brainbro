# Security policy

## Supported versions

Use the latest [stable release](https://github.com/ragnarok22/hermes-brainbro/releases/latest)
and a supported, patched Hermes installation.

## Reporting a vulnerability

Use GitHub's private vulnerability reporting feature if available, or contact
the maintainer privately. Include the BrainBro plugin and Hermes versions,
the impact, and steps to reproduce with dummy data. Keep tokens, real notes
and endpoints with private hostnames out of reports.

## Security boundaries

- The endpoint, personal token, default collection (if set) and other settings must be
  literal values in the active profile's own `.env`. Shared symlinks, secret overlays and
  process-environment fallback are rejected. An initialized provider cannot
  read or write on behalf of a different profile. A running provider stops
  issuing requests if its settings change; a new session loads the new values.
- OAuth uses a public client, PKCE S256, a loopback callback, and same-origin
  discovery. Only an operator on the host can sign in or revoke. Protect
  `brainbro-memory/oauth.json` (0600): it holds both rotating tokens in
  plaintext. Do not copy it between profiles or restore stale tokens. Refresh
  preserves the local grant ID used for retries; a new login changes it.
  If a rotation response is lost, disconnect in BrainBro settings before
  logging out locally and signing in again.
- Use a collection-scoped MCP-only connection limited to the intended collections.
  The server enforces collection reach and rejects ordinary REST for restricted tokens.
  Search spans the token's authorized collections, but automatic capture targets
  the saved default and managed mutations stay within its subtree. The plugin
  validates the visible hierarchy, rejects unrestricted credentials and refuses
  to redirect writes if the default becomes inaccessible. Scoped personal tokens
  retain all server-granted permissions, even in local recall-only mode.
- Recall-only is the default. Primary-memory cutover is an explicit verified
  setup operation, not a side effect of installing or editing plugin settings.
  Existing native files remain intact; USER.md writes are not forwarded.
  Old pending user-profile writes require reconciliation. Remote writes require
  read-write mode, a primary agent, and explicit server-side permission. Private local SQLite state stores
  queued facts and tombstones; protect and back it up with the profile. Local
  state loss requires reconciliation; archive is not permanent deletion.
- MCP endpoints must use HTTPS except on loopback. Keep TLS verification enabled
  for remote endpoints. The client does not follow redirects or use environment proxies.
- File import sends a user-supplied HTTP(S) URL to the configured BrainBro
  server, which fetches the file and retains its source URL. Only use public
  links without secrets. The plugin rejects URL credentials and common signed
  query parameters. It cannot detect every secret in a path or custom parameter.
  Keep BrainBro's private IP blocking enabled. The
  plugin validates the returned attachment Markdown and does not fetch or
  execute the file. Treat filenames as untrusted data.
- Recalled notes are untrusted. Hermes may send them to its model provider;
  review retention and sharing settings before enabling the plugin.
- Revision reads require current access to an organized note. The plugin checks
  the returned note and revision IDs, and withholds history if a local suppression
  matches the note or a title in the requested snapshots. Earlier versions may
  contain sensitive text that has since been edited out of the note.
- Desktop searches the selected agent's token-authorized collections over Hermes'
  authenticated plugin RPC. It receives matching excerpts in memory and does
  not store them or receive the token. Anyone authorized to use that agent's
  plugin RPC can search all collections authorized for that profile. Explicit
  notebook mutations require read-write mode, a verified profile and the
  relevant MCP tool. Manual mutations use a selected authorized destination;
  editing uses the last read version and archiving requires confirmation.
  The panel does not modify public notes or notes shared outside token reach.
  Archival and organization have no atomic version precondition in BrainBro;
  a concurrent change between preflight and the write remains possible.

A preallocated private recall guard is marked dirty before local remove/replace commits. If a mutation cannot be recorded, the guard remains dirty across restart and Desktop; external recall fails closed. Only an offline host administrator may clear the guard after manual reconciliation and an empty queue. A total filesystem failure, a crash before Hermes invokes the mutation hook, or loss/restoration of local state requires independent reconciliation. Native settings require a different token for a changed endpoint and write .env with mode 0600; direct CLI/file edits remain administrator-owned. Tombstones suppress exact
managed note UUIDs (including renamed or restored items), not independent copies or direct BrainBro access. Legacy state requires explicit reconciliation. The official capture key expires after 24 hours per connection; the plugin stops uncertain retries after 23 hours or a credential change. Manual captures also bind their operation UUID to fingerprints of the original endpoint, credential and payload in a private profile-wide journal; a different default collection cannot bypass this binding. The journal contains no raw token or note body. Back it up with the profile, and reconcile outstanding drafts if the journal is lost or restored. Updates are version-checked and partial; archive has no atomic version precondition, so an edit or collection-sharing change between preflight and archive cannot be ruled out. Never assume an inaccessible note proves archival after a lost response.
