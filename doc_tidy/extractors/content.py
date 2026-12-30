from __future__ import annotations

import struct
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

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
    ".tex",
}

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}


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


def _read_pptx_file(path: Path, max_chars: int) -> str:
    """Zero-dependency PPTX slide text extraction via stdlib zipfile + XML."""
    try:
        with zipfile.ZipFile(path, "r") as zf:
            slide_names = sorted(
                n for n in zf.namelist() if n.startswith("ppt/slides/slide") and n.endswith(".xml")
            )[:8]
            texts: list[str] = []
            total = 0
            for name in slide_names:
                root = ET.fromstring(zf.read(name))
                for elem in root.iter():
                    if elem.tag.endswith("}t") and elem.text:
                        texts.append(elem.text)
                        total += len(elem.text)
                        if total >= max_chars:
                            return " ".join(texts)[:max_chars].strip()
            return " ".join(texts)[:max_chars].strip()
    except Exception:
        return ""


def _read_xlsx_file(path: Path, max_chars: int) -> str:
    """Zero-dependency XLSX sheet names + sharedStrings extraction."""
    try:
        with zipfile.ZipFile(path, "r") as zf:
            parts: list[str] = []
            if "xl/workbook.xml" in zf.namelist():
                wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
                sheets = [
                    el.attrib["name"]
                    for el in wb_root.iter()
                    if el.tag.endswith("}sheet") and "name" in el.attrib
                ]
                if sheets:
                    parts.append("[工作表] " + ", ".join(sheets))
            if "xl/sharedStrings.xml" in zf.namelist():
                ss_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
                cells: list[str] = []
                total = 0
                for el in ss_root.iter():
                    if el.tag.endswith("}t") and el.text:
                        cells.append(el.text.strip())
                        total += len(el.text)
                        if total >= max_chars:
                            break
                if cells:
                    parts.append(" ".join(cells))
            return " ".join(parts)[:max_chars].strip()
    except Exception:
        return ""


def _read_zip_manifest(path: Path, max_chars: int) -> str:
    """Read inner file listing of a ZIP archive without extracting."""
    try:
        with zipfile.ZipFile(path, "r") as zf:
            names = [n for n in zf.namelist() if not n.endswith("/")][:40]
        if not names:
            return ""
        return ("[ZIP内含文件] " + ", ".join(names))[:max_chars]
    except Exception:
        return ""


def _read_image_features(path: Path) -> tuple[str, dict[str, Any]]:
    """Lightweight stdlib binary header inspection for PNG/JPEG dimensions & EXIF."""
    extra: dict[str, Any] = {}
    try:
        data = path.read_bytes()[:65536]
    except OSError:
        return "", extra

    width = 0
    height = 0
    has_exif = False

    if data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) >= 24:
        width, height = struct.unpack(">II", data[16:24])
    elif data.startswith(b"\xff\xd8"):
        has_exif = b"Exif\x00\x00" in data
        i = 2
        n = len(data)
        while i + 9 < n:
            if data[i] != 0xFF:
                i += 1
                continue
            marker = data[i + 1]
            if marker in (0xC0, 0xC1, 0xC2):
                height, width = struct.unpack(">HH", data[i + 5 : i + 9])
                break
            if marker in (0xD8, 0xD9, 0x01) or (0xD0 <= marker <= 0xD7):
                i += 2
                continue
            if i + 4 > n:
                break
            seg_len = struct.unpack(">H", data[i + 2 : i + 4])[0]
            if seg_len < 2:
                break
            i += 2 + seg_len

    hints: list[str] = []
    if width and height:
        extra["width"] = width
        extra["height"] = height
        hints.append(f"{width}x{height}")
        if (width, height) in ((1920, 1080), (2560, 1440), (3840, 2160), (1440, 900)):
            extra["image_hint"] = "desktop_screenshot"
            hints.append("疑似电脑截图")
        elif height >= width * 1.8 and width >= 720:
            extra["image_hint"] = "mobile_screenshot"
            hints.append("疑似手机截图")

    if has_exif:
        extra["has_exif"] = True
        hints.append("含相机EXIF生活照片")

    snippet = f"[图片元数据] {' '.join(hints)}" if hints else ""
    return snippet, extra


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


def extract_features(path: Path, max_chars: int = 1500) -> tuple[str, dict[str, Any]]:
    ext = path.suffix.lower()
    if ext in TEXT_EXTS:
        return _read_text_file(path, max_chars), {}
    if ext == ".docx":
        return _read_docx_file(path, max_chars), {}
    if ext == ".pptx":
        return _read_pptx_file(path, max_chars), {}
    if ext == ".xlsx":
        return _read_xlsx_file(path, max_chars), {}
    if ext == ".zip":
        return _read_zip_manifest(path, max_chars), {}
    if ext in IMAGE_EXTS:
        return _read_image_features(path)
    if ext == ".pdf":
        return _read_pdf_file(path, max_chars), {}
    return "", {}


def extract_snippet(path: Path, max_chars: int = 1500) -> str:
    snippet, _ = extract_features(path, max_chars=max_chars)
    return snippet
