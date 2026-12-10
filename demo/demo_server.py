# -*- coding: utf-8 -*-
"""demo_server —— Test Brain 网页体验客户端（M 系列演示用）。

零依赖（stdlib）。启动：python server/demo_server.py
  → 浏览器打开 http://localhost:8765

仅本机演示用：只读接口全开放，data.fetch/task.run 走与 MCP 相同的门禁
（G4/G5/G6），审计同样落 kb/runs/。
"""
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server"))

import kb_core
import kb_data
import kb_task
import demo_agent

DEMO_VERSION = "1.4.5"
STARTED_AT = time.strftime("%Y-%m-%d %H:%M:%S")

KB_DIR = Path(__file__).resolve().parent.parent / "kb"
PAGE = Path(__file__).resolve().parent.parent / "demo_client" / "demo_client.html"
PORT = 8765

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def _body(handler) -> dict:
    n = int(handler.headers.get("Content-Length") or 0)
    return json.loads(handler.rfile.read(n).decode("utf-8")) if n else {}


def _resp(handler, obj, status=200):
    data = json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(data)))
    handler.end_headers()
    handler.wfile.write(data)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):  # 静默访问日志
        pass

    def _dispatch(self, fn, handler_fn):
        try:
            handler_fn()
        except kb_core.KbError as e:
            _resp(fn, {"ok": False, "error": str(e)}, 200)
        except (kb_data.FetchDenied, kb_task.TaskDenied) as e:
            _resp(fn, {"ok": False, "denied": True, "reason": str(e)}, 200)
        except Exception as e:
            _resp(fn, {"ok": False, "error": f"{type(e).__name__}: {e}"}, 500)

    def do_GET(self):
        p = urlparse(self.path).path

        if p in ("/", "/demo"):
            html = PAGE.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")  # 防浏览器缓存旧版页面
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)
            return

        def run():
            if p == "/api/summary":
                _resp(self, {"ok": True, "data": kb_core.kb_summary(kb_dir=KB_DIR)})
            elif p == "/api/meta":
                _resp(self, {"ok": True, "data": {"version": DEMO_VERSION,
                                                  "started_at": STARTED_AT,
                                                  "pid": os.getpid()}})
            elif p == "/api/gaps":
                _resp(self, {"ok": True, "data": kb_core.kb_gaps(kb_dir=KB_DIR)})
            elif p == "/api/task_list":
                _resp(self, {"ok": True, "data": kb_task.task_list(kb_dir=KB_DIR)})
            elif p == "/api/models":
                import urllib.request
                from urllib.parse import parse_qs
                qs = parse_qs(urlparse(self.path).query)
                base = (qs.get("base") or [None])[0]
                url = base.rsplit("/chat/completions", 1)[0] if base else "http://localhost:1234/v1"
                with urllib.request.urlopen(f"{url}/models", timeout=5) as r:
                    ms = json.loads(r.read().decode("utf-8"))["data"]
                _resp(self, {"ok": True, "data": [m["id"] for m in ms]})
            else:
                _resp(self, {"ok": False, "error": "not found"}, 404)

        self._dispatch(self, run)

    def do_POST(self):
        p = urlparse(self.path).path
        body = _body(self)

        def run():
            if p == "/api/search":
                _resp(self, {"ok": True, "data": kb_core.kb_search(
                    body.get("query", ""), etype=body.get("type") or None,
                    kb_dir=KB_DIR, limit=body.get("limit", 10))})
            elif p == "/api/get":
                _resp(self, {"ok": True, "data": kb_core.kb_get(body["id"], kb_dir=KB_DIR)})
            elif p == "/api/trace":
                _resp(self, {"ok": True, "data": kb_core.kb_trace(
                    body["id"], body.get("direction", "both"),
                    body.get("depth", 5), body.get("include_pending", False), kb_dir=KB_DIR)})
            elif p == "/api/howto":
                _resp(self, {"ok": True, "data": kb_core.kb_howto(body["topic"], kb_dir=KB_DIR)})
            elif p == "/api/ingest":
                _resp(self, {"ok": True, "data": kb_core.kb_ingest(
                    body["text"], agent=body.get("agent", "demo-web"), kb_dir=KB_DIR)})
            elif p == "/api/propose":
                _resp(self, {"ok": True, "data": kb_core.kb_propose(body["diff"], kb_dir=KB_DIR)})
            elif p == "/api/data_fetch":
                params = dict(body.get("params") or {})
                if body.get("confirm_stale"):
                    params["confirm_stale"] = True
                r = kb_data.data_fetch(body["dataset_id"], params,
                                       agent=body.get("agent", "demo-web"), kb_dir=KB_DIR)
                _resp(self, {"ok": True, "data": r})
            elif p == "/api/task_preview":
                _resp(self, {"ok": True, "data": kb_task.task_preview(
                    body["id"], body.get("params") or {},
                    agent=body.get("agent", "demo-web"), kb_dir=KB_DIR)})
            elif p == "/api/task_run":
                _resp(self, {"ok": True, "data": kb_task.task_run(
                    body["id"], body.get("params") or {},
                    body.get("preview_token", ""), body.get("confirm_steps"),
                    agent=body.get("agent", "demo-web"), kb_dir=KB_DIR)})
            elif p == "/api/model_test":
                _resp(self, {"ok": True, "data": demo_agent.model_test(
                    body.get("model") or "", body.get("base"))})
            elif p == "/api/chat":
                _resp(self, {"ok": True, "data": demo_agent.chat(
                    body["question"], body.get("model") or demo_agent.DEFAULT_MODEL,
                    body.get("base"), conn=self.connection)})
            elif p == "/api/models":
                import urllib.request
                from urllib.parse import parse_qs
                qs = parse_qs(urlparse(self.path).query)
                base = (qs.get("base") or [None])[0]
                url = base.rsplit("/chat/completions", 1)[0] if base else "http://localhost:1234/v1"
                with urllib.request.urlopen(f"{url}/models", timeout=5) as r:
                    ms = json.loads(r.read().decode("utf-8"))["data"]
                _resp(self, {"ok": True, "data": [m["id"] for m in ms]})
            else:
                _resp(self, {"ok": False, "error": "not found"}, 404)

        self._dispatch(self, run)


if __name__ == "__main__":
    print(f"Test Brain Demo：http://localhost:{PORT}  （Ctrl+C 停止）")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
