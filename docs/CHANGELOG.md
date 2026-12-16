# Changelog

## 0.3.0 — M0–M3
- Constitution C1–C10 frozen in code; `assert_mutable` gate.
- SQLite WAL engine, single-writer thread, CAS blobs, migrations, hash-chained audit, job queue, FTS5 + embeddings.
- Argon2id + JWT auth with rotation/reuse detection, CSRF, RBAC, lockout; five seeded demo users.
- Bitemporal World memory, guarded `memory_sql`, PAN redaction, injection quarantine.
- Offline-verifiable decision receipts and `omni receipt verify`.
- React UI: login, cases, memory & time machine, receipt vault, settings.
- `Makefile` and `scripts/dev.ps1`.

## 1.0.0 — M4–M10
- Cognition: cited analysis, doubts, swarm, Dispute Twin, counterfactual branches, Time Machine on cases.
- Governance: four-tier jury, risk-class approvals, isolated actor, PayPal client (fixture/live), receipt v2.
- Learning: Mirror calibration and earned autonomy, Tool Foundry, sleep cycle with gates, kill switches, model registry.
- Channels: shared command service, Telegram, Slack, Notion; chat simulator in Settings.
- UI: Case Courtroom, Mirror, Evolution & Tools, channel linking.
- Training pipeline (export, scrub, split, gates, register) and Colab template.
- Fix: AUROC returned NaN with a single outcome class and broke `/api/mirror`.
