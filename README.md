# MediRAG — AI Medical Chatbot with RAG

Upload any document (PDF, Word, Excel, PowerPoint, CSV, TXT, Markdown, HTML, JSON) and
chat with it. Answers stream in live and cite the exact passages they came from. A
built-in knowledge base (converted from your original `db_faiss`) is also searchable.

```
medical-rag-chatbot/
├── backend/            FastAPI API (also serves the UI)  → Hugging Face Spaces or Render
│   ├── app/            main.py · rag.py · loaders.py · embeddings.py · llm.py · config.py
│   ├── data/kb/        built-in knowledge base (text files, no Git LFS needed)
│   ├── scripts/        build_kb.py · convert_faiss.py
│   ├── static/         copy of the UI (used when the backend serves the frontend)
│   ├── Dockerfile      Hugging Face Spaces (Docker SDK)
│   └── requirements*.txt
├── frontend/           static responsive UI, no framework  → Vercel
│   ├── index.html · styles.css · app.js · config.js
│   └── vercel.json
└── render.yaml         one-click Render Blueprint for the backend
```

## How it works

1. **Upload** → text is extracted (pypdf, python-docx, openpyxl, python-pptx…), split
   into ~900-character chunks with overlap, and embedded with
   `sentence-transformers/all-MiniLM-L6-v2` (the same model as your original index).
2. **Ask** → the question is embedded, the closest chunks from *your files* and/or the
   *knowledge base* are retrieved by cosine similarity.
3. **Answer** → the chunks and recent chat history go to a chat model on Hugging Face
   (default `Qwen/Qwen2.5-7B-Instruct`), which streams back a cited answer.

Each browser gets its own private session; files are kept in server memory for 3 hours
of inactivity (`SESSION_TTL_MINUTES`) and are lost on a server restart.

---

## Step 0 — Get a Hugging Face token (required)

1. Go to https://huggingface.co/settings/tokens → **Create new token**.
2. Choose **Fine-grained** and tick **"Make calls to Inference Providers"**
   (or choose a **Read** token).
3. Copy it (`hf_…`). You'll paste it as the `HF_TOKEN` secret below.

Without a token the app still runs, but it shows the matching passages instead of
AI-written answers.

---

## Recommended setup: backend on Hugging Face Spaces + frontend on Vercel

### 1. Backend → Hugging Face Spaces (free, 16 GB RAM)

1. https://huggingface.co/new-space → name it e.g. `medirag-api` → **SDK: Docker** →
   template **Blank** → hardware **CPU basic (free)** → Create.
2. Upload the **contents of the `backend/` folder** (not the folder itself) to the Space:
   - Web: **Files → Add file → Upload files**, drag everything in from `backend/`
     (including `app/`, `data/`, `static/`, `scripts/`, `Dockerfile`, `README.md`), or
   - Git:
     ```bash
     git clone https://huggingface.co/spaces/<your-username>/medirag-api
     cp -r backend/. medirag-api/
     cd medirag-api && git add . && git commit -m "Deploy MediRAG" && git push
     ```
3. Space **Settings → Variables and secrets → New secret**: `HF_TOKEN` = your token.
4. Wait for the build (~5–8 min the first time). Your API URL is
   `https://<your-username>-medirag-api.hf.space` (test it: add `/api/health`).

The Space already serves the full UI at that URL, so you can stop here if you like.

### 2. Frontend → Vercel

1. Push this whole project to a GitHub repository.
2. https://vercel.com/new → import the repo.
3. **Root Directory: `frontend`** · Framework Preset: **Other** (build settings come from `vercel.json`).
4. **Environment Variables**: `API_BASE_URL` = your backend URL
   (e.g. `https://<your-username>-medirag-api.hf.space`, no trailing slash).
5. Deploy. Optional: restrict the backend to your site by setting
   `ALLOWED_ORIGINS=https://your-app.vercel.app` on the backend.

No GitHub? Edit `frontend/config.js`, put your backend URL in `API_BASE_URL`, then run
`npx vercel` inside `frontend/`.

