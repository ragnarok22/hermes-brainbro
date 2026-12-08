# Hermes BrainBro

Native [Hermes Agent](https://github.com/NousResearch/hermes-agent) memory provider backed by [BrainBro](https://brainbro.app/). Requires Hermes 0.23.6+ and the collection-scoped BrainBro MCP contract v1 ([backend PR](https://github.com/ragnarok22/brainbro/pull/1)). **Candidate only: do not install against the old backend or production personal tokens.**

## Setup

1. Create a disposable dedicated collection on a compatible BrainBro instance. The server administrator issues a restricted credential with `python manage.py issue_memory_token USERNAME COLLECTION_UUID`. Only add `--write` for a dedicated write-test collection. Normal personal tokens cannot be used.
2. Install the reviewed full commit SHA in an isolated Hermes profile. Replace RELEASE_SHA with the actual reviewed revision:

```sh
hermes -p brainbro-test plugins install ragnarok22/hermes-brainbro --ref RELEASE_SHA
hermes -p brainbro-test plugins enable brainbro
```

3. Put the values from [.env.example](.env.example) into that profile's own private `.env` (mode 0600). Never enter credentials into agent chat. If using the wizard, run `hermes -p brainbro-test memory setup` and select brainbro. Confirm the profile config contains:

```yaml
memory:
  provider: brainbro
```

Start a new session in the profile. Ask Hermes to use `brainbro_status` to verify scoped credentials, collection, latency and pending writes. `hermes memory status` validates discovery/configuration but is not a remote connectivity test. Start in recall-only mode and only enable read-write after checking isolation. This is a memory provider, not a whole-conversation export service.

## Behavior

- `brainbro_search`: bounded collection-filtered search. Archived notes are excluded on the server.
- `brainbro_status`: read-only diagnostic, no secrets or note bodies.
- `brainbro_remember`, `brainbro_forget`: primary-agent, read-write operations. An accepted local queue entry is not a successful remote write. Forget archives an exact generated fact; it does not delete history.
- Native add/replace/remove operations are queued; the provider replays one pending mutation after each completed primary turn. A lost response is safe to retry with the same operation ID. The queue lives in `brainbro-memory/` under the profile home and is separated by endpoint and collection. In recall-only, native remove/replace still suppress old exact generated notes locally, without remote mutation.
- If a permanent conflict stalls the FIFO, inspect the server and pending count; do not delete the state database to clear an error. It contains pending text and tombstones. A user may explicitly re-add a fact in read-write mode; the tombstone clears only after acknowledged remote mutation, never before a later queued remove.
- Each profile must explicitly own its URL, collection and token. Shared, interpolated or ambient credentials are refused. Use distinct collections for agents with different data access. No automatic publication or full transcript upload.

## Upgrade / rollback

Use a reviewed immutable SHA with `hermes -p brainbro-test plugins install ragnarok22/hermes-brainbro --force --ref RELEASE_SHA`. The release workflow publishes an immutable version and update metadata only after CI. Before rollback, turn off the external provider (restore the previous memory.provider value, or builtin) and retain the private state and backup. Revoking the scoped token prevents further remote use; do not delete an outbox containing unacknowledged operations.

## Development

```sh
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run ty check
uv run pytest --cov=brainbro_memory --cov-report=term-missing
uv build
```

CI validates the pinned Hermes runtime, provider discovery, profile isolation, release feed and the companion backend's scoped contract using disposable PostgreSQL and loopback HTTP. The private-state queue uses POSIX file locking (Linux/macOS). Deployment acceptance still requires a disposable profile and compatible backend. See [SECURITY.md](SECURITY.md) and [CHANGELOG.md](CHANGELOG.md).
