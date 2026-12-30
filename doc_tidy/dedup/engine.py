from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path

from doc_tidy.models import DedupResult, FileRecord

SOURCE_PRIORITY = {
    "local": 0,
    "cloud_staging": 1,
    "chat_export": 2,
    "wechat": 3,
    "qq": 4,
}


def _canonical_sort_key(rec: FileRecord) -> tuple[int, int, float, str]:
    # Prefer local > cloud > chat > wechat > qq, then shorter filename, then newer mtime
    return (
        SOURCE_PRIORITY.get(rec.source_type, 9),
        len(Path(rec.path).name),
        -rec.mtime,
        rec.path,
    )


def _shingles(text: str, k: int = 3) -> set[str]:
    norm = re.sub(r"\s+", "", text.lower())
    if len(norm) < k:
        return {norm} if norm else set()
    return {norm[i : i + k] for i in range(len(norm) - k + 1)}


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    union = len(a | b)
    return inter / union if union else 0.0


def run_dedup(records: list[FileRecord], near_dup_threshold: float = 0.85) -> DedupResult:
    """Two-stage deduplication:
    L1: Exact (size, sha256) deduplication.
    L2: Lightweight text-shingle Jaccard near-duplicate detection.
    """
    result = DedupResult()

    # L1: Exact duplicates
    groups: dict[tuple[int, str], list[FileRecord]] = defaultdict(list)
    for rec in records:
        groups[(rec.size, rec.sha256)].append(rec)

    survivors: list[FileRecord] = []
    for _, group in groups.items():
        group.sort(key=_canonical_sort_key)
        canonical = group[0]
        survivors.append(canonical)
        if len(group) > 1:
            result.exact_duplicates[canonical.path] = [g.path for g in group[1:]]

    # L2: Near-duplicate detection on text-bearing survivors
    text_candidates: list[tuple[FileRecord, set[str]]] = []
    for rec in survivors:
        if len(rec.snippet.strip()) >= 60:
            text_candidates.append((rec, _shingles(rec.snippet)))

    flagged_near: set[str] = set()
    for i in range(len(text_candidates)):
        rec_a, sh_a = text_candidates[i]
        if rec_a.path in flagged_near:
            continue
        for j in range(i + 1, len(text_candidates)):
            rec_b, sh_b = text_candidates[j]
            if rec_b.path in flagged_near:
                continue
            sim = _jaccard(sh_a, sh_b)
            if sim >= near_dup_threshold:
                # Keep the higher-priority / larger / newer file
                pair = sorted([rec_a, rec_b], key=_canonical_sort_key)
                keep, dup = pair[0], pair[1]
                flagged_near.add(dup.path)
                result.near_duplicates.append((keep.path, dup.path, round(sim, 3)))

    return result
