"""Operator-only model registration, credential handling and live routing."""

import json
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from headpond import models, providers
from headpond.__main__ import Server
from headpond.designer import Designer
from headpond.ledger import Ledger
from headpond.router import RequestError, route


class ModelTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "ledger.db"
        self.seed = json.loads(Path("config/demo.json").read_text())
        self.token = secrets.token_hex(32)
        self.secret = secrets.token_hex(20)
        self.ledger = Ledger(self.db)
        self.editor = Designer(self.seed, self.ledger, self.token)

    def ident(self):
        return dict(id="local-fast", revision=self.editor.active.revision, seed=self.editor.key)

    def draft(self, **options):
        return self.ident() | dict(create=True, boundary="private", model="llm",
            endpoint="http://127.0.0.1:19500/v1/chat/completions", key="", auth="none",
            input_usd_per_million="1.50", output_usd_per_million="2.40") | options

    def publish(self):
        self.editor.apply("publish", self.ident() | dict(
            id="project.brief", create=True, examples=["Write a project brief"],
            comparison="", minimum=.23, margin=.06, switch_intake=True,
            workflow=dict(label="Project brief", data_class="restricted", allowed_boundaries=["private"],
                          routes=["local-fast"], max_output_tokens=256, validator="nonempty",
                          sample="Write a project brief.")))

    def test_operator_only_and_never_accept_host_deployment_overrides(self):
        d = Designer(self.seed, self.ledger)
        with self.assertRaises(RequestError):
            d.model_action("save", self.draft())
        for change in (dict(id="private-economy"), dict(id="headpond.auto"), dict(token_env="PATH"),
                       dict(input_usd_per_million="-1"), dict(output_usd_per_million="NaN"),
                       dict(output_usd_per_million="10001"), dict(output_usd_per_million=42),
                       dict(boundary="hosted"), dict(boundary="other"), dict(auth="keep"),
                       dict(auth="replace", key="bad\nkey")):
            with self.subTest(change=change), self.assertRaises(RequestError):
                self.editor.model_action("save", self.draft(**change))
        self.assertFalse(self.editor.registry)
        self.assertEqual(self.editor.catalog()["history"], [])

    def test_endpoint_rules_and_hosted_restrictions(self):
        for url in ["https://key@example.org/chat/completions", "https://example.org:99999/chat/completions",
                    "https://example.org/v1/chat/completions?key=bad", "https://example.org/v1",
                    "https://example.org/v1/chat/completions#bad", "http://169.254.169.254/chat/completions",
                    "HTTP://provider.example/v1/chat/completions"]:
            with self.subTest(url=url), self.assertRaises(RequestError):
                self.editor.model_action("save", self.draft(endpoint=url, auth="replace", key=self.secret))
        self.editor.model_action("save", self.draft(boundary="hosted",
                                 endpoint="https://provider.example/v1/chat/completions"))
        with self.assertRaises(RequestError):
            self.publish()
        self.assertNotIn("project.brief", self.editor.active.workflows)

    @unittest.skipUnless(models.AESGCM, "Install requirements.txt to test encrypted credentials")
    def test_key_restart_rotation_binding_and_locked_state(self):
        self.editor.model_action("save", self.draft(auth="replace", key=self.secret))
        self.publish()
        self.editor = Designer(self.seed, self.ledger, self.token)
        self.assertEqual(self.editor.active.workflows["project.brief"].routes[0].api_key, self.secret)
        for data in (json.dumps(self.editor.catalog()), json.dumps(self.editor.model_catalog()),
                     repr(self.editor.active), repr(self.editor.registry)):
            self.assertNotIn(self.secret, data)
        for path in self.db.parent.glob("ledger.db*"):
            self.assertNotIn(self.secret.encode(), path.read_bytes())
        with self.assertRaises(RequestError):
            self.editor.model_action("save", self.draft(create=False, auth="keep",
                                     endpoint="http://localhost:19501/v1/chat/completions"))
        self.editor.model_action("save", self.draft(create=False, auth="keep", input_usd_per_million="4"))
        self.assertEqual(self.editor.registry["local-fast"].secret, self.secret)
        self.editor = Designer(self.seed, self.ledger, secrets.token_hex(32))
        self.assertEqual(self.editor.registry["local-fast"].status, "locked")
        with self.assertRaises(RequestError) as err:
            self.editor.model_action("test", self.ident())
        self.assertEqual(err.exception.status, 502)
        replacement = secrets.token_hex(16)
        self.editor.model_action("save", self.draft(create=False, auth="replace", key=replacement))
        self.assertEqual(self.editor.active.workflows["project.brief"].routes[0].api_key, replacement)
        self.editor.model_action("save", self.draft(create=False))
        self.assertIsNone(self.editor.active.workflows["project.brief"].routes[0].api_key)

    def test_active_model_guards_cost_and_history(self):
        initial = self.draft()
        self.editor.model_action("save", initial)
        with self.assertRaises(RequestError) as stale:
            self.editor.model_action("save", initial)
        self.assertEqual(stale.exception.status, 409)
        self.publish()
        self.assertEqual(self.editor.users("local-fast"), ["project.brief"])
        with self.assertRaises(RequestError):
            self.editor.model_action("remove", self.ident())
        with self.assertRaises(RequestError):
            self.editor.model_action("save", self.draft(create=False, boundary="hosted",
                                     endpoint="https://provider.example/v1/chat/completions"))
        reply = providers.Completion("OK", "stop", providers.Usage(10, 2), None)
        request = dict(model="headpond.auto", messages=[dict(role="user", content="Write a project brief")])
        with patch.object(providers, "openai_complete", return_value=reply) as mock:
            self.assertEqual(self.editor.model_action("test", self.ident())["cost_nano"], 19800)
            self.assertEqual(self.ledger.dashboard()["totals"]["runs"], 0)
            for price in ("1.50", "0", None):
                self.editor.model_action("save", self.draft(create=False, input_usd_per_million=price))
                route(self.editor.active, self.ledger, request)
            self.assertEqual(mock.call_count, 4)
        totals = self.ledger.dashboard(mode="openai")["totals"]
        # Three zero-cost local classifications and two priced executions.
        self.assertEqual((totals["attempts"], totals["priced"], totals["cost_nano"]), (6, 5, 24600))
        rev = self.editor.active.revision
        self.editor.apply("restore", {"seed": self.editor.key, "revision": rev, "restore": self.seed["revision"]})
        self.editor.model_action("remove", self.ident())
        self.assertNotIn("local-fast", Designer(self.seed, self.ledger, self.token).registry)
        with self.assertRaises(RequestError) as err:
            self.editor.apply("restore", {"seed": self.editor.key,
                                          "revision": self.editor.active.revision, "restore": rev})
        self.assertEqual(err.exception.code, "missing_model")

    def test_http_access_and_frog(self):
        d = self.editor
        server = Server(("127.0.0.1", 0), d.active, self.ledger, d)
        self.addCleanup(server.server_close)
        Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"
        with urlopen(base + "/headpond.png") as response:
            self.assertEqual(response.headers.get_content_type(), "image/png")
            self.assertEqual(response.read(), Path("headpond/static/headpond.png").read_bytes())
        for page in ("", "models", "designer"):
            with urlopen(base + "/" + page) as response:
                self.assertIn(b'src="/headpond.png"', response.read())
        for headers in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": "Bearer " + self.token,
                                                               "Origin": "https://other.invalid"}):
            with self.assertRaises(HTTPError) as err:
                urlopen(Request(base + "/api/models", headers=headers))
            err.exception.close()
            self.assertIn(err.exception.code, (401, 403))
        with urlopen(Request(base + "/api/models", headers={"Authorization": "Bearer " + self.token})) as response:
            self.assertEqual(len(json.load(response)["models"]), 3)

    @patch("headpond.discovery.read", return_value='{"data":[{"id":"registered"}]}')
    def test_discover_is_read_only_and_restricts_credentials(self, read):
        body = self.ident() | dict(id="", endpoint=self.draft()["endpoint"], boundary="private",
                                   key="", auth="none")
        for changes in (dict(revision="old"), dict(boundary="hosted"), dict(auth="keep"),
                        dict(key=self.token, auth="replace"), dict(token_env="PATH"),
                        dict(endpoint="http://example.org/v1/chat/completions", auth="replace", key=self.secret)):
            with self.assertRaises(RequestError):
                self.editor.model_action("discover", body | changes)
        read.assert_not_called()
        self.editor.model_action("discover", body)
        self.assertFalse(self.editor.registry)
        self.assertEqual(self.editor.catalog()["history"], [])
        if models.AESGCM:
            self.editor.model_action("save", self.draft(auth="replace", key=self.secret))
            saved = body | self.ident() | dict(auth="keep")
            with self.assertRaises(RequestError):
                self.editor.model_action("discover", saved | dict(endpoint="https://other.org/chat/completions"))
            self.assertEqual(read.call_count, 1)
            result = self.editor.model_action("discover", saved)
            read.assert_called_with("http://127.0.0.1:19500/v1/models", self.secret)
            self.assertNotIn(self.secret, json.dumps(result))
            self.assertEqual(self.editor.active.revision, saved["revision"])
        self.assertEqual(self.ledger.dashboard()["totals"]["runs"], 0)
