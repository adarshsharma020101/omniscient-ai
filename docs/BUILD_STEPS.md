# Build steps and progress summary

## Baseline
Greenfield. The folder held only `omniscient-ai-final-master-build-prompt.md` (D-001), so there was no repo to audit and no Clerk/Coral/Postgres code to remove.

## Status

| Milestone | Status | Evidence |
| --- | --- | --- |
| M0 repo, constitution, Makefile + `dev.ps1` | ✅ | `kernel/constitution.py`, `test_constitution_and_db.py` |
| M1 SQLite engine, writer, queue, FTS5 | ✅ | `db/`, concurrency/rollback/lease tests |
| M2 Argon2id + JWT auth, CSRF, RBAC | ✅ | `tests/test_auth.py` |
| M3 bitemporal memory, `memory_sql`, quarantine, receipt v1 | ✅ | `tests/test_memory_and_receipts.py` |
| M4 cognition: analysis, System One, swarm, Dispute Twin, counterfactuals | ✅ | `manthan_agent/`, `tests/test_cognition.py` |
| M5 channels: command service, Telegram, Slack, Notion | ✅ code + fake-transport tests; ⚠ never run live | `manthan_api/channels/`, `tests/test_evolution_channels.py` |
| M6 jury, intents, approvals, actor, PayPal client, receipt v2 | ✅ (fixture mode); ⚠ live PayPal untested | `judge/`, `act/`, `workers/`, `tests/test_governance.py` |
| M7 Mirror: calibration, earned autonomy | ✅ | `mirror/`, governance tests |
| M8 Foundry, sleep cycle, kill switches, model registry | ✅ | `foundry/`, `evolve/`, evolution tests |
| M9 training pipeline | ✅ code + tests; ⚠ no training run | `training/`, `tests/test_training.py` |
| M10 hardening | ◐ red-team, replay, tamper, tenant, RBAC and kill-switch tests; no Playwright | `docs/RELEASE_CHECKLIST.md` |

## Verification at the end
96 backend tests passing, `ruff` clean, `tsc` + `vite build` clean, `omni replay` and `omni redteam` exit 0, and a manual browser run of the full flow (Aperture $560 → jury → approve → fixture actor → v2 receipt verified; Mirror; Evolution cycle). A browser run found one real bug (AUROC NaN → HTTP 500); it is fixed and has a regression test.

## GitHub
Pushed to `adarshsharma020101/omniscient-ai` (public) from the owner's own signed-in terminal. No credentials were typed by the assistant.

## If you continue
1. Run the live paths in sandboxes: PayPal sandbox refund, a Telegram bot, a Slack app, a Notion database.
2. Serve a small GGUF with `llama-server`, run with `OMNI_PROFILE=codespaces`, measure p95.
3. Collect real outcomes, then run `training/`.
4. Add Playwright for the Courtroom flow and wire Slack interactive payloads.
