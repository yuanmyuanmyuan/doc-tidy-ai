from __future__ import annotations

import uuid
from datetime import datetime
from pathlib import Path

from doc_tidy.classifier.pipeline import HybridClassifier
from doc_tidy.cloud.base import CloudDriveConnector
from doc_tidy.config import AppConfig
from doc_tidy.dedup.engine import run_dedup
from doc_tidy.models import ActionItem, FileRecord, PlanRun, SourceConfig
from doc_tidy.sources.scanner import scan_sources
from doc_tidy.storage.db import StateDB


def _validate_no_overlap(sources: list[SourceConfig], target_path: Path) -> None:
    """Prevent infinite recursion or self-scanning by rejecting overlapping source/target dirs."""
    for src in sources:
        src_p = Path(src.path).resolve()
        if src_p == target_path:
            raise ValueError(f"输出目录不能与输入目录相同：{src_p}")
        if target_path in src_p.parents:
            raise ValueError(f"输入目录不能位于输出目录内部：{src_p} in {target_path}")
        if src_p in target_path.parents:
            raise ValueError(f"输出目录不能位于输入目录内部：{target_path} in {src_p}")


def _render_markdown_report(run: PlanRun, actions: list[ActionItem], protected_projects: list[str]) -> str:
    s = run.summary
    lines = [
        f"# 文档整理建议报告（{run.run_id}）",
        "",
        f"- 生成时间：{run.created_at}",
        f"- 目标归档目录：`{run.target_root}`",
        f"- 扫描文件总数：**{s.get('total_files', 0)}**",
        f"- 自动保护工程目录数：**{s.get('protected_projects', 0)}**",
        f"- 精确重复（建议移入隔离区）：**{s.get('exact_dup_count', 0)}**（可释放约 {s.get('reclaimable_kb', 0)} KB）",
        f"- 近似重复（待人工确认）：**{s.get('near_dup_count', 0)}**",
        f"- 自动归档建议（高置信度）：**{s.get('auto_move_count', 0)}**",
        f"- 待人工审核建议：**{s.get('review_count', 0)}**（人工审核占比：**{s.get('review_rate_pct', 0)}%**）",
        "",
        "> 说明：本次 `plan` 为只读 Dry-Run，未移动或删除任何原始文件。确认无误后可通过 CLI `apply` 或 Web 界面执行，并随时支持 `rollback` 一键回滚。",
        "",
    ]
    if protected_projects:
        lines.append("## 已自动跳过保护的工程/笔记库目录")
        lines.append("")
        for p in protected_projects:
            lines.append(f"- `{p}`")
        lines.append("")

    lines.extend(
        [
            "## 操作建议明细",
            "",
            "| ID | 类型 | 分类 | 置信度 | 方式 | 原文件 | 建议目标 | 说明 |",
            "|---:|---|---|---:|---|---|---|---|",
        ]
    )
    for act in actions:
        src_name = Path(act.src_path).name
        dst_rel = act.dst_path
        try:
            dst_rel = str(Path(act.dst_path).relative_to(Path(run.target_root)))
        except ValueError:
            pass
        lines.append(
            f"| {act.id} | `{act.action_type}` | {act.category} | {act.confidence:.2f} | "
            f"{act.method} | `{src_name}` | `{dst_rel}` | {act.reason} |"
        )
    lines.append("")
    return "\n".join(lines)


