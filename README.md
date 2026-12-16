# OmniScient AI

Decision Time Machine & self-improving revenue-operations OS (Manthan lineage). Milestones **M0–M10** are built: SQLite engine, Argon2id + JWT auth, bitemporal memory with a guarded SQL plane, cited case analysis with a Time Machine and Counterfactual Lab, a four-tier jury, risk-class approvals, an isolated actor with a PayPal client, offline-verifiable receipts, calibration and earned autonomy, a tool foundry, a gated sleep cycle, Telegram/Slack/Notion channels, and a training pipeline. Integrations run on labelled fixtures; **live PayPal/Telegram/Slack/Notion calls and model training have not been exercised** (see [docs/KNOWN_LIMITATIONS.md](docs/KNOWN_LIMITATIONS.md)).

No paid keys, PostgreSQL, Redis, Docker or GPU needed.

## Run it

**Windows (PowerShell)**
```powershell
.\scripts\dev.ps1 setup     # venv, deps, .env with a generated JWT secret, npm install
.\scripts\dev.ps1 seed      # migrate + demo users + Aperture scenario
.\scripts\dev.ps1 api       # API on http://127.0.0.1:8000   (terminal 1)
.\scripts\dev.ps1 ui        # UI  on http://localhost:5173   (terminal 2)
.\scripts\dev.ps1 test
```

**Linux / macOS / Codespaces**
```bash
make setup && make demo     # then open the forwarded port 5173
make test
```

Demo logins (also shown on the login screen): see [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md).

## Documents

| File | What |
| --- | --- |
| [Decision.md](Decision.md) | Every decision and why |
| [Thinking.md](Thinking.md) | Reasoning, threat model |
| [Architecture.md](Architecture.md) | Components and data flow |
| [UseCases.md](UseCases.md) | Use cases and their status |
| [docs/BUILD_STEPS.md](docs/BUILD_STEPS.md) | Progress summary, what's next |
| [docs/KNOWN_LIMITATIONS.md](docs/KNOWN_LIMITATIONS.md) | What this does *not* do yet |
| [docs/RELEASE_CHECKLIST.md](docs/RELEASE_CHECKLIST.md) | What to run and check before a release |
| [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md) | Walk-through of the working scenarios |
| [omniscient-ai-final-master-build-prompt.md](omniscient-ai-final-master-build-prompt.md) | The original specification |

## CLI

```
omni setup | seed | serve
omni db status | migrate | backup <file> | restore <file> --verify | integrity | checkpoint
omni receipt verify receipt.json
omni worker actor|telegram|slack     # background workers (actor is the only PayPal-credential holder)
omni sleep | replay | redteam
```

Extra targets: `make actor|sleep|replay|redteam|e2e` (or `.\scripts\dev.ps1 <target>`). Training: [training/README.md](training/README.md).
