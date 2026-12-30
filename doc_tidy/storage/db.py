from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from doc_tidy.models import ActionItem, FileRecord, PlanRun


class StateDB:
    """SQLite state store for scanned files, organize plans, and rollback audit logs."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS runs (
                    run_id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    target_root TEXT NOT NULL,
                    status TEXT NOT NULL,
                    summary_json TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS files (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    src_path TEXT NOT NULL,
                    source_name TEXT NOT NULL,
                    source_type TEXT NOT NULL,
                    size INTEGER NOT NULL,
                    sha256 TEXT NOT NULL,
                    snippet TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS actions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    action_type TEXT NOT NULL,
                    src_path TEXT NOT NULL,
                    dst_path TEXT NOT NULL,
                    category TEXT NOT NULL,
                    confidence REAL NOT NULL,
                    method TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    status TEXT NOT NULL,
                    executed_dst TEXT NOT NULL DEFAULT '',
                    executed_at TEXT NOT NULL DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS llm_cache (
                    cache_key TEXT PRIMARY KEY,
                    response_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS learned_rules (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    keyword TEXT NOT NULL,
                    category TEXT NOT NULL,
                    target_subdir TEXT NOT NULL,
                    match_field TEXT NOT NULL DEFAULT 'any',
                    created_at TEXT NOT NULL
                );
                """
            )

    def create_run(self, run: PlanRun) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO runs (run_id, created_at, target_root, status, summary_json)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    run.run_id,
                    run.created_at,
                    run.target_root,
                    run.status,
                    json.dumps(run.summary, ensure_ascii=False),
                ),
            )

    def save_files(self, run_id: str, files: list[FileRecord]) -> None:
        with self._connect() as conn:
            conn.executemany(
                """
                INSERT INTO files (run_id, src_path, source_name, source_type, size, sha256, snippet)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (run_id, f.path, f.source_name, f.source_type, f.size, f.sha256, f.snippet)
                    for f in files
                ],
            )

    def save_actions(self, actions: list[ActionItem]) -> list[ActionItem]:
        saved: list[ActionItem] = []
        with self._connect() as conn:
            for item in actions:
                cur = conn.execute(
                    """
                    INSERT INTO actions (
                        run_id, action_type, src_path, dst_path, category,
                        confidence, method, reason, status, executed_dst, executed_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        item.run_id,
                        item.action_type,
                        item.src_path,
                        item.dst_path,
                        item.category,
                        item.confidence,
                        item.method,
                        item.reason,
                        item.status,
                        item.executed_dst,
                        item.executed_at,
                    ),
                )
                item.id = int(cur.lastrowid)
                saved.append(item)
        return saved

    def list_runs(self, limit: int = 20) -> list[PlanRun]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM runs ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [
            PlanRun(
                run_id=row["run_id"],
                created_at=row["created_at"],
                target_root=row["target_root"],
                status=row["status"],
                summary=json.loads(row["summary_json"]),
            )
            for row in rows
        ]

    def get_run(self, run_id: str) -> PlanRun | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
        if not row:
            return None
        return PlanRun(
            run_id=row["run_id"],
            created_at=row["created_at"],
            target_root=row["target_root"],
            status=row["status"],
            summary=json.loads(row["summary_json"]),
        )

    def get_actions(self, run_id: str) -> list[ActionItem]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM actions WHERE run_id = ? ORDER BY id ASC",
                (run_id,),
            ).fetchall()
        return [
            ActionItem(
                id=row["id"],
                run_id=row["run_id"],
                action_type=row["action_type"],
                src_path=row["src_path"],
                dst_path=row["dst_path"],
                category=row["category"],
                confidence=row["confidence"],
                method=row["method"],
                reason=row["reason"],
                status=row["status"],
                executed_dst=row["executed_dst"],
                executed_at=row["executed_at"],
            )
            for row in rows
        ]

    def update_action_status(self, action_id: int, status: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE actions SET status = ? WHERE id = ?",
                (status, action_id),
            )
            return cur.rowcount > 0

    def mark_action_executed(self, action_id: int, executed_dst: str, executed_at: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE actions
                SET status = 'executed', executed_dst = ?, executed_at = ?
                WHERE id = ?
                """,
                (executed_dst, executed_at, action_id),
            )

    def mark_action_rolled_back(self, action_id: int) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE actions SET status = 'rolled_back' WHERE id = ?",
                (action_id,),
            )

    def update_run_status(self, run_id: str, status: str, summary: dict[str, Any] | None = None) -> None:
        with self._connect() as conn:
            if summary is not None:
                conn.execute(
                    "UPDATE runs SET status = ?, summary_json = ? WHERE run_id = ?",
                    (status, json.dumps(summary, ensure_ascii=False), run_id),
                )
            else:
                conn.execute(
                    "UPDATE runs SET status = ? WHERE run_id = ?",
                    (status, run_id),
                )

    def get_action(self, action_id: int) -> ActionItem | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM actions WHERE id = ?", (action_id,)).fetchone()
        if not row:
            return None
        return ActionItem(
            id=row["id"],
            run_id=row["run_id"],
            action_type=row["action_type"],
            src_path=row["src_path"],
            dst_path=row["dst_path"],
            category=row["category"],
            confidence=row["confidence"],
            method=row["method"],
            reason=row["reason"],
            status=row["status"],
            executed_dst=row["executed_dst"],
            executed_at=row["executed_at"],
        )

    def reclassify_action(self, action_id: int, category: str, dst_path: str, reason: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE actions
                SET category = ?, dst_path = ?, action_type = 'move',
                    confidence = 1.0, method = 'user_feedback', reason = ?, status = 'approved'
                WHERE id = ?
                """,
                (category, dst_path, reason, action_id),
            )
            return cur.rowcount > 0

    def get_llm_cache(self, cache_key: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT response_json FROM llm_cache WHERE cache_key = ?",
                (cache_key,),
            ).fetchone()
        return json.loads(row["response_json"]) if row else None

    def set_llm_cache(self, cache_key: str, data: dict[str, Any], created_at: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO llm_cache (cache_key, response_json, created_at)
                VALUES (?, ?, ?)
                """,
                (cache_key, json.dumps(data, ensure_ascii=False), created_at),
            )

    def add_learned_rule(
        self,
        keyword: str,
        category: str,
        target_subdir: str,
        created_at: str,
        match_field: str = "any",
    ) -> int:
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO learned_rules (keyword, category, target_subdir, match_field, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (keyword, category, target_subdir, match_field, created_at),
            )
            return int(cur.lastrowid)

    def list_learned_rules(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM learned_rules ORDER BY id DESC").fetchall()
        return [dict(row) for row in rows]
