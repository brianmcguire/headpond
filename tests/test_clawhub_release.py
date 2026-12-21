"""Regression cases for the Headpond ClawHub release checks."""

import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from tools import clawhub_release as release


class ReleaseChecks(unittest.TestCase):
    def setUp(self):
        self.sizes = {"SKILL.md": 1024, "assets/headpond.svg": 120,
                      "agents/openai.yaml": 80, "scripts/headpond_call.py": 512}
        analyzers = ("artifact_integrity", "mcp_least_privilege", "static_patterns_tool_misuse")
        self.coverage = {
            "status": "complete", "is_complete": True, "execution_successful": True,
            "total_components": 4, "scanned_components": 4, "fully_inspected_files": 4,
            "partially_inspected_files": 0, "entirely_uninspected_files": 0, "coverage_percent": 100,
            "findings_before_filtering": 0, "findings_after_filtering": 0,
            "ledger_exceptions": [], "scope_exclusions": [], "limitations": [],
            "references": [{"status": "rejected", "disposition": "out_of_scope"}],
            "analyzer_statuses": [{"analyzer_id": name, "status": "completed"} for name in analyzers],
        }
        self.report = {
            "metadata": {"skillspector_version": "2.14.0", "llm_requested": False},
            "execution_successful": True, "issues": [], "suppressed_count": 0, "suppressed": [],
            "risk_assessment": {"score": 0, "recommendation": "SAFE", "max_issue_severity": "NONE"},
            "components": [{"path": k, "size_bytes": v} for k, v in self.sizes.items()],
            "analysis_completeness": self.coverage,
        }

    def test_complete_scan_allows_external_documentation_links(self):
        release.validate_report(self.report, self.sizes)

    def test_client_scope_excludes_dashboard_controls(self):
        manifest = (release.ROOT / release.SKILL / "SKILL.md").read_text()
        release.validate_capabilities(manifest)
        for claim in ("Compare token use and cost per accepted result.",
                      "Enable automatic adaptive routing.", "Run paired comparisons."):
            with self.subTest(claim=claim), self.assertRaises(release.Blocked):
                release.validate_capabilities(manifest.replace("description: ", "description: " + claim + " "))
        with self.assertRaises(release.Blocked):
            release.validate_capabilities(manifest.replace("simulator-only", "available"))

    def test_description_discloses_both_simulator_operations(self):
        manifest = (release.ROOT / release.SKILL / "SKILL.md").read_text()
        header, body = manifest.split("\n---\n", 1)
        for term in ("adaptive routing status", "simulated spending requests", "smoke test"):
            with self.subTest(missing=term), self.assertRaises(release.Blocked):
                release.validate_capabilities(header.replace(term, "a demo") + "\n---\n" + body)

    def test_safe_recommendation_alone_is_insufficient(self):
        for change in (
            {"risk_assessment": dict(self.report["risk_assessment"], score=7)},
            {"issues": [{"id": "LP3"}]},
            {"suppressed_count": 1},
            {"execution_successful": False},
            {"analysis_completeness": {}},
        ):
            with self.subTest(change=change), self.assertRaises(release.Blocked):
                release.validate_report(self.report | change, self.sizes)

    def test_incomplete_coverage_blocks_even_when_score_is_zero(self):
        for change in (
            {"status": "partial", "coverage_percent": 66.7},
            {"status": "complete_with_caveats"},
            {"ledger_exceptions": [{"reason_code": "reference_missing", "path": "SKILL.md"}]},
            {"references": [{"status": "missing", "disposition": "partial"}]},
            {"scope_exclusions": [{"reason_code": "binary_content", "path": "assets/headpond.png"}]},
            {"analyzer_statuses": self.coverage["analyzer_statuses"][:-1]},
            {"fully_inspected_files": 3},
        ):
            with self.subTest(change=change), self.assertRaises(release.Blocked):
                release.validate_report(self.report | {"analysis_completeness": self.coverage | change},
                                        self.sizes)

    def test_report_must_cover_exact_package(self):
        for change in ({"extra.py": 32}, {"SKILL.md": 1025}):
            with self.subTest(change=change), self.assertRaises(release.Blocked):
                release.validate_report(self.report, self.sizes | change)

    def test_clean_hosted_status_can_still_have_warnings(self):
        security = {
            "status": "clean", "hasScanResult": True, "hasWarnings": False,
            "scanners": {
                "skillspector": {"status": "clean", "score": 0, "recommendation": "SAFE", "issueCount": 0},
                "llm": {"status": "clean", "verdict": "benign", "confidence": "high"},
            },
        }
        release.validate_hosted(security)
        for change in ({"hasWarnings": True}, {"hasScanResult": False}, {"scanners": {}}):
            with self.subTest(change=change), self.assertRaises(release.Blocked):
                release.validate_hosted(security | change)

    def test_preserve_original_listing_and_downloads(self):
        skill = {"displayName": "Headpond", "slug": "headpond", "createdAt": 1797020183948,
                 "stats": {"downloads": 414}}
        details = {"owner": {"handle": "brianmcguire"}, "skill": skill}
        release.check_identity(details, min_downloads=414)
        for change in (
            {"owner": {"handle": "other"}},
            {"skill": skill | {"slug": "headpond-new"}},
            {"skill": skill | {"createdAt": 1797020183949}},
            {"skill": skill | {"stats": {"downloads": 413}}},
        ):
            with self.subTest(change=change), self.assertRaises(release.Blocked):
                release.check_identity(details | change, min_downloads=414)


