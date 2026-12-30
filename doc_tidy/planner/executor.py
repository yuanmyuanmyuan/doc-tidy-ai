from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

from doc_tidy.storage.db import StateDB


def _unique_destination(dst: Path) -> Path:
    if not dst.exists():
        return dst
    stem = dst.stem
    suffix = dst.suffix
    parent = dst.parent
    idx = 1
    while True:
        candidate = parent / f"{stem} ({idx}){suffix}"
        if not candidate.exists():
            return candidate
        idx += 1


def apply_run(db: StateDB, run_id: str, include_unapproved_review: bool = False) -> dict[str, Any]:
    """Execute approved / high-confidence actions safely with collision handling."""
    run = db.get_run(run_id)
    if run is None:
        raise ValueError(f"Run not found: {run_id}")

    actions = db.get_actions(run_id)
    executed = 0
    skipped = 0
    failed = 0

    for act in actions:
        if act.id is None or act.status in ("executed", "rejected", "rolled_back"):
            skipped += 1
            continue
        if act.action_type == "skip":
            skipped += 1
            continue
        if act.action_type == "review" and act.status != "approved" and not include_unapproved_review:
            skipped += 1
            continue

        src = Path(act.src_path)
        if not src.exists():
            db.update_action_status(act.id, "failed")
            failed += 1
            continue

        dst = _unique_destination(Path(act.dst_path))
        dst.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.move(str(src), str(dst))
            db.mark_action_executed(
                act.id,
                executed_dst=str(dst),
                executed_at=datetime.now().isoformat(timespec="seconds"),
            )
            executed += 1
        except OSError:
            db.update_action_status(act.id, "failed")
            failed += 1

    db.update_run_status(run_id, "applied")
    return {"run_id": run_id, "executed": executed, "skipped": skipped, "failed": failed}


def rollback_run(db: StateDB, run_id: str) -> dict[str, Any]:
    """Restore all executed actions in reverse order back to their original paths."""
    run = db.get_run(run_id)
    if run is None:
        raise ValueError(f"Run not found: {run_id}")

    actions = db.get_actions(run_id)
    restored = 0
    missing = 0

    for act in reversed(actions):
        if act.id is None or act.status != "executed" or not act.executed_dst:
            continue
        cur_path = Path(act.executed_dst)
        orig_path = Path(act.src_path)
        if not cur_path.exists():
            missing += 1
            continue
        orig_path.parent.mkdir(parents=True, exist_ok=True)
        target = _unique_destination(orig_path) if orig_path.exists() else orig_path
        shutil.move(str(cur_path), str(target))
        db.mark_action_rolled_back(act.id)
        restored += 1

    db.update_run_status(run_id, "rolled_back")
    return {"run_id": run_id, "restored": restored, "missing": missing}
