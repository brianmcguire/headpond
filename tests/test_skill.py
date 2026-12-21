"""Exercise the packaged OpenClaw helper against a custom workflow catalog."""

import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from xml.etree import ElementTree

from headpond.__main__ import Handler, Server
from headpond.designer import Designer
from headpond.ledger import Ledger
from headpond.policy import load_policy


class SkillPackageTest(unittest.TestCase):
    def test_bundled_frog_is_a_standalone_drawing(self):
        skill = Path("skills/headpond")
        settings = (skill / "agents/openai.yaml").read_text()
        for size in ("small", "large"):
            self.assertIn(f'icon_{size}: "assets/headpond.svg"', settings)
        icon = skill / "assets/headpond.svg"
        self.assertFalse((skill / "assets/headpond.png").exists())
        drawing = ElementTree.parse(icon).getroot()
        svg = "{http://www.w3.org/2000/svg}"
        self.assertEqual(drawing.tag, svg + "svg")
        elements = {svg + tag for tag in ("svg", "title", "g", "rect", "ellipse", "circle", "path")}
        for node in drawing.iter():
            self.assertIn(node.tag, elements)
            for key, value in node.items():
                self.assertFalse(key.startswith("on") or key.endswith("href") or key == "style")
                self.assertNotIn("url(", value.lower())

    def test_gateway_setup_lives_with_the_gateway(self):
        skill = Path("skills/headpond/SKILL.md").read_text()
        guide = Path("docs/openclaw.md").read_text()
        self.assertIn("docs/openclaw.md#start-the-team-demo", skill)
        self.assertIn("## Start the team demo", guide)
        for path in ("config/workflows.example.json", "config/team.local.json", "data/team.sqlite3"):
            self.assertNotIn(path, skill)
            self.assertIn(path, guide)


class SkillTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.ledger = Ledger(Path(directory.name) / "test.sqlite")
        policy = load_policy("config/workflows.example.json")
        self.start(policy)

    def start(self, policy, **kwargs):
        self.server = Server(("127.0.0.1", 0), policy, self.ledger, **kwargs)
        self.addCleanup(self.server.server_close)
        thread = Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.server.shutdown)

    def helper(self, option, payload=None, *args):
        return subprocess.run(
            # Run the packaged helper without the checkout or site packages on its import path.
            [sys.executable, "-I", "-S", "skills/headpond/scripts/headpond_call.py", option, *args],
            env={**os.environ, "HEADPOND_PORT": str(self.server.server_port)},
            input=json.dumps(payload), capture_output=True, text=True, timeout=10,
        )

    def test_declared_tools_match_helper_requests(self):
        requests = set()

        class RecordingHandler(Handler):
            def parse_request(self):
                if not super().parse_request():
                    return False
                requests.add((self.command, self.path))
                return True

        self.server.RequestHandlerClass = RecordingHandler
        payload = {"workflow": "release.notes", "text": "We added CSV export."}
        for option in ("--list-workflows", "--preview", "--stdin-json"):
            result = self.helper(option, payload)
            self.assertEqual(result.returncode, 0, result.stderr)
        run_id = json.loads(result.stdout)["run_id"]
        receipt = self.helper("--receipt", None, run_id)
        self.assertEqual(receipt.returncode, 0, receipt.stderr)

        designer = Designer(json.loads(Path("config/adaptive.json").read_text()), self.ledger)
        self.start(designer.active, designer=designer, adaptive=True)
        self.server.RequestHandlerClass = RecordingHandler
        status = self.helper("--routing-status")
        self.assertEqual(status.returncode, 0, status.stderr)
        self.assertEqual(json.loads(status.stdout)["threshold"], 400)
        quote = self.helper("--routing-demo", None, "public")
        self.assertEqual(quote.returncode, 0, quote.stderr)
        row = json.loads(quote.stdout)
        self.assertEqual(row["state"], "pending")
        self.assertIn("/spend#" + row["run_id"], row["review_url"])
        self.assertEqual(self.ledger.receipt(row["run_id"])["attempts"], [])
        private = self.helper("--routing-demo", None, "restricted")
        self.assertEqual(private.returncode, 0, private.stderr)
        self.assertEqual(json.loads(private.stdout)["state"], "local")

        manifest = Path("skills/headpond/SKILL.md").read_text().split("---\n", 2)[1]
        declarations = re.findall(r"^allowed-tools: (.+)$", manifest, re.MULTILINE)
        self.assertEqual(len(declarations), 1)
        # Quote the YAML scalar so Env(...) is unambiguous metadata, not a shell command.
        tools = re.findall(r"\w+\([^()]+\)", declarations[0])
        self.assertEqual("'" + " ".join(tools) + "'", declarations[0])
        expected = ['exec(python3 "{baseDir}/scripts/headpond_call.py":*)', "Env(HEADPOND_PORT)"]
        for method, path in requests:
            route = path.replace(run_id, "{run_id}")
            expected.append(f"Fetch({method} http://127.0.0.1:{{port}}{route})")
        self.assertCountEqual(tools, expected)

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
