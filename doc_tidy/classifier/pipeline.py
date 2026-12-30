from __future__ import annotations

from collections import Counter, defaultdict
from pathlib import Path

from doc_tidy.classifier.llm import LLMClassifier
from doc_tidy.classifier.rules import RuleClassifier
from doc_tidy.config import AppConfig
from doc_tidy.models import ClassificationResult, FileRecord
from doc_tidy.storage.db import StateDB


class HybridClassifier:
    """4-stage multi-signal classifier:
    Stage 1: Weighted multi-signal rules + user-learned rules.
    Stage 2: Sibling directory majority-vote context inheritance.
    Stage 3: Batched LLM classification (cached & budget-guarded).
    Stage 4: Fallback to default_category (review).
    """

    def __init__(self, config: AppConfig, db: StateDB | None = None) -> None:
        self.config = config
        self.db = db
        learned = db.list_learned_rules() if db is not None else []
        self.rule_classifier = RuleClassifier(config, learned_rules=learned)
        self.llm_classifier = LLMClassifier(config)

    def _apply_sibling_context_vote(
        self,
        records: list[FileRecord],
        confident_map: dict[str, ClassificationResult],
        unresolved: list[FileRecord],
    ) -> list[FileRecord]:
        """If a directory has a dominant confident category, inherit it for unresolved siblings."""
        dir_votes: dict[Path, Counter[str]] = defaultdict(Counter)
        cat_to_subdir = self.config.category_map

        for rec in records:
            res = confident_map.get(rec.path)
            if res is not None:
                dir_votes[Path(rec.path).parent][res.category] += 1

        still_unresolved: list[FileRecord] = []
        for rec in unresolved:
            # Never apply sibling majority vote on top-level mixed inbox roots
            if not rec.extra.get("parent_dirs"):
                still_unresolved.append(rec)
                continue
            parent = Path(rec.path).parent
            votes = dir_votes.get(parent)
            if not votes:
                still_unresolved.append(rec)
                continue
            total = sum(votes.values())
            top_cat, top_cnt = votes.most_common(1)[0]
            ratio = top_cnt / total if total else 0.0
            if (
                total >= self.config.sibling_vote_min_count
                and ratio >= self.config.sibling_vote_min_ratio
                and top_cat in cat_to_subdir
            ):
                confident_map[rec.path] = ClassificationResult(
                    category=top_cat,
                    target_subdir=cat_to_subdir[top_cat],
                    suggested_name=Path(rec.path).name,
                    tags=[top_cat, "context_inherit"],
                    confidence=0.84,
                    method="context_inherit",
                    reason=f"同目录多数投票继承（{top_cnt}/{total} 属于 {top_cat}）",
                )
            else:
                still_unresolved.append(rec)

        return still_unresolved

    def classify_all(
        self,
        records: list[FileRecord],
        db: StateDB | None = None,
    ) -> dict[str, ClassificationResult]:
        active_db = db or self.db
        if active_db is not None and not self.rule_classifier.learned_rules:
            self.rule_classifier.learned_rules = active_db.list_learned_rules()

        final_results: dict[str, ClassificationResult] = {}
        weak_candidates: dict[str, ClassificationResult] = {}
        unresolved: list[FileRecord] = []

        # Stage 1: Weighted multi-signal rule scoring
        for rec in records:
            res, _, _, is_confident = self.rule_classifier.score_record(rec)
            if res is not None and is_confident:
                final_results[rec.path] = res
            else:
                if res is not None:
                    weak_candidates[rec.path] = res
                unresolved.append(rec)

        # Stage 2: Sibling directory majority vote inheritance
        unresolved = self._apply_sibling_context_vote(records, final_results, unresolved)

        # Stage 3: Batched LLM classification (if enabled)
        if unresolved and self.llm_classifier.is_available:
            llm_results = self.llm_classifier.classify_batch(
                unresolved, db=active_db, rules_hash=self.config.rules_hash
            )
            next_unresolved: list[FileRecord] = []
            for rec in unresolved:
                if rec.path in llm_results:
                    final_results[rec.path] = llm_results[rec.path]
                else:
                    next_unresolved.append(rec)
            unresolved = next_unresolved

        # Stage 4: Fallback (preserve weak candidate hint if any, else default_category)
        for rec in unresolved:
            if rec.path in weak_candidates:
                final_results[rec.path] = weak_candidates[rec.path]
            else:
                final_results[rec.path] = ClassificationResult(
                    category=self.config.default_category,
                    target_subdir=self.config.default_subdir,
                    suggested_name=Path(rec.path).name,
                    tags=[],
                    confidence=0.30,
                    method="fallback",
                    reason="未命中多信号规则且未启用 AI 分类，建议人工确认并可沉淀为新规则",
                )

        return final_results

    def classify(self, rec: FileRecord) -> ClassificationResult:
        return self.classify_all([rec])[rec.path]
