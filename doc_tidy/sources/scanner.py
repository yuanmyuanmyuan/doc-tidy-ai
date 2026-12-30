from __future__ import annotations

import hashlib
import os
from pathlib import Path

from doc_tidy.extractors.content import extract_snippet
from doc_tidy.models import FileRecord, SourceConfig

IGNORED_DIRS = {
    ".git",
    ".svn",
    "__pycache__",
    "node_modules",
    ".venv",
    "venv",
    "_quarantine",
    "_cloud_staging",
}


def compute_sha256(path: Path, chunk_size: int = 65536) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def scan_sources(sources: list[SourceConfig], max_snippet_chars: int = 1500) -> list[FileRecord]:
    records: list[FileRecord] = []
    seen_paths: set[str] = set()

    for src in sources:
        root = Path(src.path).resolve()
        if not root.exists():
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in IGNORED_DIRS and not d.startswith(".")]
            for fname in filenames:
                if fname.startswith(".") or fname.startswith("~$"):
                    continue
                fpath = Path(dirpath) / fname
                key = str(fpath)
                if key in seen_paths:
                    continue
                seen_paths.add(key)
                try:
                    st = fpath.stat()
                    sha = compute_sha256(fpath)
                    snippet = extract_snippet(fpath, max_chars=max_snippet_chars)
                except OSError:
                    continue
                records.append(
                    FileRecord(
                        path=key,
                        source_name=src.name,
                        source_type=src.source_type,
                        size=st.st_size,
                        mtime=st.st_mtime,
                        ext=fpath.suffix.lower(),
                        sha256=sha,
                        snippet=snippet,
                    )
                )
    return records


def detect_default_chat_dirs() -> dict[str, list[str]]:
    """Read-only helper that checks common Windows WeChat/QQ received-file folders.

    Never accesses encrypted chat databases (.db); only points to plain received-file folders.
    """
    docs = Path.home() / "Documents"
    found: dict[str, list[str]] = {"wechat": [], "qq": []}

    wechat_root = docs / "WeChat Files"
    if wechat_root.exists():
        for p in wechat_root.glob("*/FileStorage/File"):
            if p.is_dir():
                found["wechat"].append(str(p))

    qq_root = docs / "Tencent Files"
    if qq_root.exists():
        for p in qq_root.glob("*/FileRecv"):
            if p.is_dir():
                found["qq"].append(str(p))

    return found
