from __future__ import annotations

import json
import re
from pathlib import Path

import requests

from doc_tidy.config import AppConfig
from doc_tidy.models import ClassificationResult, FileRecord


class LLMClassifier:
    """Tier-2 OpenAI-compatible structured JSON classifier with graceful offline fallback."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.llm = config.llm

    @property
    def is_available(self) -> bool:
        return bool(self.llm.enabled and self.llm.api_key.strip())

    def classify(self, rec: FileRecord) -> ClassificationResult | None:
        if not self.is_available:
            return None

        categories = self.config.category_map
        cat_desc = "\n".join(f"- {name} -> {subdir}" for name, subdir in categories.items())
        fname = Path(rec.path).name
        snippet = rec.snippet[: self.llm.max_snippet_chars] or "(无文本摘要)"

        system_prompt = (
            "你是一个严谨的本地文档分类助手。请根据文件名、来源和内容摘要，从给定分类中选择最合适的一项，"
            "并严格输出单个 JSON 对象（不要输出 Markdown 代码块），字段包括：\n"
            '{"category": "分类名", "suggested_name": "保留原扩展名的清晰文件名", '
            '"tags": ["标签1"], "confidence": 0.0到1.0之间小数, "reason": "简短中文理由"}\n'
            f"允许的分类列表：\n{cat_desc}"
        )
        user_prompt = (
            f"文件名：{fname}\n"
            f"来源类型：{rec.source_type}\n"
            f"大小：{rec.size} bytes\n"
            f"内容摘要：\n{snippet}"
        )

        url = f"{self.llm.base_url.rstrip('/')}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.llm.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.llm.model,
            "temperature": 0.1,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }

        try:
            resp = requests.post(url, headers=headers, json=payload, timeout=self.llm.timeout)
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
            match = re.search(r"\{.*\}", content, re.DOTALL)
            if not match:
                return None
            data = json.loads(match.group(0))
            cat = str(data.get("category", self.config.default_category))
            subdir = categories.get(cat, self.config.default_subdir)
            suggested = str(data.get("suggested_name") or fname)
            if Path(suggested).suffix.lower() != rec.ext and rec.ext:
                suggested = f"{Path(suggested).stem}{rec.ext}"
            conf = float(data.get("confidence", 0.5))
            conf = max(0.0, min(1.0, conf))
            return ClassificationResult(
                category=cat,
                target_subdir=subdir,
                suggested_name=suggested,
                tags=[str(t) for t in data.get("tags", [])],
                confidence=conf,
                method="llm",
                reason=str(data.get("reason", "大模型语义分类")),
            )
        except Exception:
            return None
