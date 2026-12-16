"""LoRA fine-tune. Needs a GPU and the packages in requirements.lock; it is NOT run by the test suite or by `make test`.
Usage: python -m training.train.train_lora --config training/train/configs/verifier.yaml --out training/runs/verifier"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import yaml


def load_jsonl(p: str) -> list[dict]:
    return [json.loads(x) for x in open(p, encoding="utf-8") if x.strip()]


def to_text(task: str, r: dict) -> str:
    if task == "tool_calls":
        return "<data>" + r["case_id"] + "</data>\n" + "\n".join(json.dumps(c) for c in r["calls"])
    q = r.get("question", "human_approves")
    return f"<data>{r.get('brief') or json.dumps({k: r[k] for k in r if k not in ('label', 'source')})}</data>\nQuestion: {q}? Answer Yes or No.\n" + ("Yes" if r.get("label") else "No")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True), ap.add_argument("--out", required=True)
    a = ap.parse_args()
    cfg = yaml.safe_load(open(a.config, encoding="utf-8"))
    try:
        import torch  # noqa: F401
        from datasets import Dataset
        from peft import LoraConfig
        from trl import SFTConfig, SFTTrainer
    except ImportError as e:
        raise SystemExit(f"Training dependencies missing ({e}). Install training/requirements.lock on a GPU machine, or use the Colab notebook.") from None
    tr, va = load_jsonl(cfg["data"]["train"]), load_jsonl(cfg["data"]["val"])
    if len(tr) < 50:
        raise SystemExit(f"Only {len(tr)} training rows. Refusing to fine-tune on so little data: generate more (synth/) or wait for real volume.")
    mk = lambda rows: Dataset.from_list([{"text": to_text(cfg["task"], r)} for r in rows])  # noqa: E731
    t = cfg["train"]
    trainer = SFTTrainer(model=cfg["base_model"], train_dataset=mk(tr), eval_dataset=mk(va),
                         args=SFTConfig(output_dir=a.out, num_train_epochs=t["epochs"], per_device_train_batch_size=t["batch_size"], learning_rate=t["lr"],
                                        max_length=t["max_len"], seed=t["seed"], logging_steps=10, report_to=[]),
                         peft_config=LoraConfig(r=cfg["lora"]["r"], lora_alpha=cfg["lora"]["alpha"], lora_dropout=cfg["lora"]["dropout"],
                                                target_modules=cfg["lora"]["target_modules"], task_type="CAUSAL_LM"))
    trainer.train()
    trainer.save_model(a.out)
    Path(a.out, "train_config.json").write_text(json.dumps(cfg, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
