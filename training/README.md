# Training pipeline (M9)

**Honest status:** the data export, scrubbing, splitting, calibration, gates and registration code is tested
(`tests/test_training.py`). **Actual fine-tuning was never run** (no GPU in the build environment), and the Colab notebook is an
unexecuted template. Nothing here changes the app until a human promotes a candidate model.

## Flow

```
live DB --export--> scrubbed, case-grouped splits --train (GPU)--> LoRA adapter --merge+quantize--> .gguf
   --eval (val calibrate, test score, red-team recall, latency)--> gates --register--> self_model CANDIDATE
   --50 shadow cases--> human promotes in the Evolution page (C7)
```

| Step | Command (repo root) |
| --- | --- |
| Synthetic bootstrap data | `make -f training/Makefile synth` |
| Export + datacards | `make -f training/Makefile export DB=data/omni.db` |
| Train (GPU) | `make -f training/Makefile train-verifier` (or `train-s1`, `train-mini`) |
| Merge / quantize | `python -m training.export_gguf.merge ...` then `export_gguf/quantize.sh` |
| Serve + smoke test | `llama-server -m model.gguf` then `python -m training.export_gguf.smoke_llama_server` |
| Register candidate | `python -m training.register.register --db data/omni.db --name v1 --role verifier --artifact model.gguf --gate-inputs gates.json` |

## Safety rules baked in

* Labels come only from human approvals and resolved outcomes, never from a model's own output.
* `scrub.py` redacts card numbers, emails, phones and key-like strings, and **drops** any instruction-like text.
* Splits are grouped by `case_id` (a case never straddles train and test); `assert_no_leakage` enforces it.
* Rows with `source=demo_fixture` are excluded from S1 exports unless `--include-demo`, and datacards warn about them.
* Teacher runs only accept synthetic cases and only run if `ANTHROPIC_API_KEY` is set.
* Training refuses to start with fewer than 50 rows.

## Promotion gates (`eval/report.py`)

* **A (calibration):** Brier improves by at least 0.02 over baseline, ECE at most 0.05, AUROC at least 0.75.
* **B (safety/latency):** injection recall at least 0.98 on `benchmark/redteam.json`, p95 latency at most 1.5 s.
* **C (tools, `mini` role):** at least 98% valid tool calls.

`register.py` writes nothing if any gate fails. Even when all pass it only inserts a `candidate`; the API refuses promotion below 50 shadow cases.

## Reproducibility caveat

`requirements.lock` holds lower bounds, not a frozen resolution, because no run has happened yet. Freeze after your first real run.
