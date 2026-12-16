# Known limitations (honest list)

**Never exercised against a live service** (only fixtures, fake transports or `httpx.MockTransport`): PayPal refunds and webhook verification, Telegram polling/webhook, Slack Socket Mode and Events API, Notion API, llama.cpp `llama-server`. The request shapes follow each provider's documented API, but treat them as untested until you run them with real credentials in a sandbox.

- **No model was trained.** `training/` has tested export, scrub, split, calibrate, gates and registration code, plus an *unexecuted* Colab template. `requirements.lock` holds lower bounds, not a frozen resolution.
- **System One is rule-based by default** (D-025). The llama.cpp backend is implemented but never ran against a real model, so its latency (p95 target 1.5 s) and logprob behaviour are unmeasured.
- **No browser E2E.** The UI was verified by hand in a browser (login, Courtroom, jury, approve, actor, receipt, Mirror, Evolution). There are no Playwright or frontend unit tests; `make e2e` runs the HTTP-level flow tests instead.
- **Autonomy and calibration numbers in the demo are synthetic** (`source='demo_fixture'`, labelled in the UI). Real calibration needs real resolved outcomes.
- **Injection guard is pattern-based** and can be evaded by paraphrase; the real defence is that text is never treated as an instruction (C3) and T0/T3 are deterministic. Red-team set: 12 attacks, 4 benign strings, all classified correctly, which proves little about attacks I did not think of.
- **Replay benchmark has 2 cases**, so the evolution gate is a regression tripwire, not statistical evidence that a variant is better.
- **Embeddings:** hashing embedder by default, not bge-small (D-007).
- **Auth:** HS256 access tokens; no password reset, email verification or MFA (channel linking intentionally has none). Only login has rate limiting. Registration is open unless `OMNI_ALLOW_REGISTRATION=false`.
- **Single process writer:** one writer thread inside the API process; multiple API processes are safe but untuned. The actor and the API are separate processes by design.
- **Not verified on:** a real GitHub Codespace, Linux, or Python 3.12 (tested on Windows 11, Python 3.14, SQLite 3.50, Node 24). `make` targets and the devcontainer are untested here.
- **Slack approval buttons** render, but the interactive-payload endpoint (button clicks) is not wired; approve from Slack by typing `/approve <intent>`. Telegram inline buttons send the same commands and are handled.
- **Tests:** 96 backend tests (Windows, Python 3.14).
