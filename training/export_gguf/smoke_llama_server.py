"""Smoke test: does a running llama-server return logprobs the app can use?"""
from __future__ import annotations

import sys

import httpx


def main(base: str = "http://127.0.0.1:8080") -> int:
    r = httpx.post(f"{base}/v1/chat/completions", timeout=30, json={"max_tokens": 1, "logprobs": True, "top_logprobs": 5,
                                                                    "messages": [{"role": "user", "content": "Answer Yes or No: is 2+2=4?"}]})
    top = r.json()["choices"][0]["logprobs"]["content"][0]["top_logprobs"]
    print("top logprobs:", [(t["token"], round(t["logprob"], 3)) for t in top])
    return 0 if top else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
