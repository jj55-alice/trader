"""표준 라이브러리 기반 대시보드 서버 (의존성 없음).

  GET /              → HTML 페이지 (자동 새로고침)
  GET /api/status    → 경량 스냅샷 (포지션 손익 + watchlist 현재가)
  GET /api/signals   → 중량 스냅샷 (8규칙 평가)
"""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from trader import config
from trader.broker.kis import KISClient
from trader.dashboard import snapshot
from trader.dashboard.page import PAGE_HTML
from trader.live.paper_trader import PositionStore


def make_handler(client: KISClient, params):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # 콘솔 소음 억제
            pass

        def _send(self, code, body: bytes, ctype: str):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj):
            self._send(200, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8")

        def do_GET(self):
            try:
                if self.path == "/" or self.path.startswith("/index"):
                    self._send(200, PAGE_HTML.encode(), "text/html; charset=utf-8")
                elif self.path.startswith("/api/status"):
                    store = PositionStore()
                    wl = config.load_watchlist()
                    self._json(snapshot.status_snapshot(client, store, wl))
                elif self.path.startswith("/api/signals"):
                    wl = config.load_watchlist()
                    self._json(snapshot.signals_snapshot(client, params, wl))
                else:
                    self._send(404, b"not found", "text/plain")
            except Exception as e:  # noqa: BLE001
                self._send(500, json.dumps({"error": str(e)}).encode(), "application/json")

    return Handler


def serve(host: str = "127.0.0.1", port: int = 8787) -> None:
    cfg = config.load_kis_config()
    params = config.load_strategy_params()
    client = KISClient(cfg)
    client.issue_token()
    httpd = ThreadingHTTPServer((host, port), make_handler(client, params))
    print(f"대시보드: http://{host}:{port}  ({'모의투자' if cfg.paper else '실거래'})")
    print("Ctrl+C 로 종료")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n종료")
        httpd.shutdown()
