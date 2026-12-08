---
title: MediRAG API
emoji: 🩺
colorFrom: green
colorTo: blue
sdk: docker
app_port: 7860
pinned: false
license: mit
short_description: RAG chatbot API — upload files and ask questions
---

# MediRAG — backend API

FastAPI server for the MediRAG chatbot. It also serves the chat UI at `/`, so this
folder on its own is a complete, working app.

> The block at the top of this file is the Hugging Face Spaces configuration — keep it.

## Endpoints

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | Status, model names, limits |
| POST | `/api/upload` | `multipart/form-data`: `session_id`, `files` (one or more) |
| GET | `/api/documents?session_id=…` | Files uploaded in this session |
| DELETE | `/api/documents/{id}?session_id=…` | Remove a file |
| DELETE | `/api/session/{id}` | Forget a session |
| POST | `/api/chat` | JSON `{session_id, message, history, use_files, use_kb, doc_ids, stream}` → Server-Sent Events |
| GET | `/docs` | Interactive API docs |

## Run locally

```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements-local.txt                  # or requirements.txt + EMBEDDING_MODE=api
cp .env.example .env                                   # then paste your HF_TOKEN
uvicorn app.main:app --reload --port 7860
```

Open http://localhost:7860.

## Knowledge base

`data/kb/` holds the built-in knowledge base, converted from the original `db_faiss`
index. To use your own documents instead:

```bash
python scripts/build_kb.py path/to/medical_pdfs --name "Medical Library"
```

To convert another LangChain FAISS folder: `python scripts/convert_faiss.py path/to/db_faiss data/kb`.
Set `KB_ENABLED=false` to use uploaded files only.
