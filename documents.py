"""Local document handling for profiles: text extraction, cleaning, chunking.

Supported inputs: PDF (pypdf), DOCX (python-docx), TXT, or pasted text.
Everything happens on this machine; no network access is involved.
"""
from __future__ import annotations

import re
from pathlib import Path

import config

SUPPORTED_EXTENSIONS = (".pdf", ".docx", ".txt")

_PAGE_NUMBER_RE = re.compile(
    r"^\s*(?:page\s*)?\d+\s*(?:(?:of|/)\s*\d+)?\s*$", re.IGNORECASE
)
_DASH_NUMBER_RE = re.compile(r"^\s*[-–—]\s*\d+\s*[-–—]\s*$")
_BULLET_RE = re.compile(r"^\s*(?:[-*•·▪○◦‣]|\d+[.)])\s+")
_ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060\ufeff]")
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0e-\x1f\x7f]")
_MULTI_SPACE_RE = re.compile(r"[ \t]+")
_SENTENCE_END = (".", "!", "?", ":", ";")


class DocumentError(RuntimeError):
    """A friendly error for unreadable, empty, scanned or oversized files."""


def extract_from_path(path: str | Path) -> str:
    """Return cleaned text from a PDF, DOCX or TXT file."""
    file_path = Path(path)
    if not file_path.is_file():
        raise DocumentError(f"File not found: {file_path}")

    size_mb = file_path.stat().st_size / (1024 ** 2)
    if size_mb == 0:
        raise DocumentError(f"'{file_path.name}' is empty (0 bytes).")
    if size_mb > config.MAX_UPLOAD_MB:
        raise DocumentError(
            f"'{file_path.name}' is {size_mb:.1f} MB; the limit is "
            f"{config.MAX_UPLOAD_MB} MB. Trim the file and try again."
        )

    suffix = file_path.suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        raise DocumentError(
            f"Unsupported file type '{suffix or file_path.name}'. "
            "Use a PDF, DOCX or TXT file."
        )

    if suffix == ".pdf":
        raw = _extract_pdf(file_path)
    elif suffix == ".docx":
        raw = _extract_docx(file_path)
    else:
        raw = _extract_txt(file_path)

    if len(raw) > config.MAX_EXTRACTED_CHARS:
        raw = raw[: config.MAX_EXTRACTED_CHARS]
    if not raw.strip():
        raise DocumentError(f"No text was found in '{file_path.name}'.")
    return raw


def validate_pasted_text(text: str, *, label: str = "Pasted text") -> str:
    """Apply the same emptiness and size limits to pasted job descriptions."""
    if not text or not text.strip():
        raise DocumentError(f"{label} is empty. Paste the job description first.")
    if len(text.encode("utf-8")) > config.MAX_UPLOAD_MB * 1024 * 1024:
        raise DocumentError(
            f"{label} is larger than the {config.MAX_UPLOAD_MB} MB limit. "
            "Trim it and try again."
        )
    if len(text) > config.MAX_EXTRACTED_CHARS:
        raise DocumentError(
            f"{label} is too long ({len(text):,} characters; limit "
            f"{config.MAX_EXTRACTED_CHARS:,}). Trim it and try again."
        )
    return text


def _extract_pdf(path: Path) -> str:
    from pypdf import PdfReader

    try:
        reader = PdfReader(str(path))
    except Exception as exc:
        raise DocumentError(f"Could not open '{path.name}' as a PDF: {exc}") from exc

    if reader.is_encrypted:
        try:
            unlocked = reader.decrypt("")
        except Exception:
            unlocked = 0
        if not unlocked:
            raise DocumentError(
                f"'{path.name}' is password-protected. Remove the password and try again."
            )

    parts: list[str] = []
    pages_with_text = 0
    try:
        for page in reader.pages:
            text = page.extract_text() or ""
            if text.strip():
                pages_with_text += 1
            parts.append(text)
            if sum(len(part) for part in parts) >= config.MAX_EXTRACTED_CHARS * 2:
                break
    except Exception as exc:
        raise DocumentError(f"Could not read text from '{path.name}': {exc}") from exc

    if pages_with_text == 0:
        raise DocumentError(
            f"No text was found in '{path.name}'. It may be a scanned or "
            "image-only PDF. Upload a text-based PDF, or paste the text instead."
        )
    return "\n".join(parts)


