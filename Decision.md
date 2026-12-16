# Decision Log

Every non-obvious choice, with the reason. IDs are stable; later milestones append.

## From the product owner (conversation)

| ID | Decision | Why |
| --- | --- | --- |
| D-001 | **Build from scratch** (no existing Manthan repo available), keeping the package names `manthan_api`, `manthan_agent`, `manthan-ui`. | The folder only held the spec. Names are kept so the work can later merge with a real Manthan lineage. |
| D-002 | **Scope of this round = M0–M3** (repo/constitution, SQLite engine, auth, bitemporal memory + receipts), with backend and frontend working together at the authentication level. | Eleven milestones are several sessions of work; a working vertical slice beats eleven shallow ones. |
| D-003 | **Integrations run on labelled fixtures** (PayPal, Slack, Notion, Telegram). `world_connection.mode = 'fixture'`. | No keys available yet. Live clients arrive in M5/M6 behind the same ingest path. |
| D-004 | **Frontend = React + Vite + TypeScript**, plain CSS. | Matches the :5173 convention in the spec; no CSS framework keeps the dependency surface small. |
| D-005 | **Support both Linux/Codespaces (`Makefile`) and Windows (`scripts/dev.ps1`)**. | The owner's machine is Windows 11 without `make`; Codespaces is the spec's target. |
| D-006 | **Push to GitHub under a different account than the one currently signed in to `gh`**, signed in by the owner in the browser (never by pasting credentials). | See Thinking.md "GitHub". Status recorded in docs/BUILD_STEPS.md. |

## Engineering decisions

| ID | Decision | Why / trade-off |
| --- | --- | --- |
| D-007 | **Embeddings: `fastembed` is an optional extra; default is a deterministic 384-d feature-hashing embedder.** | Spec asks for bge-small via fastembed, but a ~130 MB model download breaks "zero download demo". Same dimension and storage format, so switching is a pip install. Hashing gives lexical-ish similarity only; this is stated in KNOWN_LIMITATIONS. |
| D-008 | **`world_snapshot` primary key is `(org_id, sha256)`**, not `sha256` alone. | The spec says `sha256 PRIMARY KEY`, but identical payloads in two tenants would collide and leak existence across orgs. Tenant isolation wins. |
| D-009 | **`world_v_*` views expose full history; time cutoffs are injected by the `memory_sql` guard.** | The spec asks for "current-state views" and also for `valid_at`/`known_at` injection. A view that already filtered to "now" would make time travel impossible, so the guard owns time. |
| D-010 | **Time-travel rule**: row visible iff `valid_from <= V < valid_to` and `tx_from <= K < tx_to`. Updating a fact closes the old row (`tx_to = K`) and re-inserts it capped at `valid_to = new valid_from`. | Gives the "Two Clocks" behaviour: at `known_at` before the ingest the old policy is shown; after it, the new one, with correct valid-time boundaries. |
| D-011 | **`memory_sql` rewrites each allowed relation into a filtered subquery** instead of appending `WHERE` text. | Appending to a user query is bypassable (OR, subqueries, CTEs). Wrapping every table reference in the AST means no reference can escape the filters. Defence in depth: read-only connection, deny-by-default SQLite authorizer limited to known tables, progress-handler timeout, outer `LIMIT 200`. |
| D-012 | **Single writer = one thread + queue**, each job in `BEGIN IMMEDIATE`. Reads open per-call `mode=ro` connections. | Matches the spec; removes `SQLITE_BUSY` between writers. Argon2 hashing is done *outside* the writer so slow hashes never block writes. |
| D-013 | **Audit log: one hash chain per org** (`seq` autoincrement added to the spec's columns). | A global chain would let one tenant's activity change another tenant's hashes. `seq` gives a stable order. |
| D-014 | **JWT claims carry a `typ` (`access`/`refresh`)**; the server re-reads the role from `memberships` and checks the session row on every request. | Stops a refresh token being replayed as an access token; demotions and logouts take effect immediately, not after the 30-minute token expiry. |
| D-015 | **Refresh rotation with reuse detection**: presenting an already-rotated refresh token revokes the whole session. | Standard theft signal. Covered by a test. |
| D-016 | **CSRF is double-submit and applies only to cookie-authenticated requests**; Bearer-token requests skip it. | Bearer tokens are not sent automatically by browsers, so they are not CSRF-able. |
| D-017 | **Login lockout**: 5 failures per email in 15 minutes → HTTP 429; unknown emails verify against a dummy Argon2 hash. | Brute-force protection and no user-enumeration by timing or message. |
| D-018 | **Registration creates a new organization with the registrant as `admin`.** | Gives a real second tenant (used by isolation tests) without an invite system. Can be disabled with `OMNI_ALLOW_REGISTRATION=false`. |
| D-019 | **Injection write guard is regex-based and applies to trust tier ≥ 2 only.** Flagged snapshots are stored (for review) with `instruction_like = 1`, never become entity facts, never enter FTS/embeddings. | Tier 0/1 fields (PayPal, Notion DB) are structured data; scanning them as prose would cause false positives. Regexes are a first line, not a guarantee; the real defence is C3 (text is never an instruction). |
| D-020 | **PAN redaction runs before hashing** and uses a Luhn check. | Card numbers must never be stored, even in a snapshot; Luhn keeps order numbers from being redacted by mistake. |
| D-021 | **Receipt covers only the T0 deterministic verdict in M3**; T1–T3 are listed as `pending_tiers`. | Honest scope. Faking T1–T3 would violate the "no stubs" rule; they arrive with M6. |
| D-022 | **Receipts are stored as content-addressed blobs** and referenced from `decision_receipt`. | Matches spec 3.1 (CAS for receipts) and makes silent edits detectable (`BlobStore.get` re-hashes). |
| D-023 | **Python target is 3.12+** (tested on 3.14 locally). | Spec says 3.12 for Codespaces; code uses nothing newer than 3.12. |
| D-024 | **UI talks to the API through the Vite proxy** (`/api`). | One origin means HttpOnly + SameSite=Lax cookies and CSRF work with no CORS tricks. |
