from __future__ import annotations

import tempfile
import threading
import unittest
from pathlib import Path

import requests

from doc_tidy.agent.tools import AGENT_TOOL_SCHEMAS, AgentToolDispatcher
from doc_tidy.cloud.local_mock import LocalMockCloudConnector
from doc_tidy.config import load_config
from doc_tidy.demo import create_demo_workspace
from doc_tidy.extractors.content import extract_features
from doc_tidy.models import SourceConfig
from doc_tidy.planner.executor import apply_run, rollback_run
from doc_tidy.planner.planner import create_plan
from doc_tidy.storage.db import StateDB
from doc_tidy.web.server import make_server


class TestDocTidyPipeline(unittest.TestCase):
    def test_zero_dep_extractors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            paths = create_demo_workspace(Path(tmp) / "sandbox")
            s_docx, _ = extract_features(paths["local"] / "袁润生_AI应用开发_简历草稿.docx")
            self.assertIn("南京大学数学硕士", s_docx)

            s_pptx, _ = extract_features(paths["local"] / "Q4数通巡检汇报.pptx")
            self.assertIn("NETCONF", s_pptx)

            s_xlsx, _ = extract_features(paths["local"] / "12月报销明细.xlsx")
            self.assertIn("报销统计", s_xlsx)
            self.assertIn("发票号码", s_xlsx)

            s_zip, _ = extract_features(paths["local"] / "utils_bundle.zip")
            self.assertIn("main.py", s_zip)

            s_png, extra_png = extract_features(paths["local"] / "差旅发票截图.png")
            self.assertEqual(extra_png.get("width"), 1920)
            self.assertEqual(extra_png.get("height"), 1080)
            self.assertIn("1920x1080", s_png)

    def test_end_to_end_v02_classification_protection_dedup_rollback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            paths = create_demo_workspace(tmp_path / "sandbox")
            db = StateDB(tmp_path / "state.db")
            cfg = load_config()

            sources = [
                SourceConfig("local_messy", str(paths["local"]), "local"),
                SourceConfig("wechat_files", str(paths["wechat"]), "wechat"),
                SourceConfig("qq_files", str(paths["qq"]), "qq"),
                SourceConfig("chat_exports", str(paths["chat_export"]), "chat_export"),
            ]
            cloud = LocalMockCloudConnector(paths["cloud"])

            run, actions, report_path = create_plan(
                db=db,
                config=cfg,
                sources=sources,
                target_root=paths["organized"],
                cloud_connector=cloud,
            )
            self.assertTrue(report_path.exists())

            # 1. Protected project tree (.git / pyproject.toml) must be skipped completely
            self.assertEqual(run.summary["protected_projects"], 1)
            action_srcs = {Path(a.src_path).name: a for a in actions}
            self.assertNotIn("app.py", action_srcs)

            # 2. Exact duplicates: Jan invoice appears in local + wechat + cloud => 2 exact dups
            self.assertEqual(run.summary["exact_dup_count"], 2)

            # 3. Template numeric exemption: Feb invoice must NOT be flagged as near-dup of Jan invoice!
            self.assertEqual(action_srcs["2026_02_差旅发票.txt"].action_type, "move")
            self.assertEqual(action_srcs["2026_02_差旅发票.txt"].category, "财务与票据")

            # 4. Real near-dup markdown in qq_files IS still caught as review
            self.assertEqual(run.summary["near_dup_count"], 1)
            self.assertEqual(action_srcs["rag_architecture_note_群转发版.md"].method, "near_dup")

            # 5. Orthogonal scoring: 差旅发票截图.png -> 财务与票据 (NOT 个人与生活)
            self.assertEqual(action_srcs["差旅发票截图.png"].category, "财务与票据")
            self.assertEqual(action_srcs["差旅发票截图.png"].action_type, "move")

            # 6. Office & ZIP auto-classified with high confidence
            self.assertEqual(action_srcs["Q4数通巡检汇报.pptx"].category, "工作与项目")
            self.assertEqual(action_srcs["12月报销明细.xlsx"].category, "财务与票据")
            self.assertEqual(action_srcs["utils_bundle.zip"].category, "学习与研究")

            # 7. Sibling directory majority vote: unnamed_asset_01.bin inside 学习笔记/ inherits 学习与研究!
            self.assertEqual(action_srcs["unnamed_asset_01.bin"].category, "学习与研究")
            self.assertEqual(action_srcs["unnamed_asset_01.bin"].action_type, "move")

            # 8. Truly unknown file goes to review; overall review rate is low!
            self.assertEqual(action_srcs["mystery_blob_99.dat"].action_type, "review")
            self.assertLessEqual(run.summary["review_rate_pct"], 20.0)

            # 9. Apply & Rollback restore everything cleanly
            apply_res = apply_run(db, run.run_id)
            self.assertEqual(apply_res["failed"], 0)
            self.assertGreater(apply_res["executed"], 8)
            self.assertTrue((paths["organized"] / "01_财务与票据" / "差旅发票截图.png").exists())
            self.assertTrue((paths["protected_repo"] / "app.py").exists())

            rb_res = rollback_run(db, run.run_id)
            self.assertEqual(rb_res["missing"], 0)
            self.assertEqual(rb_res["restored"], apply_res["executed"])
            self.assertTrue((paths["local"] / "差旅发票截图.png").exists())

    def test_overlap_guard_rejects_nested_target(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            paths = create_demo_workspace(tmp_path / "sandbox")
            db = StateDB(tmp_path / "state.db")
            cfg = load_config()
            with self.assertRaises(ValueError):
                create_plan(
                    db=db,
                    config=cfg,
                    sources=[SourceConfig("local", str(paths["local"]), "local")],
                    target_root=paths["local"] / "sub_out",
                )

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

            blocked = dispatcher.dispatch("apply_approved_plan", {"run_id": run_id, "confirm": False})
            self.assertIn("error", blocked)

            applied = dispatcher.dispatch("apply_approved_plan", {"run_id": run_id, "confirm": True})
            self.assertGreater(applied["executed"], 0)

            rolled = dispatcher.dispatch("rollback_run", {"run_id": run_id})
            self.assertEqual(rolled["restored"], applied["executed"])

    def test_web_api_and_feedback_learning(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            paths = create_demo_workspace(tmp_path / "sandbox")
            db = StateDB(tmp_path / "state.db")
            cfg = load_config()
            server = make_server(db, cfg, host="127.0.0.1", port=0)
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{port}"
            try:
                r_cats = requests.get(f"{base}/api/categories", timeout=5)
                self.assertEqual(r_cats.status_code, 200)
                self.assertIn("财务与票据", r_cats.json()["categories"])

                r_plan1 = requests.post(
                    f"{base}/api/plan",
                    json={
                        "sources": [{"path": str(paths["local"]), "source_type": "local"}],
                        "target_root": str(paths["organized"]),
                    },
                    timeout=10,
                )
                self.assertEqual(r_plan1.status_code, 200, r_plan1.text)
                run1_id = r_plan1.json()["run"]["run_id"]
                self.assertEqual(r_plan1.json()["run"]["summary"]["review_count"], 1)

                # Find mystery_blob_99.dat and reclassify + learn keyword "mystery_blob"
                detail = requests.get(f"{base}/api/runs/{run1_id}", timeout=5).json()
                mystery = [a for a in detail["actions"] if Path(a["src_path"]).name == "mystery_blob_99.dat"][0]
                r_recls = requests.post(
                    f"{base}/api/actions/{mystery['id']}/reclassify",
                    json={"category": "工作与项目", "learn_keyword": "mystery_blob"},
                    timeout=5,
                )
                self.assertEqual(r_recls.status_code, 200)
                self.assertIsNotNone(r_recls.json()["learned_rule_id"])

                # Second plan should now auto-classify mystery_blob_99.dat with 0 review_count!
                r_plan2 = requests.post(
                    f"{base}/api/plan",
                    json={
                        "sources": [{"path": str(paths["local"]), "source_type": "local"}],
                        "target_root": str(paths["organized"]),
                    },
                    timeout=10,
                )
                self.assertEqual(r_plan2.status_code, 200)
                self.assertEqual(r_plan2.json()["run"]["summary"]["review_count"], 0)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
