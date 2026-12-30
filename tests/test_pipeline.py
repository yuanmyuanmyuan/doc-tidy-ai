from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from doc_tidy.agent.tools import AGENT_TOOL_SCHEMAS, AgentToolDispatcher
from doc_tidy.cloud.local_mock import LocalMockCloudConnector
from doc_tidy.config import load_config
from doc_tidy.demo import create_demo_workspace
from doc_tidy.extractors.content import extract_snippet
from doc_tidy.models import SourceConfig
from doc_tidy.planner.executor import apply_run, rollback_run
from doc_tidy.planner.planner import create_plan
from doc_tidy.storage.db import StateDB


class TestDocTidyPipeline(unittest.TestCase):
    def test_end_to_end_plan_apply_rollback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            paths = create_demo_workspace(tmp_path / "sandbox")
            db = StateDB(tmp_path / "state.db")
            cfg = load_config()

            # Verify zero-dependency DOCX extraction works
            docx_file = paths["local"] / "袁润生_AI应用开发_简历草稿.docx"
            snippet = extract_snippet(docx_file)
            self.assertIn("南京大学数学硕士", snippet)

            sources = [
                SourceConfig("local_messy", str(paths["local"]), "local"),
                SourceConfig("wechat_files", str(paths["wechat"]), "wechat"),
                SourceConfig("qq_files", str(paths["qq"]), "qq"),
                SourceConfig("chat_exports", str(paths["chat_export"]), "chat_export"),
            ]
            cloud = LocalMockCloudConnector(paths["cloud"])

            # 1. Dry-run plan
            run, actions, report_path = create_plan(
                db=db,
                config=cfg,
                sources=sources,
                target_root=paths["organized"],
                cloud_connector=cloud,
            )
            self.assertTrue(report_path.exists())
            self.assertGreaterEqual(run.summary["total_files"], 9)
            self.assertEqual(run.summary["cloud_downloaded"], 2)
            # Invoice appears in local + wechat + cloud => 2 exact duplicates
            self.assertEqual(run.summary["exact_dup_count"], 2)
            # Near-duplicate markdown in qq_files should be detected as review
            self.assertGreaterEqual(run.summary["near_dup_count"], 1)
            self.assertGreaterEqual(run.summary["review_count"], 2)

            # Original files must remain untouched during Dry-Run
            self.assertTrue((paths["local"] / "2026_差旅发票.txt").exists())
            self.assertTrue((paths["wechat"] / "转发_2026_差旅发票(1).txt").exists())

            # 2. Apply approved/high-confidence actions
            apply_res = apply_run(db, run.run_id)
            self.assertEqual(apply_res["failed"], 0)
            self.assertGreater(apply_res["executed"], 0)
            # Unapproved review items must be skipped
            self.assertGreaterEqual(apply_res["skipped"], 2)
            self.assertTrue((paths["organized"] / "01_财务与票据" / "2026_差旅发票.txt").exists())
            self.assertFalse((paths["local"] / "2026_差旅发票.txt").exists())
            # Exact duplicate moved to _quarantine (never permanently deleted)
            self.assertTrue((paths["organized"] / "_quarantine" / run.run_id).exists())

            # 3. Rollback restores every executed file back to original path
            rb_res = rollback_run(db, run.run_id)
            self.assertEqual(rb_res["missing"], 0)
            self.assertEqual(rb_res["restored"], apply_res["executed"])
            self.assertTrue((paths["local"] / "2026_差旅发票.txt").exists())
            self.assertTrue((paths["wechat"] / "转发_2026_差旅发票(1).txt").exists())

    def test_agent_tool_dispatcher_safety_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            paths = create_demo_workspace(tmp_path / "sandbox")
            db = StateDB(tmp_path / "state.db")
            cfg = load_config()
            dispatcher = AgentToolDispatcher(db, cfg)

            self.assertGreaterEqual(len(AGENT_TOOL_SCHEMAS), 6)
            plan_res = dispatcher.dispatch(
                "create_organize_plan",
                {
                    "sources": [{"name": "local", "path": str(paths["local"]), "source_type": "local"}],
                    "target_root": str(paths["organized"]),
                },
            )
            run_id = plan_res["run"]["run_id"]

            # Must refuse apply when confirm is False
            blocked = dispatcher.dispatch("apply_approved_plan", {"run_id": run_id, "confirm": False})
            self.assertIn("error", blocked)

            # Succeeds when confirm is True
            applied = dispatcher.dispatch("apply_approved_plan", {"run_id": run_id, "confirm": True})
            self.assertGreater(applied["executed"], 0)

            rolled = dispatcher.dispatch("rollback_run", {"run_id": run_id})
            self.assertEqual(rolled["restored"], applied["executed"])


if __name__ == "__main__":
    unittest.main()
