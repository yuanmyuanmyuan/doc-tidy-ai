from __future__ import annotations

from dataclasses import asdict
from typing import Any

from doc_tidy.config import AppConfig
from doc_tidy.models import SourceConfig
from doc_tidy.planner.executor import apply_run, rollback_run
from doc_tidy.planner.planner import create_plan
from doc_tidy.storage.db import StateDB

# OpenAI Function Calling / MCP-friendly tool schemas for future AI Agent integration
AGENT_TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "list_runs",
            "description": "列出最近的文档整理计划（Dry-Run/已执行/已回滚）。",
            "parameters": {
                "type": "object",
                "properties": {"limit": {"type": "integer", "default": 10}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_run_suggestions",
            "description": "查看指定整理计划中的所有分类、去重与待审核建议。",
            "parameters": {
                "type": "object",
                "properties": {"run_id": {"type": "string"}},
                "required": ["run_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_organize_plan",
            "description": "只读扫描指定目录并生成分类去重建议（Dry-Run，不改动原始文件）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "sources": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "name": {"type": "string"},
                                "path": {"type": "string"},
                                "source_type": {"type": "string"},
                            },
                            "required": ["name", "path"],
                        },
                    },
                    "target_root": {"type": "string"},
                },
                "required": ["sources", "target_root"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "approve_or_reject_action",
            "description": "批准或拒绝某条待审核建议（仅修改计划状态，不立即移动文件）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "action_id": {"type": "integer"},
                    "decision": {"type": "string", "enum": ["approved", "rejected"]},
                },
                "required": ["action_id", "decision"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "apply_approved_plan",
            "description": "执行已批准/高置信度的归档计划（重复文件仅移入隔离区，需 confirm=true）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "run_id": {"type": "string"},
                    "confirm": {"type": "boolean"},
                },
                "required": ["run_id", "confirm"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "rollback_run",
            "description": "将指定计划中已移动/隔离的文件一键恢复回原路径。",
            "parameters": {
                "type": "object",
                "properties": {"run_id": {"type": "string"}},
                "required": ["run_id"],
            },
        },
    },
]


class AgentToolDispatcher:
    """Guarded tool dispatcher so a future LLM Agent can safely operate the local framework."""

    def __init__(self, db: StateDB, config: AppConfig) -> None:
        self.db = db
        self.config = config

    def dispatch(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if tool_name == "list_runs":
            limit = int(arguments.get("limit", 10))
            return {"runs": [asdict(r) for r in self.db.list_runs(limit=limit)]}

        if tool_name == "get_run_suggestions":
            run_id = str(arguments["run_id"])
            run = self.db.get_run(run_id)
            if not run:
                return {"error": f"Run not found: {run_id}"}
            actions = [asdict(a) for a in self.db.get_actions(run_id)]
            return {"run": asdict(run), "actions": actions}

        if tool_name == "create_organize_plan":
            srcs = [
                SourceConfig(
                    name=s["name"],
                    path=s["path"],
                    source_type=s.get("source_type", "local"),
                )
                for s in arguments["sources"]
            ]
            run, actions, report_path = create_plan(
                db=self.db,
                config=self.config,
                sources=srcs,
                target_root=arguments["target_root"],
            )
            return {
                "run": asdict(run),
                "action_count": len(actions),
                "report_path": str(report_path),
            }

        if tool_name == "approve_or_reject_action":
            action_id = int(arguments["action_id"])
            decision = str(arguments["decision"])
            if decision not in ("approved", "rejected"):
                return {"error": "decision must be 'approved' or 'rejected'"}
            ok = self.db.update_action_status(action_id, decision)
            return {"ok": ok, "action_id": action_id, "status": decision}

        if tool_name == "apply_approved_plan":
            if arguments.get("confirm") is not True:
                return {
                    "error": "Safety guard: apply_approved_plan requires confirm=true after user confirmation."
                }
            return apply_run(self.db, str(arguments["run_id"]), include_unapproved_review=False)

        if tool_name == "rollback_run":
            return rollback_run(self.db, str(arguments["run_id"]))

        return {"error": f"Unknown tool: {tool_name}"}
