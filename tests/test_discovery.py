"""Catalog lookup never needs a real provider account."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Thread
import unittest
from unittest.mock import call, patch
from urllib.error import HTTPError

from headpond import discovery as d
from headpond.router import RequestError


class DiscoveryTests(unittest.TestCase):
    @patch.object(d, "read")
    def test_openrouter_units_and_unknowns(self, read):
        read.return_value = json.dumps({"data": [
            {"id": "text", "pricing": {"prompt": "0.00000015", "completion": 2.5e-6}},
            {"id": "free", "pricing": {"prompt": "0", "completion": 0}},
            {"id": "auto", "pricing": {"prompt": "-1", "completion": "NaN"}},
            {"id": "bad", "pricing": {"prompt": "1e999", "completion": True}},
            {"id": "image", "architecture": {"output_modalities": ["image"]}},
            {"id": "text"}, None, {"id": "hidden\nmodel"}, {"id": "my-key"}]})
        catalog = d.discover(d.OPENROUTER + "/chat/completions", "hosted", "my-key")
        read.assert_called_once_with(d.OPENROUTER + "/models", "my-key")
        self.assertEqual([(item["id"], item["input_usd_per_million"], item["output_usd_per_million"])
                          for item in catalog["models"]], [
                              ("auto", None, None), ("bad", None, None), ("free", "0", "0"),
                              ("text", "0.15", "2.5")])
        self.assertNotIn("my-key", json.dumps(catalog))

    @patch.object(d, "read")
    def test_openai_only_public_prices_exact_standard_ids(self, read):
        data = json.dumps({"data": [{"id": "alpha"}, {"id": "alpha-2025"}, {"id": "beta"}]})
        prices = """Prices per 1M tokens.
### Standard pricing data
| Model | Short context input | Short context output | Long context input |
| alpha (<272K context length) | $2.50 | $15.00 | $5 |
| Model | Input | Output | Cached input |
| beta | $0.75 | $4.50 | $0.075 |
### Batch
| alpha | $1 | $2 |
"""
        read.side_effect = [data, prices]
        result = d.discover(d.OPENAI + "/chat/completions", "hosted", "secret")
        self.assertEqual(read.call_args_list, [call(d.OPENAI + "/models", "secret"), call(d.PRICING)])
        self.assertEqual([x["input_usd_per_million"] for x in result["models"]], ["2.5", None, "0.75"])
        self.assertIn("short context", result["models"][0]["source"])
        for unavailable in (TimeoutError(), prices.replace("1M", "1K"), "unknown"):
            read.side_effect = [data, unavailable]
            result = d.discover(d.OPENAI + "/chat/completions", "hosted", "secret")
            self.assertTrue(result["warning"])
            self.assertEqual(len(result["models"]), 3)
            self.assertIsNone(result["models"][0]["source"])

    @patch.object(d, "read")
    def test_private_catalog_never_sends_names_out_for_pricing(self, read):
        read.return_value = json.dumps({"data": [
            {"id": "alpha", "pricing": {"prompt": "1", "completion": "1"}},
            {"id": "local", "pricing": {"input_usd_per_million": 1.25}},
            {"id": "other", "currency": "EUR", "input_usd_per_million": "5"}]})
        result = d.discover("https://private.example/custom/v1/chat/completions", "private", None)
        read.assert_called_once_with("https://private.example/custom/v1/models", None)
        self.assertEqual([x["input_usd_per_million"] for x in result["models"]], [None, "1.25", None])
        self.assertIsNone(result["models"][1]["output_usd_per_million"])

    @patch.object(d, "read")
    def test_invalid_catalog_or_denied_has_no_provider_details(self, read):
        for value in ("{}", "not-json", '{"data":[]}', TimeoutError(),
                      HTTPError("private", 401, "my-key", {}, None),
                      HTTPError("private", 404, "my-key", {}, None)):
            read.reset_mock()
            read.side_effect = [value]
            with self.assertRaises(RequestError) as err:
                d.discover("https://example.org/v1/chat/completions", "hosted", "my-key")
            self.assertNotIn("my-key", str(err.exception))
            self.assertEqual(read.call_count, 1)

    def test_ollama_fallback_and_no_redirects(self):
        paths = []

        class Fixture(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                paths.append(self.path)
                if self.path == "/v1/models":
                    self.send_error(404)
                elif self.path == "/api/tags":
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(b'{"models":[{"name":"llama:latest"}]}')
                else:
                    self.send_response(302)
                    self.send_header("Location", "/other")
                    self.end_headers()

        server = ThreadingHTTPServer(("127.0.0.1", 0), Fixture)
        self.addCleanup(server.server_close)
        Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        base = "http://127.0.0.1:" + str(server.server_port)
        item = d.discover(base + "/v1/chat/completions", "private", None)["models"][0]
        self.assertEqual(item["id"], "llama:latest")
        self.assertIsNone(item["source"])
        with self.assertRaises(RequestError):
            d.discover(base + "/custom/chat/completions", "private", "secret")
        self.assertEqual(paths, ["/v1/models", "/api/tags", "/custom/models"])
