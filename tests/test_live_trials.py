"""Live provider comparison checks. No paid endpoints or credentials are used."""

from dataclasses import replace
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from headpond import live_trials, providers
from headpond.ledger import Ledger
from headpond.policy import parse_policy
from headpond.router import RequestError, plan_routes


ALIAS = "project.brief"
TEXT = "Draft the Friday launch brief."
LIMIT = 10_000_000


def policy():
    local = dict(adapter="openai", boundary="private", model="local-fast",
                 endpoint="http://127.0.0.1:7891/v1/chat/completions",
                 input_usd_per_million="1", output_usd_per_million="2")
    hosted = dict(local, boundary="hosted", model="larger",
                  endpoint="https://example.org/v1/chat/completions",
                  input_usd_per_million="3", output_usd_per_million="8")
    workflow = dict(label="Launch brief", sample="A demonstration.", routes=["edge", "cloud"],
                    max_output_tokens=80, complexity_characters=len(TEXT), validator="nonempty",
                    data_class="general", allowed_boundaries=["private", "hosted"])
    return parse_policy(dict(revision="test-4", deployments=dict(edge=local, cloud=hosted),
                             workflows={ALIAS: workflow}, intake={"examples": {ALIAS: ["Brief"]}}),
                        credentials={"cloud": "fixture-key"})


