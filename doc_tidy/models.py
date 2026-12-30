from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class SourceConfig:
    name: str
    path: str
    source_type: str = "local"  # local | wechat | qq | chat_export | cloud_staging


@dataclass
class FileRecord:
    path: str
    source_name: str
    source_type: str
    size: int
    mtime: float
    ext: str
    sha256: str
    snippet: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class DedupResult:
    # canonical_path -> list of exact duplicate paths
    exact_duplicates: dict[str, list[str]] = field(default_factory=dict)
    # list of (keep_path, dup_path, similarity)
    near_duplicates: list[tuple[str, str, float]] = field(default_factory=list)


@dataclass
class ClassificationResult:
    category: str
    target_subdir: str
    suggested_name: str
    tags: list[str] = field(default_factory=list)
    confidence: float = 0.0
    method: str = "fallback"  # rule | llm | fallback
    reason: str = ""


@dataclass
class ActionItem:
    id: int | None
    run_id: str
    action_type: str  # move | quarantine_dup | review | skip
    src_path: str
    dst_path: str
    category: str
    confidence: float
    method: str
    reason: str
    status: str = "pending"  # pending | approved | rejected | executed | rolled_back | failed
    executed_dst: str = ""
    executed_at: str = ""


@dataclass
class PlanRun:
    run_id: str
    created_at: str
    target_root: str
    status: str  # planned | applied | rolled_back
    summary: dict[str, Any] = field(default_factory=dict)
