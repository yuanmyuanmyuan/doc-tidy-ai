from __future__ import annotations

import hashlib
import os
from pathlib import Path

from doc_tidy.config import DEFAULT_PROJECT_MARKERS
from doc_tidy.extractors.content import extract_features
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
    "_reports",
}

IGNORED_EXTS = {".crdownload", ".part", ".tmp", ".downloading", ".lnk"}
IGNORED_FILENAMES = {"thumbs.db", "desktop.ini", ".ds_store"}


def compute_sha256(path: Path, chunk_size: int = 65536) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _is_project_dir(dirpath: Path, dirnames: list[str], filenames: list[str], markers: set[str]) -> bool:
    entries = set(dirnames) | set(filenames)
    if entries & markers:
        return True
    return False


def scan_sources(
    sources: list[SourceConfig],
    max_snippet_chars: int = 1500,
    project_markers: list[str] | None = None,
    protected_projects: list[str] | None = None,
) -> list[FileRecord]:
    records: list[FileRecord] = []
    seen_paths: set[str] = set()
    marker_set = set(project_markers if project_markers is not None else DEFAULT_PROJECT_MARKERS)

    for src in sources:
        root = Path(src.path).resolve()
        if not root.exists():
            continue
        for dirpath_str, dirnames, filenames in os.walk(root, followlinks=False):
            dirpath = Path(dirpath_str)

            # Protect complete code/notes project trees from ever being split apart
            if dirpath != root and _is_project_dir(dirpath, dirnames, filenames, marker_set):
                if protected_projects is not None:
                    protected_projects.append(str(dirpath))
                dirnames.clear()
                continue

            dirnames[:] = [
                d
                for d in dirnames
                if d not in IGNORED_DIRS and not d.startswith(".") and not (dirpath / d).is_symlink()
            ]

            rel_parent = ""
            try:
                rel = dirpath.relative_to(root)
                rel_parent = "" if str(rel) == "." else rel.as_posix()
            except ValueError:
                rel_parent = ""

            for fname in filenames:
                lower_name = fname.lower()
                if (
                    fname.startswith(".")
                    or fname.startswith("~$")
                    or lower_name in IGNORED_FILENAMES
                ):
                    continue
                fpath = dirpath / fname
                if fpath.is_symlink():
                    continue
                ext = fpath.suffix.lower()
                if ext in IGNORED_EXTS:
                    continue

                key = str(fpath)
                if key in seen_paths:
                    continue
                seen_paths.add(key)
                try:
                    st = fpath.stat()
                    sha = compute_sha256(fpath)
                    snippet, extra = extract_features(fpath, max_chars=max_snippet_chars)
                except OSError:
                    continue

                extra["parent_dirs"] = rel_parent
                records.append(
                    FileRecord(
                        path=key,
                        source_name=src.name,
                        source_type=src.source_type,
                        size=st.st_size,
                        mtime=st.st_mtime,
                        ext=ext,
                        sha256=sha,
                        snippet=snippet,
                        extra=extra,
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
