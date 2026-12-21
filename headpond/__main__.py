"""Run Headpond's local HTTP API and dashboard."""

import argparse
from contextlib import closing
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
from .preview import parse_limit, preflight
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
    "/planner.js": ("planner.js", "text/javascript; charset=utf-8"),
    "/planner.css": ("planner.css", "text/css; charset=utf-8"),
    "/dashboard.css": ("dashboard.css", "text/css; charset=utf-8"),
    "/dashboard.js": ("dashboard.js", "text/javascript; charset=utf-8"),
}
for page in ("adaptive", "spend", "private-intake"):
    ASSETS["/" + page] = (page + ".html", "text/html; charset=utf-8")
    ASSETS["/" + page + ".js"] = (page + ".js", "text/javascript; charset=utf-8")
ASSETS["/routing.js"] = ("routing.js", "text/javascript; charset=utf-8")
ASSETS["/routing.css"] = ("routing.css", "text/css; charset=utf-8")
ASSETS["/routing"] = ("routing-live.html", "text/html; charset=utf-8")
ASSETS["/routing-live.js"] = ("routing-live.js", "text/javascript; charset=utf-8")
ASSETS["/routing-live.css"] = ("routing-live.css", "text/css; charset=utf-8")
LOCAL_HOST = re.compile(r"(?:localhost|127\.0\.0\.1|\[::1\])(?::[0-9]{1,5})?\Z")
RECEIPT_PATH = re.compile(r"/api/runs/([a-f0-9]{32})/receipt\Z")
OUTCOME_PATH = re.compile(r"/api/runs/([a-f0-9]{32})/outcome\Z")
MAX_BODY = 262_144


