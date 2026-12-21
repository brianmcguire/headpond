"""Exercise the isolated simulator through the same gateway used in normal service."""

from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch

from headpond.__main__ import Server, database_for_mode, main
from headpond.designer import Designer
from headpond.ledger import Ledger


class RoutingLab(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.database = Path(folder.name) / "test.sqlite"
        self.seed = json.loads(Path("config/adaptive.json").read_text())
        self.start()
        self.addCleanup(self.stop)

    def start(self, limit=None):
        self.ledger = Ledger(self.database)
        self.designer = Designer(self.seed, self.ledger)
        self.server = Server(("127.0.0.1", 0), self.designer.active, self.ledger,
                             self.designer, estimate_limit=limit, adaptive=True)
        self.thread = Thread(target=self.server.serve_forever, args=(0.02,), daemon=True)
        self.thread.start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(2)

    def req(self, path, body=None, *, human=False, code=200, method=None):
        client = HTTPConnection("127.0.0.1", self.server.server_port, timeout=8)
        headers = {"Content-Type": "application/json"}
        if human:
            headers.update({"Origin": f"http://127.0.0.1:{self.server.server_port}",
                            "X-HeadPond-Review": "browser"})
        try:
            client.request(method or ("GET" if body is None else "POST"), path,
                           None if body is None else json.dumps(body), headers)
            result = client.getresponse()
            data = json.loads(result.read())
            if code is None:
                return result.status
            self.assertEqual(result.status, code, data)
            return data
        finally:
            client.close()

    def ask(self, access="public", fixture="complex", code=200):
        return self.req("/api/spend/request", dict(access=access, fixture=fixture), code=code)

    def decide(self, key, decision="approve", code=200, **extra):
        return self.req("/api/spend/decision", dict(run_id=key, decision=decision, **extra),
                        human=True, code=code)

    def limit(self, value, code=200):
        return self.req("/api/spend/limit", {"threshold_usd": value}, human=True, code=code)

    def runs(self):
        return self.req("/api/dashboard")["runs"]

    def threshold(self, value):
        return self.req("/api/vendor/routing", dict(workflow="vendor.intake.public",
                        strategy="local-first", threshold=value), human=True, method="PUT")


class Spending(RoutingLab):
    def test_database_selection_prevents_cross_mode_recovery(self):
        standard = self.database.with_name("normal.sqlite3")
        Ledger(standard)
        with patch.dict("os.environ", {"HEADPOND_DB": str(standard),
                                      "HEADPOND_ADAPTIVE_DB": str(self.database)}):
            self.assertEqual(database_for_mode(True), self.database)
            self.assertEqual(database_for_mode(False), standard)
        for mode, key, path in [(True, "HEADPOND_ADAPTIVE_DB", standard),
                                (False, "HEADPOND_DB", self.database)]:
            with patch.dict("os.environ", {key: str(path)}), self.assertRaisesRegex(ValueError, "different database"):
                database_for_mode(mode)

    def test_custom_revision_never_enables_simulator(self):
        config = self.database.with_name("standard.json")
        seed = json.loads(Path("config/demo.json").read_text())
        seed["revision"] = "adaptive-demo-v1"
        config.write_text(json.dumps(seed))
        env = {"HEADPOND_CONFIG": str(config), "HEADPOND_DB": str(config.with_suffix(".sqlite"))}
        with patch.dict("os.environ", env, clear=True), patch("sys.argv", ["headpond"]), \
                patch("headpond.__main__.Server") as server, patch("builtins.print"):
            main()
        self.assertFalse(server.call_args.kwargs["adaptive"])
        self.assertEqual(server.call_args.args[0][1], 8080)

    def test_pause_and_approve_exactly_once(self):
        quote = self.ask()
        key = quote["run_id"]
        self.assertEqual((quote["estimated_usd"], quote["state"]), ("0.0004436", "pending"))
        self.assertEqual(self.runs()[0]["attempts"], [])
        self.assertEqual(self.req("/api/spend/" + key)["rows"], [quote])
        self.decide(key, code=409, quote_id="outdated")
        self.decide(key, quote_id=quote["quote_id"])
        self.decide(key, code=409)
        run, = self.runs()
        self.assertEqual((run["id"], run["status"], run["outcome"]), (key, "validated", None))
        attempt, = run["attempts"]
        self.assertEqual(attempt["cost_nano"], 65200)

    def test_decline_expiry_and_restart_never_dispatch(self):
        declined = self.ask()["run_id"]
        self.decide(declined, "decline")
        self.decide(declined, code=409)
        with patch("headpond.spending.time.monotonic", return_value=-3600):
            # Create a request using an explicitly old deadline.
            with self.ledger.spending.guard():
                expired = self.ledger.spending.request({"access": "public", "fixture": "complex"})["run_id"]
        self.decide(expired, code=409)
        restart = self.ask()["run_id"]
        self.stop()
        self.start()
        self.decide(restart, code=409)
        for key in (declined, expired, restart):
            receipt = self.ledger.receipt(key)
            self.assertEqual(receipt["status"], "approval_declined" if key == declined else "approval_expired")
            self.assertFalse(receipt["attempts"])

    def test_reauthorization_and_decision_shape(self):
        key = self.ask()["run_id"]
        self.decide(key, code=400, model="another-model")
        self.req("/api/spend/decision", {"run_id": key, "decision": "approve"}, code=403)
        self.req("/api/spend/limit", {"threshold_usd": "1"}, code=403)
        self.limit("0.003")
        self.decide(key, code=409)
        self.assertFalse(self.runs()[0]["attempts"])
        self.limit("0")
        key = self.ask()["run_id"]
        self.threshold(956)
        self.decide(key, code=409)
        self.assertFalse(self.ledger.receipt(key)["attempts"])

    def test_racing_decisions(self):
        key = self.ask()["run_id"]
        with ThreadPoolExecutor(2) as pool:
            codes = pool.map(lambda _: self.decide(key, code=None), [1, 2])
            self.assertEqual(sorted(codes), [200, 409])
        self.assertEqual(len(self.ledger.receipt(key)["attempts"]), 1)

    def test_price_boundary_and_private_requests(self):
        for threshold in ("0.0004436", "0.001"):
            self.limit(threshold)
            self.assertEqual(self.ask()["state"], "automatic")
        self.limit("0")
        self.threshold(956)
        self.assertEqual(self.ask()["state"], "pending")
        self.threshold(957)
        self.assertEqual(self.ask()["state"], "local")
        for fixture in ("ready", "complex", "needs-evidence"):
            reply = self.ask("restricted", fixture)
            self.assertEqual(reply["state"], "local")
            self.assertEqual(self.ledger.receipt(reply["run_id"])["attempts"][0]["boundary"], "private")

    def test_hard_limit_wins_over_quote(self):
        self.stop()
        self.start(limit=0)
        self.limit("1")
        self.assertEqual(self.ask(code=409)["error"]["code"], "over_limit")
        self.assertEqual(self.req("/api/spend")["rows"], [])
        self.assertEqual(self.runs(), [])

    def test_unpriced_and_invalid_input(self):
        for value in ("NaN", "-1", "0.0000000001", True, "Infinity", "1e6"):
            self.limit(value, code=400)
        self.req("/api/spend/request", dict(access="public", fixture="ready", approve=True), code=400)
        self.assertEqual(self.runs(), [])
        self.stop()
        self.seed["deployments"]["hosted-economy-simulated"]["input_usd_per_million"] = None
        self.start()
        self.assertEqual(self.ask(code=409)["error"]["code"], "pricing_unavailable")
        self.assertFalse(self.runs()[0]["attempts"])

    def test_resume_only_the_hosted_retry(self):
        self.limit("0")
        body = dict(model="summarize", max_tokens=1,
                    messages=[dict(role="user", content="Summarize this short note")])
        self.req("/v1/chat/completions", body, code=402)
        run, = self.runs()
        self.assertEqual([a["boundary"] for a in run["attempts"]], ["private"])
        self.decide(run["id"], code=502)  # Both attempts hit the one-token cap.
        run, = self.runs()
        self.assertEqual([a["boundary"] for a in run["attempts"]], ["private", "hosted"])
        self.assertEqual(run["status"], "validation_failed")

    def test_retry_requires_a_new_quote(self):
        self.stop()
        self.seed.pop("intake")  # Hosted-only routes cannot participate in automatic intake.
        self.seed["workflows"]["summarize"]["routes"] = ["hosted-standard", "hosted-economy-simulated"]
        self.start()
        self.limit("0")
        body = dict(model="summarize", max_tokens=1, messages=[dict(role="user", content="Short note")])
        self.req("/v1/chat/completions", body, code=402)
        quote = self.req("/api/spend")["rows"][0]
        key = quote["run_id"]
        self.decide(key, code=402, quote_id=quote["quote_id"])
        retry = self.req("/api/spend")["rows"][0]
        self.assertEqual(retry["attempt"], 2)
        self.decide(key, code=409, quote_id=quote["quote_id"])
        self.decide(key, code=409)
        self.decide(key, "decline", quote_id=retry["quote_id"])
        self.assertEqual(len(self.ledger.receipt(key)["attempts"]), 1)
