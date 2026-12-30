from __future__ import annotations

import argparse
import json
from pathlib import Path

from doc_tidy.cloud.local_mock import LocalMockCloudConnector
from doc_tidy.config import load_config
from doc_tidy.demo import create_demo_workspace
from doc_tidy.models import SourceConfig
from doc_tidy.planner.executor import apply_run, rollback_run
from doc_tidy.planner.planner import create_plan
from doc_tidy.sources.scanner import detect_default_chat_dirs
from doc_tidy.storage.db import StateDB
from doc_tidy.web.server import run_server


def _default_db_path() -> Path:
    return Path.cwd() / ".doc_tidy" / "state.db"


def _parse_source_arg(raw: str) -> SourceConfig:
    if ":" in raw and raw.split(":", 1)[0] in ("local", "wechat", "qq", "chat_export", "cloud_staging"):
        stype, path = raw.split(":", 1)
    else:
        stype, path = "local", raw
    return SourceConfig(name=Path(path).name or stype, path=path, source_type=stype)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m doc_tidy",
        description="Doc-Tidy-AI：本地多源文档整理、去重、规则/AI分类与网盘接口框架",
    )
    parser.add_argument("--db", default=str(_default_db_path()), help="SQLite 状态库路径")
    parser.add_argument("--rules", default=None, help="自定义 rules.yaml 路径")
    parser.add_argument("--llm", default=None, help="自定义 llm.yaml 路径")

    sub = parser.add_subparsers(dest="cmd", required=False)

    p_demo = sub.add_parser("demo", help="生成安全演练沙盒目录并自动运行一次 Dry-Run 建议计划")
    p_demo.add_argument("--dir", default="demo_workspace", help="演练沙盒目录")

    p_plan = sub.add_parser("plan", help="只读扫描来源目录并生成整理建议报告（Dry-Run）")
    p_plan.add_argument(
        "-s",
        "--source",
        action="append",
        required=True,
        help="来源目录，支持 [type:]path，如 local:D:\\Docs 或 wechat:C:\\...\\File",
    )
    p_plan.add_argument("-t", "--target", required=True, help="归档输出根目录")
    p_plan.add_argument("--mock-cloud", default=None, help="可选：本地模拟网盘目录（通过云接口先下载再处理）")

    p_show = sub.add_parser("show", help="查看所有历史计划或指定计划详情")
    p_show.add_argument("run_id", nargs="?", default=None, help="计划 ID（不填则列出最近计划）")

    p_app = sub.add_parser("approve", help="批准某条待审核建议")
    p_app.add_argument("action_id", type=int, help="操作 ID")

    p_apply = sub.add_parser("apply", help="执行指定计划中已批准/高置信度的归档与隔离操作")
    p_apply.add_argument("run_id", help="计划 ID")

    p_rb = sub.add_parser("rollback", help="一键回滚指定计划中已移动的文件")
    p_rb.add_argument("run_id", help="计划 ID")

    p_srv = sub.add_parser("serve", help="启动本地 Web 审核与操作控制台（默认自动打开浏览器）")
    p_srv.add_argument("--host", default="127.0.0.1")
    p_srv.add_argument("--port", type=int, default=8765)
    p_srv.add_argument("--no-open", action="store_true", help="仅启动服务，不自动打开浏览器")

    sub.add_parser("detect-chat", help="探测本机常见的微信/QQ 接收文件目录（只读）")

    args = parser.parse_args(argv)
    db = StateDB(args.db)
    cfg = load_config(args.rules, args.llm)

    if args.cmd is None:
        run_server(db, cfg, host="127.0.0.1", port=8765, open_browser=True)
        return 0

    if args.cmd == "detect-chat":
        print(json.dumps(detect_default_chat_dirs(), ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "demo":
        paths = create_demo_workspace(args.dir)
        sources = [
            SourceConfig("local_messy", str(paths["local"]), "local"),
            SourceConfig("wechat_files", str(paths["wechat"]), "wechat"),
            SourceConfig("qq_files", str(paths["qq"]), "qq"),
            SourceConfig("chat_exports", str(paths["chat_export"]), "chat_export"),
        ]
        connector = LocalMockCloudConnector(paths["cloud"])
        run, actions, report = create_plan(
            db=db,
            config=cfg,
            sources=sources,
            target_root=paths["organized"],
            cloud_connector=connector,
        )
        print(f"已创建演练沙盒：{paths['root']}")
        print(f"已生成 Dry-Run 计划：{run.run_id}")
        print(f"统计摘要：{json.dumps(run.summary, ensure_ascii=False)}")
        print(f"建议报告：{report}")
        print(f"共 {len(actions)} 条建议。接下来可运行：")
        print(f"  python -m doc_tidy serve")
        print(f"  python -m doc_tidy apply {run.run_id}")
        print(f"  python -m doc_tidy rollback {run.run_id}")
        return 0

    if args.cmd == "plan":
        sources = [_parse_source_arg(s) for s in args.source]
        connector = LocalMockCloudConnector(args.mock_cloud) if args.mock_cloud else None
        run, actions, report = create_plan(
            db=db,
            config=cfg,
            sources=sources,
            target_root=args.target,
            cloud_connector=connector,
        )
        print(f"计划 ID：{run.run_id}")
        print(f"摘要：{json.dumps(run.summary, ensure_ascii=False)}")
        print(f"建议报告：{report}")
        return 0

    if args.cmd == "show":
        if not args.run_id:
            for r in db.list_runs():
                print(f"{r.run_id}  [{r.status}]  {r.created_at}  {json.dumps(r.summary, ensure_ascii=False)}")
            return 0
        run = db.get_run(args.run_id)
        if not run:
            print(f"未找到计划：{args.run_id}")
            return 1
        print(f"计划：{run.run_id} [{run.status}] -> {run.target_root}")
        for a in db.get_actions(args.run_id):
            print(
                f"  #{a.id:02d} [{a.status}] {a.action_type:14s} | {a.category} ({a.confidence:.2f}) "
                f"| {Path(a.src_path).name} -> {a.dst_path} | {a.reason}"
            )
        return 0

    if args.cmd == "approve":
        ok = db.update_action_status(args.action_id, "approved")
        print(f"Action #{args.action_id} -> approved: {ok}")
        return 0

    if args.cmd == "apply":
        res = apply_run(db, args.run_id)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "rollback":
        res = rollback_run(db, args.run_id)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "serve":
        run_server(db, cfg, host=args.host, port=args.port, open_browser=not args.no_open)
        return 0

    return 0
