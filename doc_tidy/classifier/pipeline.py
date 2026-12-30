from __future__ import annotations

from pathlib import Path

from doc_tidy.classifier.llm import LLMClassifier
from doc_tidy.classifier.rules import RuleClassifier
from doc_tidy.config import AppConfig
from doc_tidy.models import ClassificationResult, FileRecord


class HybridClassifier:
    """Tier-1 deterministic rules -> Tier-2 optional LLM -> Tier-3 fallback."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.rule_classifier = RuleClassifier(config.rules)
        self.llm_classifier = LLMClassifier(config)

    def classify(self, rec: FileRecord) -> ClassificationResult:
        res = self.rule_classifier.classify(rec)
        if res is not None:
            return res

        res = self.llm_classifier.classify(rec)
        if res is not None:
            return res

        return ClassificationResult(
            category=self.config.default_category,
            target_subdir=self.config.default_subdir,
            suggested_name=Path(rec.path).name,
            tags=[],
            confidence=0.30,
            method="fallback",
            reason="未命中确定性规则且未启用/未返回 AI 分类，建议人工确认",
        )
