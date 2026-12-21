"""Headpond skill release checks. Only the explicit publish command uploads."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from urllib.error import HTTPError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
SKILL = Path("skills/headpond")
SCANNER = "2.14.0"
OWNER = "brianmcguire"
REPO = f"{OWNER}/headpond"
REGISTRY = "https://clawhub.ai"
API = f"{REGISTRY}/api/v1/skills/headpond"
CREATED_AT = 1797020183948  # Stable identity of the original listing.


class Blocked(Exception):
    """A precondition failed or a release could not be verified."""


def require(condition, message):
    if not condition:
        raise Blocked(message)


def run(*args):
    return subprocess.check_output(args, cwd=ROOT, text=True, timeout=240).strip()


def inventory(folder):
    files = {}
    for path in folder.rglob("*"):
        require(not path.is_symlink(), f"Unexpected symlink: {path}")
        if path.is_file():
            files[path.relative_to(folder).as_posix()] = path.read_bytes()
    require("SKILL.md" in files and "assets/headpond.svg" in files, "Missing manifest or frog SVG")
    return files


def validate_report(report, sizes):
    # A zero exit code, SAFE, or even 100% alone can include excluded files.
    try:
        risk = report["risk_assessment"]
        coverage = report["analysis_completeness"]
        require(report["metadata"]["skillspector_version"] == SCANNER, "Unexpected scanner version")
        require(report["execution_successful"] is True and coverage["execution_successful"] is True,
                "Scan failed")
        require(report["issues"] == [] and report["suppressed_count"] == 0 and report["suppressed"] == []
                and risk["score"] == 0 and risk["recommendation"] == "SAFE"
                and coverage["findings_before_filtering"] == coverage["findings_after_filtering"] == 0,
                f"Review findings: score {risk['score']}, {risk['recommendation']}, "
                f"issues {[issue['id'] for issue in report['issues']]}")
        for key in ("ledger_exceptions", "scope_exclusions", "limitations"):
            require(coverage[key] == [], f"Review {key}: {str(coverage[key])[:350]}")
        require(coverage["status"] == "complete" and coverage["is_complete"] is True
                and coverage["coverage_percent"] == 100 and coverage["partially_inspected_files"] == 0
                and coverage["entirely_uninspected_files"] == 0, "Incomplete scan")
        require(sizes and len(sizes) == coverage["total_components"] == coverage["scanned_components"]
                == coverage["fully_inspected_files"] == len(report["components"])
                and sizes == {c["path"]: c["size_bytes"] for c in report["components"]},
                "Scanner file list or sizes differ from the release package")
        for ref in coverage["references"]:
            require(ref["status"] != "missing" and ref["disposition"] != "partial",
                    f"Unresolved reference at line {ref.get('line')}")
        analyzers = {item["analyzer_id"]: item["status"] for item in coverage["analyzer_statuses"]}
        for name in ("mcp_least_privilege", "static_patterns_tool_misuse", "artifact_integrity"):
            require(analyzers.get(name) == "completed", f"Incomplete analyzer: {name}")
    except (KeyError, TypeError, AttributeError) as exc:
        raise Blocked(f"Malformed or incomplete scanner report: {exc}") from exc


def validate_capabilities(manifest):
    """Keep the published client scope separate from the operator dashboard."""
    parts = manifest.split("---\n", 2)
    require(len(parts) == 3 and not parts[0], "Expected skill front matter")
    descriptions = re.findall(r"^description:\s*(.+)$", parts[1], re.M)
    require(len(descriptions) == 1, "Expected one inline client description")
    summary = descriptions[0].lower()
    require(all(term in summary for term in ("gateway", "workflow", "preview", "request", "smoke", "receipt")),
            "Describe the gateway client's workflow, preview, request, smoke test and receipt features")
    statements = re.split(r"[.!?]\s+", summary)
    require(any("simulator" in s and "adaptive routing status" in s
                and re.search(r"simulated spend(?:ing)? requests?", s) for s in statements),
            "Disclose simulator status and simulated spending requests in the description")
    require(not re.search(r"\bcompar\w*|per accepted|\b(?:enable|configure|change) (?:\w+ )*routing", summary)
            and all("adaptive" not in s or "simulator" in s for s in statements),
            "Keep dashboard-only routing controls and cost comparisons out of the client description")
    body = parts[2].lower()
    require(any("simulator-only" in line and "--routing-status" in line
                and "--routing-demo" in line for line in body.splitlines()),
            "Identify both routing helper commands as simulator-only")
    require(any("gateway dashboard" in line and "cost per accepted result" in line
                and "adaptive routing" in line for line in body.splitlines()),
            "Attribute adaptive routing and cost per accepted result to the gateway dashboard")


def scan(folder):
    files = inventory(folder)
    validate_capabilities(files["SKILL.md"].decode("utf-8"))
    with TemporaryDirectory() as tmp:
        report = Path(tmp) / "report.json"
        run("uvx", "--python", "3.12", "--from", f"skillspector=={SCANNER}", "skillspector",
            "scan", "--no-llm", "--format", "json", "--output", report, folder)
        validate_report(json.loads(report.read_bytes()), {k: len(v) for k, v in files.items()})
    require(inventory(folder) == files, "Skill changed during scan")
    print(f"SkillSpector {SCANNER} passed. {len(files)} files fully inspected, zero findings.")
    return {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}


def export(commit, folder):
    # Read committed blobs only. Reject links and submodules, including parent symlinks.
    tree = run("git", "ls-tree", "-rz", commit, "--", SKILL)
    for item in tree.rstrip("\0").split("\0"):
        attrs, path = item.split("\t", 1)
        mode, kind, oid = attrs.split()
        require(kind == "blob" and mode in ("100644", "100755"), f"Unsupported entry: {path}")
        dest = folder / Path(path).relative_to(SKILL)
        require(".." not in dest.parts, "Invalid skill path")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(subprocess.check_output(["git", "cat-file", "blob", oid], cwd=ROOT))


def check_identity(details, min_downloads=0):
    skill = details["skill"]
    require((details["owner"]["handle"], skill["slug"], skill["displayName"], skill["createdAt"])
            == (OWNER, "headpond", "Headpond", CREATED_AT), "Different ClawHub listing")
    require(skill["stats"]["downloads"] >= min_downloads, "ClawHub download count decreased")
    return skill


def validate_hosted(security):
    try:
        static = security["scanners"]["skillspector"]
        model = security["scanners"]["llm"]
        require(security["status"] == "clean" and security["hasWarnings"] is False
                and security["hasScanResult"] is True and static["status"] == "clean"
                and static["recommendation"] == "SAFE" and static["score"] == static["issueCount"] == 0
                and model["status"] == "clean" and model["verdict"] == "benign",
                "ClawHub reported a warning or an unclean verdict. Review the hosted audit.")
    except (KeyError, TypeError) as exc:
        raise Blocked(f"Hosted scan missing or incomplete: {exc}") from exc


def fetch(url):
    with urlopen(url, timeout=25) as response:
        return json.load(response)


def check_github(commit):
    def api(path):
        return json.loads(run("gh", "api", "--hostname", "github.com", f"repos/{REPO}/{path}"))

    require(api("commits/main")["sha"] == commit, "Release commit must equal GitHub main")
    runs = api(f"actions/workflows/smoke.yml/runs?event=push&branch=main&head_sha={commit}&per_page=1")
    require(runs["workflow_runs"], "No push checks for this commit")
    workflow = runs["workflow_runs"][0]
    require(workflow["head_sha"] == commit and workflow["conclusion"] == "success",
            f"Wait for successful checks on {commit}")
    jobs = api(f"actions/runs/{workflow['id']}/jobs")["jobs"]
    passed = {job["name"] for job in jobs if job["conclusion"] == "success"}
    require({"skill-security", "docker"} <= passed, "Missing successful skill-security or docker job")
    print(f"GitHub checks passed for {commit}")


def cli(*args):
    return run("clawhub", "--registry", REGISTRY, *args)


def fingerprint(hashes):
    # The ClawHub client sorts the current ASCII filenames case-insensitively.
    lines = (f"{path}:{hashes[path]}" for path in sorted(hashes, key=str.casefold))
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()


def semver(value):
    require(re.fullmatch(r"(?:0|[1-9]\d*)(?:\.(?:0|[1-9]\d*)){2}", value),
            "Use a stable version such as 1.2.3")
    return tuple(map(int, value.split(".")))


def verify(version, hashes, min_downloads=0):
    skill = check_identity(fetch(API), min_downloads)
    require(skill["tags"]["latest"] == version, f"{version} is not the public latest version")
    live = fetch(f"{API}/versions/{version}")["version"]
    require(live["version"] == version
            and {f["path"]: f["sha256"] for f in live["files"]} == hashes,
            "Published files differ from the scanned commit")
    require(skill["icon"] == "/api/v1/skill-icons/" + hashes["assets/headpond.svg"],
            "Unexpected hosted frog icon")
    validate_hosted(live["security"])
    print(f"Verified @{REPO} {version}, clean audit with no warnings, "
          f"{skill['stats']['downloads']} downloads.")


def await_publication(version, hashes, downloads):
    deadline = time.monotonic() + 900
    while time.monotonic() < deadline:
        result = json.loads(cli("skill", "publication", f"@{REPO}", "--version", version, "--json"))
        publication = result.get("publication", result)
        require(publication["version"] == version, "Unexpected publication version")
        stage = publication["stage"]
        print(f"ClawHub publication: {stage}", flush=True)
        if stage == "published":
            # A published attempt can precede the public listing and scan by a few minutes.
            if check_identity(fetch(API), downloads)["tags"]["latest"] == version:
                try:
                    audit = fetch(f"{API}/versions/{version}")["version"].get("security") or {}
                except HTTPError as exc:
                    if exc.code != 404:
                        raise
                else:
                    if audit.get("hasScanResult"):
                        return verify(version, hashes, downloads)
        elif stage not in {"pending_checks", "ready_to_finalize", "finalizing"} and not publication["retrying"]:
            raise Blocked(f"Check ClawHub publication status: {stage}")
        time.sleep(20)
    raise Blocked(f"Publication not verified. Check the existing attempt with verify {version}.")


def release(folder, commit, hashes, version, notes, *, upload):
    check_github(commit)
    require(cli("--cli-version") == "0.28.0", "Use the tested clawhub@0.28.0 CLI")
    require(cli("whoami") == OWNER, f"Sign in to ClawHub as {OWNER}")
    skill = check_identity(fetch(API))
    latest, downloads = skill["tags"]["latest"], skill["stats"]["downloads"]
    print(f"@{REPO} currently {latest}, {downloads} downloads")
    require(semver(version) > semver(latest), "Version must be newer than the live version")
    try:
        fetch(f"{API}/versions/{version}")
    except HTTPError as exc:
        if exc.code != 404:
            raise
    else:
        raise Blocked("Version already exists. Verify it instead of uploading again.")

    args = ("skill", "publish", folder, "--owner", OWNER, "--slug", "headpond", "--name", "Headpond",
            "--version", version, "--tags", "latest", "--changelog", notes,
            "--source-repo", f"https://github.com/{REPO}", "--source-ref", "main",
            "--source-path", str(SKILL), "--source-commit", commit, "--json")
    preview = json.loads(cli(*args, "--dry-run"))
    digest = fingerprint(hashes)
    require(preview["ok"] is True and preview["status"] == "would-publish"
            and preview["slug"] == "headpond" and preview["displayName"] == "Headpond"
            and Path(preview["folder"]).resolve() == folder.resolve()
            and preview["version"] == version and preview["latestVersion"] == latest
            and preview["fileCount"] == len(hashes) and preview["fingerprint"] == digest,
            "Dry run did not match the scanned package or original listing")
    print(f"Confirmed package for {version}, fingerprint {digest}")
    pin = f"openclaw skills install @{REPO} --version {version}"
    pinned = pin in (folder / "SKILL.md").read_text().splitlines()
    if not upload:
        if not pinned:
            print("Rehearsal only. Update the skill installation pin before publishing.")
        print("Dry run complete. No upload.")
        return

    require(pinned, "Update the skill installation pin")
    check_github(commit)
    current = check_identity(fetch(API), downloads)
    require(current["tags"]["latest"] == latest, "Listing changed during preflight")
    current_hashes = {name: hashlib.sha256(data).hexdigest() for name, data in inventory(folder).items()}
    require(current_hashes == hashes, "Staged files changed after scanning")
    print(f"Submitting once. If interrupted, verify {version} before any retry.", flush=True)
    result = json.loads(cli(*args))
    require(result["ok"] is True and result["version"] == version and result["slug"] == "headpond"
            and result["fingerprint"] == digest, "Unexpected upload response. Check the existing attempt.")
    await_publication(version, hashes, current["stats"]["downloads"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check", help="Scan the working skill without registry access")
    for command in ("dry-run", "publish", "verify"):
        sub = commands.add_parser(command)
        sub.add_argument("version")
        if command != "verify":
            sub.add_argument("--changelog", required=command == "publish", default="Preflight only")
    args = parser.parse_args()
    if args.command == "check":
        scan(ROOT / SKILL)
        return
    semver(args.version)
    require(not run("git", "status", "--porcelain", "--untracked-files=all", "--", SKILL),
            "Commit or set aside skill changes first")
    commit = run("git", "rev-parse", "HEAD")
    with TemporaryDirectory() as tmp:
        folder = Path(tmp).resolve() / SKILL
        export(commit, folder)
        hashes = scan(folder)
        if args.command == "verify":
            verify(args.version, hashes)
        else:
            require(args.changelog.strip(), "A changelog is required")
            release(folder, commit, hashes, args.version, args.changelog, upload=args.command == "publish")


if __name__ == "__main__":
    try:
        main()
    except (Blocked, OSError, subprocess.SubprocessError, KeyError, ValueError, TypeError) as exc:
        sys.exit(f"ClawHub check failed. {exc}")
