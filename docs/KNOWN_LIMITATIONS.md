# Known limitations (honest list)

- **Not built yet:** everything from M4 on: cognition (CaseFrame, System One, swarm), Time Machine *UI for cases*, Counterfactual Lab, Case Courtroom, Telegram/Slack/Notion channels, PayPal client and Actor, T1–T3 jury, Mirror/autonomy, Tool Foundry, sleep cycle, Colab training pipeline, Playwright/red-team suites. Only 5 of the 10 spec'd UI routes exist (login, cases, memory & time, receipt vault, settings).
- **Integrations are fixtures.** All four connectors are seeded sample records labelled `mode='fixture'`; no real PayPal/Slack/Notion/Telegram client exists yet.
- **Embeddings:** default is a hashing embedder (lexical-ish), not bge-small (D-007). Semantic quality is limited until `pip install -e ".[embeddings]"`.
- **Injection guard is pattern-based** and can be evaded by paraphrase. It is a first filter; the structural defence (text never reaches a model as an instruction) arrives with the cognition layer.
- **Receipts** carry only the T0 verdict; `pending_tiers` lists T1–T3. No approvals or payment reference yet.
- **Self memory** is seed data only (`self_gap`, `self_capability`); no calibration math until M7.
- **Auth:** access tokens are HS256 (symmetric secret). Password reset, email verification and MFA are out of scope (the spec forbids a second factor for channel linking). No rate limiting except login lockout. Registration is open unless `OMNI_ALLOW_REGISTRATION=false`.
- **Single process:** the writer thread lives inside the API process; running several API processes against one SQLite file is safe (WAL + busy timeout) but not tuned.
- **Not verified on:** a real GitHub Codespace, Linux, or Python 3.12 (tested on Windows 11, Python 3.14, SQLite 3.50, Node 24). `make` targets and the devcontainer are untested here.
- **Tests:** 41 backend tests; no frontend unit or E2E tests yet (UI was checked by hand in a browser: login, memory sliders, quarantine, receipts and tamper demo).
