"""Workflow authoring, activation, restart and policy guardrails."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from headpond.__main__ import Server
from headpond.designer import Designer
from headpond.ledger import Ledger
from headpond.router import RequestError, route


class DesignerTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ledger = Ledger(Path(tmp.name) / "test.db")
        self.seed = json.loads(Path("config/demo.json").read_text())
        self.designer = Designer(self.seed, self.ledger)
        self.text = "Write a project brief. Testing is complete and the launch is Friday."
        self.draft = dict(
            seed=self.designer.key, revision=self.seed["revision"], id="project.brief", create=True,
            workflow=dict(label="Project brief", sample=self.text, data_class="restricted",
                          allowed_boundaries=["private"], routes=["private-economy", "private-standard"],
                          complexity_characters=120, max_output_tokens=384, validator="nonempty"),
            examples=["Write a project brief"], comparison=self.text, minimum=.23, margin=.06)

    def test_preview_and_live_routing_match_and_restart(self):
        d = self.designer
        draft = self.draft
        with patch("headpond.providers.complete", side_effect=AssertionError):
            plan = d.apply("preview", draft)
        self.assertEqual(plan["automatic"], plan["explicit"])
        self.assertEqual(len(plan["explicit"]["routes"]), 2)
        self.assertNotIn(draft["id"], d.active.workflows)
        self.assertEqual(self.ledger.dashboard()["totals"]["runs"], 0)
        rev = d.apply("publish", draft)["revision"]
        self.assertNotEqual(rev, self.seed["revision"])
        with self.assertRaises(RequestError) as err:
            d.apply("publish", draft)
        self.assertEqual(err.exception.status, 409)
        old = d.active
        update = dict(draft, create=False, revision=rev,
                      workflow=dict(draft["workflow"], complexity_characters=50))
        plan = d.apply("preview", update)
        self.assertEqual(len(plan["automatic"]["routes"]), 1)
        self.assertEqual(plan["automatic"]["routes"][0]["reason"], "input_threshold")
        latest = d.apply("publish", update)["revision"]
        d = Designer(self.seed, self.ledger)
        self.assertEqual(d.active.revision, latest)
        self.assertEqual(d.active.intake.cases["project.brief"], self.text)
        for policy, model in [(old, "demo-economy"), (d.active, "demo-standard")]:
            _, answer = route(policy, self.ledger, {"model": "headpond.auto",
                              "messages": [{"role": "user", "content": self.text}]})
            self.assertEqual(answer["model"], model)
            self.assertEqual(answer["headpond_workflow"], draft["id"])
        result = d.apply("restore", dict(seed=d.key, revision=latest, restore=rev))
        self.assertNotIn(result["revision"], [latest, rev])
        self.assertEqual(d.active.workflows["project.brief"].complexity_characters, 120)
        d.apply("restore", dict(seed=d.key, revision=d.active.revision, restore=self.seed["revision"]))
        self.assertNotIn(draft["id"], d.active.workflows)
        self.assertEqual(self.ledger.dashboard()["totals"]["runs"], 2)
        self.assertEqual(len(d.catalog()["history"]), 4)
        self.assertNotIn(draft["id"], self.seed["workflows"])

    def test_reject_invalid_edits_without_partial_publication(self):
        d = self.designer
        w = self.draft["workflow"]
        for change in [
            {"id": "headpond.auto"}, {"id": "summarize"}, {"minimum": 0},
            {"examples": ["   "]}, {"workflow": dict(w, max_output_tokens=5000)},
            {"workflow": dict(w, routes=["private-economy", "hosted-standard"])},
            {"workflow": dict(w, routes=["missing"])}, {"workflow": dict(w, endpoint="invalid")},
            {"workflow": dict(w, routes=["private-economy", "private-economy"])},
            {"id": "ticket.triage", "create": False, "workflow": dict(w, data_class="general")},
        ]:
            with self.subTest(change=change), self.assertRaises(RequestError):
                d.apply("publish", self.draft | change)
        self.assertEqual(d.active.revision, self.seed["revision"])
        self.assertEqual(d.catalog()["history"], [])

    def test_hosted_filter_and_abstention(self):
        workflow = dict(self.draft["workflow"], data_class="general", allowed_boundaries=["private", "hosted"],
                        routes=["private-economy", "hosted-standard"], complexity_characters=10)
        plan = self.designer.apply("preview", self.draft | {"workflow": workflow})
        self.assertEqual(plan["explicit"]["routes"][0]["deployment"], "hosted-standard")
        self.assertEqual(plan["automatic"]["routes"][0]["deployment"], "private-economy")
        workflow["sample"] = "Translate greetings into Finnish"
        plan = self.designer.apply("preview", self.draft | {"workflow": workflow})
        self.assertEqual(plan["automatic"], "abstained")

    def test_disable_and_reenable_auto_and_change_seed(self):
        self.seed.pop("intake")
        d = Designer(self.seed, self.ledger)
        draft = dict(self.draft, seed=d.key)
        rev = d.apply("publish", draft)["revision"]
        self.assertIsNotNone(d.active.intake)
        d.apply("publish", dict(draft, revision=rev, create=False, examples=[]))
        self.assertIsNone(Designer(self.seed, self.ledger).active.intake)
        changed = Designer(dict(self.seed, revision="another-seed"), self.ledger)
        self.assertNotIn(draft["id"], changed.active.workflows)

    def test_operator_lock_and_no_classifier_dispatch(self):
        self.seed["deployments"]["judge"] = dict(adapter="openai", model="judge", boundary="private",
            endpoint="http://127.0.0.1:8088/v1/chat/completions", token_env="LOCAL_MODEL_KEY")
        self.seed["intake"]["classifier_deployment"] = "judge"
        with self.assertRaises(RequestError):
            Designer(self.seed, self.ledger).authorize("")
        d = Designer(self.seed, self.ledger, token="test-secret")
        with self.assertRaises(RequestError):
            d.authorize("Bearer incorrect")
        d.authorize("Bearer test-secret")
        for secret in ("test-secret", "LOCAL_MODEL_KEY", "127.0.0.1"):
            self.assertNotIn(secret, json.dumps(d.catalog()))
        with patch("headpond.providers.openai_complete", side_effect=AssertionError):
            plan = d.apply("preview", dict(self.draft, seed=d.key))
        self.assertEqual(plan["automatic"], "classifier_required")

    def test_http_publication_changes_live_gateway(self):
        d = self.designer
        server = Server(("127.0.0.1", 0), d.active, self.ledger, d)
        self.addCleanup(server.server_close)
        Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)

        def call(path, data=None, **headers):
            req = Request(f"http://127.0.0.1:{server.server_port}" + path,
                          json.dumps(data).encode() if data else None,
                          {"Content-Type": "application/json", **headers})
            with urlopen(req, timeout=5) as response:
                return json.load(response)

        with self.assertRaises(HTTPError) as err:
            call("/api/designer/publish", self.draft, Origin="https://other.invalid")
        err.exception.close()
        self.assertEqual(err.exception.code, 403)
        self.assertEqual(call("/api/designer")["history"], [])
        rev = call("/api/designer/publish", self.draft)["revision"]
        self.assertEqual(call("/api/workflows")["revision"], rev)
        self.assertIn("project.brief", [item["id"] for item in call("/v1/models")["data"]])
        result = call("/v1/chat/completions", {"model": "project.brief",
                      "messages": [{"role": "user", "content": self.text}]})
        self.assertEqual(result["model"], "demo-economy")
        self.assertEqual(call("/api/dashboard")["runs"][0]["policy_revision"], rev)