def create_plan(
    db: StateDB,
    config: AppConfig,
    sources: list[SourceConfig],
    target_root: str | Path,
    cloud_connector: CloudDriveConnector | None = None,
    cloud_remote_dir: str = "/",
    report_dir: str | Path | None = None,
) -> tuple[PlanRun, list[ActionItem], Path]:
    """Run scan -> optional cloud download -> dedup -> 4-stage classify -> save Dry-Run plan & report."""
    target_path = Path(target_root).resolve()
    _validate_no_overlap(sources, target_path)

    run_id = f"run_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
    all_sources = list(sources)

    cloud_downloaded = 0
    if cloud_connector is not None:
        staging_dir = target_path / "_cloud_staging" / run_id
        downloaded = cloud_connector.download_to_local(cloud_remote_dir, staging_dir)
        cloud_downloaded = len(downloaded)
        if downloaded:
            all_sources.append(
                SourceConfig(
                    name="cloud_staging",
                    path=str(staging_dir),
                    source_type="cloud_staging",
                )
            )

    protected_projects: list[str] = []
    records = scan_sources(
        all_sources,
        max_snippet_chars=max(1500, config.llm.max_snippet_chars),
        project_markers=config.project_markers,
        protected_projects=protected_projects,
    )
    dedup = run_dedup(records, near_dup_threshold=config.near_dup_threshold)

    exact_dup_map: dict[str, str] = {}
    for canonical, dups in dedup.exact_duplicates.items():
        for d in dups:
            exact_dup_map[d] = canonical

    near_dup_map: dict[str, tuple[str, float]] = {}
    for keep_p, dup_p, sim in dedup.near_duplicates:
        near_dup_map[dup_p] = (keep_p, sim)

    non_dup_records: list[FileRecord] = [
        r for r in records if r.path not in exact_dup_map and r.path not in near_dup_map
    ]
    classifier = HybridClassifier(config, db=db)
    cls_map = classifier.classify_all(non_dup_records, db=db)

    actions: list[ActionItem] = []
    reclaimable_bytes = 0
    auto_move_count = 0
    review_count = 0

    for rec in records:
        if rec.path in exact_dup_map:
            canonical = exact_dup_map[rec.path]
            reclaimable_bytes += rec.size
            quarantine_dst = target_path / config.quarantine_dir / run_id / Path(rec.path).name
            actions.append(
                ActionItem(
                    id=None,
                    run_id=run_id,
                    action_type="quarantine_dup",
                    src_path=rec.path,
                    dst_path=str(quarantine_dst),
                    category="精确重复文件",
                    confidence=1.0,
                    method="sha256",
                    reason=f"与 `{Path(canonical).name}` SHA-256 完全一致，建议移入隔离区",
                    status="pending",
                )
            )
            continue

        if rec.path in near_dup_map:
            keep_p, sim = near_dup_map[rec.path]
            quarantine_dst = target_path / config.quarantine_dir / run_id / "near_dup" / Path(rec.path).name
            review_count += 1
            actions.append(
                ActionItem(
                    id=None,
                    run_id=run_id,
                    action_type="review",
                    src_path=rec.path,
                    dst_path=str(quarantine_dst),
                    category="近似重复候选",
                    confidence=sim,
                    method="near_dup",
                    reason=f"与 `{Path(keep_p).name}` 文本相似度 {sim:.2f}，请人工确认是否隔离",
                    status="pending",
                )
            )
            continue

        cls = cls_map[rec.path]
        dst = target_path / cls.target_subdir / cls.suggested_name
        if cls.confidence >= config.confidence_threshold:
            auto_move_count += 1
            action_type = "move"
        else:
            review_count += 1
            action_type = "review"

        actions.append(
            ActionItem(
                id=None,
                run_id=run_id,
                action_type=action_type,
                src_path=rec.path,
                dst_path=str(dst),
                category=cls.category,
                confidence=cls.confidence,
                method=cls.method,
                reason=cls.reason,
                status="pending",
            )
        )

    total = len(records)
    review_rate_pct = round((review_count / total) * 100, 1) if total else 0.0
    summary = {
        "total_files": total,
        "protected_projects": len(protected_projects),
        "cloud_downloaded": cloud_downloaded,
        "exact_dup_count": len(exact_dup_map),
        "near_dup_count": len(near_dup_map),
        "auto_move_count": auto_move_count,
        "review_count": review_count,
        "review_rate_pct": review_rate_pct,
        "reclaimable_kb": round(reclaimable_bytes / 1024, 2),
    }

    run = PlanRun(
        run_id=run_id,
        created_at=datetime.now().isoformat(timespec="seconds"),
        target_root=str(target_path),
        status="planned",
        summary=summary,
    )
    db.create_run(run)
    db.save_files(run_id, records)
    saved_actions = db.save_actions(actions)

    out_report_dir = Path(report_dir) if report_dir else target_path / "_reports"
    out_report_dir.mkdir(parents=True, exist_ok=True)
    report_path = out_report_dir / f"report_{run_id}.md"
    report_path.write_text(_render_markdown_report(run, saved_actions, protected_projects), encoding="utf-8")

    return run, saved_actions, report_path
