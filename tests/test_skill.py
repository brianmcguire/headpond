"""Exercise the packaged OpenClaw helper against a custom workflow catalog."""

import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import unittest

from headpond.__main__ import Server
from headpond.ledger import Ledger
from headpond.policy import load_policy


class SkillTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.ledger = Ledger(Path(directory.name) / "test.sqlite")
        policy = load_policy("config/workflows.example.json")
        self.server = Server(("127.0.0.1", 0), policy, self.ledger)
        self.addCleanup(self.server.server_close)
        thread = Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.server.shutdown)

    def helper(self, option, payload=None):
        return subprocess.run(
            [sys.executable, "skills/headpond/scripts/headpond_call.py", option],
            env={**os.environ, "HEADPOND_PORT": str(self.server.server_port)},
            input=json.dumps(payload), capture_output=True, text=True, timeout=10,
        )

    def test_discovery_and_intake(self):
        listing = self.helper("--list-workflows")
        self.assertEqual(listing.returncode, 0, listing.stderr)
        self.assertCountEqual(json.loads(listing.stdout)["workflows"],
                              ["project.brief", "release.notes", "headpond.auto"])
        self.assertEqual(self.ledger.dashboard()["totals"]["runs"], 0)

        result = self.helper("--stdin-json", {
            "workflow": "headpond.auto", "text": "Draft release notes. We added CSV export.",
        })
        self.assertEqual(result.returncode, 0, result.stderr)
        output = json.loads(result.stdout)
        self.assertEqual(output["workflow"], "headpond.auto")
        self.assertEqual(output["resolved_workflow"], "release.notes")
        self.assertEqual(output["model"], "demo-standard")
        self.assertEqual(output["run_id"], self.ledger.dashboard()["runs"][0]["id"])

        unrelated = self.helper("--stdin-json", {
            "workflow": "headpond.auto", "text": "Translate hello into French.",
        })
        self.assertNotEqual(unrelated.returncode, 0)
        self.assertIn("explicit workflow", unrelated.stderr)