class PublicationChecks(unittest.TestCase):
    """Exercise the upload boundary without contacting either service."""

    def test_failed_scan_never_reaches_clawhub(self):
        args = ["release", "publish", "1.2.3", "--changelog", "A test"]
        with (patch("sys.argv", args), patch.object(release, "run", side_effect=["", "commit"]),
              patch.object(release, "export"), patch.object(release, "cli") as cli,
              patch.object(release, "scan", side_effect=release.Blocked("partial"))):
            with self.assertRaisesRegex(release.Blocked, "partial"):
                release.main()
            cli.assert_not_called()

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.manifest = self.folder / "SKILL.md"
        self.manifest.write_text("openclaw skills install @brianmcguire/headpond --version 1.2.3\n")
        (self.folder / "assets").mkdir()
        (self.folder / "assets/headpond.svg").write_text("<svg/>")
        self.hashes = {k: hashlib.sha256(v).hexdigest()
                       for k, v in release.inventory(self.folder).items()}
        self.details = {"owner": {"handle": "brianmcguire"}, "skill": {
            "slug": "headpond", "displayName": "Headpond", "createdAt": 1797020183948,
            "tags": {"latest": "1.2.2"}, "stats": {"downloads": 456}}}
        self.preview = {"ok": True, "status": "would-publish", "slug": "headpond",
                        "displayName": "Headpond", "folder": str(self.folder),
                        "version": "1.2.3", "latestVersion": "1.2.2", "fileCount": 2,
                        "fingerprint": release.fingerprint(self.hashes)}

    def simulate(self, upload=True, mutate=False):
        def cli(*args):
            if args == ("--cli-version",):
                return "0.28.0"
            if args == ("whoami",):
                return "brianmcguire"
            self.assertIn("--dry-run", args, "unexpected real upload")
            if mutate:
                self.manifest.write_text(self.manifest.read_text() + "unexpected edit\n")
            return json.dumps(self.preview)

        absent = HTTPError("", 404, "Not found", {}, None)
        with (patch.object(release, "check_github"), patch.object(release, "cli", cli),
              patch.object(release, "fetch", side_effect=[self.details, absent, self.details])):
            release.release(self.folder, "commit", self.hashes, "1.2.3", "A test", upload=upload)

    def test_dry_run_never_uploads(self):
        self.simulate(upload=False)

    def test_different_package_or_staging_change_stops_upload(self):
        with self.assertRaisesRegex(release.Blocked, "Staged files"):
            self.simulate(mutate=True)
        self.preview["fingerprint"] = "different"
        with self.assertRaisesRegex(release.Blocked, "Dry run"):
            self.simulate()
