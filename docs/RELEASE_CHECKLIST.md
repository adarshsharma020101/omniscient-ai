# Release checklist

Automated (run before every release):
- [ ] `pytest -q` (96 tests) and `ruff check .`
- [ ] `omni replay` and `omni redteam` exit 0
- [ ] `cd manthan-ui && npm run build`
- [ ] `omni db integrity` reports OK; `omni receipt verify` passes on a fresh v2 receipt
- [ ] `git grep -nE "sk-|ghp_|AKIA"` finds nothing; `.env`, `data/` and `*.db` are untracked

Manual (not automated here):
- [ ] Walk `docs/DEMO_SCRIPT.md` sections 7 and 8 in a browser
- [ ] PayPal **sandbox** refund through `omni worker actor` with sandbox credentials
- [ ] Telegram bot: `/link`, `/cases`, `/approve` in a private chat
- [ ] Slack app: signature check with a real signing secret
- [ ] llama.cpp: `training/export_gguf/smoke_llama_server.py`, then p95 latency under 1.5 s
- [ ] Set `OMNI_PROFILE` to something other than `demo` and confirm the simulator, demo outcomes and in-process actor return 404
- [ ] Rotate `OMNI_JWT_SECRET`; confirm old sessions are rejected
