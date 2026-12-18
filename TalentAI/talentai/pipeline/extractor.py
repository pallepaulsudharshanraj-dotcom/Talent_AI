"""Multi-format resume text extraction using PyPDF2, python-docx, and UTF-8 text."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import List

from docx import Document
from PyPDF2 import PdfReader


class ExtractionError(Exception):
    """Raised when a resume file cannot be read or contains no extractable text."""


@dataclass
class ExtractionResult:
    """Structured output from the multi-format text extraction stage."""

    text: str
    file_format: str
    page_count: int
    word_count: int
    char_count: int
    warnings: List[str] = field(default_factory=list)


def _extract_pdf(file_path: Path) -> tuple[str, int, List[str]]:
    warnings: List[str] = []
    try:
        reader = PdfReader(str(file_path))
    except Exception as exc:
        raise ExtractionError(f"Failed to read PDF file: {exc}") from exc

    pages_text: List[str] = []
    for idx, page in enumerate(reader.pages):
        try:
            page_text = page.extract_text() or ""
        except Exception as exc:
            warnings.append(f"Page {idx + 1} extraction warning: {exc}")
            page_text = ""
        if page_text.strip():
            pages_text.append(page_text)

    combined = "\n".join(pages_text).strip()
    if not combined:
        raise ExtractionError("No readable text found in PDF document.")
    return combined, len(reader.pages), warnings


def _extract_docx(file_path: Path) -> tuple[str, int, List[str]]:
    warnings: List[str] = []
    try:
        doc = Document(str(file_path))
    except Exception as exc:
        raise ExtractionError(f"Failed to read DOCX file: {exc}") from exc

    chunks: List[str] = []
    for para in doc.paragraphs:
        if para.text and para.text.strip():
            chunks.append(para.text.strip())

    # Include table cells because many resume templates arrange sections in tables.
    for table in doc.tables:
        for row in table.rows:
            row_values = [cell.text.strip() for cell in row.cells if cell.text and cell.text.strip()]
            if row_values:
                chunks.append(" | ".join(dict.fromkeys(row_values)))

    combined = "\n".join(chunks).strip()
    if not combined:
        raise ExtractionError("No readable text found in DOCX document.")

    estimated_pages = max(1, (len(combined.split()) + 449) // 450)
    return combined, estimated_pages, warnings


def _extract_txt(file_path: Path) -> tuple[str, int, List[str]]:
    warnings: List[str] = []
    raw_bytes = file_path.read_bytes()
    if not raw_bytes.strip():
        raise ExtractionError("Uploaded text file is empty.")

    decoded = None
    for encoding in ("utf-8", "utf-8-sig", "utf-16", "latin-1"):
        try:
            decoded = raw_bytes.decode(encoding)
            if encoding != "utf-8":
                warnings.append(f"Decoded plain text using {encoding} fallback.")
            break
        except UnicodeDecodeError:
            continue

    if decoded is None or not decoded.strip():
        raise ExtractionError("Unable to decode plain-text resume.")

    text = decoded.strip()
    estimated_pages = max(1, (len(text.split()) + 449) // 450)
    return text, estimated_pages, warnings


_EXTRACTORS = {
    ".pdf": ("pdf", _extract_pdf),
    ".docx": ("docx", _extract_docx),
    ".txt": ("txt", _extract_txt),
}


def extract_text(file_path: str | Path) -> ExtractionResult:
    """Extract normalized text and metadata from PDF, DOCX, or TXT resumes."""
    path = Path(file_path)
    if not path.exists() or not path.is_file():
        raise ExtractionError(f"Resume file not found: {path.name}")

    suffix = path.suffix.lower()
    if suffix not in _EXTRACTORS:
        raise ExtractionError(f"Unsupported file format '{suffix}'. Allowed: .pdf, .docx, .txt")

    file_format, extractor_fn = _EXTRACTORS[suffix]
    text, page_count, warnings = extractor_fn(path)

    normalized = "\n".join(line.rstrip() for line in text.splitlines()).strip()
    words = normalized.split()
    return ExtractionResult(
        text=normalized,
        file_format=file_format,
        page_count=page_count,
        word_count=len(words),
        char_count=len(normalized),
        warnings=warnings,
    )
