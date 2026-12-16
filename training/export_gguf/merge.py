"""Merge a LoRA adapter into its base model (GPU/CPU with enough RAM). Output feeds quantize.sh."""
from __future__ import annotations

import argparse


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True), ap.add_argument("--adapter", required=True), ap.add_argument("--out", required=True)
    a = ap.parse_args()
    try:
        from peft import PeftModel
        from transformers import AutoModelForCausalLM, AutoTokenizer
    except ImportError as e:
        raise SystemExit(f"Missing dependency: {e}") from None
    m = AutoModelForCausalLM.from_pretrained(a.base)
    m = PeftModel.from_pretrained(m, a.adapter).merge_and_unload()
    m.save_pretrained(a.out)
    AutoTokenizer.from_pretrained(a.base).save_pretrained(a.out)


if __name__ == "__main__":
    main()
