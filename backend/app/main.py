"""FastAPI entry point: upload files, chat with them (RAG), stream answers."""
from __future__ import annotations

import json
import logging
import re
import time
from typing import Literal

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import config
from .embeddings import get_embedder
from .llm import stream_answer
from .loaders import SUPPORTED_EXTENSIONS, UnsupportedFile, extract_pages
from .rag import DocInfo, SessionManager, build_chunks, load_knowledge_base, new_doc_id

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("app")
# Silence per-request HTTP logs from the HF Hub client (incl. harmless 404 probes).
for _noisy in ("httpx", "httpx2", "huggingface_hub"):
    logging.getLogger(_noisy).setLevel(logging.WARNING)

app = FastAPI(title=config.APP_NAME, version="2.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

sessions = SessionManager()
KB = load_knowledge_base()
STARTED = time.time()


def _warm_up() -> None:
    try:
        get_embedder().embed(["warm up"])
        log.info("Embedding model ready")
    except Exception as exc:  # e.g. missing token in api mode
        log.warning("Embedding warm-up skipped: %s", exc)


if get_embedder().mode == "local":
    import threading

    threading.Thread(target=_warm_up, daemon=True).start()

_SESSION_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


def _check_session(session_id: str) -> str:
    if not _SESSION_RE.match(session_id or ""):
        raise HTTPException(400, "Invalid session id.")
    return session_id


# ------------------------------------------------------------------- models
class HistoryItem(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=8000)


class ChatRequest(BaseModel):
    session_id: str
    message: str = Field(min_length=1, max_length=4000)
    history: list[HistoryItem] = Field(default_factory=list, max_length=20)
    use_kb: bool = True
    use_files: bool = True
    doc_ids: list[str] | None = None  # restrict to these uploaded files
    stream: bool = True


# ------------------------------------------------------------------- routes
@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "app": config.APP_NAME,
        "llm_model": config.LLM_MODEL,
        "llm_ready": bool(config.HF_TOKEN),
        "embedding_model": config.EMBEDDING_MODEL,
        "embedding_mode": get_embedder().mode,
        "kb_available": KB is not None,
        "kb_name": config.KB_NAME,
        "kb_chunks": len(KB) if KB else 0,
        "max_upload_mb": config.MAX_UPLOAD_MB,
        "max_files": config.MAX_FILES_PER_SESSION,
        "supported_extensions": sorted(SUPPORTED_EXTENSIONS),
        "uptime_s": int(time.time() - STARTED),
    }


@app.get("/api/documents")
def list_documents(session_id: str = Query(...)):
    s = sessions.get(_check_session(session_id))
    return {"documents": [d.to_dict() for d in s.docs.values()]}


@app.post("/api/upload")
def upload(session_id: str = Form(...), files: list[UploadFile] = File(...)):
    s = sessions.get(_check_session(session_id))
    if not files:
        raise HTTPException(400, "No files received.")

    added, errors = [], []
    limit = config.MAX_UPLOAD_MB * 1024 * 1024
    embedder = get_embedder()

    for f in files:
        name = (f.filename or "file").split("/")[-1].split("\\")[-1][:200]
        try:
            if len(s.docs) >= config.MAX_FILES_PER_SESSION:
                raise UnsupportedFile(f"File limit reached ({config.MAX_FILES_PER_SESSION} per session). Remove a file first.")
            data = f.file.read(limit + 1)
            if len(data) > limit:
                raise UnsupportedFile(f"File is larger than {config.MAX_UPLOAD_MB} MB.")
            if not data:
                raise UnsupportedFile("File is empty.")
            pages = extract_pages(name, data)
            doc_id = new_doc_id()
            chunks = build_chunks(pages, name, doc_id)
            if not chunks:
                raise UnsupportedFile("No usable text found in this file.")
            vectors = embedder.embed([c.text for c in chunks])
            s.store.add(vectors, chunks)
            info = DocInfo(doc_id, name, len(data), len(pages), len(chunks), time.time())
            s.docs[doc_id] = info
            added.append(info.to_dict())
            log.info("Indexed %s: %d pages, %d chunks", name, len(pages), len(chunks))
        except UnsupportedFile as exc:
            errors.append({"name": name, "error": str(exc)})
        except Exception as exc:  # pragma: no cover - unexpected parser/API errors
            log.exception("Failed to process %s", name)
            errors.append({"name": name, "error": f"Could not process file: {str(exc)[:200]}"})
        finally:
            f.file.close()

    status = 200 if added else 422
    return JSONResponse(
        {"added": added, "errors": errors, "documents": [d.to_dict() for d in s.docs.values()]},
        status_code=status,
    )


@app.delete("/api/documents/{doc_id}")
def delete_document(doc_id: str, session_id: str = Query(...)):
    s = sessions.get(_check_session(session_id))
    if doc_id not in s.docs:
        raise HTTPException(404, "Document not found.")
    s.store.remove_doc(doc_id)
    del s.docs[doc_id]
    return {"documents": [d.to_dict() for d in s.docs.values()]}


@app.delete("/api/session/{session_id}")
def clear_session(session_id: str):
    sessions.drop(_check_session(session_id))
    return {"ok": True}


def _retrieve(req: ChatRequest):
    s = sessions.get(_check_session(req.session_id))
    qv = get_embedder().embed_one(req.message)
    results = []
    if req.use_files and len(s.store):
        ids = set(req.doc_ids) if req.doc_ids else None
        results += s.store.search(qv, config.TOP_K, ids)
    if req.use_kb and KB is not None:
        results += KB.search(qv, config.TOP_K if not results else 3)
    results = [r for r in results if r[0] >= config.MIN_SCORE]
    results.sort(key=lambda r: r[0], reverse=True)
    return results[: config.TOP_K + 1]


def _sources(results):
    out = []
    for i, (score, c) in enumerate(results, start=1):
        out.append(
            {
                "n": i,
                "source": config.KB_NAME if c.doc_id == "__kb__" else c.source,
                "file": c.source,
                "page": c.page,
                "score": round(score, 3),
                "kind": "kb" if c.doc_id == "__kb__" else "file",
                "text": c.text[:700],
            }
        )
    return out


@app.post("/api/chat")
def chat(req: ChatRequest):
    try:
        results = _retrieve(req)
    except HTTPException:
        raise
    except Exception as exc:
        log.exception("Retrieval failed")
        raise HTTPException(502, f"Search failed: {exc}") from exc

    history = [h.model_dump() for h in req.history]
    sources = _sources(results)

    if not req.stream:
        answer = "".join(stream_answer(req.message, results, history))
        return {"answer": answer, "sources": sources}

    def events():
        yield f"data: {json.dumps({'type': 'sources', 'sources': sources})}\n\n"
        try:
            for token in stream_answer(req.message, results, history):
                yield f"data: {json.dumps({'type': 'token', 'text': token})}\n\n"
        except Exception as exc:  # pragma: no cover
            yield f"data: {json.dumps({'type': 'error', 'message': str(exc)[:300]})}\n\n"
        yield f"data: {json.dumps({'type': 'done'})}\n\n"

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ------------------------------------------------- optional bundled frontend
if config.STATIC_DIR.exists() and (config.STATIC_DIR / "index.html").exists():
    app.mount("/", StaticFiles(directory=str(config.STATIC_DIR), html=True), name="static")
else:

    @app.get("/")
    def root():
        return {"app": config.APP_NAME, "docs": "/docs", "health": "/api/health"}
