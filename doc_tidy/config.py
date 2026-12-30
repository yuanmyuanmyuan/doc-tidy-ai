from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


@dataclass
class RuleSpec:
    name: str
    target_subdir: str
    priority: int = 100
    source_types: list[str] = field(default_factory=list)
    extensions: list[str] = field(default_factory=list)
    name_regex: str = ""
    content_regex: str = ""
    min_size_bytes: int | None = None
    max_size_bytes: int | None = None


@dataclass
class LLMConfig:
    enabled: bool = False
    base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    api_key: str = ""
    model: str = "qwen-plus"
    timeout: int = 30
    max_snippet_chars: int = 1200


@dataclass
class AppConfig:
    confidence_threshold: float = 0.80
    near_dup_threshold: float = 0.85
    default_category: str = "待人工确认"
    default_subdir: str = "99_待人工确认"
    quarantine_dir: str = "_quarantine"
    rules: list[RuleSpec] = field(default_factory=list)
    llm: LLMConfig = field(default_factory=LLMConfig)

    @property
    def category_map(self) -> dict[str, str]:
        mapping = {r.name: r.target_subdir for r in self.rules}
        mapping[self.default_category] = self.default_subdir
        return mapping


def load_config(
    rules_path: str | Path | None = None,
    llm_path: str | Path | None = None,
) -> AppConfig:
    project_root = Path(__file__).resolve().parent.parent
    r_path = Path(rules_path) if rules_path else project_root / "config" / "rules.yaml"

    raw_rules: dict[str, Any] = {}
    if r_path.exists():
        with r_path.open("r", encoding="utf-8") as f:
            raw_rules = yaml.safe_load(f) or {}

    settings = raw_rules.get("settings", {}) or {}
    rule_specs: list[RuleSpec] = []
    for item in raw_rules.get("rules", []) or []:
        rule_specs.append(
            RuleSpec(
                name=str(item["name"]),
                target_subdir=str(item["target_subdir"]),
                priority=int(item.get("priority", 100)),
                source_types=[str(x) for x in item.get("source_types", []) or []],
                extensions=[str(x).lower() for x in item.get("extensions", []) or []],
                name_regex=str(item.get("name_regex", "") or ""),
                content_regex=str(item.get("content_regex", "") or ""),
                min_size_bytes=item.get("min_size_bytes"),
                max_size_bytes=item.get("max_size_bytes"),
            )
        )
    rule_specs.sort(key=lambda r: r.priority)

    l_path = Path(llm_path) if llm_path else project_root / "config" / "llm.yaml"
    llm_cfg = LLMConfig()
    if l_path.exists():
        with l_path.open("r", encoding="utf-8") as f:
            raw_llm = yaml.safe_load(f) or {}
        llm_cfg = LLMConfig(
            enabled=bool(raw_llm.get("enabled", False)),
            base_url=str(raw_llm.get("base_url", llm_cfg.base_url)),
            api_key=str(raw_llm.get("api_key", "")),
            model=str(raw_llm.get("model", llm_cfg.model)),
            timeout=int(raw_llm.get("timeout", llm_cfg.timeout)),
            max_snippet_chars=int(raw_llm.get("max_snippet_chars", llm_cfg.max_snippet_chars)),
        )

    return AppConfig(
        confidence_threshold=float(settings.get("confidence_threshold", 0.80)),
        near_dup_threshold=float(settings.get("near_dup_threshold", 0.85)),
        default_category=str(settings.get("default_category", "待人工确认")),
        default_subdir=str(settings.get("default_subdir", "99_待人工确认")),
        quarantine_dir=str(settings.get("quarantine_dir", "_quarantine")),
        rules=rule_specs,
        llm=llm_cfg,
    )