---

## Alternative: backend on Render

1. Push the project to GitHub.
2. Render dashboard → **New → Blueprint** → select the repo. `render.yaml` creates the
   `medirag-api` web service (root directory `backend`).
3. Paste your `HF_TOKEN` when asked → **Apply**.
4. Your API is at `https://medirag-api.onrender.com` (it also serves the UI).
   Use it as `API_BASE_URL` on Vercel.

Notes for Render's free plan: the instance has 512 MB RAM, so embeddings use the Hugging
Face API (`EMBEDDING_MODE=api`) instead of running locally. It also sleeps after 15
minutes idle; the first request then takes about a minute (the UI shows "Waking up server…").

---

## Configuration (environment variables)

| Variable | Default | Meaning |
|---|---|---|
| `HF_TOKEN` | — | Hugging Face token (**required** for AI answers) |
| `LLM_MODEL` | `Qwen/Qwen2.5-7B-Instruct` | Any chat model available on HF Inference Providers, e.g. `meta-llama/Llama-3.1-8B-Instruct` (accept its licence first), `mistralai/Mistral-7B-Instruct-v0.3` |
| `LLM_PROVIDER` | `auto` | Inference provider (`auto`, `hf-inference`, `together`, `novita`…) |
| `EMBEDDING_MODE` | `auto` | `local` (sentence-transformers in the container), `api` (HF API) |
| `ALLOWED_ORIGINS` | `*` | Comma-separated frontend URLs allowed to call the API |
| `KB_ENABLED` / `KB_NAME` | `true` / `Built-in knowledge base` | Built-in knowledge base on/off and its label |
| `MAX_UPLOAD_MB` | `20` | Max size per file |
| `MAX_FILES_PER_SESSION` | `10` | Max files per user session |
| `SESSION_TTL_MINUTES` | `180` | Forget idle sessions after this long |
| `TOP_K` | `5` | Passages retrieved per question |

## About the built-in knowledge base

Your original `db_faiss` index contains **"Python for Data Analysis" (Wes McKinney)**,
not medical material; it was converted as-is. For a real medical knowledge base, put
medical PDFs in a folder and run (inside `backend/`):

```bash
pip install -r requirements-local.txt
python scripts/build_kb.py path/to/medical_pdfs --name "Gale Encyclopedia of Medicine"
```

Then redeploy and set `KB_NAME` to the same name. Only use documents you have the right
to distribute. To skip the knowledge base, set `KB_ENABLED=false`.

## Run everything locally

```bash
cd backend
pip install -r requirements-local.txt
cp .env.example .env        # add HF_TOKEN
uvicorn app.main:app --reload --port 7860
# open http://localhost:7860
```

To run the standalone frontend against it: set `API_BASE_URL: "http://localhost:7860"`
in `frontend/config.js`, then `cd frontend && npx serve -l 5500 .`

## Check an answer against its source

Try a short test document with two similar dates and ask which one is the deadline.
Open the cited passage and check that it names the right event. Then ask about an
event the document never mentions. The assistant should flag missing evidence.
For a repeatable review, see [how to test RAG answers and citations](https://aneeqorax.site/blog/test-rag-chatbot-answers/).

## Troubleshooting

- **"Server unreachable"**: check `API_BASE_URL` (no trailing slash) and open
  `<backend>/api/health` in a browser.
- **Answers are passages only / "no HF_TOKEN"**: set the `HF_TOKEN` secret and restart the
  Space or service.
- **Model errors (403/404)**: the model may be gated or not served by a provider; pick
  another `LLM_MODEL`, or accept the model's licence on its Hugging Face page.
- **Scanned PDFs**: these contain images, not text. Run OCR first (e.g. in Adobe or
  `ocrmypdf`).
- **Changed the UI?** Copy `frontend/{index.html,styles.css,app.js,favicon.svg}` into
  `backend/static/` so the backend-served version matches.

> ⚕️ MediRAG provides educational information only and is not a substitute for advice
> from a qualified healthcare professional.
