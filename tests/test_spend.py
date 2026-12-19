"""Workflow estimates should fail before model dispatch or ledger writes."""

import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from headpond.__main__ import Server
from headpond.ledger import Ledger
from headpond.policy import parse_policy
from headpond.preview import parse_limit
from headpond.router import RequestError


class SpendTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.ledger = Ledger(Path(directory.name) / "ledger.db")
        self.document = json.loads(Path("config/demo.json").read_text())
        self.server = Server(("127.0.0.1", 0), parse_policy(self.document), self.ledger)
        self.addCleanup(self.server.server_close)
        Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.shutdown)
        self.base = "http://127.0.0.1:" + str(self.server.server_port)
        self.request = {"model": "invoice.extract", "messages": [
            {"role": "user", "content": self.document["workflows"]["invoice.extract"]["sample"]}]}

    def call(self, path, data=None, status=200):
        req = Request(self.base + path, data=json.dumps(data).encode() if data else None,
                      headers={"Content-Type": "application/json"})
        try:
            response = urlopen(req, timeout=5)
        except HTTPError as error:
            response = error
        with response:
            self.assertEqual(response.code, status)
            if status != 200:
                self.assertIsNone(response.headers.get("X-Headpond-Run-Id"))
            return json.load(response)

    def helper(self, *args):
        payload = {"workflow": self.request["model"], "text": self.request["messages"][0]["content"]}
        return subprocess.run([sys.executable, "skills/headpond/scripts/headpond_call.py", *args],
                              env=dict(os.environ, HEADPOND_PORT=str(self.server.server_port)),
                              input=json.dumps(payload), text=True, capture_output=True, timeout=8)

    def test_amounts(self):
        self.assertEqual(parse_limit("0.000000001"), 1)
        self.assertEqual(parse_limit("0"), 0)
        for value in [None, 0, True, "", "-1", "0.0000000001", "1e9", "NaN", "1000000"]:
            with self.subTest(value=value), self.assertRaises(RequestError):
                parse_limit(value)

    def test_operator_guard_includes_retries_and_cannot_be_relaxed(self):
        quote = self.call("/api/preview", self.request)
        total = quote["estimated_cost_nano"]
        self.server.estimate_limit = total - 1
        larger = dict(self.request, headpond_max_estimate_usd="1")
        with patch("headpond.providers.complete", side_effect=AssertionError):
            plan = self.call("/api/preview", larger)
            self.assertEqual(plan["decision"], "over_limit")
            self.assertEqual(plan["limit_nano"], total - 1)
            self.assertEqual(self.call("/v1/chat/completions", larger, 409)["error"]["code"], "over_limit")
            self.server.estimate_limit = 0
            self.call("/api/comparisons", {"workflow": "summarize"}, 409)
        self.assertEqual(self.ledger.dashboard()["totals"]["runs"], 0)
        self.server.estimate_limit = total
        self.assertEqual(self.call("/api/preview", self.request)["decision"], "within_limit")
        self.assertEqual(self.call("/v1/chat/completions", self.request)["headpond_receipt"]["cost_nano"], 556600)

    def test_request_limits_and_unknown_prices(self):
        self.call("/v1/chat/completions", dict(self.request, headpond_max_estimate_usd="0"), 409)
        self.call("/v1/chat/completions", dict(self.request, headpond_max_estimate_usd=1), 400)
        self.call("/v1/chat/completions", dict(self.request, headpond_policy_revision="old"), 409)
        del self.document["deployments"]["private-standard"]["input_usd_per_million"]
        self.server.policy = parse_policy(self.document)
        self.server.estimate_limit = 100000000
        self.assertEqual(self.call("/api/preview", self.request)["decision"], "unpriced")
        self.assertEqual(self.call("/v1/chat/completions", self.request, 409)["error"]["code"], "unpriced")
        self.assertEqual(self.ledger.dashboard()["totals"]["runs"], 0)

    def test_skill_preview_run_review_and_receipt(self):
        quote = json.loads(self.helper("--preview", "--max-estimate-usd", "0").stdout)
        self.assertEqual(quote["decision"], "over_limit")
        self.assertNotIn("INV-2045", json.dumps(quote))
        blocked = self.helper("--stdin-json", "--max-estimate-usd", "0")
        self.assertIn("over limit", blocked.stderr)
        self.assertNotEqual(blocked.returncode, 0)
        self.assertEqual(self.ledger.dashboard()["totals"]["runs"], 0)
        answer = json.loads(self.helper("--stdin-json", "--revision", quote["revision"],
                                        "--max-estimate-usd", "0.01").stdout)
        self.assertEqual(answer["usage"]["total_tokens"], 64)
        self.assertIsNone(answer["receipt"]["outcome"])
        run = answer["run_id"]
        self.ledger.outcome(run, "accepted")
        receipt = json.loads(self.helper("--receipt", run).stdout)
        self.assertEqual(receipt, dict(answer["receipt"], outcome="accepted"))
        self.assertEqual(receipt["input_tokens"] + receipt["output_tokens"], 104)
        self.assertNotIn("INV-2045", json.dumps(receipt))
        self.call("/api/runs/" + "a"*32 + "/receipt", status=404)
        self.assertNotEqual(self.helper("--receipt", "../bad").returncode, 0)
        self.assertEqual(self.ledger.dashboard()["totals"]["runs"], 1)

    def test_decline_second_comparison_arm_before_first_call(self):
        # The known label is routable, but automatic intake would need an external model.
        self.document["deployments"]["judge"] = dict(
            adapter="openai", boundary="private", model="classifier",
            endpoint="http://127.0.0.1:9000/v1/chat/completions")
        self.document["intake"]["classifier_deployment"] = "judge"
        self.server.policy = parse_policy(self.document)
        self.server.estimate_limit = parse_limit("1")
        with patch("headpond.providers.complete", side_effect=AssertionError), \
                patch("headpond.providers.openai_complete", side_effect=AssertionError):
            error = self.call("/api/comparisons", {"workflow": "summarize"}, 422)
            self.assertEqual(error["error"]["code"], "explicit_required")
        self.assertEqual(self.ledger.dashboard()["totals"]["runs"], 0)
