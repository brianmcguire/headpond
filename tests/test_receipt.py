"""Run receipts distinguish complete metering, validation and human decisions."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from headpond import providers
from headpond.intake import AUTO
from headpond.ledger import Ledger
from headpond.policy import parse_policy
from headpond.router import RequestError, route


class ReceiptTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ledger = Ledger(Path(tmp.name) / "test.sqlite")
        self.raw = json.loads(Path("config/demo.json").read_text())

    def send(self, workflow="invoice.extract", text=None):
        text = text or self.raw["workflows"]["invoice.extract"]["sample"]
        return route(parse_policy(self.raw), self.ledger,
                     {"model": workflow, "messages": [{"role": "user", "content": text}]})

    def test_retry_receipt_and_review(self):
        key, answer = self.send()
        receipt = answer["headpond_receipt"]
        self.assertEqual(receipt, self.ledger.receipt(key))
        self.assertEqual(receipt["run_id"], key)
        self.assertEqual(receipt["revision"], self.raw["revision"])
        self.assertEqual(receipt["strategy"], "explicit")
        self.assertEqual(receipt["status"], "validated")
        self.assertIsNone(receipt["outcome"])
        self.assertEqual([a["status"] for a in receipt["attempts"]], ["validation_failed", "validated"])
        self.assertEqual((receipt["input_tokens"], receipt["output_tokens"], receipt["cost_nano"]),
                         (58, 46, 556600))
        self.assertEqual(answer["usage"]["total_tokens"], 64)  # Last completion only.
        self.assertNotIn("INV-2045", json.dumps(receipt))
        self.ledger.outcome(key, "accepted")
        self.assertEqual(self.ledger.receipt(key), dict(receipt, outcome="accepted"))
        self.assertIsNone(self.ledger.receipt("0" * 32))

    def test_automatic_includes_classifier_and_excludes_provider_metadata(self):
        self.raw["deployments"]["judge"] = dict(
            adapter="openai", boundary="private", model="small",
            endpoint="http://127.0.0.1:9000/v1/chat/completions",
            input_usd_per_million="1", output_usd_per_million="2")
        self.raw["intake"]["classifier_deployment"] = "judge"
        classifier = providers.Completion('{"workflow":"invoice.extract"}', "stop",
                                          providers.Usage(12, 4), "internal-id")
        with patch.object(providers, "openai_complete", return_value=classifier):
            _, answer = self.send(AUTO)
        receipt = answer["headpond_receipt"]
        self.assertEqual(receipt["workflow"], "invoice.extract")
        self.assertEqual(receipt["strategy"], "automatic")
        self.assertEqual([a["number"] for a in receipt["attempts"]], [0, 1, 2])
        self.assertEqual((receipt["input_tokens"], receipt["output_tokens"], receipt["cost_nano"]),
                         (70, 50, 576600))
        for field in ("internal-id", "127.0.0.1", "INV-2045"):
            self.assertNotIn(field, json.dumps(receipt))

    def test_missing_usage_on_first_attempt_never_reports_partial_totals(self):
        first = providers.Completion("invalid", "stop", None, None)
        final = providers.Completion('{"category":"incident","priority":"high"}', "stop",
                                     providers.Usage(2, 4), None)
        with patch.object(providers, "complete", side_effect=[first, final]):
            _, answer = self.send("ticket.triage", "Service down")
        receipt = answer["headpond_receipt"]
        self.assertEqual(receipt["attempts"][1]["input_tokens"], 2)
        for field in ("input_tokens", "output_tokens", "cost_nano"):
            self.assertIsNone(receipt[field])

    def test_unknown_price_preserves_usage_and_zero_is_known(self):
        del self.raw["deployments"]["private-economy"]["input_usd_per_million"]
        _, answer = self.send()
        receipt = answer["headpond_receipt"]
        self.assertEqual((receipt["input_tokens"], receipt["output_tokens"]), (58, 46))
        self.assertIsNone(receipt["cost_nano"])
        with self.assertRaises(RequestError) as err:
            self.send(AUTO, "zzzz")
        abstention = self.ledger.receipt(err.exception.run_id)
        self.assertEqual(abstention["status"], "abstained")
        self.assertEqual(abstention["cost_nano"], 0)

    def test_empty_run_has_no_totals(self):
        key = self.ledger.begin_run("summarize", "general", "demo", "v1", "explicit")
        self.ledger.finish(key, "policy_denied")
        receipt = self.ledger.receipt(key)
        self.assertEqual(receipt["attempts"], [])
        for field in ("input_tokens", "output_tokens", "cost_nano"):
            self.assertIsNone(receipt[field])
