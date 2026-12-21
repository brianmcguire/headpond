"""Exercise the dashboard API and actual HTTP(S) adapter without external calls."""

import ipaddress
import json
import os
import secrets
import ssl
import unittest
from contextlib import closing
from datetime import UTC, datetime, timedelta
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch

from headpond import models
from headpond.__main__ import Server
from headpond.designer import Designer
from headpond.ledger import Ledger

LOOPBACK = ("127.0.0.1", 0)
JOB = "release.brief"
PROMPT = "Write release notes for the fictional Atlas service. Include the June maintenance schedule."


def enable_tls(upstream, folder):
    """Trust an ephemeral loopback certificate for this test only, with hostname checks on."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "loopback test")])
    now = datetime.now(UTC)
    cert = (x509.CertificateBuilder().issuer_name(name).subject_name(name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=1)).not_valid_after(now + timedelta(hours=1))
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(LOOPBACK[0]))]),
                           critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .sign(key, hashes.SHA256()))
    pem = folder / "server.pem"
    pem.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    private = folder / "server.key"
    private.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                          serialization.NoEncryption()))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(pem, private)
    upstream.socket = context.wrap_socket(upstream.socket, server_side=True)
    return str(pem)


class CompletionHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.calls.append((self.path, self.headers.get("Authorization"), request))
        result = {"model": request["model"], "choices": [
            {"finish_reason": "stop", "message": {"content": self.server.answer}}]}
        if self.server.metered:
            result["usage"] = {"prompt_tokens": 20, "completion_tokens": 5}
        data = json.dumps(result).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


@unittest.skipUnless(models.AESGCM, "Install requirements.txt for credential and TLS tests")
class LiveWorkflow(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Path(folder.name) / "gateway.sqlite"
        self.seed = json.loads(Path("config/demo.json").read_text())
        self.operator = secrets.token_hex(32)
        self.provider_key = secrets.token_hex(24)
        self.local = ThreadingHTTPServer(LOOPBACK, CompletionHandler)
        self.hosted = ThreadingHTTPServer(LOOPBACK, CompletionHandler)
        certificate = enable_tls(self.hosted, self.db.parent)
        self.enterContext(patch.dict(os.environ, {"SSL_CERT_FILE": certificate}))
        for name, server in (("private", self.local), ("hosted", self.hosted)):
            server.calls = []
            server.answer = f"Synthetic {name} response for the reviewer."
            server.metered = True
            self.serve(server)
        self.start_gateway()
        for key, server, scheme, rate in (("private", self.local, "http", "1"),
                                           ("hosted", self.hosted, "https", "4")):
            self.call("/api/models/save", dict(
                **self.version(), id="route-" + key, create=True, model="model-" + key, boundary=key,
                endpoint=f"{scheme}://127.0.0.1:{server.server_port}/v1/chat/completions",
                input_usd_per_million=rate, output_usd_per_million=rate,
                key=self.provider_key if key == "hosted" else "", auth="replace" if key == "hosted" else "none"))
        self.workflow = dict(label="Release brief", sample="Write release notes.", data_class="general",
                             allowed_boundaries=["private", "hosted"], routes=["route-private", "route-hosted"],
                             complexity_characters=50, max_output_tokens=64, validator="nonempty")
        self.call("/api/designer/publish", dict(
            **self.version(), id=JOB, create=True, workflow=self.workflow, examples=["Write release notes"],
            comparison="", minimum=.2, margin=.06, switch_intake=True))

    def serve(self, server):
        thread = Thread(target=server.serve_forever, args=(.01,), daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.shutdown)

    def start_gateway(self):
        ledger = Ledger(self.db)
        designer = Designer(self.seed, ledger, self.operator)
        self.gateway = Server(LOOPBACK, designer.active, ledger, designer)
        self.serve(self.gateway)

    def call(self, path, body=None, *, method=None, operator=True, status=200):
        with closing(HTTPConnection("127.0.0.1", self.gateway.server_port, timeout=8)) as client:
            headers = {"Content-Type": "application/json",
                       "Origin": f"http://127.0.0.1:{self.gateway.server_port}"}
            if operator:
                headers["Authorization"] = "Bearer " + self.operator
            client.request(method or ("GET" if body is None else "POST"), path,
                           None if body is None else json.dumps(body), headers)
            response = client.getresponse()
            result = json.loads(response.read())
            self.assertEqual(response.status, status, result)
            return result

    def version(self):
        data = self.call("/api/designer")
        return dict(seed=data["seed"], revision=data["revision"])

    def request(self, alias=JOB, text=PROMPT):
        return {"model": alias, "messages": [{"role": "user", "content": text}]}

    def action(self, name, *, status=200, **fields):
        return self.call("/api/routing/" + name, dict(self.version(), workflow=JOB, **fields), status=status)

    def state(self, result=None):
        report = result or self.call("/api/routing")
        return next(row for row in report["workflows"] if row["id"] == JOB)

    def enable(self, cap="0.01"):
        report = self.action("enable", enabled=True, target=180, min_pairs=10, min_acceptance=90,
                             min_savings=10, max_estimate_usd=cap)
        self.assertEqual(self.state(report)["mode"], "learning")

    def train(self, *, reject_first_local=False):
        for index in range(10):
            text = PROMPT + " Item " + str(index)
            quote = self.action("preview", text=text)
            self.assertEqual(quote["estimated_cost_nano"], sum(
                quote[key]["estimated_cost_nano"] for key in ("local", "baseline")))
            self.assertEqual((len(self.local.calls), len(self.hosted.calls)), (index, index))
            pair = self.action("compare", text=text, confirm=True)
            for role, upstream in (("local", self.local), ("baseline", self.hosted)):
                self.assertEqual(upstream.calls[-1][2]["messages"][0]["content"], text)
                self.assertEqual(pair[role]["content"], upstream.answer)
                receipt = pair[role]["receipt"]
                self.assertEqual(receipt["strategy"], "trial_" + role)
                self.assertEqual(receipt["attempts"][0]["deployment"], quote[role]["routes"][0]["deployment"])
            if index == 0:
                self.call("/api/runs/" + pair["local"]["run_id"] + "/outcome", {"status": "accepted"},
                          method="PUT", operator=False, status=409)
            local = "rejected" if reject_first_local and index == 0 else "accepted"
            report = self.action("review", pair_id=pair["pair_id"], local=local, baseline="accepted")
            state = self.state(report)
            self.assertEqual(state["mode"], "learning" if index < 9 or reject_first_local else "active")
        self.assertEqual(state["stats"]["pairs"], 10)
        self.assertEqual(state["stats"]["baseline"]["per_nano"], 100000)
        self.assertEqual(state["threshold"], 50 if reject_first_local else 180)
        return state

    def test_live_endpoints_and_private_intake(self):
        plan = self.call("/api/preview", self.request(), operator=False)
        self.assertEqual([item["boundary"] for item in plan["routes"]], ["hosted"])
        self.assertFalse(self.hosted.calls or self.local.calls)
        reply = self.call("/v1/chat/completions", self.request(), operator=False)
        self.assertEqual(reply["model"], "model-hosted")
        self.assertEqual(reply["headpond_receipt"]["cost_nano"], 100000)
        reply = self.call("/v1/chat/completions", self.request("headpond.auto"), operator=False)
        self.assertEqual(reply["headpond_workflow"], JOB)
        self.assertEqual(reply["model"], "model-private")
        self.assertEqual(reply["headpond_receipt"]["cost_nano"], 25000)
        for server, auth in ((self.local, None), (self.hosted, "Bearer " + self.provider_key)):
            (path, credential, request), = server.calls
            self.assertEqual(path, "/v1/chat/completions")
            self.assertEqual(auth, credential)
            self.assertEqual(request["max_tokens"], 64)
            self.assertEqual(request["messages"], self.request()["messages"])

    def test_reviewed_promotion_survives_restart_then_rejection_restores_route(self):
        old = self.version()
        self.enable()
        self.assertEqual(self.train()["stats"]["local"]["per_nano"], 25000)
        dashboard = self.call("/api/dashboard?mode=openai", operator=False)
        self.assertEqual(dashboard["totals"]["runs"], 0)
        self.assertEqual(dashboard["trials"], {"attempts": 20, "priced": 20, "cost_nano": 1250000})
        self.assertNotEqual(self.version(), old)
        self.gateway.shutdown()
        self.gateway.server_close()
        self.start_gateway()
        self.assertEqual(self.state()["mode"], "active")
        self.call("/v1/chat/completions", dict(self.request(), headpond_policy_revision=old["revision"]),
                  status=409, operator=False)
        preview = self.call("/api/preview", self.request(), operator=False)
        self.assertEqual(preview["routes"][0]["boundary"], "private")
        self.assertEqual(preview["routes"][0]["reason"], "adaptive_local")
        for length, reason in ((49, "workflow_default"), (50, "adaptive_local"),
                               (179, "adaptive_local"), (180, "input_threshold")):
            routes = self.call("/api/preview", self.request(text="A" * length), operator=False)["routes"]
            self.assertEqual(routes[0]["reason"], reason)
        self.assertEqual((len(self.local.calls), len(self.hosted.calls)), (10, 10))
        reply = self.call("/v1/chat/completions", dict(self.request(), headpond_policy_revision=preview["revision"]),
                          operator=False)
        self.assertEqual(reply["model"], "model-private")
        self.assertEqual((len(self.local.calls), len(self.hosted.calls)), (11, 10))
        self.call("/api/runs/" + reply["headpond_receipt"]["run_id"] + "/outcome", {"status": "rejected"},
                  method="PUT", operator=False)
        self.assertEqual(self.state()["mode"], "off")
        self.assertEqual(self.call("/api/designer")["workflows"][JOB], self.workflow)
        reply = self.call("/v1/chat/completions", self.request(), operator=False)
        self.assertEqual(reply["model"], "model-hosted")
        self.assertEqual((len(self.local.calls), len(self.hosted.calls)), (11, 11))
        with self.gateway.ledger.connection() as db:
            stored = "\n".join(db.iterdump())
        for sensitive in (self.provider_key, self.operator, PROMPT, self.local.answer, self.hosted.answer):
            self.assertNotIn(sensitive, stored)
            self.assertNotIn(sensitive, json.dumps(self.call("/api/routing")))

    def test_operator_and_spend_ceiling_gate_both_models(self):
        self.call("/api/routing", operator=False, status=401)
        self.enable(cap="0.000001")
        for action, extra in (("preview", {}), ("compare", {"confirm": True})):
            error = self.action(action, status=409, text=PROMPT, **extra)
            self.assertEqual(error["error"]["code"], "over_limit")
        self.action("stop")
        self.assertFalse(self.local.calls or self.hosted.calls)
        self.assertEqual(self.state()["mode"], "off")

    def test_pilot_locks_workflow_and_rejects_replayed_training_pair(self):
        self.enable()
        change = dict(self.version(), id=JOB, create=False, workflow=self.workflow, examples=[],
                      comparison="", minimum=.2, margin=.06)
        error = self.call("/api/designer/publish", change, status=409)
        self.assertEqual(error["error"]["code"], "pilot_locked")
        pair = self.action("compare", text=PROMPT, confirm=True)
        review = dict(pair_id=pair["pair_id"], local="accepted", baseline="accepted")
        self.action("review", **review)
        self.action("review", status=409, **review)
        self.action("compare", text=PROMPT + "  ", confirm=True, status=409)
        self.assertEqual(self.state()["stats"]["pairs"], 1)
        self.assertEqual((len(self.local.calls), len(self.hosted.calls)), (1, 1))

    def test_missing_usage_pauses_instead_of_counting_a_free_call(self):
        self.enable()
        self.hosted.metered = False
        pair = self.action("compare", text=PROMPT, confirm=True)
        self.assertIsNone(pair["baseline"]["receipt"]["cost_nano"])
        self.assertEqual(self.state()["mode"], "paused")
        self.assertEqual(self.call("/api/designer")["workflows"][JOB], self.workflow)
        self.assertEqual(self.call("/api/dashboard?mode=openai")["trials"]["priced"], 1)

    def test_low_cost_and_minimum_acceptance_do_not_justify_worse_quality(self):
        self.enable()
        report = self.train(reject_first_local=True)
        stats = report["stats"]
        self.assertEqual((stats["local"]["rate"], stats["baseline"]["rate"]), (90, 100))
        self.assertGreater(stats["savings"], 70)
        self.assertAlmostEqual(stats["local"]["per_nano"], 250000 / 9)
        self.assertEqual(self.call("/api/preview", self.request())["routes"][0]["boundary"], "hosted")

    def test_unrelated_workflow_edits_survive_rollback_and_restore_cannot_rearm(self):
        self.enable()
        private = dict(self.workflow, label="Internal release brief", data_class="restricted",
                       allowed_boundaries=["private"], routes=["route-private"], complexity_characters=None)
        self.call("/api/designer/publish", dict(self.version(), id="internal.brief", create=True,
                  workflow=private, examples=[], comparison="", minimum=.2, margin=.06))
        self.train()
        active = self.version()["revision"]
        self.assertEqual(self.call("/api/designer")["workflows"]["internal.brief"], private)
        self.call("/api/designer/restore", dict(self.version(), restore=active), status=409)
        self.action("rollback")
        self.assertEqual(self.call("/api/designer")["workflows"]["internal.brief"], private)
        self.call("/api/designer/restore", dict(self.version(), restore=active))
        self.assertEqual(self.state()["mode"], "off")
        self.assertEqual(self.call("/api/designer")["workflows"][JOB], self.workflow)
        self.assertEqual(self.call("/api/preview", self.request())["routes"][0]["boundary"], "hosted")

    def test_active_validation_failure_counts_both_attempts_and_restores_baseline(self):
        self.enable()
        self.train()
        self.local.answer = ""
        reply = self.call("/v1/chat/completions", self.request(), operator=False)
        receipt = reply["headpond_receipt"]
        self.assertEqual([a["status"] for a in receipt["attempts"]], ["validation_failed", "validated"])
        self.assertEqual(receipt["cost_nano"], 125000)
        self.assertEqual(self.state()["mode"], "off")
        self.assertEqual(self.call("/api/preview", self.request())["routes"][0]["boundary"], "hosted")
