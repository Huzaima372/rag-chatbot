"""Chunking, in-memory vector stores, per-session document storage and retrieval."""
from __future__ import annotations

import base64
import json
import logging
import re
import threading
import time
import uuid
from dataclasses import dataclass, field

import numpy as np

from . import config
from .loaders import Page

log = logging.getLogger("rag")


# ----------------------------------------------------------------- chunking
_SEPARATORS = ["\n\n", "\n", ". ", "? ", "! ", "; ", ", ", " "]


def _split(text: str, size: int, seps: list[str]) -> list[str]:
    if len(text) <= size:
        return [text]
    if not seps:
        return [text[i : i + size] for i in range(0, len(text), size)]
    sep, rest = seps[0], seps[1:]
    pieces = text.split(sep)
    if len(pieces) == 1:
        return _split(text, size, rest)
    out: list[str] = []
    buf = ""
    for i, piece in enumerate(pieces):
        piece = piece + (sep if i < len(pieces) - 1 else "")
        if len(buf) + len(piece) <= size:
            buf += piece
            continue
        if buf:
            out.append(buf)
        if len(piece) > size:
            out.extend(_split(piece, size, rest))
            buf = ""
        else:
            buf = piece
    if buf:
        out.append(buf)
    return out


def chunk_text(text: str, size: int = config.CHUNK_SIZE, overlap: int = config.CHUNK_OVERLAP) -> list[str]:
    """Recursive character splitter with overlap (like LangChain's, without the dependency)."""
    text = text.strip()
    if not text:
        return []
    pieces = _split(text, size, _SEPARATORS)
    chunks: list[str] = []
    for i, piece in enumerate(pieces):
        if i > 0 and overlap > 0:
            tail = pieces[i - 1][-overlap:]
            # start the overlap on a word boundary
            cut = tail.find(" ")
            tail = tail[cut + 1 :] if 0 <= cut < len(tail) - 1 else tail
            piece = tail + piece
        piece = re.sub(r"\s+\n", "\n", piece).strip()
        if len(piece) > 20:
            chunks.append(piece)
    return chunks


# ------------------------------------------------------------- vector store
@dataclass
class Chunk:
    text: str
    source: str
    page: int | None
    doc_id: str


class VectorStore:
    def __init__(self) -> None:
        self.vectors = np.zeros((0, 384), dtype=np.float32)
        self.chunks: list[Chunk] = []

    def add(self, vectors: np.ndarray, chunks: list[Chunk]) -> None:
        if len(chunks) == 0:
            return
        if self.vectors.shape[0] == 0:
            self.vectors = vectors.astype(np.float32)
        else:
            self.vectors = np.vstack([self.vectors, vectors.astype(np.float32)])
        self.chunks.extend(chunks)

    def remove_doc(self, doc_id: str) -> None:
        keep = [i for i, c in enumerate(self.chunks) if c.doc_id != doc_id]
        self.vectors = self.vectors[keep] if keep else np.zeros((0, self.vectors.shape[1]), dtype=np.float32)
        self.chunks = [self.chunks[i] for i in keep]

    def search(self, query_vec: np.ndarray, k: int, doc_ids: set[str] | None = None) -> list[tuple[float, Chunk]]:
        if self.vectors.shape[0] == 0:
            return []
        scores = self.vectors @ query_vec
        if doc_ids is not None:
            mask = np.array([c.doc_id in doc_ids for c in self.chunks])
            scores = np.where(mask, scores, -1.0)
        k = min(k, len(self.chunks))
        idx = np.argpartition(-scores, k - 1)[:k]
        idx = idx[np.argsort(-scores[idx])]
        return [(float(scores[i]), self.chunks[i]) for i in idx if scores[i] > -1.0]

    def __len__(self) -> int:
        return len(self.chunks)


# ------------------------------------------------------ built-in knowledge base
def load_knowledge_base() -> VectorStore | None:
    if not config.KB_ENABLED:
        return None
    meta_path = config.KB_DIR / "chunks.json"
    npy_path = config.KB_DIR / "vectors.npy"
    b64_path = config.KB_DIR / "vectors.f16.b64"  # text format: safe for git / HF Spaces
    if not meta_path.exists() or not (npy_path.exists() or b64_path.exists()):
        log.info("No built-in knowledge base found at %s", config.KB_DIR)
        return None
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    if npy_path.exists():
        vectors = np.load(npy_path).astype(np.float32)
    else:
        raw = base64.b64decode(b64_path.read_text(encoding="ascii"))
        vectors = np.frombuffer(raw, dtype="<f2").astype(np.float32).reshape(len(meta), -1)
    if vectors.shape[0] != len(meta):
        log.error("Knowledge base is inconsistent (%d vectors, %d chunks)", vectors.shape[0], len(meta))
        return None
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    store = VectorStore()
    store.add(
        vectors / norms,
        [Chunk(m["text"], m.get("source", config.KB_NAME), m.get("page"), "__kb__") for m in meta],
    )
    log.info("Loaded built-in knowledge base: %d chunks", len(store))
    return store


# --------------------------------------------------------------- sessions
@dataclass
class DocInfo:
    id: str
    name: str
    size: int
    pages: int
    chunks: int
    created: float

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "size": self.size,
            "pages": self.pages,
            "chunks": self.chunks,
            "created": self.created,
        }


@dataclass
class Session:
    id: str
    store: VectorStore = field(default_factory=VectorStore)
    docs: dict[str, DocInfo] = field(default_factory=dict)
    last_used: float = field(default_factory=time.time)


class SessionManager:
    def __init__(self) -> None:
        self._sessions: dict[str, Session] = {}
        self._lock = threading.Lock()

    def get(self, session_id: str) -> Session:
        self._evict()
        with self._lock:
            s = self._sessions.get(session_id)
            if s is None:
                s = Session(session_id)
                self._sessions[session_id] = s
            s.last_used = time.time()
            return s

    def drop(self, session_id: str) -> None:
        with self._lock:
            self._sessions.pop(session_id, None)

    def _evict(self) -> None:
        cutoff = time.time() - config.SESSION_TTL_MINUTES * 60
        with self._lock:
            for sid in [k for k, v in self._sessions.items() if v.last_used < cutoff]:
                del self._sessions[sid]

    def __len__(self) -> int:
        return len(self._sessions)


def build_chunks(pages: list[Page], source: str, doc_id: str) -> list[Chunk]:
    chunks: list[Chunk] = []
    for p in pages:
        for piece in chunk_text(p.text):
            chunks.append(Chunk(piece, source, p.page, doc_id))
    return chunks[: config.MAX_CHUNKS_PER_FILE]


def new_doc_id() -> str:
    return uuid.uuid4().hex[:12]
