"""Central configuration, read from environment variables.

Every value has a safe default so the app boots even with no .env file.
"""
from __future__ import annotations

import os
from pathlib import Path

try:  # optional: load a local .env when running on your own machine
    from dotenv import load_dotenv

    load_dotenv()
except Exception:  # pragma: no cover - dotenv is optional
    pass


def _bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


BASE_DIR = Path(__file__).resolve().parent.parent

# --- Hugging Face -----------------------------------------------------------
HF_TOKEN: str = (os.getenv("HF_TOKEN") or os.getenv("HUGGINGFACEHUB_API_TOKEN") or "").strip()
# huggingface_hub / sentence-transformers only read HF_TOKEN, so expose the
# token under that name too (avoids "unauthenticated requests" warnings).
if HF_TOKEN and not os.getenv("HF_TOKEN"):
    os.environ["HF_TOKEN"] = HF_TOKEN
LLM_MODEL: str = os.getenv("LLM_MODEL", "Qwen/Qwen2.5-7B-Instruct")
# "auto" lets Hugging Face pick an available inference provider for the model.
LLM_PROVIDER: str = os.getenv("LLM_PROVIDER", "auto")
LLM_MAX_TOKENS: int = _int("LLM_MAX_TOKENS", 700)
LLM_TEMPERATURE: float = float(os.getenv("LLM_TEMPERATURE", "0.2"))

# Embeddings: same model the original FAISS index was built with.
EMBEDDING_MODEL: str = os.getenv("EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2")
# "local" = sentence-transformers inside the container (Hugging Face Spaces)
# "api"   = Hugging Face Inference API (lightweight, good for Render free tier)
# "auto"  = local if sentence-transformers is installed, otherwise api
EMBEDDING_MODE: str = os.getenv("EMBEDDING_MODE", "auto").lower()

# --- Retrieval --------------------------------------------------------------
CHUNK_SIZE: int = _int("CHUNK_SIZE", 900)
CHUNK_OVERLAP: int = _int("CHUNK_OVERLAP", 150)
TOP_K: int = _int("TOP_K", 5)
MIN_SCORE: float = float(os.getenv("MIN_SCORE", "0.15"))

# --- Built-in knowledge base (converted from the original db_faiss) ----------
KB_DIR: Path = Path(os.getenv("KB_DIR", str(BASE_DIR / "data" / "kb")))
KB_ENABLED: bool = _bool("KB_ENABLED", True)
KB_NAME: str = os.getenv("KB_NAME", "Built-in knowledge base")

# --- Uploads & sessions -----------------------------------------------------
MAX_UPLOAD_MB: int = _int("MAX_UPLOAD_MB", 20)
MAX_FILES_PER_SESSION: int = _int("MAX_FILES_PER_SESSION", 10)
MAX_CHUNKS_PER_FILE: int = _int("MAX_CHUNKS_PER_FILE", 1500)
SESSION_TTL_MINUTES: int = _int("SESSION_TTL_MINUTES", 180)

# --- Web --------------------------------------------------------------------
# Comma-separated list, e.g. "https://my-app.vercel.app,http://localhost:5500"
ALLOWED_ORIGINS: list[str] = [
    o.strip() for o in os.getenv("ALLOWED_ORIGINS", "*").split(",") if o.strip()
]
STATIC_DIR: Path = Path(os.getenv("STATIC_DIR", str(BASE_DIR / "static")))
APP_NAME: str = os.getenv("APP_NAME", "MediRAG Assistant")
