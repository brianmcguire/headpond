"""Run Headpond's local HTTP API and dashboard."""

import json
import os
import re
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .ledger import Ledger
from .designer import Designer
from .intake import AUTO
from .router import RequestError, compare, route

STATIC = Path(__file__).with_name("static")
ASSETS = {
    "/models": ("models.html", "text/html; charset=utf-8"),
    "/models.js": ("models.js", "text/javascript; charset=utf-8"),
    "/models.css": ("models.css", "text/css; charset=utf-8"),
    "/headpond.png": ("headpond.png", "image/png"),
    "/designer": ("designer.html", "text/html; charset=utf-8"),
    "/designer.js": ("designer.js", "text/javascript; charset=utf-8"),
    "/designer.css": ("designer.css", "text/css; charset=utf-8"),
    "/": ("index.html", "text/html; charset=utf-8"),
    "/dashboard.css": ("dashboard.css", "text/css; charset=utf-8"),
    "/dashboard.js": ("dashboard.js", "text/javascript; charset=utf-8"),
}
LOCAL_HOST = re.compile(r"(?:localhost|127\.0\.0\.1|\[::1\])(?::[0-9]{1,5})?\Z")
OUTCOME_PATH = re.compile(r"/api/runs/([a-f0-9]{32})/outcome\Z")
MAX_BODY = 262_144


class Server(ThreadingHTTPServer):
    def __init__(self, address, policy, ledger, designer=None):
        self.designer = designer
        self.policy = policy
        self.ledger = ledger
        super().__init__(address, Handler)