def _extract_docx(path: Path) -> str:
    try:
        from docx import Document

        document = Document(str(path))
    except Exception as exc:
        raise DocumentError(f"Could not open '{path.name}' as a DOCX file: {exc}") from exc

    parts: list[str] = [paragraph.text for paragraph in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if cells:
                parts.append(" | ".join(cells))
    raw = "\n".join(parts)
    if not raw.strip():
        raise DocumentError(
            f"No text was found in '{path.name}'. The document may contain "
            "only images; upload a text-based file or paste the text instead."
        )
    return raw


def _extract_txt(path: Path) -> str:
    data = path.read_bytes()
    for encoding in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            return data.decode(encoding)
        except (UnicodeDecodeError, UnicodeError):
            continue
    return data.decode("utf-8", errors="replace")


# --- cleaning -----------------------------------------------------------

_CHAR_REPLACEMENTS = {
    "\u00a0": " ",
    "\u2018": "'",
    "\u2019": "'",
    "\u201a": ",",
    "\u201c": '"',
    "\u201d": '"',
    "\u2013": "-",
    "\u2014": "-",
    "\u2012": "-",
    "\u2212": "-",
    "\u2022": "-",
    "\u00b7": "-",
    "\u2026": "...",
    "\u00ad": "",
    "\uf0b7": "-",
    "\uf0a7": "-",
    "\u25cf": "-",
    "\u25aa": "-",
    "\ufffd": "",
}


def clean_text(raw: str) -> str:
    """Repair broken line breaks and strip page numbers and odd characters."""
    if not raw:
        return ""
    text = raw.replace("\r\n", "\n").replace("\r", "\n").replace("\f", "\n\n")
    text = _ZERO_WIDTH_RE.sub("", text)
    text = "".join(_CHAR_REPLACEMENTS.get(char, char) for char in text)
    text = _CONTROL_RE.sub("", text)
    # Broken words across a line: "develop-\nment" -> "development".
    text = re.sub(r"(?<=[A-Za-z])-\s*\n\s*(?=[a-z])", "", text)

    paragraphs: list[str] = []
    current: list[str] = []

    def flush() -> None:
        if current:
            paragraph = _MULTI_SPACE_RE.sub(" ", " ".join(current)).strip()
            if paragraph:
                paragraphs.append(paragraph)
            current.clear()

    for raw_line in text.split("\n"):
        line = _MULTI_SPACE_RE.sub(" ", raw_line).strip()
        if not line:
            flush()
            continue
        if _PAGE_NUMBER_RE.match(line) or _DASH_NUMBER_RE.match(line):
            continue
        if not any(char.isalnum() for char in line) and not line.startswith(("-", "*")):
            continue
        if _BULLET_RE.match(line):
            flush()
            current.append(line)
            continue
        if current:
            previous = current[-1]
            if previous.endswith(_SENTENCE_END) or previous.startswith("-"):
                flush()
        current.append(line)

    flush()
    return "\n\n".join(paragraphs).strip()


# --- chunking -----------------------------------------------------------

def chunk_text(
    text: str,
    *,
    words: int | None = None,
    overlap: int | None = None,
) -> list[str]:
    """Split text into ~words-word windows that overlap by `overlap` words."""
    window = max(20, int(words or config.CHUNK_WORDS))
    overlap_words = max(0, min(int(overlap if overlap is not None else config.CHUNK_OVERLAP_WORDS), window - 1))
    tokens = text.split()
    if not tokens:
        return []
    if len(tokens) <= window:
        return [" ".join(tokens)]

    step = window - overlap_words
    chunks: list[str] = []
    start = 0
    while start < len(tokens):
        piece = tokens[start : start + window]
        if not piece:
            break
        chunks.append(" ".join(piece))
        if start + window >= len(tokens):
            break
        start += step
    return chunks
