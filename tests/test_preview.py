"""Preview shares dispatch policy but never consults a provider or records a run."""

import json
from pathlib import Path
import unittest
from unittest.mock import patch

from headpond import providers
from headpond.intake import AUTO
from headpond.ledger import Ledger
from headpond.policy import parse_policy
from headpond.preview import preview
from headpond.router import RequestError


class PreviewTests(unittest.TestCase):
    def setUp(self):
        self.raw = json.loads(Path("config/demo.json").read_text())
        for module, operation in [(providers, "complete"), (providers, "openai_complete"), (Ledger, "connection")]:
            self.enterContext(patch.object(module, operation, side_effect=AssertionError(operation)))

    def request(self, workflow, text, **options):
        return preview(parse_policy(self.raw), dict(
            model=workflow, messages=[{"role": "user", "content": text}], **options))

    def test_quote_includes_retry_and_uses_utf8_bytes_for_cost(self):
        result = preview(parse_policy(self.raw), {
            "model": "summarize", "max_completion_tokens": 5,
            "messages": [{"role": "system", "content": "A"}, {"role": "user", "content": "🐸é"}],
        })
        self.assertEqual(result, {
            "workflow": "summarize", "strategy": "explicit", "revision": self.raw["revision"],
            "mode": "demo", "data_class": "general", "estimated_input_tokens": 13, "max_output_tokens": 5,
            "routes": [
                {"deployment": "private-economy", "model": "demo-economy", "boundary": "private",
                 "reason": "workflow_default", "estimated_cost_nano": 22400},
                {"deployment": "hosted-standard", "model": "demo-hosted", "boundary": "hosted",
                 "reason": "validation_escalation", "estimated_cost_nano": 66000},
            ],
            "estimated_cost_nano": 88400,
        })

    def test_length_threshold_and_automatic_private_boundary(self):
        text = self.raw["intake"]["examples"]["summarize"][0].ljust(180, "🐸")
        below = self.request("summarize", text[:-1])
        self.assertEqual(len(below["routes"]), 2)
        explicit = self.request("summarize", text)
        hosted, = explicit["routes"]
        self.assertEqual((hosted["boundary"], hosted["reason"]), ("hosted", "input_threshold"))
        self.assertEqual(explicit["estimated_cost_nano"], hosted["estimated_cost_nano"])
        automatic = self.request(AUTO, text)
        private, = automatic["routes"]
        self.assertEqual((private["boundary"], private["reason"]), ("private", "private_intake"))
        self.assertEqual((automatic["workflow"], automatic["strategy"]), ("summarize", "automatic"))
        self.assertEqual(automatic["max_output_tokens"], 256)

    def test_incomplete_pricing_preserves_zero_and_unknown(self):
        deployments = self.raw["deployments"]
        deployments["private-economy"].update(input_usd_per_million="0", output_usd_per_million="0")
        del deployments["hosted-standard"]["output_usd_per_million"]
        quote = self.request("summarize", "Hello", max_tokens=1)
        self.assertEqual([r["estimated_cost_nano"] for r in quote["routes"]], [0, None])
        self.assertIsNone(quote["estimated_cost_nano"])
        self.assertEqual(self.request(AUTO, "Summarize this memo in a short paragraph")["estimated_cost_nano"], 0)

    def test_model_classifier_requires_explicit_workflow(self):
        self.raw["deployments"]["classifier"] = dict(
            adapter="openai", boundary="private", model="classifier",
            endpoint="http://127.0.0.1:9999/v1/chat/completions")
        self.raw["intake"]["classifier_deployment"] = "classifier"
        with self.assertRaises(RequestError) as err:
            self.request(AUTO, "Summarize this memo")
        self.assertEqual((err.exception.code, err.exception.status), ("explicit_required", 422))
        result = self.request("ticket.triage", "Check this ticket")
        self.assertEqual(result["data_class"], "restricted")
        self.assertTrue(all(r["boundary"] == "private" for r in result["routes"]))

    def test_live_policy_exposes_no_credentials_or_message_text(self):
        for entry in self.raw["deployments"].values():
            entry.update(adapter="openai", endpoint="https://provider.example/v1/chat/completions")
        policy = parse_policy(self.raw, {"private-economy": "private-key", "hosted-standard": "hosted-key"})
        quote = preview(policy, {"model": "summarize", "messages": [{"role": "user", "content": "private message"}]})
        self.assertEqual(quote["mode"], "openai")
        for sensitive in ("private-key", "hosted-key", "private message", "provider.example"):
            self.assertNotIn(sensitive, json.dumps(quote))

    def test_validation_and_abstention_return_no_run_id(self):
        for workflow, text, options, code, status in (
            (AUTO, "zzzz", {}, "abstained", 422),
            (AUTO, "Extract the invoice number, subtotal, tax and total", {"max_tokens": 193}, "invalid_token_limit", 400),
            ("summarize", "Hello", {"stream": True}, "unsupported_request", 400),
            ("summarize", "\ud800", {}, "invalid_messages", 400),
            ("absent", "Hello", {}, "unknown_workflow", 404),
        ):
            with self.subTest(code=code), self.assertRaises(RequestError) as err:
                self.request(workflow, text, **options)
            self.assertEqual((err.exception.code, err.exception.status, err.exception.run_id), (code, status, None))
