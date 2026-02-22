"""
Market Regime Lab — Lightweight HTTP Server
Serves the cyberpunk dashboard and exposes /api/status endpoint.
Port: 8002
"""

import json
import os
import sys
from http.server import HTTPServer, SimpleHTTPRequestHandler

# Reconfigure console for Windows
try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass

PORT = 8002

LOG_DIR = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), '..', 'runs',
    '2026-02-12T15-43-57Z-train01', 'logs'
)
STATUS_FILE = os.path.join(LOG_DIR, "regime_lab_status.json")

TEMPLATE_DIR = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), '..', 'templates'
)
DASHBOARD_FILE = os.path.join(TEMPLATE_DIR, "regime_dashboard.html")


class RegimeHandler(SimpleHTTPRequestHandler):
    """Custom handler for dashboard and API."""

    def do_GET(self):
        if self.path == "/" or self.path == "/dashboard":
            self._serve_dashboard()
        elif self.path == "/api/status":
            self._serve_status()
        else:
            self.send_error(404, "Not Found")

    def _serve_dashboard(self):
        """Serve the HTML dashboard."""
        try:
            with open(DASHBOARD_FILE, 'r', encoding='utf-8') as f:
                content = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(content.encode('utf-8'))))
            self.end_headers()
            self.wfile.write(content.encode('utf-8'))
        except FileNotFoundError:
            self.send_error(404, "Dashboard HTML not found")
        except Exception as e:
            self.send_error(500, str(e))

    def _serve_status(self):
        """Serve the regime lab status JSON."""
        try:
            if not os.path.exists(STATUS_FILE):
                data = {"error": "regime_lab.py not running yet", "last_update": "N/A"}
            else:
                with open(STATUS_FILE, 'r', encoding='utf-8') as f:
                    data = json.load(f)

            payload = json.dumps(data, ensure_ascii=False).encode('utf-8')
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(payload)
        except Exception as e:
            error_payload = json.dumps({"error": str(e)}).encode('utf-8')
            self.send_response(500)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(error_payload)))
            self.end_headers()
            self.wfile.write(error_payload)

    def log_message(self, format, *args):
        """Suppress noisy access logs, only print errors."""
        if args and "404" in str(args[1]) or "500" in str(args[1]):
            super().log_message(format, *args)


def main():
    print("=" * 60)
    print("  MARKET REGIME LAB — Dashboard Server")
    print(f"  http://localhost:{PORT}")
    print(f"  Dashboard: {DASHBOARD_FILE}")
    print(f"  Status:    {STATUS_FILE}")
    print("=" * 60)

    server = HTTPServer(("0.0.0.0", PORT), RegimeHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer stopped.")
        server.server_close()


if __name__ == "__main__":
    main()