class Handler(BaseHTTPRequestHandler):
    server_version = "Headpond"
    sys_version = ""

    def setup(self):
        self.request.settimeout(30)
        super().setup()

    def log_message(self, message, *args):
        # The base logger includes the raw request target. Headpond keeps that out of logs.
        pass

    def reply(self, status, body, content_type="application/json; charset=utf-8", run_id=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'")
        if run_id:
            self.send_header("X-Headpond-Run-Id", run_id)
        self.end_headers()
        self.wfile.write(body)

    def json_reply(self, status, document, run_id=None):
        self.reply(status, json.dumps(document, allow_nan=False).encode(), run_id=run_id)

    def read_body(self):
        length = self.headers.get("Content-Length", "")
        if self.headers.get("Transfer-Encoding") or not re.fullmatch(r"[0-9]{1,6}", length):
            raise RequestError("invalid_length", "Send a bounded JSON request with Content-Length.", 411)
        length = int(length)
        if not 1 <= length <= MAX_BODY:
            raise RequestError("invalid_size", "The request body is outside the allowed size.", 413)
        if self.headers.get_content_type() != "application/json":
            raise RequestError("invalid_content_type", "Use application/json.", 415)
        try:
            body = json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, RecursionError) as error:
            raise RequestError("invalid_json", "Send a JSON object.") from error
        if not isinstance(body, dict):
            raise RequestError("invalid_json", "Send a JSON object.")
        return body

    def dispatch(self, method):
        host = self.headers.get("Host", "")
        origin = self.headers.get("Origin")
        if not LOCAL_HOST.fullmatch(host) or (origin is not None and origin != "http://" + host):
            raise RequestError("local_only", "Use this preview from its localhost address.", 403)
        target = urlsplit(self.path)
        path = target.path
        designer = self.server.designer
        if designer and path.startswith("/api/models"):
            if not designer.token:
                raise RequestError("setup", "Set HEADPOND_DESIGNER_TOKEN to enable model management.", 403)
            designer.authorize(self.headers.get("Authorization", ""))
            if method == "GET" and path == "/api/models":
                return self.json_reply(200, designer.model_catalog())
            if method == "POST" and path in ("/api/models/save", "/api/models/remove", "/api/models/test", "/api/models/discover"):
                return self.json_reply(200, designer.model_action(path.rsplit("/", 1)[1], self.read_body()))
        if designer and path.startswith("/api/designer"):
            designer.authorize(self.headers.get("Authorization", ""))
            if method == "GET" and path == "/api/designer":
                return self.json_reply(200, designer.catalog())
            if method == "POST" and path in ("/api/designer/preview", "/api/designer/publish", "/api/designer/restore"):
                return self.json_reply(200, designer.apply(path.rsplit("/", 1)[1], self.read_body()))
        policy = designer.active if designer else self.server.policy
        ledger = self.server.ledger

        if method == "GET":
            if path == "/api/model-access" and designer:
                mode = "disabled" if designer.disabled and designer.token else "unlock" if designer.token else "setup"
                return self.json_reply(200, {"mode": mode, "designer": "disabled" if designer.disabled else
                                            "unlock" if designer.token else "demo"})
            if path == "/healthz":
                with ledger.connection() as db:
                    db.execute("SELECT 1 FROM runs LIMIT 1").fetchone()
                return self.json_reply(200, {"status": "ok"})
            if path in ASSETS:
                name, content_type = ASSETS[path]
                return self.reply(200, (STATIC / name).read_bytes(), content_type)
            if path == "/v1/models":
                return self.json_reply(200, {"object": "list", "data": [
                    {"id": name, "object": "model", "created": 0, "owned_by": "headpond"}
                    for name in [*policy.workflows, *([AUTO] if policy.intake else [])]
                ]})
            if path == "/api/workflows":
                return self.json_reply(200, {"revision": policy.revision, "demo": policy.demo,
                    "intake": {"id": AUTO, "classifier": policy.intake.classifier.model,
                               "mode": policy.intake.mode, "cases": list(policy.intake.cases),
                               "sample_id": next(iter(policy.intake.examples))}
                              if policy.intake else None,
                    "workflows": [
                    {"id": item.id, "label": item.label, "data_class": item.data_class,
                     "mode": item.routes[0].adapter, "sample": item.sample}
                    for item in policy.workflows.values()
                ]})
            if path == "/api/dashboard":
                query = parse_qs(target.query)
                workflow = query.get("workflow", [None])[0]
                mode = query.get("mode", ["demo" if policy.demo else "openai"])[0]
                if mode not in ("demo", "openai"):
                    raise RequestError("invalid_mode", "Choose demo or openai.")
                return self.json_reply(200, ledger.dashboard(workflow, mode))
        if method == "POST" and path == "/api/comparisons":
            body = self.read_body()
            if set(body) != {"workflow"}:
                raise RequestError("invalid_case", "Supply one configured comparison workflow.")
            return self.json_reply(200, compare(policy, ledger, body["workflow"]))
        if method == "POST" and path == "/v1/chat/completions":
            run_id, response = route(policy, ledger, self.read_body())
            return self.json_reply(200, response, run_id)
        outcome_match = OUTCOME_PATH.fullmatch(path)
        if method == "PUT" and outcome_match:
            body = self.read_body()
            if set(body) != {"status"} or body["status"] not in ("accepted", "rejected"):
                raise RequestError("invalid_outcome", "Select accepted or rejected.")
            result = ledger.outcome(outcome_match[1], body["status"])
            if result == "missing":
                raise RequestError("unknown_run", "That request was not found.", 404)
            if result == "conflict":
                raise RequestError("outcome_conflict", "This run cannot take that outcome.", 409)
            return self.json_reply(200, {"status": body["status"]})
        raise RequestError("not_found", "This endpoint does not exist.", 404)

    def handle_method(self, method):
        try:
            return self.dispatch(method)
        except RequestError as error:
            return self.json_reply(error.status, {"error": {"code": error.code, "message": str(error)}}, error.run_id)
        except ValueError:
            return self.json_reply(400, {"error": {"code": "invalid_request", "message": "Malformed request."}})
        except sqlite3.Error:
            return self.json_reply(503, {"error": {"code": "ledger_unavailable", "message": "The request ledger is unavailable."}})

    def do_GET(self):
        self.handle_method("GET")

    def do_POST(self):
        self.handle_method("POST")

    def do_PUT(self):
        self.handle_method("PUT")


def main():
    try:
        seed = json.loads(Path(os.environ.get("HEADPOND_CONFIG", "config/demo.json")).read_text(encoding="utf-8"))
        ledger = Ledger(os.environ.get("HEADPOND_DB", "data/headpond.sqlite3"))
        designer = Designer(seed, ledger, os.environ.get("HEADPOND_DESIGNER_TOKEN"),
                            os.environ.get("HEADPOND_DESIGNER") == "off")
        policy = designer.active
        host = os.environ.get("HEADPOND_HOST", "127.0.0.1")
        port = int(os.environ.get("HEADPOND_PORT", "8080"))
        with Server((host, port), policy, ledger, designer) as server:
            print(f"Headpond listening on {host}:{server.server_port} with policy {policy.revision}", flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
    except (KeyError, TypeError, ValueError, OSError, sqlite3.Error) as error:
        raise SystemExit(f"Headpond could not start: {error}") from error


if __name__ == "__main__":
    main()
