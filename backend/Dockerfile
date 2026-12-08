# Hugging Face Spaces (Docker SDK) — also works on Render, Railway, Fly.io, etc.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

# Spaces run containers as user 1000
RUN useradd -m -u 1000 user
ENV HOME=/home/user \
    PATH=/home/user/.local/bin:$PATH \
    HF_HOME=/home/user/.cache/huggingface \
    EMBEDDING_MODE=local \
    PORT=7860

WORKDIR /home/user/app

COPY --chown=user requirements.txt requirements-local.txt ./
RUN pip install torch --index-url https://download.pytorch.org/whl/cpu && \
    pip install -r requirements-local.txt

USER user
# Download the embedding model at build time so the first request is fast
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('sentence-transformers/all-MiniLM-L6-v2')"

COPY --chown=user . .

EXPOSE 7860
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-7860} --proxy-headers --forwarded-allow-ips='*'"]
