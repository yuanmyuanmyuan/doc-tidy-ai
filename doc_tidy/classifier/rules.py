from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from doc_tidy.config import AppConfig
from doc_tidy.models import ClassificationResult, FileRecord

# Orthogonal multi-signal weights:
# Domain signals (source_type / path / name / content) outweigh raw extension signal
# so e.g. "发票截图.png" cleanly wins "财务与票据" over generic image/screenshot signals.
W_SOURCE = 0.65
W_PATH = 0.45
W_NAME = 0.55
W_CONTENT = 0.55
W_EXT = 0.35


class RuleClassifier:
    """Tier-1 weighted multi-signal rule engine + user-learned rules."""

    def __init__(self, config: AppConfig, learned_rules: list[dict[str, Any]] | None = None) -> None:
        self.config = config
        self.rules = sorted(config.rules, key=lambda r: r.priority)
        self.learned_rules = learned_rules or []

    def _match_learned(self, rec: FileRecord) -> ClassificationResult | None:
        fname = Path(rec.path).name
        parent_dirs = str(rec.extra.get("parent_dirs", ""))
        haystack_any = f"{parent_dirs} {fname} {rec.snippet}".lower()

        for lr in self.learned_rules:
            kw = str(lr.get("keyword", "")).strip().lower()
            if not kw:
                continue
            field = str(lr.get("match_field", "any"))
            if field == "name" and kw in fname.lower():
                matched = True
            elif field == "path" and kw in parent_dirs.lower():
                matched = True
            elif field == "content" and kw in rec.snippet.lower():
                matched = True
            else:
                matched = kw in haystack_any

            if matched:
                return ClassificationResult(
                    category=str(lr["category"]),
                    target_subdir=str(lr["target_subdir"]),
                    suggested_name=fname,
                    tags=[str(lr["category"]), "learned_rule"],
                    confidence=0.95,
                    method="learned_rule",
                    reason=f"命中用户沉淀规则关键词({lr['keyword']})",
                )
        return None

    def score_record(self, rec: FileRecord) -> tuple[ClassificationResult | None, float, float, bool]:
        """Return (best_result, top1_score, margin, is_confident)."""
        learned = self._match_learned(rec)
        if learned is not None:
            return learned, 1.0, 1.0, True

        fname = Path(rec.path).name
        parent_dirs = str(rec.extra.get("parent_dirs", ""))
        scored: list[tuple[float, int, ClassificationResult]] = []

        for rule in self.rules:
            if rule.min_size_bytes is not None and rec.size < rule.min_size_bytes:
                continue
            if rule.max_size_bytes is not None and rec.size > rule.max_size_bytes:
                continue
            if rule.exclude_regex and (
                re.search(rule.exclude_regex, fname, re.IGNORECASE)
                or (parent_dirs and re.search(rule.exclude_regex, parent_dirs, re.IGNORECASE))
            ):
                continue

            score = 0.0
            reasons: list[str] = []

            if rule.source_types and rec.source_type in rule.source_types:
                score += W_SOURCE
                reasons.append(f"来源({rec.source_type})")
            if rule.path_regex and parent_dirs and re.search(rule.path_regex, parent_dirs, re.IGNORECASE):
                score += W_PATH
                reasons.append("目录上下文")
            if rule.name_regex and re.search(rule.name_regex, fname, re.IGNORECASE):
                score += W_NAME
                reasons.append("文件名")
            if rule.content_regex and rec.snippet and re.search(rule.content_regex, rec.snippet, re.IGNORECASE):
                score += W_CONTENT
                reasons.append("正文/特征")
            if rule.extensions and rec.ext in rule.extensions:
                score += W_EXT
                reasons.append(f"扩展名({rec.ext})")

            if score <= 0.0:
                continue

            conf = min(0.98, round(0.45 + score * 0.42, 2))
            res = ClassificationResult(
                category=rule.name,
                target_subdir=rule.target_subdir,
                suggested_name=fname,
                tags=[rule.name],
                confidence=conf,
                method="rule_score",
                reason=f"多信号打分 {score:.2f}（{'+'.join(reasons)}）",
            )
            scored.append((score, -rule.priority, res))

        if not scored:
            return None, 0.0, 0.0, False

        scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
        top1_score, _, top1_res = scored[0]
        top2_score = scored[1][0] if len(scored) > 1 else 0.0
        margin = round(top1_score - top2_score, 3)

        is_confident = (
            top1_score >= self.config.score_auto_threshold
            and margin >= self.config.score_margin_threshold
        )
        if not is_confident:
            top1_res.confidence = min(top1_res.confidence, round(self.config.confidence_threshold - 0.08, 2))
            top1_res.reason += f"；分差 {margin:.2f} 不足，待进一步确认"
        else:
            top1_res.confidence = max(top1_res.confidence, self.config.confidence_threshold)

        return top1_res, top1_score, margin, is_confident

    def classify(self, rec: FileRecord) -> ClassificationResult | None:
        res, _, _, is_confident = self.score_record(rec)
        return res if is_confident else None
