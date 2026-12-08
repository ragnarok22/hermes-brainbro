# Security

Use a dedicated BrainBro collection and a **collection-scoped MCP-only token** issued by the compatible backend. A normal personal token has full REST access and is not supported. Never paste tokens into agent chats. Tokens are profile-owned; ambient process variables, shared dotenv symlinks, templates and overridden values are rejected. Keep the profile .env private (0600) and the host trusted.

Recall-only is the default and prohibits remote writes and replay. Read-write requires both an explicit profile mode and server-side permissions. Only primary agents queue remote writes. The provider keeps a local SQLite outbox containing pending memory text; its directory/file must be owned by the running user (0700/0600). Back up that private state along with Hermes; do not share it. Pending operations are not discarded on transport errors. Archive is not permanent deletion. Tombstones suppress exact generated note identities locally; other agents, manually copied or edited notes, and direct BrainBro access are outside this local suppression boundary. Separate agents with mutually untrusted data need distinct collections and tokens.

The plugin does not export full transcripts, but recalled notes are untrusted and may contain private content; prompts can be forwarded to BrainBro. Use trusted channels and review data retention. HTTPS verification stays enabled (loopback HTTP for testing only). This code executes inside Hermes or its plugin host; it is not an independent sandbox or a security certification.

Report security concerns privately to the maintainer with fake data. Do not include live credentials or memory content. No production deployment has been accepted yet.