class LiveTrials(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ledger = Ledger(Path(tmp.name) / "test.db")
        self.policy = policy()
        self.workflow = self.policy.workflows[ALIAS]
        self.local, self.hosted = self.workflow.routes
        self.params = dict(workflow_id=ALIAS, text=TEXT, target=len(TEXT) + 1, cap_nano=LIMIT,
                           operator_limit=None)

    def test_eligibility_and_matching_endpoints(self):
        w, a, b = self.workflow, self.local, self.hosted
        private_pair = replace(w, routes=(a, replace(a, id="edge2", model="local-large")),
                               data_class="restricted", allowed_boundaries=("private",))
        self.assertIsNone(live_trials.problem(private_pair))
        self.assertIsNone(live_trials.problem(w))
        for bad in (
            replace(w, routes=(a,)), replace(w, routes=(b, a)),
            replace(w, data_class="restricted"), replace(w, allowed_boundaries=("private",)),
            replace(w, complexity_characters=None), replace(w, complexity_characters=32000),
            replace(w, validator="vendor_intake"),
            replace(w, routes=(a, replace(a, id="other"))),
            replace(w, routes=(a, replace(b, adapter="demo"))),
            replace(w, routes=(a, replace(b, endpoint="http://example.org/chat/completions"))),
            replace(w, routes=(a, replace(b, input_rate=None))),
            replace(w, routes=(a, replace(b, output_rate=None))),
            replace(w, routes=(a, replace(b, locked=True))),
        ):
            with self.subTest(workflow=bad):
                self.assertIsInstance(live_trials.problem(bad), str)

    def test_tightest_combined_estimate_precedes_both_calls(self):
        with patch.object(providers, "complete") as upstream:
            preview = live_trials.quote(self.policy, **self.params)
            total = preview["estimated_cost_nano"]
            self.assertEqual(total, sum(preview[role]["estimated_cost_nano"] for role in ("local", "baseline")))
            self.assertEqual(preview["characters"], len(TEXT))
            self.assertNotIn(TEXT, json.dumps(preview))
            self.assertNotIn("fixture-key", json.dumps(preview))
            self.assertNotIn("https://", json.dumps(preview))
            for key in ("cap_nano", "operator_limit"):
                live_trials.quote(self.policy, **(self.params | {key: total}))
                with self.assertRaises(RequestError) as exc:
                    live_trials.execute(self.policy, self.ledger, **(self.params | {key: total - 1}))
                self.assertEqual(exc.exception.code, "over_limit")
            upstream.assert_not_called()
        self.assertEqual(self.ledger.dashboard()["runs"], [])

    def test_invalid_samples_or_unavailable_credentials_never_dispatch(self):
        with patch.object(providers, "complete") as upstream:
            for update in (
                dict(workflow_id="headpond.auto"), dict(workflow_id=None), dict(workflow_id=[]),
                dict(text=TEXT[:-1]), dict(text=TEXT + "!"), dict(text=" " * len(TEXT)),
                dict(text=TEXT[1:] + "\ud800"), dict(text={}), dict(target=len(TEXT)),
                dict(target=32001), dict(target=False), dict(cap_nano=True), dict(cap_nano=-1),
                dict(operator_limit="1"),
            ):
                with self.subTest(update=update), self.assertRaises(RequestError):
                    live_trials.execute(self.policy, self.ledger, **(self.params | update))
            require_env = replace(self.hosted, api_key=None, token_env="HEADPOND_TEST_CLOUD_KEY")
            w = replace(self.workflow, routes=(self.local, require_env))
            with patch.dict(os.environ, {"HEADPOND_TEST_CLOUD_KEY": ""}), self.assertRaises(RequestError):
                live_trials.execute(replace(self.policy, workflows={ALIAS: w}), self.ledger, **self.params)
            upstream.assert_not_called()
        self.assertEqual(self.ledger.dashboard()["runs"], [])

    def test_provider_request_shape_metering_and_only_returned_outputs(self):
        # Keep the actual adapters, replacing only the network transport.
        def reply(content):
            payload = {"choices": [{"finish_reason": "stop", "message": {"content": content}}],
                       "usage": {"prompt_tokens": 10, "completion_tokens": 4}}
            return io.BytesIO(json.dumps(payload).encode())

        with patch("urllib.request.build_opener") as build:
            send = build.return_value.open
            send.side_effect = [reply("Local draft"), reply("Second draft")]
            results = live_trials.execute(self.policy, self.ledger, **self.params)
        self.assertEqual(send.call_count, 2)
        self.assertIsNone(send.call_args_list[0].args[0].get_header("Authorization"))
        self.assertEqual(send.call_args_list[1].args[0].get_header("Authorization"), "Bearer fixture-key")
        for role, call, d, cost, content in zip(("local", "baseline"), send.call_args_list,
                                              self.workflow.routes, (18000, 62000),
                                              ("Local draft", "Second draft")):
            req = call.args[0]
            self.assertEqual(req.full_url, d.endpoint)
            self.assertEqual(json.loads(req.data), dict(model=d.model, max_tokens=80, stream=False,
                                                       messages=[{"role": "user", "content": TEXT}]))
            arm = results[role]
            self.assertIsNone(arm["error"])
            self.assertEqual(arm["content"], content)
            r = self.ledger.receipt(arm["run_id"])
            self.assertEqual(r, arm["receipt"])
            self.assertEqual(r["cost_nano"], cost)
            self.assertEqual(r["strategy"], "trial_" + role)
            self.assertEqual(r["revision"], self.policy.revision)
            self.assertEqual(len(r["attempts"]), 1)
            self.assertEqual(r["attempts"][0]["usage_source"], "provider_reported")
        with self.ledger.connection() as db:
            dump = "\n".join(db.iterdump())
            self.assertEqual(db.execute("SELECT count(*) FROM routing_context WHERE pair_id IS NOT NULL").fetchone()[0], 0)
        for sensitive in (TEXT, "Local draft", "Second draft", "fixture-key"):
            self.assertNotIn(sensitive, dump)
        self.assertEqual(plan_routes(self.workflow, False, len(TEXT)), [(self.hosted, "input_threshold")])
        self.assertEqual(len(self.policy.workflows[ALIAS].routes), 2)

    def test_failed_validation_never_falls_back_and_missing_usage_is_unknown(self):
        failure = providers.Completion("Incomplete", "length", providers.Usage(10, 4), None)
        unpriced = providers.Completion("Valid", "stop", None, None)
        with patch.object(providers, "complete", side_effect=[failure, unpriced]) as dispatch:
            result = live_trials.execute(self.policy, self.ledger, **self.params)
        self.assertEqual(dispatch.call_count, 2)
        self.assertEqual(result["local"]["error"], "validation_failed")
        self.assertEqual(result["local"]["receipt"]["cost_nano"], 18000)
        self.assertIsNone(result["local"]["content"])
        self.assertIsNone(result["baseline"]["receipt"]["cost_nano"])
        self.assertEqual(result["baseline"]["content"], "Valid")

    def test_provider_error_keeps_the_run_and_does_not_retry_it(self):
        first = providers.Completion("Valid", "stop", providers.Usage(8, 2), None)
        with patch.object(providers, "complete", side_effect=[first, providers.ProviderError("upstream_http_error")]):
            result = live_trials.execute(self.policy, self.ledger, **self.params)
        self.assertEqual(result["baseline"]["error"], "upstream_http_error")
        self.assertEqual(result["baseline"]["receipt"]["status"], "provider_error")
        self.assertIsNone(result["baseline"]["receipt"]["cost_nano"])
        self.assertEqual(result["local"]["receipt"]["cost_nano"], 12000)
        report = self.ledger.dashboard()
        self.assertEqual(report["trials"], {"attempts": 2, "priced": 1, "cost_nano": 12000})
        self.assertEqual(report["totals"]["attempts"], 0)
