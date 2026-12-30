from __future__ import annotations

import re
from pathlib import Path

from doc_tidy.config import RuleSpec
from doc_tidy.models import ClassificationResult, FileRecord


class RuleClassifier:
    """Tier-1 deterministic rule engine loaded from config/rules.yaml."""

    def __init__(self, rules: list[RuleSpec]) -> None:
        self.rules = sorted(rules, key=lambda r: r.priority)

    def classify(self, rec: FileRecord) -> ClassificationResult | None:
        fname = Path(rec.path).name
        for rule in self.rules:
            reasons: list[str] = []

            if rule.source_types and rec.source_type in rule.source_types:
                reasons.append(f"来源匹配({rec.source_type})")
            if rule.extensions and rec.ext in rule.extensions:
                reasons.append(f"扩展名匹配({rec.ext})")
            if rule.name_regex and re.search(rule.name_regex, fname, re.IGNORECASE):
                reasons.append("文件名规则命中")
            if rule.content_regex and rec.snippet and re.search(rule.content_regex, rec.snippet, re.IGNORECASE):
                reasons.append("正文关键词命中")

            if not reasons:
                continue

            if rule.min_size_bytes is not None and rec.size < rule.min_size_bytes:
                continue
            if rule.max_size_bytes is not None and rec.size > rule.max_size_bytes:
                continue

            return ClassificationResult(
                category=rule.name,
                target_subdir=rule.target_subdir,
                suggested_name=fname,
                tags=[rule.name],
                confidence=0.95,
                method="rule",
                reason="；".join(reasons),
            )
        return None
