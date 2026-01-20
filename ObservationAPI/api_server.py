import json
import os
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from socketserver import ThreadingMixIn

# Import relativo quando executado dentro do nó MotherShip
BASE_DIR = Path(__file__).resolve().parent
PARENT = BASE_DIR.parent
if str(PARENT) not in sys.path:
    sys.path.append(str(PARENT))

from ObservationAPI import data_store

#
# Preferimos Flask, mas caímos para http.server se não estiver instalado
#
try:
    from flask import Flask, jsonify  # type: ignore

    app = Flask(__name__)

    @app.route("/health")
    def health():
        return jsonify({"status": "ok", "store": str(data_store._store_path())})

    @app.route("/rovers")
    def rovers():
        return jsonify({"rovers": data_store.rover_summaries()})

    @app.route("/missions")
    def missions():
        return jsonify({"missions": data_store.list_missions()})

    @app.route("/telemetry")
    def telemetry():
        return jsonify({"telemetry": data_store.list_telemetry()})

    @app.route("/state")
    def state():
        return jsonify(data_store.snapshot())

    def run_server(host: str, port: int):
        debug = os.getenv("OBS_API_DEBUG", "0") == "1"
        app.run(host=host, port=port, debug=debug)

except Exception:
    # Fallback sem Flask
    class ThreadingHTTPServer(ThreadingMixIn, HTTPServer):
        daemon_threads = True

    class Handler(BaseHTTPRequestHandler):
        def _json(self, payload, status=200):
            body = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):  # noqa: N802
            if self.path.startswith("/health"):
                return self._json({"status": "ok", "store": str(data_store._store_path())})
            if self.path.startswith("/rovers"):
                return self._json({"rovers": data_store.rover_summaries()})
            if self.path.startswith("/missions"):
                return self._json({"missions": data_store.list_missions()})
            if self.path.startswith("/telemetry"):
                return self._json({"telemetry": data_store.list_telemetry()})
            if self.path.startswith("/state"):
                return self._json(data_store.snapshot())
            return self._json({"error": "not found"}, status=404)

        def log_message(self, fmt, *args):
            # Silencia logs verbosos no fallback
            return

    def run_server(host: str, port: int):
        server = ThreadingHTTPServer((host, port), Handler)
        print(f"[ObservationAPI] Servidor simples em {host}:{port} (sem Flask)")
        server.serve_forever()


def main():
    host = os.getenv("OBS_API_HOST", "0.0.0.0")
    port = int(os.getenv("OBS_API_PORT", "8000"))
    run_server(host, port)


if __name__ == "__main__":
    main()
