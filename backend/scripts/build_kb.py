"""Build the built-in knowledge base from your own documents.

Put medical PDFs / Word files / text files in a folder, then run:

    pip install -r requirements-local.txt
    python scripts/build_kb.py path/to/books --name "Medical Encyclopedia"

This replaces data/kb. Commit the result and redeploy. Set KB_NAME in your
host's environment variables to the same name so the UI shows it.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import config  # noqa: E402
from app.embeddings import get_embedder  # noqa: E402
from app.kb_io import save_kb  # noqa: E402
from app.loaders import SUPPORTED_EXTENSIONS, UnsupportedFile, extract_pages  # noqa: E402
from app.rag import chunk_text  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("--out", default=str(config.KB_DIR))
    ap.add_argument("--name", default=None, help="Label shown for sources (defaults to file names)")
    args = ap.parse_args()

    chunks: list[dict] = []
    for path in sorted(Path(args.folder).rglob("*")):
        if not path.is_file() or path.suffix.lower() not in SUPPORTED_EXTENSIONS:
            continue
        try:
            pages = extract_pages(path.name, path.read_bytes())
        except UnsupportedFile as exc:
            print(f"skip {path.name}: {exc}")
            continue
        for p in pages:
            for piece in chunk_text(p.text):
                chunks.append({"text": piece, "source": args.name or path.stem, "page": p.page})
        print(f"read {path.name}: {len(pages)} pages")

    if not chunks:
        raise SystemExit("No text found.")
    print(f"Embedding {len(chunks)} chunks…")
    vectors = get_embedder().embed([c["text"] for c in chunks])
    save_kb(Path(args.out), vectors, chunks)
    print(f"Saved knowledge base to {args.out}")


if __name__ == "__main__":
    main()
