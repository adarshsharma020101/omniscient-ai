# Build steps and progress summary

## Baseline
Greenfield. The folder held only `omniscient-ai-final-master-build-prompt.md` (D-001), so there was no repo to audit and no Clerk/Coral/Postgres code to remove; those are simply absent. Dependencies contain none of `asyncpg`, `pgvector`, `@clerk/*`, Coral.

## Status

| Milestone | Status | Evidence |
| --- | --- | --- |
| M0 repo, constitution, Codespaces, Makefile + `dev.ps1` | ✅ | `kernel/constitution.py`, `.devcontainer`, tests in `test_constitution_and_db.py` |
| M1 SQLite engine, writer, queue, FTS5/embeddings, `omni db` | ✅ | `db/`, `memory/search.py`; concurrency, rollback, lease-recovery, blob-corruption tests |
| M2 Argon2id + JWT auth, CSRF, RBAC, seeded users, login UI | ✅ | `auth/core.py`, `tests/test_auth.py` (11 tests), browser login verified |
| M3 bitemporal memory, `memory_sql`, quarantine, receipts | ✅ | `tests/test_memory_and_receipts.py` (Two Clocks, 13 rejection cases, tamper) |
| M4–M10 | ⏳ not started | see KNOWN_LIMITATIONS |

**Verification at the end of this round:** 41/41 backend tests passing; `omni db integrity` OK; frontend `tsc` + `vite build` clean; manual browser run: sign-in as admin, Two-Clocks sliders, quarantine view, receipt verify and tamper simulation all behaved as designed.

## GitHub push: state
Not pushed. `gh auth status` shows only the original account; the second-account browser sign-in was started but did not complete in this session. Next step: owner runs `gh auth login --hostname github.com --git-protocol https --web`, picks the new account, then `gh repo create <name> --private --source . --push`.

## Next up (M4)
`manthan_agent`: CaseFrame, `context_pack.assemble` (pure function over World/Experience/Self), System One with fixture backend, complexity router + Support/Challenge swarm, Counterfactual branches (`case_branch`), Dispute Twin EV, then Case Courtroom, Time Machine and Counterfactual Lab UI.
