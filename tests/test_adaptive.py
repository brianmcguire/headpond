"""Bounded automatic routing, evidence quality and rollback checks."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import sqlite3
from unittest.mock import patch

from headpond.adaptive import PUBLIC, recommend, score

if __package__:
    from .test_spending import RoutingLab
else:
    from test_spending import RoutingLab


class AdaptiveRouting(RoutingLab):
    def view(self):
        return self.req("/api/adaptive")

    def act(self, action, code=200, token=None, human=True, **extra):
        body = dict(action=action, token=token or self.view()["token"], **extra)
        return self.req("/api/adaptive", body, human=human, code=code)

    def review(self, key, value):
        return self.req("/api/runs/" + key + "/outcome", dict(status=value, evidence_checked=True),
                        human=True, method="PUT")

    def auto(self):
        self.act("example")
        self.act("arm")
        return self.act("evaluate")

    def history(self, accepts=10):
        self.limit("0.001")
        for cutoff in (400, 1200):
            self.threshold(cutoff)
            for i in range(10):
                self.review(self.ask()["run_id"], "accepted" if cutoff == 400 or i < accepts else "rejected")
        self.threshold(400)

    def test_comparable_history_only(self):
        self.assertTrue(self.view()["evidence"]["hold"])
        self.act("arm", 409)
        self.limit("0.001")
        self.ask()
        self.review(self.ask("restricted")["run_id"], "accepted")
        self.review(self.ask(fixture="ready")["run_id"], "accepted")
        self.assertEqual(self.view()["evidence"]["ids"], [])

    def test_manual_and_restore_preserve_other_policies(self):
        original = deepcopy(self.designer.document)
        evidence = self.act("example")["evidence"]
        self.assertEqual((evidence["local"]["total_nano"], evidence["cloud"]["total_nano"]), (652000, 1304000))
        self.act("apply", 409)
        trial = self.act("evaluate")["trial"]
        self.assertTrue(trial["passed"])
        self.assertEqual(trial["cases"][1]["private"]["result"], "request evidence")
        self.assertEqual(self.runs(), [])
        self.assertEqual(self.act("apply")["preview"], "private")
        promoted = deepcopy(original)
        promoted["workflows"][PUBLIC]["complexity_characters"] = 1200
        self.assertEqual(self.designer.document | {"revision": original["revision"]}, promoted)
        self.assertEqual(self.act("restore")["threshold"], 400)
        self.assertEqual(self.designer.document | {"revision": original["revision"]}, original)
        self.assertEqual(self.act("ledger")["evidence"]["ids"], [])

    def test_bad_citation_disarms_promotion(self):
        self.act("example")
        self.act("arm")
        result = self.act("fault")
        self.assertFalse(result["trial"]["passed"])
        self.assertEqual((result["threshold"], result["mode"]), (400, "manual"))
        self.act("apply", 409)
        self.assertEqual(self.act("evaluate")["threshold"], 400)

    def test_rejection_restores_cutoff_and_expires_quotes(self):
        pending = self.ask()["run_id"]
        state = self.auto()
        self.assertEqual((state["threshold"], state["mode"]), (1200, "monitor"))
        self.decide(pending, code=409)
        self.assertEqual(self.ask("restricted")["state"], "local")
        run = self.ask()
        self.assertEqual(run["state"], "local")
        self.assertEqual(self.view()["limit"], "0.000417")
        self.review(run["run_id"], "rejected")
        self.assertEqual(self.view()["threshold"], 400)
        self.assertIn("Automatic rollback", self.view()["events"][0]["event"])
        self.assertEqual(self.ask()["state"], "pending")

    def test_stale_action_bad_input_and_race(self):
        self.act("example", 403, human=False)
        self.act("example", 400, workflow="vendor.intake")
        self.act("example", 400, threshold=1250)
        token = self.act("example")["token"]
        self.act("arm")
        self.act("evaluate", 409, token=token)
        token = self.view()["token"]
        with ThreadPoolExecutor(2) as pool:
            codes = pool.map(lambda _: self.act("evaluate", None, token), [1, 2])
            self.assertEqual(sorted(codes), [200, 409])
        self.threshold(900)
        self.assertEqual(self.view()["mode"], "manual")
        self.act("restore", 409)

    def test_watch_runs_one_paired_check_on_qualifying_reviews(self):
        self.limit("0.001")
        self.threshold(1200)
        for _ in range(10):
            self.review(self.ask()["run_id"], "accepted")
        self.threshold(400)
        self.act("watch")
        for _ in range(10):
            self.assertEqual(self.view()["mode"], "watch")
            self.review(self.ask()["run_id"], "accepted")
        self.assertEqual(self.view()["mode"], "monitor")
        self.assertTrue(self.view()["trial"]["passed"])
        self.assertEqual(self.ask()["state"], "local")
        self.assertEqual([e["event"] for e in self.view()["events"]].count("Paired check passed"), 1)

    def test_new_ledger_evidence_invalidates_a_manual_trial(self):
        self.history()
        self.assertEqual(len(self.view()["evidence"]["ids"]), 20)
        self.act("evaluate")
        self.review(self.ask()["run_id"], "accepted")
        self.act("apply", 409)
        self.act("arm")
        self.assertEqual(self.act("evaluate")["threshold"], 1200)
        self.review(self.ask()["run_id"], "accepted")
        self.assertEqual(self.view()["mode"], "monitor")

    def test_quality_floor_pricing_and_dismiss(self):
        self.history(8)
        self.assertIn("90%", self.view()["evidence"]["hold"])
        self.act("arm", 409)
        self.act("example")
        self.act("dismiss")
        self.act("arm", 409)
        cloud = score([dict(outcome="accepted", cost=100)] * 10)
        rows = [dict(outcome="accepted", cost=81)] * 9 + [dict(outcome="rejected", cost=81)]
        self.assertIsNone(recommend(score(rows), cloud))  # Exactly 90% accepted, 10% lower cost.
        rows[-1]["cost"] = 82
        self.assertIn("10%", recommend(score(rows), cloud))

    def test_incomplete_prices_and_retry_attribution(self):
        self.history()
        with self.ledger.connection() as db:
            db.execute("UPDATE attempts SET cost_nano=NULL WHERE boundary='private'")
        self.assertIsNone(self.view()["evidence"]["local"]["per_nano"])
        self.act("arm", 409)
        with self.ledger.connection() as db:
            db.execute("UPDATE attempts SET cost_nano=32600 WHERE boundary='private'")
            db.execute("""INSERT INTO attempts(run_id,number,deployment,model,boundary,reason,status,cost_nano)
                SELECT run_id,2,'hosted-economy-simulated','demo','hosted','validation_escalation',
                       'validated',65200 FROM attempts WHERE boundary='private'""")
        self.assertIn("10%", self.view()["evidence"]["hold"])

    def test_restart_disarms_pending_promotion_but_preserves_monitoring(self):
        self.act("example")
        self.act("arm")
        self.stop()
        self.start()
        self.assertEqual(self.view()["mode"], "manual")
        self.auto()
        self.stop()
        self.start()
        self.assertEqual(self.view()["mode"], "monitor")
        self.review(self.ask()["run_id"], "rejected")
        self.assertEqual(self.view()["threshold"], 400)

    def test_unpriced_or_failed_local_attempt_restores_original(self):
        for change in ("cost_nano=NULL", "status='provider_error'"):
            self.auto()
            key = self.ask()["run_id"]
            with self.ledger.connection() as db:
                db.execute(f"UPDATE attempts SET {change} WHERE run_id=?", (key,))
            self.assertEqual(self.view()["threshold"], 400)
            self.assertEqual(self.ask()["state"], "pending")

    def test_audit_failure_rolls_back_policy_write(self):
        self.act("example")
        self.act("evaluate")
        guard = self.ledger.spending.controller
        previous = self.view()
        with patch.object(guard, "write_event", side_effect=sqlite3.OperationalError()):
            self.act("apply", 503)
        self.assertEqual(self.view(), previous)
        self.stop()
        self.start()
        self.assertEqual(self.view()["threshold"], 400)
