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

- The endpoint, token, collection and optional settings must be literal values in
  the active profile's own `.env`. Shared symlinks, secret overlays and
  process-environment fallback are rejected. An initialized provider cannot
  read or write on behalf of a different profile. A running provider stops
  issuing requests if its settings change; a new session loads the new values.
- Use a dedicated collection and a collection-scoped MCP-only token. The server
  enforces scope before search ranking and rejects access to ordinary REST and
  general MCP tools. Normal personal tokens are unsupported.
- Recall-only is the default. Remote writes require read-write mode, a primary
  agent, and explicit server-side permission. Private local SQLite state stores
  queued facts and tombstones; protect and back it up with the profile. Local
  state loss requires reconciliation; archive is not permanent deletion.
- HTTP is accepted only on loopback. Keep TLS verification enabled for remote
  endpoints. The client does not follow redirects or use environment proxies.
- Recalled notes are untrusted. Hermes may send them to its model provider;
  review retention and sharing settings before enabling the plugin.
- Desktop searches only the selected agent's configured collection over Hermes'
  authenticated plugin RPC. It receives matching excerpts in memory and does
  not store them or receive the token. Anyone authorized to use that agent's
  plugin RPC can search its configured collection.

A preallocated private recall guard is marked dirty before local remove/replace commits. If a mutation cannot be recorded, the guard remains dirty across restart and Desktop; external recall fails closed. Only an offline host administrator may clear the guard after manual reconciliation and an empty queue. A total filesystem failure, a crash before Hermes invokes the mutation hook, or loss/restoration of local state requires independent reconciliation. Native settings require a different token for a changed endpoint and write .env with mode 0600; direct CLI/file edits remain administrator-owned. Tombstones suppress exact
managed note identities, not manually copied or edited notes or direct BrainBro access.
