from __future__ import annotations

import json
import re
import threading
import webbrowser
from dataclasses import asdict
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from doc_tidy.cloud.local_mock import LocalMockCloudConnector
from doc_tidy.config import AppConfig
from doc_tidy.models import SourceConfig
from doc_tidy.planner.executor import apply_run, rollback_run
from doc_tidy.planner.planner import create_plan
from doc_tidy.sources.scanner import detect_default_chat_dirs
from doc_tidy.storage.db import StateDB


def _browse_folder_native(title: str = "选择文件夹") -> str:
    """Open a native OS folder picker dialog using stdlib tkinter."""
    import tkinter as tk
    from tkinter import filedialog

    root = tk.Tk()
    root.withdraw()
    try:
        root.attributes("-topmost", True)
    except Exception:
        pass
    selected = filedialog.askdirectory(title=title)
    root.destroy()
    return str(selected or "")


def _make_handler(db: StateDB, config: AppConfig, static_dir: Path):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0") or 0)
            if length <= 0:
                return {}
            raw = self.rfile.read(length)
            return json.loads(raw.decode("utf-8"))

        def _send_json(self, data: Any, status: int = 200) -> None:
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_html(self, path: Path) -> None:
            body = path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            if self.path == "/" or self.path == "/index.html":
                self._send_html(static_dir / "index.html")
                return
            if self.path == "/api/detect-chat":
                self._send_json(detect_default_chat_dirs())
                return
            if self.path == "/api/categories":
                self._send_json({"categories": config.category_map})
                return
            if self.path == "/api/runs":
                runs = [asdict(r) for r in db.list_runs(limit=30)]
                self._send_json({"runs": runs})
                return
            m = re.match(r"^/api/runs/([^/]+)$", self.path)
            if m:
                run_id = m.group(1)
                run = db.get_run(run_id)
                if not run:
                    self._send_json({"error": "run not found"}, status=404)
                    return
                actions = [asdict(a) for a in db.get_actions(run_id)]
                self._send_json({"run": asdict(run), "actions": actions})
                return
            self._send_json({"error": "not found"}, status=404)

        def do_POST(self) -> None:
            if self.path == "/api/browse-folder":
                try:
                    payload = self._read_json()
                    title = str(payload.get("title") or "选择文件夹")
                    selected = _browse_folder_native(title=title)
                    self._send_json({"path": selected})
                except Exception as exc:
                    self._send_json({"error": f"无法打开文件夹选择框: {exc}"}, status=500)
                return

            if self.path == "/api/plan":
                try:
                    payload = self._read_json()
                    raw_sources = payload.get("sources") or []
                    target_root = str(payload.get("target_root") or "").strip()
                    mock_cloud_dir = str(payload.get("mock_cloud_dir") or "").strip()

                    if not target_root:
                        self._send_json({"error": "请先填写或选择输出归档目录"}, status=400)
                        return

                    target_resolved = Path(target_root).resolve()
                    sources: list[SourceConfig] = []
                    for item in raw_sources:
                        p_str = str(item.get("path") or "").strip()
                        stype = str(item.get("source_type") or "local").strip()
                        if not p_str:
                            continue
                        p = Path(p_str).resolve()
                        if not p.exists() or not p.is_dir():
                            self._send_json({"error": f"输入目录不存在：{p_str}"}, status=400)
                            return
                        if p == target_resolved:
                            self._send_json({"error": f"输出目录不能与输入目录相同：{p_str}"}, status=400)
                            return
                        sources.append(SourceConfig(name=p.name or stype, path=str(p), source_type=stype))

                    if not sources and not mock_cloud_dir:
                        self._send_json({"error": "请至少添加一个有效的输入目录"}, status=400)
                        return

                    connector = None
                    if mock_cloud_dir:
                        cp = Path(mock_cloud_dir).resolve()
                        if not cp.exists() or not cp.is_dir():
                            self._send_json({"error": f"模拟网盘目录不存在：{mock_cloud_dir}"}, status=400)
                            return
                        connector = LocalMockCloudConnector(cp)

                    run, actions, report_path = create_plan(
                        db=db,
                        config=config,
                        sources=sources,
                        target_root=target_resolved,
                        cloud_connector=connector,
                    )
                    self._send_json(
                        {
                            "run": asdict(run),
                            "action_count": len(actions),
                            "report_path": str(report_path),
                        }
                    )
                except Exception as exc:
                    self._send_json({"error": str(exc)}, status=400)
                return

            m_recls = re.match(r"^/api/actions/(\d+)/reclassify$", self.path)
            if m_recls:
                action_id = int(m_recls.group(1))
                payload = self._read_json()
                category = str(payload.get("category") or "").strip()
                learn_kw = str(payload.get("learn_keyword") or "").strip()
                act = db.get_action(action_id)
                if not act:
                    self._send_json({"error": "action not found"}, status=404)
                    return
                run = db.get_run(act.run_id)
                if not run or category not in config.category_map:
                    self._send_json({"error": f"无效分类：{category}"}, status=400)
                    return
                subdir = config.category_map[category]
                new_dst = str(Path(run.target_root) / subdir / Path(act.src_path).name)
                reason = f"人工指定为 {category}"
                learned_id = None
                if learn_kw:
                    learned_id = db.add_learned_rule(
                        keyword=learn_kw,
                        category=category,
                        target_subdir=subdir,
                        created_at=datetime.now().isoformat(timespec="seconds"),
                    )
                    reason += f"（已沉淀规则关键词：{learn_kw}）"
                ok = db.reclassify_action(action_id, category, new_dst, reason)
                self._send_json(
                    {
                        "ok": ok,
                        "action_id": action_id,
                        "category": category,
                        "dst_path": new_dst,
                        "learned_rule_id": learned_id,
                    }
                )
                return

            m_act = re.match(r"^/api/actions/(\d+)/(approve|reject)$", self.path)
            if m_act:
                action_id = int(m_act.group(1))
                decision = "approved" if m_act.group(2) == "approve" else "rejected"
                ok = db.update_action_status(action_id, decision)
                self._send_json({"ok": ok, "action_id": action_id, "status": decision})
                return

            m_run = re.match(r"^/api/runs/([^/]+)/(apply|rollback)$", self.path)
            if m_run:
                run_id, op = m_run.group(1), m_run.group(2)
                try:
                    res = apply_run(db, run_id) if op == "apply" else rollback_run(db, run_id)
                    self._send_json(res)
                except Exception as exc:
                    self._send_json({"error": str(exc)}, status=400)
                return

            self._send_json({"error": "not found"}, status=404)

    return Handler


def make_server(
    db: StateDB,
    config: AppConfig,
    host: str = "127.0.0.1",
    port: int = 8765,
) -> ThreadingHTTPServer:
    static_dir = Path(__file__).resolve().parent / "static"
    return ThreadingHTTPServer((host, port), _make_handler(db, config, static_dir))


def run_server(
    db: StateDB,
    config: AppConfig,
    host: str = "127.0.0.1",
    port: int = 8765,
    open_browser: bool = True,
) -> None:
    server = make_server(db, config, host=host, port=port)
    actual_port = server.server_address[1]
    url = f"http://{host}:{actual_port}"
    print(f"Doc-Tidy 本地控制台已启动: {url}  (按 Ctrl+C 退出)")
    if open_browser:
        timer = threading.Timer(0.5, lambda: webbrowser.open(url))
        timer.daemon = True
        timer.start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止服务。")
    finally:
        server.server_close()
