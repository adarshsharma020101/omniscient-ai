# OmniScient AI

Decision Time Machine & self-improving revenue-operations OS (Manthan lineage). This repository currently contains **milestones M0–M3**: repo foundation, SQLite engine, first-party authentication (Argon2id + JWT), bitemporal memory with a guarded SQL read plane, quarantine, and offline-verifiable decision receipts, plus a React UI for login, cases, time travel, receipts and settings.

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
| [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md) | Walk-through of the working scenarios |
| [omniscient-ai-final-master-build-prompt.md](omniscient-ai-final-master-build-prompt.md) | The original specification |

## CLI

```
omni setup | seed | serve
omni db status | migrate | backup <file> | restore <file> --verify | integrity | checkpoint
omni receipt verify receipt.json
```
