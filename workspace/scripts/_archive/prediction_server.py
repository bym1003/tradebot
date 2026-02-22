from __future__ import annotations

import argparse
import json
import os
import sys
from collections import deque
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


ROOT_DIR = Path(__file__).resolve().parents[1]
DEFAULT_LOG_PATH = ROOT_DIR / "logs" / "prediction_history.jsonl"
DEFAULT_TEMPLATE_PATH = ROOT_DIR / "templates" / "prediction_dashboard.html"


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _read_jsonl_tail(path: Path, limit: int) -> list[dict]:
    if not path.exists():
        return []
    limit = max(1, min(limit, 5000))
    items: deque[dict] = deque(maxlen=limit)
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            row = line.strip()
            if not row:
                continue
            try:
                items.append(json.loads(row))
            except Exception:
                continue
    return list(items)


def _extract_symbols(items: list[dict]) -> list[str]:
    symbols = sorted({str(x.get("symbol", "")).upper() for x in items if x.get("symbol")})
    return [s for s in symbols if s]


def _latest_by_symbol(items: list[dict]) -> dict[str, dict]:
    latest: dict[str, dict] = {}
    for row in items:
        sym = str(row.get("symbol", "")).upper()
        if not sym:
            continue
        latest[sym] = row
    return latest


class PredictionHandler(BaseHTTPRequestHandler):
    log_path: Path = DEFAULT_LOG_PATH
    template_path: Path = DEFAULT_TEMPLATE_PATH

    def _send_json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_html(self, html: str, status: int = 200) -> None:
        body = html.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)

        if path in ("/", "/dashboard", "/prediction-dashboard"):
            if not self.template_path.exists():
                self._send_html("<h1>Template not found</h1>", status=404)
                return
            self._send_html(self.template_path.read_text(encoding="utf-8"))
            return

        if path == "/api/predictions":
            symbol = (query.get("symbol", [""])[0] or "").upper().strip()
            limit = int(query.get("limit", [800])[0])
            raw_items = _read_jsonl_tail(self.log_path, max(limit * 3, 200))
            data = [x for x in raw_items if not x.get("error")]
            if symbol:
                data = [x for x in data if str(x.get("symbol", "")).upper() == symbol]
            data = data[-limit:]
            self._send_json(
                {
                    "ok": True,
                    "server_time": _utc_now_iso(),
                    "symbols": _extract_symbols(raw_items),
                    "latest": _latest_by_symbol(raw_items),
                    "items": data,
                    "count": len(data),
                }
            )
            return

        if path == "/health":
            self._send_json(
                {
                    "ok": True,
                    "server_time": _utc_now_iso(),
                    "log_path": str(self.log_path),
                    "template_path": str(self.template_path),
                }
            )
            return

        self._send_json({"ok": False, "error": "Not Found"}, status=404)


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Prediction monitor web server sidecar.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8001)
    parser.add_argument("--log-path", default=str(DEFAULT_LOG_PATH))
    parser.add_argument("--template-path", default=str(DEFAULT_TEMPLATE_PATH))
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    PredictionHandler.log_path = Path(args.log_path)
    PredictionHandler.template_path = Path(args.template_path)
    server = HTTPServer((args.host, args.port), PredictionHandler)

    print(f"[prediction-server] http://{args.host}:{args.port}")
    print(f"[prediction-server] dashboard: /")
    print(f"[prediction-server] api: /api/predictions")
    print(f"[prediction-server] log path: {PredictionHandler.log_path}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