class Server(ThreadingHTTPServer):
    def __init__(self, address, policy, ledger, designer=None, *, estimate_limit=None, adaptive=False):
        self.estimate_limit = estimate_limit
        self.designer = designer
        self.policy = policy
        self.ledger = ledger
        self.live = None
        if adaptive:
            from .spending import Spend
            if (not policy.demo or not designer or designer.disabled or designer.token or designer.registry
                    or not {"vendor.intake", "vendor.intake.public"} <= policy.workflows.keys()
                    or any(d["adapter"] != "demo" for d in designer.deployments().values())):
                raise ValueError("Use the bundled simulated adaptive policy without model credentials.")
            ledger.spending = Spend(ledger, designer, {"threshold_usd": "0.000417", "expires_seconds": 300},
                                    estimate_limit=estimate_limit)
        elif designer and (designer.token or designer.document.get("routing_pilots")):
            from .live_routing import LiveRouting
            self.live = LiveRouting(designer, estimate_limit)
            ledger.live = self.live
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
        gate = getattr(self.server.ledger, "spending", None)
        if gate is not None:
            with gate.guard():
                return self.dispatch_local(method, gate, bool(origin) and self.headers.get("X-HeadPond-Review") == "browser")
        return self.dispatch_local(method)

    def dispatch_local(self, method, gate=None, reviewer=False):
        target = urlsplit(self.path)
        path = target.path
        designer = self.server.designer
        if method == "GET" and path == "/api/features":
            return self.json_reply(200, {"adaptive": gate is not None})
        if gate and (path == "/api/adaptive" or path.startswith("/api/spend")):
            return self.json_reply(200, gate.dispatch(method, path, self.read_body, reviewer))
        if path == "/api/routing" or path.startswith("/api/routing/"):
            if not self.server.live or not designer.token:
                raise RequestError("setup", "Enable operator access on the standard gateway first.", 403)
            designer.authorize(self.headers.get("Authorization", ""))
            if method == "GET" and path == "/api/routing":
                return self.json_reply(200, self.server.live.catalog())
            if method == "POST" and path.startswith("/api/routing/"):
                return self.json_reply(200, self.server.live.act(path[len("/api/routing/"):], self.read_body()))
            raise RequestError("not_found", "Unknown routing operation.", 404)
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

        if gate and path.startswith("/api/vendor/") and "vendor.intake" in policy.workflows:
            from . import vendor, vendor_routing
            if method == "GET" and path == "/api/vendor/fixtures":
                return self.json_reply(200, vendor_routing.fixtures())
            if method == "GET" and path == "/api/vendor/reviews":
                return self.json_reply(200, vendor.reviews(ledger, policy))
            if path == "/api/vendor/routing":
                if method == "GET":
                    return self.json_reply(200, vendor_routing.catalog(policy, designer))
                if method == "PUT":
                    if not reviewer:
                        raise RequestError("browser_only", "Use the local review page.", 403)
                    return self.json_reply(200, vendor_routing.configure(policy, designer, self.read_body()))
            if method == "POST" and path == "/api/vendor/routing/preview":
                body = self.read_body()
                fixtures = vendor_routing.fixtures()
                if (set(body) != {"workflow", "fixture"} or not isinstance(body["fixture"], str)
                        or body["fixture"] not in fixtures):
                    raise RequestError("invalid_preview", "Choose a bundled fixture and workflow.")
                return self.json_reply(200, vendor_routing.explain(
                    policy, body["workflow"], fixtures[body["fixture"]], designer))

        if method == "GET":
            if path == "/api/model-access" and designer:
                mode = "disabled" if designer.disabled and designer.token else "unlock" if designer.token else "setup"
                return self.json_reply(200, {"mode": mode, "designer": "disabled" if designer.disabled else
                                            "unlock" if designer.token else "demo"})
            receipt_match = RECEIPT_PATH.fullmatch(path)
            if receipt_match:
                receipt = ledger.receipt(receipt_match[1])
                if receipt is None:
                    raise RequestError("unknown_run", "That request was not found.", 404)
                return self.json_reply(200, receipt)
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
                if self.server.live:
                    with designer.lock:
                        policy = designer.active
                        pilots = self.server.live.pilots()
                else:
                    pilots = {}
                return self.json_reply(200, {"revision": policy.revision, "demo": policy.demo,
                    "estimate_limit_nano": self.server.estimate_limit,
                    "intake": {"id": AUTO, "classifier": policy.intake.classifier.model,
                               "mode": policy.intake.mode, "cases": list(policy.intake.cases),
                               "sample_id": next(iter(policy.intake.examples))}
                              if policy.intake else None,
                    "workflows": [
                    {"id": item.id, "label": item.label, "data_class": item.data_class,
                     "threshold": item.complexity_characters, "pilot_mode": pilots.get(item.id, {}).get("mode", "off"),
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
        limit = self.server.estimate_limit
        if method == "POST" and path == "/api/preview":
            return self.json_reply(200, preflight(policy, self.read_body(), limit, inspect=True))
        if method == "POST" and path == "/api/comparisons":
            body = self.read_body()
            if set(body) != {"workflow"}:
                raise RequestError("invalid_case", "Supply one configured comparison workflow.")
            result = compare(policy, ledger, body["workflow"],
                             check=lambda request: preflight(policy, request, limit))
            return self.json_reply(200, result)
        if method == "POST" and path == "/v1/chat/completions":
            run_id, response = route(policy, ledger, preflight(policy, self.read_body(), limit))
            return self.json_reply(200, response, run_id)
        outcome_match = OUTCOME_PATH.fullmatch(path)
        if method == "PUT" and outcome_match:
            body = self.read_body()
            if (set(body) - {"status", "evidence_checked"} or body.get("status") not in ("accepted", "rejected")
                    or type(body.get("evidence_checked", False)) is not bool):
                raise RequestError("invalid_outcome", "Select accepted or rejected.")
            result = ledger.outcome(outcome_match[1], body["status"], evidence_checked=body.get("evidence_checked", False))
            if result == "trial_review":
                raise RequestError(result, "Review both comparisons together in Adaptive routing.", 409)
            if result == "evidence_missing":
                raise RequestError(result, "Obtain Operations signoff before accepting this result.", 409)
            if result == "evidence_unchecked":
                raise RequestError(result, "Review the source evidence before accepting this result.", 409)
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


def database_for_mode(adaptive):
    # Ledger startup recovers unfinished runs. Check the file before that can happen.
    if adaptive:
        path = Path(os.environ.get("HEADPOND_ADAPTIVE_DB", "data/adaptive.sqlite3"))
    else:
        path = Path(os.environ.get("HEADPOND_DB", "data/headpond.sqlite3"))
    if path.is_file() and path.stat().st_size:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if tables and ("adaptive_events" in tables) != adaptive:
            raise ValueError("Use different database files for the standard gateway and the routing lab.")
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adaptive", action="store_true", help="Run the isolated automatic routing simulator.")
    args = parser.parse_args()
    try:
        adaptive = args.adaptive
        config = "config/adaptive.json" if adaptive else os.environ.get("HEADPOND_CONFIG", "config/demo.json")
        if not adaptive and Path(config).resolve() == Path("config/adaptive.json").resolve():
            raise ValueError("Start the routing lab with python3 -m headpond --adaptive.")
        if adaptive and (os.environ.get("HEADPOND_DESIGNER_TOKEN") or os.environ.get("HEADPOND_DESIGNER") == "off"):
            raise ValueError("Start the routing lab from a clean shell with the demo designer enabled and no operator token.")
        seed = json.loads(Path(config).read_text(encoding="utf-8"))
        ledger = Ledger(database_for_mode(adaptive))
        designer = Designer(seed, ledger, os.environ.get("HEADPOND_DESIGNER_TOKEN"),
                            os.environ.get("HEADPOND_DESIGNER") == "off")
        policy = designer.active
        host = os.environ.get("HEADPOND_HOST", "127.0.0.1")
        port = int(os.environ.get("HEADPOND_PORT", "8097" if adaptive else "8080"))
        configured = os.environ.get("HEADPOND_MAX_ESTIMATE_USD")
        limit = parse_limit(configured) if configured is not None else None
        with Server((host, port), policy, ledger, designer, estimate_limit=limit, adaptive=adaptive) as server:
            print(f"Headpond listening on {host}:{server.server_port} with policy {designer.active.revision}", flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
    except (KeyError, TypeError, ValueError, OSError, sqlite3.Error, RequestError) as error:
        raise SystemExit(f"Headpond could not start: {error}") from error


if __name__ == "__main__":
    main()
