"""Check outbound request shape and metering against an isolated fake upstream."""

import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from headpond.ledger import Ledger
from headpond.policy import load_policy
from headpond.router import RequestError, route


class FakeCompletion(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        incoming = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.calls.append((self.path, self.headers["Authorization"], incoming))
        if self.server.failure:
            self.send_error(503)
            return
        result = {
            "id": "upstream-id", "model": "fixture-2026-v2",
            "choices": [{"message": {"content": "Fixture summary"}, "finish_reason": "stop"}],
        }
        if self.server.report_usage:
            result["usage"] = {
                "prompt_tokens": 10, "completion_tokens": 2,
                "prompt_tokens_details": {"cached_tokens": 4},
            }
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(result).encode())


class ProviderContract(unittest.TestCase):
    def test_real_adapter_cost_and_missing_usage(self):
        with ThreadingHTTPServer(("127.0.0.1", 0), FakeCompletion) as upstream, tempfile.TemporaryDirectory() as tmp:
            upstream.report_usage = True
            upstream.failure = False
            upstream.calls = []
            thread = threading.Thread(target=upstream.serve_forever, daemon=True)
            thread.start()
            self.addCleanup(thread.join)
            directory = Path(tmp)
            example = json.loads(Path("config/openai.example.json").read_text())
            deployment = example["deployments"]["local-text"]
            deployment.update(
                endpoint=f"http://127.0.0.1:{upstream.server_port}/v1/chat/completions",
                model="fixture-model", token_env="HEADPOND_TEST_TOKEN",
                input_usd_per_million="2.00", output_usd_per_million="4.00",
            )
            config = directory / "test.json"
            config.write_text(json.dumps(example))
            policy = load_policy(config)
            ledger = Ledger(directory / "ledger.db")
            data = {"model": "summarize", "messages": [{"role": "user", "content": "Synthetic."}]}
            try:
                with patch.dict(os.environ, {"HEADPOND_TEST_TOKEN": "synthetic-test-token"}):
                    _, output = route(policy, ledger, data)
                    self.assertEqual("fixture-2026-v2", output["model"])
                    self.assertEqual(12, output["usage"]["total_tokens"])
                    metered = ledger.dashboard(mode="openai")["runs"][0]["attempts"][0]
                    self.assertEqual(28000, metered["cost_nano"])
                    self.assertEqual(4, metered["cached_input_tokens"])
                    self.assertEqual("provider_reported", metered["usage_source"])
                    upstream.report_usage = False
                    _, unmetered = route(policy, ledger, data)
                    self.assertNotIn("usage", unmetered)
                    upstream.failure = True
                    with self.assertRaisesRegex(RequestError, "could not complete"):
                        route(policy, ledger, data)
                self.assertEqual(3, len(upstream.calls))
                path, credential, payload = upstream.calls[0]
                self.assertEqual(("/v1/chat/completions", "Bearer synthetic-test-token"), (path, credential))
                self.assertEqual({"model": "fixture-model", "messages": data["messages"],
                                  "stream": False, "max_tokens": 256}, payload)
                totals = ledger.dashboard(mode="openai")["totals"]
                self.assertEqual((3, 1, 1, 28000), tuple(totals[k] for k in ("attempts", "measured", "priced", "cost_nano")))
            finally:
                upstream.shutdown()

    def test_restricted_workflow_rejects_hosted_route_at_startup(self):
        config = json.loads(Path("config/demo.json").read_text())
        config["workflows"]["invoice.extract"]["routes"][1] = "hosted-standard"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "policy.json"
            path.write_text(json.dumps(config))
            with self.assertRaisesRegex(ValueError, "exceeds the allowed boundary"):
                load_policy(path)


if __name__ == "__main__":
    unittest.main()
