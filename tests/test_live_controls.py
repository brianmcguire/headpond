"""Private-only pilots share a catalog, never a decision or emergency rollback."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from headpond import providers
from headpond.designer import Designer
from headpond.ledger import Ledger
from headpond.live_routing import LiveRouting
from headpond.router import RequestError, route


JOB = "internal.brief"
OTHER = "internal.summary"
TEXT = "Prepare an internal brief on the upcoming staff training."


class PrivateControls(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(TemporaryDirectory())
        self.path = Path(tmp) / "private.db"
        self.seed = dict(revision="r1", workflows={OTHER: dict(
            label="Summary", data_class="restricted", allowed_boundaries=["private"], routes=["standard"],
            sample="Summarize.", max_output_tokens=64, validator="nonempty")},
            deployments={"standard": dict(adapter="openai", boundary="private", model="standard",
                endpoint="http://127.0.0.1:19102/v1/chat/completions",
                input_usd_per_million="3", output_usd_per_million="3")})
        self.answer = providers.Completion("Result", "stop", providers.Usage(16, 4), None)
        self.complete = self.enterContext(patch.object(providers, "complete", return_value=self.answer))
        self.restart()
        self.model = dict(id="local", model="small", endpoint="http://127.0.0.1:19101/v1/chat/completions",
                          boundary="private", auth="none", key="", input_usd_per_million="1",
                          output_usd_per_million="1")
        self.designer.model_action("save", dict(self.version(), **self.model, create=True))
        self.draft = dict(id=JOB, workflow=dict(self.seed["workflows"][OTHER], label="Brief",
                          routes=["local", "standard"], complexity_characters=25),
                          examples=[], comparison="", minimum=.2, margin=.05)
        self.designer.apply("publish", dict(self.version(), **self.draft, create=True))

    def restart(self, token="operator"):
        self.ledger = Ledger(self.path)
        self.designer = Designer(self.seed, self.ledger, token)
        self.live = self.ledger.live = LiveRouting(self.designer, None)

    def version(self):
        return dict(seed=self.designer.key, revision=self.designer.active.revision)

    def act(self, action, **fields):
        return self.live.act(action, dict(self.version(), workflow=JOB, **fields))

    def check_mode(self, expected):
        item = next(w for w in self.live.catalog()["workflows"] if w["id"] == JOB)
        self.assertEqual((item["mode"], item["threshold"]), (expected, 125 if expected == "active" else 25))
        self.assertTrue(all(r["boundary"] == "private" for r in item["routes"]))

    def enable(self):
        self.act("enable", enabled=True, target=125, min_pairs=10, min_acceptance=90, min_savings=10,
                 max_estimate_usd="0.01")

    def promote(self):
        self.enable()
        for index in range(10):
            pair = self.act("compare", text=TEXT + str(index), confirm=True)
            self.act("review", pair_id=pair["pair_id"], local="accepted", baseline="accepted")
        self.check_mode("active")

    def send(self, job=JOB, text=TEXT):
        return route(self.designer.active, self.ledger, dict(
            model=job, messages=[dict(role="user", content=text)]))[0]

    def test_single_inflight_authorization_per_workflow(self):
        started, release = Event(), Event()

        def block(*args):
            started.set()
            self.assertTrue(release.wait(timeout=5))
            return self.answer

        self.enable()
        self.complete.side_effect = block
        with ThreadPoolExecutor(max_workers=1) as pool:
            original = pool.submit(self.act, "compare", text=TEXT, confirm=True)
            try:
                self.assertTrue(started.wait(timeout=3))
                for operation, extra in (("compare", dict(text=TEXT, confirm=True)), ("stop", {})):
                    with self.assertRaises(RequestError) as caught:
                        self.act(operation, **extra)
                    self.assertEqual(caught.exception.code, "busy")
                self.assertEqual(self.complete.call_count, 1)
            finally:
                release.set()
            self.assertFalse(original.result(timeout=5)["paused"])
        self.assertEqual([c.args[0].id for c in self.complete.call_args_list], ["local", "standard"])

    def test_rejection_only_rolls_back_the_current_pilots_expanded_band(self):
        self.promote()
        old_run = self.send()
        self.act("rollback")
        self.promote()
        for run in (old_run, self.send(OTHER), self.send(text="Short"), self.send(text=TEXT * 4)):
            self.assertEqual(self.ledger.outcome(run, "rejected"), "saved")
            self.check_mode("active")
        self.assertEqual(self.ledger.outcome(self.send(), "rejected"), "saved")
        self.check_mode("off")
        self.assertEqual(self.ledger.receipt(self.send())["attempts"][0]["deployment"], "standard")

    def test_unreviewed_restart_pauses_and_lost_operator_access_reverts(self):
        self.enable()
        pair = self.act("compare", text=TEXT, confirm=True)
        self.restart()
        self.check_mode("paused")
        with self.assertRaises(RequestError):
            self.act("review", pair_id=pair["pair_id"], local="accepted", baseline="accepted")
        self.act("stop")
        self.check_mode("off")
        self.promote()
        self.restart(token=None)
        self.check_mode("off")
        self.restart()
        self.check_mode("off")

    def test_workflow_and_deployment_edits_locked_until_stop(self):
        self.enable()
        for edit in (lambda: self.designer.apply("publish", dict(self.version(), **self.draft, create=False)),
                     lambda: self.designer.model_action("save", dict(self.version(), **self.model, create=False))):
            with self.assertRaises(RequestError) as caught:
                edit()
            self.assertEqual(caught.exception.code, "pilot_locked")
        self.act("stop")
        self.designer.model_action("save", dict(self.version(), **self.model, create=False))
        self.designer.apply("publish", dict(self.version(), **self.draft, create=False))

    def test_live_provider_error_restores_without_silent_retry(self):
        self.promote()
        self.complete.reset_mock()
        self.complete.side_effect = providers.ProviderError("upstream_unavailable")
        with self.assertRaises(RequestError) as caught:
            self.send()
        self.assertEqual(caught.exception.status, 502)
        self.assertEqual(self.complete.call_count, 1)
        self.check_mode("off")

    def test_unmetered_live_reply_restores_even_when_validation_passes(self):
        self.promote()
        self.complete.return_value = providers.Completion("Result", "stop", None, None)
        receipt = self.ledger.receipt(self.send())
        self.assertEqual(receipt["status"], "validated")
        self.assertIsNone(receipt["cost_nano"])
        self.check_mode("off")
