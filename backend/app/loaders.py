"""Turn uploaded files into plain-text "pages" ready for chunking."""
from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import dataclass
from html.parser import HTMLParser


@dataclass
class Page:
    text: str
    page: int | None = None  # 1-based page / sheet / section number when known


class UnsupportedFile(ValueError):
    pass


SUPPORTED_EXTENSIONS = {
    ".pdf", ".docx", ".txt", ".md", ".markdown", ".csv", ".tsv",
    ".json", ".html", ".htm", ".xlsx", ".pptx", ".log", ".rtf", ".xml",
}


def _decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "utf-16", "latin-1"):
        try:
            text = data.decode(enc)
            if enc == "utf-16" and "\x00" in text:
                continue
            return text
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="ignore")


def _clean(text: str) -> str:
    text = text.replace("\x00", " ")
    text = re.sub(r"[ \t\f\v]+", " ", text)
    text = re.sub(r"\n\s*\n\s*\n+", "\n\n", text)
    return text.strip()


# ---------------------------------------------------------------- per-format
def _pdf(data: bytes) -> list[Page]:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        try:
            reader.decrypt("")
        except Exception as exc:  # pragma: no cover
            raise UnsupportedFile("This PDF is password-protected.") from exc
    pages = []
    for i, p in enumerate(reader.pages, start=1):
        try:
            txt = p.extract_text() or ""
        except Exception:
            txt = ""
        if txt.strip():
            pages.append(Page(_clean(txt), i))
    if not pages:
        raise UnsupportedFile(
            "No selectable text found in this PDF. It may be a scanned image; "
            "please upload a text-based PDF or run OCR first."
        )
    return pages


def _docx(data: bytes) -> list[Page]:
    import docx  # python-docx

    document = docx.Document(io.BytesIO(data))
    parts = [p.text for p in document.paragraphs if p.text.strip()]
    for table in document.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells]
            if any(cells):
                parts.append(" | ".join(cells))
    return [Page(_clean("\n".join(parts)))]


def _pptx(data: bytes) -> list[Page]:
    try:
        from pptx import Presentation
    except ImportError as exc:
        raise UnsupportedFile("PowerPoint support is not installed on this server.") from exc
    prs = Presentation(io.BytesIO(data))
    pages = []
    for i, slide in enumerate(prs.slides, start=1):
        texts = []
        for shape in slide.shapes:
            if getattr(shape, "has_text_frame", False) and shape.text_frame.text.strip():
                texts.append(shape.text_frame.text)
        if texts:
            pages.append(Page(_clean("\n".join(texts)), i))
    return pages


def _xlsx(data: bytes) -> list[Page]:
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    pages = []
    for i, ws in enumerate(wb.worksheets, start=1):
        rows = []
        header = None
        for row in ws.iter_rows(values_only=True):
            vals = ["" if v is None else str(v) for v in row]
            if not any(v.strip() for v in vals):
                continue
            if header is None:
                header = vals
                rows.append(" | ".join(vals))
            else:
                pairs = [f"{h}: {v}" for h, v in zip(header, vals) if v.strip()]
                rows.append("; ".join(pairs) if pairs else " | ".join(vals))
        if rows:
            pages.append(Page(f"Sheet: {ws.title}\n" + "\n".join(rows), i))
    return pages


def _csv(data: bytes, delimiter: str | None = None) -> list[Page]:
    text = _decode(data)
    if delimiter is None:
        try:
            delimiter = csv.Sniffer().sniff(text[:4096]).delimiter
        except csv.Error:
            delimiter = ","
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    rows = list(reader)
    if not rows:
        return []
    header, body = rows[0], rows[1:]
    lines = [" | ".join(header)]
    for r in body:
        pairs = [f"{h}: {v}" for h, v in zip(header, r) if str(v).strip()]
        lines.append("; ".join(pairs))
    return [Page("\n".join(lines))]


class _HTMLText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript"):
            self._skip += 1
        if tag in ("p", "br", "div", "li", "h1", "h2", "h3", "h4", "tr"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def _html(data: bytes) -> list[Page]:
    parser = _HTMLText()
    parser.feed(_decode(data))
    return [Page(_clean("".join(parser.parts)))]


def _json(data: bytes) -> list[Page]:
    try:
        obj = json.loads(_decode(data))
        return [Page(json.dumps(obj, indent=1, ensure_ascii=False))]
    except json.JSONDecodeError:
        return [Page(_clean(_decode(data)))]


def _rtf(data: bytes) -> list[Page]:
    text = _decode(data)
    text = re.sub(r"\\par[d]?", "\n", text)
    text = re.sub(r"\{\\\*[^{}]*\}", "", text)
    text = re.sub(r"\\[a-zA-Z]+-?\d* ?", "", text)
    text = text.replace("{", "").replace("}", "")
    return [Page(_clean(text))]


# ---------------------------------------------------------------- entry point
def extract_pages(filename: str, data: bytes) -> list[Page]:
    name = filename.lower()
    ext = "." + name.rsplit(".", 1)[-1] if "." in name else ""
    if ext not in SUPPORTED_EXTENSIONS:
        raise UnsupportedFile(
            f"Unsupported file type '{ext or filename}'. Supported: "
            + ", ".join(sorted(SUPPORTED_EXTENSIONS))
        )
    if ext == ".pdf":
        pages = _pdf(data)
    elif ext == ".docx":
        pages = _docx(data)
    elif ext == ".pptx":
        pages = _pptx(data)
    elif ext == ".xlsx":
        pages = _xlsx(data)
    elif ext == ".csv":
        pages = _csv(data)
    elif ext == ".tsv":
        pages = _csv(data, delimiter="\t")
    elif ext in (".html", ".htm", ".xml"):
        pages = _html(data)
    elif ext == ".json":
        pages = _json(data)
    elif ext == ".rtf":
        pages = _rtf(data)
    else:
        pages = [Page(_clean(_decode(data)))]

    pages = [p for p in pages if p.text and p.text.strip()]
    if not pages:
        raise UnsupportedFile("The file appears to be empty — no readable text was found.")
    return pages
