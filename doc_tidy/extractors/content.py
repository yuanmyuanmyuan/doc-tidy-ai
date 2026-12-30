from __future__ import annotations

import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

TEXT_EXTS = {
    ".txt",
    ".md",
    ".csv",
    ".json",
    ".yaml",
    ".yml",
    ".py",
    ".log",
    ".html",
    ".htm",
    ".sql",
    ".sh",
    ".ini",
    ".cfg",
    ".xml",
}


def _read_text_file(path: Path, max_chars: int) -> str:
    raw = path.read_bytes()[: max_chars * 4]
    for enc in ("utf-8", "utf-8-sig", "gb18030"):
        try:
            return raw.decode(enc)[:max_chars].strip()
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="ignore")[:max_chars].strip()


def _read_docx_file(path: Path, max_chars: int) -> str:
    """Zero-dependency DOCX text extraction via stdlib zipfile + XML."""
    try:
        with zipfile.ZipFile(path, "r") as zf:
            if "word/document.xml" not in zf.namelist():
                return ""
            xml_bytes = zf.read("word/document.xml")
        root = ET.fromstring(xml_bytes)
        texts: list[str] = []
        total = 0
        for elem in root.iter():
            if elem.tag.endswith("}t") and elem.text:
                texts.append(elem.text)
                total += len(elem.text)
                if total >= max_chars:
                    break
        return " ".join(texts)[:max_chars].strip()
    except Exception:
        return ""


def _read_pdf_file(path: Path, max_chars: int) -> str:
    """Optional PDF snippet extraction via PyMuPDF (fitz) if installed."""
    try:
        import fitz  # type: ignore
    except ImportError:
        return ""

    try:
        doc = fitz.open(str(path))
        parts: list[str] = []
        total = 0
        for page_idx in range(min(3, len(doc))):
            text = doc[page_idx].get_text("text").strip()
            if text:
                parts.append(text)
                total += len(text)
                if total >= max_chars:
                    break
        doc.close()
        return "\n".join(parts)[:max_chars].strip()
    except Exception:
        return ""


def extract_snippet(path: Path, max_chars: int = 1500) -> str:
    ext = path.suffix.lower()
    if ext in TEXT_EXTS:
        return _read_text_file(path, max_chars)
    if ext == ".docx":
        return _read_docx_file(path, max_chars)
    if ext == ".pdf":
        return _read_pdf_file(path, max_chars)
    return ""
