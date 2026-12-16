# Architecture (M0–M3 as built, with the planned M4+ layers marked)

```
 Browser (React/Vite :5173)  ──/api proxy──►  FastAPI (:8000)
 CLI `omni`  ───────────────────────────────►  same domain code
                                                  │
                     JWT cookie/Bearer ► RequestContext(org_id,user_id,role,session_id)
                                                  │
        ┌──────────────┬──────────────┬───────────┴───────┬──────────────┐
      auth/         memory/         connect/             act/           db/
   Argon2id+JWT   memory_sql      ingest + guard      receipts      Writer · Blobs
   sessions,RBAC  FTS5+embeds     (redact,quarantine) T0 + verify   migrations · audit · queue
        └──────────────┴──────────────┴───────────────────┴──────────────┘
                                   SQLite (WAL, FTS5)  +  content-addressed blobs
   (planned) M4 manthan_agent: CaseFrame → System One → loop/swarm   M6 judge T1–T3 + Actor + PayPal
             M5 Telegram/Slack/Notion channels                       M7–M8 mirror, tool foundry, sleep cycle
```

## Layout

| Path | Role |
| --- | --- |
| `manthan_api/kernel/constitution.py` | Frozen clauses C1–C10, `MUTABLE_SURFACE`, `assert_mutable` |
| `manthan_api/db/core.py` | Pragmas, ro/rw connections, single-writer thread, migrations, blob store |
| `manthan_api/db/audit.py` | Per-org hash-chained `audit_event` append and verify |
| `manthan_api/db/queue.py` | Job queue: atomic `UPDATE … RETURNING` claim, lease expiry recovery, dedupe |
| `manthan_api/db/migrations/001_init.sql` | Full schema (40 tables incl. FTS5) |
| `manthan_api/auth/core.py` | Argon2id, JWT issue/decode, sessions, rotation, login/register, roles→permissions |
| `manthan_api/connect/guard.py` | PAN redaction (Luhn) and injection detector |
| `manthan_api/connect/ingest.py` | The single write path into World memory (bitemporal upsert) |
| `manthan_api/memory/memory_sql.py` | Guarded SQL, catalog, describe, neighbours |
| `manthan_api/memory/search.py` | FTS5 lexical search, exact cosine semantic search, `recall_cases` |
| `manthan_api/act/receipt.py` | Build + offline-verify decision receipts, T0 math |
| `manthan_api/api/app.py` | HTTP routes (`/api/*`) |
| `manthan_api/cli.py` | `omni setup / seed / serve / db … / receipt verify` |
| `manthan_api/demo/` | Seeded users and the Aperture / Two Clocks / quarantine scenarios |
| `manthan-ui/` | React app: Login, Cases, Memory & Time, Receipt Vault, Settings |

## Data model in one paragraph

Tenant-scoped tables all carry `org_id`. **World** facts live in typed bitemporal tables (`world_payment`, `world_dispute`, `world_policy`, `world_ticket`), each row pointing to an immutable **snapshot** `(org_id, sha256)` holding the redacted payload. Free text lives in `world_text_chunk` (FTS5 + embeddings, quarantined text excluded). **Experience** holds `cases`, `exp_episode`, `decision_receipt`. **Self** holds `self_gap` and `self_capability` (read-only seeds until M7). Every state change that matters appends to the org's `audit_event` chain.

## Request lifecycle

1. Cookie `omni_access` (HttpOnly, Lax) or `Authorization: Bearer`.
2. JWT decoded (`typ=access`), cookie requests must pass CSRF double-submit on mutating methods.
3. Session row checked (not revoked/expired); role re-read from `memberships`.
4. Route declares a permission (`require_perm`). Handlers use `ctx.org_id` for every query.
5. Reads use short-lived `mode=ro` connections; writes go through the single writer thread.

## Bitemporal ingest (why Two Clocks works)

```
ingest policy v1: valid_from Day1, known Day2   → row A [valid 1..∞) [tx 2..∞)
ingest policy v2: valid_from Day3, known Day8   → row A tx closes at Day8
                                                  row A' copy [valid 1..3) [tx 8..∞)
                                                  row B  [valid 3..∞) [tx 8..∞)
query (valid=Day5, known=Day5) → A (v1)         query (valid=Day5, known=Day9) → B (v2)
```

## `memory_sql` pipeline

`parse (sqlglot, SQLite)` → single SELECT/WITH only → every table must be an allow-listed `world_v_*`/`exp_episode` or a CTE name → each allowed table replaced by `(SELECT * FROM rel WHERE org_id=:org_id AND instruction_like=0 AND <valid cutoff> AND <known cutoff>)` → wrapped in `SELECT * FROM (...) LIMIT 200` → run on a read-only connection with a deny-by-default authorizer and a 2 s progress timeout.

## Receipt

Canonical JSON containing: case frame, `(valid_at, known_at)`, snapshots with full payloads, policy snapshot id, T0 verdict with inputs, approvals (empty until M6), payment reference (null), and the contiguous audit-chain slice with its anchor. `receipt_hash` = SHA-256 of the canonical body. `omni receipt verify` recomputes: body hash, each snapshot hash, T0 verdict from the snapshot payloads, and the audit chain links — with no database.

## Runtime profiles

M0–M3 uses no model, so `OMNI_PROFILE` only toggles the demo-credentials endpoint. `codespaces`/`lite`/`colab-eval` LLM backends arrive in M4.
