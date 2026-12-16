"""Local embeddings. Uses fastembed (bge-small-en-v1.5, 384-d) if installed, else a deterministic
feature-hashing embedder of the same dimension so everything works offline with zero downloads."""
from __future__ import annotations

import hashlib
import re

import numpy as np

DIM = 384
_TOKEN = re.compile(r"[a-z0-9]+")
_fast = None
_tried = False


def _load_fastembed():
    global _fast, _tried
    if not _tried:
        _tried = True
        try:
            from fastembed import TextEmbedding  # type: ignore
            _fast = TextEmbedding("BAAI/bge-small-en-v1.5")
        except Exception:  # noqa: BLE001 - optional dependency / offline
            _fast = None
    return _fast


def backend_name() -> str:
    return "fastembed:bge-small-en-v1.5" if _load_fastembed() else "hashing-384"


def _hash_embed(text: str) -> np.ndarray:
    v = np.zeros(DIM, dtype=np.float32)
    toks = _TOKEN.findall(text.lower())
    feats = toks + [f"{a}_{b}" for a, b in zip(toks, toks[1:], strict=False)]
    for f in feats:
        h = hashlib.blake2b(f.encode(), digest_size=8).digest()
        idx = int.from_bytes(h[:4], "little") % DIM
        v[idx] += 1.0 if h[4] & 1 else -1.0
    n = np.linalg.norm(v)
    return v / n if n else v


def embed(text: str) -> np.ndarray:
    m = _load_fastembed()
    if m is not None:
        v = np.asarray(next(iter(m.embed([text]))), dtype=np.float32)
        n = np.linalg.norm(v)
        return v / n if n else v
    return _hash_embed(text)


def pack(v: np.ndarray) -> bytes:
    return np.asarray(v, dtype=np.float32).tobytes()


def unpack(b: bytes) -> np.ndarray:
    return np.frombuffer(b, dtype=np.float32)
