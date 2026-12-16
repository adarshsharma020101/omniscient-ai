# Changelog

## 0.3.0 — M0–M3
- Constitution C1–C10 frozen in code; `assert_mutable` gate.
- SQLite WAL engine, single-writer thread, CAS blobs, migrations, hash-chained audit, job queue, FTS5 + embeddings.
- Argon2id + JWT auth with rotation/reuse detection, CSRF, RBAC, lockout; five seeded demo users.
- Bitemporal World memory, guarded `memory_sql`, PAN redaction, injection quarantine.
- Offline-verifiable decision receipts and `omni receipt verify`.
- React UI: login, cases, memory & time machine, receipt vault, settings.
- `Makefile` and `scripts/dev.ps1`.
