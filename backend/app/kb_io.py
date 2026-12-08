"""Write a knowledge base in the app's text-only format (no binary files)."""
from __future__ import annotations

import base64
import json
from pathlib import Path

import numpy as np


def save_kb(dst: Path, vectors: np.ndarray, chunks: list[dict]) -> None:
    dst.mkdir(parents=True, exist_ok=True)
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    norms[norms == 0] = 1
    v16 = (vectors / norms).astype("<f2")
    (dst / "vectors.f16.b64").write_text(base64.b64encode(v16.tobytes()).decode("ascii"), encoding="ascii")
    (dst / "chunks.json").write_text(json.dumps(chunks, ensure_ascii=False), encoding="utf-8")
    old = dst / "vectors.npy"
    if old.exists():
        old.unlink()
