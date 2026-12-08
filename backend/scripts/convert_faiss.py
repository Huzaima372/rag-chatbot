"""Convert a LangChain FAISS folder (index.faiss + index.pkl) into the
dependency-free knowledge-base format used by this app:

    data/kb/vectors.f16.b64  base64 float16 matrix (n x 384), plain text
    data/kb/chunks.json   [{"text", "source", "page"}, ...]

Works without langchain or faiss installed. Only IndexFlat (the LangChain
default) is supported. The pickle is read with a restricted unpickler that
never imports or runs code from the file.

Usage:
    python scripts/convert_faiss.py path/to/db_faiss data/kb
"""
from __future__ import annotations

import pickle
import struct
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.kb_io import save_kb  # noqa: E402


class _Stub:
    def __init__(self, *args, **kwargs):
        self.__dict__.update(kwargs)

    def __setstate__(self, state):
        self._state = state


class _SafeUnpickler(pickle.Unpickler):
    SAFE = {"dict": dict, "list": list, "set": set, "tuple": tuple, "str": str, "int": int, "float": float}

    def find_class(self, module, name):
        if module == "builtins" and name in self.SAFE:
            return self.SAFE[name]
        return type(name, (_Stub,), {})


def _fields(obj) -> dict:
    d = dict(vars(obj))
    st = d.pop("_state", None)
    if isinstance(st, dict):
        d.update(st.get("__dict__", st))
    return d


def read_flat_index(path: Path) -> np.ndarray:
    raw = path.read_bytes()
    magic = raw[:4]
    if magic not in (b"IxF2", b"IxFI"):
        raise SystemExit(f"Unsupported FAISS index type {magic!r}; only flat indexes are supported.")
    d, = struct.unpack_from("<i", raw, 4)
    n, = struct.unpack_from("<q", raw, 8)
    off = 4 + 4 + 8 + 8 + 8 + 1 + 4
    size, = struct.unpack_from("<q", raw, off)
    assert size == d * n, "unexpected index layout"
    return np.frombuffer(raw, dtype="<f4", count=size, offset=off + 8).reshape(n, d).copy()


def main(src: str, dst: str) -> None:
    src_p, dst_p = Path(src), Path(dst)
    vectors = read_flat_index(src_p / "index.faiss")
    with open(src_p / "index.pkl", "rb") as fh:
        docstore, id_map = _SafeUnpickler(fh).load()
    docs = _fields(docstore)["_dict"]

    chunks = []
    for i in range(vectors.shape[0]):
        doc = _fields(docs[id_map[i]])
        meta = doc.get("metadata", {}) or {}
        title = meta.get("title") or Path(str(meta.get("source", "Knowledge base"))).stem
        page = meta.get("page_label") or (meta.get("page") + 1 if isinstance(meta.get("page"), int) else None)
        try:
            page = int(page) if page is not None else None
        except (TypeError, ValueError):
            page = None
        chunks.append({"text": doc.get("page_content", ""), "source": str(title)[:120], "page": page})

    save_kb(dst_p, vectors, chunks)
    print(f"Converted {len(chunks)} chunks ({vectors.shape[1]} dims) -> {dst_p}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    main(sys.argv[1], sys.argv[2])
