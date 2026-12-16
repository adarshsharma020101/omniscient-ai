# How I'm thinking about this

## The shape of the problem

The spec describes eleven milestones of a system whose value is **trust**: a refund/chargeback assistant that can prove why it did something. So I built in the order that makes later trust claims *true*, not decorative:

1. **Storage and identity first.** Tenancy, audit hashing and time semantics are very hard to retrofit. If `org_id` or the audit chain is bolted on later, every earlier table is suspect.
2. **Memory with two clocks before any AI.** The agent's whole claim is "here is what was known, and when". If the memory layer can't answer that deterministically, no model sitting on top can be trusted.
3. **Receipts before cognition.** A receipt that verifies offline forces the data model (snapshots, hashes, audit events) to be right early.

That is why M0–M3 contains no LLM at all. Everything in it is deterministic and testable.

## Threat model I designed against

| Threat | Defence | Test |
| --- | --- | --- |
| Stolen/forged JWT | HS256 with server secret, `typ` claim, session row checked on every call | `test_expired_and_forged_tokens_rejected`, `test_refresh_token_cannot_be_used_as_access` |
| Stolen refresh token | Rotation + reuse detection kills the session | `test_refresh_rotation_and_reuse_detection` |
| CSRF on cookie auth | Double-submit header | `test_bearer_works_without_csrf_but_cookie_mutation_needs_csrf` |
| Password guessing / user enumeration | Lockout, identical errors, dummy hash | `test_lockout…`, `test_bad_password_and_unknown_user_same_error` |
| Cross-tenant reads | `org_id` in every query; guard injects it; second tenant in tests | `test_register_creates_isolated_tenant`, `test_memory_sql_tenant_isolation` |
| SQL injection through the agent's SQL tool | AST allow-list + subquery wrapping + read-only authorizer + timeout | 13 parametrised rejection tests |
| Prompt injection in customer text | Quarantine, never indexed, shown only as a quote | `test_injection_quarantined_and_excluded_everywhere` |
| Quiet data tampering | Hash-chained audit log, content-addressed snapshots and blobs, offline receipt verifier | `test_audit_chain_detects_tamper`, `test_receipt_verifies_and_every_tamper_is_caught` |
| Card data at rest | Luhn-checked PAN redaction before hashing | `test_pan_redacted_in_snapshot…` |

## Where I deliberately did *not* cut corners

- The `memory_sql` guard. A regex "no DROP" check is the classic mistake. Here the query is parsed, every table reference is rewritten, and SQLite itself denies anything else.
- Argon2 parameters follow the spec exactly (t=3, m=64 MiB, p=4) even though it makes tests slower.
- The Two-Clocks scenario is verified through the real ingest path, not by hand-inserting rows.

## Where I was pragmatic (and said so)

- Hashing embedder instead of bge-small by default (D-007).
- Regex injection detector (D-019).
- Only one real receipt tier (D-021).
- The UI has four pages, not ten. It covers login, cases list, the time-machine sliders over `memory_sql`, receipts with the tamper demo, and settings. The Courtroom, Counterfactual Lab, etc. need M4 cognition to be meaningful; building empty shells would be the "stubs" the spec forbids.

## GitHub

The `gh` CLI on this machine is signed in as a different account from the one the owner wants. I cannot and should not type a password for them. I started `gh auth login --web` so they can approve in their browser. The terminal tab closed before a second account appeared in `gh auth status`, so **no push has happened**; see docs/BUILD_STEPS.md for the exact state. I won't push to the old account without being told to.

## Round 2 (M4–M10)

* **Making the demo real without a model.** A fixture brain whose rules are simple enough to audit means every number on screen (the $560, the EV table, the jury) comes from code a reviewer can read. The llama.cpp backend is the upgrade path, not the demo path.
* **Two Clocks drives the story.** The same case yields `request_evidence` (Day 5), still `request_evidence` (known Day 8: policy v2 known, evidence not yet), and `partial_credit $560` (Day 10). A test pins each.
* **Where I deliberately did not trust myself.** T3 re-executes everything instead of trusting the brief; a test corrupts a snapshot and expects T3 to veto. The actor re-checks the verdict hashes; a test edits a stored verdict and expects a refusal.
* **A bug the browser found, not the tests.** `/api/mirror` returned HTTP 500 after one approval because AUROC was NaN with a single class. The unit tests used mixed outcomes. Fixed, regression test added, noted in D-039.
* **Two of my own test edits were wrong** (a splice that duplicated 130 lines of a test file; a calibration fixture that was not calibrated). Ruff's redefinition warning caught the first. I mention it because the green count is only meaningful if the tests assert what they claim.
* **What I cannot claim.** No live PayPal, Telegram, Slack or Notion call has been made; no model was trained; llama.cpp was only exercised through a mock; the UI was checked by hand, not by Playwright.
