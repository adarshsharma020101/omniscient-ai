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
| §8 CaseFrame, analysis, claims with citations (C4) | `manthan_agent/analysis.py` | `test_aperture_canonical_regression`, `test_time_machine_two_clocks_changes_the_brief` |
| §8 System One (fixture + llama.cpp logprobs) | `manthan_agent/system_one.py` | `test_llamacpp_backend_extracts_probabilities_from_logprobs`, fallback test |
| §8 Counterfactual branches, Dispute Twin EV | `analysis.py`, `api/routes_ext.py` | `test_counterfactual_delivery_proof_flips_eligibility_and_raises_ev` |
| §9.1 Jury T0–T3 with hard vetoes | `judge/t0.py`, `judge/jury.py` | `test_t0_rules`, `test_t3_rejects_when_a_cited_snapshot_is_corrupted` |
| §9.2 Risk classes and approvals | `act/rules.py`, `act/intents.py` | `test_class_c_needs_two_distinct_humans_lead_and_admin` |
| §9.3 Receipt v2 offline verify | `act/receipt.py` | `test_v2_receipt_tampering_is_detected` |
| C1 Actor isolation and re-verification | `act/actor.py`, `workers/actor.py`, `connect/native/paypal.py` | `test_actor_refuses_altered_verdict…`, `test_paypal_live_refund_request_shape…` |
| C2 Manifest-declared writes | `connect/manifest.py` | `test_manifest_blocks_undeclared_writes` |
| C5/C6 mutable surface, gated variants | `evolve/sleep.py` | `test_cycle_gate_promote_rollback_and_freeze`, `test_failed_gate_variant_cannot_be_promoted` |
| C8 earned autonomy | `mirror/mirror.py` | `test_autonomy_ladder_is_deterministic`, `test_agent_cannot_set_its_own_autonomy` |
| C10 kill switches | `kernel/killswitch.py` | `test_kill_switch_disable_connection_stops_actor`, freeze tests |
| §10 Tool Foundry | `foundry/foundry.py` | `test_foundry_mines_runs_goes_stale…` |
| §7.4 Channels parity and linking | `channels/` | `test_link_flow_rbac_and_single_use_code`, `test_channel_answers_match_web…` |
| §11 Training gates | `training/eval/report.py`, `training/register/register.py` | `tests/test_training.py` |
| Red-team (C6) | `benchmark/redteam.json`, `connect/guard.py` | `test_redteam_catches_all_attacks_without_false_positives` |
