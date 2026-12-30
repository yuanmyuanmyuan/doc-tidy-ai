from __future__ import annotations

import json
import re
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from doc_tidy.planner.executor import apply_run, rollback_run
from doc_tidy.storage.db import StateDB


def _make_handler(db: StateDB, static_dir: Path):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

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


def run_server(db: StateDB, host: str = "127.0.0.1", port: int = 8765) -> None:
    static_dir = Path(__file__).resolve().parent / "static"
    server = ThreadingHTTPServer((host, port), _make_handler(db, static_dir))
    print(f"Doc-Tidy 本地审核控制台已启动: http://{host}:{port}  (按 Ctrl+C 退出)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止服务。")
    finally:
        server.server_close()
