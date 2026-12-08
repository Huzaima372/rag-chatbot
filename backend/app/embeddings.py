"""Sentence embeddings: local sentence-transformers or the Hugging Face Inference API.

Both paths use the same model (all-MiniLM-L6-v2 by default), so vectors are
compatible with the built-in knowledge base converted from the original FAISS index.
"""
from __future__ import annotations

import logging
import threading

import numpy as np

from . import config

log = logging.getLogger("embeddings")


class Embedder:
    def __init__(self) -> None:
        self.mode = self._pick_mode()
        self._model = None
        self._client = None
        self._lock = threading.Lock()
        log.info("Embedding mode: %s (%s)", self.mode, config.EMBEDDING_MODEL)

    @staticmethod
    def _pick_mode() -> str:
        if config.EMBEDDING_MODE in ("local", "api"):
            return config.EMBEDDING_MODE
        try:
            import sentence_transformers  # noqa: F401

            return "local"
        except Exception:
            return "api"

    # ------------------------------------------------------------------ local
    def _local(self, texts: list[str]) -> np.ndarray:
        with self._lock:
            if self._model is None:
                from sentence_transformers import SentenceTransformer

                self._model = SentenceTransformer(config.EMBEDDING_MODEL, device="cpu")
        return np.asarray(
            self._model.encode(texts, batch_size=32, show_progress_bar=False, normalize_embeddings=True),
            dtype=np.float32,
        )

    # -------------------------------------------------------------------- api
    def _api(self, texts: list[str]) -> np.ndarray:
        if not config.HF_TOKEN:
            raise RuntimeError(
                "HF_TOKEN is not set. Add your Hugging Face token as an environment "
                "variable (or set EMBEDDING_MODE=local and install sentence-transformers)."
            )
        if self._client is None:
            from huggingface_hub import InferenceClient

            self._client = InferenceClient(provider="hf-inference", api_key=config.HF_TOKEN, timeout=120)

        vectors: list[np.ndarray] = []
        batch = 32
        for i in range(0, len(texts), batch):
            part = texts[i : i + batch]
            try:
                out = np.asarray(
                    self._client.feature_extraction(part, model=config.EMBEDDING_MODEL),  # type: ignore[arg-type]
                    dtype=np.float32,
                )
                if out.ndim == 3:  # token-level output -> mean pool
                    out = out.mean(axis=1)
                if out.ndim == 1:
                    out = out[None, :]
                if out.shape[0] != len(part):
                    raise ValueError("batch size mismatch")
            except Exception:
                # Fallback: one request per text (slower, but works on every API version)
                rows = []
                for t in part:
                    v = np.asarray(self._client.feature_extraction(t, model=config.EMBEDDING_MODEL), dtype=np.float32)
                    while v.ndim > 1:
                        v = v.mean(axis=0)
                    rows.append(v)
                out = np.vstack(rows)
            vectors.append(out)
        return np.vstack(vectors)

    # ----------------------------------------------------------------- public
    def embed(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, 384), dtype=np.float32)
        vecs = self._local(texts) if self.mode == "local" else self._api(texts)
        norms = np.linalg.norm(vecs, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        return (vecs / norms).astype(np.float32)

    def embed_one(self, text: str) -> np.ndarray:
        return self.embed([text])[0]


_embedder: Embedder | None = None


def get_embedder() -> Embedder:
    global _embedder
    if _embedder is None:
        _embedder = Embedder()
    return _embedder
