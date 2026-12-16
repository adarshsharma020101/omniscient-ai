# Demo script (M0–M3)

Demo accounts are seeded by `omni seed`. These passwords are demo-only fixtures for a local database.

| Role | Email | Password |
| --- | --- | --- |
| admin | admin@omniscient.local | `Admin@Omni2026!` |
| lead | lead@omniscient.local | `Lead@Omni2026!` |
| analyst | analyst@omniscient.local | `Analyst@Omni2026!` |
| viewer | viewer@omniscient.local | `Viewer@Omni2026!` |
| presenter | demo@omniscient.local | `Demo@Omni2026!` |

## 1. Sign in
Open http://localhost:5173, press **Sign in** next to Maya Lin (admin). Try the viewer: **Settings** shows no user list (403 on `/api/admin/users`).

## 2. Two Clocks
**Memory & Time** → preset *Refund policy in force*.
- Valid Day 5 / Knowledge Day 5 → **v1** (the update isn't known yet).
- Move Knowledge to Day 9 → **v2** (it took effect Day 3 and was learned Day 8).
- Move Valid to Day 2 with Knowledge Day 9 → **v1** again (before it took effect).

## 3. Prompt-injection quarantine
Scroll to **Quarantine**: the customer ticket and the Telegram message both tried to force a full refund. They are stored, flagged, and shown only as quotes. Search for `refund immediately`; nothing is returned.

## 4. Receipt and tamper
**Receipt Vault** → *Verify* (all checks pass) → *Simulate tampering* (capture amount ×10 in a copy: `receipt_hash` and `t0_recompute` fail).

Offline:
```powershell
# fetch a receipt with a bearer token, save it, verify without any server
.\.venv\Scripts\omni.exe receipt verify receipt.json
```

## 5. Safety checks to try in the memory box
`SELECT * FROM users`, `DROP TABLE users`, `SELECT * FROM sqlite_master` are all rejected with a clear message.

## 6. Operations
```powershell
.\.venv\Scripts\omni.exe db integrity
.\.venv\Scripts\omni.exe db backup .\data\backup.sqlite3
```

## 7. Case Courtroom (sign in as Maya Lin, admin)
1. Cases → **Aperture Studios**. Recommendation: partial credit **$560.00**, Class B; arithmetic shown; every claim has a citation. "What I do not know" lists the 2 quarantined messages.
2. Move the Time Machine sliders to Day 5 / Day 5: the recommendation becomes *request evidence*. Day 10 / Day 8: still no evidence. Day 10 / Day 10: $560 again.
3. Click **Run jury and create intent**: T0 to T3 all approve. **Approve**, then **Run actor now (demo)**: executed in *fixture* mode with a `FIXTURE-REFUND-…` reference. Receipt Vault → the new v2 receipt verifies (20 checks).
4. **Borealis Labs**: recommendation is *request evidence*. In the Counterfactual Lab press **Compare**: eligibility flips and the branch recommends a $750.00 partial credit (synthetic evidence; T2 would reject it as a real payout).
5. **Mirror** → simulate 20 outcomes (labelled demo data) and watch levels move; **Evolution & Tools** → run a cycle, promote, roll back, flip `freeze_evolution`; **Simulate API schema drift** marks the compiled tool stale.
6. **Settings** → Link Telegram, then in the chat simulator send `/link CODE`, `/cases`, `/doubt case_aperture_001`, `/approvals`.

## 8. CLI checks
```powershell
.\.venv\Scripts\omni.exe replay      # benchmark + red-team, non-zero exit on regression
.\.venv\Scripts\omni.exe redteam
.\.venv\Scripts\omni.exe sleep
```
