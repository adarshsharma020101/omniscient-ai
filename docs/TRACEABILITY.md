# Traceability: spec requirement → code → test

| Spec | Code | Test |
| --- | --- | --- |
| §2 Constitution frozen, C5 mutable surface | `kernel/constitution.py` | `test_constitution_frozen_and_complete` |
| §3.1 pragmas, single writer, ro connections | `db/core.py` | `test_pragmas_and_read_only`, `test_writer_rolls_back_on_error`, `test_concurrent_writers_serialize` |
| §3.1 CAS blobs | `db/core.py::BlobStore` | `test_blob_store_is_content_addressed…` |
| §3.2 tenant isolation | `org_id` everywhere, guard injection | `test_register_creates_isolated_tenant`, `test_memory_sql_tenant_isolation` |
| §3.3 FTS5 + exact cosine | `memory/search.py`, `memory/embeddings.py` | `test_injection_quarantined_and_excluded_everywhere` |
| §3.4 job queue | `db/queue.py` | `test_job_queue_claim_complete_and_lease_recovery` |
| §3.5 `memory_sql` | `memory/memory_sql.py` | rejection matrix, CTE/limit, timeout, Two Clocks tests |
| §4 Argon2id, JWT, sessions, CSRF, RBAC | `auth/core.py`, `api/app.py` | `tests/test_auth.py` |
| §4.2 seeded users | `demo/seed_users.py` | `test_rbac_enforced` (5 users) |
| §6 schema | `db/migrations/001_init.sql` | all |
| §7 ingest path (redact → hash → guard → upsert → index) | `connect/ingest.py`, `connect/guard.py` | `test_pan_redacted…`, quarantine test |
| §9.3 receipts + offline verify | `act/receipt.py`, `cli.py` | `test_receipt_verifies_and_every_tamper_is_caught` |
| C9 audit chain | `db/audit.py` | `test_audit_chain_detects_tamper` |
