# 0.5.0 — experimental preview
- Optional bounded approximate lexical search: exact FTS5 candidates, partial OR candidates and recent character-trigram matching. Default exact mode unchanged. No model or network dependency.
- Available in web UI, REST and MCP search_memory. Project isolation and pagination retained. Not semantic embeddings.
- Precomputed per-field trigram postings, deep partial FTS fallback and a synthetic bilingual ranking/latency benchmark with deterministic quality checks in CI. Timing is diagnostic, not a Pi acceptance gate.

- Optional vector index foundation: model fingerprint, project-local derived vectors, bounded batch/scan, finite normalized float32, deletion cascade and explicit rebuild. Tests use synthetic provider only; no model inference or public API enabled.

- Optional local MiniLM provider with pinned official ARM64 INT8 ONNX and tokenizer checksums, CPU-only inference, 128-token truncation and mean pooling. Separate real-model native ARM64 CI; ARM64 runtime dependencies installed in a separate build-time environment. No automatic download or production search exposure.

- Explicit Linux local CLI for status, bounded indexing, rank fusion and clearing derived vectors. Per-data-directory model-operation lock; no resident model, automatic download or server API yet. Provisional cosine cutoff; native ARM64 acceptance also checks combined ranking.

- Experimental standalone admin REST bridge for semantic status, single-batch indexing and retrieval. Explicit model directory, isolated on-demand worker, one active operation, 60-second timeout, query on stdin and sanitized failures. HA Ingress and managed MCP are separately opt-in.

- Opt-in read-only `search_semantic` MCP tool for local stdio and loopback HTTP; scoped before worker launch, bounded result previews, sanitized worker failures, no index-management tool. Managed HA HTTPS is separately opt-in. Real ARM64 acceptance also exercises the MCP worker path.

- Optional semantic browser panel: explicit status, single-batch indexing and meaning search, index coverage, bounded read-only previews, Russian/English labels, sanitized text rendering and project-switch reset. Hidden by default when semantic REST is disabled. Browser tests use mocked model responses.

- HA ARM64 opt-in semantic REST/UI integration: build-time isolated Python environment, manually provisioned pinned model files in app config, disabled by default, 768 MiB available-memory preflight and configuration status. Native offline image smoke added; HA HTTPS MCP requires a separate option. No hard RAM cap.

- Explicit `semantic_mcp_enabled` opt-in for managed HA HTTPS MCP, sharing the REST worker and memory preflight; existing scoped and revoked credentials remain enforced. Fixed offline Ingress smoke to require direct-access rejection (403), not public health access. TLS tests exercise opt-in, read-only scope and low-memory errors; offline image test adds actual MCP tool dispatch.

- One-time agent token display is invalidated on project switch, navigation, logout and pagehide, including late create responses. Legacy credential and semantic MCP availability labeled in UI. Physical Pi acceptance remains pending.

# 0.4.3 — preview
- Optional additional named MCP agents with distinct tokens, explicit project allowlists and independent append permission. Legacy token behavior unchanged.
- HTTP sessions bound to the authenticated agent; cross-agent session access/deletion rejected. Token digests held in listener memory; no token returned by status.
- HA option mcp_agents (JSON); static changes require app restart. Admin REST API for additional managed credentials: generated random secret shown once, digest in SQLite, live revoke and session invalidation. Localized Ingress agent editor with one-time token display, explicit project selection by ID, default read-only, confirmation before revoke and no browser persistence. Bounded admin-only MCP activity view for authenticated tool calls, including errors and rejected sessions; no arguments or secrets. Latest 100 displayed, retain up to 1000 and prune after 30 days on startup/read/write. Best-effort recording with visible failure warning.

- Regression checks for authorization recheck after revocation, restart persistence, admin-token separation and best-effort activity failure.

# 0.4.2 — preview
- Create a project, optional GitHub binding and opt-in polling schedule atomically in one form. No immediate API request, no overwrite of existing projects and no automatic MCP grant.
- Browser, storage and HTTP regression tests cover setup, input validation, duplicate conflict and authorization.

# 0.4.1 — preview
- Download repository-specific AGENTS.md from Integrations for the selected project, with explicit project scope, historical-data warnings and permission-aware writes. No credentials, automatic installation or configuration changes.

# 0.4.0 — preview
- Local stdio MCP adapter with legacy initialize handshake, six read tools and optional append-only reported memory.
- Optional project allowlist, bounded input/results and subprocess wire tests.
- Opt-in standalone Streamable HTTP MCP (legacy 2025 revisions), loopback-only, separate bearer token, explicit project allowlist, bounded expiring sessions.
- Managed HA HTTPS MCP: explicit opt-in, unmapped port by default, TLS certificate from dedicated app configuration folder, fail-closed configuration, authenticated status endpoint.
- Independent MCP Python SDK 1.26.0 interoperability gate (CI-only dependency): stdio, HTTP and managed HTTPS; client setup guide.
- Bound context output by serialized byte budget, including Unicode.
- Authenticated Windows Codex setup download, endpoint prefilled but no token; local HTTPS/MCP probe and native Codex CLI registration.
- Windows Codex read/write and fresh-session recovery reported in physical acceptance; OAuth, modern 2026 protocol and Claude Code acceptance remain pending.

# 0.3.0 — preview
- Public GitHub repository binding and manual read-only sync, five recent objects per endpoint.
- Commits, PR head metadata and workflow run attempt/conclusion imported as historical evidence, not acceptance.
- Deterministic deduplication and transactional journal/FTS writes; changed observations retained.
- Opt-in automatic polling, persisted interval and shared five-minute gate; one-hour pause after HTTP 403/429; latest 20 attempts per project.
- Optional fine-grained GitHub PAT via HA app options or standalone environment; private repository read support (live acceptance pending). Logical backup deliberately excludes scheduling, attempt history and cooldown; restored bindings require explicit re-enabling.
- Logical backup v2 preserves repository bindings and imported evidence; legacy v1 remains accepted.

# 0.2.3 — preview
- Home Assistant store icon and logo with PNG integrity/dimension tests.
- Consistent all-project logical JSON backup with SHA-256 integrity check and 4 MiB size bound.
- Transactional restore to empty databases only; preserves IDs, timestamps and provenance; rebuilds FTS.
- Authenticated export/import in Settings, no overwrite or database deletion endpoint.
- Backup tests for roundtrip, checksum, bounds, isolation and refusal to overwrite.

# 0.2.2 — preview
- Responsive workspace with Memory, Projects, Integrations and Settings tabs.
- Russian/English labels and system/light/dark appearance preferences.
- Detect deployment mode from health endpoint; hide standalone authentication in Ingress.
- Experimental store classification; no database schema changes.
- Integration tabs are roadmap information only.
- Browser CI exercises standalone API and simulated Ingress routing; serialized workspace actions and draft reset on logout.

# 0.2.1 — preview
- Bound HTTP concurrency to eight workers and reduce page size to 20.
- Bound Markdown context and validate request framing.
- Handle SIGTERM and SIGINT to stop accepting new requests.
- Add image runtime smoke tests for both architectures (CI required).

# 0.2.0 — preview
- Generic projects; no preloaded personal data.
- Persistent SQLite, FTS5, append/delete journal, context export, REST API and web UI.
- HA Ingress packaging and independent Docker/native mode.
- No MCP, CI sync or physical-device acceptance yet.
