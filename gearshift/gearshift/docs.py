"""Load documents (text, markdown or PDF) as numbered lines so every finding can cite doc + page + line."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

_inline_counter = 0
DOC_EXTENSIONS = {".pdf", ".txt", ".md", ".text", ".markdown"}
MAX_BYTES = 25_000_000


@dataclass
class Line:
    no: int                 # 1-based line number across the whole document
    text: str
    page: int | None = None  # PDF page number, if any


@dataclass
class Doc:
    doc_id: str
    path: str | None
    lines: list[Line]
    note: str | None = None  # e.g. "no text layer (scanned PDF?)"

    @property
    def text(self) -> str:
        return "\n".join(ln.text for ln in self.lines)

    def numbered(self, max_chars: int = 60000) -> str:
        """Text with line numbers, used in LLM prompts."""
        out, size = [], 0
        for ln in self.lines:
            row = f"{ln.no:04d}: {ln.text}"
            size += len(row) + 1
            if size > max_chars:
                out.append("[... truncated ...]")
                break
            out.append(row)
        return "\n".join(out)

    def ref(self, line: Line, quote: str | None = None) -> dict:
        r = {"doc": self.doc_id, "line": line.no, "quote": (quote or line.text).strip()}
        if line.page is not None:
            r["page"] = line.page
        return r


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()


def find_quote(doc: Doc, quote: str, line_no: int | None = None) -> Line | None:
    """Return the line that really contains `quote` (whitespace/case-insensitive), else None."""
    q = _norm(quote)
    if not q:
        return None
    if line_no is not None:
        for ln in doc.lines:
            if ln.no == line_no and q in _norm(ln.text):
                return ln
    for ln in doc.lines:
        if q in _norm(ln.text):
            return ln
    return None


def _looks_like_path(s: str) -> bool:
    return "\n" not in s and len(s) < 400 and bool(re.search(r"\.(txt|md|pdf|text|markdown)$", s.strip(), re.I))


def load_doc(source: str, base_dir: str | os.PathLike | None = None, doc_id: str | None = None) -> Doc:
    """`source` is a file path (absolute, or relative to base_dir) or raw document text."""
    global _inline_counter
    if source is None or str(source).strip() == "":
        raise ValueError("empty document source")
    s = str(source)
    candidates = []
    if "\n" not in s and len(s) < 400:
        p = Path(s).expanduser()
        candidates.append(p)
        if base_dir is not None and not p.is_absolute():
            candidates.insert(0, Path(base_dir) / p)
    for p in candidates:
        if p.is_file() and p.suffix.lower() in DOC_EXTENSIONS:  # only document files are ever opened
            if p.stat().st_size > MAX_BYTES:
                raise ValueError(f"document too large (> {MAX_BYTES // 1_000_000} MB): {p.name}")
            return _load_file(p, doc_id or p.name)
    if _looks_like_path(s):
        raise FileNotFoundError(f"document not found: {s}")
    _inline_counter += 1
    lines = [Line(no=i + 1, text=t) for i, t in enumerate(s.splitlines())]
    return Doc(doc_id=doc_id or f"inline-text-{_inline_counter}", path=None, lines=lines)


def _load_file(p: Path, doc_id: str) -> Doc:
    if p.suffix.lower() == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError as e:  # pragma: no cover
            raise RuntimeError("Reading PDFs needs pypdf: pip install pypdf") from e
        reader = PdfReader(str(p))
        lines: list[Line] = []
        n = 0
        for page_no, page in enumerate(reader.pages, start=1):
            txt = page.extract_text() or ""
            for t in txt.splitlines():
                if t.strip():
                    n += 1
                    lines.append(Line(no=n, text=t, page=page_no))
        note = None if lines else "no text layer found (scanned PDF?): a person must read this document"
        return Doc(doc_id=doc_id, path=str(p), lines=lines, note=note)
    text = p.read_text(encoding="utf-8", errors="replace")
    return Doc(doc_id=doc_id, path=str(p), lines=[Line(no=i + 1, text=t) for i, t in enumerate(text.splitlines())])
